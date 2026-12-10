"""Repeated simultaneous punch/correction API requests in the disposable database."""

from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import StringIO
import json
from math import ceil
from pathlib import Path
import secrets
from tempfile import mkdtemp
from threading import Barrier
from time import monotonic, sleep
from uuid import uuid4

from flask import Flask
import psycopg

from staff_api import staff_api
from staff_auth import SupabaseOwnerAuth
from staff_repository import StaffRepository


def check_punch_races(dsn, repetitions=100):
    assert 1 <= repetitions <= 100
    evidence = Path(mkdtemp(prefix='trunks-punch-races-'))
    print(f'Punch race evidence: {evidence}', flush=True)
    repository = StaffRepository(dsn + ' user=trunks_staff_test_login', require_tls=False,
                                 pin_lookup_key=secrets.token_bytes(32))
    owner, organization, auth_session = uuid4(), uuid4(), uuid4()
    with psycopg.connect(dsn) as connection:
        connection.execute('insert into auth.users values (%s)', (owner,))
        connection.execute('insert into auth.sessions values (%s,%s)', (auth_session, owner))
        connection.execute("insert into trunks_staff.organizations(id,name) values (%s,'Synthetic punch races')", (organization,))
        connection.execute("insert into trunks_staff.owner_users(id,organization_id,display_name) values (%s,%s,'Synthetic owner')",
                           (owner, organization))
    token = 'own_' + secrets.token_urlsafe(32)
    assert repository.create_owner_session(owner, auth_session, token, datetime.now(timezone.utc) + timedelta(minutes=30))
    owner_headers = {'Authorization': 'Bearer ' + token}
    employees = []
    for index, role in enumerate(('Bartender', 'Security')):
        employee = repository.create_employee(owner, f'TB-{8400+index}', f'Synthetic racing {role}', role)
        pin = str(784000 + index)
        assert repository.reset_employee_pin(owner, employee, pin)
        employees.append((employee, pin))
    app = Flask(__name__)
    app.register_blueprint(staff_api(SupabaseOwnerAuth('https://races.example.invalid', 'synthetic', repository), repository))
    timings = []
    outcomes = {}
    tips = {'pos_tips': '37.25', 'cash_tips': '14.75'}

    def request(path, body, headers):
        tick = monotonic()
        response = app.test_client().post('/api/staff/' + path, json=body, headers=headers)
        timings.append(monotonic() - tick)
        return response

    def sign_in(index):
        response = request('team/sign-in', {'pin': employees[index][1]}, {})
        assert response.status_code == 200
        return {'Authorization': 'Bearer ' + response.json['token']}

    def parallel(left, right):
        ready = Barrier(2, timeout=5)
        def run(action):
            ready.wait()
            return action()
        with ThreadPoolExecutor(max_workers=2) as workers:
            futures = [workers.submit(run, action) for action in (left, right)]
            return [future.result(timeout=10) for future in futures]

    def open_card(headers):
        result = request('team/clock-in', {}, headers)
        assert result.status_code == 200
        return result.json['timecard_id']

    def correction(card, *, close=False):
        with psycopg.connect(dsn) as connection:
            original, = connection.execute('select clock_in_at from trunks_staff.timecards where id=%s', (card,)).fetchone()
        return {'original_in': original.isoformat(), 'original_out': None,
                'corrected_in': (original - timedelta(minutes=5)).isoformat(),
                'corrected_out': (original - timedelta(minutes=1)).isoformat() if close else None,
                'reason': 'Synthetic simultaneous correction'}

    def verify_card(card, *, corrected=None, earnings=True, employee_closed=True):
        with psycopg.connect(dsn) as connection:
            row = connection.execute('select clock_in_at,clock_out_at from trunks_staff.timecards where id=%s', (card,)).fetchone()
            assert row[1] is not None and row[1] >= row[0]
            actions = dict(connection.execute('select action,count(*) from trunks_staff.audit_events where entity_id=%s group by action', (card,)).fetchall())
            assert actions['clock_in'] == 1
            assert actions.get('clock_out', 0) == int(employee_closed)
            if corrected is not None:
                assert actions.get('timecard_corrected', 0) == int(corrected)
            reports = connection.execute('select pos_tips,cash_tips from trunks_staff.tip_reports where timecard_id=%s', (card,)).fetchall()
            assert reports == ([(Decimal('37.25'), Decimal('14.75'))] if earnings else [])
            assert connection.execute('''select count(*) from trunks_staff.audit_events a
                join trunks_staff.tip_reports p on p.id=a.entity_id
                where p.timecard_id=%s and a.action='submit_tips' ''', (card,)).fetchone() == (int(earnings),)
            assert connection.execute('select count(*) from trunks_staff.timecards where organization_id=%s and clock_out_at is null', (organization,)).fetchone() == (0,)

    try:
        for iteration in range(repetitions):
            a, b = sign_in(0), sign_in(0)
            results = parallel(lambda: request('team/clock-in', {}, a), lambda: request('team/clock-in', {}, b))
            assert [r.status_code for r in results] == [200, 200]
            card = results[0].json['timecard_id']
            assert results[1].json['timecard_id'] == card
            results = parallel(lambda: request(f'team/clock-out/{card}', tips, a),
                               lambda: request(f'team/clock-out/{card}', tips, b))
            assert [r.status_code for r in results] == [200, 200]
            assert all(r.json['timecard_id'] == card for r in results)
            verify_card(card, corrected=False)

            worker = sign_in(0)
            card = open_card(worker)
            change = correction(card, close=True)
            correction_result, out = parallel(lambda: request(f'owner/timecards/{card}/correction', change, owner_headers),
                                              lambda: request(f'team/clock-out/{card}', tips, worker))
            assert out.status_code == 200
            assert correction_result.status_code in (200, 409)
            label = 'correction_before_checkout' if correction_result.status_code == 200 else 'checkout_before_correction'
            outcomes[label] = outcomes.get(label, 0) + 1
            verify_card(card, corrected=correction_result.status_code == 200,
                        employee_closed=correction_result.status_code != 200)
            with psycopg.connect(dsn) as connection:
                saved = connection.execute('select clock_in_at from trunks_staff.timecards where id=%s', (card,)).fetchone()[0]
                assert saved.isoformat() == change['corrected_in' if correction_result.status_code == 200 else 'original_in']

            worker, stale = sign_in(1), sign_in(1)
            card = open_card(worker)
            change = correction(card, close=True)
            owner_result, kiosk = parallel(lambda: request(f'owner/timecards/{card}/correction', change, owner_headers),
                                           lambda: request('team/clock-in', {}, stale))
            assert owner_result.status_code == 200
            assert kiosk.status_code in (200, 409)
            if kiosk.status_code == 200:
                assert kiosk.json['timecard_id'] == card
            else:
                assert kiosk.json['code'] == 'stale_clock_in'
            label = 'existing_shift_before_owner_close' if kiosk.status_code == 200 else 'stale_after_owner_close'
            outcomes[label] = outcomes.get(label, 0) + 1
            verify_card(card, corrected=True, earnings=False, employee_closed=False)
            if (iteration + 1) % 10 == 0:
                print(f'Four punch/correction families: {iteration+1}/{repetitions} passed.', flush=True)

        report = app.test_client().get('/api/staff/owner/timecards?include_csv=1', headers=owner_headers)
        assert report.status_code == 200
        rows = list(csv.DictReader(StringIO(report.json['csv'].removeprefix('\ufeff'))))
        assert len(rows) == 3 * repetitions
        assert sum(Decimal(row['Total reported'] or '0') for row in rows) == Decimal(104) * repetitions
        with psycopg.connect(dsn) as connection:
            assert connection.execute('select count(*) from trunks_staff.timecards where organization_id=%s', (organization,)).fetchone() == (len(rows),)
            assert connection.execute('select count(*) from trunks_staff.timecards where organization_id=%s and clock_out_at < clock_in_at', (organization,)).fetchone() == (0,)
            assert not connection.execute('select employee_id from trunks_staff.timecards where organization_id=%s and clock_out_at is null group by employee_id having count(*)>1', (organization,)).fetchall()
        # Hold a test-only gate immediately after the correction takes its owner
        # lock. Checkout must still be able to notify the owner and commit. The
        # former FOR UPDATE owner lock blocked that foreign-key check. Restore
        # the exact function definition even if this deterministic probe fails.
        worker = sign_in(0)
        probe_card = open_card(worker)
        change = correction(probe_card, close=True)
        signature = 'trunks_staff.correct_timecard(uuid,uuid,timestamptz,timestamptz,timestamptz,timestamptz,text)'
        with psycopg.connect(dsn) as connection:
            definition = connection.execute('select pg_get_functiondef(%s::regprocedure)', (signature,)).fetchone()[0]
            anchor = 'where id = owner_uuid and active for no key update;'
            assert definition.count(anchor) == 1
            gate_key = secrets.randbelow(1_000_000_000) + 1
            paused = definition.replace(anchor, anchor + f'\n    perform pg_advisory_xact_lock({gate_key});', 1)
            connection.execute(paused)
        try:
            with psycopg.connect(dsn, autocommit=True) as gate, ThreadPoolExecutor(max_workers=2) as workers:
                gate.execute('select pg_advisory_lock(%s)', (gate_key,))
                owner_future = workers.submit(request, f'owner/timecards/{probe_card}/correction', change, owner_headers)
                try:
                    deadline = monotonic() + 3
                    while monotonic() < deadline:
                        waiting = gate.execute('select exists(select 1 from pg_stat_activity where %s=any(pg_blocking_pids(pid)))',
                                               (gate.info.backend_pid,)).fetchone()[0]
                        if waiting:
                            break
                        sleep(.01)
                    else:
                        raise AssertionError('Correction never reached the test gate')
                    checkout = workers.submit(request, f'team/clock-out/{probe_card}', tips, worker)
                    assert checkout.result(timeout=2).status_code == 200
                finally:
                    gate.execute('select pg_advisory_unlock(%s)', (gate_key,))
                assert owner_future.result(timeout=5).status_code == 409
        finally:
            with psycopg.connect(dsn) as connection:
                connection.execute(definition)
        verify_card(probe_card, corrected=False)
        print('Held owner lock did not block checkout notification; stale correction returned 409.', flush=True)

        timings.sort()
        result = {'result': 'passed', 'scope': 'Flask WSGI API and real local PostgreSQL; not hosted HTTP/browser capacity',
                  'repetitions_per_family': repetitions, 'families': ['two_device_clock_in', 'two_device_clock_out', 'checkout_owner_correction', 'clock_in_owner_closure'],
                  'timecards': len(rows), 'earnings_reports': 2*repetitions, 'total_reported': str(Decimal(104)*repetitions),
                  'additional_held_owner_lock_probe': 'passed; one separate completed bartender timecard',
                  'outcomes': outcomes, 'requests': len(timings),
                  'latency_seconds': {label: timings[ceil(q*len(timings))-1] for label,q in [('p50',.5),('p95',.95),('p99',.99)]}}
        (evidence/'result.json').write_text(json.dumps(result, indent=2))
        print(json.dumps(result), flush=True)
    except Exception as error:
        (evidence/'result.json').write_text(json.dumps({'result':'failed','error_type':type(error).__name__}))
        raise
