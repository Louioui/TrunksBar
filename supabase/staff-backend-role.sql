-- Grant a dedicated server account membership in this role after applying the schema.
begin;
do $$
begin
    if not exists (select 1 from pg_roles where rolname = 'trunks_staff_backend') then
        create role trunks_staff_backend nologin nosuperuser nocreatedb nocreaterole nobypassrls;
    end if;
end $$;

grant usage on schema trunks_staff to trunks_staff_backend;
grant select on all tables in schema trunks_staff to trunks_staff_backend;
grant insert on trunks_staff.employees, trunks_staff.employee_pin_credentials,
    trunks_staff.employee_credentials,
    trunks_staff.employee_sessions, trunks_staff.pin_attempt_windows, trunks_staff.timecards,
    trunks_staff.tip_reports, trunks_staff.schedules, trunks_staff.coverage_requests,
    trunks_staff.notifications, trunks_staff.audit_events to trunks_staff_backend;
grant update on trunks_staff.employees, trunks_staff.employee_pin_credentials,
    trunks_staff.employee_sessions, trunks_staff.pin_attempt_windows, trunks_staff.timecards,
    trunks_staff.schedules, trunks_staff.coverage_requests, trunks_staff.notifications
    to trunks_staff_backend;
-- Only the two role-specific POS amount columns are editable by the owner.
grant update (pos_tips, barback_earnings) on trunks_staff.tip_reports to trunks_staff_backend;
grant delete on trunks_staff.employee_sessions to trunks_staff_backend;
-- PostgreSQL row locks need an UPDATE grant on at least one column.
grant update (id) on trunks_staff.owner_users, trunks_staff.employee_credentials
    to trunks_staff_backend;
grant update (disabled_at) on trunks_staff.employee_credentials to trunks_staff_backend;
grant execute on all functions in schema trunks_staff to trunks_staff_backend;

do $$
declare staff_table text;
begin
    for staff_table in select tablename from pg_tables where schemaname = 'trunks_staff' loop
        execute format('drop policy if exists backend_access on trunks_staff.%I', staff_table);
        execute format(
            'create policy backend_access on trunks_staff.%I to trunks_staff_backend using (true) with check (true)',
            staff_table
        );
    end loop;
end $$;
commit;
