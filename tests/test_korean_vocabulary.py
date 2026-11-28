from contextlib import nullcontext
import json
import re
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from noah import create_app
from scripts.import_korean_vocabulary import import_sql, parse_list
from server import korean_analysis as llm, korean_vocabulary as vocab

USER = str(uuid4())
TARGET = str(uuid4())
OTHER = str(uuid4())
SESSION = str(uuid4())
DOCUMENT = str(uuid4())


def candidate(headword, ident=None):
    return {"concept_id": ident, "headword": headword}


def prepared(**overrides):
    return vocab.PreparedWord(
        **({"index": 0, "english_meaning": "to remember", "sense": "remember",
            "existing_concept_index": 0, "example_index": 0, "generated_sentence": None,
            "surface": "기억해", "translation": "I still remember that day.",
            "explanation": "기억하다 becomes 기억해 in casual speech.", "alternatives": [],
            "guided_prompt": None, "guided_constraints": None} | overrides)
    )


def official_word():
    return {"headword": "기억하다", "source_id": "기억하다02/동", "homonym": "02",
            "part_of_speech": "동", "source_hint": "記憶-", "level": "B"}


def example():
    return {"sentence": "그날을 아직도 기억해.", "document_id": DOCUMENT,
            "title": "A memory", "forms": ["기억해"], "nearby": set()}


def saved_card(sentence, surface, **source):
    return {
        "concept_id": TARGET, "meaning": "to remember",
        "example": {"sentence": sentence, "surface": surface, "translation": "A translation.",
                    "explanation": "A usage note.", "provenance": "generated", **source},
        "exercise": {"kind": "cloze", "prompt": sentence.replace(surface, "____"),
                     "alternatives": [surface], "register": "polite", "explanation": "A usage note."},
    }


class ImportTests(unittest.TestCase):
    def test_normalizes_homonyms_and_retains_separate_source_level_and_rank(self):
        raw = ("순위\t단어\t품사\t풀이\t등급\r\n\r\n"
               "500\t가구03\t명\t家口\tC\r\n\t가구04\t명\t家具\tB\r\n").encode("cp949")
        first, second = parse_list(raw)
        self.assertEqual(first["headword"], second["headword"])
        self.assertNotEqual(first["source_id"], second["source_id"])
        self.assertEqual((first["homonym"], first["frequency_rank"], first["level"]), ("03", 500, "C"))
        self.assertEqual((second["homonym"], second["frequency_rank"], second["level"]), ("04", None, "B"))
        self.assertIn("on conflict (source_id) do update", "\n".join(import_sql([first, second])))


class VocabularyTests(unittest.TestCase):
    @patch("server.korean_analysis._structured")
    @patch("server.korean_vocabulary._load_candidates")
    @patch("server.korean_vocabulary.current_session", return_value={"phase": "complete"})
    @patch("server.korean_store.claim_operation", side_effect=lambda *_: nullcontext())
    @patch("server.korean_store._rpc", return_value=SESSION)
    @patch("server.db.get")
    def test_review_reuses_saved_cloze_without_openai(self, database, rpc, _claim, _current, load, structured):
        old = saved_card("주소를 기억해요.", "기억해요")
        previous = saved_card("아직 그날을 기억해요.", "기억해요")
        unrelated = old | {"concept_id": OTHER}
        query = database.return_value.table.return_value.select.return_value
        complete = query.eq.return_value.eq.return_value
        complete.or_.return_value.order.return_value.order.return_value.limit.return_value.execute.return_value.data = [
            {"items": [previous, unrelated]}, {"items": [old]},
        ]
        load.return_value = (
            [vocab._candidate({"id": TARGET, "form": "기억하다", "meaning": "to remember"})],
            {TARGET: {"recognition_state": "known", "vocab_next": "production",
                      "vocab_last_example": "아직 그날을 기억해요!"}},
            {},
        )
        vocab.begin(USER)
        structured.assert_not_called()
        query.eq.assert_called_once_with("user_id", USER)
        query.eq.return_value.eq.assert_called_once_with("phase", "complete")
        complete.or_.assert_called_once_with("items.cs." + json.dumps(json.dumps([{"concept_id": TARGET}])))
        name, values = rpc.call_args.args
        self.assertEqual(name, "vocabulary_start")
        self.assertEqual(values["p_new_concepts"], [])
        self.assertEqual(values["p_items"][0]["exercise"], old["exercise"])
        self.assertEqual(values["p_items"][0]["activity"], "production")

    @patch("server.korean_vocabulary._same_headwords", return_value={})
    @patch("server.korean_analysis._structured")
    def test_only_uncached_items_are_batched_and_keep_session_order(self, structured, _matches):
        word = prepared(existing_concept_index=None, example_index=None,
                        generated_sentence="그날을 아직도 기억해.")
        structured.side_effect = lambda *args, **kwargs: kwargs["validate"](vocab.PreparedSession(words=[word]))
        cached = vocab._candidate({"id": OTHER, "form": "잊다", "meaning": "to forget"})
        history = {OTHER: [saved_card("그 이름을 잊었어요.", "잊었어요") | {"concept_id": OTHER}]}
        items, new = vocab._prepare(USER, [vocab._candidate(None, official_word()), cached], {}, {}, history)
        self.assertEqual([target["headword"] for target in structured.call_args.args[2]["targets"]], ["기억하다"])
        self.assertEqual([item["headword"] for item in items], ["기억하다", "잊다"])
        self.assertEqual(items[0]["concept_ref"], 0)
        self.assertEqual(new[0]["form"], "기억하다")
        self.assertEqual(items[1]["exercise"]["alternatives"], ["잊었어요"])

    @patch("server.korean_analysis._structured")
    def test_cached_recall_prefers_owned_passage_and_uses_a_different_cloze(self, structured):
        item = vocab._candidate({"id": TARGET, "form": "기억하다", "meaning": "to remember"})
        passage = saved_card("그날을 아직도 기억해.", "기억해", provenance="passage", document_id=DOCUMENT,
                             title="A memory")
        deleted = saved_card("그 약속을 기억해.", "기억해", provenance="passage", document_id=OTHER)
        recent = saved_card("주소를 기억해요.", "기억해요")
        older = saved_card("열쇠를 기억해요.", "기억해요")
        history = {TARGET: [deleted, recent, passage, older]}
        items, _ = vocab._prepare(USER, [item], {}, {TARGET: [example()]}, history)
        structured.assert_not_called()
        self.assertEqual(items[0]["example"]["document_id"], DOCUMENT)
        self.assertEqual(items[0]["production_example"]["sentence"], "열쇠를 기억해요.")
        self.assertEqual(items[0]["exercise"]["prompt"], "열쇠를 ____.")

    @patch("server.korean_analysis._structured")
    def test_reuses_guided_prompt_only_for_guided_review(self, structured):
        item = vocab._candidate({"id": TARGET, "form": "기억하다", "meaning": "to remember"})
        saved = saved_card("주소를 기억해요.", "기억해요")
        saved["example"].update(alternatives=["기억해요"], register="polite")
        saved["exercise"].update(kind="production", prompt="Use 기억하다 to describe a childhood memory.")
        state = {"recognition_state": "known", "vocab_next": "production", "vocab_production_successes": 2}
        items, _ = vocab._prepare(USER, [item], {TARGET: state}, {}, {TARGET: [saved]})
        self.assertEqual(items[0]["exercise"], saved["exercise"])
        state["vocab_production_successes"] = 1
        items, _ = vocab._prepare(USER, [item], {TARGET: state}, {}, {TARGET: [saved]})
        self.assertEqual(items[0]["exercise"]["prompt"], "주소를 ____.")
        structured.assert_not_called()

    def test_reader_matches_one_equivalent_lexical_gloss_but_keeps_distinct_meanings(self):
        old = {"kind": "lexical", "form": "기억하다", "sense": "remember", "meaning": "to remember"}
        new = llm.Concept(kind="lexical", form="기억하다", sense="recollect", meaning="Remember.", aliases=[])
        separate = new.model_copy(update={"sense": "commemorate", "meaning": "to commemorate"})
        same, distinct = llm.concept_rows([new, separate], [old])
        self.assertEqual(same["alias_keys"], ["lexical:기억하다:remember"])
        self.assertEqual(distinct["alias_keys"], [])

    def test_due_first_and_mix_new_sources_without_repeating_a_lemma(self):
        due = [candidate("책", TARGET)]
        passage = [candidate("기억하다", OTHER)]
        foundation = [candidate("책"), candidate("듣다"), candidate("걷다")]
        result = vocab.select_words(due, passage, foundation)
        self.assertEqual([word["headword"] for word in result], ["책", "기억하다", "듣다", "걷다"])
        backlog = [candidate(str(index)) for index in range(4)]
        self.assertEqual(vocab.select_words(backlog, passage, foundation), backlog)

    def test_reuses_passage_sentences_and_prefers_a_familiar_new_context(self):
        text = "나는 기억해.\r\n그날을 아직도 기억해."
        result = vocab.passage_occurrences([{
            "id": DOCUMENT, "title": "A memory", "original_text": text, "analysis": {"annotations": [
                {"start": hit.start(), "end": hit.end(), "surface": "기억해",
                 "kind": "word", "concept_ids": [TARGET]}
                for hit in re.finditer("기억해", text)
            ]},
        }])
        self.assertEqual([item["sentence"] for item in result[TARGET]], ["나는 기억해.", "그날을 아직도 기억해."])
        self.assertEqual(vocab.choose_examples(result[TARGET], set(), "나는 기억해.")[0]["sentence"],
                         "그날을 아직도 기억해.")

    @patch("server.korean_vocabulary._same_headwords")
    @patch("server.korean_analysis._structured")
    def test_official_vocabulary_resolves_to_reader_lemma_and_preserves_passage(self, structured, matches):
        matches.return_value = {"기억하다": [{"id": TARGET, "form": "기억하다", "sense": "remember", "meaning": "to remember"}]}
        structured.side_effect = lambda *args, **kwargs: kwargs["validate"](vocab.PreparedSession(words=[prepared()]))
        items, new = vocab._prepare(USER, [vocab._candidate(None, official_word())], {}, {TARGET: [example()]})
        self.assertEqual(new, [])
        self.assertEqual(items[0]["concept_id"], TARGET)
        self.assertEqual(items[0]["source_id"], "기억하다02/동")
        self.assertEqual(items[0]["example"]["document_id"], DOCUMENT)
        self.assertEqual(items[0]["exercise"]["prompt"], "그날을 아직도 ____.")
        self.assertEqual(items[0]["exercise"]["alternatives"], ["기억해"])

    @patch("server.korean_vocabulary._same_headwords", return_value={})
    @patch("server.korean_analysis._structured")
    def test_follow_up_uses_unseen_context_and_an_explicit_register(self, structured, _matches):
        alternative = vocab.PreparedExample(example_index=None, generated_sentence="주소를 기억해요.",
                                            surface="기억해요", translation="I remember the address.",
                                            explanation="Use the polite form.", alternatives=[], speech_level="polite")
        structured.side_effect = lambda *_args, **options: options["validate"](vocab.PreparedSession(words=[
            prepared(existing_concept_index=None, follow_up_example=alternative),
        ]))
        target = {"id": TARGET, "form": "기억하다", "meaning": "to remember"}
        items, _ = vocab._prepare(USER, [vocab._candidate(target)], {}, {TARGET: [example()]})
        self.assertTrue(items[0]["follow_up"])
        self.assertEqual(items[0]["example"]["sentence"], "그날을 아직도 기억해.")
        self.assertEqual(items[0]["example"]["surface"], "기억해")
        self.assertEqual(items[0]["production_example"]["surface"], "기억해요")
        self.assertEqual(items[0]["exercise"]["prompt"], "주소를 ____.")
        self.assertEqual(items[0]["exercise"]["register"], "polite")
        alternative.generated_sentence = "그날을 아직도 기억해!"
        alternative.surface = "기억해"
        repeated, _ = vocab._prepare(USER, [vocab._candidate(target)], {}, {TARGET: [example()]})
        self.assertFalse(repeated[0]["follow_up"])

    @patch("server.korean_vocabulary._same_headwords")
    @patch("server.korean_analysis._structured")
    def test_unmatched_sense_does_not_merge_by_headword_or_reuse_its_sentence(self, structured, matches):
        matches.return_value = {"기억하다": [{"id": OTHER, "form": "기억하다", "sense": "remember", "meaning": "another sense"}]}
        structured.side_effect = lambda *args, **kwargs: kwargs["validate"](vocab.PreparedSession(words=[
            prepared(existing_concept_index=None),
        ]))
        with self.assertRaises(llm.AnalysisOutputError):
            vocab._prepare(USER, [vocab._candidate(None, official_word())], {}, {OTHER: [example()]})
        structured.side_effect = lambda *args, **kwargs: kwargs["validate"](vocab.PreparedSession(words=[
            prepared(existing_concept_index=None, example_index=None, generated_sentence="그 얼굴을 기억해."),
        ]))
        items, new = vocab._prepare(USER, [vocab._candidate(None, official_word())], {}, {OTHER: [example()]})
        self.assertIsNone(items[0]["concept_id"])
        self.assertEqual(new[0]["key"], "nikl:기억하다02/동")
        self.assertEqual(items[0]["example"]["provenance"], "generated")

    @patch("server.korean_store._rpc")
    @patch("server.korean_analysis._structured")
    def test_cloze_grades_locally_and_guided_production_uses_shared_evaluator(self, structured, rpc):
        exercise = {"kind": "cloze", "alternatives": ["기억해", "기억해요"], "explanation": "A form of 기억하다."}
        session = {"id": SESSION, "position": 0, "phase": "production", "items": [{"exercise": exercise}]}
        vocab.step(session, "grade", " 기억해요. ")
        self.assertTrue(rpc.call_args.args[1]["p_correct"])
        vocab.step(session, "grade", "잊어요")
        self.assertFalse(rpc.call_args.args[1]["p_correct"])
        structured.assert_not_called()
        exercise.update(kind="production", prompt="Describe a memory.", constraints="Use 기억하다.")
        structured.return_value = llm.Feedback(correct=True, feedback="Natural.")
        vocab.step(session, "grade", "그날을 기억해요.")
        structured.assert_called_once()


class RouteTests(unittest.TestCase):
    def setUp(self):
        app = create_app({"TESTING": True, "SECRET_KEY": "local-test"})
        self.client = app.test_client()
        self.path = "/korean/vocabulary"

    @patch("server.korean_vocabulary.current_session")
    def test_logged_out_cannot_access_vocabulary(self, session):
        response = self.client.get(self.path)
        self.assertIn("/auth/login/", response.location)
        session.assert_not_called()

    @patch("server.auth._load_user_from_session", return_value=SimpleNamespace(id=USER, email="learner@example.test"))
    @patch("server.korean_vocabulary.current_session")
    @patch("server.korean_vocabulary.step")
    def test_session_phase_csrf_and_answer_visibility(self, step, current, _auth):
        item = {"headword": "기억하다", "meaning": "to remember", "example": {"sentence": "아직도 기억해."},
                "exercise": {"kind": "cloze", "prompt": "아직도 ____.", "alternatives": ["기억해"]}}
        study = {"id": SESSION, "position": 0, "phase": "recall", "items": [item]}
        current.return_value = study
        response = self.client.get(self.path)
        self.assertIn("Recall the English meaning", response.text)
        self.assertNotIn("to remember", response.text)
        self.assertNotIn("아직도 기억해.", response.text)
        token = re.search(r'name="csrf_token" value="([^"]+)"', response.text)[1]
        args = {"action": "reveal", "session_id": SESSION, "position": "0", "phase": "recall", "answer": "remember"}
        self.assertEqual(self.client.post(self.path, data=args).status_code, 403)
        self.assertEqual(self.client.post(self.path, data=args | {"csrf_token": token, "position": "1"}).status_code, 303)
        step.assert_not_called()
        self.assertEqual(self.client.post(self.path, data=args | {"csrf_token": token}).status_code, 303)
        step.assert_called_once_with(study, "reveal", "remember")
        study["phase"] = "production"
        response = self.client.get(self.path)
        self.assertIn("아직도 ____.", response.text)
        self.assertNotIn("아직도 기억해.", response.text)
        self.assertNotIn("기억하다", response.text)
