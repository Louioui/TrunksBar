"""Real local weekly-export retry, browser feedback and immutable download checks."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import secrets
from tempfile import mkdtemp
from threading import Thread
from unittest.mock import patch
from uuid import uuid4

from flask import Flask, jsonify, request, send_from_directory
from playwright.sync_api import sync_playwright
import psycopg
from werkzeug.serving import make_server

from staff_api import staff_api
from staff_auth import SupabaseOwnerAuth
from staff_reports import list_weekly_export_jobs, run_scheduled_weekly_csv
from staff_repository import StaffRepository
from staff_soak_fixture import QuietHandler

ROOT = Path(__file__).resolve().parents[1]


def check_export_ui(dsn):
    evidence = Path(mkdtemp(prefix='trunks-export-ui-'))
    print(f'Export UI evidence: {evidence}', flush=True)
    directory = evidence/'archives'
    repository = StaffRepository(dsn+' user=trunks_staff_test_login', require_tls=False,
                                 pin_lookup_key=secrets.token_bytes(32))
    owner, organization, auth_session, card = uuid4(), uuid4(), uuid4(), uuid4()
    with psycopg.connect(dsn) as connection:
        connection.execute('insert into auth.users values (%s)', (owner,))
        connection.execute('insert into auth.sessions values (%s,%s)', (auth_session,owner))
        connection.execute("insert into trunks_staff.organizations(id,name) values (%s,'Synthetic export UI')", (organization,))
        connection.execute("insert into trunks_staff.owner_users(id,organization_id,display_name) values (%s,%s,'Synthetic owner')", (owner,organization))
    employee = repository.create_employee(owner, 'TB-8601','Synthetic archive worker','Bartender')
    assert repository.reset_employee_pin(owner, employee, '786021')
    with psycopg.connect(dsn) as connection:
        connection.execute("""insert into trunks_staff.timecards(id,organization_id,employee_id,shift_role,clock_in_at,clock_out_at,source)
            values (%s,%s,%s,'Bartender','2026-11-01T03:00:00Z','2026-11-01T08:00:00Z','PIN')""", (card,organization,employee))
        connection.execute("""insert into trunks_staff.tip_reports(organization_id,employee_id,timecard_id,report_date,pos_tips,cash_tips)
            values (%s,%s,%s,'2026-10-31',12.25,3.50)""", (organization,employee,card))
    roles = ('Bartender', 'Barback', 'DJ', 'Security')
    for index, role in enumerate(roles):
        worker = repository.create_employee(owner, f'TB-861{index}', f'Synthetic {role}', role)
        with psycopg.connect(dsn) as connection:
            connection.execute("""insert into trunks_staff.timecards
                (organization_id,employee_id,shift_role,clock_in_at,clock_out_at,source)
                values (%s,%s,%s,'2026-11-15T19:00:00Z','2026-11-15T20:00:00Z','PIN')""",
                (organization,worker,role))
    owner_token = 'own_'+secrets.token_urlsafe(32)
    assert repository.create_owner_session(owner, auth_session, owner_token,datetime.now(timezone.utc)+timedelta(minutes=30))
    with patch.object(repository,'owner_timecards',side_effect=psycopg.OperationalError('Synthetic query outage')):
        try:
            run_scheduled_weekly_csv(repository,owner,directory,now=datetime(2026,11,3,16,tzinfo=timezone.utc))
        except psycopg.OperationalError:
            pass
        else:
            raise AssertionError('The failed export unexpectedly succeeded')
    assert list_weekly_export_jobs(directory,organization)[0]['status']=='failed'
    app = Flask(__name__,template_folder=str(ROOT/'templates'))
    app.register_blueprint(staff_api(SupabaseOwnerAuth('https://export-ui.example.invalid','synthetic',repository),
                                     repository,weekly_archive_dir=directory,owner_pin_only=True,public_owner_id=owner))
    simulated_outages = [1]
    @app.before_request
    def one_api_failure():
        if request.path.endswith('/2026-10-26/retry') and simulated_outages[0]:
            simulated_outages[0] -= 1
            return jsonify(error='The weekly export is temporarily unavailable. Try again.'),503
    @app.get('/<path:path>')
    def asset(path):
        if path in ('style.css','supabase-owner.css','supabase-owner.js','team-clock.css','supabase-clock.js'):
            return send_from_directory(ROOT,path)
        if path.startswith('staff-app/'):
            response = send_from_directory(ROOT/'staff-app',path.removeprefix('staff-app/'))
            if path == 'staff-app/sw.js':
                response.headers['Service-Worker-Allowed'] = '/'
            return response
        if path.startswith('assets/'):
            return send_from_directory(ROOT/'assets',path[7:])
        if path=='favicon.ico':
            return '',204
        return '',404
    server=make_server('127.0.0.1',0,app,threaded=True,request_handler=QuietHandler)
    thread=Thread(target=server.serve_forever,daemon=True)
    thread.start()
    errors=[]
    console=[]
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chrome',headless=True)
            def open_console(width):
                page=browser.new_page(viewport={'width':width,'height':850},accept_downloads=True)
                page.route('**/api/staff/owner/sign-in',lambda route:route.fulfill(json={'token':owner_token}))
                page.on('pageerror',lambda error:errors.append(str(error)))
                page.on('console',lambda entry:console.append(entry.text) if entry.type=='error' else None)
                page.goto(f'http://127.0.0.1:{server.server_port}/api/staff/owner/console')
                assert page.title()=='Owner Console pilot | Trunks Bar'
                page.locator('#owner-login [name=pin]').fill('7943216851')
                page.locator('#owner-login button').click()
                page.wait_for_selector('#owner-dashboard:not([hidden])')
                assert page.get_by_role('heading',name='Shift schedule',include_hidden=True).count() == 0
                assert page.get_by_role('heading',name='Drink menu',exact=True,include_hidden=True).count() == 0
                page.locator('#owner-website-status').get_by_text('Website drafts loaded.',exact=False).wait_for()
                assert page.locator('#owner-website-event-form').is_visible()
                assert page.locator('#owner-website-happy-form').is_visible()
                page.locator('#owner-archive summary').click()
                return page
            page=open_console(390)
            retry=page.get_by_role('button',name='Retry Oct 26, 2026 to Nov 1, 2026 export')
            retry.wait_for()
            assert 'Needs attention' in page.locator('#owner-archive-weeks').inner_text()
            retry.click()
            page.locator('#owner-archive-status').get_by_text('temporarily unavailable',exact=False).wait_for()
            assert retry.is_enabled()
            assert list_weekly_export_jobs(directory,organization)[0]['status']=='failed'
            page.locator('#owner-archive-status').scroll_into_view_if_needed()
            page.screenshot(path=str(evidence/'mobile-export-failure.png'))
            retry.click()
            page.locator('#owner-archive-status').get_by_text('Weekly CSV saved.',exact=False).wait_for()
            job,=list_weekly_export_jobs(directory,organization)
            assert (job['status'],job['attempts'],job['row_count'])==('completed',2,1)
            archive=directory/str(organization)/job['filename']
            original=archive.read_bytes()
            assert sha256(original).hexdigest()==job['sha256']
            assert b'12.25' in original and b'15.75' in original
            assert b'Cash tips' not in original and b'Barback earnings' not in original
            assert not page.get_by_role('button',name='Retry Oct 26, 2026 to Nov 1, 2026 export').count()
            def download(page):
                with page.expect_download() as pending:
                    page.get_by_role('button',name='Download Oct 26, 2026 to Nov 1, 2026 CSV').click()
                downloaded=pending.value
                assert downloaded.suggested_filename==job['filename']
                assert Path(downloaded.path()).read_bytes()==original
            download(page)
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            page.locator('#owner-archive-status').scroll_into_view_if_needed()
            page.screenshot(path=str(evidence/'mobile-export-saved.png'))
            page.set_viewport_size({'width':320,'height':850})
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            page.screenshot(path=str(evidence/'narrow-export-saved.png'))
            with psycopg.connect(dsn) as connection:
                connection.execute('update trunks_staff.tip_reports set pos_tips=99 where timecard_id=%s',(card,))
            desktop=open_console(1180)
            happy = desktop.locator('#owner-website-happy')
            assert happy.get_by_role('button').count() == 1
            happy.locator('[name=opens]').fill('14:00')
            happy.locator('[name=ends]').fill('19:00')
            happy.get_by_role('button',name='Publish Happy Hour').click()
            happy.get_by_text('Happy Hour published.',exact=True).wait_for()
            live = desktop.request.get(f'http://127.0.0.1:{server.server_port}/api/staff/public/website/happy_hour').json()
            assert live['content'] == {'opens':'14:00', 'ends':'19:00', 'mode':'schedule', 'override_until':None}
            desktop.get_by_role('button',name='Download Oct 26, 2026 to Nov 1, 2026 CSV').wait_for()
            desktop.locator('#owner-archive-refresh').click()
            download(desktop)
            desktop.locator('#owner-archive-status').scroll_into_view_if_needed()
            desktop.screenshot(path=str(evidence/'desktop-export-saved.png'))
            assert archive.read_bytes()==original
            report = desktop.locator('#owner-timecard-filter')
            for field in ('from', 'through'):
                report.locator(f'[name={field}]').fill('2026-11-15')
            assert report.locator('[name=role]').count() == 0
            for role in roles:
                report.locator('[name=employee_id]').select_option(f'role:{role}')
                with desktop.expect_response(lambda response: '/owner/timecards?' in response.url) as response:
                    report.get_by_role('button',name='Apply filters').click()
                payload = response.value.json()
                assert [row['shift_role'] for row in payload['timecards']] == [role]
                assert f'Synthetic {role}' in payload['csv']
                assert all(f'Synthetic {other}' not in payload['csv'] for other in roles if other != role)
                desktop.locator('#owner-report-status').get_by_text('1 timecard',exact=False).wait_for()
                assert 'Managers' not in desktop.locator('#owner-report-status').inner_text()
            report.locator('[name=employee_id]').select_option('')
            desktop.locator('#owner-missed-timecard summary').click()
            missed = desktop.locator('#owner-add-timecard')
            missed.locator('[name=employee_id]').select_option(str(employee))
            for field, value in (('clock_in', '2026-11-16T10:00'), ('clock_out', '2026-11-16T16:00'),
                                 ('break_start', '2026-11-16T12:00'), ('break_end', '2026-11-16T12:30')):
                missed.locator(f'[name={field}]').fill(value)
            missed.locator('[name=reason]').fill('Both punches were missed')
            missed.get_by_role('button',name='Save missed timecard').click()
            missed.get_by_text('Missed timecard saved.').wait_for()
            row = desktop.locator('#owner-timecards tr').filter(has_text='Synthetic archive worker')
            row.get_by_text('0h 30m',exact=True).wait_for()
            row.get_by_role('button',name='Correct timecard for Synthetic archive worker').click()
            correction = desktop.locator('#owner-correction')
            correction.locator('[name=break_end]').fill('2026-11-16T12:20')
            correction.locator('[name=reason]').fill('Corrected break end')
            correction.get_by_role('button',name='Save correction').click()
            row.get_by_text('0h 20m',exact=True).wait_for()

            team = browser.new_page(viewport={'width':390,'height':850})
            team.on('pageerror',lambda error:errors.append(str(error)))
            team.goto(f'http://127.0.0.1:{server.server_port}/api/staff/team/clock')
            def employee_sign_in():
                form = team.locator('#pin-form')
                form.locator('[name=pin]').fill('786021')
                form.get_by_role('button',name='Sign in with PIN',exact=True).click()
                team.locator('#clock-session:not([hidden])').wait_for()
            employee_sign_in()
            team.get_by_role('button',name='Clock in',exact=True).click()
            team.locator('#clock-message').get_by_text('Clock-in saved.').wait_for()
            employee_sign_in()
            team.get_by_role('button',name='Start break',exact=True).click()
            team.locator('#clock-message').get_by_text('Break started.').wait_for()
            employee_sign_in()
            assert team.get_by_role('button',name='Clock out',exact=True).is_disabled()
            team.get_by_role('button',name='End break',exact=True).click()
            team.locator('#clock-message').get_by_text('Break ended.').wait_for()
            employee_sign_in()
            team.locator('#punch-form [name=pos_tips]').fill('21.50')
            team.get_by_role('button',name='Clock out',exact=True).click()
            team.locator('#clock-message').get_by_text('Clock-out saved.').wait_for()
            assert not errors,errors
            unexpected=[line for line in console if '503 (SERVICE UNAVAILABLE)' not in line]
            assert not unexpected,unexpected
            assert len(console)<=1,console
            browser.close()
        result={'result':'passed','viewports':[320,390,1180],'initial_query_failure_recorded':True,
            'temporary_retry_api_failure_recovered':True,'api_and_database_retry':'real local PostgreSQL',
            'browser_provider_login':'stubbed; later requests use stored owner session',
            'attempts':job['attempts'],'row_count':job['row_count'],'archive_sha256':job['sha256'],
            'later_tip_change_preserved_archive':True,'unexpected_browser_errors':0}
        (evidence/'result.json').write_text(json.dumps(result,indent=2))
        print(json.dumps(result),flush=True)
    finally:
        server.shutdown()
        thread.join(timeout=5)
