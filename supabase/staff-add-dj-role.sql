-- Add 'DJ' to the allowed employee, schedule, and timecard roles.
-- Apply as the migration administrator.
begin;

alter table trunks_staff.employees
    drop constraint if exists employees_role_check,
    add constraint employees_role_check
        check (role in ('Bartender', 'Barback', 'Security', 'DJ', 'Manager'));

alter table trunks_staff.schedules
    drop constraint if exists schedules_role_check,
    add constraint schedules_role_check
        check (role in ('Bartender', 'Barback', 'Security', 'DJ', 'Manager'));

alter table trunks_staff.timecards
    drop constraint if exists timecards_shift_role_check,
    add constraint timecards_shift_role_check
        check (shift_role in ('Bartender', 'Barback', 'Security', 'DJ', 'Manager'));

commit;
