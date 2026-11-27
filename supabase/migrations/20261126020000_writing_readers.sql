begin;

alter table public.writing
    add column reader_ids uuid[] not null default '{}',
    add constraint writing_readers_are_private
        check (cardinality(reader_ids) = 0 or (public is false and listed is not true));

-- The app checks recipients with its server-side client. A restrictive policy
-- also protects private articles when earlier permissive policies are installed.
alter table public.writing enable row level security;
create policy writing_browser_reads_public on public.writing as restrictive
    for select to anon, authenticated using (public is true);

revoke insert, update, delete, truncate on public.writing from public, anon, authenticated;

commit;
