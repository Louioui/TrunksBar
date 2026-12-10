"""Finite coverage state transitions through real sessions and PostgreSQL."""
from datetime import datetime,timedelta,timezone
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import secrets
from tempfile import mkdtemp
from time import monotonic,sleep
from hashlib import sha256
from uuid import uuid4

from flask import Flask
import psycopg

from staff_api import staff_api
from staff_auth import SupabaseOwnerAuth
from staff_repository import StaffRepository

def check_coverage_states(dsn):
    evidence=Path(mkdtemp(prefix='trunks-coverage-states-'))
    print(f'Coverage state evidence: {evidence}',flush=True)
    repo=StaffRepository(dsn+' user=trunks_staff_test_login',require_tls=False,pin_lookup_key=secrets.token_bytes(32))
    owner,organization,provider=uuid4(),uuid4(),uuid4()
    now=datetime.now(timezone.utc)
    with psycopg.connect(dsn) as db:
        db.execute('insert into auth.users values (%s)',(owner,))
        db.execute('insert into auth.sessions values (%s,%s)',(provider,owner))
        db.execute("insert into trunks_staff.organizations(id,name) values (%s,'Synthetic coverage states')",(organization,))
        db.execute("insert into trunks_staff.owner_users(id,organization_id,display_name) values (%s,%s,'Synthetic owner')",(owner,organization))
    owner_token='own_'+secrets.token_urlsafe(32)
    assert repo.create_owner_session(owner,provider,owner_token,now+timedelta(minutes=20))
    staff=[]
    for index,role in enumerate(('Security','Security','Security','Bartender')):
        employee=repo.create_employee(owner,f'TB-{9600+index}',f'Synthetic coverage state {index}',role)
        pin=str(796000+index)
        assert repo.reset_employee_pin(owner,employee,pin)
        credential=repo.sign_in_with_pin(pin,client_address=f'192.0.2.{index+10}')
        staff.append((employee,credential))
    original,replacement,alternate,wrong_role=staff
    app=Flask(__name__)
    app.register_blueprint(staff_api(SupabaseOwnerAuth('https://coverage-states.example.invalid','synthetic',repo),repo))
    client=app.test_client()
    checks=[]
    sequence=0
    def call(method,path,credential,body=None,expected=200):
        response=client.open('/api/staff/'+path,method=method,json=body,headers={'Authorization':'Bearer '+credential})
        assert response.status_code==expected,(method,path,response.status_code,response.json)
        assert response.headers['Cache-Control']=='private, no-store'
        checks.append({'method':method,'resource':path.split('?')[0],'status':response.status_code})
        return response.json
    def shift_for(employee=None,begins=None):
        nonlocal sequence
        sequence+=1
        shift=uuid4()
        start=begins or now+timedelta(days=3,hours=sequence*4)
        repo.assign_shift(owner,employee or original[0],shift,'Security',start,start+timedelta(hours=2))
        return shift,start
    def offer(shift,code='TB-9601',request=None,credential=None,expected=200):
        request=request or uuid4()
        call('POST','team/coverage',credential or original[1],{'shift_id':str(shift),'teammate_code':code,'request_id':str(request)},expected)
        return request
    def respond(request,accept=True,credential=None,expected=200):
        return call('POST',f'team/coverage/{request}/response',credential or replacement[1],{'accept':accept},expected)
    def decide(request,approve=True,expected=200):
        return call('POST',f'owner/coverage/{request}/decision',owner_token,{'approve':approve},expected)
    def withdraw(request,credential=None,expected=200):
        return call('POST',f'team/coverage/{request}/withdraw',credential or original[1],{'withdraw':True},expected)
    def state(shift,request):
        with psycopg.connect(dsn) as db:
            return db.execute('select s.employee_id,s.status,c.status from trunks_staff.schedules s join trunks_staff.coverage_requests c on c.schedule_id=s.id where s.id=%s and c.id=%s',(shift,request)).fetchone()
    def audits(request):
        with psycopg.connect(dsn) as db:
            return dict(db.execute('select action,count(*) from trunks_staff.audit_events where entity_id=%s group by action',(request,)).fetchall())
    cases=[]
    shift,_=shift_for()
    request=offer(shift)
    offer(shift,request=request)
    assert audits(request)=={'coverage_offered':1}
    worker=call('GET','team/status',replacement[1])
    assert next(row for row in worker['coverage'] if row['id']==str(request))['status']=='Offered'
    assert respond(request)['status']=='Accepted'
    respond(request)
    assert state(shift,request)==(original[0],'scheduled','Accepted')
    assert next(row for row in call('GET','owner/overview',owner_token)['coverage'] if row['id']==str(request))['status']=='Accepted'
    assert decide(request)['status']=='Approved'
    decide(request)
    assert state(shift,request)==(replacement[0],'scheduled','Approved')
    assert str(shift) in [row['id'] for row in call('GET','team/status',replacement[1])['schedules']]
    assert str(shift) not in [row['id'] for row in call('GET','team/status',original[1])['schedules']]
    respond(request,expected=409)
    decide(request,False,409)
    assert audits(request)=={'coverage_offered':1,'coverage_accepted':1,'coverage_approved':1}
    cases.append('offer/accept/owner approval visibility, idempotent replays and terminal reversal denials')
    shift,_=shift_for(); request=offer(shift)
    respond(request,False)
    respond(request,False)
    respond(request,True,expected=409)
    decide(request,expected=409)
    assert state(shift,request)==(original[0],'scheduled','Declined')
    assert audits(request)=={'coverage_offered':1,'coverage_declined':1}
    cases.append('declined offer cannot later be accepted or approved')
    shift,_=shift_for(); request=offer(shift)
    decide(request,False)
    respond(request,expected=409)
    assert state(shift,request)==(original[0],'scheduled','Denied')
    cases.append('owner denial before employee response leaves the original assignment')
    shift,_=shift_for(); request=offer(shift)
    decide(request)
    assert state(shift,request)==(replacement[0],'scheduled','Approved')
    cases.append('owner can decide an offered replacement before employee acceptance')
    shift,_=shift_for(); request=offer(shift)
    call('POST',f'owner/schedules/{shift}/change',owner_token,{'version':1,'cancel':True})
    respond(request,expected=409)
    decide(request,expected=409)
    assert state(shift,request)==(original[0],'cancelled','Cancelled')
    assert str(request) not in [row['id'] for row in call('GET','team/status',replacement[1])['coverage']]
    cases.append('cancelled shift removes its offer and rejects stale actions')
    shift,_=shift_for(); request=offer(shift)
    with psycopg.connect(dsn) as db:
        db.execute("update trunks_staff.schedules set starts_at=clock_timestamp()-interval '2 hours',ends_at=clock_timestamp()-interval '1 hour' where id=%s",(shift,))
    respond(request,expected=404)
    decide(request,expected=404)
    assert str(request) not in [row['id'] for row in call('GET','team/status',replacement[1])['coverage']]
    assert audits(request)=={'coverage_offered':1}
    expired=next(row for row in call('GET','team/status',original[1])['outgoing_coverage'] if row['id']==str(request))
    assert expired['expired'] is True and expired['can_withdraw'] is False
    assert next(row for row in call('GET','owner/overview',owner_token)['coverage'] if row['id']==str(request))['expired'] is True
    decide(request,False)
    cases.append('past shift cannot be accepted/approved and owner can clear its stale offer by denying it')
    shift,start=shift_for(); request=offer(shift)
    shift_for(replacement[0],start)
    respond(request,expected=409)
    decide(request,expected=409)
    assert state(shift,request)==(original[0],'scheduled','Offered')
    assert audits(request)=={'coverage_offered':1}
    decide(request,False)
    cases.append('overlapping replacement assignment prevents acceptance and approval without partial changes')
    shift,_=shift_for()
    for code in ('TB-9600','TB-9603','TB-9999'):
        offer(shift,code=code,expected=404)
    with psycopg.connect(dsn) as db:
        assert db.execute('select count(*) from trunks_staff.coverage_requests where schedule_id=%s',(shift,)).fetchone()==(0,)
    cases.append('self, wrong-role and unknown teammates cannot receive an offer')
    request=offer(shift)
    respond(request,credential=alternate[1],expected=404)
    assert audits(request)=={'coverage_offered':1}
    decide(request,False)
    cases.append('another valid teammate cannot answer a targeted offer')
    for accepted in (False,True):
        shift,_=shift_for(); request=offer(shift)
        outgoing=next(row for row in call('GET','team/status',original[1])['outgoing_coverage'] if row['id']==str(request))
        assert outgoing['can_withdraw'] is True
        withdraw(request,credential=replacement[1],expected=404)
        withdraw(request,credential=alternate[1],expected=404)
        withdraw(uuid4(),expected=404)
        if accepted: respond(request)
        assert withdraw(request)['status']=='Cancelled'
        assert withdraw(request)['status']=='Cancelled'
        offer(shift,request=request,expected=409)
        assert state(shift,request)==(original[0],'scheduled','Cancelled')
        expected_audits={'coverage_offered':1,'coverage_withdrawn':1}
        if accepted: expected_audits['coverage_accepted']=1
        assert audits(request)==expected_audits
        assert str(request) not in [row['id'] for row in call('GET','team/status',replacement[1])['coverage']]
        outgoing=next(row for row in call('GET','team/status',original[1])['outgoing_coverage'] if row['id']==str(request))
        assert outgoing['can_withdraw'] is False and outgoing['status']=='Cancelled'
        assert any(row['title']=='Coverage offer withdrawn' for row in call('GET','team/status',replacement[1])['notifications'])
        assert any(row['title']=='Coverage offer withdrawn' for row in call('GET','owner/overview',owner_token)['updates'])
        respond(request,expected=409); decide(request,expected=409)
        with psycopg.connect(dsn) as db:
            notices=db.execute("select id,employee_id,recipient_owner_id from trunks_staff.notifications where related_coverage_request_id=%s and type='coverage_withdrawn'",(request,)).fetchall()
            assert len(notices)==3
            assert {(row[1],row[2]) for row in notices}=={(original[0],None),(replacement[0],None),(None,owner)}
            recipient_notice=next(str(row[0]) for row in notices if row[1]==replacement[0])
            owner_notice=next(str(row[0]) for row in notices if row[2]==owner)
        assert recipient_notice in {row['id'] for row in call('GET','team/status',replacement[1])['notifications']}
        assert owner_notice in {row['id'] for row in call('GET','owner/overview',owner_token)['updates']}
        cases.append('sender withdraws '+('accepted' if accepted else 'offered')+' request with one audit/notice set, replays and no transfer')
    for outcome in ('approved','declined','denied','owner_cancelled'):
        shift,_=shift_for(); request=offer(shift)
        if outcome=='approved': decide(request)
        elif outcome=='declined': respond(request,False)
        elif outcome=='denied': decide(request,False)
        else: call('POST',f'owner/schedules/{shift}/change',owner_token,{'version':1,'cancel':True})
        before=state(shift,request); before_audits=audits(request)
        withdraw(request,expected=409)
        assert state(shift,request)==before and audits(request)==before_audits
    cases.append('sender cannot withdraw approved/declined/denied or owner-cancelled terminal states')
    shift,_=shift_for(); request=offer(shift)
    with ThreadPoolExecutor(max_workers=1) as executor, psycopg.connect(dsn,autocommit=True) as observer:
        with psycopg.connect(dsn) as holding:
            holding.execute('select id from trunks_staff.owner_users where id=%s for update',(owner,))
            observer.execute("update trunks_staff.employee_sessions set expires_at=clock_timestamp()+interval '2 seconds' where token_hash=%s",(sha256(original[1].encode()).digest(),))
            pending=executor.submit(withdraw,request,expected=401)
            deadline=monotonic()+3
            while monotonic()<deadline:
                if observer.execute('select exists(select 1 from pg_stat_activity where %s=any(pg_blocking_pids(pid)))',(holding.info.backend_pid,)).fetchone()[0]:break
                sleep(.01)
            else:raise AssertionError('Withdrawal did not wait for the held notification owner key')
            assert observer.execute('select expires_at>clock_timestamp() from trunks_staff.employee_sessions where token_hash=%s',(sha256(original[1].encode()).digest(),)).fetchone()==(True,)
            while observer.execute('select expires_at>clock_timestamp() from trunks_staff.employee_sessions where token_hash=%s',(sha256(original[1].encode()).digest(),)).fetchone()==(True,):
                assert monotonic()<deadline,'Session did not expire within the test deadline'
                sleep(.02)
        pending.result(timeout=10)
    assert state(shift,request)==(original[0],'scheduled','Offered')
    assert audits(request)=={'coverage_offered':1}
    original=(original[0],repo.sign_in_with_pin('796000',client_address='192.0.2.99'))
    assert original[1]
    decide(request,False)
    cases.append('session expiry while waiting for an owner key denies withdrawal without partial state or audit')
    shift,_=shift_for(); request=offer(shift)
    assert repo.deactivate_employee(owner,replacement[0])
    respond(request,expected=401)
    decide(request,expected=409)
    assert state(shift,request)==(original[0],'scheduled','Offered')
    decide(request,False)
    cases.append('disabled recipient session and owner approval cannot transfer a shift')
    with psycopg.connect(dsn) as db:
        assert db.execute('select count(*) from trunks_staff.timecards where organization_id=%s',(organization,)).fetchone()==(0,)
        assert db.execute('select count(*) from trunks_staff.tip_reports where organization_id=%s',(organization,)).fetchone()==(0,)
    (evidence/'result.json').write_text(json.dumps({'result':'passed','cases':cases,'requests':len(checks),'checks':checks,
        'scope':'Real local WSGI/API and restricted PostgreSQL repository with stored sessions; employee/owner visibility checked via their API views, not browser rendering'},indent=2))
    print(f'Passed {len(cases)} coverage state groups and {len(checks)} API requests.',flush=True)
