from types import SimpleNamespace
import unittest
from unittest.mock import patch

from noah import create_app
from scripts.seed_korean import apply_bori, import_sql, load


WORD = {
    "id": "nikl:배02/명", "kind": "vocabulary", "korean": "배", "english": "boat",
    "category": "Noun", "level": "A", "priority_rank": 2, "frequency_rank": 462,
    "usage_note": None, "examples": [{"korean": "배를 탔어요.", "english": "I took a boat."}],
    "source": {"homonym": "02"}, "status": "due", "last_reviewed_at": None,
}
RESULT = {"items": [WORD], "total": 45, "reviewed": 1, "due": 1, "matches": 42}
PEAR = WORD | {
    "id": "nikl:배03/명", "english": "pear", "source": {"homonym": "03"}, "status": "new",
    "examples": [{"korean": "배를 한 조각 먹었어요.", "english": "I ate a slice of pear."}],
}


class KoreanStudyTests(unittest.TestCase):
    def setUp(self):
        app = create_app({"TESTING": True, "SECRET_KEY": "korean-study-tests"})
        self.client = app.test_client()
        self.database = self.enterContext(patch("server.korean.db.get")).return_value
        self.load_user = self.enterContext(patch("server.auth._load_user_from_session", return_value=None))

    def sign_in(self):
        self.load_user.return_value = SimpleNamespace(id="learner")
        with self.client.session_transaction() as session:
            session["csrf_token"] = "test-csrf"
        self.database.rpc.return_value.execute.return_value.data = RESULT

    def test_learning_pages_require_authentication_and_removed_routes_are_gone(self):
        for path in ("/korean/", "/korean/vocabulary", "/korean/expressions", "/korean/review"):
            self.assertEqual(self.client.get(path).location, f"/auth/login/?next={path}")
        for path in ("/korean/story-builder", "/korean/documents", "/korean/library"):
            self.assertEqual(self.client.get(path).status_code, 404)
        self.database.rpc.assert_not_called()

    def test_default_browse_and_filters(self):
        self.sign_in()
        response = self.client.get("/korean/", query_string={"q": "배", "status": "due", "level": "A", "page": 2})
        self.assertEqual(response.status_code, 200)
        self.assertIn("private, no-store", response.headers["Cache-Control"])
        self.assertIn("<h1>Vocabulary</h1>", response.text)
        self.assertIn('href="/korean/expressions"', response.text)
        self.assertIn("boat", response.text)
        self.assertIn("Hide English", response.text)
        name, query = self.database.rpc.call_args.args
        self.assertEqual(name, "korean_study")
        self.assertEqual((query["p_kind"], query["p_query"], query["p_status"], query["p_level"], query["p_offset"]),
                         ("vocabulary", "배", "due", "A", 40))
        self.assertIsNone(query["p_sort"])

    def test_frequency_sort_and_filter_carry_into_review(self):
        self.sign_in()
        response = self.client.get("/korean/vocabulary?sort=frequency&frequency=500")
        self.assertEqual(response.status_code, 200)
        self.assertIn('name="frequency" value="500"', response.text)
        self.assertIn('title="Survey rank">462', response.text)
        response = self.client.get("/korean/review?kind=vocabulary&start=1&scope=filtered"
                                   "&sort=frequency&frequency=500")
        self.assertEqual(response.status_code, 200)
        query = self.database.rpc.call_args.args[1]
        self.assertEqual((query["p_sort"], query["p_frequency"], query["p_mode"]),
                         ("frequency", "500", "filtered"))

    def test_grouped_entry_expands_all_meanings_and_selects_the_spelling(self):
        self.sign_in()
        group = WORD | {"entry_status": "due", "senses": [WORD, PEAR]}
        self.database.rpc.return_value.execute.return_value.data = RESULT | {"items": [group], "entries": 44}
        response = self.client.get("/korean/vocabulary?q=boat")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.text.count('class="study-row"'), 1)
        self.assertIn('value="entry:vocabulary:배"', response.text)
        self.assertIn('class="study-sense-meaning">pear', response.text)
        self.assertIn("I ate a slice of pear.", response.text)
        self.assertNotIn("<sup>", response.text)

    def test_expressions_share_the_list_and_accept_category(self):
        self.sign_in()
        expression = WORD | {
            "kind": "expression", "category": "grammar", "frequency_rank": 23,
            "source": {"prevalence_count": 327, "prevalence_display": "about 327"},
        }
        self.database.rpc.return_value.execute.return_value.data = RESULT | {"items": [expression]}
        response = self.client.get("/korean/expressions", query_string={"category": "grammar", "frequency": "100+"})
        self.assertIn("<h1>Expressions</h1>", response.text)
        self.assertIn("about 327 clips (Bori)", response.text)
        query = self.database.rpc.call_args.args[1]
        self.assertEqual((query["p_category"], query["p_frequency"]), ("grammar", "100+"))

    def test_bori_overlay_orders_by_clips_across_sources(self):
        items = {item["id"]: item for item in load()}
        apply_bori(list(items.values()), {
            "grammar:nikl:38": {"table": "grammar", "rank": 40, "clips": 300, "display": "300+"},
            "conversation:감사합니다": {"table": "phrases", "rank": 3, "clips": 100, "display": "about 100"},
        })
        self.assertEqual(items["grammar:nikl:38"]["frequency_rank"], 1)
        self.assertEqual(items["conversation:감사합니다"]["frequency_rank"], 2)
        self.assertIsNone(items["grammar:nikl:1"]["frequency_rank"])

    def test_review_configuration_and_selected_production_queue(self):
        self.sign_in()
        self.assertIn("Due, then new", self.client.get("/korean/review").text)
        self.database.rpc.assert_not_called()
        response = self.client.get("/korean/review", query_string={
            "start": 1, "scope": "selected", "kind": "vocabulary", "direction": "production",
            "item": [WORD["id"], WORD["id"]],
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn('data-direction="production"', response.text)
        self.assertIn('id="card-reveal"', response.text)
        query = self.database.rpc.call_args.args[1]
        self.assertEqual((query["p_ids"], query["p_mode"], query["p_direction"]),
                         ([WORD["id"]], "filtered", "production"))
        self.assertIn('id="card-context-example" lang="ko" hidden', response.text)
        self.assertIn("<summary>Other meanings</summary>", response.text)

    def test_rating_uses_csrf_and_handles_stale_cards(self):
        self.sign_in()
        payload = {"item": WORD["id"], "direction": "recognition", "rating": "good", "expected": None}
        self.assertEqual(self.client.post("/korean/review/rate", json=payload).status_code, 403)
        self.database.rpc.assert_not_called()
        headers = {"X-CSRF-Token": "test-csrf"}
        invalid = self.client.post("/korean/review/rate", json=payload | {"expected": "junk"}, headers=headers)
        self.assertEqual(invalid.status_code, 400)
        self.database.rpc.return_value.execute.return_value.data = True
        self.assertEqual(self.client.post("/korean/review/rate", json=payload, headers=headers).json, {"saved": True})
        self.database.rpc.assert_called_once_with("korean_rate", {
            "p_item": WORD["id"], "p_direction": "recognition", "p_rating": "good", "p_expected": None,
        })
        self.database.rpc.return_value.execute.return_value.data = False
        self.assertEqual(self.client.post("/korean/review/rate", json=payload, headers=headers).status_code, 409)

    def test_seed_uses_official_ids_and_preserves_homonyms(self):
        rows = load()
        vocabulary = [item for item in rows if item["kind"] == "vocabulary"]
        self.assertEqual(len(vocabulary), 5965)
        boat = next(item for item in vocabulary if item["id"] == "nikl:배02/명")
        pear = next(item for item in vocabulary if item["id"] == "nikl:배03/명")
        self.assertEqual(boat["korean"], pear["korean"])
        self.assertNotEqual(boat["english"], pear["english"])
        seed = "\n".join(import_sql(rows))
        self.assertIn("on conflict (id) do update", seed)
        self.assertNotIn("korean_progress", seed)
