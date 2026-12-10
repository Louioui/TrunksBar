"""Coverage conflicts against the real schema in disposable PostgreSQL."""

import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import mkdtemp
from threading import Barrier
from time import monotonic, sleep
from uuid import UUID, uuid4

import psycopg
from flask import Flask

from staff_api import staff_api
from staff_auth import SupabaseOwnerAuth
from staff_repository import StaffRepository


def check_coverage_races(dsn, repetitions=100):
    assert 1 <= repetitions <= 1000
    repository = StaffRepository(dsn + " user=trunks_staff_test_login", require_tls=False,
                                 pin_lookup_key=secrets.token_bytes(32))
    owner, organization = uuid4(), uuid4()
    start = datetime.now(timezone.utc) + timedelta(days=10)
    with psycopg.connect(dsn) as connection:
        connection.execute("insert into auth.users values (%s)", (owner,))
        connection.execute("insert into trunks_staff.organizations(id,name) values (%s,'Synthetic coverage')", (organization,))
        connection.execute("insert into trunks_staff.owner_users(id,organization_id,display_name) values (%s,%s,'Synthetic owner')",
                           (owner, organization))
    original = repository.create_employee(owner, "TB-8801", "Synthetic original", "Security")
    replacement = repository.create_employee(owner, "TB-8802", "Synthetic replacement", "Security")
    assert repository.reset_employee_pin(owner, replacement, "788002")
    token = repository.sign_in_with_pin("788002", client_address="192.0.2.88")
    assert token
    app = Flask(__name__)
    owner_token=None
    owner_session_created=0
    def owner_credential():
        nonlocal owner_token,owner_session_created
        if owner_token is None or monotonic()-owner_session_created>600:
            provider=uuid4()
            with psycopg.connect(dsn) as connection:
                connection.execute('insert into auth.sessions values (%s,%s)',(provider,owner))
            renewed='own_'+secrets.token_urlsafe(32)
            assert repository.create_owner_session(owner,provider,renewed,datetime.now(timezone.utc)+timedelta(minutes=20))
            if owner_token:repository.revoke_owner_session(owner_token)
            owner_token=renewed
            owner_session_created=monotonic()
        return owner_token
    first_owner_credential=owner_credential()
    assert owner_credential()==first_owner_credential
    owner_session_created=monotonic()-601
    renewed_owner_credential=owner_credential()
    assert renewed_owner_credential!=first_owner_credential
    assert repository.resolve_owner_session(renewed_owner_credential)==(owner,organization)
    assert repository.resolve_owner_session(first_owner_credential) is None
    renewal_evidence=Path(mkdtemp(prefix='trunks-coverage-owner-renewal-'))
    (renewal_evidence/'result.json').write_text(json.dumps({'result':'passed','fresh_provider_sessions':2,
        'old_application_session_revoked':True,'new_application_session_resolved':True,
        'scope':'Real local stored owner credentials; fixture renewal age advanced by601seconds without waiting; no hosted provider login or real credential values in evidence.'},indent=2))
    print(f'Coverage owner renewal evidence: {renewal_evidence}',flush=True)
    app.register_blueprint(staff_api(SupabaseOwnerAuth('https://coverage-races.example.invalid','synthetic',repository),repository))

    def query(sql, args):
        # Employee responses cross the real Flask authorization/session path;
        # owner operations use the restricted database backend role below.
        if "respond_to_coverage" in sql:
            _, request = args
            accept = "true" in sql
            result = app.test_client().post(
                f"/api/staff/team/coverage/{request}/response", json={"accept": accept},
                headers={"Authorization": "Bearer " + token},
            )
            assert result.status_code in (200, 404, 409), (result.status_code, result.json)
            return ("ok", result.json["status"]) if result.status_code == 200 else ("P0001", None)
        try:
            return "ok", repository._scalar(sql, args)
        except psycopg.DatabaseError as error:
            return error.sqlstate, None

    def fixture(index):
        shift, request = uuid4(), uuid4()
        begins = start + timedelta(hours=2 * index)
        repository.assign_shift(owner, original, shift, "Security", begins, begins + timedelta(hours=1))
        repository._scalar("select trunks_staff.offer_coverage(%s,%s,'TB-8802',%s)", (original, shift, request))
        return shift, request

    # A shift change and employee response must use a consistent lock order.
    shift, request = fixture(0)
    with ThreadPoolExecutor(max_workers=1) as executor, psycopg.connect(dsn, autocommit=True) as observer:
        with psycopg.connect(dsn) as editing:
            editing.execute("select id from trunks_staff.schedules where id = %s for update", (shift,))
            pending = executor.submit(query, "select trunks_staff.respond_to_coverage(%s,%s,true)", (replacement, request))
            deadline = monotonic() + 3
            while monotonic() < deadline:
                if observer.execute("select exists(select 1 from pg_stat_activity where %s = any(pg_blocking_pids(pid)))",
                                    (editing.info.backend_pid,)).fetchone()[0]:
                    break
                sleep(.01)
            else:
                raise AssertionError("Coverage response did not wait for the held schedule lock")
            editing.execute("select trunks_staff.change_shift(%s,%s,1,true)", (owner, shift))
        response = pending.result(timeout=10)
        assert response[0] in ("P0001", "P0002"), response
    print("Held schedule cancellation and waiting employee response completed without deadlock.", flush=True)

    # Reverse the held-lock order: a response already owns the schedule's share
    # lock while an owner waits to cancel it. The response must still be able to
    # insert its owner notification's foreign key without a lock cycle.
    probe=Path(mkdtemp(prefix='trunks-coverage-owner-lock-'))
    print(f'Owner notification lock evidence: {probe}',flush=True)
    shift,request=fixture(-1)
    try:
        with ThreadPoolExecutor(max_workers=1) as executor, psycopg.connect(dsn,autocommit=True) as observer:
            with psycopg.connect(dsn+' user=trunks_staff_test_login') as responding:
                responding.execute('select id from trunks_staff.schedules where id=%s for share',(shift,))
                pending=executor.submit(query,'select trunks_staff.change_shift(%s,%s,1,true)',(owner,shift))
                deadline=monotonic()+3
                while monotonic()<deadline:
                    if observer.execute('select exists(select 1 from pg_stat_activity where %s=any(pg_blocking_pids(pid)))',(responding.info.backend_pid,)).fetchone()[0]: break
                    sleep(.01)
                else: raise AssertionError('Owner cancellation did not wait for the held schedule share lock')
                assert responding.execute('select trunks_staff.respond_to_coverage(%s,%s,true)',(replacement,request)).fetchone()==('Accepted',)
            decision=pending.result(timeout=10)
            assert decision[0]=='ok',decision
        with psycopg.connect(dsn) as connection:
            assert connection.execute('select c.status,s.status from trunks_staff.coverage_requests c join trunks_staff.schedules s on s.id=c.schedule_id where c.id=%s',(request,)).fetchone()==('Cancelled','cancelled')
        (probe/'result.json').write_text(json.dumps({'result':'passed','scope':'Held schedule share lock, actual waiting owner cancellation and recipient response including owner notification FK; exact final cancellation state.'},indent=2))
    except Exception as error:
        (probe/'result.json').write_text(json.dumps({'result':'failed','error_type':type(error).__name__,'sqlstate':getattr(error,'sqlstate',None),'detail':str(error)},indent=2))
        raise

    def race(left, right):
        barrier = Barrier(2, timeout=5)

        def run(operation):
            barrier.wait()
            return query(*operation)

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(run, operation) for operation in (left, right)]
            return [future.result(timeout=10) for future in futures]

    for index in range(1, repetitions + 1):
        for family in range(3):
            shift, request = fixture(index * 3 + family)
            if family == 0:
                results = race(("select trunks_staff.respond_to_coverage(%s,%s,true)", (replacement, request)),
                               ("select trunks_staff.respond_to_coverage(%s,%s,false)", (replacement, request)))
            elif family == 1:
                repository._scalar("select trunks_staff.respond_to_coverage(%s,%s,true)", (replacement, request))
                results = race(("select trunks_staff.decide_coverage(%s,%s,true)", (owner, request)),
                               ("select trunks_staff.decide_coverage(%s,%s,false)", (owner, request)))
            else:
                results = race(("select trunks_staff.respond_to_coverage(%s,%s,true)", (replacement, request)),
                               ("select trunks_staff.change_shift(%s,%s,1,true)", (owner, shift)))
            assert all(result[0] in ("ok", "P0001", "P0002") for result in results), results
            if family < 2:
                assert sum(result[0] == "ok" for result in results) == 1, results
            else:
                assert results[1][0] == "ok", results
            with psycopg.connect(dsn) as connection:
                state, assigned, status = connection.execute(
                    "select c.status,s.employee_id,s.status from trunks_staff.coverage_requests c "
                    "join trunks_staff.schedules s on s.id=c.schedule_id where c.id=%s", (request,),
                ).fetchone()
                if family == 0:
                    assert state in ("Accepted", "Declined") and assigned == original
                elif family == 1:
                    assert state in ("Approved", "Denied")
                    assert assigned == (replacement if state == "Approved" else original)
                else:
                    assert state == "Cancelled" and status == "cancelled" and assigned == original
                audit = dict(connection.execute(
                    "select action,count(*) from trunks_staff.audit_events where entity_id=%s group by action", (request,),
                ).fetchall())
                assert audit["coverage_offered"] == 1 and all(count == 1 for count in audit.values()), audit
                if family < 2:
                    assert sum(audit.get(action, 0) for action in ("coverage_accepted", "coverage_declined")) == 1
                if family == 1:
                    assert sum(audit.get(action, 0) for action in ("coverage_approved", "coverage_denied")) == 1
        if index % 10 == 0:
            print(f"Coverage races: {index}/{repetitions} repetitions per family passed.", flush=True)
    print(f"Passed {repetitions * 3} coverage races with final assignment and audit checks.", flush=True)

    # Offers name one employee. A second employee cannot claim that same offer,
    # and two competing offers for one shift cannot create two replacements.
    another=repository.create_employee(owner,'TB-8803','Synthetic second replacement','Security')
    assert repository.reset_employee_pin(owner,another,'788003')
    assert repository.reset_employee_pin(owner,original,'788001')
    another_token=repository.sign_in_with_pin('788003',client_address='192.0.2.89')
    original_token=repository.sign_in_with_pin('788001',client_address='192.0.2.90')
    def parallel_api(left,right):
        gate=Barrier(2,timeout=5)
        def invoke(operation):
            gate.wait()
            path,body,credential=operation
            target='/api/staff/'+path if path.startswith('owner/') else '/api/staff/team/'+path
            return app.test_client().post(target,json=body,
                headers={'Authorization':'Bearer '+credential})
        with ThreadPoolExecutor(max_workers=2) as executor:
            pending=[executor.submit(invoke,operation) for operation in (left,right)]
            return [job.result(timeout=10) for job in pending]
    for index in range(repetitions):
        shift,request=fixture(1000+index*4)
        path=f'coverage/{request}/response'
        responses=parallel_api((path,{'accept':True},token),(path,{'accept':True},another_token))
        assert [response.status_code for response in responses]==[200,404],[(r.status_code,r.json) for r in responses]
        with psycopg.connect(dsn) as connection:
            assert connection.execute('select status,offered_to_employee_id from trunks_staff.coverage_requests where id=%s',(request,)).fetchone()==('Accepted',replacement)
            assert connection.execute("select count(*) from trunks_staff.audit_events where entity_id=%s and action='coverage_accepted'",(request,)).fetchone()==(1,)
        other_shift=uuid4()
        begins=start+timedelta(hours=(1001+index*4)*2)
        repository.assign_shift(owner,original,other_shift,'Security',begins,begins+timedelta(hours=1))
        offers=[{'request_id':str(uuid4()),'shift_id':str(other_shift),'teammate_code':code} for code in ('TB-8802','TB-8803')]
        responses=parallel_api(('coverage',offers[0],original_token),('coverage',offers[1],original_token))
        assert sorted(r.status_code for r in responses)==[200,409],[(r.status_code,r.json) for r in responses]
        winner=next(i for i,response in enumerate(responses) if response.status_code==200)
        with psycopg.connect(dsn) as connection:
            rows=connection.execute('select id,offered_to_employee_id,status from trunks_staff.coverage_requests where schedule_id=%s',(other_shift,)).fetchall()
            assert rows==[(UUID(offers[winner]['request_id']), (replacement,another)[winner], 'Offered')]
            assert connection.execute("select count(*) from trunks_staff.audit_events where entity_id=%s and action='coverage_offered'",(rows[0][0],)).fetchone()==(1,)
        if (index+1)%10==0:
            print(f'Competing employee/offer races: {index+1}/{repetitions} per family passed.',flush=True)
    print(f'Passed {repetitions*2} additional competing employee/offer races.',flush=True)

    evidence=Path(mkdtemp(prefix='trunks-coverage-withdraw-races-'))
    print(f'Coverage withdrawal race evidence: {evidence}',flush=True)
    outcomes=[]
    families=('withdraw_vs_accept','withdraw_vs_owner_approve','duplicate_withdraw','withdraw_vs_owner_deny')
    for index in range(repetitions):
        for family,name in enumerate(families):
            shift,request=fixture(5000+index*4+family)
            withdrawal=(f'coverage/{request}/withdraw',{'withdraw':True},original_token)
            competitor=(
                (f'coverage/{request}/response',{'accept':True},token),
                (f'owner/coverage/{request}/decision',{'approve':True},owner_credential()),
                withdrawal,
                (f'owner/coverage/{request}/decision',{'approve':False},owner_credential()),
            )[family]
            responses=parallel_api(withdrawal,competitor)
            codes=[r.status_code for r in responses]
            assert all(code in (200,409) for code in codes),(name,[(r.status_code,r.json) for r in responses])
            if family==0: assert codes[0]==200
            elif family==2: assert codes==[200,200] and responses[0].json==responses[1].json
            else: assert sorted(codes)==[200,409],(name,codes)
            with psycopg.connect(dsn) as connection:
                status,assigned,version=connection.execute(
                    'select c.status,s.employee_id,s.version from trunks_staff.coverage_requests c '
                    'join trunks_staff.schedules s on s.id=c.schedule_id where c.id=%s',(request,),
                ).fetchone()
                assert status in (('Cancelled','Approved') if family==1 else ('Cancelled','Denied') if family==3 else ('Cancelled',))
                if family in (1,3):assert codes==([200,409] if status=='Cancelled' else [409,200]),(name,status,codes)
                assert assigned==(replacement if status=='Approved' else original)
                assert version==(2 if status=='Approved' else 1)
                audit=dict(connection.execute('select action,count(*) from trunks_staff.audit_events where entity_id=%s group by action',(request,)).fetchall())
                assert audit['coverage_offered']==1 and all(count==1 for count in audit.values()),audit
                assert audit.get('coverage_withdrawn',0)==int(status=='Cancelled')
                assert connection.execute("select count(*) from trunks_staff.notifications where related_coverage_request_id=%s and type='coverage_withdrawn'",(request,)).fetchone()==(3 if status=='Cancelled' else 0,)
            outcomes.append({'family':name,'http_statuses':codes,'final_status':status})
        if (index+1)%10==0:
            print(f'Withdrawal races: {index+1}/{repetitions} per family passed.',flush=True)
    (evidence/'result.json').write_text(json.dumps({'result':'passed','repetitions_per_family':repetitions,
        'families':list(families),'pairs':len(outcomes),'outcomes':outcomes,
        'scope':'Four additional barrier-started HTTP race families through real local PostgreSQL employee/owner sessions. Exact assignment/version/audit/notice counts; no hosted load or external provider login.'},indent=2))
    print(f'Passed {len(outcomes)} withdrawal race pairs.',flush=True)

    access_evidence=Path(mkdtemp(prefix='trunks-coverage-access-races-'))
    print(f'Coverage/access race evidence: {access_evidence}',flush=True)
    access_results=[]
    try:
        for index in range(repetitions):
            for family in ('pin_reset','setup_code'):
                fresh=repository.sign_in_with_pin('788001',client_address='192.0.2.89')
                assert fresh
                shift,request=fixture(10000+index*2+int(family=='setup_code'))
                employee=next(row for row in repository.owner_overview(owner)['employees'] if str(row['id'])==str(original))
                access_path=f'owner/employees/{original}/'+('pin' if family=='pin_reset' else 'setup-code')
                access_body={'access_version':employee['access_version']}
                if family=='pin_reset':access_body['pin']='788001'
                replies=parallel_api((f'coverage/{request}/withdraw',{'withdraw':True},fresh),
                                     (access_path,access_body,owner_credential()))
                codes=[reply.status_code for reply in replies]
                assert codes[1]==200 and codes[0] in ((200,401) if family=='pin_reset' else (200,)),(family,codes)
                with psycopg.connect(dsn) as connection:
                    state=connection.execute('select status from trunks_staff.coverage_requests where id=%s',(request,)).fetchone()[0]
                    assert state==('Cancelled' if codes[0]==200 else 'Offered')
                    assert connection.execute("select count(*) from trunks_staff.audit_events where entity_id=%s and action='coverage_withdrawn'",(request,)).fetchone()==(int(codes[0]==200),)
                access_results.append({'family':family,'http_statuses':codes,'final_status':state})
            if (index+1)%10==0:print(f'Coverage/access races: {index+1}/{repetitions} per family passed.',flush=True)
        (access_evidence/'result.json').write_text(json.dumps({'result':'passed','pairs':len(access_results),'repetitions_per_family':repetitions,'outcomes':access_results,
            'scope':'Normal concurrent employee withdrawal and owner PIN/setup actions over local API sessions; no forced lock cycle, hosted operation or credentials in evidence.'},indent=2))
    except Exception as error:
        (access_evidence/'result.json').write_text(json.dumps({'result':'failed','error_type':type(error).__name__,'detail':str(error),'completed_pairs':len(access_results)},indent=2))
        raise
