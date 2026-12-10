"""Actual disposable PostgreSQL role/resource checks; no identity mocks."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import secrets
from tempfile import mkdtemp
from uuid import uuid4

from flask import Flask
import psycopg

from staff_api import staff_api
from staff_auth import SupabaseOwnerAuth
from staff_repository import StaffRepository


def check_authorization_matrix(dsn):
    evidence=Path(mkdtemp(prefix='trunks-authorization-matrix-'))
    print(f'Authorization evidence: {evidence}',flush=True)
    repo=StaffRepository(dsn+' user=trunks_staff_test_login',require_tls=False,pin_lookup_key=secrets.token_bytes(32))
    now=datetime.now(timezone.utc)
    tenants=[]
    for index in range(2):
        owner,organization,provider=uuid4(),uuid4(),uuid4()
        with psycopg.connect(dsn) as db:
            db.execute('insert into auth.users values (%s)',(owner,))
            db.execute('insert into auth.sessions values (%s,%s)',(provider,owner))
            db.execute('insert into trunks_staff.organizations(id,name) values (%s,%s)',(organization,f'Synthetic matrix business {index}'))
            db.execute('insert into trunks_staff.owner_users(id,organization_id,display_name) values (%s,%s,%s)',(owner,organization,f'Synthetic matrix owner {index}'))
        token='own_'+secrets.token_urlsafe(32)
        assert repo.create_owner_session(owner,provider,token,now+timedelta(minutes=20))
        staff=[]
        for number,role in enumerate(('Bartender','Barback','Security')):
            employee=repo.create_employee(owner,f'TB-{9700+index*10+number}',f'Synthetic matrix {index} {role}',role)
            pin=str(797000+index*10+number)
            assert repo.reset_employee_pin(owner,employee,pin)
            worker_token=repo.sign_in_with_pin(pin,client_address=f'192.0.2.{index*10+number+1}')
            staff.append((employee,worker_token,role))
        shift=uuid4()
        repo.assign_shift(owner,staff[2][0],shift,'Security',now+timedelta(days=2),now+timedelta(days=2,hours=2))
        tenants.append((owner,organization,token,staff,shift))
    owner,organization,token,staff,shift=tenants[0]
    other_owner,other_org,other_token,other_staff,other_shift=tenants[1]
    app=Flask(__name__)
    app.register_blueprint(staff_api(SupabaseOwnerAuth('https://matrix.example.invalid','synthetic',repo),repo,weekly_archive_dir=evidence/'archives'))
    client=app.test_client()
    checks=[]
    def call(method,path,credential=None,body=None,expected=(200,)):
        response=client.open('/api/staff/'+path,method=method,json=body,
            headers={'Authorization':'Bearer '+credential} if credential else {})
        assert response.status_code in expected,(method,path,response.status_code,response.json)
        assert response.headers['Cache-Control']=='private, no-store'
        assert 'noindex' in response.headers['X-Robots-Tag']
        text=response.get_data(as_text=True)
        assert not any(value in text for value in ('pin_hash','pin_lookup','token_hash','setup_code_hash','Traceback','SELECT ','postgresql://'))
        if response.status_code>=400:
            assert not any(str(employee) in text or f'Synthetic matrix {index}' in text
                           for index,group in enumerate((staff,other_staff)) for employee,_,_ in group)
        checks.append({'method':method,'resource':path.split('?')[0],'status':response.status_code})
        return response.json
    own_card=call('POST','team/clock-in',staff[0][1],{})['timecard_id']
    other_card=call('POST','team/clock-in',other_staff[0][1],{})['timecard_id']
    original=repo.owner_overview(owner)['employees'][0]
    correction={'original_in':now.isoformat(),'original_out':None,'corrected_in':(now-timedelta(hours=2)).isoformat(),
                'corrected_out':(now-timedelta(hours=1)).isoformat(),'reason':'Synthetic cross-account denial'}
    owner_routes=[('GET','owner/overview',None),('GET','owner/support-status',None),
        ('GET','owner/timecards?include_csv=1',None),('GET','owner/weekly-csv',None),
        ('GET','owner/weekly-csv/2026-11-30',None),('GET','owner/weekly-exports',None),
        ('POST','owner/weekly-exports/2026-11-30/retry',{}),('POST','owner/updates/clear',{}),
        ('POST','owner/employees',{'employee_code':'TB-9799','full_name':'Synthetic forbidden','role':'Security'}),
        ('POST',f'owner/employees/{staff[0][0]}/pin',{'pin':'799876','access_version':original['access_version']}),
        ('POST',f'owner/employees/{staff[0][0]}/setup-code',{'access_version':original['access_version']}),
        ('POST',f'owner/employees/{staff[0][0]}/deactivate',{}),
        ('POST',f'owner/timecards/{own_card}/correction',correction),
        ('POST',f'owner/schedules/{shift}/change',{'version':1,'cancel':True}),
        ('POST',f'owner/coverage/{uuid4()}/decision',{'approve':True}),
        ('POST','owner/schedules',{'employee_id':str(staff[0][0]),'shift_id':str(uuid4()),'role':'Bartender',
                                 'starts_at':(now+timedelta(days=4)).isoformat(),'ends_at':(now+timedelta(days=4,hours=2)).isoformat()})]
    for credential in (None,*[entry[1] for entry in staff],*['own_'+secrets.token_urlsafe(32)]):
        for method,path,body in owner_routes:
            call(method,path,credential,body,(401,))
    for valid_token,owned,forbidden in ((token,staff,other_staff),(other_token,other_staff,staff)):
        overview=call('GET','owner/overview',valid_token)
        assert {row['id'] for row in overview['employees']}=={str(entry[0]) for entry in owned}
        assert overview['owner']['id']==str(owner if valid_token==token else other_owner)
        assert not {str(entry[0]) for entry in forbidden}.intersection(row['id'] for row in overview['employees'])
        report=call('GET',f'owner/timecards?employee_id={forbidden[0][0]}&include_csv=1',valid_token)
        assert report['timecards']==[] and report['csv'] is None
        call('POST',f'owner/employees/{forbidden[0][0]}/deactivate',valid_token,{},(404,))
        call('POST',f'owner/timecards/{other_card if valid_token==token else own_card}/correction',valid_token,correction,(404,))
        call('POST',f'owner/schedules/{other_shift if valid_token==token else shift}/change',valid_token,{'version':1,'cancel':True},(404,))
    # Seed legitimate same-role offers in both businesses, then ask for status
    # with forged employee/business query parameters. Only the actual sender
    # may see their outgoing list; the intended recipient sees the incoming
    # offer and unrelated peers/businesses see neither.
    coverage_ids=[]
    recipients=[]
    for index,(business_owner,business,_,people,business_shift) in enumerate(tenants):
        recipient=repo.create_employee(business_owner,f'TB-{9780+index}',f'Synthetic coverage recipient {index}','Security')
        pin=str(798200+index)
        assert repo.reset_employee_pin(business_owner,recipient,pin)
        recipient_token=repo.sign_in_with_pin(pin,client_address=f'192.0.2.{80+index}')
        request=uuid4()
        assert repo.employee_coverage(people[2][1],request,shift_id=business_shift,teammate_code=f'TB-{9780+index}')==request
        coverage_ids.append(str(request));recipients.append(recipient_token)
    for index,(_,_,_,people,_) in enumerate(tenants):
        sender=call('GET',f'team/status?employee_id={other_staff[0][0]}&organization_id={other_org}',people[2][1])
        assert [row['id'] for row in sender['outgoing_coverage']]==[coverage_ids[index]]
        assert sender['outgoing_coverage'][0]['offered_to']==f'Synthetic coverage recipient {index}'
        recipient=call('GET','team/status',recipients[index])
        assert recipient['outgoing_coverage']==[]
        assert [row['id'] for row in recipient['coverage']]==[coverage_ids[index]]
        peer=call('GET','team/status',people[0][1])
        assert peer['outgoing_coverage']==[] and peer['coverage']==[]
        path=f'team/coverage/{coverage_ids[index]}/withdraw'
        for credential,expected in ((None,401),(token,401),(other_token,401),
                                    (recipients[index],404),(people[0][1],404),
                                    (tenants[1-index][3][2][1],404)):
            call('POST',path,credential,{'withdraw':True,'employee_id':str(people[2][0]),
                                      'organization_id':str(tenants[index][1])},(expected,))
    for worker,worker_token,_ in staff:
        state=call('GET',f'team/status?employee_id={other_staff[0][0]}&organization_id={other_org}',worker_token)
        assert state['employee_id']==str(worker)
        call('POST',f'team/clock-out/{other_card}',worker_token,{'pos_tips':'0','cash_tips':'0'},(404,))
        call('GET','team/status',token,expected=(401,))
    with psycopg.connect(dsn) as db:
        db.execute("update trunks_staff.employee_sessions set created_at=clock_timestamp()-interval '2 hours',expires_at=clock_timestamp()-interval '1 hour' where token_hash=%s",(sha256(staff[0][1].encode()).digest(),))
        db.execute("update trunks_staff.owner_sessions set expires_at=clock_timestamp()-interval '1 second' where token_hash=%s",(sha256(token.encode()).digest(),))
    call('GET','team/status',staff[0][1],expected=(401,))
    call('POST','team/clock-out/'+own_card,staff[0][1],{'pos_tips':'0','cash_tips':'0'},(401,))
    call('POST',f'team/coverage/{coverage_ids[0]}/withdraw',staff[0][1],{'withdraw':True},(401,))
    for method,path,body in owner_routes:
        call(method,path,token,body,(401,))
    assert repo.deactivate_employee(other_owner,other_staff[0][0])
    call('GET','team/status',other_staff[0][1],expected=(401,))
    call('POST','team/clock-in',other_staff[0][1],{},(401,))
    assert repo.deactivate_employee(other_owner,other_staff[2][0])
    call('POST',f'team/coverage/{coverage_ids[1]}/withdraw',other_staff[2][1],{'withdraw':True},(401,))
    with psycopg.connect(dsn) as db:
        assert db.execute('select count(*) from trunks_staff.tip_reports where organization_id in (%s,%s)',(organization,other_org)).fetchone()==(0,)
        assert db.execute('select count(*) from trunks_staff.audit_events where organization_id in (%s,%s) and action=\'timecard_corrected\'',(organization,other_org)).fetchone()==(0,)
        assert db.execute('select count(*) from trunks_staff.timecards where organization_id in (%s,%s)',(organization,other_org)).fetchone()==(2,)
        assert db.execute("select count(*) from trunks_staff.audit_events where organization_id in (%s,%s) and action='coverage_withdrawn'",(organization,other_org)).fetchone()==(0,)
        assert db.execute("select count(*) from trunks_staff.coverage_requests where id=any(%s::uuid[]) and status='Offered'",(coverage_ids,)).fetchone()==(2,)
    (evidence/'result.json').write_text(json.dumps({'result':'passed','checks':checks,'count':len(checks),
        'scope':'Actual local Flask routes with real PostgreSQL owner/employee sessions and two isolated businesses; hosted Auth/provider and deployment not tested'},indent=2))
    print(f'Passed {len(checks)} role/resource checks.',flush=True)
