-- One-location customer website publishing state. Drafts and history remain
-- private; the staff backend serves only validated published content.
begin;

create table trunks_staff.website_sections (
    organization_id uuid not null references trunks_staff.organizations(id),
    section text not null check (section in ('events', 'happy_hour', 'menu', 'photos')),
    draft jsonb not null default '{}'::jsonb check (jsonb_typeof(draft) = 'object'),
    draft_version bigint not null default 0 check (draft_version >= 0),
    published jsonb not null default '{}'::jsonb check (jsonb_typeof(published) = 'object'),
    published_version bigint not null default 0 check (published_version >= 0),
    published_at timestamptz,
    published_by uuid,
    primary key (organization_id, section),
    foreign key (organization_id, published_by)
        references trunks_staff.owner_users(organization_id, id)
);

create table trunks_staff.website_publication_history (
    organization_id uuid not null,
    section text not null,
    version bigint not null check (version > 0),
    content jsonb not null check (jsonb_typeof(content) = 'object'),
    published_by uuid not null,
    published_at timestamptz not null default now(),
    primary key (organization_id, section, version),
    foreign key (organization_id, section)
        references trunks_staff.website_sections(organization_id, section),
    foreign key (organization_id, published_by)
        references trunks_staff.owner_users(organization_id, id)
);

alter table trunks_staff.website_sections enable row level security;
alter table trunks_staff.website_publication_history enable row level security;
revoke all on trunks_staff.website_sections, trunks_staff.website_publication_history
    from public, anon, authenticated;
grant select, insert, update on trunks_staff.website_sections to trunks_staff_backend;
grant select, insert on trunks_staff.website_publication_history to trunks_staff_backend;

create policy backend_website_sections on trunks_staff.website_sections
    for all to trunks_staff_backend using (true) with check (true);
create policy backend_website_history on trunks_staff.website_publication_history
    for all to trunks_staff_backend using (true) with check (true);

create table trunks_staff.group_inquiries (
    id uuid primary key default gen_random_uuid(),
    organization_id uuid not null references trunks_staff.organizations(id),
    submission_id uuid not null,
    name text not null check (char_length(name) between 1 and 120),
    email text not null check (char_length(email) between 3 and 254),
    visit_day date not null,
    guests integer not null check (guests between 1 and 1000),
    note text not null default '' check (char_length(note) <= 2000),
    status text not null default 'new' check (status in ('new', 'handled')),
    received_at timestamptz not null default now(),
    handled_at timestamptz,
    handled_by uuid,
    unique (organization_id, submission_id),
    foreign key (organization_id, handled_by)
        references trunks_staff.owner_users(organization_id, id)
);
create index group_inquiries_recent on trunks_staff.group_inquiries
    (organization_id, received_at desc);
alter table trunks_staff.group_inquiries enable row level security;
revoke all on trunks_staff.group_inquiries from public, anon, authenticated;
grant select, insert, update on trunks_staff.group_inquiries to trunks_staff_backend;
create policy backend_group_inquiries on trunks_staff.group_inquiries
    for all to trunks_staff_backend using (true) with check (true);

commit;
