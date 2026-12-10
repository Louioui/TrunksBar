-- Preserve owner key-share checks for employee notifications while scheduling writes serialize.
-- Only three SECURITY INVOKER function definitions change; existing grants and records remain.
begin;

do $guard$
declare expected record; actual_body text;
begin
    for expected in select * from (values
        ('trunks_staff.assign_shift(uuid,uuid,uuid,text,timestamptz,timestamptz)','58f5c95d441e612472dea90405771736','21264c508c37a08b431450814bed4cf6'),
        ('trunks_staff.change_shift(uuid,uuid,integer,boolean,timestamptz,timestamptz)','e9b8df711e5a432fa07a35432386b943','c4293a77a9f4f1d6499b148635b5fd2c'),
        ('trunks_staff.decide_coverage(uuid,uuid,boolean)','09d1df78cb5619b092a4a581759bb316','19b83425d85aacf55087ebde6a4c0672')
    ) as definitions(signature,old_md5,new_md5) loop
        select md5(p.prosrc) into actual_body from pg_catalog.pg_proc p
            where p.oid=pg_catalog.to_regprocedure(expected.signature);
        if actual_body is null or actual_body not in (expected.old_md5,expected.new_md5) then
            raise exception using errcode='55000',message='unexpected_scheduling_function_version';
        end if;
    end loop;
end
$guard$;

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

commit;
