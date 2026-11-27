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
