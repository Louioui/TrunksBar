"""Keyboard-only owner/employee interactions against isolated HTTP/PostgreSQL.

Focus is reached through actual Tab keys, never DOM focus/click/fill. This is
interaction evidence, not a substitute for a human screen-reader evaluation.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import csv
import json
from pathlib import Path
import secrets
from tempfile import mkdtemp
from threading import Thread
from uuid import uuid4

from flask import Flask, send_from_directory
from playwright.sync_api import sync_playwright, expect
from pypdf import PdfReader
import psycopg
from werkzeug.serving import make_server

from accessibility_support import audit_page, measure_obscured_solid_contrast
from staff_api import staff_api
from staff_auth import SupabaseOwnerAuth
from staff_repository import StaffRepository
from staff_soak_fixture import QuietHandler

ROOT = Path(__file__).resolve().parents[1]


def check_keyboard(dsn):
    evidence = Path(mkdtemp(prefix='trunks-staff-keyboard-'))
    print(f'Keyboard evidence: {evidence}', flush=True)
    repo = StaffRepository(dsn+' user=trunks_staff_test_login', require_tls=False,
                           pin_lookup_key=secrets.token_bytes(32))
    owner, organization = uuid4(), uuid4()
    with psycopg.connect(dsn) as db:
        db.execute('insert into auth.users values (%s)', (owner,))
        db.execute("insert into trunks_staff.organizations(id,name) values (%s,'Synthetic keyboard venue')", (organization,))
        db.execute("insert into trunks_staff.owner_users(id,organization_id,display_name) values (%s,%s,'Synthetic keyboard owner')", (owner, organization))
    app = Flask(__name__, template_folder=str(ROOT/'templates'))
    app.register_blueprint(staff_api(SupabaseOwnerAuth('https://keyboard.example.invalid', 'synthetic', repo),
                                     repo, owner_pin_only=True))

    @app.get('/<path:name>')
    def asset(name):
        if name in ('style.css', 'supabase-owner.css', 'supabase-owner.js', 'supabase-clock.js'):
            return send_from_directory(ROOT, name)
        if name.startswith('assets/'):
            return send_from_directory(ROOT/'assets', name[7:])
        if name == 'favicon.ico':
            return '', 204
        return '', 404

    server = make_server('127.0.0.1', 0, app, threaded=True, request_handler=QuietHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f'http://127.0.0.1:{server.server_port}'
    checks, errors, accessibility = [], [], []

    def tab_to(page, selector):
        target = page.locator(selector)
        expect(target).to_be_visible()
        for _ in range(150):
            if target.evaluate('e => e === document.activeElement'):
                return
            page.keyboard.press('Tab')
        raise AssertionError(f'Keyboard cannot reach {selector}')

    def type_into(page, selector, value):
        tab_to(page, selector)
        page.keyboard.type(value)

    def activate(page, selector):
        tab_to(page, selector)
        page.keyboard.press('Enter')

    def choose(page, selector, value):
        tab_to(page, selector)
        label = page.locator(selector).evaluate(
            '(e, value) => Array.from(e.options).find(option => option.value === value).label', value)
        # Native macOS Chromium selects support keyboard type-ahead; Home/Down
        # do not commit their pending option in the headless native control.
        page.keyboard.type(label)
        page.keyboard.press('Tab')
        assert page.locator(selector).input_value() == value, selector

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='chrome', headless=True)
            for width in (390, 1180):
                context = browser.new_context(viewport={'width': width, 'height': 850},
                                              reduced_motion='reduce', accept_downloads=True)
                console, clock = context.new_page(), context.new_page()
                for page in (console, clock):
                    page.on('pageerror', lambda error: errors.append(str(error)))
                    page.on('console', lambda entry: errors.append(entry.text) if entry.type == 'error' else None)

                def provider_login(route):
                    provider = uuid4()
                    with psycopg.connect(dsn) as db:
                        db.execute('insert into auth.sessions values (%s,%s)', (provider, owner))
                    token = 'own_'+secrets.token_urlsafe(32)
                    assert repo.create_owner_session(owner, provider, token,
                                                     datetime.now(timezone.utc)+timedelta(minutes=20))
                    route.fulfill(json={'token': token})

                console.route('**/api/staff/owner/sign-in', provider_login)
                console.goto(origin+'/api/staff/owner/console')
                type_into(console, '#owner-login [name=pin]', '7943216851')
                activate(console, '#owner-login button')
                expect(console.locator('#owner-dashboard')).to_be_visible()
                code = f'TB-{9700+width}'
                name = f'Synthetic keyboard worker {width}'
                type_into(console, '#owner-add-employee [name=full_name]', name)
                type_into(console, '#owner-add-employee [name=employee_code]', code)
                choose(console, '#owner-add-employee [name=role]', 'Bartender')
                activate(console, '#owner-add-employee button')
                expect(console.locator('#owner-employees')).to_contain_text(name)
                with psycopg.connect(dsn) as db:
                    worker = db.execute('select id from trunks_staff.employees where organization_id=%s and employee_code=%s',
                                        (organization, code)).fetchone()[0]
                choose(console, '#owner-reset-pin [name=employee_id]', str(worker))
                activate(console, '#owner-reset-pin summary')
                pin = str(secrets.randbelow(900000)+100000)
                type_into(console, '#owner-reset-pin [name=pin]', pin)
                console.once('dialog', lambda dialog: dialog.accept())
                activate(console, '#owner-reset-pin button[type=submit]')
                expect(console.locator('#owner-access-message')).to_contain_text('New PIN saved.')
                clock.goto(origin+'/api/staff/team/clock')
                type_into(clock, '#pin-form [name=pin]', pin)
                activate(clock, '#pin-form button')
                expect(clock.locator('#employee-name')).to_have_text(f'{name} · {code}')
                activate(clock, '#punch-action')
                expect(clock.locator('#clock-message')).to_contain_text('Clock-in saved.')
                # Reauthenticate deliberately before the separate checkout visit.
                clock.reload()
                type_into(clock, '#pin-form [name=pin]', pin)
                activate(clock, '#pin-form button')
                expect(clock.locator('#punch-action')).to_contain_text('Clock out')
                type_into(clock, '#punch-form [name=pos_tips]', '10.25')
                type_into(clock, '#punch-form [name=cash_tips]', '0')
                activate(clock, '#punch-action')
                expect(clock.locator('#clock-message')).to_contain_text('Clock-out saved.')
                activate(console, '#owner-refresh')
                activate(console, '#owner-timecard-filter button[type=submit]')
                expect(console.locator('#owner-timecards')).to_contain_text(name)
                tab_to(console, '#owner-report-scroll')
                for _ in range(45):
                    console.keyboard.press('ArrowLeft')
                console.wait_for_function("document.querySelector('#owner-report-scroll').scrollLeft < 1")
                for _ in range(45):
                    console.keyboard.press('ArrowRight')
                console.wait_for_function("document.querySelector('#owner-report-scroll').scrollLeft > 100")
                console.screenshot(path=str(evidence/f'keyboard-table-{width}.png'))
                with console.expect_download() as download:
                    activate(console, '#owner-export')
                csv_file = evidence/f'keyboard-{width}.csv'
                download.value.save_as(csv_file)
                rows = list(csv.DictReader(csv_file.read_text(encoding='utf-8-sig').splitlines()))
                row = next(row for row in rows if row['Employee'] == name)
                assert (Decimal(row['POS tips']), Decimal(row['Cash tips']), Decimal(row['Total reported'])) == (Decimal('10.25'), 0, Decimal('10.25')), row
                expect(console.get_by_role('group', name='Report summary', exact=True)).to_be_visible()
                cdp = console.context.new_cdp_session(console)
                ax = cdp.send('Accessibility.getFullAXTree')['nodes']
                assert any(not node.get('ignored') and node.get('role', {}).get('value') == 'group'
                           and node.get('name', {}).get('value') == 'Report summary' for node in ax)
                cdp.detach()
                with psycopg.connect(dsn) as db:
                    assert db.execute('select count(*),count(*) filter(where clock_out_at is null) from trunks_staff.timecards where employee_id=%s',
                                      (worker,)).fetchone() == (1, 0)
                    assert db.execute('select pos_tips,cash_tips,total_reported from trunks_staff.tip_reports where employee_id=%s',
                                      (worker,)).fetchone() == (Decimal('10.25'), 0, Decimal('10.25'))
                for page, label in ((console, 'owner'), (clock, 'employee')):
                    scan = audit_page(page, f'{label}-{width}', evidence)
                    if scan:
                        scan['separate_solid_contrast_measurements'] = measure_obscured_solid_contrast(page, f'{label}-{width}', evidence)
                        accessibility.append(scan)
                        assert not scan['violations'], scan
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1')
                    page.screenshot(path=str(evidence/f'{label}-{width}.png'))
                # Capture the report before the separate keyboard/native-preview
                # action. Starting a second print while preview is open is not
                # supported by headless Chrome and is not an app failure.
                pdf_file = evidence/f'keyboard-report-{width}.pdf'
                console.pdf(path=str(pdf_file), format='Letter', landscape=True,
                            print_background=True, prefer_css_page_size=True)
                document = PdfReader(pdf_file)
                pdf_text = '\n'.join(page.extract_text() for page in document.pages)
                assert len(document.pages) == 1 and name in ' '.join(pdf_text.split()) and '10.25' in pdf_text
                console.evaluate("window.__keyboardPrintEvents = 0; addEventListener('beforeprint', () => window.__keyboardPrintEvents++)")
                activate(console, '#owner-print')
                console.wait_for_function('window.__keyboardPrintEvents > 0')
                checks.append({'width': width, 'keyboard_only_owner_add_pin_report_csv': 'passed',
                               'keyboard_print_button_activation': 'beforeprint event observed',
                               'keyboard_horizontal_report_scrolling': 'passed',
                               'named_report_summary_in_accessibility_tree': True,
                               'native_print_dialog_completion': 'not certified by this headless profile',
                               'keyboard_only_employee_signin_punch_tips': 'passed',
                               'timecards': 1, 'open_timecards': 0, 'pos_tips': '10.25', 'cash_tips': '0.00'})
                context.close()
            browser.close()
        assert not errors, errors
        (evidence/'result.json').write_text(json.dumps({'result': 'passed', 'checks': checks,
            'accessibility': accessibility, 'browser_errors': errors,
            'scope': 'Actual Tab/type/Enter/native select type-ahead interactions with isolated HTTP/database; only owner provider sign-in stubbed; not human screen-reader certification'}, indent=2))
    except BaseException as error:
        (evidence/'result.json').write_text(json.dumps({'result': 'failed', 'checks': checks,
            'error_type': type(error).__name__, 'error': str(error), 'browser_errors': errors}, indent=2))
        raise
    finally:
        server.shutdown()
        thread.join(timeout=5)
