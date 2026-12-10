-- Consistent employee/timecard lock order for owner corrections and punches.
-- Apply as the migration administrator. Existing grants remain unchanged.
begin;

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

commit;
