begin;

create table if not exists trunks_staff.owner_pin_credentials (
    owner_id uuid primary key references trunks_staff.owner_users(id) on delete cascade,
    pin_hash text not null,
    pin_version uuid not null default gen_random_uuid(),
    window_started_at timestamptz not null default now(),
    attempts smallint not null default 0 check (attempts between 0 and 8)
);

alter table trunks_staff.owner_pin_credentials enable row level security;
revoke all on trunks_staff.owner_pin_credentials from public, anon, authenticated;
grant select on trunks_staff.owner_pin_credentials to trunks_staff_backend;
grant update (attempts, window_started_at) on trunks_staff.owner_pin_credentials to trunks_staff_backend;

drop policy if exists backend_access on trunks_staff.owner_pin_credentials;
create policy backend_access on trunks_staff.owner_pin_credentials
    to trunks_staff_backend using (true) with check (true);

alter table trunks_staff.owner_sessions add column if not exists pin_version uuid;

commit;
