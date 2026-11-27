import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from flask import session

from noah import create_app
from server.auth import SESSION_USER_EMAIL_KEY, SESSION_USER_ID_KEY


OWNER = "00000000-0000-4000-8000-000000000001"
READER = "00000000-0000-4000-8000-000000000002"
OTHER = "00000000-0000-4000-8000-000000000003"
SHARED = {
    "id": 1,
    "title": "Private article",
    "canonical_url": "private-article",
    "content": "Only selected readers can see this.",
    "public": False,
    "listed": False,
    "reader_ids": [READER],
}


class WritingSharingTests(unittest.TestCase):
    def setUp(self):
        app = create_app({"TESTING": True, "SECRET_KEY": "writing-tests", "SESSION_COOKIE_SECURE": False})
        self.client = app.test_client()
        self.addCleanup(patch.stopall)
        patch.dict(os.environ, {"SUPABASE_ADMIN_EMAILS": "owner@example.test"}).start()
        patch("server.auth._load_user_from_session", side_effect=lambda: (
            SimpleNamespace(id=session[SESSION_USER_ID_KEY]) if SESSION_USER_ID_KEY in session else None
        )).start()
        self.public = patch("server.writing.db.get").start().return_value.table.return_value
        self.service = patch("server.writing.db.get_service").start().return_value
        self.articles = self.service.table.return_value
        self.service.auth.admin.list_users.return_value = [
            SimpleNamespace(id=READER, email="reader@example.test"),
        ]

    def sign_in(self, account, email="reader@example.test"):
        with self.client.session_transaction() as browser_session:
            browser_session[SESSION_USER_ID_KEY] = account
            browser_session[SESSION_USER_EMAIL_KEY] = email
            browser_session["csrf_token"] = "writing-csrf"

    def test_shared_article_uses_the_signed_in_account_on_both_urls(self):
        public_query = self.public.select.return_value.eq.return_value
        public_query.eq.return_value.limit.return_value.execute.return_value.data = []
        private_query = self.articles.select.return_value.eq.return_value

        def only_matching_recipients(_column, readers):
            query = private_query.contains.return_value
            query.eq.return_value.limit.return_value.execute.return_value.data = (
                [SHARED] if readers == [READER] else []
            )
            return query

        private_query.contains.side_effect = only_matching_recipients
        path = "/writing/private-article/"
        anonymous = self.client.get(path)
        self.assertEqual(anonymous.status_code, 404)
        self.assertIn("/auth/login/?next=" + path, anonymous.text)
        self.assertNotIn(SHARED["title"], anonymous.text)
        private_query.contains.assert_not_called()

        self.sign_in(OTHER)
        self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.client.get("/writing/1/").status_code, 404)

        self.sign_in(READER)
        self.assertEqual(self.client.get("/writing/1/").location, path)
        article = self.client.get(path)
        self.assertIn(SHARED["content"], article.text)
        self.assertIn("no-store", article.headers["Cache-Control"])
        self.assertNotIn("/writing/1/edit/", article.text)
        self.assertEqual(self.client.get("/writing/1/edit/").status_code, 403)

    def test_draft_is_readable_only_by_the_admin(self):
        public_query = self.public.select.return_value.eq.return_value
        public_query.eq.return_value.limit.return_value.execute.return_value.data = []
        service_query = self.articles.select.return_value
        by_field = service_query.eq.return_value
        by_field.contains.return_value.eq.return_value.limit.return_value.execute.return_value.data = []
        draft = SHARED | {"reader_ids": []}
        by_field.limit.return_value.execute.return_value.data = [draft]

        urls = ("/writing/1/", "/writing/private-article/")
        for url in urls:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 404)
            self.assertNotIn(draft["content"], response.text)
            self.assertIsNone(response.location)

        self.sign_in(READER)
        for url in urls:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 404)
            self.assertNotIn(draft["content"], response.text)
            self.assertIsNone(response.location)

        self.sign_in(OWNER, "owner@example.test")
        draft_page = self.client.get(urls[0], follow_redirects=True)
        self.assertEqual(draft_page.status_code, 200)
        self.assertIn(draft["content"], draft_page.text)
        self.assertIn("no-store", draft_page.headers["Cache-Control"])

    def test_admin_can_select_readers_and_clear_them_when_making_a_draft(self):
        self.sign_in(OWNER, "owner@example.test")
        query = self.articles.select.return_value.eq.return_value.limit.return_value
        query.execute.return_value.data = [SHARED]
        self.articles.insert.return_value.execute.return_value.data = [SHARED]
        self.articles.update.return_value.eq.return_value.execute.return_value.data = [SHARED]
        form = {
            "csrf_token": "writing-csrf", "title": "Private article",
            "content": "Only selected readers can see this.", "visibility": "shared",
        }
        with self.subTest("existing recipients are shown when editing"):
            self.assertIn(f'value="{READER}" checked', self.client.get("/writing/1/edit/").text)
        with self.subTest("sharing requires an existing account"):
            self.assertEqual(self.client.post("/writing/new/", data=form).status_code, 422)
            self.assertEqual(self.client.post("/writing/new/", data=form | {"reader_ids": OTHER}).status_code, 422)
            self.articles.insert.assert_not_called()
        response = self.client.post("/writing/new/", data=form | {"reader_ids": READER})
        self.assertEqual(response.status_code, 303)
        inserted = self.articles.insert.call_args.args[0]
        self.assertEqual((inserted["public"], inserted["listed"], inserted["reader_ids"]), (False, False, [READER]))

        response = self.client.post("/writing/1/edit/", data=form | {"visibility": "draft", "reader_ids": READER})
        self.assertEqual(response.status_code, 303)
        updated = self.articles.update.call_args.args[0]
        self.assertEqual((updated["public"], updated["listed"], updated["reader_ids"]), (False, False, []))

    def test_regular_users_cannot_open_or_submit_edit_and_delete_forms(self):
        paths = ("/writing/1/edit/", "/writing/1/delete/")
        for path in paths:
            self.assertEqual(self.client.get(path).location, f"/auth/login/?next={path}")
        self.sign_in(READER)
        for path in paths:
            self.assertEqual(self.client.get(path).status_code, 403)
            self.assertEqual(self.client.post(path, data={"csrf_token": "writing-csrf"}).status_code, 403)
        self.articles.update.assert_not_called()
        self.articles.delete.assert_not_called()

    def test_admin_deletes_only_with_a_confirmed_post(self):
        self.sign_in(OWNER, "owner@example.test")
        path = "/writing/1/delete/"
        lookup = self.articles.select.return_value.eq.return_value.limit.return_value
        lookup.execute.return_value.data = [SHARED]
        response = self.client.get(path)
        self.assertIn(SHARED["title"], response.text)
        self.assertIn("Permanently delete", response.text)
        self.assertEqual(self.client.post(path).status_code, 403)
        self.articles.delete.assert_not_called()

        delete = self.articles.delete.return_value
        delete.eq.return_value.execute.return_value.data = [SHARED]
        response = self.client.post(path, data={"csrf_token": "writing-csrf"})
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.location, "/writing/manage/")
        delete.eq.assert_called_once_with("id", 1)

        delete.eq.return_value.execute.return_value.data = []
        self.assertEqual(self.client.post(path, data={"csrf_token": "writing-csrf"}).status_code, 404)
