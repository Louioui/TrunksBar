"""Seeded generated workflow scenarios against real staff routes and PostgreSQL.

The independent model predicts one closed card per scenario and exact earnings.
This does not replace calendar serializer properties or coverage race fixtures.
"""

from collections import Counter
import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import random
import secrets
from tempfile import mkdtemp
from uuid import uuid4

from flask import Flask
import psycopg

from staff_api import staff_api
from staff_auth import SupabaseOwnerAuth
from staff_repository import StaffRepository


def check_workflow_properties(dsn, scenarios=1000):
    assert 1 <= scenarios <= 2000
    evidence = Path(mkdtemp(prefix='trunks-workflow-properties-'))
    print(f'Generated workflow evidence: {evidence}', flush=True)
    rng = random.Random(12092026)
    repository = StaffRepository(dsn + ' user=trunks_staff_test_login', require_tls=False,
                                 pin_lookup_key=secrets.token_bytes(32))
    owner, organization, auth_session = uuid4(), uuid4(), uuid4()
    with psycopg.connect(dsn) as connection:
        connection.execute('insert into auth.users values (%s)', (owner,))
        connection.execute('insert into auth.sessions values (%s,%s)', (auth_session, owner))
        connection.execute("insert into trunks_staff.organizations(id,name) values (%s,'Synthetic generated workflows')", (organization,))
        connection.execute("insert into trunks_staff.owner_users(id,organization_id,display_name) values (%s,%s,'Synthetic owner')",
                           (owner, organization))
    owner_token = 'own_' + secrets.token_urlsafe(32)
    assert repository.create_owner_session(owner, auth_session, owner_token,
                                           datetime.now(timezone.utc) + timedelta(minutes=30))
    owner_headers = {'Authorization': 'Bearer ' + owner_token}
    staff = []
    for index in range(18):
        role = ('Bartender', 'Barback', 'Security')[index % 3]
        code = f'TB-{8500+index}'
        employee = repository.create_employee(owner, code, f'Synthetic workflow {index}', role)
        pin = str(785000 + index)
        assert repository.reset_employee_pin(owner, employee, pin)
        staff.append((employee, code, role, pin))
    app = Flask(__name__)
    app.register_blueprint(staff_api(SupabaseOwnerAuth('https://properties.example.invalid', 'synthetic', repository),
                                     repository, enable_simulation=True))
    statuses, patterns, roles = Counter(), Counter(), Counter()
    model = {}
    expected_money = Decimal(0)

    def request(path, body=None, headers=None, expected=200, *, method='post'):
        client = app.test_client()
        response = getattr(client, method)('/api/staff/' + path, json=body, headers=headers or {})
        statuses[str(response.status_code)] += 1
        assert response.status_code == expected, (path, response.status_code, response.json)
        assert response.headers['Cache-Control'] == 'private, no-store'
        return response.json

    def sign_in(worker):
        token = request('team/sign-in', {'pin': worker[3]})['token']
        return {'Authorization': 'Bearer ' + token}

    def check_integrity(completed):
        with psycopg.connect(dsn) as connection:
            assert connection.execute('select count(*) from trunks_staff.timecards where organization_id=%s', (organization,)).fetchone() == (completed,)
            assert connection.execute('select count(*) from trunks_staff.timecards where organization_id=%s and (clock_out_at is null or clock_out_at<clock_in_at)', (organization,)).fetchone() == (0,)
            assert not connection.execute('''select p.id from trunks_staff.tip_reports p join trunks_staff.timecards t on t.id=p.timecard_id
                where p.organization_id=%s and (p.employee_id<>t.employee_id or p.organization_id<>t.organization_id)''', (organization,)).fetchall()
            counts = dict(connection.execute("select action,count(*) from trunks_staff.audit_events where organization_id=%s and action in ('clock_in','clock_out','submit_tips') group by action", (organization,)).fetchall())
            assert counts.get('clock_in', 0) == completed and counts.get('clock_out', 0) == completed
            assert counts.get('submit_tips', 0) == sum(row['role'] != 'Security' for row in model.values())

    invalid_values = ('', '-1', '1.001', '$12', '1,000', 'NaN', 'Infinity', '100000000', None, 12, True)
    current_scenario = None
    try:
        for index in range(scenarios):
            worker = rng.choice(staff)
            employee, code, role, _ = worker
            pattern = rng.choice(('replay', 'expired_before_punch', 'revoked_after_clock_in',
                                  'stale_second_device', 'unknown_timecard', 'invalid_earnings'))
            current_scenario = {'index': index, 'role': role, 'pattern': pattern}
            patterns[pattern] += 1
            roles[role] += 1
            headers = sign_in(worker)
            if pattern == 'expired_before_punch':
                token = headers['Authorization'].removeprefix('Bearer ')
                with psycopg.connect(dsn) as connection:
                    connection.execute("update trunks_staff.employee_sessions set created_at=clock_timestamp()-interval '1 hour', expires_at=clock_timestamp()-interval '1 second' where token_hash=%s",
                                       (sha256(token.encode()).digest(),))
                request('team/clock-in', {}, headers, expected=401)
                request('team/status', headers=headers, expected=401, method='get')
                headers = sign_in(worker)
            stale = sign_in(worker) if pattern == 'stale_second_device' else None
            card = request('team/clock-in', {}, headers)['timecard_id']
            if pattern == 'revoked_after_clock_in':
                request('team/sign-out', {}, headers)
                request(f'team/clock-out/{card}', {}, headers, expected=401)
                headers = sign_in(worker)
                status = request('team/status', headers=headers, method='get')
                assert status['open_timecard_id'] == card
            if pattern == 'unknown_timecard':
                request(f'team/clock-out/{uuid4()}', {}, headers, expected=404)
            if role != 'Security':
                field = 'pos_tips' if role == 'Bartender' else 'barback_earnings'
                bad = rng.choice(invalid_values)
                request(f'team/clock-out/{card}', {field: bad}, headers, expected=400)
                with psycopg.connect(dsn) as connection:
                    assert connection.execute('select clock_out_at from trunks_staff.timecards where id=%s', (card,)).fetchone() == (None,)
                    assert connection.execute('select count(*) from trunks_staff.tip_reports where timecard_id=%s', (card,)).fetchone() == (0,)
            else:
                request(f'team/clock-out/{card}', {'cash_tips': '1'}, headers, expected=400)
            first = Decimal(rng.choice((0, 1, 9, rng.randrange(1000000)))) / 100
            second = Decimal(rng.choice((0, 1, 25, rng.randrange(1000000)))) / 100
            amounts = {'pos_tips': str(first), 'cash_tips': str(second)} if role == 'Bartender' else (
                {'barback_earnings': str(first)} if role == 'Barback' else {})
            total = first + second if role == 'Bartender' else first if role == 'Barback' else Decimal(0)
            request(f'team/clock-out/{card}', amounts, headers)
            # Model a lost successful reply: replay must preserve the first saved
            # amounts and timestamp even if a stale form now contains other values.
            request(f'team/clock-out/{card}', amounts, headers)
            if pattern == 'revoked_after_clock_in':
                # This fresh session completed a pre-existing shift without
                # issuing its original clock-in receipt. Reopening from it
                # must require another sign-in, rather than invent a shift.
                replay = request('team/clock-in', {}, headers, expected=409)
                assert replay['code'] == 'stale_clock_in'
            else:
                assert request('team/clock-in', {}, headers)['timecard_id'] == card
            if stale:
                conflict = request('team/clock-in', {}, stale, expected=409)
                assert conflict['code'] == 'stale_clock_in'
            status = request('team/status', headers=headers, method='get')
            assert status['open_timecard_id'] is None
            recent = next(row for row in status['recent_timecards'] if row['id'] == card)
            assert recent['role'] == role
            model[card] = {'code': code, 'role': role, 'total': total,
                           'pos': first if role == 'Bartender' else None,
                           'cash': second if role == 'Bartender' else None,
                           'barback': first if role == 'Barback' else None}
            expected_money += total
            if (index + 1) % 50 == 0 or index == scenarios-1:
                check_integrity(index + 1)
                print(f'{index+1}/{scenarios} generated workflows passed with exact integrity checks.', flush=True)
        report = request('owner/timecards?include_csv=1', headers=owner_headers, method='get')
        assert len(report['timecards']) == scenarios
        for row in report['timecards']:
            expected = model[row['id']]
            assert row['employee_code'] == expected['code'] and row['shift_role'] == expected['role']
            for field, key in (('pos_tips','pos'),('cash_tips','cash'),('barback_earnings','barback')):
                value = None if row[field] is None else Decimal(row[field])
                assert value == expected[key], (row['id'], field)
        rows = list(csv.DictReader(StringIO(report['csv'].removeprefix('\ufeff'))))
        assert len(rows) == scenarios
        assert sum(Decimal(row['Total reported'] or '0') for row in rows) == expected_money
        result = {'result':'passed', 'seed':12092026, 'scenarios':scenarios, 'patterns':dict(patterns),
                  'roles':dict(roles), 'http_statuses':dict(statuses), 'total_reported':str(expected_money),
                  'model_records':len(model), 'scope':'real local PostgreSQL and Flask WSGI API; generated punch/session/earnings transitions, not hosted Auth or calendar/coverage properties'}
        (evidence/'result.json').write_text(json.dumps(result, indent=2))
        print(json.dumps(result), flush=True)
    except Exception as error:
        (evidence/'result.json').write_text(json.dumps({'result':'failed','scenario':current_scenario,'error_type':type(error).__name__}))
        raise
