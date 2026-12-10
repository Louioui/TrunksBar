-- Bind simulated badge sessions to the credential that issued them.
begin;

alter table trunks_staff.employee_sessions
    add column if not exists credential_id uuid
        references trunks_staff.employee_credentials(id) on delete cascade;

-- Older sessions have no record of which badge was used.
delete from trunks_staff.employee_sessions
where sign_in_source <> 'PIN' and credential_id is null;

alter table trunks_staff.employee_sessions
    drop constraint if exists employee_sessions_credential_source;
alter table trunks_staff.employee_sessions
    add constraint employee_sessions_credential_source
    check ((sign_in_source = 'PIN') = (credential_id is null));

create index if not exists employee_sessions_by_credential
    on trunks_staff.employee_sessions(credential_id) where credential_id is not null;

create or replace function trunks_staff.revoke_disabled_badge_sessions()
returns trigger
language plpgsql
set search_path = pg_catalog
as $body$
begin
    delete from trunks_staff.employee_sessions where credential_id = new.id;
    return new;
end
$body$;

revoke execute on function trunks_staff.revoke_disabled_badge_sessions()
    from public, anon, authenticated;

drop trigger if exists revoke_disabled_badge_sessions on trunks_staff.employee_credentials;
create trigger revoke_disabled_badge_sessions
after update of disabled_at on trunks_staff.employee_credentials
for each row when (old.disabled_at is null and new.disabled_at is not null)
execute function trunks_staff.revoke_disabled_badge_sessions();

commit;
