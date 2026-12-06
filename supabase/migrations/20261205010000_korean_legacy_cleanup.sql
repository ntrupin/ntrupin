begin;

-- Apply after loading the static seed and verifying a recoverable backup.
set local lock_timeout = '10s';
lock table public.korean_documents, public.korean_import_claims,
    public.korean_concepts, public.korean_concept_aliases, public.korean_user_knowledge,
    public.korean_practice_sessions, public.korean_exercise_attempts,
    public.korean_vocabulary_catalog, public.korean_vocabulary_sessions in access exclusive mode;
lock table public.korean_items, public.korean_progress in share row exclusive mode;

do $$
begin
    if (select count(*) from public.korean_items where kind = 'vocabulary' and id like 'nikl:%') < 5965
        or not exists (select 1 from public.korean_items where kind = 'expression') then
        raise exception 'Load the Korean study seed before migrating legacy knowledge';
    end if;
end
$$;

create temporary table korean_transfer on commit drop as
with lexical as (
    select k.*, c.form, c.sense, c.meaning
    from public.korean_user_knowledge k
    join public.korean_concepts c on c.user_id = k.user_id and c.id = k.concept_id
    where c.kind = 'lexical'
),
source_refs as (
    select a.user_id, a.concept_id, a.alias_key as ref
    from public.korean_concept_aliases a
    where a.alias_key like 'nikl:%' or a.alias_key like 'krdict:%'
    union
    select s.user_id, k.concept_id,
           case when card->>'source_id' like 'krdict:%' then card->>'source_id'
                else 'nikl:' || (card->>'source_id') end
    from public.korean_vocabulary_sessions s cross join lateral jsonb_array_elements(s.items) card
    join lexical k on k.user_id = s.user_id and k.concept_id::text = card->>'concept_id'
        and k.form = card->>'headword'
    where nullif(card->>'source_id', '') is not null
),
explicit as (
    select distinct k.user_id, k.concept_id, i.id, 1 as evidence
    from lexical k join source_refs r using (user_id, concept_id)
    join public.korean_items i on i.kind = 'vocabulary' and i.korean = k.form and (
        i.id = r.ref or (i.source->>'dictionary_ref' = r.ref and
                         i.source->>'dictionary_match' in ('origin', 'headword and part of speech', 'reviewed'))
    )
),
reviewed_crosswalk(form, sense, meaning, item_id) as (
    values
      ('것', 'nominalizer', 'A bound noun that can turn a modifying clause into a noun phrase.', 'nikl:것01/의'),
      ('그', 'that', 'that; the aforementioned', 'nikl:그01/관')
),
candidates as (
    select * from explicit
    union
    select k.user_id, k.concept_id, i.id, 2
    from lexical k join reviewed_crosswalk m using (form, sense, meaning)
    join public.korean_items i on i.id = m.item_id and i.kind = 'vocabulary'
    union
    select k.user_id, k.concept_id, i.id, 3
    from lexical k join public.korean_items i on i.kind = 'vocabulary' and i.korean = k.form
    where exists (
        select 1 from regexp_split_to_table(i.english, '\s*;\s*') as gloss(value)
        cross join lateral (values (k.meaning), (k.sense)) as legacy(value)
        where length(btrim(gloss.value)) > 1
          and regexp_replace(lower(rtrim(btrim(gloss.value), '.!?')), '^to ', '') =
              regexp_replace(lower(rtrim(btrim(legacy.value), '.!?')), '^to ', '')
    )
),
strongest as (
    select *, min(evidence) over (partition by user_id, concept_id) as best
    from candidates
),
checked as (
    select user_id, concept_id, min(id) as item_id
    from strongest where evidence = best
    group by user_id, concept_id
    having count(distinct id) = 1
)
select k.*, m.item_id
from lexical k left join checked m using (user_id, concept_id);

do $$
declare
    imported integer;
    ambiguous integer;
    other integer;
begin
    select count(*) into ambiguous from korean_transfer where item_id is null;
    select count(*) into other from public.korean_user_knowledge k
    join public.korean_concepts c on c.user_id = k.user_id and c.id = k.concept_id
    where c.kind <> 'lexical';

    with direction_history as (
        select user_id, item_id, concept_id, 'recognition' as direction,
               greatest(1, vocab_recall_successes) as review_count,
               vocab_interval_days as interval_days, coalesce(vocab_due_at, updated_at) as due_at,
               coalesce(vocab_reviewed_at, updated_at) as last_reviewed_at,
               case when coalesce(vocab_last_recall, recognition_state = 'known')
                    then 'good' else 'again' end as last_rating
        from korean_transfer
        where item_id is not null and (vocab_reviewed_at is not null or vocab_due_at is not null
            or vocab_last_recall is not null or vocab_recall_successes > 0
            or recognition_state = 'known' or recognition_manual)
        union all
        select user_id, item_id, concept_id, 'production', greatest(1, vocab_production_successes),
               0, coalesce(vocab_reviewed_at, updated_at), coalesce(vocab_reviewed_at, updated_at),
               case when production_state = 'needs_practice' then 'again' else 'good' end
        from korean_transfer
        where item_id is not null and (vocab_production_successes > 0 or production_state <> 'unpracticed')
    ),
    latest as (
        select distinct on (user_id, item_id, direction) *
        from direction_history
        order by user_id, item_id, direction, last_reviewed_at desc, review_count desc, concept_id
    )
    insert into public.korean_progress
        (user_id, item_id, direction, review_count, interval_days, ease_factor, due_at,
         last_reviewed_at, last_rating)
    select user_id, item_id, direction, review_count, interval_days, 2.50, due_at,
           last_reviewed_at, last_rating
    from latest
    on conflict (user_id, item_id, direction) do nothing;

    get diagnostics imported = row_count;
    raise notice 'Korean cleanup: % direction records transferred, % lexical knowledge records without a reliable match, % nonlexical knowledge records archived only',
        imported, ambiguous, other;
end
$$;

drop function if exists public.korean_set_recognition(uuid, boolean);
drop function if exists public.korean_vocabulary_foundation(integer);
drop function if exists public.korean_vocabulary_start(jsonb, jsonb);
drop function if exists public.korean_vocabulary_start();
drop function if exists public.korean_vocabulary_step(uuid, integer, text, text, boolean, jsonb);
drop function if exists public.korean_vocabulary_step(uuid, integer, text);
drop function public.korean_add_word_glosses(uuid, uuid, jsonb, jsonb);
drop function public.korean_record_attempt(uuid, integer, text, jsonb);
drop function public.korean_save_document(text, text, uuid, text, text, text, text, jsonb, jsonb);
drop function public.korean_claim_import(text, text, uuid);
drop function public.korean_resolve_annotations(jsonb, jsonb);

drop table public.korean_vocabulary_sessions, public.korean_vocabulary_catalog,
    public.korean_exercise_attempts, public.korean_practice_sessions,
    public.korean_user_knowledge, public.korean_concept_aliases, public.korean_concepts,
    public.korean_import_claims, public.korean_documents;

commit;
