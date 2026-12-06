# Korean study

Sign in and open `/korean/` for Vocabulary. Vocabulary and Expressions share search, filters, inline details, and the Hide English control. One row represents each written form, and expanding it shows every meaning with its own examples, part of speech or category, and status. A search or filter can match any meaning in that row. Select rows to review their matching meanings, or review everything that matches the filters. Review works in both translation directions. Regular sessions contain up to 30 cards, and selected sessions can cover all matching meanings from the 40-row page.

Sort either list by learning priority, most frequent, or least frequent. Vocabulary can be filtered by NIKL survey rank. Expressions can be filtered to ranked cards, unranked cards, or a minimum number of Bori clips. Items with no frequency data stay at the end of frequency sorts. Filtered reviews use the chosen sort within the usual due and new groups.

The lists summarize progress across both directions. An item is due if either practiced direction is due, scheduled if all practiced directions are scheduled, and new if neither direction has a rating. Review considers only the chosen direction and queues overdue cards oldest first, followed by new cards in priority order. Filtered and selected reviews can also include scheduled cards.

In Korean-to-English review, a Korean example gives context for the meaning when a form has several senses. The answer reveals the translation and lets you expand the other meanings. Space or Enter reveals the answer, 1–4 rate it, and the arrow keys move between cards. Typed answers and the current queue are kept in the open page. Each rating saves immediately to Supabase for that meaning.

Again resets the interval and makes the card due in 10 minutes. Hard uses 1.2 times the previous interval with a one-day minimum. Good uses the previous interval times the ease factor with a three-day minimum. Easy applies an additional 1.3 multiplier and a seven-day minimum. Whole-day intervals round up and cap at 365 days. Ease starts at 2.50 and stays between 1.30 and 3.00. Again lowers it by 0.20, Hard lowers it by 0.15, and Easy raises it by 0.15. Database row locking and the card's last-review timestamp prevent a repeated or stale submission from updating the same revision.

## Datasets and attribution

- `data/korean/vocabulary.json` contains all 5,965 entries in the National Institute of Korean Language's 2003 learner list, including 982 at A, 2,111 at B, and 2,872 at C. It preserves the original spelling, part of speech, and homonym number in the ID or source metadata. The 5,897 frequency ranks come from NIKL's 2002 survey. Teaching priority starts with proficiency level and uses available frequency ranks within each level. The source's CP949 text attachment has SHA-256 `3b49681f05d6a7490c13da2a2847e433effdf65da409fd295792d6ee33685064`. The inventory is adapted under KOGL Type 1. [NIKL Learner Vocabulary List](https://www.korean.go.kr/front/etcData/etcDataView.do?etc_seq=70&mn_id=62)
- Vocabulary glosses and examples use the NIKL Korean–English Learners' Dictionary where the entry could be aligned. Matching used headword, part of speech, source readings or collocation clues, and manual checks for ambiguous entries. The data records the dictionary ID and matching basis. Dictionary-derived text and its example translations are adapted under CC BY-SA 2.0 KR. The pinned LMF export is `e7249562dca526461a347eb2cc5a2e67a17c4488` with archive SHA-256 `e476deab2fa948b77f08178d2443968308d5e16ead6c54fb1df243fbdf659bcf`. Dictionary-based examples were translated offline and sampled for accuracy. The seed also includes 283 original bilingual examples. Some dictionary-based example translations may still benefit from editorial correction. [NIKL dictionary copyright policy](https://krdict.korean.go.kr/eng/kboardPolicy/copyRightTermsInfo) · [Pinned dictionary export](https://github.com/spellcheck-ko/korean-dict-nikl-krdict/tree/e7249562dca526461a347eb2cc5a2e67a17c4488) · [CC BY-SA 2.0 KR](https://creativecommons.org/licenses/by-sa/2.0/kr/) · [Helsinki-NLP OPUS-MT](https://huggingface.co/Helsinki-NLP/opus-mt-ko-en)
- `data/korean/expressions.json` includes 239 grammar items, 149 reusable phrases, and 198 conversational expressions. The grammar inventory uses the NIKL 2017 International Standard Curriculum workbook (Kim Jung-seop et al., revision published in 2020) under KOGL Type 1, with reference checks against the NIKL Grammar and Expression Database. English glosses, usage notes, and examples are original study material. The workbook has SHA-256 `2cde28ab90e04728513e65ef5df4baaa400a4055fe2abd1856889cb983c4c3ac`. The personal seed matches 126 grammar cards and four conversational cards to Bori’s public rankings. Bori counts each matching clip once and reports rounded counts and lower bounds. The app orders matched cards by those reported counts. Cards outside the matched rankings have no clip count. [NIKL curriculum](https://www.korean.go.kr/front/reportData/reportDataView.do?mn_id=207&report_seq=932) · [NIKL grammar reference](https://klp.korean.go.kr/kcenter/search/dgrammar.do) · [Bori methodology and rights notice](https://bori-language.app/korean/grammar) · [Bori phrase rankings](https://bori-language.app/korean/phrases)

Edit the versioned JSON directly. Keep the existing ID when correcting an item's gloss, example, or priority. Give genuinely new senses their own IDs. The seed validates both files and upserts by ID. Reapplying it preserves progress and does not prune items absent from a later dataset. Its only input is the versioned data.

```sh
python -m scripts.seed_korean --output /tmp/korean-seed.sql
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f /tmp/korean-seed.sql
```

For this personal setup, use the Bori match file in the gitignored `instance/korean-bori/` directory when reseeding expressions. The match file and SQL include the clip data for the private database.

```sh
python -m scripts.seed_korean --kind expression --bori instance/korean-bori/prevalence.json --output instance/korean-bori/expressions-seed.sql
```

## Database rollout

The hosted PostgREST schema showed nine Korean tables, the original 5,965-entry catalog, and three legacy knowledge records. Historical migrations describe the legacy constraints, indexes, policies, and functions. The new inventory is read-only to signed-in users. RLS gives learners read access to their own progress, and only the authenticated rating function changes their schedules.

1. Take a transaction-consistent PostgreSQL backup of the target database and verify a restore to a disposable Supabase or PostgreSQL environment. Capture all nine Korean tables and schema objects, and retain the auth users that own the affected rows. Use the direct database connection or the hosting provider's backup workflow for this step.
2. Apply `20261205000000_korean_study.sql` to create `korean_items` and `korean_progress`. Load the seed in the same database.
3. During cutover, stop writes from the old Korean app and apply `20261205010000_korean_legacy_cleanup.sql`. The cleanup takes locks, checks that the seed is present, copies compatible progress, and drops the obsolete Korean objects in one transaction. Apply the remaining study migrations through `20261206010000_korean_study_performance.sql` before deploying the current app. Record the applied versions in the migration history through the deployment workflow.
4. After cutover, verify the notices against the backup and sign in to check browsing, review, and persistence. Keep the backup for legacy passages, exercises, and any knowledge records that could not map reliably. If rolling back after new ratings, export the new progress before restoring the old app and schema.

The transfer prefers exact catalog references, then reviewed sense mappings, then unique headword and exact-gloss matches. Recognition retains its due date and interval when present. Production history receives its own direction and starts due because legacy data has no independent production schedule. When more than one legacy record maps to the same direction, the most recently reviewed record supplies the state. The old success counters give a lower bound for review counts.

In a disposable PostgreSQL restore of the hosted export, all three legacy knowledge records migrated to recognition, retaining their due dates and intervals. No production history was present. The same records transferred when replayed with the alternate legacy vocabulary-review schema from the working tree. The export's nine table hashes matched after a second restore. It was captured through PostgREST, so production rollout still requires a transaction-consistent database backup and PostgreSQL migration access. Production has not been migrated.

`OPENAI_API_KEY` and `KOREAN_LLM_MODEL` are obsolete for Korean study. The Flask, Supabase, auth, and Vercel setup still uses the site's existing deployment configuration.

For an existing study database, apply `20261206010000_korean_study_performance.sql` in the SQL Editor or through `psql` to install the indexed query with frequency sorting and grouped meanings. It works directly on databases that already have the frequency migration. The personal Bori seed can load separately.

## Verification

```sh
python -m unittest discover -s tests
npm run build:assets
psql "$TEST_DATABASE_URL" -v ON_ERROR_STOP=1 -f supabase/tests/korean_study.sql
```

Run the SQL tests against a disposable seeded database after cleanup. They check owner isolation, anonymous access, direction-specific queues, ordering, scheduling, and stale ratings.
