begin;

-- Official source entries are shared reference data. Learned words remain owner-scoped concepts.
create table public.korean_vocabulary_catalog (
    source_id text primary key,
    source_headword text not null,
    headword text not null,
    homonym text,
    part_of_speech text not null,
    source_hint text not null,
    level text not null check (level in ('A', 'B', 'C')),
    frequency_rank integer check (frequency_rank > 0)
);
create index korean_vocabulary_catalog_priority
    on public.korean_vocabulary_catalog (level, frequency_rank, source_id);

alter table public.korean_vocabulary_catalog enable row level security;
revoke all on public.korean_vocabulary_catalog from public, anon, authenticated;
grant select on public.korean_vocabulary_catalog to authenticated;
create policy korean_vocabulary_catalog_read on public.korean_vocabulary_catalog
    for select to authenticated using (
        (select auth.uid()) is not null and coalesce((select auth.jwt())->>'is_anonymous', 'false') = 'false'
    );

alter table public.korean_user_knowledge
    add column recognition_manual boolean not null default true,
    add column vocab_introduced_at timestamptz,
    add column vocab_reviewed_at timestamptz,
    add column vocab_due_at timestamptz,
    add column vocab_interval_days integer not null default 0 check (vocab_interval_days between 0 and 60),
    add column vocab_last_recall boolean,
    add column vocab_recall_successes integer not null default 0 check (vocab_recall_successes >= 0),
    add column vocab_production_successes integer not null default 0 check (vocab_production_successes >= 0),
    add column vocab_next text not null default 'recall' check (vocab_next in ('recall', 'production')),
    add column vocab_last_example text;
-- Treat legacy recognition as intentional. Newly created production-only rows can auto-promote.
alter table public.korean_user_knowledge alter column recognition_manual set default false;
create index korean_vocabulary_due on public.korean_user_knowledge (user_id, vocab_due_at)
    where vocab_due_at is not null;

create table public.korean_vocabulary_sessions (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null default auth.uid() references auth.users on delete cascade,
    items jsonb not null check (jsonb_array_length(items) between 1 and 5),
    position integer not null default 0 check (position between 0 and 5),
    phase text not null check (phase in ('recall', 'revealed', 'production', 'feedback', 'complete')),
    response jsonb,
    created_at timestamptz not null default now()
);
create unique index korean_vocabulary_active_session on public.korean_vocabulary_sessions (user_id)
    where phase <> 'complete';

alter table public.korean_vocabulary_sessions enable row level security;
revoke all on public.korean_vocabulary_sessions from public, anon, authenticated;
grant select, insert, update on public.korean_vocabulary_sessions to authenticated;
create policy korean_vocabulary_session_owner on public.korean_vocabulary_sessions for all to authenticated
    using (user_id = (select auth.uid()) and coalesce((select auth.jwt())->>'is_anonymous', 'false') = 'false')
    with check (user_id = (select auth.uid()) and coalesce((select auth.jwt())->>'is_anonymous', 'false') = 'false');

create function public.korean_vocabulary_foundation(p_limit integer)
returns table (source_id text, headword text, homonym text, part_of_speech text, source_hint text,
               level text, frequency_rank integer, concept_id uuid)
language sql stable
set search_path = ''
as $$
    select c.source_id, c.headword, c.homonym, c.part_of_speech, c.source_hint, c.level, c.frequency_rank, a.concept_id
    from public.korean_vocabulary_catalog c
    left join public.korean_concept_aliases a
        on a.user_id = (select auth.uid()) and a.alias_key = 'nikl:' || c.source_id
    left join public.korean_user_knowledge k
        on k.user_id = a.user_id and k.concept_id = a.concept_id
    where c.part_of_speech not in ('고', '불') and k.vocab_introduced_at is null
    order by c.level, c.frequency_rank nulls last, c.source_id
    limit least(greatest(p_limit, 0), 24)
$$;

-- Resolve and bind official source IDs in the same transaction as session creation.
create function public.korean_vocabulary_start(p_items jsonb, p_new_concepts jsonb)
returns uuid
language plpgsql
set search_path = ''
as $$
declare
    owner_id uuid := auth.uid();
    session_id uuid;
    item jsonb;
    item_id uuid;
    source_alias text;
    prepared jsonb := '[]'::jsonb;
    resolved jsonb;
    incoming jsonb;
    ref integer;
    seen uuid[] := '{}';
begin
    perform pg_advisory_xact_lock(hashtextextended(owner_id::text, 0));
    select id into session_id from public.korean_vocabulary_sessions
        where user_id = owner_id and phase <> 'complete';
    if found then
        return session_id;
    end if;

    for item in select value from jsonb_array_elements(p_items) loop
        item_id := (item->>'concept_id')::uuid;
        source_alias := 'nikl:' || (item->>'source_id');
        if source_alias is not null then
            if not exists (select 1 from public.korean_vocabulary_catalog where source_id = item->>'source_id') then
                raise exception 'Unknown official vocabulary entry';
            end if;
            select coalesce(
                (select a.concept_id from public.korean_concept_aliases a
                 where a.user_id = owner_id and a.alias_key = source_alias), item_id
            ) into item_id;
        end if;
        if item_id is null then
            ref := (item->>'concept_ref')::integer;
            incoming := p_new_concepts->ref;
            if incoming is null or source_alias is null then
                raise exception 'Missing vocabulary concept';
            end if;
            resolved := public.korean_resolve_annotations(jsonb_build_array(incoming),
                '[{"concept_refs":[0]}]'::jsonb);
            item_id := (resolved#>>'{0,concept_ids,0}')::uuid;
        end if;
        if not exists (
            select 1 from public.korean_concepts where id = item_id and user_id = owner_id and kind = 'lexical'
        ) then
            raise exception 'Vocabulary requires an owned lexical concept';
        end if;
        if source_alias is not null then
            insert into public.korean_concept_aliases (user_id, alias_key, concept_id)
                values (owner_id, source_alias, item_id) on conflict do nothing;
        end if;
        if item_id = any(seen) or exists (
            select 1 from public.korean_user_knowledge
            where user_id = owner_id and concept_id = item_id and vocab_due_at > now()
        ) then
            continue;
        end if;
        seen := array_append(seen, item_id);
        prepared := prepared || jsonb_build_array(
            (item - 'concept_ref') || jsonb_build_object('concept_id', item_id)
        );
    end loop;

    if jsonb_array_length(prepared) = 0 then
        return null;
    end if;
    insert into public.korean_vocabulary_sessions (user_id, items, phase)
    values (owner_id, prepared, prepared#>>'{0,activity}')
    returning id into session_id;
    return session_id;
end
$$;

create function public.korean_vocabulary_step(
    p_session uuid, p_position integer, p_phase text, p_action text, p_correct boolean, p_response jsonb
)
returns boolean
language plpgsql
set search_path = ''
as $$
declare
    owner_id uuid := auth.uid();
    current_session public.korean_vocabulary_sessions%rowtype;
    item jsonb;
    next_position integer;
    target_id uuid;
    previous public.korean_user_knowledge%rowtype;
    next_phase text;
    next_activity text;
    interval_days integer;
    recall_successes integer;
    production_successes integer;
    is_production boolean;
    remembered boolean;
    keep_response boolean := false;
begin
    select * into current_session from public.korean_vocabulary_sessions
        where user_id = owner_id and id = p_session and position = p_position and phase = p_phase
        for update;
    if not found or p_phase = 'complete' then
        return false;
    end if;
    item := current_session.items->p_position;
    next_position := p_position;
    if p_phase = 'recall' and p_action = 'reveal' then
        next_phase := 'revealed';
        keep_response := true;
    elsif p_phase = 'feedback' and p_action = 'next' then
        next_position := p_position + 1;
    elsif (p_phase = 'revealed' and p_action = 'recall') or (p_phase = 'production' and p_action = 'grade') then
        if p_correct is null then
            return false;
        end if;
        target_id := (item->>'concept_id')::uuid;
        if not exists (
            select 1 from public.korean_concepts where id = target_id and user_id = owner_id and kind = 'lexical'
        ) then
            return false;
        end if;
        insert into public.korean_user_knowledge (user_id, concept_id) values (owner_id, target_id)
            on conflict do nothing;
        select * into previous from public.korean_user_knowledge
            where user_id = owner_id and concept_id = target_id for update;
        is_production := p_phase = 'production';
        remembered := case when is_production then previous.vocab_last_recall else p_correct end;
        recall_successes := case
            when is_production then previous.vocab_recall_successes
            when p_correct then previous.vocab_recall_successes + 1 else 0 end;
        production_successes := previous.vocab_production_successes +
            case when is_production and p_correct then 1 else 0 end;
        interval_days := case
            when not p_correct then 0
            when is_production and previous.vocab_introduced_at is not null
                and previous.vocab_reviewed_at > now() - interval '20 minutes'
                and coalesce((item->>'follow_up')::boolean, false)
                then greatest(1, previous.vocab_interval_days)
            else least(60, greatest(1, previous.vocab_interval_days * 2)) end;
        next_activity := case when p_correct then 'production' else 'recall' end;

        update public.korean_user_knowledge set
            recognition_state = case
                when recognition_manual then recognition_state
                when recall_successes >= 2 or (is_production and p_correct and remembered) then 'known'
                else recognition_state end,
            production_state = case when not is_production then production_state
                when p_correct then 'practiced' else 'needs_practice' end,
            vocab_introduced_at = coalesce(vocab_introduced_at, now()),
            vocab_reviewed_at = now(),
            vocab_due_at = now() + case when interval_days = 0 then interval '4 hours'
                else make_interval(days => interval_days) end,
            vocab_interval_days = interval_days,
            vocab_last_recall = remembered,
            vocab_recall_successes = recall_successes,
            vocab_production_successes = production_successes,
            vocab_next = next_activity,
            vocab_last_example = case when is_production
                then coalesce(item->'production_example'->>'sentence', item->'example'->>'sentence')
                else item->'example'->>'sentence' end,
            updated_at = now()
        where user_id = owner_id and concept_id = target_id;

        if is_production then
            next_phase := 'feedback';
            keep_response := true;
        elsif p_correct and coalesce((item->>'follow_up')::boolean, false)
            and item->'production_example'->>'sentence' <> item->'example'->>'sentence' then
            next_phase := 'production';
        else
            next_position := p_position + 1;
        end if;
    else
        return false;
    end if;
    next_phase := coalesce(next_phase, current_session.items->next_position->>'activity', 'complete');
    update public.korean_vocabulary_sessions set
        position = next_position, phase = next_phase,
        response = case when keep_response then p_response end
    where id = p_session and user_id = owner_id;
    return true;
end
$$;

revoke all on function public.korean_vocabulary_foundation(integer) from public, anon, authenticated;
revoke all on function public.korean_vocabulary_start(jsonb, jsonb) from public, anon, authenticated;
revoke all on function public.korean_vocabulary_step(uuid, integer, text, text, boolean, jsonb) from public, anon, authenticated;
grant execute on function public.korean_vocabulary_foundation(integer) to authenticated;
grant execute on function public.korean_vocabulary_start(jsonb, jsonb) to authenticated;
grant execute on function public.korean_vocabulary_step(uuid, integer, text, text, boolean, jsonb) to authenticated;

commit;
