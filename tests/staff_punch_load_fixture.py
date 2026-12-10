"""Bounded application load rehearsal against the disposable staff database."""

import hmac
import secrets
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from math import ceil
from resource import RUSAGE_SELF, getrusage
from time import perf_counter
from uuid import uuid4

import psycopg
from flask import Flask

from staff_api import staff_api
from staff_auth import SupabaseOwnerAuth
from staff_repository import StaffRepository


TEAM = "/api/staff/team"
ROLES = ("Bartender", "Barback", "Security")
EARNINGS = {
    "Bartender": {"pos_tips": "123.45", "cash_tips": "67.89"},
    "Barback": {"barback_earnings": "24.50"},
    "Security": {},
}


def check_punch_load(dsn, *, concurrency=24, rounds=1):
    if not 1 <= concurrency <= 24:
        raise ValueError("The local punch rehearsal supports 1–24 parallel requests.")
    if not 1 <= rounds <= 100:
        raise ValueError("The local punch rehearsal supports 1–100 shift rounds.")
    pin_key = secrets.token_bytes(32)
    repository = StaffRepository(dsn + " user=trunks_staff_test_login", require_tls=False, pin_lookup_key=pin_key)
    auth = SupabaseOwnerAuth("https://synthetic-load.example.invalid", "synthetic-key", repository)
    app = Flask(__name__)
    app.register_blueprint(staff_api(auth, repository, enable_simulation=True))
    owner, organization = uuid4(), uuid4()
    with psycopg.connect(dsn) as connection:
        connection.execute("insert into auth.users(id) values (%s)", (owner,))
        connection.execute("insert into trunks_staff.organizations(id, name) values (%s, 'Synthetic shift change')",
                           (organization,))
        connection.execute("""insert into trunks_staff.owner_users(id, organization_id, display_name)
                              values (%s, %s, 'Synthetic load owner')""", (owner, organization))

    staff = []
    for index in range(50):
        role = ROLES[index % len(ROLES)]
        employee = repository.create_employee(owner, f"TB-{9000 + index}", f"Synthetic shift worker {index}", role)
        pin = f"{712000 + index}"
        assert repository.reset_employee_pin(owner, employee, pin)
        staff.append((employee, role, pin))

    def request(route, body, token=None, address="192.0.2.44"):
        headers = {"Authorization": "Bearer " + token} if token else {}
        tick = perf_counter()
        result = app.test_client().post(TEAM + route, json=body, headers=headers,
                                        environ_overrides={"REMOTE_ADDR": address})
        return result.status_code, result.json, perf_counter() - tick

    def load(label, tasks, expected, *, budget=2.0):
        with ThreadPoolExecutor(max_workers=concurrency) as workers:
            results = list(workers.map(lambda args: request(*args), tasks))
        timings = sorted(result[2] for result in results)
        p95 = timings[ceil(.95 * len(timings)) - 1]
        counts = Counter(result[0] for result in results)
        print(f"{label}: {len(results)} calls, HTTP {dict(sorted(counts.items()))}, "
              f"p50 {timings[ceil(.50 * len(timings)) - 1]:.3f}s, p95 {p95:.3f}s, "
              f"p99 {timings[ceil(.99 * len(timings)) - 1]:.3f}s, slowest {timings[-1]:.3f}s", flush=True)
        assert all(result[0] == expected for result in results), f"{label} returned unexpected statuses"
        assert p95 < budget and timings[-1] < 5, f"{label} exceeded the local timing budget"
        return [result[1] for result in results]

    print(f"Local limits: {concurrency} parallel calls, p95 under 2s for punches and 3s for shared sign-ins, max under 5s.")
    shared = load("One kiosk network", [("/sign-in", {"pin": pin}) for _, _, pin in staff[:18]], 200, budget=3)
    other = load("Other workstations", [
        ("/sign-in", {"pin": pin}, None, f"192.0.2.{100 + index}")
        for index, (_, _, pin) in enumerate(staff[18:])
    ], 200)
    tokens = [entry["token"] for entry in shared + other]

    limited_address = "192.0.2.50"
    invalid_requests = [("/sign-in", {"pin": "799999"}, None, limited_address)] * 8
    failures = load("Failed PIN limit", invalid_requests, 401)
    assert all("token" not in result for result in failures)
    correct_pin = {"pin": staff[0][2]}
    assert request("/sign-in", correct_pin, address=limited_address)[0] == 401
    assert request("/sign-in", correct_pin, address="192.0.2.51")[0] == 200
    client_key = hmac.digest(pin_key, f"trunks-pin-client:{limited_address}".encode(), "sha256")
    with psycopg.connect(dsn) as connection:
        assert connection.execute("select attempts from trunks_staff.pin_attempt_windows where client_key = %s",
                                  (client_key,)).fetchone() == (8,)
        connection.execute("""update trunks_staff.pin_attempt_windows set window_started = now() - interval '1 minute'
                               where client_key = %s""", (client_key,))
    assert request("/sign-in", correct_pin, address=limited_address)[0] == 200

    badge = secrets.token_urlsafe(24)
    token_hash = hmac.digest(pin_key, f"trunks-demo:SIMULATED_NFC_CARD:{badge}".encode(), "sha256").hex()
    with psycopg.connect(dsn) as connection:
        connection.execute("""insert into trunks_staff.employee_credentials
                             (employee_id, credential_type, credential_token_hash)
                             values (%s, 'SIMULATED_NFC_CARD', %s)""", (staff[0][0], token_hash))
    badge_status, scanned, _ = request("/demo-sign-in", {"kind": "NFC_CARD", "credential": badge})
    assert badge_status == 200
    second_tokens = [scanned["token"], *tokens[1:]]

    def paired(route_body):
        return [(*route_body(index), token) for index, token_pair in enumerate(zip(tokens, second_tokens))
                for token in token_pair]

    ins = load("Clock-in and replay", paired(lambda _: ("/clock-in", {})), 200)
    assert all(ins[index] == ins[index + 1] for index in range(0, len(ins), 2))
    cards = [entry["timecard_id"] for entry in ins[::2]]
    assert len(set(cards)) == len(staff)
    outs = load("Clock-out and replay", paired(lambda i: (f"/clock-out/{cards[i]}", EARNINGS[staff[i][1]])), 200)
    assert [entry["timecard_id"] for entry in outs] == [card for card in cards for _ in range(2)]

    for round_number in range(2, rounds + 1):
        # Reauthenticate for each intentional new shift. Old sessions must keep
        # replaying their original punch instead of opening another timecard.
        sessions = load(f"Round {round_number} fresh sign-ins", [
            ("/sign-in", {"pin": pin}) for _, _, pin in staff
        ], 200, budget=3)
        tokens = [entry["token"] for entry in sessions]
        second_tokens = tokens[:]
        ins = load(f"Round {round_number} clock-in and replay", paired(lambda _: ("/clock-in", {})), 200)
        assert all(ins[index] == ins[index + 1] for index in range(0, len(ins), 2))
        new_cards = [entry["timecard_id"] for entry in ins[::2]]
        assert len(set(new_cards)) == len(staff) and set(new_cards).isdisjoint(cards)
        cards.extend(new_cards)
        outs = load(f"Round {round_number} clock-out and replay", paired(
            lambda i: (f"/clock-out/{new_cards[i]}", EARNINGS[staff[i][1]])
        ), 200)
        assert [entry["timecard_id"] for entry in outs] == [card for card in new_cards for _ in range(2)]

    with psycopg.connect(dsn) as connection:
        recorded = connection.execute(
            """select t.employee_id, t.shift_role, p.pos_tips, p.cash_tips, p.barback_earnings
               from trunks_staff.timecards t left join trunks_staff.tip_reports p on p.timecard_id = t.id
               where t.organization_id = %s and t.clock_out_at is not null""", (organization,),
        ).fetchall()
        audit = connection.execute(
            """select action, count(*) from trunks_staff.audit_events where organization_id = %s
               and action in ('clock_in', 'clock_out', 'submit_tips') group by action""", (organization,),
        ).fetchall()
        open_count = connection.execute(
            "select count(*) from trunks_staff.timecards where organization_id = %s and clock_out_at is null",
            (organization,),
        ).fetchone()[0]
        invalid_duration = connection.execute(
            "select count(*) from trunks_staff.timecards where organization_id = %s and clock_out_at < clock_in_at",
            (organization,),
        ).fetchone()[0]
    assert len(recorded) == len(staff) * rounds and not open_count and not invalid_duration
    assert Counter(employee for employee, *_ in recorded) == {employee: rounds for employee, _, _ in staff}
    assert {employee: role for employee, role, *_ in recorded} == {employee: role for employee, role, _ in staff}
    expected = {
        "Bartender": (Decimal("123.45"), Decimal("67.89"), None),
        "Barback": (Decimal(0), Decimal(0), Decimal("24.50")),
        "Security": (None, None, None),
    }
    assert all(tuple(amounts) == expected[role] for _, role, *amounts in recorded)
    earnings_count = sum(role != "Security" for _, role, _ in staff) * rounds
    assert dict(audit) == {"clock_in": 50 * rounds, "clock_out": 50 * rounds, "submit_tips": earnings_count}
    rss_bytes = getrusage(RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)
    print(f"Verified {50 * rounds} completed timecards and {earnings_count} earnings reports, zero duplicates. "
          f"Test process peak RSS {rss_bytes / 2**20:.1f} MiB.")
