-- Short-lived, one-time setup codes for employee-selected PINs.
begin;

alter table trunks_staff.employee_pin_credentials
    add column if not exists setup_expires_at timestamptz;

create unique index if not exists employee_pin_setup_code_hash
    on trunks_staff.employee_pin_credentials(setup_code_hash)
    where setup_code_hash is not null;

commit;
