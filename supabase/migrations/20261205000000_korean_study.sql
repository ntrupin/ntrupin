begin;

create table public.korean_items (
    id text primary key,
    kind text not null check (kind in ('vocabulary', 'expression')),
    korean text not null check (btrim(korean) <> ''),
    english text not null check (btrim(english) <> ''),
    category text not null check (btrim(category) <> ''),
    level text,
    priority_rank integer not null check (priority_rank > 0),
    frequency_rank integer check (frequency_rank > 0),
    usage_note text,
    examples jsonb not null check (jsonb_array_length(examples) between 1 and 2),
    source jsonb not null check (jsonb_typeof(source) = 'object')
);

create index korean_items_priority on public.korean_items (kind, priority_rank, id);

create table public.korean_progress (
    user_id uuid not null references auth.users on delete cascade,
    item_id text not null references public.korean_items on delete restrict,
    direction text not null check (direction in ('recognition', 'production')),
    review_count integer not null check (review_count > 0),
    interval_days integer not null check (interval_days between 0 and 365),
    ease_factor numeric(3,2) not null check (ease_factor between 1.30 and 3.00),
    due_at timestamptz not null,
    last_reviewed_at timestamptz not null,
    last_rating text not null check (last_rating in ('again', 'hard', 'good', 'easy')),
    primary key (user_id, item_id, direction)
);

create index korean_progress_item on public.korean_progress (item_id);
create index korean_progress_due on public.korean_progress (user_id, direction, due_at);

alter table public.korean_items enable row level security;
alter table public.korean_progress enable row level security;
revoke all on public.korean_items, public.korean_progress from public, anon, authenticated;
grant select on public.korean_items, public.korean_progress to authenticated;

create policy korean_items_read on public.korean_items for select to authenticated
    using ((select auth.uid()) is not null and
           coalesce((select auth.jwt())->>'is_anonymous', 'false') = 'false');

create policy korean_progress_read on public.korean_progress for select to authenticated
    using (user_id = (select auth.uid()) and
           coalesce((select auth.jwt())->>'is_anonymous', 'false') = 'false');

-- Browse combines both directions. A review queue uses only the chosen direction.
create function public.korean_study(
    p_kind text, p_query text, p_level text, p_category text, p_status text,
    p_direction text, p_mode text, p_ids text[], p_offset integer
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

-- A card carries the revision it was loaded with. Concurrent tabs and repeated
-- requests can only advance that revision once.
create function public.korean_rate(
    p_item text, p_direction text, p_rating text, p_expected timestamptz
) returns boolean
language plpgsql security definer
set search_path = ''
as $$
declare
    owner_id uuid := auth.uid();
    previous public.korean_progress%rowtype;
    reviewed_at timestamptz;
    days integer;
    ease numeric(3,2);
begin
    if owner_id is null or coalesce(auth.jwt()->>'is_anonymous', 'false') <> 'false'
        or p_direction is null or p_direction not in ('recognition', 'production')
        or p_rating is null or p_rating not in ('again', 'hard', 'good', 'easy')
        or not exists (select 1 from public.korean_items where id = p_item) then
        return false;
    end if;

    select * into previous from public.korean_progress
    where user_id = owner_id and item_id = p_item and direction = p_direction
    for update;
    if previous.last_reviewed_at is distinct from p_expected then
        return false;
    end if;

    reviewed_at := greatest(clock_timestamp(), previous.last_reviewed_at + interval '1 microsecond');
    ease := coalesce(previous.ease_factor, 2.50);
    days := coalesce(previous.interval_days, 0);
    days := least(365, case p_rating
        when 'again' then 0
        when 'hard' then greatest(1, ceil(days * 1.2)::integer)
        when 'good' then greatest(3, ceil(days * ease)::integer)
        when 'easy' then greatest(7, ceil(days * ease * 1.3)::integer)
    end);
    ease := least(3.00, greatest(1.30, ease + case p_rating
        when 'again' then -0.20 when 'hard' then -0.15 when 'easy' then 0.15 else 0
    end));

    insert into public.korean_progress as progress
        (user_id, item_id, direction, review_count, interval_days, ease_factor, due_at,
         last_reviewed_at, last_rating)
    values (owner_id, p_item, p_direction, coalesce(previous.review_count, 0) + 1, days, ease,
            reviewed_at + case when days = 0 then interval '10 minutes'
                              else interval '24 hours' * days end, reviewed_at, p_rating)
    on conflict (user_id, item_id, direction) do update
        set review_count = excluded.review_count, interval_days = excluded.interval_days,
            ease_factor = excluded.ease_factor, due_at = excluded.due_at,
            last_reviewed_at = excluded.last_reviewed_at, last_rating = excluded.last_rating
        where progress.last_reviewed_at = p_expected;
    return found;
end
$$;

revoke all on function public.korean_study(text, text, text, text, text, text, text, text[], integer)
    from public, anon, authenticated;
revoke all on function public.korean_rate(text, text, text, timestamptz) from public, anon, authenticated;
grant execute on function public.korean_study(text, text, text, text, text, text, text, text[], integer)
    to authenticated;
grant execute on function public.korean_rate(text, text, text, timestamptz) to authenticated;

commit;
