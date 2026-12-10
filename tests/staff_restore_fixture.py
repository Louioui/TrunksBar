"""Restore a synthetic staff backup in the disposable cluster from check_staff_schema.sh."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO
import json
from pathlib import Path
import secrets
from subprocess import run
from unittest.mock import Mock
from uuid import uuid4

import psycopg
from flask import Flask
from psycopg import sql

from staff_api import staff_api
from staff_auth import OwnerPinLogin, SupabaseOwnerAuth
from staff_reports import PACIFIC, timecards_csv
from staff_repository import StaffRepository
from test_staff_auth import auth_token


SESSION_TABLES = ("employee_sessions", "owner_sessions")


def staff_rows(connection):
    tables = connection.execute(
        "select tablename from pg_tables where schemaname = 'trunks_staff' order by tablename"
    ).fetchall()
    return {
        table: connection.execute(
            # Supabase's ICU locale and a local C locale can order the same
            # serialized rows differently. Use a fixed binary collation so
            # equality checks compare records rather than locale sort order.
            sql.SQL('select to_jsonb(record) from trunks_staff.{} record order by to_jsonb(record)::text collate "C"').format(
                sql.Identifier(table)
            )
        ).fetchall()
        for (table,) in tables
    }


def initialize_target(socket, target, auth_users):
    run(["createdb", "-h", socket, "-T", "template0", "staff_restore"], check=True)
    with psycopg.connect(target) as connection:
        connection.execute(
            """create schema extensions;
               create extension btree_gist with schema extensions;
               create schema auth;
               create table auth.users(id uuid primary key);
               create table auth.sessions(id uuid primary key, user_id uuid not null
                   references auth.users(id) on delete cascade);
               create function auth.uid() returns uuid language sql stable
                   as $$ select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
               grant usage on schema auth to authenticated;"""
        )
        with connection.cursor() as cursor:
            cursor.executemany("insert into auth.users values (%s)", auth_users)


def check_staff_restore(socket):
    source = f"host={socket} dbname=postgres"
    target = f"host={socket} dbname=staff_restore"
    pin_lookup_key = secrets.token_bytes(32)
    administrator = StaffRepository(source, require_tls=False, pin_lookup_key=pin_lookup_key)
    repository = StaffRepository(source + " user=trunks_staff_test_login", require_tls=False,
                                 pin_lookup_key=pin_lookup_key)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    start, end = now - timedelta(days=1), now + timedelta(days=1)
    owner, organization, auth_session = uuid4(), uuid4(), uuid4()
    with psycopg.connect(source) as connection:
        connection.execute("insert into auth.users(id) values (%s)", (owner,))
        connection.execute("insert into auth.sessions(id, user_id) values (%s, %s)", (auth_session, owner))
        connection.execute(
            "insert into trunks_staff.organizations(id, name) values (%s, 'Synthetic recovery')", (organization,),
        )
        connection.execute(
            """insert into trunks_staff.owner_users(id, organization_id, display_name)
               values (%s, %s, 'Synthetic recovery owner')""", (owner, organization),
        )
    owner_token = "own_" + secrets.token_urlsafe(32)
    old_owner_pin, new_owner_pin = "7943216851", "6842109537"
    assert administrator.reset_owner_pin(owner, old_owner_pin)
    assert administrator.reset_owner_pin(owner, new_owner_pin)
    _, pin_version = repository.reserve_owner_pin_attempt(owner)
    assert repository.create_owner_session(owner, auth_session, owner_token, end, pin_version=pin_version)

    bartender = repository.create_employee(owner, "TB-8101", "Synthetic bartender", "Bartender")
    barback = repository.create_employee(owner, "TB-8102", "Synthetic barback", "Barback")
    security = repository.create_employee(owner, "TB-8103", "Synthetic security", "Security")
    assert repository.reset_employee_pin(owner, bartender, "781001")
    assert repository.reset_employee_pin(owner, bartender, "781004")
    assert repository.reset_employee_pin(owner, barback, "781002")
    assert repository.reset_employee_pin(owner, security, "781003")

    bartender_token = repository.sign_in_with_pin("781004", client_address="192.0.2.30")
    corrected_card = repository.punch_with_session(bartender_token)
    assert repository.punch_with_session(
        bartender_token, timecard_id=corrected_card, pos_tips=Decimal("113.25"), cash_tips=Decimal("19.75"),
    ) == corrected_card
    original, = repository.owner_timecards(owner, start, end, bartender)
    corrected_in = original["clock_in_at"] - timedelta(minutes=15)
    assert repository.correct_timecard(owner, corrected_card, original["clock_in_at"], original["clock_out_at"],
                                       corrected_in, original["clock_out_at"], "Synthetic missed punch correction")

    barback_token = repository.sign_in_with_pin("781002", client_address="192.0.2.31")
    barback_card = repository.punch_with_session(barback_token)
    assert repository.punch_with_session(barback_token, timecard_id=barback_card,
                                         barback_earnings=Decimal("21.50")) == barback_card
    assert repository.deactivate_employee(owner, barback)

    assigned = uuid4()
    assert repository.assign_shift(owner, security, assigned, "Security", now + timedelta(hours=2),
                                     now + timedelta(hours=8)) == assigned
    employee_token = repository.sign_in_with_pin("781003", client_address="192.0.2.32")
    open_card = repository.punch_with_session(employee_token)
    assert repository.team_clock_status(employee_token)["open_timecard_id"] == open_card

    with psycopg.connect(source) as connection:
        snapshot = staff_rows(connection)
        auth_users = connection.execute("select id from auth.users").fetchall()
    before_csv = timecards_csv(repository.owner_timecards(owner, start, end))
    assert all(snapshot[table] for table in SESSION_TABLES), "Fixture must contain active sessions before backup"
    dump = Path(socket) / "staff.dump"
    dump.touch(mode=0o600)
    run(["pg_dump", "-h", socket, "-d", "postgres", "--schema=trunks_staff", "--format=custom",
         *(f"--exclude-table-data=trunks_staff.{table}" for table in SESSION_TABLES), "-f", str(dump)], check=True)

    assert repository.correct_timecard(owner, corrected_card, corrected_in, original["clock_out_at"],
                                       corrected_in + timedelta(minutes=5), original["clock_out_at"],
                                       "Synthetic incorrect correction")
    with psycopg.connect(source) as connection:
        connection.execute("update trunks_staff.tip_reports set cash_tips = 0 where timecard_id = %s",
                           (corrected_card,))
    assert timecards_csv(repository.owner_timecards(owner, start, end)) != before_csv

    initialize_target(socket, target, auth_users)
    run(["pg_restore", "-h", socket, "-d", "staff_restore", "--exit-on-error", str(dump)], check=True)
    with psycopg.connect(target) as connection:
        recovered = staff_rows(connection)
        privileges = connection.execute(
            """select has_schema_privilege('anon', 'trunks_staff', 'USAGE'),
                      has_table_privilege('authenticated', 'trunks_staff.employee_pin_credentials', 'SELECT'),
                      has_table_privilege('authenticated', 'trunks_staff.employee_sessions', 'SELECT'),
                      has_table_privilege('authenticated', 'trunks_staff.owner_sessions', 'SELECT'),
                      has_table_privilege('authenticated', 'trunks_staff.owner_pin_credentials', 'SELECT'),
                      has_column_privilege('trunks_staff_backend', 'trunks_staff.owner_pin_credentials', 'pin_hash', 'UPDATE'),
                      has_table_privilege('trunks_staff_backend', 'trunks_staff.audit_events', 'UPDATE')"""
        ).fetchone()
        assert privileges == (False,) * 7, "Restore widened staff data privileges"
    assert recovered.keys() == snapshot.keys()
    for table, expected in snapshot.items():
        assert recovered[table] == ([] if table in SESSION_TABLES else expected), f"Restore mismatch in {table}"
    print(f"Restored all {len(snapshot)} staff tables with restricted access. App sessions were omitted.")

    restored = StaffRepository(target + " user=trunks_staff_test_login", require_tls=False, pin_lookup_key=pin_lookup_key)
    assert timecards_csv(restored.owner_timecards(owner, start, end)) == before_csv
    corrected, = restored.owner_timecards(owner, start, end, bartender, status="corrected")
    assert (corrected["id"], corrected["clock_in_at"], corrected["cash_tips"]) == (
        corrected_card, corrected_in, Decimal("19.75"),
    )
    app = Flask(__name__)
    config = OwnerPinLogin(owner, "owner@example.invalid", secrets.token_urlsafe(32))
    owner_auth = SupabaseOwnerAuth("https://synthetic-restore.example.invalid", "synthetic-key",
                                  restored, pin_login=config)
    owner_auth._opener = Mock()
    app.register_blueprint(staff_api(owner_auth, restored, owner_pin_only=True))
    client = app.test_client()
    team_route = "/api/staff/team"
    report_route = "/api/staff/owner/timecards"
    assert client.get(report_route, headers={"Authorization": "Bearer " + owner_token}).status_code == 401
    stale_headers = {"Authorization": "Bearer " + employee_token}
    assert client.post(team_route + "/clock-in", headers=stale_headers, json={}).status_code == 401

    fresh_owner_session = uuid4()
    with psycopg.connect(target) as connection:
        connection.execute("insert into auth.sessions(id, user_id) values (%s, %s)", (fresh_owner_session, owner))
    owner_sign_in = "/api/staff/owner/sign-in"
    assert client.post(owner_sign_in, json={"pin": old_owner_pin}).status_code == 401
    assert owner_auth._opener.open.call_count == 0
    owner_auth._opener.open.side_effect = [
        BytesIO(json.dumps({"access_token": auth_token(owner, fresh_owner_session, end)}).encode()),
        BytesIO(json.dumps({"id": str(owner)}).encode()),
    ]
    owner_response = client.post(owner_sign_in, json={"pin": new_owner_pin})
    assert owner_response.status_code == 200
    fresh_owner_token = owner_response.json["token"]
    report = client.get(report_route, headers={"Authorization": "Bearer " + fresh_owner_token}, query_string={
        "from": start.astimezone(PACIFIC).date().isoformat(),
        "through": end.astimezone(PACIFIC).date().isoformat(),
        "include_csv": "1",
    })
    assert report.status_code == 200 and report.json["csv"] == before_csv
    assert restored.sign_in_with_pin("781001", client_address="192.0.2.30") is None
    assert restored.sign_in_with_pin("781002", client_address="192.0.2.31") is None
    assert restored.sign_in_with_pin("781004", client_address="192.0.2.30")

    wrong_configuration = StaffRepository(target + " user=trunks_staff_test_login", require_tls=False,
                                          pin_lookup_key=secrets.token_bytes(32))
    assert wrong_configuration.sign_in_with_pin("781003", client_address="192.0.2.33") is None
    sign_in = client.post(team_route + "/sign-in", json={"pin": "781003"})
    assert sign_in.status_code == 200
    fresh_headers = {"Authorization": "Bearer " + sign_in.json["token"]}
    status = client.get(team_route + "/status", headers=fresh_headers).json
    assert status["open_timecard_id"] == str(open_card)
    assert [entry["id"] for entry in status["schedules"]] == [str(assigned)]
    assert client.post(team_route + "/clock-in", headers=fresh_headers, json={}).json["timecard_id"] == str(open_card)
    clock_out = team_route + f"/clock-out/{open_card}"
    for _ in range(2):
        assert client.post(clock_out, headers=fresh_headers, json={}).json["timecard_id"] == str(open_card)
    with psycopg.connect(target) as connection:
        actions = connection.execute(
            "select action from trunks_staff.audit_events where entity_id = %s order by action", (open_card,),
        ).fetchall()
        assert actions == [("clock_in",), ("clock_out",)]
    print("Recovered original corrections, audit history, earnings, schedule, and CSV. Only the latest owner PIN signed in. A fresh employee session reused the open shift and retry recorded one clock-out.")
