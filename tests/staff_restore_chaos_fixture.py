"""Process interruption and concurrent snapshot/restore tests in a local-only cluster."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import secrets
import subprocess
from tempfile import mkdtemp
from threading import Barrier, Thread
from time import monotonic, sleep
from uuid import uuid4

from flask import Flask, send_from_directory
from playwright.sync_api import sync_playwright
import psycopg
from pypdf import PdfReader
from werkzeug.serving import make_server

from staff_api import staff_api
from staff_auth import SupabaseOwnerAuth
from staff_repository import StaffRepository
from staff_reports import timecards_csv, PACIFIC
from staff_restore_fixture import initialize_target, staff_rows, SESSION_TABLES
from staff_soak_fixture import QuietHandler

ROOT=Path(__file__).resolve().parents[1]


def check_restore_chaos(socket, repetitions=100):
    assert socket.startswith('/tmp/trunks-pg-check.') and 1 <= repetitions <= 100
    source = f'host={socket} dbname=postgres'
    target = f'host={socket} dbname=staff_restore'
    evidence = Path(mkdtemp(prefix='trunks-restore-chaos-'))
    print(f'Restore chaos evidence: {evidence}', flush=True)
    key = secrets.token_bytes(32)
    repository = StaffRepository(source+' user=trunks_staff_test_login',require_tls=False,pin_lookup_key=key)
    owner, organization, auth_session = uuid4(),uuid4(),uuid4()
    now = datetime.now(timezone.utc)
    with psycopg.connect(source) as connection:
        connection.execute('insert into auth.users values (%s)',(owner,))
        connection.execute('insert into auth.sessions values (%s,%s)',(auth_session,owner))
        connection.execute("insert into trunks_staff.organizations(id,name) values (%s,'Synthetic snapshot chaos')",(organization,))
        connection.execute("insert into trunks_staff.owner_users(id,organization_id,display_name) values (%s,%s,'Synthetic owner')",(owner,organization))
    employee = repository.create_employee(owner,'TB-8701','Synthetic snapshot worker','Bartender')
    assert repository.reset_employee_pin(owner,employee,'787001')
    worker = repository.sign_in_with_pin('787001',client_address='192.0.2.87')
    card = repository.punch_with_session(worker)
    assert repository.punch_with_session(worker,timecard_id=card,pos_tips=Decimal('12.25'),cash_tips=Decimal('3.50'))==card
    owner_token = 'own_'+secrets.token_urlsafe(32)
    assert repository.create_owner_session(owner,auth_session,owner_token,now+timedelta(minutes=30))
    app = Flask(__name__)
    app.register_blueprint(staff_api(SupabaseOwnerAuth('https://restore-chaos.example.invalid','synthetic',repository),repository))
    headers = {'Authorization':'Bearer '+owner_token}
    with psycopg.connect(source) as connection:
        original, end = connection.execute('select clock_in_at,clock_out_at from trunks_staff.timecards where id=%s',(card,)).fetchone()
        users = connection.execute('select id from auth.users').fetchall()
    initialize_target(socket,target,users)
    # Give restored application credentials no CONNECT grant on the source,
    # even though both disposable databases live in the same local cluster.
    with psycopg.connect(source) as connection:
        connection.execute('create role trunks_staff_restore_login login')
        connection.execute('grant trunks_staff_backend to trunks_staff_restore_login')
        connection.execute('revoke connect on database postgres from public')
        connection.execute('grant connect on database postgres to trunks_staff_test_login')
        connection.execute('revoke connect on database staff_restore from public')
        connection.execute('grant connect on database staff_restore to trunks_staff_restore_login')
        assert connection.execute("select has_database_privilege('trunks_staff_restore_login','postgres','CONNECT')").fetchone()==(False,)
    try:
        with psycopg.connect(source+' user=trunks_staff_restore_login'):
            raise AssertionError('Restored login connected to source')
    except psycopg.OperationalError:
        pass
    restored = StaffRepository(target+' user=trunks_staff_restore_login',require_tls=False,pin_lookup_key=key)
    dump = evidence/'snapshot.dump'
    dump.touch(mode=0o600)
    base_dump = ['pg_dump','-h',socket,'-d','postgres','--schema=trunks_staff','--format=custom',
                 *(f'--exclude-table-data=trunks_staff.{table}' for table in SESSION_TABLES)]

    def backup(destination=dump):
        subprocess.run([*base_dump,'-f',str(destination)],check=True,capture_output=True,timeout=15)

    def restore():
        subprocess.run(['pg_restore','-h',socket,'-d','staff_restore','--clean','--if-exists',
                        '--single-transaction','--exit-on-error',str(dump)],check=True,capture_output=True,timeout=15)

    def verify_snapshot():
        with psycopg.connect(target) as connection:
            row = connection.execute('select clock_in_at,clock_out_at from trunks_staff.timecards where id=%s',(card,)).fetchone()
            changes = connection.execute("select metadata from trunks_staff.audit_events where entity_id=%s and action='timecard_corrected' order by created_at,id",(card,)).fetchall()
            assert row==(original-timedelta(minutes=len(changes)),end)
            previous=original
            for number,(metadata,) in enumerate(changes,1):
                assert datetime.fromisoformat(metadata['previous_in'])==previous
                previous=original-timedelta(minutes=number)
                assert datetime.fromisoformat(metadata['corrected_in'])==previous
                assert metadata['reason']==f'Synthetic snapshot correction {number}'
            assert connection.execute('select pos_tips,cash_tips from trunks_staff.tip_reports where timecard_id=%s',(card,)).fetchone()==(12.25,3.50)
            assert connection.execute('select count(*) from trunks_staff.owner_sessions').fetchone()==(0,)
            assert connection.execute('select count(*) from trunks_staff.employee_sessions').fetchone()==(0,)
            assert connection.execute("select has_table_privilege('authenticated','trunks_staff.employee_pin_credentials','SELECT')").fetchone()==(False,)
        return len(changes)

    def correct(number):
        response=app.test_client().post(f'/api/staff/owner/timecards/{card}/correction',headers=headers,json={
            'original_in':(original-timedelta(minutes=number-1)).isoformat(),'original_out':end.isoformat(),
            'corrected_in':(original-timedelta(minutes=number)).isoformat(),'corrected_out':end.isoformat(),
            'reason':f'Synthetic snapshot correction {number}'})
        assert response.status_code==200,response.json

    try:
        backup()
        restore()
        assert verify_snapshot()==0
        observed=[]
        for number in range(1,repetitions+1):
            ready=Barrier(2,timeout=5)
            def contender(action):
                ready.wait()
                return action()
            with ThreadPoolExecutor(max_workers=2) as workers:
                futures=[workers.submit(contender,action) for action in (backup,lambda:correct(number))]
                for future in futures:
                    future.result(timeout=20)
            restore()
            count=verify_snapshot()
            assert count in (number-1,number)
            observed.append(count)
            # Same backup restored again must produce exactly the same persisted
            # rows. The second restore overlaps a read-only restored report.
            with psycopg.connect(target) as connection:
                before=staff_rows(connection)
            first=datetime.combine(now.astimezone(PACIFIC).date(),datetime.min.time(),PACIFIC)
            with ThreadPoolExecutor(max_workers=2) as workers:
                restoring=workers.submit(restore)
                reporting=workers.submit(lambda:timecards_csv(restored.owner_timecards(owner,first,first+timedelta(days=1))))
                content=reporting.result(timeout=20)
                restoring.result(timeout=20)
            assert 'Synthetic snapshot worker' in content
            with psycopg.connect(target) as connection:
                assert staff_rows(connection)==before
            if number%10==0:
                print(f'Backup/correction and restore/report races: {number}/{repetitions} passed.',flush=True)

        # Pause a real dump behind a table lock, terminate it, and prove the last
        # good backup is untouched and the incomplete staging file is rejected.
        good_hash=sha256(dump.read_bytes()).hexdigest()
        partial=evidence/'interrupted-staging.dump'
        partial.touch(mode=0o600)
        with psycopg.connect(source) as locker:
            locker.execute('lock table trunks_staff.timecards in access exclusive mode')
            process=subprocess.Popen([*base_dump,'-f',str(partial)],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
            try:
                deadline=monotonic()+5
                while monotonic()<deadline:
                    locker.execute('select pg_stat_clear_snapshot()')
                    if locker.execute('select exists(select 1 from pg_stat_activity where %s=any(pg_blocking_pids(pid)))',(locker.info.backend_pid,)).fetchone()[0]:
                        break
                    if process.poll() is not None:
                        raise AssertionError('Dump exited before the intended table lock: '+process.stderr.read().decode())
                    sleep(.01)
                else:
                    raise AssertionError('Dump did not wait for the intended table lock')
                process.terminate()
                _,_=process.communicate(timeout=5)
                assert process.returncode!=0
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate(timeout=5)
        assert sha256(dump.read_bytes()).hexdigest()==good_hash
        assert subprocess.run(['pg_restore','--list',str(partial)],capture_output=True).returncode!=0

        with psycopg.connect(target) as connection:
            prior_rows=staff_rows(connection)
        correct(repetitions+1)
        backup()
        script=subprocess.run(['pg_restore','--clean','--if-exists','--file=-',str(dump)],capture_output=True,check=True).stdout
        gate_key=secrets.randbelow(1_000_000_000)+1
        with psycopg.connect(target,autocommit=True) as gate:
            gate.execute('select pg_advisory_lock(%s)',(gate_key,))
            process=subprocess.Popen(['psql','-Xq','-v','ON_ERROR_STOP=1','--single-transaction','-h',socket,'-d','staff_restore'],
                                     stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
            try:
                process.stdin.write(script+f'\nselect pg_advisory_xact_lock({gate_key});\n'.encode())
                process.stdin.close()
                deadline=monotonic()+10
                while monotonic()<deadline:
                    if gate.execute('select exists(select 1 from pg_stat_activity where %s=any(pg_blocking_pids(pid)))',(gate.info.backend_pid,)).fetchone()[0]:
                        break
                    if process.poll() is not None:
                        raise AssertionError('Restore exited before the pre-commit gate')
                    sleep(.01)
                else:
                    raise AssertionError('Restore did not reach the pre-commit gate')
                process.terminate()
                process.wait(timeout=5)
                assert process.returncode!=0
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)
                process.stderr.close()
                gate.execute('select pg_advisory_unlock(%s)',(gate_key,))
        with psycopg.connect(target) as connection:
            assert staff_rows(connection)==prior_rows,'Interrupted restore committed partial data'
        restore()
        assert verify_snapshot()==repetitions+1
        assert restored.resolve_owner_session(owner_token) is None
        assert restored.team_clock_status(worker) is None
        assert restored.sign_in_with_pin('787001',client_address='192.0.2.88')
        fresh_auth=uuid4()
        with psycopg.connect(target) as connection:
            connection.execute('insert into auth.sessions values (%s,%s)',(fresh_auth,owner))
        fresh_owner='own_'+secrets.token_urlsafe(32)
        assert restored.create_owner_session(owner,fresh_auth,fresh_owner,datetime.now(timezone.utc)+timedelta(minutes=20))
        restored_app=Flask('restored_ledger',template_folder=str(ROOT/'templates'))
        restored_app.register_blueprint(staff_api(SupabaseOwnerAuth('https://restored-ledger.example.invalid','synthetic',restored),restored))
        @restored_app.get('/<path:path>')
        def asset(path):
            if path in ('style.css','supabase-owner.css','supabase-owner.js'):
                return send_from_directory(ROOT,path)
            if path.startswith('assets/'):
                return send_from_directory(ROOT/'assets',path[7:])
            if path=='favicon.ico':
                return '',204
            return '',404
        server=make_server('127.0.0.1',0,restored_app,threaded=True,request_handler=QuietHandler)
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        browser_errors=[]
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(channel='chrome',headless=True)
                page=browser.new_page(viewport={'width':1180,'height':850})
                page.on('pageerror',lambda error:browser_errors.append(str(error)))
                page.on('console',lambda entry:browser_errors.append(entry.text) if entry.type=='error' else None)
                page.route('**/api/staff/owner/sign-in',lambda route:route.fulfill(json={'token':fresh_owner}))
                page.goto(f'http://127.0.0.1:{server.server_port}/api/staff/owner/console')
                assert page.title()=='Owner Console pilot | Trunks Bar'
                page.locator('#owner-login [name=email]').fill('synthetic-owner@example.invalid')
                page.locator('#owner-login [name=password]').fill('synthetic provider fixture')
                page.locator('#owner-login button').click()
                page.wait_for_function("document.querySelectorAll('#owner-timecards tr').length === 1")
                cells=page.locator('#owner-timecards').inner_text()
                assert 'Synthetic snapshot worker' in cells and '12.25' in cells and '3.50' in cells
                assert '15.75' in cells and 'Corrected' in cells
                page.locator('#owner-report').scroll_into_view_if_needed()
                page.screenshot(path=str(evidence/'restored-owner-report.png'))
                page.emulate_media(media='print')
                page.evaluate("dispatchEvent(new Event('beforeprint'))")
                data=page.pdf(format='Letter',landscape=True,print_background=True)
                (evidence/'restored-pride-ledger.pdf').write_bytes(data)
                reader=PdfReader(BytesIO(data))
                text=' '.join(' '.join(part.extract_text() for part in reader.pages).split())
                assert all(part.extract_text().strip() for part in reader.pages)
                assert 'Synthetic snapshot worker' in text and '12.25' in text and '3.50' in text and '15.75' in text
                assert not browser_errors,browser_errors
                browser.close()
        finally:
            server.shutdown()
            thread.join(timeout=5)
        result={'result':'passed','backup_correction_races':repetitions,'restore_report_races':repetitions,
            'repeated_restores_identical':True,'interrupted_dump_rejected':True,'last_good_backup_preserved':True,
            'interrupted_atomic_restore_rolled_back':True,'fresh_restore_correct':True,
            'restored_login_denied_source_database':True,'old_sessions_denied':True,
            'restored_owner_screen_and_pdf_equal':True,'restored_pdf_pages':len(reader.pages),
            'browser_provider_login':'stubbed; subsequent requests validate fresh restored database session',
            'final_corrections':repetitions+1,'snapshot_correction_counts':observed}
        (evidence/'result.json').write_text(json.dumps(result,indent=2))
        print(json.dumps(result),flush=True)
    except Exception as error:
        (evidence/'result.json').write_text(json.dumps({'result':'failed','error_type':type(error).__name__}))
        raise
