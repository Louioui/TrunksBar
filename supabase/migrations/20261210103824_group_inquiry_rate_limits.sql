create table trunks_staff.group_inquiry_rate_limits (
    organization_id uuid not null references trunks_staff.organizations(id),
    source_hash text not null check (char_length(source_hash) = 64),
    window_start timestamptz not null,
    attempts integer not null default 1 check (attempts > 0),
    primary key (organization_id, source_hash, window_start)
);
alter table trunks_staff.group_inquiry_rate_limits enable row level security;
revoke all on trunks_staff.group_inquiry_rate_limits from public, anon, authenticated;
grant select, insert, update on trunks_staff.group_inquiry_rate_limits to trunks_staff_backend;
create policy backend_group_inquiry_limits on trunks_staff.group_inquiry_rate_limits
    for all to trunks_staff_backend using (true) with check (true);
