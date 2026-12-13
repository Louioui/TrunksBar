#!/usr/bin/env bash
set -euo pipefail

# Bash otherwise resumes reading this file after a long-running fixture. An edit
# elsewhere can shift that live file offset even though the fixture's application
# copy is frozen. Execute an in-memory snapshot while keeping $0/arguments intact.
if [[ "${TRUNKS_CHECK_FROZEN:-}" != 1 ]]; then
    trunks_check_source="$(cat "$0")"
    export TRUNKS_CHECK_FROZEN=1
    exec bash -c "$trunks_check_source" "$0" "$@"
fi

repo_dir="$(cd "$(dirname "$0")/.." && pwd)"
scratch="$(mktemp -d /tmp/trunks-pg-check.XXXXXX)"
cleanup() {
    if [[ -f "$scratch/db/postmaster.pid" ]]; then
        pg_ctl -D "$scratch/db" -m fast stop >/dev/null
    fi
}
trap cleanup EXIT
initdb -D "$scratch/db" -A trust >/dev/null
pg_ctl -D "$scratch/db" -o "-h '' -k $scratch" -l "$scratch/postgres.log" start >/dev/null

cd "$repo_dir"
PGOPTIONS='-c client_min_messages=warning' psql -Xq -h "$scratch" -d postgres -v ON_ERROR_STOP=1 <<'SQL'
create role anon;
create role authenticated;
create schema auth;
create table auth.users(id uuid primary key);
create table auth.sessions(id uuid primary key, user_id uuid not null references auth.users(id) on delete cascade);
create function auth.uid() returns uuid language sql stable
    as $$ select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
grant usage on schema auth to authenticated;
\i supabase/staff-foundation.sql
\i supabase/staff-foundation.sql
\i supabase/staff-coverage-lock-order.sql
\i supabase/staff-coverage-lock-order.sql
\i supabase/staff-correction-lock-order.sql
\i supabase/staff-correction-lock-order.sql
\i supabase/migrations/20261210053415_coverage_owner_notification_locks.sql
\i supabase/migrations/20261210053415_coverage_owner_notification_locks.sql
\i supabase/staff-demo-badge-sessions.sql
\i supabase/staff-demo-badge-sessions.sql
\i supabase/staff-employee-setup.sql
\i supabase/staff-employee-setup.sql
\i supabase/staff-backend-role.sql
\i supabase/migrations/20261210082141_trunks_staff_live_nfc.sql
\i supabase/migrations/20261210082141_trunks_staff_live_nfc.sql
\i supabase/staff-extension-schema.sql
\i supabase/staff-owner-sessions.sql
\i supabase/staff-owner-sessions.sql
\i supabase/staff-owner-pin.sql
\i supabase/staff-owner-pin.sql
\i supabase/staff-timecard-breaks.sql
\i supabase/staff-timecard-breaks.sql
create role trunks_staff_test_login login;
grant trunks_staff_backend to trunks_staff_test_login;

do $$
begin
    if not exists (
        select 1 from pg_extension e join pg_namespace n on n.oid = e.extnamespace
        where e.extname = 'btree_gist' and n.nspname = 'extensions'
    ) then raise exception 'Staff scheduling extension is outside extensions'; end if;
    if exists (
        select 1 from pg_tables where schemaname = 'trunks_staff' and not rowsecurity
    ) then raise exception 'Staff table without row-level security'; end if;
    if has_schema_privilege('anon', 'trunks_staff', 'usage') then
        raise exception 'Anonymous staff schema access';
    end if;
    if has_table_privilege('authenticated', 'trunks_staff.employee_pin_credentials', 'select')
       or has_table_privilege('authenticated', 'trunks_staff.employee_sessions', 'select')
       or has_table_privilege('authenticated', 'trunks_staff.owner_sessions', 'select')
       or has_table_privilege('authenticated', 'trunks_staff.owner_pin_credentials', 'select')
       or has_table_privilege('authenticated', 'trunks_staff.audit_events', 'update') then
        raise exception 'Unexpected staff grant';
    end if;
    if has_table_privilege('trunks_staff_backend', 'trunks_staff.audit_events', 'update')
       or has_table_privilege('trunks_staff_backend', 'trunks_staff.audit_events', 'delete')
       or not has_table_privilege('trunks_staff_backend', 'trunks_staff.audit_events', 'insert') then
        raise exception 'Backend audit grants must be append-only';
    end if;
    if has_column_privilege('trunks_staff_backend', 'trunks_staff.owner_pin_credentials', 'pin_hash', 'update')
       or has_column_privilege('trunks_staff_backend', 'trunks_staff.owner_pin_credentials', 'pin_version', 'update')
       or not has_column_privilege('trunks_staff_backend', 'trunks_staff.owner_pin_credentials', 'attempts', 'update') then
        raise exception 'Unexpected PIN credential write permissions';
    end if;
end $$;

insert into auth.users values
    ('00000000-0000-0000-0000-000000000001'),
    ('00000000-0000-0000-0000-000000000002');
insert into trunks_staff.organizations (id, name) values
    ('00000000-0000-0000-0000-000000000011','Demo Trunks'),
    ('00000000-0000-0000-0000-000000000012','Another demo organization');
insert into trunks_staff.owner_users (id, organization_id, display_name) values
    ('00000000-0000-0000-0000-000000000001','00000000-0000-0000-0000-000000000011','Demo owner');
insert into trunks_staff.employees (organization_id,employee_code,full_name,role,auth_user_id) values
    ('00000000-0000-0000-0000-000000000011','SELF','Demo employee','Security','00000000-0000-0000-0000-000000000002'),
    ('00000000-0000-0000-0000-000000000011','PEER','Demo coworker','Security',null),
    ('00000000-0000-0000-0000-000000000012','OTHER','Other organization employee','Security',null);
insert into trunks_staff.schedules (organization_id,employee_id,role,starts_at,ends_at)
    select organization_id,id,role,now(),now()+interval '1 hour' from trunks_staff.employees;

set role authenticated;
set request.jwt.claim.sub = '00000000-0000-0000-0000-000000000001';
do $$
begin
    if (select array_agg(employee_code order by employee_code) from trunks_staff.employees)
           is distinct from array['PEER','SELF']
       or (select count(*) from trunks_staff.schedules) <> 2 then
        raise exception 'Owner organization isolation failed';
    end if;
end $$;

set request.jwt.claim.sub = '00000000-0000-0000-0000-000000000002';
do $$
begin
    if (select array_agg(employee_code) from trunks_staff.employees) is distinct from array['SELF']
       or (select count(*) from trunks_staff.schedules) <> 1 then
        raise exception 'Employee row isolation failed';
    end if;
end $$;
reset role;

do $$
declare
    original trunks_staff.employees%rowtype;
    replacement uuid;
    shift_id uuid;
    declined_id uuid := gen_random_uuid();
    accepted_id uuid := gen_random_uuid();
    owner_id uuid := '00000000-0000-0000-0000-000000000001';
begin
    select * into strict original from trunks_staff.employees where employee_code = 'SELF';
    select id into strict replacement from trunks_staff.employees where employee_code = 'PEER';
    insert into trunks_staff.schedules (organization_id, employee_id, role, starts_at, ends_at)
    values (original.organization_id, original.id, original.role,
            now() + interval '2 hours', now() + interval '4 hours')
    returning id into shift_id;
    perform trunks_staff.offer_coverage(original.id, shift_id, 'PEER', declined_id);
    perform trunks_staff.offer_coverage(original.id, shift_id, 'PEER', declined_id);
    if trunks_staff.respond_to_coverage(replacement, declined_id, false) <> 'Declined' then
        raise exception 'Decline failed';
    end if;
    perform trunks_staff.offer_coverage(original.id, shift_id, 'PEER', accepted_id);
    if trunks_staff.respond_to_coverage(replacement, accepted_id, true) <> 'Accepted'
       or (select employee_id from trunks_staff.schedules where id = shift_id) <> original.id then
        raise exception 'Acceptance changed the official schedule prematurely';
    end if;
    if trunks_staff.decide_coverage(owner_id, accepted_id, true) <> 'Approved' then
        raise exception 'Approval failed';
    end if;
    if (select employee_id from trunks_staff.schedules where id = shift_id) <> replacement then
        raise exception 'Approval failed to transfer the shift';
    end if;
    if (select count(*) from trunks_staff.audit_events where entity_type = 'coverage_request') <> 5
       or (select count(*) from trunks_staff.notifications where related_coverage_request_id
           in (declined_id, accepted_id)) <> 8 then
        raise exception 'Coverage workflow did not preserve audit and notification counts';
    end if;
end $$;
do $$
declare
    owner_id uuid := '00000000-0000-0000-0000-000000000001';
    worker trunks_staff.employees%rowtype;
    card uuid;
    initial_in timestamptz := now() - interval '5 hours';
    adjusted_in timestamptz := now() - interval '4 hours';
    adjusted_out timestamptz := now() - interval '1 hour';
begin
    select * into strict worker from trunks_staff.employees where employee_code = 'SELF';
    insert into trunks_staff.timecards (organization_id,employee_id,shift_role,clock_in_at,source)
    values (worker.organization_id,worker.id,worker.role,initial_in,'PIN') returning id into card;
    perform trunks_staff.correct_timecard(owner_id,card,initial_in,null,adjusted_in,adjusted_out,'Demo missed punch');
    perform trunks_staff.correct_timecard(owner_id,card,initial_in,null,adjusted_in,adjusted_out,'Demo missed punch');
    if not exists (select 1 from trunks_staff.timecards where id = card and clock_out_at = adjusted_out)
       or (select count(*) from trunks_staff.audit_events where entity_id = card
           and action = 'timecard_corrected' and (metadata->>'previous_in')::timestamptz = initial_in) <> 1
       or (select count(*) from trunks_staff.notifications where employee_id = worker.id
           and type = 'timecard_corrected') <> 1 then
        raise exception 'Timecard correction or original punch preservation failed';
    end if;
end $$;
do $$
declare
    owner_id uuid := '00000000-0000-0000-0000-000000000001';
    shift_id uuid;
    prior_version integer;
begin
    select id, version into strict shift_id, prior_version from trunks_staff.schedules
        where starts_at > now();
    perform trunks_staff.change_shift(owner_id,shift_id,prior_version,false,
        now()+interval '3 hours',now()+interval '5 hours');
    begin
        perform trunks_staff.change_shift(owner_id,shift_id,prior_version,true);
        raise exception using errcode = 'XX000', message = 'Stale schedule cancellation accepted';
    exception when raise_exception then null;
    end;
    perform trunks_staff.change_shift(owner_id,shift_id,prior_version+1,true);
    if not exists (select 1 from trunks_staff.schedules where id = shift_id
                   and status = 'cancelled' and version = prior_version+2)
       or (select count(*) from trunks_staff.notifications where related_schedule_id = shift_id
           and type in ('schedule_changed','schedule_cancelled')) <> 2 then
        raise exception 'Schedule change notification workflow failed';
    end if;
end $$;
SQL
echo "Staff schema replay, row isolation, coverage, corrections, and schedule changes passed."

if [[ "${1:-}" == "--live-nfc" ]]; then
    TRUNKS_CHECK_SOCKET="$scratch" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, "tests")
from staff_live_nfc_fixture import check_live_nfc

check_live_nfc(f"host={os.environ['TRUNKS_CHECK_SOCKET']} dbname=postgres")
PY
fi

if [[ "${1:-}" == "--restore-check" ]]; then
    TRUNKS_CHECK_SOCKET="$scratch" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, "tests")
from staff_restore_fixture import check_staff_restore

check_staff_restore(os.environ["TRUNKS_CHECK_SOCKET"])
PY
fi

if [[ "${1:-}" == "--demo-sign-ins" ]]; then
    TRUNKS_CHECK_SOCKET="$scratch" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, "tests")
from staff_demo_fixture import check_demo_sign_ins, check_owner_pin, check_owner_sessions

dsn = f"host={os.environ['TRUNKS_CHECK_SOCKET']} dbname=postgres"
check_demo_sign_ins(dsn)
print("Demo PIN, NFC card, NFC keyfob, and QR sessions passed for all three roles.")
check_owner_sessions(dsn)
print("Private owner session issuance, expiry, sign-out, and Supabase session revocation passed.")
check_owner_pin(dsn)
print("Owner PIN-only sign-in, shared quota, reset, and stale-session exclusion passed.")
PY
fi

if [[ "${1:-}" == "--report-load" ]]; then
    TRUNKS_CHECK_SOCKET="$scratch" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, "tests")
from staff_report_load_fixture import check_report_load

check_report_load(f"host={os.environ['TRUNKS_CHECK_SOCKET']} dbname=postgres")
PY
fi

if [[ "${1:-}" == "--punch-load" ]]; then
    TRUNKS_CHECK_SOCKET="$scratch" TRUNKS_CHECK_WORKERS="${2:-24}" TRUNKS_CHECK_ROUNDS="${3:-1}" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, "tests")
from staff_punch_load_fixture import check_punch_load

check_punch_load(f"host={os.environ['TRUNKS_CHECK_SOCKET']} dbname=postgres",
                 concurrency=int(os.environ["TRUNKS_CHECK_WORKERS"]),
                 rounds=int(os.environ["TRUNKS_CHECK_ROUNDS"]))
PY
fi

if [[ "${1:-}" == "--correction-race" ]]; then
    TRUNKS_CHECK_SOCKET="$scratch" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, "tests")
from staff_correction_race_fixture import check_correction_race

check_correction_race(f"host={os.environ['TRUNKS_CHECK_SOCKET']} dbname=postgres")
PY
fi

if [[ "${1:-}" == "--coverage-races" ]]; then
    TRUNKS_CHECK_SOCKET="$scratch" TRUNKS_RACE_REPETITIONS="${2:-100}" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, "tests")
from staff_coverage_race_fixture import check_coverage_races
check_coverage_races(f"host={os.environ['TRUNKS_CHECK_SOCKET']} dbname=postgres",
                     int(os.environ["TRUNKS_RACE_REPETITIONS"]))
PY
fi

if [[ "${1:-}" == "--hosted-branch" ]]; then
    TRUNKS_CHECK_SOCKET="$scratch" TRUNKS_BRANCH_PRIVATE_FOLDER="${2:?Supply the reviewed private branch configuration folder}" TRUNKS_BRANCH_CONTINUE_PROFILE="${3:-}" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, "tests")
from staff_hosted_branch_fixture import check_hosted_branch
check_hosted_branch(os.environ["TRUNKS_BRANCH_PRIVATE_FOLDER"], os.environ["TRUNKS_CHECK_SOCKET"],
                    continue_profile=os.environ["TRUNKS_BRANCH_CONTINUE_PROFILE"] or None)
PY
fi

if [[ "${1:-}" == "--soak" ]]; then
    TRUNKS_CHECK_SOCKET="$scratch" TRUNKS_SOAK_SECONDS="${2:-14400}" TRUNKS_SOAK_INTERVAL="${3:-30}" TRUNKS_SOAK_OWNER_REFRESH="${4:-1200}" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, "tests")
from staff_soak_fixture import check_staff_soak
check_staff_soak(os.environ["TRUNKS_CHECK_SOCKET"], seconds=int(os.environ["TRUNKS_SOAK_SECONDS"]),
                 interval=int(os.environ["TRUNKS_SOAK_INTERVAL"]),
                 owner_refresh_seconds=int(os.environ["TRUNKS_SOAK_OWNER_REFRESH"]))
PY
fi

if [[ "${1:-}" == "--reconcile-reports" ]]; then
    TRUNKS_CHECK_SOCKET="$scratch" TRUNKS_PDF_COUNT="${2:-100}" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, "tests")
from staff_report_reconciliation_fixture import check_report_reconciliation
check_report_reconciliation(os.environ["TRUNKS_CHECK_SOCKET"], int(os.environ["TRUNKS_PDF_COUNT"]))
PY
fi

if [[ "${1:-}" == "--export-crash-recovery" ]]; then
    TRUNKS_CHECK_SOCKET="$scratch" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, "tests")
from staff_export_recovery_fixture import check_export_crash_recovery
check_export_crash_recovery(os.environ["TRUNKS_CHECK_SOCKET"])
PY
fi

if [[ "${1:-}" == "--owner-conflicts" ]]; then
    TRUNKS_CHECK_SOCKET="$scratch" TRUNKS_CONFLICT_REPETITIONS="${2:-100}" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, "tests")
from staff_owner_conflict_fixture import check_owner_conflicts
check_owner_conflicts(f"host={os.environ['TRUNKS_CHECK_SOCKET']} dbname=postgres",
                      int(os.environ["TRUNKS_CONFLICT_REPETITIONS"]))
PY
fi

if [[ "${1:-}" == "--punch-races" ]]; then
    TRUNKS_CHECK_SOCKET="$scratch" TRUNKS_RACE_REPETITIONS="${2:-100}" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, "tests")
from staff_punch_race_fixture import check_punch_races
check_punch_races(f"host={os.environ['TRUNKS_CHECK_SOCKET']} dbname=postgres",
                  int(os.environ["TRUNKS_RACE_REPETITIONS"]))
PY
fi

if [[ "${1:-}" == "--workflow-properties" ]]; then
    TRUNKS_CHECK_SOCKET="$scratch" TRUNKS_WORKFLOW_COUNT="${2:-1000}" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, "tests")
from staff_workflow_properties_fixture import check_workflow_properties
check_workflow_properties(f"host={os.environ['TRUNKS_CHECK_SOCKET']} dbname=postgres",
                          int(os.environ["TRUNKS_WORKFLOW_COUNT"]))
PY
fi

if [[ "${1:-}" == "--planning-properties" ]]; then
    TRUNKS_CHECK_SOCKET="$scratch" TRUNKS_PLANNING_COUNT="${2:-1000}" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, "tests")
from staff_planning_properties_fixture import check_planning_properties
check_planning_properties(f"host={os.environ['TRUNKS_CHECK_SOCKET']} dbname=postgres",
                          int(os.environ["TRUNKS_PLANNING_COUNT"]))
PY
fi

if [[ "${1:-}" == "--export-ui" ]]; then
    psql -Xq -h "$scratch" -d postgres -v ON_ERROR_STOP=1 \
        -f supabase/migrations/20261210101346_owner_website_content.sql \
        -f supabase/migrations/20261210103824_group_inquiry_rate_limits.sql
    TRUNKS_CHECK_SOCKET="$scratch" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, "tests")
from staff_export_ui_fixture import check_export_ui
check_export_ui(f"host={os.environ['TRUNKS_CHECK_SOCKET']} dbname=postgres")
PY
fi

if [[ "${1:-}" == "--combined-recovery" ]]; then
    TRUNKS_CHECK_SOCKET="$scratch" TRUNKS_COMBINED_COUNT="${2:-100}" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, "tests")
from staff_combined_recovery_fixture import check_combined_recovery
check_combined_recovery(os.environ['TRUNKS_CHECK_SOCKET'],int(os.environ['TRUNKS_COMBINED_COUNT']))
PY
fi

if [[ "${1:-}" == "--restore-chaos" ]]; then
    TRUNKS_CHECK_SOCKET="$scratch" TRUNKS_RESTORE_RACES="${2:-100}" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, "tests")
from staff_restore_chaos_fixture import check_restore_chaos
check_restore_chaos(os.environ['TRUNKS_CHECK_SOCKET'],int(os.environ['TRUNKS_RESTORE_RACES']))
PY
fi

if [[ "${1:-}" == "--keyboard" ]]; then
    TRUNKS_CHECK_SOCKET="$scratch" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, "tests")
from staff_keyboard_fixture import check_keyboard
check_keyboard(f"host={os.environ['TRUNKS_CHECK_SOCKET']} dbname=postgres")
PY
fi

if [[ "${1:-}" == "--browser-failures" ]]; then
    TRUNKS_BROWSER_WIDTH="${2:-390}" TRUNKS_CHECK_SOCKET="$scratch" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, "tests")
from staff_browser_failure_fixture import check_browser_failures
check_browser_failures(f"host={os.environ['TRUNKS_CHECK_SOCKET']} dbname=postgres", int(os.environ['TRUNKS_BROWSER_WIDTH']))
PY
fi

if [[ "${1:-}" == "--authorization-matrix" ]]; then
    TRUNKS_CHECK_SOCKET="$scratch" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, 'tests')
from staff_authorization_matrix_fixture import check_authorization_matrix
check_authorization_matrix(f"host={os.environ['TRUNKS_CHECK_SOCKET']} dbname=postgres")
PY
fi

if [[ "${1:-}" == "--pdf-edges" ]]; then
    TRUNKS_CHECK_SOCKET="$scratch" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, 'tests')
from staff_pdf_edge_fixture import check_pdf_edges
check_pdf_edges(f"host={os.environ['TRUNKS_CHECK_SOCKET']} dbname=postgres")
PY
fi

if [[ "${1:-}" == "--owner-load" ]]; then
    TRUNKS_CHECK_SOCKET="$scratch" TRUNKS_OWNER_LOAD_ROUNDS="${2:-10}" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, 'tests')
from staff_owner_load_fixture import check_owner_load
check_owner_load(f"host={os.environ['TRUNKS_CHECK_SOCKET']} dbname=postgres",int(os.environ['TRUNKS_OWNER_LOAD_ROUNDS']))
PY
fi

if [[ "${1:-}" == "--coverage-states" ]]; then
    TRUNKS_CHECK_SOCKET="$scratch" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, 'tests')
from staff_coverage_state_fixture import check_coverage_states
check_coverage_states(f"host={os.environ['TRUNKS_CHECK_SOCKET']} dbname=postgres")
PY
fi

if [[ "${1:-}" == "--full-server" ]]; then
    TRUNKS_CHECK_SOCKET="$scratch" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, 'tests')
from staff_full_server_fixture import check_full_server
check_full_server(f"host={os.environ['TRUNKS_CHECK_SOCKET']} dbname=postgres")
PY
fi

if [[ "${1:-}" == "--coverage-browser" ]]; then
    TRUNKS_CHECK_SOCKET="$scratch" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, 'tests')
from staff_coverage_browser_fixture import check_coverage_browser
check_coverage_browser(f"host={os.environ['TRUNKS_CHECK_SOCKET']} dbname=postgres")
PY
fi

if [[ "${1:-}" == "--gunicorn-load" ]]; then
    TRUNKS_CHECK_SOCKET="$scratch" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, 'tests')
from staff_gunicorn_load_fixture import check_gunicorn_load
check_gunicorn_load(f"host={os.environ['TRUNKS_CHECK_SOCKET']} dbname=postgres")
PY
fi

if [[ "${1:-}" == "--report-precision" ]]; then
    TRUNKS_CHECK_SOCKET="$scratch" "${TRUNKS_CHECK_PYTHON:-python3}" - <<'PY'
import os
import sys
sys.path.insert(0, 'tests')
from staff_report_precision_fixture import check_report_precision
check_report_precision(f"host={os.environ['TRUNKS_CHECK_SOCKET']} dbname=postgres")
PY
fi
