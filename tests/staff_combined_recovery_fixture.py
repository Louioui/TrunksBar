"""Barrier-started backup/CSV/PDF/correction/checkout in a disposable cluster.

Provider login alone is stubbed. Reports, punches, corrections and backup data
use real HTTP routes, restricted database sessions and actual pg_dump/restore.
"""

from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
import secrets
import subprocess
from tempfile import mkdtemp
from threading import Barrier, Thread
from time import monotonic
from urllib.request import Request, urlopen
from uuid import uuid4

from flask import Flask, send_from_directory
from playwright.sync_api import sync_playwright
import psycopg
from pypdf import PdfReader

from staff_api import staff_api
from staff_auth import SupabaseOwnerAuth
from staff_reports import PACIFIC, timecards_csv, write_weekly_csv
from staff_repository import StaffRepository
from staff_restore_fixture import initialize_target, SESSION_TABLES
from staff_soak_fixture import QuietHandler
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[1]


def check_combined_recovery(socket, repetitions=100):
    assert socket.startswith('/tmp/trunks-pg-check.') and 1 <= repetitions <= 100
    source = f'host={socket} dbname=postgres'
    target = f'host={socket} dbname=staff_restore'
    evidence = Path(mkdtemp(prefix='trunks-combined-recovery-'))
    print(f'Combined recovery evidence: {evidence}', flush=True)
    repository = StaffRepository(source+' user=trunks_staff_test_login', require_tls=False,
                                 pin_lookup_key=secrets.token_bytes(32))
    owner, organization, auth_session = uuid4(), uuid4(), uuid4()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    with psycopg.connect(source) as db:
        db.execute('insert into auth.users values (%s)', (owner,))
        db.execute('insert into auth.sessions values (%s,%s)', (auth_session, owner))
        db.execute("insert into trunks_staff.organizations(id,name) values (%s,'Synthetic combined recovery')", (organization,))
        db.execute("insert into trunks_staff.owner_users(id,organization_id,display_name) values (%s,%s,'Synthetic owner')", (owner, organization))
        users = db.execute('select id from auth.users').fetchall()
    initialize_target(socket, target, users)
    bartender = repository.create_employee(owner, 'TB-9601', 'Combined bartender', 'Bartender')
    barback = repository.create_employee(owner, 'TB-9602', 'Combined barback', 'Barback')
    assert repository.reset_employee_pin(owner, bartender, '796001')
    assert repository.reset_employee_pin(owner, barback, '796002')
    worker = repository.sign_in_with_pin('796001', client_address='192.0.2.96')
    card = repository.punch_with_session(worker)
    assert repository.punch_with_session(worker, timecard_id=card,
        pos_tips=Decimal('12.25'), cash_tips=Decimal('3.50')) == card
    original, end = now-timedelta(hours=2), now-timedelta(hours=1)
    with psycopg.connect(source) as db:
        db.execute('update trunks_staff.timecards set clock_in_at=%s,clock_out_at=%s where id=%s', (original,end,card))
    token = 'own_'+secrets.token_urlsafe(32)
    assert repository.create_owner_session(owner,auth_session,token,now+timedelta(hours=1))
    archive, _ = write_weekly_csv(repository,owner,evidence/'private-archives',
        today=now.astimezone(PACIFIC).date()+timedelta(days=7))
    archive_hash = sha256(archive.read_bytes()).hexdigest()
    app = Flask(__name__,template_folder=str(ROOT/'templates'))
    app.register_blueprint(staff_api(SupabaseOwnerAuth('https://combined.example.invalid','synthetic',repository),repository))

    @app.get('/<path:path>')
    def assets(path):
        if path in ('style.css','supabase-owner.css','supabase-owner.js'):
            return send_from_directory(ROOT,path)
        if path.startswith('assets/'):
            return send_from_directory(ROOT/'assets',path[7:])
        return ('',204) if path=='favicon.ico' else ('',404)

    server = make_server('127.0.0.1',0,app,threaded=True,request_handler=QuietHandler)
    thread = Thread(target=server.serve_forever,daemon=True)
    thread.start()
    origin = f'http://127.0.0.1:{server.server_port}'
    errors, intervals, snapshots = [], [], []

    def request(path, body=None, credential=token):
        headers={'Authorization':'Bearer '+credential}
        if body is not None:
            headers['Content-Type']='application/json'
        req=Request(origin+'/api/staff/'+path,headers=headers,
                    data=json.dumps(body).encode() if body is not None else None)
        with urlopen(req,timeout=20) as response:
            assert response.status==200
            return json.loads(response.read())

    def verify_csv(content, number):
        rows=list(csv.DictReader(StringIO(content.lstrip('\ufeff'))))
        assert len(rows)==number+1
        anchor=next(row for row in rows if row['Employee ID']=='TB-9601')
        assert Decimal(anchor['POS tips'])==Decimal('12.25')
        assert Decimal(anchor['Cash tips'])==Decimal('3.50')
        assert int(anchor['Elapsed seconds']) in (3600+(number-1)*60,3600+number*60)
        reports=[row for row in rows if row['Employee ID']=='TB-9602']
        assert sum(bool(row['Clock out (Pacific)']) for row in reports) in (number-1,number)
        assert all(row['Barback earnings'] in ('','1.25') for row in reports)
        return rows

    try:
        with sync_playwright() as p, ThreadPoolExecutor(max_workers=4) as workers:
            browser=p.chromium.launch(channel='chrome',headless=True)
            page=browser.new_page(viewport={'width':1180,'height':850})
            page.on('pageerror',lambda error:errors.append(str(error)))
            page.on('console',lambda entry:errors.append(entry.text) if entry.type=='error' else None)
            page.route('**/api/staff/owner/sign-in',lambda route:route.fulfill(json={'token':token}))
            page.goto(origin+'/api/staff/owner/console')
            page.locator('#owner-login [name=email]').fill('synthetic@example.invalid')
            page.locator('#owner-login [name=password]').fill('synthetic provider login')
            page.locator('#owner-login button').click()
            page.wait_for_selector('#owner-dashboard:not([hidden])')
            for number in range(1,repetitions+1):
                employee_token=request('team/sign-in',{'pin':'796002'})['token']
                opened=request('team/clock-in',{},employee_token)['timecard_id']
                barrier=Barrier(5,timeout=15)
                dump=evidence/'latest-private-backup.dump'
                dump.touch(mode=0o600)
                times={}

                def run(name,action):
                    barrier.wait()
                    started=monotonic()
                    result=action()
                    times[name]={'started':started,'finished':monotonic()}
                    return result

                def backup():
                    subprocess.run(['pg_dump','-h',socket,'-d','postgres','--schema=trunks_staff','--format=custom',
                        *(f'--exclude-table-data=trunks_staff.{table}' for table in SESSION_TABLES),'-f',str(dump)],
                        check=True,capture_output=True,timeout=30)

                def correction():
                    return request(f'owner/timecards/{card}/correction',{
                        'original_in':(original-timedelta(minutes=number-1)).isoformat(),'original_out':end.isoformat(),
                        'corrected_in':(original-timedelta(minutes=number)).isoformat(),'corrected_out':end.isoformat(),
                        'reason':f'Combined recovery correction {number}'})

                tasks={
                    'backup':workers.submit(run,'backup',backup),
                    'csv':workers.submit(run,'csv',lambda:request('owner/timecards?include_csv=1')),
                    'correction':workers.submit(run,'correction',correction),
                    'checkout':workers.submit(run,'checkout',lambda:request(f'team/clock-out/{opened}',
                        {'barback_earnings':'1.25'},employee_token)),
                }
                barrier.wait()
                pdf_start=monotonic()
                with page.expect_response(lambda response:'/owner/timecards?' in response.url) as captured:
                    page.locator('#owner-timecard-filter button[type=submit]').click()
                payload=captured.value.json()
                page.wait_for_function('n => document.querySelectorAll("#owner-timecards tr").length===n',arg=number+1)
                rows=verify_csv(payload['csv'],number)
                seconds=sum(int(row['Elapsed seconds'] or '0') for row in rows)
                hours_text=f'{seconds//3600}h {(seconds//60)%60:02d}m'
                if seconds%60:
                    hours_text+=f' {seconds%60:02d}s'
                barback_sum=sum((Decimal(row['Barback earnings'] or '0') for row in rows),Decimal(0))
                assert page.locator('#owner-summary-hours').inner_text()==hours_text
                assert page.locator('#owner-summary-pos').inner_text()=='$12.25'
                assert page.locator('#owner-summary-cash').inner_text()=='$3.50'
                assert page.locator('#owner-summary-barback').inner_text()==f'${barback_sum:,.2f}'
                page.emulate_media(media='print')
                page.evaluate("dispatchEvent(new Event('beforeprint'))")
                data=page.pdf(format='Letter',landscape=True,print_background=True)
                page.emulate_media(media='screen')
                times['pdf']={'started':pdf_start,'finished':monotonic()}
                reader=PdfReader(BytesIO(data))
                text=' '.join(' '.join(part.extract_text() for part in reader.pages).split())
                assert all(part.extract_text().strip() for part in reader.pages)
                assert text.count('Combined bartender')==1 and text.count('Combined barback')==number
                assert '12.25' in text and '3.50' in text and 'Corrected' in text
                # Compare the rendered PDF summary to this exact browser response,
                # rather than a later request that could contain a newer snapshot.
                assert f'{barback_sum:,.2f}' in text and hours_text in text
                for name,future in tasks.items():
                    result=future.result(timeout=35)
                    if name=='csv':
                        verify_csv(result['csv'],number)
                assert max(value['started'] for value in times.values())-min(value['started'] for value in times.values())<2
                assert min(value['finished'] for value in times.values())>max(value['started'] for value in times.values()),'The five measured operations did not actually overlap'
                intervals.append({'round':number,'operations':times})
                request('team/sign-out',{},employee_token)
                subprocess.run(['pg_restore','-h',socket,'-d','staff_restore','--clean','--if-exists',
                    '--single-transaction','--exit-on-error',str(dump)],check=True,capture_output=True,timeout=30)
                with psycopg.connect(target) as db:
                    corrected_in,restored_end=db.execute('select clock_in_at,clock_out_at from trunks_staff.timecards where id=%s',(card,)).fetchone()
                    count=db.execute("select count(*) from trunks_staff.audit_events where entity_id=%s and action='timecard_corrected'",(card,)).fetchone()[0]
                    assert count in (number-1,number) and corrected_in==original-timedelta(minutes=count) and restored_end==end
                    closed=db.execute('select clock_out_at is not null from trunks_staff.timecards where id=%s',(opened,)).fetchone()[0]
                    tips=db.execute('select barback_earnings from trunks_staff.tip_reports where timecard_id=%s',(opened,)).fetchall()
                    assert tips==([(Decimal('1.25'),)] if closed else [])
                    assert db.execute('select count(*) from trunks_staff.owner_sessions').fetchone()==(0,)
                    assert db.execute('select count(*) from trunks_staff.employee_sessions').fetchone()==(0,)
                    assert db.execute('select count(*) from trunks_staff.timecards where organization_id=%s',(organization,)).fetchone()==(number+1,)
                    assert db.execute('select count(*) from trunks_staff.tip_reports where organization_id=%s',(organization,)).fetchone()==(number+(1 if closed else 0),)
                    snapshots.append({'round':number,'corrections':count,'checkout_included':closed})
                assert sha256(archive.read_bytes()).hexdigest()==archive_hash
                with psycopg.connect(source) as db:
                    assert db.execute('select count(*) from trunks_staff.timecards where organization_id=%s and clock_out_at is null',(organization,)).fetchone()==(0,)
                    assert db.execute("select count(*) from trunks_staff.audit_events where entity_id=%s and action='timecard_corrected'",(card,)).fetchone()==(number,)
                assert not errors,errors
                if number%10==0:
                    print(f'Five-way recovery overlap: {number}/{repetitions} passed.',flush=True)
            (evidence/'latest-ledger.pdf').write_bytes(data)
            browser.close()
        result={'result':'passed','five_way_rounds':repetitions,'actual_overlap_verified':True,
                'independent_csv_values_checked':True,'pdf_row_counts_hours_earnings_match_browser_snapshot':True,
                'restored_snapshot_atomicity':True,'completed_archive_preserved':True,
                'archive_sha256':archive_hash,'browser_errors':errors,'snapshot_outcomes':snapshots,
                'scope':'Local PostgreSQL, real HTTP and Chromium; provider browser sign-in alone stubbed'}
        (evidence/'intervals.json').write_text(json.dumps(intervals,indent=2))
        (evidence/'result.json').write_text(json.dumps(result,indent=2))
        print(json.dumps({key:value for key,value in result.items() if key!='snapshot_outcomes'}),flush=True)
    except BaseException as error:
        (evidence/'result.json').write_text(json.dumps({'result':'failed','error_type':type(error).__name__,
            'completed_rounds':len(snapshots)}))
        raise
    finally:
        server.shutdown()
        thread.join(timeout=5)
