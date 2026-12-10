-- Enable real ACR122U badge sessions and private technician enrollment.
begin;

alter table trunks_staff.employee_sessions
    drop constraint if exists employee_sessions_sign_in_source_check;
alter table trunks_staff.employee_sessions
    add constraint employee_sessions_sign_in_source_check
    check (sign_in_source in (
        'PIN', 'SIMULATED_NFC_CARD', 'SIMULATED_NFC_KEYFOB', 'SIMULATED_QR_BADGE',
        'NFC_CARD', 'NFC_KEYFOB', 'QR_BADGE'
    ));

grant insert on trunks_staff.employee_credentials to trunks_staff_backend;
grant update (disabled_at) on trunks_staff.employee_credentials to trunks_staff_backend;

commit;
