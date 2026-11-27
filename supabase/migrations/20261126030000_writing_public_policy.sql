begin;

-- The server handles admin and recipient reads with the service role.
-- Replace the old group-based policies with a single public read rule.
do $$
declare
    old_policy text;
begin
    for old_policy in
        select policyname
        from pg_policies
        where schemaname = 'public' and tablename = 'writing'
    loop
        execute format('drop policy %I on public.writing', old_policy);
    end loop;
end
$$;

create policy writing_public_read on public.writing
    for select to anon, authenticated using (public is true);

commit;
