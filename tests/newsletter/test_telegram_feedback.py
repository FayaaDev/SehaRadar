"""Telegram contract against real PostgreSQL; only Ghost HTTP is simulated."""
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

import httpx
import psycopg
from fastapi.testclient import TestClient

import test_preferences as preferences
from newsletter import assessment, publication, telegram_feedback as telegram
import newsletter.app as app_module
from newsletter.db import connect, initialize
from newsletter.feedback import SEMANTICS_VERSION, write_feedback
from newsletter.preferences import preference_examples


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required")
class TelegramFeedbackTests(unittest.TestCase):
    drop_schema = preferences.PreferenceTests.drop_schema
    story = preferences.PreferenceTests.story
    label = preferences.PreferenceTests.label
    complete = preferences.PreferenceTests.complete
    post_id = "1234567890abcdef12345678"
    other_id = "abcdef1234567890abcdef12"
    chat_id = -5042654924

    def setUp(self):
        preferences.PreferenceTests.setUp(self)
        env = patch.dict(os.environ, {"EPINEWS_TELEGRAM_FEEDBACK_TOKEN": "telegram-test",
            "EPINEWS_TELEGRAM_CHAT_ID": str(self.chat_id), "GHOST_API_URL": "http://ghost:2368",
            "GHOST_PUBLIC_URL": "https://example.test", "GHOST_ADMIN_API_KEY": "a" * 24 + ":" + "b" * 64})
        env.start()
        self.addCleanup(env.stop)
        self.bot = TestClient(app_module.app, headers={"Authorization": "Bearer telegram-test"})
        self.addCleanup(self.bot.close)
        self.posts = []
        self.post_types = {}
        self.calls = []
        self.failure = None
        client = httpx.Client
        transport = httpx.MockTransport(self.ghost)
        mock = patch.object(telegram.httpx, "Client", side_effect=lambda **kwargs: client(transport=transport, **kwargs))
        mock.start()
        self.addCleanup(mock.stop)

    @property
    def path(self):
        return f"/api/telegram/posts/{self.post_id}/feedback"

    def ghost(self, request):
        self.calls.append(request)
        self.assertEqual(request.method, "GET")
        self.assertEqual(request.url.path, "/ghost/api/admin/posts/")
        self.assertTrue(request.headers["authorization"].startswith("Ghost "))
        if self.failure == "timeout":
            raise httpx.ReadTimeout("private-provider-secret", request=request)
        if self.failure == "http":
            return httpx.Response(403, json={"errors": ["private-provider-secret"]})
        if self.failure == "invalid":
            return httpx.Response(200, json={"posts": [None]})
        filter_value = request.url.params["filter"]
        self.assertTrue(filter_value.startswith("type:post+"))
        posts = sorted((post for post in self.posts if self.post_types.get(post["id"], "post") == "post"),
                       key=lambda post: post.get("updated_at", ""), reverse=True)
        if "+id:" in filter_value:
            post_id = filter_value.split("id:", 1)[1].split("+", 1)[0]
            self.assertEqual(filter_value, f"type:post+id:{post_id}+status:[draft,published,scheduled]")
            posts = [post for post in posts if post["id"] == post_id]
        else:
            self.assertEqual(filter_value, "type:post+status:draft")
            self.assertEqual(request.url.params["limit"], "all")
            self.assertEqual(request.url.params["order"], "updated_at desc")
            posts = [post for post in posts if post["status"] == "draft"]
        return httpx.Response(200, json={"posts": posts})

    def managed(self, post_id=None, **changes):
        post_id = post_id or self.post_id
        self.post_types[post_id] = changes.pop("type", "post")
        with connect() as db:
            story = self.story(db)
            db.execute("""INSERT INTO newsletter_publications(story_id,integration_id,ghost_id,ghost_status)
                VALUES (%s,%s,%s,'draft')""", (story["id"], uuid4(), post_id))
        self.posts.append({"id": post_id, "title": "Live edited title", "html": "<p>Live edited body</p>",
                           "status": "draft", "updated_at": "2026-10-15T12:00:00Z", **changes})
        return story

    def payload(self, **changes):
        return {"label": "like", "telegram_user_id": 123, "telegram_chat_id": self.chat_id,
                "callback_id": "callback-1", "message_id": 456, **changes}

    def vote(self, **changes):
        response = self.bot.post(self.path, json=self.payload(**changes))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        self.assertEqual(set(response.json()), {"feedback", "event_id", "replayed"})
        return response.json()

    def test_auth_token_isolation_unset_and_equal_operator_fail_closed(self):
        with TestClient(app_module.app) as anonymous:
            for path in ("/api/telegram/drafts", self.path):
                self.assertEqual(anonymous.get(path).status_code, 401)
                self.assertEqual(self.api.get(path).status_code, 401)
            self.assertEqual(anonymous.post(self.path, json=self.payload()).status_code, 401)
        for path in ("/api/stories", "/api/ghost/posts/" + self.post_id + "/feedback"):
            self.assertEqual(self.bot.get(path).status_code, 401)
        for token in ("", " ", "feedback-test"):
            with patch.dict(os.environ, {"EPINEWS_TELEGRAM_FEEDBACK_TOKEN": token}):
                self.assertEqual(self.bot.get("/api/telegram/drafts").status_code, 503)
                self.assertEqual(self.bot.post(self.path, json=self.payload()).status_code, 503)
        with patch.dict(os.environ, {"APP_TOKEN": ""}):
            self.assertEqual(self.bot.get("/api/telegram/drafts").status_code, 200)
        self.assertEqual(len(self.calls), 1)

    def test_validation_chat_and_bounds(self):
        self.managed()
        for key, values in {"telegram_user_id": [True, "123", 1.5, 0, -1, 9223372036854775808],
                            "telegram_chat_id": [False, str(self.chat_id), 0, 1, -9223372036854775809],
                            "message_id": [True, "456", 0, -1, 9223372036854775808],
                            "callback_id": [True, 123, "", "x" * 129, "a b", "a/b", "a.b", "a\n", "ع"],
                            "label": [True, "private-invalid"]}.items():
            for value in values:
                result = self.bot.post(self.path, json=self.payload(**{key: value}))
                self.assertEqual(result.status_code, 422, result.text)
                self.assertNotIn("private-invalid", result.text)
        for payload in ({}, self.payload(extra="private-invalid")):
            self.assertEqual(self.bot.post(self.path, json=payload).status_code, 422)
        self.assertEqual(self.bot.post(self.path, content="{").status_code, 422)
        for method in (self.bot.get, self.bot.post):
            self.assertEqual(method(self.path.replace(self.post_id, "invalid")).status_code, 422)
        for limit in (0, 21, "invalid"):
            self.assertEqual(self.bot.get(f"/api/telegram/drafts?limit={limit}").status_code, 422)
        self.assertEqual(self.bot.post(self.path, json=self.payload(telegram_chat_id=-9)).status_code, 403)
        for chat in ("invalid", "", "0", "123", "-9223372036854775809"):
            with patch.dict(os.environ, {"EPINEWS_TELEGRAM_CHAT_ID": chat}):
                self.assertEqual(self.bot.post(self.path, json=self.payload()).status_code, 503)
        with patch.dict(os.environ, {"EPINEWS_TELEGRAM_CHAT_ID": "-9"}):
            self.vote(telegram_chat_id=-9)
        configured_chat = os.environ.pop("EPINEWS_TELEGRAM_CHAT_ID")
        try:
            self.vote(callback_id="default-chat")
        finally:
            os.environ["EPINEWS_TELEGRAM_CHAT_ID"] = configured_chat

    def test_signed_bigint_and_callback_boundaries_round_trip(self):
        self.managed()
        for user_id, message_id, chat_id, callback_id in (
                (1, 1, -1, "a"),
                (9223372036854775807, 9223372036854775807, -9223372036854775808, "Az09_-" + "x" * 122)):
            with patch.dict(os.environ, {"EPINEWS_TELEGRAM_CHAT_ID": str(chat_id)}):
                event = self.vote(telegram_user_id=user_id, message_id=message_id,
                                  telegram_chat_id=chat_id, callback_id=callback_id)
            with connect() as db:
                row = db.execute("SELECT * FROM newsletter_feedback_events WHERE id=%s", (event["event_id"],)).fetchone()
            self.assertEqual((row["telegram_user_id"], row["telegram_message_id"], row["telegram_chat_id"],
                              row["telegram_callback_id"]), (user_id, message_id, chat_id, callback_id))
            self.assertIsInstance(row["telegram_user_id"], int)
            self.assertIsInstance(row["telegram_message_id"], int)
            self.assertIsInstance(row["telegram_chat_id"], int)

    def test_live_list_order_limit_managed_only_and_single_shape(self):
        story = self.managed(updated_at="2026-10-15T10:00:00Z")
        newest = self.managed(self.other_id)
        self.managed("c" * 24, type="page")
        self.managed("d" * 24, status="published")
        self.posts.append({**self.posts[0], "id": "e" * 24})
        result = self.bot.get("/api/telegram/drafts?limit=1")
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.headers["cache-control"], "private, no-store")
        self.assertEqual([row["story_id"] for row in result.json()["drafts"]], [newest["id"]])
        result = self.bot.get("/api/telegram/drafts")
        self.assertEqual([row["story_id"] for row in result.json()["drafts"]], [newest["id"], story["id"]])
        single = self.bot.get(self.path)
        self.assertEqual(single.headers["cache-control"], "private, no-store")
        self.assertEqual(single.json(), result.json()["drafts"][1])
        self.assertEqual(single.json(), {"story_id": story["id"], "ghost_post_id": self.post_id,
            "title": "Live edited title", "html": "<p>Live edited body</p>",
            "source_url": story_source(story), "feedback": {"label": None, "event_id": None}})
        self.assertEqual(self.bot.get("/api/telegram/drafts?limit=20").status_code, 200)
        page_path = self.path.replace(self.post_id, "c" * 24)
        self.assertEqual(self.bot.get(page_path).status_code, 404)
        self.assertEqual(self.bot.post(page_path, json=self.payload()).status_code, 404)

    def test_fresh_eligibility_and_ghost_failures_never_write(self):
        self.assertEqual(self.bot.get(self.path).status_code, 404)
        self.assertEqual(self.bot.post(self.path, json=self.payload()).status_code, 404)
        self.managed()
        original = self.posts[0].copy()
        for changes in ({"status": "published"}, {"status": "scheduled"}):
            self.posts[0] = {**original, **changes}
            self.assertEqual(self.bot.get(self.path).status_code, 409)
            self.assertEqual(self.bot.post(self.path, json=self.payload()).status_code, 409)
        for changes in ({"html": None}, {"status": None}, {"title": None}):
            self.posts[0] = {**original, **changes}
            self.assertEqual(self.bot.post(self.path, json=self.payload()).status_code, 502)
        for explicit_type, expected_status in (("post", 200), ("page", 409), (None, 502)):
            with patch.object(publication, "request", return_value=[{**original, "type": explicit_type}]):
                self.assertEqual(self.bot.get(self.path).status_code, expected_status)
                if expected_status != 200:
                    self.assertEqual(self.bot.post(self.path, json=self.payload()).status_code, expected_status)
        self.posts.clear()
        self.assertEqual(self.bot.post(self.path, json=self.payload()).status_code, 404)
        for posts in ([{**original, "id": self.other_id}], [original, original]):
            with patch.object(publication, "request", return_value=posts):
                self.assertEqual(self.bot.post(self.path, json=self.payload()).status_code, 502)
        for failure in ("timeout", "http", "invalid"):
            self.failure = failure
            for response in (self.bot.get("/api/telegram/drafts"), self.bot.get(self.path),
                             self.bot.post(self.path, json=self.payload())):
                self.assertEqual(response.status_code, 502)
                self.assertNotIn("private-provider-secret", response.text)
        with patch.dict(os.environ, {"GHOST_ADMIN_API_KEY": "private-provider-secret"}):
            result = self.bot.post(self.path, json=self.payload())
            self.assertEqual(result.status_code, 502)
            self.assertNotIn("private-provider-secret", result.text)
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_feedback_events").fetchone()["n"], 0)

    def test_shared_semantics_snapshots_predictions_and_append_only(self):
        story = self.managed()
        with connect() as db:
            assessment.freeze_assessment(db, story["id"])
            original = self.complete(db)
            before = {table: db.execute(f"SELECT * FROM {table}").fetchall() for table in
                      ("newsletter_stories", "newsletter_jobs", "newsletter_publications")}
        first = self.vote()
        with connect() as db:
            cutoff = db.execute("SELECT clock_timestamp() AS cutoff").fetchone()["cutoff"]
            examples = preference_examples(db, cutoff=cutoff, semantics_version=SEMANTICS_VERSION)["examples"]
            self.assertEqual([e["event_id"] for e in examples], [first["event_id"]])
            staff = write_feedback(db, story["id"], "ignore", ghost_staff_id="a" * 24)
        self.assertEqual(self.bot.get(self.path).json()["feedback"], staff)
        self.vote(label="ignore", callback_id="callback-2", telegram_user_id=999)
        clear = self.vote(label="clear", callback_id="callback-3")
        self.assertIsNone(clear["feedback"]["label"])
        legacy = self.label(story, "like")["feedback"]
        self.assertEqual(self.bot.get(self.path).json()["feedback"], {"label": None, "event_id": legacy["event_id"]})
        with connect() as db:
            cutoff = db.execute("SELECT clock_timestamp() AS cutoff").fetchone()["cutoff"]
            self.assertEqual(preference_examples(db, cutoff=cutoff, semantics_version=SEMANTICS_VERSION)["examples"], [])
            events = db.execute("SELECT * FROM newsletter_feedback_events ORDER BY id").fetchall()
            self.assertEqual([e["semantics_version"] for e in events], [SEMANTICS_VERSION] * 4 + [None])
            self.assertEqual([e["ghost_staff_id"] for e in events], [None, "a" * 24, None, None, None])
            self.assertEqual([e["telegram_user_id"] for e in events], [123, None, 999, 123, None])
            self.assertEqual(events[0]["telegram_chat_id"], self.chat_id)
            self.assertEqual(events[0]["telegram_message_id"], 456)
            self.assertEqual(events[0]["telegram_callback_id"], "callback-1")
            self.assertEqual(events[0]["telegram_ghost_post_id"], self.post_id)
            self.assertTrue(all(e["prelabel_assessment_id"] == original["id"] for e in events))
            self.assertTrue(all(e["prelabel_prediction"] == events[0]["prelabel_prediction"] for e in events))
            self.assertTrue(all(e["snapshot"] == events[0]["snapshot"] for e in events))
            self.assertEqual(events[0]["snapshot"]["body"], story["body"])
            for table, rows in before.items():
                self.assertEqual(db.execute(f"SELECT * FROM {table}").fetchall(), rows)
            for query in ("UPDATE newsletter_feedback_events SET telegram_user_id=9", "DELETE FROM newsletter_feedback_events"):
                with self.assertRaises(psycopg.errors.RaiseException):
                    db.execute(query)

    def test_delayed_duplicate_returns_original_event_and_current_state_without_ghost(self):
        self.managed()
        first = self.vote()
        latest = self.vote(label="ignore", telegram_user_id=999, callback_id="callback-2")
        self.posts[0]["status"] = "published"
        calls = len(self.calls)
        self.failure = "timeout"
        replay = self.vote()
        self.assertEqual(replay, {"feedback": latest["feedback"], "event_id": first["event_id"], "replayed": True})
        self.assertEqual(len(self.calls), calls)
        self.failure = None
        self.assertEqual(self.bot.post(self.path, json=self.payload(callback_id="fresh")).status_code, 409)
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_feedback_events").fetchone()["n"], 2)

    def test_callback_identity_conflicts(self):
        self.managed()
        first = self.vote()
        for changes in ({"label": "clear"}, {"telegram_user_id": 999}, {"telegram_chat_id": -9}, {"message_id": 999}):
            self.assertEqual(self.bot.post(self.path, json=self.payload(**changes)).status_code, 409)
        self.assertEqual(self.bot.post(self.path.replace(self.post_id, self.other_id), json=self.payload()).status_code, 409)
        self.assertEqual(self.vote()["event_id"], first["event_id"])

    def test_concurrent_duplicate_and_competing_votes_serialize(self):
        self.managed()
        barrier = Barrier(4)

        def submit(payload):
            barrier.wait(timeout=10)
            return self.bot.post(self.path, json=payload)

        payloads = [self.payload(), self.payload(), self.payload(label="ignore", callback_id="second"),
                    self.payload(label="clear", callback_id="third")]
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(submit, payload) for payload in payloads]
            responses = [future.result(timeout=40) for future in futures]
        for response in responses:
            self.assertEqual(response.status_code, 200, response.text)
        duplicates = [response.json() for response in responses[:2]]
        self.assertEqual(duplicates[0]["event_id"], duplicates[1]["event_id"])
        self.assertEqual(sorted(r["replayed"] for r in duplicates), [False, True])
        with connect() as db:
            events = db.execute("SELECT * FROM newsletter_feedback_events ORDER BY id").fetchall()
        self.assertEqual(len(events), 3)
        last = events[-1]
        self.assertEqual(self.bot.get(self.path).json()["feedback"],
                         {"label": None if last["label"] == "clear" else last["label"], "event_id": last["id"]})

    def test_additive_concurrent_initialization_and_unique_callback(self):
        story = self.managed()
        self.label(story, "ignore")
        with connect() as db:
            old = db.execute("SELECT * FROM newsletter_feedback_events").fetchone()
            db.execute("""ALTER TABLE newsletter_feedback_events DROP COLUMN telegram_user_id,
                DROP COLUMN telegram_chat_id, DROP COLUMN telegram_message_id,
                DROP COLUMN telegram_callback_id, DROP COLUMN telegram_ghost_post_id""")
        barrier = Barrier(3)

        def migrate():
            barrier.wait(timeout=10)
            initialize()

        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = [pool.submit(migrate) for _ in range(3)]
            for future in futures:
                future.result(timeout=20)
        with connect() as db:
            self.assertEqual(db.execute("SELECT * FROM newsletter_feedback_events").fetchone(), old)
        self.vote()
        with connect() as db:
            with self.assertRaises(psycopg.errors.UniqueViolation):
                write_feedback(db, story["id"], "clear", telegram_callback_id="callback-1")

    def test_conflicting_concurrent_callbacks_and_failed_write_rollback(self):
        self.managed()
        barrier = Barrier(2)

        def submit(label):
            barrier.wait(timeout=10)
            return self.bot.post(self.path, json=self.payload(label=label))

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(submit, label) for label in ("like", "ignore")]
            responses = [future.result(timeout=40) for future in futures]
        self.assertEqual(sorted(response.status_code for response in responses), [200, 409])
        saved = next(response.json() for response in responses if response.status_code == 200)
        original = telegram.write_feedback

        def failed(*args, **kwargs):
            original(*args, **kwargs)
            raise RuntimeError("rollback")

        with patch.object(telegram, "write_feedback", side_effect=failed):
            with self.assertRaisesRegex(RuntimeError, "rollback"):
                self.bot.post(self.path, json=self.payload(callback_id="rolled-back"))
        self.assertEqual(self.bot.get(self.path).json()["feedback"], saved["feedback"])
        self.assertFalse(self.vote(callback_id="rolled-back")["replayed"])


def story_source(story):
    with connect() as db:
        return db.execute("SELECT source_url FROM newsletter_jobs WHERE id=%s", (story["job_id"],)).fetchone()["source_url"]


if __name__ == "__main__":
    unittest.main()
