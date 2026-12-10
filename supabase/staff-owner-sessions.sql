begin;

create table if not exists trunks_staff.owner_sessions (
    token_hash bytea primary key check (octet_length(token_hash) = 32),
    owner_id uuid not null references trunks_staff.owner_users(id) on delete cascade,
    auth_session_id uuid not null unique references auth.sessions(id) on delete cascade,
    expires_at timestamptz not null
);

create index if not exists owner_sessions_by_owner
    on trunks_staff.owner_sessions(owner_id, expires_at);

alter table trunks_staff.owner_sessions enable row level security;
revoke all on trunks_staff.owner_sessions from public, anon, authenticated;
grant select, insert, delete on trunks_staff.owner_sessions to trunks_staff_backend;

drop policy if exists backend_access on trunks_staff.owner_sessions;
create policy backend_access on trunks_staff.owner_sessions
    to trunks_staff_backend using (true) with check (true);

commit;
