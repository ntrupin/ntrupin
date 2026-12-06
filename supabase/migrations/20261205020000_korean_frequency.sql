begin;

-- The trailing defaults let older callers continue to use the original arguments.
drop function if exists public.korean_study(text, text, text, text, text, text, text, text[], integer);

create or replace function public.korean_study(
    p_kind text, p_query text, p_level text, p_category text, p_status text,
    p_direction text, p_mode text, p_ids text[], p_offset integer,
    p_sort text default null, p_frequency text default null
) returns jsonb
language sql stable
set search_path = ''
as $$
    with progress as (
        select item_id, min(due_at) as any_due_at,
               min(due_at) filter (where p_direction is null or direction = p_direction) as due_at,
               max(last_reviewed_at) filter (where p_direction is null or direction = p_direction) as last_reviewed_at
        from public.korean_progress
        where user_id = (select auth.uid())
        group by item_id
    ),
    inventory as (
        select i.*, p.due_at, p.last_reviewed_at,
               case when p.due_at is null then 'new'
                    when p.due_at <= now() then 'due' else 'scheduled' end as status,
               case when p.any_due_at is null then 'new'
                    when p.any_due_at <= now() then 'due' else 'scheduled' end as list_status
        from public.korean_items i left join progress p on p.item_id = i.id
        where p_kind is null or i.kind = p_kind
    ),
    matching as (
        select * from inventory
        where (nullif(p_query, '') is null or strpos(lower(korean), lower(p_query)) > 0
               or strpos(lower(english), lower(p_query)) > 0)
          and (p_level is null or level = p_level)
          and (p_category is null or category = p_category)
          and (p_status is null or list_status = p_status)
          and case
              when p_frequency is null then true
              when p_frequency in ('100', '500', '1000') then frequency_rank <= p_frequency::integer
              when p_frequency in ('100+', '500+', '1000+') then
                  jsonb_typeof(source->'prevalence_count') = 'number'
                  and source->'prevalence_count' >= to_jsonb(rtrim(p_frequency, '+')::integer)
              when p_frequency = 'ranked' then frequency_rank is not null
              when p_frequency = 'unranked' then frequency_rank is null
              else false
          end
          and (p_ids is null or id = any(p_ids))
          and (p_mode is null or p_mode = 'filtered'
               or (p_mode = 'due_new' and status in ('due', 'new')) or status = p_mode)
    ),
    ordered as (
        select m.*,
               row_number() over (order by
                   case when p_direction is not null then
                       case when status = 'due' then 0 when status = 'new' then 1 else 2 end
                   end,
                   case when p_direction is not null and status = 'due' then due_at end,
                   case when p_sort = 'frequency' then frequency_rank end asc nulls last,
                   case when p_sort = 'frequency_asc' then frequency_rank end desc nulls last,
                   priority_rank, id) as position
        from matching m
    ),
    page as (
        select * from ordered order by position
        limit (case when p_direction is null or p_ids is not null then 40 else 30 end)
        offset greatest(p_offset, 0)
    )
    select jsonb_build_object(
        'items', coalesce((select jsonb_agg(to_jsonb(page) - 'position' - 'list_status' order by position) from page), '[]'),
        'matches', (select count(*) from matching),
        'total', count(*),
        'due', count(*) filter (where status = 'due'),
        'reviewed', count(*) filter (where status <> 'new')
    ) from inventory;
$$;

revoke all on function public.korean_study(text, text, text, text, text, text, text, text[], integer, text, text)
    from public, anon, authenticated;
grant execute on function public.korean_study(text, text, text, text, text, text, text, text[], integer, text, text)
    to authenticated;

notify pgrst, 'reload schema';

commit;
