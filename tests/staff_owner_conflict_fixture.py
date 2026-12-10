"""Two-owner stale-form conflicts through the real staff API and database."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import secrets
from threading import Barrier, Thread
from pathlib import Path
from tempfile import mkdtemp
from uuid import uuid4

from flask import Flask, send_from_directory
import psycopg
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

from staff_api import staff_api
from staff_auth import SupabaseOwnerAuth
from staff_repository import StaffRepository
from staff_soak_fixture import QuietHandler

ROOT = Path(__file__).resolve().parents[1]


def check_owner_conflicts(dsn, repetitions=100):
    assert 1 <= repetitions <= 100
    repository = StaffRepository(dsn + " user=trunks_staff_test_login", require_tls=False,
                                 pin_lookup_key=secrets.token_bytes(32))
    owners, organization = (uuid4(), uuid4()), uuid4()
    now = datetime.now(timezone.utc)
    with psycopg.connect(dsn) as connection:
        connection.execute("insert into trunks_staff.organizations(id,name) values (%s,'Synthetic owner conflicts')", (organization,))
        for owner in owners:
            connection.execute("insert into auth.users values (%s)", (owner,))
            connection.execute("insert into trunks_staff.owner_users(id,organization_id,display_name) values (%s,%s,'Synthetic owner')",
                               (owner, organization))
    app = Flask(__name__, template_folder=str(ROOT / "templates"))
    app.register_blueprint(staff_api(SupabaseOwnerAuth("https://conflict.example.invalid", "synthetic", repository),
                                     repository, owner_pin_only=True))
    @app.get('/<path:path>')
    def asset(path):
        if path in ('style.css', 'supabase-owner.css', 'supabase-owner.js'):
            return send_from_directory(ROOT, path)
        if path.startswith('assets/'):
            return send_from_directory(ROOT / 'assets', path[7:])
        if path == 'favicon.ico':
            return '', 204
        return '', 404
    headers = []
    for owner in owners:
        auth_session = uuid4()
        with psycopg.connect(dsn) as connection:
            connection.execute("insert into auth.sessions values (%s,%s)", (auth_session, owner))
        token = "own_" + secrets.token_urlsafe(32)
        assert repository.create_owner_session(owner, auth_session, token, now + timedelta(hours=1))
        headers.append({"Authorization": "Bearer " + token})
    employee = repository.create_employee(owners[0], "TB-8301", "Synthetic shared employee", "Security")
    assert repository.reset_employee_pin(owners[0], employee, "799990")

    def call(path, body, index):
        return app.test_client().post("/api/staff/owner/" + path, json=body, headers=headers[index])

    def simultaneous(left, right):
        barrier = Barrier(2, timeout=5)
        def invoke(index):
            barrier.wait()
            return (left if index == 0 else right)()
        with ThreadPoolExecutor(max_workers=2) as workers:
            tasks = [workers.submit(invoke, index) for index in range(2)]
            return [task.result(timeout=10) for task in tasks]

    path = f"employees/{employee}/pin"
    for iteration in range(repetitions):
        overview = app.test_client().get("/api/staff/owner/overview", headers=headers[0]).json
        worker = next(row for row in overview["employees"] if row["id"] == str(employee))
        # The pre-fix API ignored this precondition, allowing both owners to
        # overwrite the same employee access state without a conflict.
        version = worker.get("access_version", "0" * 64)
        pins = [str(800000 + iteration * 2), str(800001 + iteration * 2)]
        results = simultaneous(lambda: call(path, {"pin": pins[0], "access_version": version}, 0),
                               lambda: call(path, {"pin": pins[1], "access_version": version}, 1))
        statuses = [result.status_code for result in results]
        assert sorted(statuses) == [200, 409], ("Concurrent PIN resets silently overwrote one another", statuses)
        winner = statuses.index(200)
        assert repository.sign_in_with_pin(pins[winner], client_address="192.0.2.83")
        assert repository.sign_in_with_pin(pins[1-winner], client_address=f"192.0.2.{100+iteration}") is None
        assert call(path, {"pin": pins[winner], "access_version": version}, winner).status_code == 409
        # A fresh owner view can deliberately perform a later reset.
        latest = app.test_client().get("/api/staff/owner/overview", headers=headers[0]).json
        changed = next(row for row in latest["employees"] if row["id"] == str(employee))
        assert changed["access_version"] != version
        assert "pin_hash" not in changed and "setup_code_hash" not in changed
        with psycopg.connect(dsn) as connection:
            assert connection.execute("select count(*) from trunks_staff.audit_events where entity_id=%s and action='pin_reset'",
                                      (employee,)).fetchone() == (iteration + 2,)
        if (iteration + 1) % 10 == 0:
            print(f"Owner PIN conflicts: {iteration+1}/{repetitions} passed.", flush=True)

    for iteration in range(repetitions):
        overview = app.test_client().get("/api/staff/owner/overview", headers=headers[0]).json
        worker = next(row for row in overview["employees"] if row["id"] == str(employee))
        version = worker["access_version"]
        setup_path = f"employees/{employee}/setup-code"
        results = simultaneous(lambda: call(setup_path, {"access_version": version}, 0),
                               lambda: call(setup_path, {"access_version": version}, 1))
        statuses = [response.status_code for response in results]
        assert sorted(statuses) == [200, 409], statuses
        issued = results[statuses.index(200)].json["setup_code"]
        latest = app.test_client().get("/api/staff/owner/overview", headers=headers[0]).json
        stale_after_redemption = next(row for row in latest["employees"] if row["id"] == str(employee))["access_version"]
        pin = str(810000 + iteration)
        redeemed = app.test_client().post("/api/staff/team/setup", json={"setup_code": issued, "pin": pin, "confirm": pin})
        assert redeemed.status_code == 200
        assert call(path, {"pin": "899999", "access_version": stale_after_redemption}, 0).status_code == 409
        assert repository.sign_in_with_pin(pin, client_address="192.0.2.85")
        with psycopg.connect(dsn) as connection:
            assert connection.execute("select count(*) from trunks_staff.audit_events where entity_id=%s and action='pin_setup_issued'",
                                      (employee,)).fetchone() == (iteration + 1,)
        if (iteration + 1) % 10 == 0:
            print(f"Owner setup-code conflicts: {iteration+1}/{repetitions} passed.", flush=True)

    for iteration in range(repetitions):
        shift = uuid4()
        start = now + timedelta(days=10, hours=iteration * 4)
        repository.assign_shift(owners[0], employee, shift, "Security", start, start + timedelta(hours=2))
        changes = [{"version": 1, "cancel": False, "starts_at": (start + timedelta(minutes=offset)).isoformat(),
                    "ends_at": (start + timedelta(hours=2)).isoformat()} for offset in (15, 30)]
        results = simultaneous(lambda: call(f"schedules/{shift}/change", changes[0], 0),
                               lambda: call(f"schedules/{shift}/change", changes[1], 1))
        assert sorted(result.status_code for result in results) == [200, 409]
        with psycopg.connect(dsn) as connection:
            assert connection.execute("select version from trunks_staff.schedules where id=%s", (shift,)).fetchone() == (2,)
            assert connection.execute("select count(*) from trunks_staff.audit_events where entity_id=%s and action='schedule_changed'",
                                      (shift,)).fetchone() == (1,)
    print(f"Passed {repetitions} PIN-reset, {repetitions} setup-code and {repetitions} schedule-edit pairs with exact audit counts.", flush=True)
    server = make_server('127.0.0.1', 0, app, threaded=True, request_handler=QuietHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    evidence = Path(mkdtemp(prefix='trunks-owner-access-browser-'))
    print(f"Owner access browser evidence: {evidence}", flush=True)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='chrome', headless=True)
            pages = []
            errors = []
            def login_response(value):
                def handle(route):
                    route.fulfill(json={'token': value})
                return handle
            for index, width in enumerate((1180, 390)):
                page = browser.new_page(viewport={'width': width, 'height': 844})
                owner_token = headers[index]['Authorization'].removeprefix('Bearer ')
                page.route('**/api/staff/owner/sign-in', login_response(owner_token))
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.goto(f'http://127.0.0.1:{server.server_port}/api/staff/owner/console')
                assert page.title() == 'Owner Console pilot | Trunks Bar'
                page.locator('#owner-login [name="pin"]').fill('7943216851')
                page.locator('#owner-login button').click()
                page.wait_for_selector('#owner-dashboard:not([hidden])')
                page.locator('#owner-reset-pin [name="employee_id"]').select_option(str(employee))
                page.locator('#owner-reset-pin summary').click()
                pages.append(page)
            first, stale = pages
            def save_pin(page, pin):
                page.locator('#owner-reset-pin [name="pin"]').fill(pin)
                page.once('dialog', lambda dialog: dialog.accept())
                page.locator('#owner-reset-pin button[type="submit"]').click()
            save_pin(first, '899991')
            first.locator('#owner-access-message').get_by_text('New PIN saved.', exact=False).wait_for()
            save_pin(stale, '899992')
            stale.locator('#owner-access-message').get_by_text('Employee sign-in access changed', exact=False).wait_for()
            assert stale.locator('#owner-access-refresh').is_visible()
            assert repository.sign_in_with_pin('899991', client_address='192.0.2.86')
            assert repository.sign_in_with_pin('899992', client_address='192.0.2.87') is None
            stale.locator('#owner-access-message').scroll_into_view_if_needed()
            stale.screenshot(path=str(evidence / 'mobile-stale-pin.png'))
            assert stale.evaluate('document.documentElement.scrollWidth <= innerWidth')
            stale.locator('#owner-access-refresh').click()
            stale.locator('#owner-access-message').get_by_text('Employee access refreshed.', exact=False).wait_for()
            save_pin(stale, '899992')
            stale.locator('#owner-access-message').get_by_text('New PIN saved.', exact=False).wait_for()
            prior_access = first.locator('#owner-reset-pin [name="employee_id"]').evaluate(
                'select => select.selectedOptions[0].dataset.accessVersion')
            first.locator('#owner-refresh').click()
            first.wait_for_function("prior => document.querySelector('#owner-reset-pin [name=employee_id]').selectedOptions[0].dataset.accessVersion !== prior",
                                    arg=prior_access)
            first.locator('#owner-refresh:not([disabled])').wait_for()
            first.locator('#owner-issue-setup').click()
            first.wait_for_selector('#owner-setup-result:not([hidden])')
            issued = first.locator('#owner-setup-code').inner_text()
            stale.locator('#owner-issue-setup').click()
            stale.locator('#owner-access-message').get_by_text('Employee sign-in access changed', exact=False).wait_for()
            assert app.test_client().post('/api/staff/team/setup', json={
                'setup_code': issued, 'pin': '899993', 'confirm': '899993'}).status_code == 200
            first.locator('#owner-access-message').scroll_into_view_if_needed()
            first.screenshot(path=str(evidence / 'desktop-setup-code.png'), mask=[first.locator('#owner-setup-code')])
            assert not errors, errors
            browser.close()
        print('Desktop/mobile stale PIN and setup-code forms rejected; inline refresh recovered and the winning code redeemed.', flush=True)
    finally:
        server.shutdown()
        thread.join(timeout=5)
