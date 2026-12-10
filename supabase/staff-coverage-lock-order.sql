-- Apply to an existing staff database before deploying the coverage lock update.
-- Replaces only the three coverage functions. Existing records and grants remain.
begin;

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


commit;
