"""Synthetic credentials used by the isolated PostgreSQL workflow check."""

import hashlib
import hmac
from io import BytesIO
import json
import secrets
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from datetime import datetime, timedelta, timezone
from tempfile import TemporaryDirectory
from threading import Barrier
from time import monotonic, sleep
from unittest.mock import Mock
from uuid import uuid4

import psycopg
from flask import Flask
from psycopg.errors import LockNotAvailable

from staff_repository import StaffRepository
from staff_api import staff_api
from staff_auth import OwnerPinLogin, SupabaseOwnerAuth
from staff_reports import PACIFIC, run_scheduled_weekly_csv
from test_staff_auth import auth_token


def simultaneous_requests(operation):
    barrier = Barrier(2, timeout=5)

    def request():
        barrier.wait()
        return operation()

    with ThreadPoolExecutor(max_workers=2) as executor:
        requests = [executor.submit(request) for _ in range(2)]
        return [pending.result(timeout=10) for pending in requests]


def check_demo_sign_ins(dsn):
    lookup_key = secrets.token_bytes(32)
    repository = StaffRepository(
        dsn + " user=trunks_staff_test_login", require_tls=False, pin_lookup_key=lookup_key
    )
    app = Flask(__name__)
    app.register_blueprint(staff_api(Mock(), repository, enable_simulation=True))
    client = app.test_client()
    owner = uuid4()
    with psycopg.connect(dsn) as connection:
        org = connection.execute(
            "insert into trunks_staff.organizations(name) values ('Demo Sign-ins') returning id"
        ).fetchone()[0]
        connection.execute("insert into auth.users values (%s)", (owner,))
        connection.execute(
            "insert into trunks_staff.owner_users(id,organization_id,display_name) values (%s,%s,'Demo Owner')",
            (owner, org),
        )
    initial_status = repository.owner_punch_status(owner, org)
    assert initial_status["last_clock_in"] is None and initial_status["last_clock_out"] is None
    assert repository.owner_punch_status(owner, uuid4()) is None
    for index, role in enumerate(("Bartender", "Barback", "Security"), 1):
        code = f"TB-{index:04d}"
        pin = f"65432{index}"
        worker = repository.create_employee(owner, code, f"Demo {role}", role)
        assert repository.reset_employee_pin(owner, worker, pin)
        token = repository.sign_in_with_pin(pin, client_address="192.0.2.10")
        assert repository.team_clock_status(token)["employee_code"] == code
        card, second_card = simultaneous_requests(lambda: repository.punch_with_session(token))
        assert card == second_card and card is not None
        amounts = {
            "Bartender": {"pos_tips": Decimal("10.00"), "cash_tips": Decimal("2.50")},
            "Barback": {"barback_earnings": Decimal("12.50")},
            "Security": {},
        }[role]
        assert simultaneous_requests(
            lambda: repository.punch_with_session(token, timecard_id=card, **amounts)
        ) == [card, card]
        assert repository.punch_with_session(token) == card
        assert repository.team_clock_status(token)["open_timecard_id"] is None
        history = repository.team_clock_status(token)["recent_timecards"]
        assert len(history) == 1 and history[0]["role"] == role
        assert history[0]["total_reported"] == ("12.50" if amounts else None)
        with psycopg.connect(dsn) as connection:
            assert connection.execute(
                "select id from trunks_staff.timecards where employee_id = %s", (worker,)
            ).fetchall() == [(card,)]
            expected = [(Decimal("12.50"),)] if amounts else []
            assert connection.execute(
                "select total_reported from trunks_staff.tip_reports where timecard_id = %s", (card,)
            ).fetchall() == expected
        pin_token = token
        for kind in ("NFC_CARD", "NFC_KEYFOB", "QR_BADGE"):
            source = "SIMULATED_" + kind
            credential = secrets.token_urlsafe(24)
            digest = hmac.digest(lookup_key, f"trunks-demo:{source}:{credential}".encode(), "sha256").hex()
            with psycopg.connect(dsn) as connection:
                connection.execute(
                    """insert into trunks_staff.employee_credentials
                       (employee_id, credential_type, credential_token_hash) values (%s,%s,%s)""",
                    (worker, source, digest),
                )
            sign_in = "/api/staff/team/demo-sign-in"
            payload = {"kind": kind, "credential": credential}
            token = client.post(sign_in, json=payload).get_json()["token"]
            assert repository.team_clock_status(token)["employee_code"] == code
            with psycopg.connect(dsn) as connection:
                connection.execute(
                    "update trunks_staff.employee_credentials set disabled_at = now() where credential_token_hash = %s",
                    (digest,),
                )
            assert repository.team_clock_status(token) is None
            revoked = client.post("/api/staff/team/clock-in", json={}, headers={
                "Authorization": "Bearer " + token,
            })
            assert revoked.status_code == 401 and "timecard" not in revoked.get_json()
            disabled = client.post(sign_in, json=payload)
            assert disabled.status_code == 403 and "badge is disabled" in disabled.get_json()["error"]
            unknown = client.post(sign_in, json={"kind": kind, "credential": secrets.token_urlsafe(24)})
            assert unknown.status_code == 401 and "not recognized" in unknown.get_json()["error"]
            assert "token" not in disabled.get_json() and "token" not in unknown.get_json()
            assert repository.team_clock_status(pin_token)["employee_code"] == code
        assert len(repository.team_clock_status(pin_token)["recent_timecards"]) == 1
        repository.revoke_employee_session(pin_token)
        with psycopg.connect(dsn) as connection:
            methods = connection.execute(
                "select metadata from trunks_staff.audit_events where actor_employee_id = %s and action = 'employee_signed_in'",
                (worker,),
            ).fetchall()
        assert len(methods) == 4 and all(set(metadata) == {"method"} for (metadata,) in methods)
        assert {metadata["method"] for (metadata,) in methods} == {
            "PIN", "SIMULATED_NFC_CARD", "SIMULATED_NFC_KEYFOB", "SIMULATED_QR_BADGE",
        }
        assert repository.deactivate_employee(owner, worker)
        overview = repository.owner_overview(owner)
        assert worker not in {entry["id"] for entry in overview["employees"]}
        assert any(entry["id"] == worker and not entry["active"] for entry in overview["report_employees"])
        assert "employee_deactivated" in {event["action"] for event in overview["audit"]}
        assert all("metadata" not in event for event in overview["audit"])
        if amounts:
            assert [update["title"] for update in overview["updates"]] == ["Shift earnings reported"]
            assert repository.clear_owner_updates(owner) == 1
            assert repository.clear_owner_updates(owner) == 0
            after_clear = repository.owner_overview(owner)
            assert after_clear["updates"] == []
            assert "submit_tips" in {event["action"] for event in after_clear["audit"]}
        else:
            assert overview["updates"] == []
        now = datetime.now(timezone.utc)
        records = repository.owner_timecards(
            owner, now - timedelta(days=1), now + timedelta(days=1), worker, role, "complete"
        )
        assert [entry["id"] for entry in records] == [card]
        assert repository.owner_timecards(
            owner, now - timedelta(days=1), now + timedelta(days=1), worker, role, "corrected"
        ) == []
        original = records[0]
        assert repository.correct_timecard(
            owner, card, original["clock_in_at"], original["clock_out_at"],
            original["clock_in_at"] - timedelta(minutes=10), original["clock_out_at"], "Demo correction",
        ) == card
        assert repository.owner_timecards(
            owner, now - timedelta(days=1), now + timedelta(days=1), worker, role, "corrected"
        )[0]["corrected"]
        punch_status = repository.owner_punch_status(owner, org)
        for field, action in (("last_clock_in", "clock_in"), ("last_clock_out", "clock_out")):
            matching = [event["created_at"] for event in overview["audit"] if event["action"] == action]
            assert punch_status[field] == max(matching)
            assert punch_status[field] <= punch_status["checked_at"]

    now = datetime.now(PACIFIC)
    week_start = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    next_cutoff = week_start + timedelta(days=7, hours=6)
    expected = repository.owner_timecards(owner, week_start, next_cutoff.replace(hour=0))
    with TemporaryDirectory() as archive:
        saved, count = run_scheduled_weekly_csv(repository, owner, archive, now=next_cutoff)
        assert count == len(expected) and saved.parent.name == str(org)
        assert run_scheduled_weekly_csv(repository, owner, archive, now=next_cutoff) is None
    try:
        repository.owner_timecards(owner, week_start, next_cutoff, expected_organization=uuid4())
    except ValueError as error:
        assert "archive organization" in str(error)
    else:
        raise AssertionError("An archive query must reject a mismatched organization")

    employee = repository.create_employee(owner, "TB-0004", "Demo shift owner", "Security")
    replacement = repository.create_employee(owner, "TB-0005", "Demo replacement", "Security")
    assert repository.reset_employee_pin(owner, employee, "654324")
    assert repository.reset_employee_pin(owner, replacement, "654325")
    first_token = repository.sign_in_with_pin("654324", client_address="192.0.2.10")
    next_token = repository.sign_in_with_pin("654325", client_address="192.0.2.10")
    shift = uuid4()
    now = datetime.now(timezone.utc)
    assert repository.assign_shift(
        owner, employee, shift, "Security", now + timedelta(hours=2), now + timedelta(hours=3)
    ) == shift
    offer = uuid4()
    owner_auth = Mock()
    owner_auth.resolve_owner.return_value = (owner, org)
    app = Flask(__name__)
    app.register_blueprint(staff_api(owner_auth, repository))
    client = app.test_client()
    coverage_path = "/api/staff/team/coverage"
    first_headers = {"Authorization": "Bearer " + first_token}
    next_headers = {"Authorization": "Bearer " + next_token}
    response = client.post(
        coverage_path, headers=first_headers,
        json={"request_id": str(offer), "shift_id": str(shift), "teammate_code": "TB-0005"},
    )
    assert response.status_code == 200 and response.json["request_id"] == str(offer), response.json
    assert repository.team_clock_status(next_token)["coverage"][0]["id"] == str(offer)
    response = client.post(f"{coverage_path}/{offer}/response", headers=first_headers, json={"accept": True})
    assert response.status_code == 404, response.json
    response = client.post(f"{coverage_path}/{offer}/response", headers=next_headers, json={"accept": True})
    assert response.status_code == 200 and response.json["status"] == "Accepted", response.json
    assert repository.team_clock_status(first_token)["schedules"][0]["id"] == str(shift)
    response = client.post(
        f"/api/staff/owner/coverage/{offer}/decision",
        headers={"Authorization": "Bearer own_" + "a" * 43}, json={"approve": True},
    )
    assert response.status_code == 200 and response.json["status"] == "Approved", response.json
    assert repository.team_clock_status(first_token)["schedules"] == []
    assert repository.team_clock_status(next_token)["schedules"][0]["id"] == str(shift)
    assert repository.change_shift(owner, shift, 2, True) == 3
    assert repository.team_clock_status(next_token)["schedules"] == []

    with psycopg.connect(dsn) as holding:
        holding.execute("select id from trunks_staff.employees where id = %s for update", (employee,))
        try:
            repository.reset_employee_pin(owner, employee, "654329")
        except LockNotAvailable:
            pass
        else:
            raise AssertionError("PIN reset should time out while the employee row is locked")
    assert repository.team_clock_status(first_token) is not None
    assert repository.sign_in_with_pin("654329", client_address="192.0.2.11") is None
    assert repository.sign_in_with_pin("654324", client_address="192.0.2.11") is not None

    # Model a session committed by a PIN sign-in just before the reset gets the row lock.
    concurrent_token = secrets.token_urlsafe(32)
    with ThreadPoolExecutor(max_workers=1) as executor, psycopg.connect(dsn, autocommit=True) as observer:
        with psycopg.connect(dsn) as signing_in:
            signing_in.execute(
                "select id from trunks_staff.employees where id = %s for update", (employee,),
            )
            signing_in.execute(
                """insert into trunks_staff.employee_sessions
                       (token_hash, employee_id, sign_in_source, expires_at)
                   values (%s, %s, 'PIN', now() + interval '30 minutes')""",
                (hashlib.sha256(concurrent_token.encode("ascii")).digest(), employee),
            )
            reset = executor.submit(repository.reset_employee_pin, owner, employee, "654329")
            deadline = monotonic() + 2
            while monotonic() < deadline:
                waiting = observer.execute(
                    "select exists (select 1 from pg_stat_activity where %s = any(pg_blocking_pids(pid)))",
                    (signing_in.info.backend_pid,),
                ).fetchone()[0]
                if waiting:
                    break
                sleep(0.01)
            else:
                raise AssertionError("PIN reset should wait for the concurrent sign-in transaction")
        assert reset.result(timeout=5)
    assert repository.team_clock_status(concurrent_token) is None
    assert repository.sign_in_with_pin("654324", client_address="192.0.2.12") is None
    assert repository.sign_in_with_pin("654329", client_address="192.0.2.12") is not None

    previous_updates = repository.owner_overview(owner)["updates"]
    assert previous_updates
    with psycopg.connect(dsn) as arriving:
        arriving.execute(
            """insert into trunks_staff.notifications (
                   organization_id, recipient_owner_id, type, title, message, is_recent_update
               ) values (%s, %s, 'demo', 'New update', 'Demo', true)""",
            (org, owner),
        )
        assert repository.clear_owner_updates(owner) == len(previous_updates)
    assert [update["title"] for update in repository.owner_overview(owner)["updates"]] == ["New update"]

    setup = "/api/staff/team/setup"
    issue = f"/api/staff/owner/employees/{employee}/setup-code"
    owner_headers = {"Authorization": "Bearer own_" + "a" * 43}
    def issue_current_setup():
        worker = next(row for row in repository.owner_overview(owner)["employees"] if row["id"] == employee)
        response = client.post(issue, headers=owner_headers, json={"access_version": worker["access_version"]})
        assert response.status_code == 200
        return response.json["setup_code"]
    previous_session = repository.sign_in_with_pin("654329", client_address="192.0.2.50")
    replaced = issue_current_setup()
    expired = issue_current_setup()
    payload = {"setup_code": replaced, "pin": "796214", "confirm": "796214"}
    assert client.post(setup, json=payload).status_code == 401
    with psycopg.connect(dsn) as connection:
        connection.execute(
            "update trunks_staff.employee_pin_credentials set setup_expires_at = now() - interval '1 hour' where employee_id = %s",
            (employee,),
        )
    assert client.post(setup, json={**payload, "setup_code": expired}).status_code == 401
    payload["setup_code"] = issue_current_setup()
    assert client.post(setup, json={**payload, "pin": "654325", "confirm": "654325"}).status_code == 409
    assert repository.team_clock_status(previous_session)["employee_id"] == employee
    results = simultaneous_requests(lambda: app.test_client().post(setup, json=payload).status_code)
    assert sorted(results) == [200, 401]
    assert repository.team_clock_status(previous_session) is None
    assert repository.sign_in_with_pin("654329", client_address="192.0.2.50") is None
    new_token = repository.sign_in_with_pin("796214", client_address="192.0.2.50")
    assert repository.team_clock_status(new_token)["employee_id"] == employee
    with psycopg.connect(dsn) as connection:
        actions = dict(connection.execute(
            """select action, count(*) from trunks_staff.audit_events
               where entity_id = %s and action in ('pin_setup_issued','pin_setup_completed') group by action""",
            (employee,),
        ).fetchall())
    assert actions == {"pin_setup_issued": 3, "pin_setup_completed": 1}
    assert repository.deactivate_employee(owner, replacement)
    assert repository.issue_employee_setup(owner, replacement) is None
    print("Setup codes expired, reissued, and redeemed once under concurrent attempts. Duplicate PINs preserved the code and old session until redemption.")


def check_owner_sessions(dsn):
    repository = StaffRepository(
        dsn + " user=trunks_staff_test_login", require_tls=False, pin_lookup_key=secrets.token_bytes(32),
    )
    owner, first_provider, second_provider = uuid4(), uuid4(), uuid4()
    with psycopg.connect(dsn) as connection:
        org = connection.execute(
            "insert into trunks_staff.organizations(name) values ('Demo Owner sessions') returning id"
        ).fetchone()[0]
        connection.execute("insert into auth.users values (%s)", (owner,))
        connection.execute(
            """insert into trunks_staff.owner_users(id,organization_id,display_name)
               values (%s,%s,'Demo Owner')""", (owner, org),
        )
        connection.execute(
            "insert into auth.sessions(id,user_id) values (%s,%s),(%s,%s)",
            (first_provider, owner, second_provider, owner),
        )

    first, second = ("own_" + secrets.token_urlsafe(32) for _ in range(2))
    future = datetime.now(timezone.utc) + timedelta(hours=1)
    assert repository.create_owner_session(owner, first_provider, first, future)
    assert repository.create_owner_session(owner, second_provider, second, future)
    assert repository.resolve_owner_session(first) == (owner, org)
    with psycopg.connect(dsn) as connection:
        expiry, = connection.execute(
            "select expires_at from trunks_staff.owner_sessions where auth_session_id = %s", (first_provider,)
        ).fetchone()
        assert timedelta(minutes=29) < expiry - datetime.now(timezone.utc) <= timedelta(minutes=30)

    flask = Flask(__name__)
    flask.register_blueprint(staff_api(SupabaseOwnerAuth("https://synthetic.example", "test-key", repository), repository))
    client = flask.test_client()
    first_headers = {"Authorization": "Bearer " + first}
    report = "/api/staff/owner/timecards?include_csv=1"
    assert client.get(report, headers=first_headers).status_code == 200
    assert client.post("/api/staff/owner/sign-out", headers=first_headers).status_code == 200
    assert client.post("/api/staff/owner/sign-out", headers=first_headers).status_code == 200
    assert client.get(report, headers=first_headers).status_code == 401
    assert client.post("/api/staff/owner/updates/clear", headers=first_headers).status_code == 401
    assert repository.resolve_owner_session(second) == (owner, org)
    with psycopg.connect(dsn) as connection:
        connection.execute("delete from auth.sessions where id = %s", (second_provider,))
    assert repository.resolve_owner_session(second) is None
    with psycopg.connect(dsn) as connection:
        connection.execute(
            """insert into trunks_staff.owner_sessions (token_hash, owner_id, auth_session_id, expires_at)
               values (%s, %s, %s, now() - interval '1 second')""",
            (hashlib.sha256(first.encode()).digest(), owner, first_provider),
        )
    assert repository.resolve_owner_session(first) is None
    third = "own_" + secrets.token_urlsafe(32)
    capped_by_provider = datetime.now(timezone.utc) + timedelta(minutes=5)
    assert repository.create_owner_session(owner, first_provider, third, capped_by_provider)
    with psycopg.connect(dsn) as connection:
        stored_expiry, = connection.execute(
            "select expires_at from trunks_staff.owner_sessions where auth_session_id = %s", (first_provider,)
        ).fetchone()
        assert stored_expiry == capped_by_provider
        connection.execute("update trunks_staff.owner_users set active=false where id = %s", (owner,))
    assert repository.resolve_owner_session(third) is None


def check_owner_pin(dsn):
    key = secrets.token_bytes(32)
    administrator = StaffRepository(dsn, require_tls=False, pin_lookup_key=key)
    repository = StaffRepository(dsn + " user=trunks_staff_test_login", require_tls=False, pin_lookup_key=key)
    owner, legacy_provider = uuid4(), uuid4()
    old_pin, new_pin = "1287384651", "8427431826"
    with psycopg.connect(dsn) as connection:
        org, = connection.execute(
            "insert into trunks_staff.organizations(name) values ('Demo PIN Owner') returning id"
        ).fetchone()
        connection.execute("insert into auth.users values (%s)", (owner,))
        connection.execute("insert into auth.sessions values (%s,%s)", (legacy_provider, owner))
        connection.execute(
            """insert into trunks_staff.owner_users(id,organization_id,display_name)
               values (%s,%s,'Demo PIN Owner')""", (owner, org),
        )
    assert administrator.reset_owner_pin(owner, old_pin)
    future = datetime.now(timezone.utc) + timedelta(hours=1)
    prior_token = "own_" + secrets.token_urlsafe(32)
    assert repository.create_owner_session(owner, legacy_provider, prior_token, future)
    config = OwnerPinLogin(owner, "owner@example.invalid", secrets.token_urlsafe(32))
    auth = SupabaseOwnerAuth("https://synthetic.example", "test-key", repository, pin_login=config)
    reset_before_response = False

    def provider(request, *, timeout):
        if "/token?" in request.full_url:
            assert json.loads(request.data) == {"email": config.email, "password": config.password}
            session_id = uuid4()
            with psycopg.connect(dsn) as connection:
                connection.execute("insert into auth.sessions values (%s,%s)", (session_id, owner))
            return BytesIO(json.dumps({"access_token": auth_token(owner, session_id, future)}).encode())
        if reset_before_response:
            assert administrator.reset_owner_pin(owner, new_pin)
        return BytesIO(json.dumps({"id": str(owner)}).encode())

    auth._opener = Mock()
    auth._opener.open.side_effect = provider
    flask = Flask(__name__)
    flask.register_blueprint(staff_api(auth, repository, owner_pin_only=True))
    client = flask.test_client()
    route = "/api/staff/owner/sign-in"
    overview = "/api/staff/owner/overview"
    headers = lambda token: {"Authorization": "Bearer " + token}
    assert client.get(overview, headers=headers(prior_token)).status_code == 401
    assert client.post(route, json={"email": config.email, "password": config.password}).status_code == 400
    assert client.post(route, json={"pin": 1287384651}).status_code == 400
    assert client.post(route, json={"pin": "0000000000"}).status_code == 401
    assert auth._opener.open.call_count == 0
    signed_in = client.post(route, json={"pin": old_pin})
    assert signed_in.status_code == 200 and set(signed_in.json) == {"token"}
    first = signed_in.json["token"]
    assert client.get(overview, headers=headers(first)).status_code == 200
    assert auth.sign_in(config.email, config.password) is None

    # Reset between provider verification and insertion of the app session.
    reset_before_response = True
    assert client.post(route, json={"pin": old_pin}).status_code == 401
    reset_before_response = False
    assert client.get(overview, headers=headers(first)).status_code == 401
    assert repository.resolve_owner_session(prior_token) is None
    assert client.post(route, json={"pin": old_pin}).status_code == 401
    second = client.post(route, json={"pin": new_pin}).json["token"]
    assert client.get(overview, headers=headers(second)).status_code == 200
    assert client.post("/api/staff/owner/sign-out", headers=headers(second)).status_code == 200
    assert client.get(overview, headers=headers(second)).status_code == 401

    other_instance = StaffRepository(
        dsn + " user=trunks_staff_test_login", require_tls=False, pin_lookup_key=key,
    )
    with ThreadPoolExecutor(max_workers=12) as executor:
        attempts = list(executor.map(
            lambda repo: repo.reserve_owner_pin_attempt(owner),
            [repository, other_instance] * 6,
        ))
    assert sum(row is not None for row in attempts) == 6  # Two attempts already used the new window.
    assert client.post(route, json={"pin": new_pin}).status_code == 429
    with psycopg.connect(dsn) as connection:
        connection.execute(
            """update trunks_staff.owner_pin_credentials set window_started_at = now() - interval '2 minutes'
               where owner_id = %s""",
            (owner,),
        )
    assert client.post(route, json={"pin": new_pin}).status_code == 200
