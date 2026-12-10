"""Report-load rehearsal for the disposable database created by check_staff_schema.sh."""

import secrets
from datetime import datetime, timedelta, timezone
from time import perf_counter
from uuid import uuid4

import psycopg

from staff_reports import timecards_csv
from staff_repository import StaffRepository


def check_report_load(dsn):
    owner = uuid4()
    start = datetime(2026, 10, 1, tzinfo=timezone.utc)
    with psycopg.connect(dsn) as connection:
        organization = connection.execute(
            "insert into trunks_staff.organizations(name) values ('Synthetic load test') returning id"
        ).fetchone()[0]
        connection.execute("insert into auth.users values (%s)", (owner,))
        connection.execute(
            "insert into trunks_staff.owner_users values (%s, %s, 'Synthetic owner')",
            (owner, organization),
        )
    repository = StaffRepository(
        dsn + " user=trunks_staff_test_login", require_tls=False, pin_lookup_key=secrets.token_bytes(32)
    )
    added = 0
    for employees in (1, 10, 50, 100, 500):
        with psycopg.connect(dsn) as connection:
            connection.execute(
                """with staff as (
                       insert into trunks_staff.employees (organization_id, employee_code, full_name, role)
                       select %s, 'TB-' || lpad(n::text, 4, '0'), 'Synthetic Worker ' || n, 'Security'
                       from generate_series(%s::integer, %s::integer) n returning id, organization_id
                   )
                   insert into trunks_staff.timecards
                       (organization_id, employee_id, shift_role, clock_in_at, clock_out_at, source)
                   select organization_id, id, 'Security', %s::timestamptz + interval '1 day' * shifts.n,
                          %s::timestamptz + interval '1 day' * shifts.n + interval '8 hours', 'PIN'
                   from staff cross join generate_series(0, 19) shifts(n)""",
                (organization, added + 1, employees, start, start),
            )
        added = employees
        tick = perf_counter()
        rows = repository.owner_timecards(owner, start, start + timedelta(days=30))
        query_time = perf_counter() - tick
        tick = perf_counter()
        csv = timecards_csv(rows)
        csv_time = perf_counter() - tick
        assert len(rows) == employees * 20
        assert len({row["id"] for row in rows}) == len(rows)
        assert all(row["elapsed_seconds"] == 28800 and row["total_reported"] is None for row in rows)
        assert len(csv.splitlines()) == len(rows) + 1
        assert query_time < 5, "Report exceeded the API's PostgreSQL statement timeout budget"
        assert csv_time < 2, "CSV serialization exceeded the local load-test budget"
        print(f"{employees:>3} employees | {len(rows):>5} timecards | query {query_time:.3f}s | CSV {csv_time:.3f}s")
