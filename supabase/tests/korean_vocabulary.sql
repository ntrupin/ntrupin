-- Apply reader migrations before running this test on a disposable database.
begin;
insert into auth.users (id) values
    ('00000000-0000-0000-0000-000000000021'), ('00000000-0000-0000-0000-000000000022');
insert into public.korean_vocabulary_catalog
    (source_id, source_headword, headword, homonym, part_of_speech, source_hint, level, frequency_rank)
values ('기억하다02/동', '기억하다02', '기억하다', '02', '동', '記憶-', 'B', 1905),
       ('가게/명', '가게', '가게', null, '명', '', 'A', 1195)
on conflict do nothing;

set local role authenticated;
select set_config('request.jwt.claim.sub', '00000000-0000-0000-0000-000000000021', true);
select set_config('request.jwt.claims', '{"sub":"00000000-0000-0000-0000-000000000021","is_anonymous":false}', true);

do $$
declare
    existing_id uuid;
    session_id uuid;
    store_id uuid;
    review_id uuid;
    items jsonb;
    result jsonb;
begin
    insert into public.korean_concepts (kind, form, sense, meaning)
        values ('lexical', '기억하다', 'remember', 'to remember') returning id into existing_id;
    insert into public.korean_user_knowledge (concept_id, recognition_state, recognition_manual)
        values (existing_id, 'learning', true);

    items := jsonb_build_array(
        jsonb_build_object('concept_id', existing_id, 'source_id', '기억하다02/동', 'activity', 'recall',
                           'follow_up', true, 'example', jsonb_build_object('sentence', '그날을 아직도 기억해.'),
                           'production_example', jsonb_build_object('sentence', '주소를 기억해요.')),
        '{"concept_ref":0,"source_id":"가게/명","activity":"recall","follow_up":false,
          "example":{"sentence":"동네에 작은 가게가 있어요."}}'::jsonb
    );
    session_id := public.korean_vocabulary_start(items,
        '[{"kind":"lexical","form":"가게","sense":"store","meaning":"a shop","key":"lexical:가게:store","alias_keys":[]}]');
    if public.korean_vocabulary_start(items, '[]') is distinct from session_id then
        raise exception 'A second active vocabulary session was allowed';
    end if;
    select s.items into result from public.korean_vocabulary_sessions s where id = session_id;
    store_id := (result#>>'{1,concept_id}')::uuid;
    if (result#>>'{0,concept_id}')::uuid is distinct from existing_id or not exists (
        select 1 from public.korean_concept_aliases
        where alias_key = 'nikl:기억하다02/동' and concept_id = existing_id
    ) then
        raise exception 'Official entry did not share the existing reader concept';
    end if;
    if store_id is null or not exists (
        select 1 from public.korean_concepts where id = store_id and form = '가게'
    ) then
        raise exception 'An official vocabulary entry was not materialized';
    end if;

    if not public.korean_vocabulary_step(session_id, 0, 'recall', 'reveal', null, '{"answer":"remember"}')
        or public.korean_vocabulary_step(session_id, 0, 'recall', 'reveal', null, null) then
        raise exception 'Reveal did not enforce a single transition';
    end if;
    if exists (select 1 from public.korean_user_knowledge where concept_id = existing_id
        and (vocab_introduced_at is not null or production_state <> 'unpracticed' or recognition_state <> 'learning')) then
        raise exception 'Revealing an answer advanced knowledge';
    end if;
    if not public.korean_vocabulary_step(session_id, 0, 'revealed', 'recall', true, null) then
        raise exception 'Could not record recall';
    end if;
    if not exists (select 1 from public.korean_user_knowledge where concept_id = existing_id
        and vocab_last_recall = true and production_state = 'unpracticed' and vocab_due_at > now()) then
        raise exception 'Recall incorrectly credited production or failed to schedule review';
    end if;
    if not public.korean_vocabulary_step(session_id, 0, 'production', 'grade', true, '{"answer":"기억해요"}') then
        raise exception 'Could not record production';
    end if;
    if not exists (select 1 from public.korean_user_knowledge where concept_id = existing_id
        and vocab_production_successes = 1 and production_state = 'practiced'
            and recognition_state = 'learning' and vocab_interval_days = 1
            and vocab_last_example = '주소를 기억해요.') then
        raise exception 'Production did not advance or overwrote manual recognition';
    end if;
    if not public.korean_vocabulary_step(session_id, 0, 'feedback', 'next', null, null)
        or not public.korean_vocabulary_step(session_id, 1, 'recall', 'reveal', null, null)
        or not public.korean_vocabulary_step(session_id, 1, 'revealed', 'recall', false, null) then
        raise exception 'Could not advance to the final recall';
    end if;
    if not exists (select 1 from public.korean_vocabulary_sessions where id = session_id and phase = 'complete')
        or not exists (select 1 from public.korean_user_knowledge where concept_id = store_id
            and vocab_last_recall = false and vocab_next = 'recall' and vocab_due_at = now() + interval '4 hours') then
        raise exception 'Missed recall was not scheduled sooner or the session did not complete';
    end if;

    update public.korean_user_knowledge set vocab_due_at = now() - interval '1 minute' where concept_id = existing_id;
    review_id := public.korean_vocabulary_start(jsonb_build_array(jsonb_build_object(
        'concept_id', existing_id, 'activity', 'production', 'follow_up', false,
        'example', jsonb_build_object('sentence', '주소를 기억해요.'))), '[]');
    if not public.korean_vocabulary_step(review_id, 0, 'production', 'grade', false, '{"answer":"몰라요"}') then
        raise exception 'Could not record missed production';
    end if;
    if not exists (select 1 from public.korean_user_knowledge where concept_id = existing_id
        and vocab_next = 'recall' and production_state = 'needs_practice'
        and vocab_last_recall = true and vocab_last_example = '주소를 기억해요.') then
        raise exception 'A missed production did not return to recall in the new context';
    end if;

    perform public.korean_vocabulary_step(review_id, 0, 'feedback', 'next', null, null);
    update public.korean_user_knowledge set vocab_due_at = now() - interval '1 minute' where concept_id = store_id;
    review_id := public.korean_vocabulary_start(jsonb_build_array(jsonb_build_object(
        'concept_id', store_id, 'activity', 'recall', 'follow_up', true,
        'example', jsonb_build_object('sentence', '그 가게가 열려 있어요.'),
        'production_example', jsonb_build_object('sentence', '작은 가게가 많아요.'))), '[]');
    perform public.korean_vocabulary_step(review_id, 0, 'recall', 'reveal', null, null);
    perform public.korean_vocabulary_step(review_id, 0, 'revealed', 'recall', true, null);
    perform public.korean_vocabulary_step(review_id, 0, 'production', 'grade', true, '{"answer":"가게가"}');
    if not exists (select 1 from public.korean_user_knowledge where concept_id = store_id
        and recognition_state = 'known' and not recognition_manual and production_state = 'practiced') then
        raise exception 'The reader did not receive familiarity from successful recall and production';
    end if;

    perform public.korean_vocabulary_step(review_id, 0, 'feedback', 'next', null, null);
    update public.korean_user_knowledge set vocab_due_at = now() - interval '1 minute' where concept_id = store_id;
    review_id := public.korean_vocabulary_start(jsonb_build_array(jsonb_build_object(
        'concept_id', store_id, 'activity', 'recall', 'follow_up', true,
        'example', jsonb_build_object('sentence', '그 가게가 열려 있어요.'),
        'production_example', jsonb_build_object('sentence', '그 가게가 열려 있어요.'))), '[]');
    perform public.korean_vocabulary_step(review_id, 0, 'recall', 'reveal', null, null);
    perform public.korean_vocabulary_step(review_id, 0, 'revealed', 'recall', true, null);
    if not exists (select 1 from public.korean_vocabulary_sessions where id = review_id and phase = 'complete')
        or not exists (select 1 from public.korean_user_knowledge where concept_id = store_id
            and vocab_next = 'production' and vocab_due_at > now()) then
        raise exception 'Recall without a fresh context should schedule production for a later review';
    end if;

    perform set_config('request.jwt.claim.sub', '00000000-0000-0000-0000-000000000022', true);
    perform set_config('request.jwt.claims', '{"sub":"00000000-0000-0000-0000-000000000022"}', true);
    if exists (select 1 from public.korean_vocabulary_sessions)
        or public.korean_vocabulary_step(review_id, 0, 'feedback', 'next', null, null) then
        raise exception 'Another account accessed the vocabulary session';
    end if;
end
$$;

set local role anon;
do $$
begin
    begin
        perform public.korean_vocabulary_foundation(1);
        raise exception 'Anonymous vocabulary access was allowed';
    exception when insufficient_privilege then null;
    end;
end
$$;
rollback;
