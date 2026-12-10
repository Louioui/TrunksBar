"""Seeded schedule/coverage/archive properties on disposable PostgreSQL only.

Complements the separate generated punch/session/earnings fixture. Real staff
API/database behavior and filesystem retries are used; no hosted credentials.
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
from unittest.mock import patch
from uuid import uuid4

from flask import Flask
import psycopg

from staff_api import staff_api
from staff_auth import SupabaseOwnerAuth
import staff_reports as reports
from staff_repository import StaffRepository


def check_planning_properties(dsn, scenarios=1000):
    assert 1 <= scenarios <= 2000 and 'host=/tmp/' in dsn and 'password=' not in dsn
    evidence = Path(mkdtemp(prefix='trunks-planning-properties-'))
    print(f'Planning property evidence: {evidence}', flush=True)
    rng = random.Random(12102026)
    repo = StaffRepository(dsn+' user=trunks_staff_test_login', require_tls=False,
                           pin_lookup_key=secrets.token_bytes(32))
    owner, organization, provider = uuid4(), uuid4(), uuid4()
    now = datetime.now(timezone.utc)
    with psycopg.connect(dsn) as db:
        db.execute('insert into auth.users values (%s)', (owner,))
        db.execute('insert into auth.sessions values (%s,%s)', (provider, owner))
        db.execute("insert into trunks_staff.organizations(id,name) values (%s,'Synthetic planning properties')", (organization,))
        db.execute("insert into trunks_staff.owner_users(id,organization_id,display_name) values (%s,%s,'Synthetic owner')", (owner, organization))
    owner_token = 'own_'+secrets.token_urlsafe(32)
    assert repo.create_owner_session(owner, provider, owner_token, now+timedelta(minutes=30))
    people = {}
    for role_index, role in enumerate(('Bartender', 'Barback', 'Security')):
        people[role] = []
        for index in range(3):
            code = f'TB-{9700+role_index*3+index}'
            employee = repo.create_employee(owner, code, f'Synthetic {role} {index}', role)
            pin = str(797000+role_index*3+index)
            assert repo.reset_employee_pin(owner, employee, pin)
            token = repo.sign_in_with_pin(pin, client_address='192.0.2.240')
            people[role].append((employee, code, token))
    app = Flask(__name__)
    app.register_blueprint(staff_api(SupabaseOwnerAuth('https://planning.example.invalid', 'synthetic', repo), repo))
    client = app.test_client()
    statuses, outcomes, roles, export_modes = Counter(), Counter(), Counter(), Counter()
    model_by_week = {}
    sequence = None

    def call(method, path, token, body=None, expected=200):
        response = client.open('/api/staff/'+path, method=method, json=body,
                               headers={'Authorization': 'Bearer '+token})
        statuses[str(response.status_code)] += 1
        assert response.status_code == expected, (path, response.status_code, response.json)
        assert response.headers['Cache-Control'] == 'private, no-store'
        return response.json

    try:
        for index in range(scenarios):
            role = rng.choice(tuple(people)); roles[role] += 1
            original, replacement, bystander = people[role]
            outcome = rng.choice(('ignored', 'approved', 'denied', 'declined', 'cancelled', 'owner_decides'))
            sequence = {'index': index, 'role': role, 'coverage': outcome}
            shift, offer = uuid4(), uuid4()
            starts = now+timedelta(days=3+index*2, hours=rng.randrange(24), minutes=rng.randrange(60))
            ends = starts+timedelta(hours=rng.randrange(1, 13))
            repo.assign_shift(owner, original[0], shift, role, starts, ends)
            # Edits carry a version: a second tab cannot silently overwrite it.
            changed = {'version': 1, 'cancel': False, 'starts_at': (starts+timedelta(minutes=1)).isoformat(),
                       'ends_at': (ends+timedelta(minutes=1)).isoformat()}
            call('POST', f'owner/schedules/{shift}/change', owner_token, changed)
            call('POST', f'owner/schedules/{shift}/change', owner_token, changed, 409)
            body = {'shift_id': str(shift), 'teammate_code': replacement[1], 'request_id': str(offer)}
            call('POST', 'team/coverage', original[2], body)
            call('POST', 'team/coverage', original[2], body)
            call('POST', f'team/coverage/{offer}/response', bystander[2], {'accept': True}, 404)
            if outcome == 'cancelled':
                call('POST', f'owner/schedules/{shift}/change', owner_token, {'version': 2, 'cancel': True})
                call('POST', f'team/coverage/{offer}/response', replacement[2], {'accept': True}, 409)
            elif outcome == 'owner_decides':
                call('POST', f'owner/coverage/{offer}/decision', owner_token, {'approve': True})
            elif outcome != 'ignored':
                accept = outcome != 'declined'
                call('POST', f'team/coverage/{offer}/response', replacement[2], {'accept': accept})
                call('POST', f'team/coverage/{offer}/response', replacement[2], {'accept': accept})
                if accept:
                    approve = outcome == 'approved'
                    call('POST', f'owner/coverage/{offer}/decision', owner_token, {'approve': approve})
                    call('POST', f'owner/coverage/{offer}/decision', owner_token, {'approve': approve})
                else:
                    call('POST', f'owner/coverage/{offer}/decision', owner_token, {'approve': True}, 409)
            expected_status = {'ignored': 'Offered', 'approved': 'Approved', 'denied': 'Denied',
                               'declined': 'Declined', 'cancelled': 'Cancelled', 'owner_decides': 'Approved'}[outcome]
            expected_employee = replacement[0] if expected_status == 'Approved' else original[0]
            with psycopg.connect(dsn) as db:
                assert db.execute('select s.employee_id,s.status,c.status from trunks_staff.schedules s join trunks_staff.coverage_requests c on c.schedule_id=s.id where s.id=%s and c.id=%s', (shift, offer)).fetchone() == (expected_employee, 'cancelled' if outcome == 'cancelled' else 'scheduled', expected_status)
                audit = dict(db.execute('select action,count(*) from trunks_staff.audit_events where entity_id=%s group by action', (offer,)).fetchall())
                assert audit['coverage_offered'] == 1 and all(count == 1 for count in audit.values())
            outcomes[outcome] += 1

            # Generated historical row and independent cumulative week model.
            week_offset = rng.randrange(8)
            completed_monday = now.astimezone(reports.PACIFIC).date()
            completed_monday -= timedelta(days=completed_monday.weekday()+7+week_offset*7)
            clock_in = datetime.combine(completed_monday+timedelta(days=rng.randrange(7)),
                                        datetime.min.time(), reports.PACIFIC)+timedelta(hours=rng.randrange(24))
            elapsed = rng.randrange(1, 12*3600)
            clock_out = clock_in.astimezone(timezone.utc)+timedelta(seconds=elapsed)
            card = uuid4(); blank = role == 'Security' or rng.randrange(3) == 0
            pos = Decimal(rng.choice((0, 1, rng.randrange(100000))))/100
            cash = Decimal(rng.choice((0, rng.randrange(10000))))/100
            amount = Decimal(0) if blank else pos+cash if role == 'Bartender' else pos
            with psycopg.connect(dsn) as db:
                db.execute("insert into trunks_staff.timecards(id,organization_id,employee_id,shift_role,clock_in_at,clock_out_at,source) values (%s,%s,%s,%s,%s,%s,'IMPORTED')", (card, organization, original[0], role, clock_in, clock_out))
                if not blank:
                    db.execute('insert into trunks_staff.tip_reports(organization_id,employee_id,timecard_id,report_date,pos_tips,cash_tips,barback_earnings) values (%s,%s,%s,%s,%s,%s,%s)', (organization, original[0], card, clock_in.date(), pos if role == 'Bartender' else 0, cash if role == 'Bartender' else 0, pos if role == 'Barback' else None))
            expected_rows = model_by_week.setdefault(completed_monday, [])
            expected_rows.append((elapsed, amount, blank))
            directory = evidence/f'private-archives-{index}'
            export_mode = rng.choice(('ordinary', 'write_failure', 'published_before_journal'))
            export_modes[export_mode] += 1
            when = datetime.combine(completed_monday+timedelta(days=7), datetime.min.time(), reports.PACIFIC)+timedelta(hours=7)
            original_write = reports._write_private_text
            failed = False
            def interrupted_write(path, content):
                nonlocal failed
                if path.suffix == '.csv' and not failed:
                    failed = True
                    if export_mode == 'published_before_journal':
                        original_write(path, content)
                    raise OSError('Synthetic generated export interruption')
                original_write(path, content)
            if export_mode == 'ordinary':
                reports.run_scheduled_weekly_csv(repo, owner, directory, now=when)
            else:
                with patch.object(reports, '_write_private_text', interrupted_write):
                    try:
                        reports.run_scheduled_weekly_csv(repo, owner, directory, now=when)
                        raise AssertionError('Injected export interruption did not reach the write')
                    except OSError:
                        pass
                job = reports.list_weekly_export_jobs(directory, organization)[0]
                assert job['status'] == 'failed'
            job = reports.retry_weekly_csv(repo, owner, directory, completed_monday.isoformat())
            assert job['status'] == 'completed'
            _, content = reports.read_weekly_archive(directory, organization, completed_monday.isoformat())
            digest = sha256(content.encode()).hexdigest()
            rows = list(csv.DictReader(StringIO(content.removeprefix('\ufeff'))))
            assert len(rows) == len(expected_rows) == job['row_count']
            assert sum(int(row['Elapsed seconds']) for row in rows) == sum(row[0] for row in expected_rows)
            assert sum(Decimal(row['Total reported'] or '0') for row in rows) == sum(row[1] for row in expected_rows)
            assert sum(row['Total reported'] == '' for row in rows) == sum(row[2] for row in expected_rows)
            reports.retry_weekly_csv(repo, owner, directory, completed_monday.isoformat())
            assert reports.run_scheduled_weekly_csv(repo, owner, directory, now=when) is None
            assert sha256(reports.read_weekly_archive(directory, organization, completed_monday.isoformat())[1].encode()).hexdigest() == digest
            if (index+1) % 100 == 0:
                print(f'{index+1}/{scenarios} mixed planning/export cases passed.', flush=True)
        result = {'result': 'passed', 'seed': 12102026, 'scenarios': scenarios,
                  'roles': dict(roles), 'coverage_outcomes': dict(outcomes),
                  'export_modes': dict(export_modes), 'http_statuses': dict(statuses),
                  'report_rows': sum(map(len, model_by_week.values())),
                  'scope': 'Disposable local PostgreSQL/WSGI APIs and real private archive files; generated schedule versions, coverage decisions, historical durations, zero/blank/manual amounts and export retries; no browser or hosted capacity claim'}
        (evidence/'result.json').write_text(json.dumps(result, indent=2)); print(json.dumps(result), flush=True)
    except Exception as error:
        (evidence/'result.json').write_text(json.dumps({'result': 'failed', 'scenario': sequence, 'error_type': type(error).__name__})); raise
