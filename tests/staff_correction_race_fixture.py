"""Rehearse conflicting owner corrections and employee earnings in the disposable database."""

import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from threading import Barrier
from time import monotonic, sleep
from uuid import uuid4

import psycopg
from flask import Flask

from staff_api import staff_api
from staff_auth import SupabaseOwnerAuth
from staff_repository import StaffRepository


def check_correction_race(dsn):
    repository = StaffRepository(dsn + " user=trunks_staff_test_login", require_tls=False,
                                 pin_lookup_key=secrets.token_bytes(32))
    app = Flask(__name__)
    auth = SupabaseOwnerAuth("https://synthetic-correction.example.invalid", "synthetic-key", repository)
    app.register_blueprint(staff_api(auth, repository))
    organization, owner, second_owner = uuid4(), uuid4(), uuid4()
    now = datetime.now(timezone.utc)
    with psycopg.connect(dsn) as connection:
        connection.execute("insert into trunks_staff.organizations(id, name) values (%s, 'Correction rehearsal')",
                           (organization,))
        for owner_id in (owner, second_owner):
            connection.execute("insert into auth.users values (%s)", (owner_id,))
            connection.execute("""insert into trunks_staff.owner_users(id, organization_id, display_name)
                                  values (%s, %s, 'Synthetic correction owner')""", (owner_id, organization))

    def owner_headers(owner_id):
        auth_session = uuid4()
        with psycopg.connect(dsn) as connection:
            connection.execute("insert into auth.sessions(id, user_id) values (%s, %s)", (auth_session, owner_id))
        token = "own_" + secrets.token_urlsafe(32)
        assert repository.create_owner_session(owner_id, auth_session, token, now + timedelta(minutes=20))
        return {"Authorization": "Bearer " + token}

    first_headers, second_headers = owner_headers(owner), owner_headers(second_owner)
    team = "/api/staff/team"

    def sign_in(pin):
        response = app.test_client().post(team + "/sign-in", json={"pin": pin})
        assert response.status_code == 200
        return {"Authorization": "Bearer " + response.json["token"]}

    def open_shift(index, role):
        employee = repository.create_employee(owner, f"TB-820{index}", f"Synthetic worker {index}", role)
        pin = f"78200{index}"
        assert repository.reset_employee_pin(owner, employee, pin)
        headers = sign_in(pin)
        response = app.test_client().post(team + "/clock-in", headers=headers, json={})
        assert response.status_code == 200
        card = response.json["timecard_id"]
        current_start = app.test_client().get(team + "/status", headers=headers).json["clock_in_at"]
        clock_in = datetime.fromisoformat(current_start)
        correction = {"original_in": current_start, "original_out": None,
                      "corrected_in": (clock_in - timedelta(minutes=15)).isoformat(),
                      "corrected_out": (clock_in - timedelta(minutes=1)).isoformat(),
                      "reason": "Synthetic missed punch"}
        return pin, headers, card, correction

    def correct(card, values, headers=first_headers):
        return app.test_client().post(f"/api/staff/owner/timecards/{card}/correction", json=values, headers=headers)

    def clock_out(card, amounts, headers):
        return app.test_client().post(f"{team}/clock-out/{card}", json=amounts, headers=headers)

    def clock_in(headers):
        return app.test_client().post(team + "/clock-in", headers=headers, json={})

    security_id = repository.create_employee(owner, "TB-8200", "Synthetic kiosk worker", "Security")
    security_pin = "782000"
    assert repository.reset_employee_pin(owner, security_id, security_pin)
    kiosk, stale_kiosk = sign_in(security_pin), sign_in(security_pin)
    assert app.test_client().get(team + "/status", headers=stale_kiosk).json["recent_timecards"] == []
    kiosk_card = clock_in(kiosk).json["timecard_id"]
    assert clock_out(kiosk_card, {}, kiosk).status_code == 200
    blocked = clock_in(stale_kiosk)
    assert blocked.status_code == 409 and blocked.json["code"] == "stale_clock_in"
    assert clock_in(kiosk).json["timecard_id"] == kiosk_card
    fresh_kiosk = sign_in(security_pin)
    assert app.test_client().get(team + "/status", headers=fresh_kiosk).json["recent_timecards"][0]["id"] == kiosk_card
    assert clock_in(fresh_kiosk).json["timecard_id"] != kiosk_card
    with psycopg.connect(dsn) as connection:
        assert connection.execute("select count(*) from trunks_staff.timecards where employee_id = %s",
                                  (security_id,)).fetchone() == (2,)

    card_pin, _, backdated, previous = open_shift(9, "Security")
    waiting_kiosk = sign_in(card_pin)
    # Hold the owner transaction open while the stale kiosk waits for the same timecard.
    with ThreadPoolExecutor(max_workers=1) as executor, psycopg.connect(dsn, autocommit=True) as observer:
        with psycopg.connect(dsn) as owner_write:
            owner_write.execute(
                "select trunks_staff.correct_timecard(%s, %s, %s, null, %s, %s, %s)",
                (owner, backdated, datetime.fromisoformat(previous["original_in"]),
                 datetime.fromisoformat(previous["corrected_in"]),
                 datetime.fromisoformat(previous["corrected_out"]), previous["reason"]),
            )
            pending = executor.submit(clock_in, waiting_kiosk)
            deadline = monotonic() + 2
            while monotonic() < deadline:
                if pending.done():
                    raise AssertionError(f"The kiosk returned {pending.result().status_code} before the owner committed.")
                if observer.execute(
                    "select exists (select 1 from pg_stat_activity where %s = any(pg_blocking_pids(pid)))",
                    (owner_write.info.backend_pid,),
                ).fetchone()[0]:
                    break
                sleep(0.01)
            else:
                raise AssertionError("Expected the kiosk to wait for the owner correction to finish.")
        result = pending.result(timeout=5)
        assert result.status_code == 409 and result.json["code"] == "stale_clock_in"
    print("A stale kiosk could not reopen a completed shift, including an owner backdated closure.")

    pin, bartender, card, correction = open_shift(1, "Bartender")
    assert correct(card, correction).status_code == 200
    fresh = sign_in(pin)
    status = app.test_client().get(team + "/status", headers=fresh).json
    assert status["open_timecard_id"] is None and status["pending_earnings"]["id"] == card
    amounts = {"pos_tips": "37.25", "cash_tips": "14.75"}
    assert clock_out(card, amounts, bartender).status_code == 200
    assert clock_out(card, amounts, fresh).status_code == 200
    assert app.test_client().get(team + "/status", headers=fresh).json["pending_earnings"] is None
    with psycopg.connect(dsn) as connection:
        recorded = connection.execute(
            "select pos_tips, cash_tips from trunks_staff.tip_reports where timecard_id = %s", (card,),
        ).fetchone()
        saved_out = connection.execute("select clock_out_at from trunks_staff.timecards where id = %s",
                                       (card,)).fetchone()[0]
        entries = connection.execute(
            """select count(*) from trunks_staff.audit_events
               where organization_id = %s and action = 'submit_tips'""", (organization,),
        ).fetchone()[0]
    print(f"Owner saved first, employee got HTTP 200, earnings report present: {recorded is not None}.", flush=True)
    assert recorded == (Decimal("37.25"), Decimal("14.75")), "The employee's confirmed earnings were lost"
    assert saved_out.isoformat() == correction["corrected_out"] and entries == 1

    _, worker, second, stale = open_shift(2, "Bartender")
    assert clock_out(second, amounts, worker).status_code == 200
    assert correct(second, stale).status_code == 409

    barback_pin, _, older, earlier = open_shift(3, "Barback")
    assert correct(older, earlier).status_code == 200
    barback = sign_in(barback_pin)
    active = app.test_client().post(team + "/clock-in", headers=barback, json={}).json["timecard_id"]
    assert active != older
    assert clock_out(older, {"barback_earnings": "24.50"}, bartender).status_code == 404
    assert clock_out(older, {"barback_earnings": "24.50"}, barback).status_code == 200
    status = app.test_client().get(team + "/status", headers=barback).json
    assert status["open_timecard_id"] == active and status["pending_earnings"] is None

    def parallel_corrections(first, second):
        ready = Barrier(2, timeout=5)

        def save(values, headers):
            ready.wait()
            return correct(card, values, headers).status_code

        with ThreadPoolExecutor(max_workers=2) as threads:
            attempts = [threads.submit(save, first, first_headers), threads.submit(save, second, second_headers)]
            return sorted(attempt.result(timeout=10) for attempt in attempts)

    edit = {**correction, "original_in": correction["corrected_in"], "original_out": correction["corrected_out"],
            "corrected_in": (datetime.fromisoformat(correction["corrected_in"]) - timedelta(minutes=5)).isoformat()}
    assert parallel_corrections(edit, edit) == [200, 200]
    new_start = datetime.fromisoformat(edit["corrected_in"])
    next_edit = {**edit, "original_in": edit["corrected_in"],
                 "corrected_in": (new_start - timedelta(minutes=2)).isoformat()}
    different_edit = {**next_edit, "corrected_in": (new_start - timedelta(minutes=3)).isoformat()}
    assert parallel_corrections(next_edit, different_edit) == [200, 409]
    with psycopg.connect(dsn) as connection:
        revisions = connection.execute(
            """select count(*) from trunks_staff.audit_events where entity_id = %s
               and action = 'timecard_corrected'""", (card,),
        ).fetchone()[0]
        retained = connection.execute(
            "select pos_tips, cash_tips from trunks_staff.tip_reports where timecard_id = %s", (card,),
        ).fetchone()
    assert revisions == 3 and retained == recorded
    print("Worker-first conflict returned HTTP 409. A pending barback report left the new shift open. "
          "Two owners' identical correction produced one audit entry and different corrections returned 200 and 409.")

    for target, old_amount, expected in ((card, "37.25", (Decimal("12.34"), Decimal("14.75"), None)),
                                         (older, "24.50", (0, 0, Decimal("12.34")))):
        with psycopg.connect(dsn) as connection:
            start, end = connection.execute(
                "select clock_in_at, clock_out_at from trunks_staff.timecards where id = %s", (target,),
            ).fetchone()
        values = dict(original_in=start.isoformat(), corrected_in=start.isoformat(),
                      original_out=end.isoformat(), corrected_out=end.isoformat(),
                      original_pos_tips=old_amount, pos_tips="12.34", reason="Synthetic POS correction")
        assert correct(target, values).status_code == 200
        assert correct(target, values).status_code == 200
        assert correct(target, {**values, "pos_tips": "13.50"}, second_headers).status_code == 409
        with psycopg.connect(dsn) as connection:
            assert connection.execute(
                "select pos_tips, cash_tips, barback_earnings from trunks_staff.tip_reports where timecard_id = %s",
                (target,),
            ).fetchone() == expected
            assert connection.execute(
                """select count(*) from trunks_staff.audit_events where entity_id = %s
                   and metadata->>'reason' = 'Synthetic POS correction'""", (target,),
            ).fetchone()[0] == 1
            assert connection.execute(
                """select count(*) from trunks_staff.notifications n join trunks_staff.timecards t
                   on t.employee_id = n.employee_id where t.id = %s and n.type = 'timecard_corrected'
                   and n.message like 'The owner updated the reported tips%%'""", (target,),
            ).fetchone()[0] == 1
    print("Bartender and barback POS corrections, replay, stale edits, historical cash, audits and notifications passed.")

    _, break_worker, break_card, open_times = open_shift(5, "Security")
    start_break = f"{team}/timecards/{break_card}/break/start"
    end_break = f"{team}/timecards/{break_card}/break/end"
    assert app.test_client().post(start_break).status_code == 401
    assert app.test_client().post(start_break, headers=bartender).status_code == 404
    assert app.test_client().post(end_break, headers=break_worker).status_code == 409
    for _ in range(2):
        assert app.test_client().post(start_break, headers=break_worker).status_code == 200
    during = app.test_client().get(team + "/status", headers=break_worker).json
    assert during["break_started_at"] and during["break_ended_at"] is None
    blocked = clock_out(break_card, {}, break_worker)
    assert blocked.status_code == 409 and blocked.json["code"] == "break_in_progress"
    for _ in range(2):
        assert app.test_client().post(end_break, headers=break_worker).status_code == 200
    ended = app.test_client().get(team + "/status", headers=break_worker).json
    assert during["break_started_at"] == ended["break_started_at"] and ended["break_ended_at"]
    assert clock_out(break_card, {}, break_worker).status_code == 200
    status = app.test_client().get(team + "/status", headers=break_worker).json
    closed = next(record for record in status["recent_timecards"] if record["id"] == break_card)
    revised_start = (datetime.fromisoformat(closed["clock_in_at"]) - timedelta(minutes=20)).isoformat()
    revised_break = (datetime.fromisoformat(closed["clock_in_at"]) - timedelta(minutes=10)).isoformat()
    correction_with_break = {
        "original_in": closed["clock_in_at"], "original_out": closed["clock_out_at"],
        "corrected_in": revised_start, "corrected_out": closed["clock_out_at"],
        "original_break_start": closed["break_started_at"], "original_break_end": closed["break_ended_at"],
        "break_start": revised_break, "break_end": closed["break_ended_at"], "reason": "Correct missed break start",
    }
    assert correct(break_card, {**correction_with_break, "break_end": ""}).status_code == 400
    for _ in range(2):
        assert correct(break_card, correction_with_break).status_code == 200
    assert correct(break_card, {**correction_with_break, "break_start": revised_start}).status_code == 409
    missed_route = "/api/staff/owner/timecards/missed"
    missed_id = str(uuid4())
    missed = {"employee_id": status["employee_id"], "timecard_id": missed_id,
              "clock_in": (now - timedelta(days=1,hours=4)).isoformat(),
              "clock_out": (now - timedelta(days=1)).isoformat(),
              "break_start": (now - timedelta(days=1,hours=2)).isoformat(),
              "break_end": (now - timedelta(days=1,hours=1,minutes=30)).isoformat(),
              "reason": "Clock-in and clock-out were missed"}
    assert app.test_client().post(missed_route, json=missed, headers=break_worker).status_code == 401
    for _ in range(2):
        added = app.test_client().post(missed_route, json=missed, headers=first_headers)
        assert added.status_code == 201 and added.json["timecard_id"] == missed_id
    overlap = app.test_client().post(missed_route, json={**missed, "timecard_id": str(uuid4())}, headers=first_headers)
    assert overlap.status_code == 409
    with psycopg.connect(dsn) as connection:
        for target, action, count in ((break_card, "break_started", 1), (break_card, "break_ended", 1),
                                      (break_card, "timecard_corrected", 1), (missed_id, "timecard_corrected", 1)):
            assert connection.execute(
                "select count(*) from trunks_staff.audit_events where entity_id = %s and action = %s",
                (target, action),
            ).fetchone()[0] == count
    print("Break permissions, start and end, retries, checkout guard, owner corrections, and missed shifts passed.")

    _, legacy_worker, legacy_card, legacy_correction = open_shift(4, "Bartender")
    assert correct(legacy_card, legacy_correction).status_code == 200
    # Model a database still running the previous checkout behavior for owner-closed shifts.
    with psycopg.connect(dsn) as connection:
        connection.execute(
            """create or replace function trunks_staff.clock_out(
                   staff_id uuid, requested_timecard_id uuid, reported_pos numeric default null,
                   reported_cash numeric default null, reported_earnings numeric default null
               ) returns uuid language sql security invoker set search_path = ''
               as $$ select requested_timecard_id $$"""
        )
    assert clock_out(legacy_card, amounts, legacy_worker).status_code == 503
    print("An older checkout function that omitted the report no longer returned a false success.")
