"""Ten stored owner sessions completing concurrent write/report workflows."""
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime,timedelta,timezone
from decimal import Decimal
from io import StringIO
import json
from pathlib import Path
import secrets
from tempfile import mkdtemp
from threading import Barrier
from time import perf_counter
from uuid import uuid4

from flask import Flask
import psycopg

from staff_api import staff_api
from staff_auth import SupabaseOwnerAuth
from staff_repository import StaffRepository

def check_owner_load(dsn,rounds=10):
    assert 1<=rounds<=10
    evidence=Path(mkdtemp(prefix='trunks-owner-workflow-load-'))
    print(f'Concurrent owner evidence: {evidence}',flush=True)
    repo=StaffRepository(dsn+' user=trunks_staff_test_login',require_tls=False,pin_lookup_key=secrets.token_bytes(32))
    organization=uuid4()
    owners=[]
    with psycopg.connect(dsn) as db:
        db.execute("insert into trunks_staff.organizations(id,name) values (%s,'Synthetic ten-owner load')",(organization,))
        for index in range(10):
            owner,provider=uuid4(),uuid4()
            db.execute('insert into auth.users values (%s)',(owner,))
            db.execute('insert into auth.sessions values (%s,%s)',(provider,owner))
            db.execute('insert into trunks_staff.owner_users(id,organization_id,display_name) values (%s,%s,%s)',(owner,organization,f'Synthetic concurrent owner {index}'))
            owners.append((owner,provider))
    credentials=[]
    for owner,provider in owners:
        credential='own_'+secrets.token_urlsafe(32)
        assert repo.create_owner_session(owner,provider,credential,datetime.now(timezone.utc)+timedelta(minutes=20))
        credentials.append(credential)
    app=Flask(__name__)
    app.register_blueprint(staff_api(SupabaseOwnerAuth('https://owner-load.example.invalid','synthetic',repo),repo))
    latencies=[]
    all_cards=[]
    started=perf_counter()
    for iteration in range(rounds):
        gate=Barrier(10,timeout=10)
        def workflow(index):
            gate.wait()
            client=app.test_client()
            credential=credentials[index]
            def call(method,path,body=None,worker=None,expected=200):
                tick=perf_counter()
                response=client.open('/api/staff/'+path,method=method,json=body,
                    headers={'Authorization':'Bearer '+(worker or credential)})
                latencies.append(perf_counter()-tick)
                assert response.status_code==expected,(path,response.status_code,response.json)
                assert response.headers['Cache-Control']=='private, no-store'
                return response.json
            number=iteration*10+index
            pin=str(930000+number)
            employee=call('POST','owner/employees',{'employee_code':f'TB-{930000+number}',
                'full_name':f'Synthetic owner flow {number:03}','role':'Bartender'},expected=201)['employee_id']
            overview=call('GET','owner/overview')
            access=next(row for row in overview['employees'] if row['id']==employee)['access_version']
            call('POST',f'owner/employees/{employee}/pin',{'pin':pin,'access_version':access})
            shift=uuid4()
            begins=datetime.now(timezone.utc)+timedelta(days=2)
            call('POST','owner/schedules',{'employee_id':employee,'shift_id':str(shift),'role':'Bartender',
                'starts_at':begins.isoformat(),'ends_at':(begins+timedelta(hours=4)).isoformat()})
            worker=call('POST','team/sign-in',{'pin':pin})['token']
            card=call('POST','team/clock-in',{},worker)['timecard_id']
            assert call('POST','team/clock-out/'+card,{'pos_tips':'12.34','cash_tips':'1.66'},worker)['timecard_id']==card
            query='owner/timecards?include_csv=1&employee_id='+employee
            report=call('GET',query)
            assert len(report['timecards'])==1
            row=report['timecards'][0]
            corrected=(datetime.fromisoformat(row['clock_in_at'])-timedelta(minutes=5)).isoformat()
            call('POST','owner/timecards/'+card+'/correction',{'original_in':row['clock_in_at'],
                'original_out':row['clock_out_at'],'corrected_in':corrected,'corrected_out':row['clock_out_at'],
                'reason':'Synthetic concurrent owner correction'})
            updated=call('GET',query)
            assert len(updated['timecards'])==1
            row=updated['timecards'][0]
            assert row['id']==card and row['corrected'] and Decimal(row['total_reported'])==Decimal(14)
            exported=list(csv.DictReader(StringIO(updated['csv'].lstrip('\ufeff'))))
            assert len(exported)==1 and exported[0]['Corrected']=='Yes' and exported[0]['Total reported']=='14.00'
            call('POST','team/sign-out',{},worker)
            return card
        with ThreadPoolExecutor(max_workers=10) as executor:
            all_cards.extend(executor.map(workflow,range(10)))
        with psycopg.connect(dsn) as db:
            expected=(iteration+1)*10
            assert db.execute('select count(*),count(distinct id),count(*) filter(where clock_out_at is null),count(*) filter(where clock_out_at<clock_in_at) from trunks_staff.timecards where organization_id=%s',(organization,)).fetchone()==(expected,expected,0,0)
            assert db.execute('select count(*),sum(total_reported) from trunks_staff.tip_reports where organization_id=%s',(organization,)).fetchone()==(expected,expected*14)
            assert db.execute("select count(*),count(distinct actor_owner_id) from trunks_staff.audit_events where organization_id=%s and action='timecard_corrected'",(organization,)).fetchone()==(expected,10)
        print(f'Ten simultaneous owner write/report workflows: round {iteration+1}/{rounds} passed.',flush=True)
    assert len(set(all_cards))==rounds*10
    latencies.sort()
    timing={label:latencies[int(fraction*(len(latencies)-1))] for label,fraction in (('p50',.5),('p95',.95),('p99',.99),('maximum',1))}
    assert timing['maximum']<15 and timing['p95']<5,timing
    (evidence/'result.json').write_text(json.dumps({'result':'passed','owner_concurrency':10,'workflows':rounds*10,
        'requests':len(latencies),'timecards':len(all_cards),'earnings_total':str(rounds*10*14),
        'elapsed_seconds':perf_counter()-started,'request_seconds':timing,
        'scope':'Flask WSGI and real disposable PostgreSQL with ten stored owner sessions; provider sign-in, network/proxy and production limits excluded'},indent=2))
    print(f'Concurrent owner workflows passed: {evidence}',flush=True)
