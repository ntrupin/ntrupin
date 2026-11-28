# Korean Reader

Open `/korean/` and sign in with an existing Supabase account. The reader accepts passages up to 800 Unicode code points. An identical passage from the same account opens its saved analysis when the analysis version and model match. Deleting a passage also deletes its practice sessions and attempts. Concept knowledge carries over to other passages.

New analyses retain phrase-level explanations and fill gaps where Korean words are left uncovered. On an older passage, use **Manage passage → Fill annotation gaps** to add missing explanations to the saved passage.

Saved passages keep their original annotation spans, explanations, and concept IDs. The revised prompt applies when the reader requests fresh annotations. The reader displays standardized names for reviewed grammatical forms. When assigning a canonical key for the first time, the reader reuses the oldest matching ID for a supported older spelling. Knowledge and practice attached to older IDs remain available.

### Local setup and deployment

1. Apply the Korean Reader migrations in `supabase/migrations/` in filename order to the intended Supabase project. Use the SQL Editor or your usual migration workflow.
2. Keep the site's existing `SECRET_KEY`, `SUPABASE_URL`, `SUPABASE_ANON_KEY`, and `SUPABASE_SERVICE_KEY` in `.env` locally or environment variables on Vercel. Add `OPENAI_API_KEY` in the same environment. `KOREAN_LLM_MODEL` optionally overrides the `gpt-6-luna` default.
3. Locally, install `requirements.txt`, run `flask --app noah run --debug`, and open `http://127.0.0.1:5000/korean/`. The Vercel configuration enables Fluid Compute so synchronous model requests have time to finish.

### Vocabulary

Apply the vocabulary migration before releasing the application code. Then generate and load the one-time catalog import in the same database. Re-running it updates the same source IDs.

```sh
python -m scripts.import_korean_vocabulary --output /tmp/korean-vocabulary.sql
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f /tmp/korean-vocabulary.sql
```

The import uses all 5,965 entries from the National Institute of Korean Language’s 2003 learner list under KOGL Type 1. It separates dictionary headwords from official homonym identifiers and keeps learner levels separate from the source’s 2002 frequency rank. The list is normalized for storage. [Official list](https://www.korean.go.kr/front_eng/down/down_02V.do?etc_seq=71) · [KOGL terms](https://www.kogl.or.kr/info/licenseTypeEn.do)

Open **Vocabulary** in the signed-in reader to start or resume a session. Sessions include up to five items. Reviews due come first, followed by useful new words from the catalog and the most recent 40 passages. Each item starts with the activity that fits its recent results. Correct answers start at a one-day interval and increase to at most 60 days. Misses return to contextual recall after four hours. Recognition marked explicitly in the reader takes precedence over automatic familiarity.

Vocabulary first looks for prepared material for the same concept in the learner's completed sessions. It prefers eligible passage examples, rotates saved contexts, and skips the most recent sentence for that word. If every selected word has suitable material, preparing the session uses no model call. Otherwise the model prepares only the missing items in one batch, reusing supplied meanings and passage sentences when they fit. A recall can lead straight to typed production when a fresh sentence fits. Otherwise production is scheduled for a later review. Cloze answers use a stored list of acceptable forms. Guided production uses the model evaluator, which grades against the instructions the learner actually saw.

### Verification

Run `python -m unittest discover -s tests` for mocked tests. Run `psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f supabase/tests/korean_reader.sql -f supabase/tests/korean_vocabulary.sql` against a disposable Supabase database after applying the migrations to verify row-level security and persistence.

Run `python -m scripts.evaluate_korean --list` to see the curated cases. With `OPENAI_API_KEY` set, run `python -m scripts.evaluate_korean intention-and-inability` to review one case, or omit the case to evaluate all passages. Run `python -m scripts.evaluate_korean --answers` to compare typed-answer decisions with the reviewed expectations. Live evaluation incurs API usage. Read the explanations and inspect the exact spans even when the script succeeds.

### November 2026 audit

The baseline Luna run inferred a single reading for the ambiguous reported desire in `언니가 보고 싶대`, invented an omitted `에` in `때문인`, and missed the loss of stem-final `ㄹ` in `만든`. The revised prompt asks the model to check the particle's role, distinguish written forms from underlying morphemes, and trace time, aspect, and inferred completion separately. Reviewed uses of `-아/어서` and `-는데` share canonical entries within a function. Their distinct functions keep separate entries. [NIKL on 이/가 in desire constructions](https://www.korean.go.kr/front/mcfaq/mcfaqView.do?mcfaq_seq=5929) · [NIKL on ㄹ deletion](https://www.korean.go.kr/front/onlineQna/onlineQnaView.do?mn_id=216&pageIndex=1&qna_seq=309893)

The live corpus covers 12 passages. In targeted reruns Luna expanded `건` as `것은`, identified the adnominal copula in `때문인`, and explained both roles of `언니가`. It distinguished an open door's continuing state from the action of opening a second door. Some outputs still offered specific pronouns for the unstated object of `보고 나서` or split `-는데` at the wrong boundary. Inconsistent labels can still produce duplicates, especially when the model groups background and contrast into one label. [Korean Learners' Dictionary on -어 있다](https://krdict.korean.go.kr/eng/dicSearch/SearchView?ParaWordNo=62595)

All eight live answer decisions matched the reviewed expectations after the evaluator stopped seeing private examples. Before that change Luna rejected a valid causal alternative despite the visible prompt allowing it. The live vocabulary sample reused a supplied passage sentence and generated a different production context. A generated five-item practice set had more varied scenarios and clear construction targets. Sample answers can still rely on context to resolve an omitted subject.

Desktop and 320-pixel touch Chromium passed the signed-in workflow with isolated Supabase and model doubles. Two imports made two analysis calls across inspection, marking knowledge, vocabulary production, reopening, and identical reimport. The browser also resumed an unfinished grammar set without generating it again. The PostgreSQL tests ran independently against disposable PGlite. They covered ownership, knowledge and scheduling, and two imports of the same 5,965-row catalog.

One full live run failed the ambiguity case twice on spans that could not be matched. The reader now retains a validated contextual analysis after retries, drops unlocated spans, and sends uncovered words to the existing gap pass. The same case hit two offset errors again and the fallback returned both readings with grounded spans. Passage analysis shares a 150-second model-call budget across retries and gap batches, sized below Vercel's published default for Fluid Compute. [Vercel function duration limits](https://vercel.com/docs/functions/limitations#max-duration)

The hosted database did not expose the vocabulary schema at audit time. Apply `20261126000000_korean_vocabulary.sql` and load the catalog before deploying the vocabulary route. The application keeps saved annotations and knowledge IDs. Hosted function timing remains to be verified after deployment.
