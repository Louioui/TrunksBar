-- Apply before deploying the Team Clock break controls.
begin;
set local lock_timeout = '5s';

alter table trunks_staff.timecards
    add column if not exists break_started_at timestamptz,
    add column if not exists break_ended_at timestamptz;

alter table trunks_staff.timecards drop constraint if exists timecards_break_within_shift;
alter table trunks_staff.timecards add constraint timecards_break_within_shift check (
    (break_started_at is null and break_ended_at is null)
    or (
        break_started_at is not null and break_started_at >= clock_in_at
        and (break_ended_at is null or break_ended_at > break_started_at)
        and (clock_out_at is null or (break_ended_at is not null and break_ended_at <= clock_out_at))
    )
);

commit;
