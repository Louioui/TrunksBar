-- Initial schema draft for an isolated Supabase database.
begin;

create schema if not exists trunks_staff;
revoke all on schema trunks_staff from public, anon, authenticated;

create table if not exists trunks_staff.organizations (
    id uuid primary key default gen_random_uuid(),
    name text not null,
    timezone text not null default 'America/Los_Angeles',
    created_at timestamptz not null default now()
);

create table if not exists trunks_staff.owner_users (
    id uuid primary key references auth.users(id),
    organization_id uuid not null references trunks_staff.organizations(id),
    display_name text not null,
    active boolean not null default true,
    created_at timestamptz not null default now(),
    unique (organization_id,id)
);

create table if not exists trunks_staff.employees (
    id uuid primary key default gen_random_uuid(),
    organization_id uuid not null references trunks_staff.organizations(id),
    employee_code text not null,
    auth_user_id uuid unique references auth.users(id),
    full_name text not null check (btrim(full_name) <> ''),
    email text,
    phone text,
    role text not null check (role in ('Bartender', 'Barback', 'Security', 'DJ', 'Manager')),
    active boolean not null default true,
    hire_date date,
    created_at timestamptz not null default now(),
    unique (organization_id, employee_code),
    unique (organization_id, id)
);

create table if not exists trunks_staff.employee_pin_credentials (
    employee_id uuid primary key references trunks_staff.employees(id),
    pin_hash text,
    pin_lookup bytea unique check (octet_length(pin_lookup) = 32),
    setup_code_hash text,
    locked_until timestamptz,
    failed_attempt_count integer not null default 0 check (failed_attempt_count >= 0)
);

create table if not exists trunks_staff.employee_credentials (
    id uuid primary key default gen_random_uuid(),
    employee_id uuid not null references trunks_staff.employees(id),
    credential_type text not null check (credential_type in (
        'NFC_CARD', 'NFC_KEYFOB', 'QR_BADGE',
        'SIMULATED_NFC_CARD', 'SIMULATED_NFC_KEYFOB', 'SIMULATED_QR_BADGE'
    )),
    credential_token_hash text not null unique,
    issued_at timestamptz not null default now(),
    disabled_at timestamptz
);

alter table trunks_staff.organizations enable row level security;
alter table trunks_staff.owner_users enable row level security;
alter table trunks_staff.employees enable row level security;
alter table trunks_staff.employee_pin_credentials enable row level security;
alter table trunks_staff.employee_credentials enable row level security;

create extension if not exists btree_gist;

create table if not exists trunks_staff.schedules (
    id uuid primary key default gen_random_uuid(),
    organization_id uuid not null,
    employee_id uuid not null,
    role text not null check (role in ('Bartender','Barback','Security','DJ','Manager')),
    starts_at timestamptz not null,
    ends_at timestamptz not null,
    status text not null default 'scheduled' check (status in ('scheduled','cancelled','completed')),
    version integer not null default 1 check (version > 0),
    foreign key (organization_id, employee_id) references trunks_staff.employees(organization_id, id),
    unique (organization_id, id),
    check (ends_at > starts_at),
    exclude using gist (employee_id with =, tstzrange(starts_at, ends_at, '[)') with &&)
        where (status = 'scheduled')
);

create table if not exists trunks_staff.timecards (
    id uuid primary key default gen_random_uuid(),
    organization_id uuid not null,
    employee_id uuid not null,
    schedule_id uuid,
    scheduled_start_at timestamptz,
    scheduled_end_at timestamptz,
    shift_role text not null check (shift_role in ('Bartender','Barback','Security','DJ','Manager')),
    clock_in_at timestamptz not null,
    clock_out_at timestamptz,
    source text not null check (source in (
        'PIN','SIMULATED_NFC_CARD','SIMULATED_NFC_KEYFOB','SIMULATED_QR_BADGE',
        'NFC_CARD','NFC_KEYFOB','QR_BADGE','OWNER_CORRECTION','IMPORTED'
    )),
    foreign key (organization_id, employee_id) references trunks_staff.employees(organization_id, id),
    foreign key (organization_id, schedule_id) references trunks_staff.schedules(organization_id, id),
    unique (organization_id, employee_id, id),
    check (clock_out_at >= clock_in_at)
);

create unique index if not exists one_open_timecard_per_employee
    on trunks_staff.timecards(employee_id) where clock_out_at is null;

create table if not exists trunks_staff.tip_reports (
    id uuid primary key default gen_random_uuid(),
    organization_id uuid not null,
    employee_id uuid not null,
    timecard_id uuid not null unique,
    report_date date not null,
    pos_tips numeric(10,2) not null check (pos_tips between 0 and 99999999.99),
    cash_tips numeric(10,2) not null check (cash_tips between 0 and 99999999.99),
    barback_earnings numeric(10,2) check (barback_earnings between 0 and 99999999.99),
    total_reported numeric(11,2) generated always as (coalesce(barback_earnings, pos_tips + cash_tips)) stored,
    submitted_at timestamptz not null default now(),
    foreign key (organization_id, employee_id, timecard_id)
        references trunks_staff.timecards(organization_id, employee_id, id)
);

alter table trunks_staff.schedules enable row level security;
alter table trunks_staff.timecards enable row level security;
alter table trunks_staff.tip_reports enable row level security;

create table if not exists trunks_staff.coverage_requests (
    id uuid primary key default gen_random_uuid(),
    organization_id uuid not null,
    schedule_id uuid not null,
    offered_by_employee_id uuid not null,
    offered_to_employee_id uuid not null,
    status text not null default 'Offered'
        check (status in ('Offered','Accepted','Declined','Approved','Denied','Cancelled')),
    offered_at timestamptz not null default now(),
    responded_at timestamptz,
    decided_at timestamptz,
    decided_by uuid,
    response_note text,
    unique (organization_id,id),
    check (offered_by_employee_id <> offered_to_employee_id),
    foreign key (organization_id,decided_by) references trunks_staff.owner_users(organization_id,id),
    foreign key (organization_id,schedule_id) references trunks_staff.schedules(organization_id,id),
    foreign key (organization_id,offered_by_employee_id) references trunks_staff.employees(organization_id,id),
    foreign key (organization_id,offered_to_employee_id) references trunks_staff.employees(organization_id,id)
);

create unique index if not exists one_pending_coverage_per_schedule
    on trunks_staff.coverage_requests(schedule_id) where status in ('Offered','Accepted');

create table if not exists trunks_staff.notifications (
    id uuid primary key default gen_random_uuid(),
    organization_id uuid not null references trunks_staff.organizations(id),
    employee_id uuid,
    recipient_owner_id uuid,
    type text not null,
    title text not null,
    message text not null,
    is_recent_update boolean not null default false,
    related_schedule_id uuid,
    related_coverage_request_id uuid,
    read_at timestamptz,
    dismissed_at timestamptz,
    created_at timestamptz not null default now(),
    check (num_nonnulls(employee_id,recipient_owner_id) = 1),
    foreign key (organization_id,recipient_owner_id) references trunks_staff.owner_users(organization_id,id),
    foreign key (organization_id,employee_id) references trunks_staff.employees(organization_id,id),
    foreign key (organization_id,related_schedule_id) references trunks_staff.schedules(organization_id,id),
    foreign key (organization_id,related_coverage_request_id) references trunks_staff.coverage_requests(organization_id,id)
);

create table if not exists trunks_staff.audit_events (
    id uuid primary key default gen_random_uuid(),
    organization_id uuid not null references trunks_staff.organizations(id),
    actor_type text not null check (actor_type in ('owner','employee','system')),
    actor_owner_id uuid,
    actor_employee_id uuid,
    action text not null,
    entity_type text not null,
    entity_id uuid,
    metadata jsonb not null default '{}' check (jsonb_typeof(metadata) = 'object'),
    created_at timestamptz not null default now(),
    foreign key (organization_id,actor_owner_id) references trunks_staff.owner_users(organization_id,id),
    foreign key (organization_id,actor_employee_id) references trunks_staff.employees(organization_id,id),
    check (
        (actor_type = 'owner' and actor_owner_id is not null and actor_employee_id is null)
        or (actor_type = 'employee' and actor_owner_id is null and actor_employee_id is not null)
        or (actor_type = 'system' and num_nonnulls(actor_owner_id,actor_employee_id) = 0)
    )
);

create table if not exists trunks_staff.reader_devices (
    id uuid primary key default gen_random_uuid(),
    organization_id uuid not null references trunks_staff.organizations(id),
    device_name text not null,
    device_type text not null,
    location text not null,
    active boolean not null default true,
    last_seen_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

alter table trunks_staff.coverage_requests enable row level security;
alter table trunks_staff.notifications enable row level security;
alter table trunks_staff.audit_events enable row level security;
alter table trunks_staff.reader_devices enable row level security;

grant usage on schema trunks_staff to authenticated;
grant select on trunks_staff.owner_users, trunks_staff.employees,
    trunks_staff.organizations, trunks_staff.schedules, trunks_staff.timecards,
    trunks_staff.tip_reports, trunks_staff.coverage_requests,
    trunks_staff.notifications, trunks_staff.audit_events,
    trunks_staff.reader_devices to authenticated;

drop policy if exists own_owner_membership on trunks_staff.owner_users;
create policy own_owner_membership on trunks_staff.owner_users
    for select to authenticated using (active and id = (select auth.uid()));

drop policy if exists visible_employees on trunks_staff.employees;
create policy visible_employees on trunks_staff.employees
    for select to authenticated using (
        (active and auth_user_id = (select auth.uid()))
        or organization_id in (select organization_id from trunks_staff.owner_users)
    );

do $policies$
declare
    staff_table text;
begin
    foreach staff_table in array array['schedules','timecards','tip_reports'] loop
        execute format('drop policy if exists staff_records_read on trunks_staff.%I', staff_table);
        execute format(
            'create policy staff_records_read on trunks_staff.%I for select to authenticated
             using (organization_id in (select organization_id from trunks_staff.owner_users)
                    or employee_id in (select id from trunks_staff.employees
                                       where active and auth_user_id = (select auth.uid())))',
            staff_table
        );
    end loop;

    foreach staff_table in array array['audit_events','reader_devices'] loop
        execute format('drop policy if exists organization_owner_read on trunks_staff.%I', staff_table);
        execute format(
            'create policy organization_owner_read on trunks_staff.%I for select to authenticated
             using (organization_id in (select organization_id from trunks_staff.owner_users))',
            staff_table
        );
    end loop;
end
$policies$;

drop policy if exists organization_owner_read on trunks_staff.organizations;
create policy organization_owner_read on trunks_staff.organizations
    for select to authenticated using (id in (select organization_id from trunks_staff.owner_users));

drop policy if exists coverage_participant_read on trunks_staff.coverage_requests;
create policy coverage_participant_read on trunks_staff.coverage_requests
    for select to authenticated using (
        organization_id in (select organization_id from trunks_staff.owner_users)
        or exists (select 1 from trunks_staff.employees
                   where active and auth_user_id = (select auth.uid())
                     and id in (offered_by_employee_id, offered_to_employee_id))
    );

drop policy if exists notification_recipient_read on trunks_staff.notifications;
create policy notification_recipient_read on trunks_staff.notifications
    for select to authenticated using (
        recipient_owner_id in (select id from trunks_staff.owner_users)
        or employee_id in (select id from trunks_staff.employees
                           where active and auth_user_id = (select auth.uid()))
    );

-- Invoke only from the staff backend after resolving the employee session.
create or replace function trunks_staff.clock_in(
    staff_id uuid, sign_in_source text, eligible_schedule_id uuid default null
) returns uuid
language plpgsql security invoker set search_path = ''
as $body$
declare
    employee trunks_staff.employees%rowtype;
    assignment trunks_staff.schedules%rowtype;
    punch_id uuid;
begin
    select * into strict employee from trunks_staff.employees
        where id = staff_id for update;
    if not employee.active then
        raise exception using errcode = 'P0001', message = 'inactive_employee';
    end if;
    select id into punch_id from trunks_staff.timecards
        where employee_id = staff_id and clock_out_at is null;
    if found then
        return punch_id;
    end if;
    select * into assignment from trunks_staff.schedules
    where employee_id = staff_id and status = 'scheduled' and (
        (eligible_schedule_id is not null and id = eligible_schedule_id)
        or (eligible_schedule_id is null and role = employee.role and (
            (starts_at <= statement_timestamp() and ends_at > statement_timestamp())
            or (starts_at at time zone 'America/Los_Angeles')::date =
               (statement_timestamp() at time zone 'America/Los_Angeles')::date
        ))
    )
    order by (starts_at <= statement_timestamp() and ends_at > statement_timestamp()) desc,
        abs(extract(epoch from starts_at - statement_timestamp())), id
    limit 1 for share;
    if eligible_schedule_id is not null and assignment.id is null then
        raise exception using errcode = 'P0001', message = 'invalid_schedule';
    end if;
    if sign_in_source is null or sign_in_source not in (
        'PIN','NFC_CARD','NFC_KEYFOB','QR_BADGE',
        'SIMULATED_NFC_CARD','SIMULATED_NFC_KEYFOB','SIMULATED_QR_BADGE'
    ) then
        raise exception using errcode = '22023', message = 'invalid_sign_in_source';
    end if;
    insert into trunks_staff.timecards (
        organization_id, employee_id, schedule_id, scheduled_start_at, scheduled_end_at,
        shift_role, clock_in_at, source
    ) values (
        employee.organization_id, staff_id, assignment.id, assignment.starts_at, assignment.ends_at,
        coalesce(assignment.role, employee.role),
        statement_timestamp(), sign_in_source
    ) returning id into punch_id;
    insert into trunks_staff.audit_events (
        organization_id, actor_type, actor_employee_id, action, entity_type, entity_id
    ) values (
        employee.organization_id, 'employee', staff_id, 'clock_in', 'timecard', punch_id
    );
    return punch_id;
end
$body$;

revoke execute on function trunks_staff.clock_in(uuid,text,uuid) from public, anon, authenticated;

create or replace function trunks_staff.clock_out(
    staff_id uuid, requested_timecard_id uuid, reported_pos numeric default null,
    reported_cash numeric default null, reported_earnings numeric default null
) returns uuid
language plpgsql security invoker set search_path = ''
as $body$
declare
    punch trunks_staff.timecards%rowtype;
    earnings_id uuid;
begin
    perform 1 from trunks_staff.employees where id = staff_id and active for update;
    if not found then
        raise exception using errcode = 'P0001', message = 'inactive_employee';
    end if;
    select * into strict punch from trunks_staff.timecards
        where id = requested_timecard_id and employee_id = staff_id for update;
    if punch.clock_out_at is not null and (
        punch.shift_role not in ('Bartender','Barback') or exists (
            select 1 from trunks_staff.tip_reports where timecard_id = punch.id
        )
    ) then
        return punch.id;
    end if;
    if punch.shift_role in ('Bartender','Barback') then
        if punch.shift_role = 'Barback' then
            if reported_pos is not null or reported_cash is not null or reported_earnings is null
               or reported_earnings not between 0 and 99999999.99
               or reported_earnings <> round(reported_earnings, 2) then
                raise exception using errcode = '22023', message = 'invalid_tip_amount';
            end if;
            reported_pos := 0;
            reported_cash := 0;
        elsif reported_earnings is not null then
            raise exception using errcode = '22023', message = 'invalid_tip_amount';
        end if;
        if reported_pos is null or reported_cash is null
           or reported_pos not between 0 and 99999999.99
           or reported_cash not between 0 and 99999999.99
           or reported_pos <> round(reported_pos, 2)
           or reported_cash <> round(reported_cash, 2) then
            raise exception using errcode = '22023', message = 'invalid_tip_amount';
        end if;
        insert into trunks_staff.tip_reports (
            organization_id, employee_id, timecard_id, report_date, pos_tips, cash_tips, barback_earnings
        ) values (
            punch.organization_id, staff_id, punch.id,
            (punch.clock_in_at at time zone 'America/Los_Angeles')::date, reported_pos, reported_cash, reported_earnings
        ) returning id into earnings_id;
        insert into trunks_staff.audit_events (
            organization_id, actor_type, actor_employee_id, action, entity_type, entity_id
        ) values (punch.organization_id, 'employee', staff_id, 'submit_tips', 'tip_report', earnings_id);
        insert into trunks_staff.notifications (
            organization_id, recipient_owner_id, type, title, message, is_recent_update
        )
        select organization_id, id, 'earnings_submitted', 'Shift earnings reported',
               'Open timecards to review the submitted amounts.', true
        from trunks_staff.owner_users where organization_id = punch.organization_id and active;
    elsif reported_pos is not null or reported_cash is not null or reported_earnings is not null then
        raise exception using errcode = '22023', message = 'tips_not_allowed';
    end if;
    -- When an owner has already recorded the end time, only the employee's report is new.
    if punch.clock_out_at is null then
        update trunks_staff.timecards set clock_out_at = clock_timestamp() where id = punch.id;
        insert into trunks_staff.audit_events (
            organization_id, actor_type, actor_employee_id, action, entity_type, entity_id
        ) values (punch.organization_id, 'employee', staff_id, 'clock_out', 'timecard', punch.id);
    end if;
    return punch.id;
end
$body$;

revoke execute on function trunks_staff.clock_out(uuid,uuid,numeric,numeric,numeric)
    from public, anon, authenticated;

create or replace function trunks_staff.clear_owner_updates(owner_id uuid)
returns integer
language plpgsql security invoker set search_path = ''
as $body$
declare
    owner_org uuid;
    dismissed_count integer;
begin
    select organization_id into strict owner_org from trunks_staff.owner_users
        where id = owner_id and active for no key update;

    update trunks_staff.notifications
       set dismissed_at = statement_timestamp()
     where organization_id = owner_org
       and recipient_owner_id = owner_id
       and is_recent_update
       and dismissed_at is null;
    get diagnostics dismissed_count = row_count;

    if dismissed_count > 0 then
        insert into trunks_staff.audit_events (
            organization_id, actor_type, actor_owner_id, action, entity_type, metadata
        ) values (
            owner_org, 'owner', owner_id, 'clear_updates', 'notification',
            jsonb_build_object('dismissed_count', dismissed_count)
        );
    end if;
    return dismissed_count;
end
$body$;

revoke execute on function trunks_staff.clear_owner_updates(uuid)
    from public, anon, authenticated;

create or replace function trunks_staff.assign_shift(
    owner_id uuid, staff_id uuid, shift_id uuid, shift_role text,
    shift_start timestamptz, shift_end timestamptz
) returns uuid
language plpgsql security invoker set search_path = ''
as $body$
declare
    owner_org uuid;
    existing trunks_staff.schedules%rowtype;
begin
    select organization_id into strict owner_org from trunks_staff.owner_users
        where id = owner_id and active for no key update;
    perform 1 from trunks_staff.employees
        where id = staff_id and organization_id = owner_org and active for update;
    if not found then
        raise exception using errcode = 'P0001', message = 'employee_unavailable';
    end if;

    select * into existing from trunks_staff.schedules where id = shift_id;
    if found then
        if (existing.organization_id, existing.employee_id, existing.role,
            existing.starts_at, existing.ends_at) is distinct from
           (owner_org, staff_id, shift_role, shift_start, shift_end) then
            raise exception using errcode = '22023', message = 'shift_request_mismatch';
        end if;
        return shift_id;
    end if;

    insert into trunks_staff.schedules (id, organization_id, employee_id, role, starts_at, ends_at)
        values (shift_id, owner_org, staff_id, shift_role, shift_start, shift_end);
    insert into trunks_staff.notifications (
        organization_id, employee_id, type, title, message, related_schedule_id
    ) values (
        owner_org, staff_id, 'schedule_created', 'New shift scheduled',
        'Open your schedule to see the shift details.', shift_id
    );
    insert into trunks_staff.audit_events (
        organization_id, actor_type, actor_owner_id, action, entity_type, entity_id
    ) values (owner_org, 'owner', owner_id, 'schedule_created', 'schedule', shift_id);
    return shift_id;
end
$body$;

revoke execute on function trunks_staff.assign_shift(uuid,uuid,uuid,text,timestamptz,timestamptz)
    from public, anon, authenticated;

create table if not exists trunks_staff.employee_sessions (
    token_hash bytea primary key check (octet_length(token_hash) = 32),
    employee_id uuid not null references trunks_staff.employees(id),
    clock_in_receipt uuid references trunks_staff.timecards(id),
    sign_in_source text not null check (sign_in_source in (
        'PIN','SIMULATED_NFC_CARD','SIMULATED_NFC_KEYFOB','SIMULATED_QR_BADGE',
        'NFC_CARD','NFC_KEYFOB','QR_BADGE'
    )),
    created_at timestamptz not null default now(),
    expires_at timestamptz not null,
    check (expires_at > created_at)
);
create index if not exists employee_sessions_by_employee
    on trunks_staff.employee_sessions(employee_id);
alter table trunks_staff.employee_sessions enable row level security;
revoke all on trunks_staff.employee_sessions from public, anon, authenticated;

create table if not exists trunks_staff.pin_attempt_windows (
    client_key bytea primary key check (octet_length(client_key) = 32),
    window_started timestamptz not null,
    attempts integer not null check (attempts between 1 and 9)
);
alter table trunks_staff.pin_attempt_windows enable row level security;
revoke all on trunks_staff.pin_attempt_windows from public, anon, authenticated;

create or replace function trunks_staff.decide_coverage(
    owner_id uuid, request_id uuid, approve boolean
) returns text
language plpgsql security invoker set search_path = ''
as $body$
declare
    owner_org uuid;
    offer trunks_staff.coverage_requests%rowtype;
    assignment trunks_staff.schedules%rowtype;
    decision text := case when approve then 'Approved' else 'Denied' end;
begin
    if approve is null then
        raise exception using errcode = '22023', message = 'decision_required';
    end if;
    select organization_id into strict owner_org from trunks_staff.owner_users
        where id = owner_id and active for no key update;
    -- Scheduling edits lock the schedule before its coverage rows. Decisions
    -- must follow the same order, including denials and idempotent replays.
    perform 1 from trunks_staff.schedules
        where id = (select schedule_id from trunks_staff.coverage_requests
                    where id = request_id and organization_id = owner_org)
          and organization_id = owner_org for update;
    select * into strict offer from trunks_staff.coverage_requests
        where id = request_id and organization_id = owner_org for update;
    if offer.status = decision then
        return decision;
    end if;
    if offer.status not in ('Offered','Accepted') then
        raise exception using errcode = 'P0001', message = 'coverage_already_resolved';
    end if;
    if approve then
        select * into strict assignment from trunks_staff.schedules
            where id = offer.schedule_id and organization_id = owner_org
              and employee_id = offer.offered_by_employee_id and status = 'scheduled'
              and starts_at > statement_timestamp() for update;
        perform 1 from trunks_staff.employees
            where id = offer.offered_to_employee_id and organization_id = owner_org
              and active and role = assignment.role;
        if not found then
            raise exception using errcode = 'P0001', message = 'replacement_unavailable';
        end if;
        update trunks_staff.schedules set employee_id = offer.offered_to_employee_id, version = version + 1
            where id = assignment.id;
    end if;
    update trunks_staff.coverage_requests
        set status = decision, decided_by = owner_id, decided_at = clock_timestamp()
        where id = offer.id;
    insert into trunks_staff.notifications (
        organization_id, employee_id, type, title, message, related_schedule_id,
        related_coverage_request_id
    )
    select owner_org, participant, 'coverage_decision', 'Shift coverage ' || lower(decision),
        'Open your schedule to see the current assignment.', offer.schedule_id, offer.id
    from unnest(array[offer.offered_by_employee_id, offer.offered_to_employee_id]) as participant;
    insert into trunks_staff.audit_events (
        organization_id, actor_type, actor_owner_id, action, entity_type, entity_id
    ) values (
        owner_org, 'owner', owner_id, 'coverage_' || lower(decision), 'coverage_request', offer.id
    );
    return decision;
end
$body$;

revoke execute on function trunks_staff.decide_coverage(uuid,uuid,boolean)
    from public, anon, authenticated;

create or replace function trunks_staff.respond_to_coverage(
    employee_uuid uuid, request_id uuid, accept boolean
) returns text
language plpgsql security invoker set search_path = ''
as $body$
declare
    offer trunks_staff.coverage_requests%rowtype;
    assignment trunks_staff.schedules%rowtype;
    employee trunks_staff.employees%rowtype;
    decision text := case when accept then 'Accepted' else 'Declined' end;
begin
    if accept is null then
        raise exception using errcode = '22023', message = 'response_required';
    end if;
    select * into strict employee from trunks_staff.employees
        where id = employee_uuid and active for no key update;
    -- Take the schedule lock before the offer lock so a simultaneous owner
    -- cancellation can finish and this response can then reject the old offer.
    perform 1 from trunks_staff.schedules
        where id = (select schedule_id from trunks_staff.coverage_requests
                    where id = request_id and offered_to_employee_id = employee_uuid
                      and organization_id = employee.organization_id) for share;
    select * into strict offer from trunks_staff.coverage_requests
        where id = request_id and offered_to_employee_id = employee_uuid
        and organization_id = employee.organization_id for update;
    if offer.status = decision then return decision; end if;
    if offer.status <> 'Offered' then
        raise exception using errcode = 'P0001', message = 'coverage_already_resolved';
    end if;
    select * into strict assignment from trunks_staff.schedules
        where id = offer.schedule_id and employee_id = offer.offered_by_employee_id
          and status = 'scheduled' and starts_at > statement_timestamp() for share;
    if accept and (employee.role <> assignment.role or exists (
        select 1 from trunks_staff.schedules
        where employee_id = employee_uuid and status = 'scheduled'
          and starts_at < assignment.ends_at and ends_at > assignment.starts_at
        union all
        select 1 from trunks_staff.coverage_requests c
        join trunks_staff.schedules s on s.id = c.schedule_id
        where c.offered_to_employee_id = employee_uuid and c.status = 'Accepted'
          and s.status = 'scheduled' and s.starts_at < assignment.ends_at
          and s.ends_at > assignment.starts_at
    )) then
        raise exception using errcode = 'P0001', message = 'coverage_unavailable';
    end if;
    update trunks_staff.coverage_requests set status = decision, responded_at = clock_timestamp()
        where id = offer.id;
    insert into trunks_staff.notifications (
        organization_id, recipient_owner_id, type, title, message,
        related_coverage_request_id, is_recent_update
    )
    select employee.organization_id, id, 'coverage_response', 'Coverage ' || lower(decision),
        'Review the coverage request for this shift.', offer.id, true
    from trunks_staff.owner_users where organization_id = employee.organization_id and active;
    insert into trunks_staff.audit_events (
        organization_id, actor_type, actor_employee_id, action, entity_type, entity_id
    ) values (
        employee.organization_id, 'employee', employee_uuid,
        'coverage_' || lower(decision), 'coverage_request', offer.id
    );
    return decision;
end
$body$;

revoke execute on function trunks_staff.respond_to_coverage(uuid,uuid,boolean)
    from public, anon, authenticated;

create or replace function trunks_staff.offer_coverage(
    employee_uuid uuid, shift_uuid uuid, teammate_code text, request_uuid uuid
) returns uuid
language plpgsql security invoker set search_path = ''
as $body$
declare
    assignment trunks_staff.schedules%rowtype;
    replacement uuid;
    existing trunks_staff.coverage_requests%rowtype;
begin
    perform 1 from trunks_staff.employees where id = employee_uuid and active for no key update;
    if not found then raise no_data_found; end if;
    select * into strict assignment from trunks_staff.schedules
        where id = shift_uuid and employee_id = employee_uuid and status = 'scheduled'
          and starts_at > statement_timestamp() for update;
    select id into strict replacement from trunks_staff.employees
        where organization_id = assignment.organization_id and employee_code = teammate_code
          and id <> employee_uuid and active and role = assignment.role;
    select * into existing from trunks_staff.coverage_requests where id = request_uuid;
    if found then
        if (existing.schedule_id, existing.offered_by_employee_id, existing.offered_to_employee_id)
            is distinct from (shift_uuid, employee_uuid, replacement) then
            raise exception using errcode = '22023', message = 'offer_request_mismatch';
        end if;
        return request_uuid;
    end if;
    insert into trunks_staff.coverage_requests (
        id, organization_id, schedule_id, offered_by_employee_id, offered_to_employee_id
    ) values (request_uuid, assignment.organization_id, shift_uuid, employee_uuid, replacement);
    insert into trunks_staff.notifications (
        organization_id, employee_id, type, title, message, related_coverage_request_id
    ) values (assignment.organization_id, replacement, 'coverage_offer', 'Shift coverage offered',
        'Open your schedule to respond.', request_uuid);
    insert into trunks_staff.notifications (
        organization_id, recipient_owner_id, type, title, message,
        related_coverage_request_id, is_recent_update
    )
    select assignment.organization_id, id, 'coverage_offer', 'Shift coverage requested',
           'Review the new coverage request.', request_uuid, true
    from trunks_staff.owner_users where organization_id = assignment.organization_id and active;
    insert into trunks_staff.audit_events (
        organization_id, actor_type, actor_employee_id, action, entity_type, entity_id
    ) values (
        assignment.organization_id, 'employee', employee_uuid, 'coverage_offered',
        'coverage_request', request_uuid
    );
    return request_uuid;
end
$body$;

revoke execute on function trunks_staff.offer_coverage(uuid,uuid,text,uuid)
    from public, anon, authenticated;

create or replace function trunks_staff.correct_timecard(
    owner_uuid uuid, timecard_uuid uuid, original_in timestamptz, original_out timestamptz,
    corrected_in timestamptz, corrected_out timestamptz, reason text
) returns uuid
language plpgsql security invoker set search_path = ''
as $body$
declare
    owner_org uuid;
    prior trunks_staff.timecards%rowtype;
begin
    if corrected_in is null or corrected_out is null or corrected_out <= corrected_in
       or corrected_out > clock_timestamp() or reason is null
       or char_length(btrim(reason)) not between 1 and 500 then
        raise exception using errcode = '22023', message = 'invalid_punch_correction';
    end if;
    select organization_id into strict owner_org from trunks_staff.owner_users
        where id = owner_uuid and active for no key update;
    -- Punches serialize on the employee before the timecard. Corrections use
    -- that same order. Keep owner key-share checks for employee notifications
    -- available while another transaction is finishing a punch.
    perform 1 from trunks_staff.employees e
        join trunks_staff.timecards t on t.employee_id = e.id
        where t.id = timecard_uuid and t.organization_id = owner_org
          and e.organization_id = owner_org for no key update of e;
    if not found then raise no_data_found; end if;
    select * into strict prior from trunks_staff.timecards
        where id = timecard_uuid and organization_id = owner_org for update;
    if (prior.clock_in_at, prior.clock_out_at) is not distinct from (corrected_in, corrected_out) then
        return timecard_uuid;
    end if;
    if (prior.clock_in_at, prior.clock_out_at) is distinct from (original_in, original_out) then
        raise exception using errcode = 'P0001', message = 'timecard_changed';
    end if;
    update trunks_staff.timecards set clock_in_at = corrected_in, clock_out_at = corrected_out
        where id = timecard_uuid;
    insert into trunks_staff.notifications (
        organization_id, employee_id, type, title, message
    ) values (
        owner_org, prior.employee_id, 'timecard_corrected', 'Timecard corrected',
        'The owner updated a punch on your timecard.'
    );
    insert into trunks_staff.audit_events (
        organization_id, actor_type, actor_owner_id, action, entity_type, entity_id, metadata
    ) values (
        owner_org, 'owner', owner_uuid, 'timecard_corrected', 'timecard', timecard_uuid,
        jsonb_build_object('previous_in', prior.clock_in_at, 'previous_out', prior.clock_out_at,
                           'corrected_in', corrected_in, 'corrected_out', corrected_out,
                           'reason', btrim(reason))
    );
    return timecard_uuid;
end
$body$;

revoke execute on function trunks_staff.correct_timecard(
    uuid,uuid,timestamptz,timestamptz,timestamptz,timestamptz,text
) from public, anon, authenticated;

create or replace function trunks_staff.change_shift(
    owner_uuid uuid, shift_uuid uuid, expected_version integer, cancel_shift boolean,
    new_start timestamptz default null, new_end timestamptz default null
) returns integer
language plpgsql security invoker set search_path = ''
as $body$
declare
    owner_org uuid;
    prior trunks_staff.schedules%rowtype;
    action_name text := case when cancel_shift then 'schedule_cancelled' else 'schedule_changed' end;
begin
    if cancel_shift is null or expected_version is null or
       (not cancel_shift and (new_start is null or new_end is null or new_end <= new_start)) then
        raise exception using errcode = '22023', message = 'invalid_shift_change';
    end if;
    select organization_id into strict owner_org from trunks_staff.owner_users
        where id = owner_uuid and active for no key update;
    select * into strict prior from trunks_staff.schedules
        where id = shift_uuid and organization_id = owner_org for update;
    if prior.version <> expected_version or prior.status <> 'scheduled' then
        raise exception using errcode = 'P0001', message = 'schedule_changed';
    end if;
    update trunks_staff.schedules
        set starts_at = case when cancel_shift then prior.starts_at else new_start end,
            ends_at = case when cancel_shift then prior.ends_at else new_end end,
            status = case when cancel_shift then 'cancelled' else prior.status end,
            version = prior.version + 1
        where id = prior.id;
    with invalidated as (
        update trunks_staff.coverage_requests set status = 'Cancelled'
        where schedule_id = prior.id and status in ('Offered','Accepted')
        returning id, offered_to_employee_id
    )
    insert into trunks_staff.notifications (
        organization_id, employee_id, type, title, message, related_coverage_request_id
    )
    select owner_org, offered_to_employee_id, 'coverage_cancelled', 'Coverage offer cancelled',
           'The shift changed. Check your schedule for current assignments.', id from invalidated;
    insert into trunks_staff.notifications (
        organization_id, employee_id, type, title, message, related_schedule_id
    ) values (
        owner_org, prior.employee_id, action_name,
        case when cancel_shift then 'Shift cancelled' else 'Shift changed' end,
        'Open your schedule to check your shifts.', prior.id
    );
    insert into trunks_staff.audit_events (
        organization_id, actor_type, actor_owner_id, action, entity_type, entity_id, metadata
    ) values (
        owner_org, 'owner', owner_uuid, action_name, 'schedule', prior.id,
        jsonb_build_object('previous_start', prior.starts_at, 'previous_end', prior.ends_at,
                           'new_start', new_start, 'new_end', new_end)
    );
    return prior.version + 1;
end
$body$;

revoke execute on function trunks_staff.change_shift(uuid,uuid,integer,boolean,timestamptz,timestamptz)
    from public, anon, authenticated;

create index if not exists timecards_by_organization_and_start
    on trunks_staff.timecards(organization_id, clock_in_at desc, id);
create index if not exists timecards_by_employee_and_start
    on trunks_staff.timecards(employee_id, clock_in_at desc, id);
create index if not exists schedules_by_employee_and_start
    on trunks_staff.schedules(employee_id, starts_at, id) where status = 'scheduled';
create index if not exists recent_updates_by_owner
    on trunks_staff.notifications(recipient_owner_id, created_at desc, id)
    where is_recent_update and dismissed_at is null;
create index if not exists notifications_by_employee
    on trunks_staff.notifications(employee_id, created_at desc, id) where dismissed_at is null;
create index if not exists audit_by_organization_and_date
    on trunks_staff.audit_events(organization_id, created_at desc, id);
create index if not exists audit_timecard_corrections
    on trunks_staff.audit_events(organization_id, entity_id)
    where entity_type = 'timecard' and action = 'timecard_corrected';

commit;
