"""Opt-in disposable Supabase branch rehearsal with actual Auth and TLS.

Never accepts the Pilot project or production domains. Credentials are read from
a private file, and only safe summaries/PDFs are published as evidence. The
branch must first be provisioned without production data by the operator.
"""
import csv
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO, StringIO
import json
import logging
import os
from pathlib import Path
import secrets
import subprocess
import traceback
from tempfile import mkdtemp
from threading import Thread
from unittest.mock import patch
from uuid import UUID, uuid4

import psycopg
from psycopg.conninfo import make_conninfo
from playwright.sync_api import sync_playwright, expect
from pypdf import PdfReader
from werkzeug.serving import make_server

from staff_auth import SupabaseOwnerAuth
from staff_reports import PACIFIC, previous_week, retry_weekly_csv, run_scheduled_weekly_csv, timecards_csv
from staff_restore_fixture import initialize_target, staff_rows, SESSION_TABLES
from staff_soak_fixture import QuietHandler


def check_hosted_branch(private_folder, restore_socket, *, continue_profile=None):
    private = Path(private_folder)
    config = json.loads((private / 'config.json').read_text())
    branch = config['project_ref']
    # Deliberate operator allowlist for this data-less branch. A later branch
    # requires a reviewed change here; arbitrary hosted databases are refused.
    assert branch == 'xytwjrxyeiluawwniqlt'
    assert config['host'] == f'db.{branch}.supabase.co'
    assert (private / 'config.json').stat().st_mode & 0o077 == 0
    assert config['database_user'] == 'trunks_staff_release_probe'
    dsn = make_conninfo(host=config['host'], dbname='postgres', user=config['database_user'],
                       password=config['database_password'], sslrootcert='/tmp/trunks-branch-ca.crt')
    evidence = Path(mkdtemp(prefix='trunks-hosted-branch-'))
    print(f'Hosted branch evidence: {evidence}', flush=True)
    state = evidence / 'private-state'; state.mkdir(mode=0o700)
    owner = config['owners'][0]
    environment = {key: value for key, value in os.environ.items()
                   if not key.startswith(('TRUNKS_', 'SUPABASE_', 'PG'))}
    environment.update(TRUNKS_STATE=str(state), TRUNKS_ENV='test', TRUNKS_SUPABASE_API='1', TRUNKS_STAFF_ONLY='1',
        SUPABASE_URL=f'https://{branch}.supabase.co',
        SUPABASE_ANON_KEY=(private / 'publishable-key.txt').read_text().strip(),
        TRUNKS_PUBLIC_URL='https://127.0.0.1', TRUNKS_STAFF_DATABASE_URL=dsn,
        TRUNKS_STAFF_PROJECT_REF=branch, TRUNKS_STAFF_TEST_BRANCH_REF=branch,
        TRUNKS_STAFF_PIN_LOOKUP_KEY=config['lookup_key'],
        TRUNKS_STAFF_OWNER_ID=owner['id'], TRUNKS_STAFF_OWNER_EMAIL=owner['email'],
        TRUNKS_STAFF_OWNER_AUTH_PASSWORD=owner['auth_password'],
        TRUNKS_STAFF_REPORT_DIR=str(evidence / 'private-archives'))
    with patch.dict(os.environ, environment, clear=True):
        import server
    app, repo = server.app, server.repository
    logs = StringIO(); handler = logging.StreamHandler(logs); app.logger.addHandler(handler)
    checks = []; tokens = []; pins = []; workers = []; errors = []
    with psycopg.connect(dsn, sslmode='verify-full') as db:
        assert db.execute('select ssl from pg_stat_ssl where pid=pg_backend_pid()').fetchone() == (True,)
        assert db.execute('select rolsuper,rolbypassrls,rolcreatedb,rolcreaterole from pg_roles where rolname=current_user').fetchone() == (False, False, False, False)
        assert db.execute('select count(*) from trunks_staff.organizations').fetchone() == (2,)
    certificate, key = evidence / 'localhost.crt', evidence / 'localhost.key'
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-keyout', str(key),
        '-out', str(certificate), '-days', '1', '-subj', '/CN=localhost'], check=True, capture_output=True)
    key.chmod(0o600)
    httpd = make_server('127.0.0.1', 0, app, threaded=True, request_handler=QuietHandler,
                       ssl_context=(str(certificate), str(key)))
    thread = Thread(target=httpd.serve_forever, daemon=True); thread.start()
    origin = f'https://127.0.0.1:{httpd.server_port}'
    client = app.test_client()
    def call(method, path, token=None, body=None, expected=200):
        response = client.open('/api/staff/' + path, method=method, base_url='https://localhost', json=body,
                               headers={'Authorization': 'Bearer ' + token} if token else {})
        assert response.status_code == expected, (method, path, response.status_code)
        assert response.headers['Cache-Control'] == 'private, no-store'
        checks.append({'method': method, 'resource': path.split('?')[0], 'status': response.status_code})
        return response.json
    try:
        if continue_profile:
            previous = Path(continue_profile)
            prior = json.loads((previous / 'result.json').read_text())
            proved = [item for item in prior['checks'] if item.get('real_provider_owner_pin') == 'passed']
            assert {item['width'] for item in proved} == {390, 1180}
            assert prior['unexpected_browser_errors'] == []
            people = repo.owner_overview(UUID(owner['id']))['employees']
            assert len(people) == 6 and all(row['full_name'].startswith('Synthetic hosted ') for row in people)
            pdf = (previous / 'hosted-pride-ledger.pdf').read_bytes()
            text = ' '.join(' '.join(item.extract_text().split()) for item in PdfReader(BytesIO(pdf)).pages)
            assert all(row['employee_code'] in text for row in people)
            assert all(amount in text for amount in ('24.50', '7.00', '14.50'))
            (evidence / 'hosted-pride-ledger.pdf').write_bytes(pdf)
            for row in sorted(people, key=lambda row: (row['full_name'], row['id'])):
                pin = ''.join(secrets.choice('0123456789') for _ in range(9)); pins.append(pin)
                assert repo.reset_employee_pin(UUID(owner['id']), UUID(str(row['id'])), pin)
                workers.append((str(row['id']), pin, row['role']))
            # Select the same synthetic bartender independent of name sorting.
            workers.sort(key=lambda row: (row[2] != 'Bartender', row[0]))
            checks.extend(proved)
            checks.append({'browser_evidence_source': str(previous), 'continued_after': 'PIN-owner-scoped API denial expectation corrected; browser stage and PDF retained'})
        else:
            with sync_playwright() as p:
                browser = p.chromium.launch(channel='chrome', headless=True)
                for width in (390, 1180):
                    context = browser.new_context(ignore_https_errors=True, viewport={'width': width, 'height': 900})
                    page = context.new_page()
                    page.on('pageerror', lambda value: errors.append(str(value)))
                    page.on('console', lambda value: errors.append(value.text) if value.type == 'error' else None)
                    page.goto(origin + '/api/staff/owner/console')
                    # No provider routing/stubbing: the shipped PIN path calls real
                    # Supabase /token and /user and validates auth.sessions.
                    page.locator('#owner-login [name=pin]').fill(owner['pin'])
                    page.locator('#owner-login button').click()
                    expect(page.locator('#owner-dashboard')).to_be_visible(timeout=20000)
                    checks.append({'real_provider_owner_pin': 'passed', 'width': width})
                    page.on('dialog', lambda dialog: dialog.accept())
                    current = []
                    for index, role in enumerate(('Bartender', 'Barback', 'Security')):
                        code = 'TB-' + str(secrets.randbelow(80000000) + 10000000)
                        name = f'Synthetic hosted {width} {role}'
                        form = page.locator('#owner-add-employee')
                        form.locator('[name=full_name]').fill(name)
                        form.locator('[name=employee_code]').fill(code)
                        form.locator('[name=role]').select_option(role)
                        with page.expect_response('**/api/staff/owner/employees') as pending:
                            form.locator('button').click()
                        assert pending.value.status == 201
                        employee = pending.value.json()['employee_id']
                        expect(page.locator('#owner-employees')).to_contain_text(name)
                        pin = ''.join(secrets.choice('0123456789') for _ in range(9)); pins.append(pin)
                        access = page.locator('#owner-reset-pin')
                        access.locator('[name=employee_id]').select_option(employee)
                        if access.locator('details').get_attribute('open') is None:
                            access.locator('summary').click()
                        access.locator('[name=pin]').fill(pin)
                        with page.expect_response(f'**/api/staff/owner/employees/{employee}/pin') as pending:
                            access.locator('button[type=submit]').click()
                        assert pending.value.status == 200
                        worker = context.new_page()
                        worker.on('pageerror', lambda value: errors.append(str(value)))
                        worker.goto(origin + '/api/staff/team/clock')
                        worker.locator('#pin-form [name=pin]').fill(pin)
                        worker.locator('#pin-form button').click()
                        expect(worker.locator('#employee-name')).to_contain_text(name)
                        expect(worker.locator('#punch-action')).to_have_text('Clock in')
                        worker.locator('#punch-action').click()
                        expect(worker.locator('#clock-message')).to_contain_text('Clock-in saved')
                        worker.locator('#pin-form [name=pin]').fill(pin)
                        worker.locator('#pin-form button').click()
                        expect(worker.locator('#punch-action')).to_have_text('Clock out')
                        if role == 'Bartender':
                            worker.locator('[name=pos_tips]').fill('12.25')
                            worker.locator('[name=cash_tips]').fill('3.50')
                        elif role == 'Barback':
                            worker.locator('[name=barback_earnings]').fill('7.25')
                        else:
                            assert worker.locator('#clock-tips').is_hidden() and worker.locator('#clock-earnings').is_hidden()
                        worker.locator('#punch-action').click()
                        expect(worker.locator('#clock-message')).to_contain_text('Clock-out saved')
                        worker.close()
                        current.append((employee, pin, role)); workers.append((employee, pin, role))
                    page.locator('#owner-refresh').click()
                    page.locator('#owner-timecard-filter button[type=submit]').click()
                    expect(page.locator('#owner-timecards tr')).to_have_count(len(workers))
                    assert '$12.25' in page.locator('#owner-timecards').inner_text()
                    assert '$7.25' in page.locator('#owner-timecards').inner_text()
                    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                    page.screenshot(path=str(evidence / f'owner-{width}.png'))
                    if width == 1180:
                        page.emulate_media(media='print'); page.evaluate("dispatchEvent(new Event('beforeprint'))")
                        pdf = page.pdf(format='Letter', landscape=True, print_background=True)
                        (evidence / 'hosted-pride-ledger.pdf').write_bytes(pdf)
                        text = ' '.join(' '.join(item.extract_text().split()) for item in PdfReader(BytesIO(pdf)).pages)
                        assert all(value in text for value in ('12.25', '3.50', '7.25', '24.50', '7.00', '14.50'))
                        page.emulate_media(media='screen')
                    page.locator('#owner-signout').click()
                    expect(page.locator('#owner-login')).to_be_visible()
                    context.close()
                browser.close()
        assert not errors, errors
        auth = server.owner_auth
        token = auth.sign_in_with_pin(owner['pin']); assert token; tokens.append(token)
        overview = call('GET', 'owner/overview', token)
        assert {row['id'] for row in overview['employees']} == {row[0] for row in workers}
        call('GET', 'owner/timecards', expected=401)
        other = config['owners'][1]
        other_auth = SupabaseOwnerAuth(environment['SUPABASE_URL'], environment['SUPABASE_ANON_KEY'], repo)
        other_token = other_auth.sign_in(other['email'], other['auth_password']); assert other_token; tokens.append(other_token)
        call('GET', 'owner/overview', other_token, expected=401)
        employee, pin, _ = workers[0]
        employee_token = repo.sign_in_with_pin(pin, client_address='192.0.2.161'); tokens.append(employee_token)
        call('GET', 'owner/timecards', employee_token, expected=401)
        report = call('GET', 'owner/timecards?include_csv=1', token)
        assert len(report['timecards']) in (6, 7)
        assert len(list(csv.DictReader(StringIO(report['csv'])))) == len(report['timecards'])
        assert sum(float(row['total_reported'] or 0) for row in report['timecards']) == 46
        call('GET', f'owner/timecards?employee_id={employee}', other_token, expected=401)
        first, last = previous_week(datetime.now(PACIFIC).date())
        start = datetime.combine(first, datetime.min.time(), tzinfo=PACIFIC) + timedelta(hours=23, minutes=30)
        broad = call('GET', f'owner/timecards?from={first.isoformat()}&through={datetime.now(PACIFIC).date().isoformat()}', token)['timecards']
        employee_code = next(row['employee_code'] for row in overview['employees'] if row['id'] == employee)
        zeros = [row for row in broad if row['employee_code'] == employee_code and row['total_reported'] is not None and float(row['total_reported']) == 0]
        assert len(zeros) <= 1
        if zeros:
            zero = zeros[0]; zero_card = zero['id']
        else:
            zero_card = call('POST', 'team/clock-in', employee_token, {})['timecard_id']
            call('POST', f'team/clock-out/{zero_card}', employee_token, {'pos_tips': '0', 'cash_tips': '0'})
            zero = next(row for row in call('GET', 'owner/timecards', token)['timecards'] if row['id'] == zero_card)
        if datetime.fromisoformat(zero['clock_in_at']) != start:
            call('POST', f'owner/timecards/{zero_card}/correction', token, {
                'original_in': zero['clock_in_at'], 'original_out': zero['clock_out_at'],
                'corrected_in': start.isoformat(), 'corrected_out': (start + timedelta(hours=2)).isoformat(),
                'reason': 'Synthetic hosted overnight correction'})
        archives = evidence / 'private-archives'
        run_scheduled_weekly_csv(repo, UUID(owner['id']), archives, now=datetime.now(PACIFIC))
        archive = call('GET', 'owner/weekly-exports', token)
        assert archive
        files = list(archives.rglob('*.csv')); assert files
        archive_hashes = {str(path.relative_to(archives)): sha256(path.read_bytes()).hexdigest() for path in files}
        retry_weekly_csv(repo, UUID(owner['id']), archives, first.isoformat())
        assert archive_hashes == {str(path.relative_to(archives)): sha256(path.read_bytes()).hexdigest() for path in files}
        with psycopg.connect(dsn, sslmode='verify-full') as db:
            db.execute("set time zone 'UTC'")
            source = staff_rows(db)
            assert db.execute('select count(*) from trunks_staff.timecards where clock_out_at is null or clock_out_at<clock_in_at').fetchone() == (0,)
        # Dump only this synthetic branch schema using the restricted role.
        passfile = private / 'pgpass'
        passfile.write_text(f"{config['host']}:5432:postgres:{config['database_user']}:{config['database_password']}\n")
        passfile.chmod(0o600)
        dump = state / 'staff.dump'
        dump_env = {key: value for key, value in os.environ.items() if not key.startswith('PG')}
        dump_env.update(PGHOST=config['host'], PGDATABASE='postgres', PGUSER=config['database_user'],
                        PGPASSFILE=str(passfile), PGSSLMODE='verify-full', PGSSLROOTCERT='/tmp/trunks-branch-ca.crt')
        subprocess.run(['pg_dump', '--format=custom', '--schema=trunks_staff', '--enable-row-security',
            '--exclude-table-data=trunks_staff.employee_sessions', '--exclude-table-data=trunks_staff.owner_sessions',
            '--file', str(dump)], env=dump_env, check=True, capture_output=True)
        dump.chmod(0o600)
        target = f'host={restore_socket} dbname=staff_restore'
        initialize_target(restore_socket, target, [(UUID(row['id']),) for row in config['owners']])
        subprocess.run(['pg_restore', '-h', restore_socket, '-d', 'staff_restore', '--no-owner', '--single-transaction',
                        '--exit-on-error', str(dump)], check=True, capture_output=True)
        with psycopg.connect(target) as db:
            db.execute("set time zone 'UTC'")
            restored = staff_rows(db)
        assert all(source[name] == restored[name] for name in source if name not in SESSION_TABLES)
        assert all(restored[name] == [] for name in SESSION_TABLES)
        from staff_repository import StaffRepository
        recovered = StaffRepository(target, require_tls=False, pin_lookup_key=config['lookup_key'].encode())
        bounds = (start - timedelta(days=1), start + timedelta(days=2))
        assert timecards_csv(repo.owner_timecards(UUID(owner['id']), *bounds)) == timecards_csv(recovered.owner_timecards(UUID(owner['id']), *bounds))
        auth.sign_out(token); assert auth.resolve_owner(token) is None
        other_auth.sign_out(other_token)
        secrets_to_check = [config['database_password'], *(row['auth_password'] for row in config['owners']),
                            *(row['pin'] for row in config['owners']), *pins, *tokens]
        assert not any(value and value in logs.getvalue() for value in secrets_to_check)
        (evidence / 'result.json').write_text(json.dumps({'result': 'passed', 'branch_project_ref': branch,
            'actual_auth': True, 'database_tls': 'verify-full with official Supabase CA', 'restricted_role': True,
            'browser_widths': [390, 1180], 'completed_timecards': 7, 'manual_current_earnings': '46.00',
            'zero_and_overnight_correction': True, 'csv_and_pdf_match': True, 'archive_retry_preserved': True,
            'restored_tables': len(source), 'restored_rows_equal': True, 'restored_csv_equal': True,
            'restored_sessions_empty': True, 'checks': checks, 'unexpected_browser_errors': errors,
            'scope': 'Actual Supabase preview branch Auth and PostgreSQL; shipped server.py on local HTTPS; synthetic rows only; branch dump restored into isolated local PostgreSQL; not managed hosted restore or production ingress'}, indent=2))
        print('Hosted Auth, browser clocking/reporting, archive retry and branch-to-local restore passed.', flush=True)
    except Exception as error:
        message = str(error)
        for value in [config['database_password'], *(row['auth_password'] for row in config['owners']),
                      *(row['pin'] for row in config['owners']), *pins, *tokens]:
            if value: message = message.replace(value, '[redacted]')
        location = [{'file': Path(frame.filename).name, 'line': frame.lineno, 'function': frame.name}
                    for frame in traceback.extract_tb(error.__traceback__)]
        (evidence / 'result.json').write_text(json.dumps({'result': 'failed', 'error_type': type(error).__name__,
            'error': message, 'location': location, 'checks': checks, 'unexpected_browser_errors': errors}, indent=2))
        print('Hosted branch rehearsal failed:', type(error).__name__, message[:600], location[-1:], flush=True)
        raise SystemExit(1) from None
    finally:
        app.logger.removeHandler(handler); httpd.shutdown(); thread.join(timeout=5)
