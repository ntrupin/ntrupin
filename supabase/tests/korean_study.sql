-- Run after the seed and cleanup on a disposable PostgreSQL / Supabase database.
begin;

insert into auth.users (id) values
    ('00000000-0000-4000-8000-000000000021'), ('00000000-0000-4000-8000-000000000022');
insert into public.korean_items
    (id, kind, korean, english, category, priority_rank, frequency_rank, examples, source)
values
    ('test:korean:1', 'vocabulary', '비', 'rain', 'Noun', 1, 9,
     '[{"korean":"비가 와요.","english":"It is raining."}]', '{}'),
    ('test:korean:2', 'vocabulary', '눈', 'snow', 'Noun', 2, 25,
     '[{"korean":"눈이 와요.","english":"It is snowing."}]', '{}'),
    ('test:korean:3', 'expression', '-고 싶다', 'want to', 'grammar', 3, 10,
     '[{"korean":"가고 싶어요.","english":"I want to go."}]', '{"prevalence_count":270}'),
    ('test:korean:4', 'expression', '고마워요', 'thank you', 'conversation', 4, 11,
     '[{"korean":"도와줘서 고마워요.","english":"Thank you for helping."}]', '{"prevalence_count":28}'),
    ('test:korean:5', 'expression', '-는데', 'giving background', 'grammar', 5, null,
     '[{"korean":"일을 하는데 전화가 왔어요.","english":"I was working when a call came in."}]', '{}'),
    ('test:korean:6', 'vocabulary', '공시험', 'first test sense', 'Noun', 6, null,
     '[{"korean":"첫 번째 뜻입니다.","english":"This is the first sense."}]', '{}'),
    ('test:korean:7', 'vocabulary', '공시험', 'second test sense', 'Noun', 7, null,
     '[{"korean":"두 번째 뜻입니다.","english":"This is the second sense."}]', '{}');

insert into public.korean_progress values
    ('00000000-0000-4000-8000-000000000021', 'test:korean:2', 'recognition',
     3, 4, 2.50, now() - interval '1 day', now() - interval '5 days', 'good'),
    ('00000000-0000-4000-8000-000000000021', 'test:korean:6', 'recognition',
     1, 3, 2.50, now() - interval '1 day', now() - interval '4 days', 'good');

set local role anon;
do $$
begin
    begin
        perform 1 from public.korean_items;
        raise exception 'Anonymous inventory read succeeded';
    exception when insufficient_privilege then null;
    end;
    begin
        perform public.korean_rate('test:korean:1', 'recognition', 'again', null);
        raise exception 'Anonymous rating succeeded';
    exception when insufficient_privilege then null;
    end;
end
$$;

set local role authenticated;
select set_config('request.jwt.claims',
    '{"sub":"00000000-0000-4000-8000-000000000021","role":"authenticated"}', true);

-- The full first page used to compare every matched spelling to every meaning.
set local work_mem = '1MB';
set local statement_timeout = '3s';
do $$
declare
    page jsonb := public.korean_study('vocabulary', '', null, null, null, null, null, null, 0);
begin
    assert jsonb_array_length(page->'items') = 40, 'The seeded Vocabulary list should return a full page';
end
$$;
set local statement_timeout to default;
set local work_mem to default;

do $$
declare
    queue jsonb;
    previous timestamptz;
    p public.korean_progress%rowtype;
begin
    queue := public.korean_study(null, '', null, null, null, 'recognition', 'due_new',
        array['test:korean:1', 'test:korean:2', 'test:korean:3'], 0);
    assert queue->'items'->0->>'id' = 'test:korean:2', 'Due card should precede new cards';
    assert queue->'items'->1->>'id' = 'test:korean:1', 'Use priority for new cards';
    queue := public.korean_study('vocabulary', '', null, null, null, 'recognition', 'due_new',
        array['test:korean:1', 'test:korean:2'], 0, 'frequency', '100');
    assert queue->'items'->0->>'id' = 'test:korean:2', 'Due ordering should win over frequency';
    queue := public.korean_study('vocabulary', '', null, null, null, null, null,
        array['test:korean:1', 'test:korean:2'], 0, 'frequency_asc', 'ranked');
    assert queue->'items'->0->>'id' = 'test:korean:2', 'Least frequent sorts with greater ranks first';
    queue := public.korean_study('expression', '', null, null, null, null, null,
        array['test:korean:3', 'test:korean:4', 'test:korean:5'], 0, 'frequency_asc', null);
    assert queue->'items'->0->>'id' = 'test:korean:4' and queue->'items'->2->>'id' = 'test:korean:5',
        'Least prevalent comes first and unranked remains last';
    queue := public.korean_study('expression', '', null, null, null, null, null,
        array['test:korean:3', 'test:korean:4', 'test:korean:5'], 0, 'frequency', 'unranked');
    assert queue->>'matches' = '1' and queue->'items'->0->>'id' = 'test:korean:5',
        'Filtering for unranked excludes expressions with Bori matches';
    queue := public.korean_study('expression', '', null, null, null, null, null,
        array['test:korean:1', 'test:korean:2'], 0, 'frequency', '100');
    assert queue->>'matches' = '0', 'The kind filter still applies to rank filtering';
    queue := public.korean_study('expression', '', null, null, null, null, null,
        array['test:korean:3', 'test:korean:4', 'test:korean:5'], 0, 'frequency', '100+');
    assert queue->>'matches' = '1' and queue->'items'->0->>'id' = 'test:korean:3',
        'Minimum-clip filters include expressions meeting the threshold';
    queue := public.korean_study('vocabulary', 'second test sense', null, null, null, null, null,
        array['entry:vocabulary:공시험'], 0);
    assert queue->>'matches' = '1' and queue->'items'->0->>'id' = 'test:korean:7'
        and queue->'items'->0->>'entry_status' = 'due'
        and jsonb_array_length(queue->'items'->0->'senses') = 2,
        'An English search returns one grouped entry with both senses and combined status';
    queue := public.korean_study('vocabulary', '', null, null, null, null, null,
        array['entry:vocabulary:공시험'], 1);
    assert queue->>'matches' = '1' and jsonb_array_length(queue->'items') = 0,
        'Grouping precedes pagination';
    queue := public.korean_study('vocabulary', '', null, null, null, 'recognition', 'filtered',
        array['entry:vocabulary:공시험'], 0);
    assert queue->>'matches' = '2' and queue->'items'->0->>'id' = 'test:korean:6'
        and queue->'items'->0->>'sense_count' = '2'
        and queue->'items'->0->'other_meanings' = '["second test sense"]'::jsonb,
        'Group selection returns individual review senses, due first, with ambiguity metadata';
    queue := public.korean_study('expression', 'want', null, 'grammar', 'new', 'production', 'new',
        array['test:korean:1', 'test:korean:2', 'test:korean:3'], 0);
    assert jsonb_array_length(queue->'items') = 1
        and queue->'items'->0->>'id' = 'test:korean:3', 'Kind, category, status and English search should combine';
    queue := public.korean_study('vocabulary', '눈', null, null, 'due', null, null, null, 0);
    assert queue->'items'->0->>'id' = 'test:korean:2', 'Browse should recognize Korean query and due state';

    assert public.korean_rate('test:korean:1', 'recognition', 'again', null);
    assert not public.korean_rate('test:korean:1', 'recognition', 'again', null), 'Reject stale new-card retry';
    select * into strict p from public.korean_progress
    where item_id = 'test:korean:1' and direction = 'recognition';
    assert p.review_count = 1 and p.interval_days = 0 and p.ease_factor = 2.30
        and p.due_at - p.last_reviewed_at = interval '10 minutes', 'Again state';

    assert public.korean_rate('test:korean:1', 'recognition', 'hard', p.last_reviewed_at);
    select * into strict p from public.korean_progress
    where item_id = 'test:korean:1' and direction = 'recognition';
    assert p.review_count = 2 and p.interval_days = 1 and p.ease_factor = 2.15
        and p.due_at - p.last_reviewed_at = interval '24 hours', 'Hard state';
    previous := p.last_reviewed_at;

    assert public.korean_rate('test:korean:1', 'recognition', 'good', previous);
    assert not public.korean_rate('test:korean:1', 'recognition', 'easy', previous), 'Reject a stale revision';
    select * into strict p from public.korean_progress
    where item_id = 'test:korean:1' and direction = 'recognition';
    assert p.review_count = 3 and p.interval_days = 3 and p.ease_factor = 2.15
        and p.due_at - p.last_reviewed_at = interval '72 hours', 'Good state';

    assert public.korean_rate('test:korean:1', 'recognition', 'easy', p.last_reviewed_at);
    select * into strict p from public.korean_progress
    where item_id = 'test:korean:1' and direction = 'recognition';
    assert p.review_count = 4 and p.interval_days = 9 and p.ease_factor = 2.30
        and p.due_at - p.last_reviewed_at = interval '216 hours', 'Easy state';

    assert public.korean_rate('test:korean:1', 'production', 'good', null);
    assert (select count(*) from public.korean_progress where item_id = 'test:korean:1') = 2,
        'Directions should remain independent';
    begin
        update public.korean_progress set interval_days = 365;
        raise exception 'Direct rating write succeeded';
    exception when insufficient_privilege then null;
    end;
end
$$;

select set_config('request.jwt.claims',
    '{"sub":"00000000-0000-4000-8000-000000000022","role":"authenticated"}', true);
do $$
begin
    assert not exists (select from public.korean_progress), 'Other users cannot read progress';
    assert public.korean_rate('test:korean:1', 'recognition', 'good', null),
        'The other learner has a new card';
end
$$;

select set_config('request.jwt.claims',
    '{"sub":"00000000-0000-4000-8000-000000000022","role":"authenticated","is_anonymous":true}', true);
do $$
begin
    assert not exists (select from public.korean_items), 'Anonymous sessions cannot read inventory';
    assert not exists (select from public.korean_progress), 'Anonymous sessions cannot read progress';
    assert not public.korean_rate('test:korean:3', 'recognition', 'good', null),
        'Anonymous sessions cannot rate';
end
$$;

reset role;
do $$
begin
    assert not exists (
        select from information_schema.tables where table_schema = 'public'
        and table_name like 'korean_%' and table_name not in ('korean_items', 'korean_progress')
    ), 'Legacy tables should be gone';
end
$$;

rollback;
