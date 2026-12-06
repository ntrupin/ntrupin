begin;

-- Browse groups written forms. Review still schedules the individual senses.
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
               count(*) over (partition by i.kind, i.korean) as sense_count,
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
          and (p_ids is null or id = any(p_ids) or ('entry:' || kind || ':' || korean) = any(p_ids))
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
    entry_positions as (
        select min(position) as position
        from ordered
        group by kind, case when p_direction is null then korean else id end
    ),
    page as (
        select ordered.* from entry_positions join ordered using (position)
        order by position
        limit (case when p_direction is null then 40 when p_ids is null then 30 end)
        offset greatest(p_offset, 0)
    ),
    entries as (
        select p.position, (to_jsonb(p) - 'position' - 'list_status') || details.value as item
        from page p cross join lateral (
            select case when p_direction is null then jsonb_build_object(
                'senses', jsonb_agg(to_jsonb(i) - 'list_status' - 'sense_count'
                                    order by (i.id = p.id) desc, i.priority_rank, i.id),
                'entry_status', case when bool_or(i.status = 'due') then 'due'
                                     when bool_and(i.status = 'new') then 'new'
                                     when bool_or(i.status = 'new') then 'in_progress'
                                     else 'scheduled' end
            ) else jsonb_build_object(
                'other_meanings', coalesce(jsonb_agg(distinct i.english order by i.english)
                    filter (where i.english <> p.english), '[]')
            ) end as value
            from inventory i where i.kind = p.kind and i.korean = p.korean
        ) details
    )
    select jsonb_build_object(
        'items', coalesce((select jsonb_agg(item order by position) from entries), '[]'),
        'matches', (select count(*) from entry_positions),
        'entries', count(distinct (kind, korean)),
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
