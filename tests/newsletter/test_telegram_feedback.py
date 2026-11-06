"""Telegram contract against real PostgreSQL; only Ghost HTTP is simulated."""
import json
import asyncio
import os
import sqlite3
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from threading import Barrier
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace as NS
from uuid import uuid4

import httpx
import psycopg
from fastapi.testclient import TestClient

import test_preferences as preferences
from newsletter import assessment, draft_actions, publication, telegram_feedback as telegram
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
        self.pages_failure = None
        self.put_failure = None
        self.put_response = None
        self.before_put = None
        self.delete_failure = None
        self.before_delete = None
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
        self.assertTrue(request.headers["authorization"].startswith("Ghost "))
        if request.method == "DELETE":
            self.assertEqual(request.url.path, f"/ghost/api/admin/posts/{self.post_id}/")
            self.assertEqual(request.content, b"")
            if self.before_delete:
                self.before_delete()
            if self.delete_failure == "reject":
                return httpx.Response(403, json={"errors": ["private-provider-secret"]})
            if self.delete_failure == "timeout-before":
                raise httpx.ReadTimeout("private-provider-secret", request=request)
            self.posts[:] = [post for post in self.posts if post["id"] != self.post_id]
            if self.delete_failure == "timeout-after":
                raise httpx.ReadTimeout("private-provider-secret", request=request)
            return httpx.Response(204)
        if request.method == "PUT":
            self.assertEqual(request.url.path, f"/ghost/api/admin/posts/{self.post_id}/")
            payload = json.loads(request.content)
            self.assertEqual(len(payload["posts"]), 1)
            update = payload["posts"][0]
            expected_params = {"save_revision": "true"}
            expected_keys = {"status", "updated_at", "published_at"}
            if "lexical" in update:
                expected_params["formats"] = "html,lexical"
                expected_keys.add("lexical")
            self.assertEqual(dict(request.url.params), expected_params)
            self.assertEqual(set(update), expected_keys)
            self.assertEqual(update["status"], "published")
            timestamp = datetime.fromisoformat(update["published_at"])
            self.assertEqual(timestamp.utcoffset(), timedelta(0))
            self.assertEqual(timestamp.isoformat(), update["published_at"])
            post = next(post for post in self.posts if post["id"] == self.post_id)
            if self.before_put:
                self.before_put(post)
            if update["updated_at"] != post["updated_at"]:
                return httpx.Response(409, json={"errors": ["UpdateCollisionError"]})
            if self.put_failure == "reject":
                return httpx.Response(403, json={"errors": ["private-provider-secret"]})
            if self.put_failure == "timeout-before":
                raise httpx.ReadTimeout("private-provider-secret", request=request)
            if self.put_failure == "server":
                return httpx.Response(503, json={"errors": ["private-provider-secret"]})
            post.update(status="published", updated_at="2026-10-15T13:00:00Z", published_at=update["published_at"])
            if "lexical" in update:
                post["lexical"] = update["lexical"]
            if self.put_failure == "timeout-after":
                raise httpx.ReadTimeout("private-provider-secret", request=request)
            if self.put_response is not None:
                return httpx.Response(200, json=self.put_response)
            return httpx.Response(200, json={"posts": [post.copy()]})
        self.assertEqual(request.method, "GET")
        resource = request.url.path.rsplit("/", 2)[-2]
        self.assertIn(resource, ("posts", "pages"))
        self.assertEqual(request.url.path, f"/ghost/api/admin/{resource}/")
        if resource == "pages" and self.pages_failure:
            if self.pages_failure == "timeout":
                raise httpx.ReadTimeout("private-provider-secret", request=request)
            if self.pages_failure == "http":
                return httpx.Response(403, json={"errors": ["private-provider-secret"]})
            return httpx.Response(200, json={"pages": [None]})
        if self.failure == "timeout":
            raise httpx.ReadTimeout("private-provider-secret", request=request)
        if self.failure == "http":
            return httpx.Response(403, json={"errors": ["private-provider-secret"]})
        if self.failure == "invalid":
            return httpx.Response(200, json={"posts": [None]})
        filter_value = request.url.params["filter"]
        kind = "page" if resource == "pages" else "post"
        self.assertTrue(filter_value.startswith(f"type:{kind}+"))
        posts = sorted((post for post in self.posts if self.post_types.get(post["id"], "post") == kind),
                       key=lambda post: post.get("updated_at", ""), reverse=True)
        if "+id:" in filter_value:
            post_id = filter_value.split("id:", 1)[1].split("+", 1)[0]
            self.assertIn(filter_value, (f"type:{kind}+id:{post_id}+status:[draft,published,scheduled,sent]",
                                        f"type:post+id:{post_id}+status:[draft,published,scheduled]"))
            posts = [post for post in posts if post["id"] == post_id]
        else:
            self.assertEqual(filter_value, "type:post+status:draft")
            self.assertEqual(request.url.params["limit"], "all")
            self.assertEqual(request.url.params["order"], "updated_at desc")
            posts = [post for post in posts if post["status"] == "draft"]
        return httpx.Response(200, json={resource: posts})

    def managed(self, post_id=None, *, story=None, **changes):
        post_id = post_id or self.post_id
        self.post_types[post_id] = changes.pop("type", "post")
        with connect() as db:
            story = story or self.story(db)
            db.execute("""INSERT INTO newsletter_publications(story_id,integration_id,ghost_id,ghost_status)
                VALUES (%s,%s,%s,'draft')""", (story["id"], uuid4(), post_id))
        self.posts.append({"id": post_id, "title": "Live edited title", "html": "<p>Live edited body</p>",
                           "status": "draft", "updated_at": "2026-10-15T12:00:00Z",
                           "url": f"https://example.test/news-{post_id}/", **changes})
        return story

    def payload(self, **changes):
        return {"label": "like", "telegram_user_id": 123, "telegram_chat_id": self.chat_id,
                "callback_id": "callback-1", "message_id": 456, **changes}

    def vote(self, **changes):
        response = self.bot.post(self.path, json=self.payload(**changes))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        self.assertEqual(set(response.json()), {"feedback", "event_id", "replayed", "action"})
        return response.json()

    @property
    def publish_path(self):
        return f"/api/telegram/posts/{self.post_id}/publish"

    def publish_payload(self, **changes):
        return {key: value for key, value in self.payload(**changes).items() if key != "label"}

    def publish(self, **changes):
        return self.bot.post(self.publish_path, json=self.publish_payload(**changes))

    def publication_rows(self):
        with connect() as db:
            return db.execute("SELECT * FROM newsletter_telegram_publications ORDER BY ghost_post_id").fetchall()

    def puts(self):
        return [call for call in self.calls if call.method == "PUT"]

    def assert_published(self, response):
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        self.assertEqual(response.json(), {"ghost_post_id": self.post_id, "status": "published",
                                          "url": self.posts[0]["url"]})

    def test_publish_current_timestamp_preserves_editorial_content_and_backend_state(self):
        story = self.managed(title="Human edited title", html="<p>Human edits <strong>stay</strong></p>",
                             tags=[{"name": "human tag"}], custom_excerpt="Human excerpt",
                             published_at="2099-01-02T00:00:00Z")
        original = self.posts[0].copy()
        tables = ("newsletter_stories", "newsletter_jobs", "newsletter_publications", "newsletter_feedback_events")
        with connect() as db:
            db.execute("UPDATE newsletter_jobs SET source_published_at=%s WHERE id=%s",
                       (date(2099, 1, 2), story["job_id"]))
            before = {table: db.execute(f"SELECT * FROM {table}").fetchall() for table in tables}
        started = datetime.now(timezone.utc)
        self.assert_published(self.publish())
        published_at = self.posts[0]["published_at"]
        self.assertLessEqual(started, datetime.fromisoformat(published_at))
        self.assertLessEqual(datetime.fromisoformat(published_at), datetime.now(timezone.utc))
        self.assertEqual({key: value for key, value in self.posts[0].items() if key not in ("status", "updated_at", "published_at")},
                         {key: value for key, value in original.items() if key not in ("status", "updated_at", "published_at")})
        self.assertEqual(len(self.puts()), 1)
        row, = self.publication_rows()
        self.assertEqual((row["ghost_post_id"], row["callback_id"], row["telegram_user_id"],
                          row["telegram_chat_id"], row["message_id"]),
                         (self.post_id, "callback-1", 123, self.chat_id, 456))
        self.assertEqual(row["result"], self.publish().json())
        self.assertEqual(self.posts[0]["published_at"], published_at)
        self.assertEqual(len(self.puts()), 1)
        with connect() as db:
            for table in tables:
                self.assertEqual(db.execute(f"SELECT * FROM {table}").fetchall(), before[table])

    def test_publish_requires_current_managed_draft_post(self):
        self.assertEqual(self.publish().status_code, 404)
        self.posts.append({"id": self.post_id, "status": "draft"})
        self.assertEqual(self.publish().status_code, 404)
        self.posts.clear()
        self.managed()
        original = self.posts[0].copy()
        for status in ("published", "scheduled"):
            with self.subTest(status=status):
                self.posts[0] = {**original, "status": status}
                self.assertEqual(self.publish().status_code, 409)
        self.posts[0] = original.copy()
        self.post_types[self.post_id] = "page"
        self.assertEqual(self.publish().status_code, 404)
        self.post_types[self.post_id] = "post"
        self.posts[0]["type"] = "page"
        self.assertEqual(self.publish().status_code, 409)
        self.posts[0] = original.copy()
        for timestamp in (None, "", 123):
            self.posts[0] = {**original, "updated_at": timestamp}
            self.assertEqual(self.publish().status_code, 502)
        self.posts[0] = original.copy()
        for failure in ("timeout", "http", "invalid"):
            self.failure = failure
            response = self.publish()
            self.assertEqual(response.status_code, 502)
            self.assertNotIn("private-provider-secret", response.text)
        self.failure = None
        for posts in ([{**original, "id": self.other_id}], [original, original]):
            with patch.object(publication, "request", return_value=posts):
                self.assertEqual(self.publish().status_code, 502)
        self.posts.clear()
        self.assertEqual(self.publish().status_code, 404)
        self.assertEqual(self.puts(), [])
        self.assertEqual(self.publication_rows(), [])

    def test_publish_auth_chat_and_strict_input_validation(self):
        with TestClient(app_module.app) as anonymous:
            self.assertEqual(anonymous.post(self.publish_path, json=self.publish_payload()).status_code, 401)
        self.assertEqual(self.api.post(self.publish_path, json=self.publish_payload()).status_code, 401)
        for token in ("", " ", "feedback-test"):
            with patch.dict(os.environ, {"EPINEWS_TELEGRAM_FEEDBACK_TOKEN": token}):
                self.assertEqual(self.publish().status_code, 503)
        for key, values in {"telegram_user_id": [True, "123", 0, -1, 2**63],
                            "telegram_chat_id": [False, str(self.chat_id), 0, 1, -2**63-1],
                            "message_id": [True, "456", 0, -1, 2**63],
                            "callback_id": [True, 123, "", "x" * 129, "a b", "a/b", "a\n"]}.items():
            for value in values:
                with self.subTest(key=key, value=value):
                    self.assertEqual(self.publish(**{key: value}).status_code, 422)
        for payload in ({}, {**self.publish_payload(), "label": "like"},
                        {**self.publish_payload(), "status": "published"}):
            self.assertEqual(self.bot.post(self.publish_path, json=payload).status_code, 422)
        self.assertEqual(self.bot.post(self.publish_path, content="{").status_code, 422)
        self.assertEqual(self.bot.post(self.publish_path.replace(self.post_id, "invalid"),
                                       json=self.publish_payload()).status_code, 422)
        self.assertEqual(self.publish(telegram_chat_id=-9).status_code, 403)
        for chat in ("invalid", "", "0", "123", str(-2**63-1)):
            with patch.dict(os.environ, {"EPINEWS_TELEGRAM_CHAT_ID": chat}):
                self.assertEqual(self.publish().status_code, 503)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.publication_rows(), [])

    def test_publish_duplicate_and_concurrent_clicks_only_write_once(self):
        self.managed()
        barrier = Barrier(4)

        def submit(callback):
            barrier.wait(timeout=10)
            return self.publish(callback_id=callback)

        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(submit, callback) for callback in ("same", "same", "second", "third")]
            for future in futures:
                self.assert_published(future.result(timeout=40))
        self.assert_published(self.publish(callback_id="same"))
        self.assertEqual(len(self.puts()), 1)
        self.assertEqual(len(self.publication_rows()), 1)

    def test_publish_uncertain_mutation_commits_barrier_and_reconciles_without_write(self):
        self.managed()

        def check_barrier(post):
            row, = self.publication_rows()  # Separate connection observes it before Ghost mutates.
            self.assertEqual(row["callback_id"], "callback-1")
            self.assertIsNone(row["result"])

        self.before_put = check_barrier
        self.put_failure = "timeout-after"
        response = self.publish()
        self.assertEqual(response.status_code, 502, response.text)
        self.assertNotIn("private-provider-secret", response.text)
        self.assertIsNone(self.publication_rows()[0]["result"])
        published_at = self.posts[0]["published_at"]
        initialize()
        self.assert_published(self.publish())
        self.assert_published(self.publish(callback_id="new-click", telegram_user_id=999))
        self.assertEqual(len(self.puts()), 1)
        self.assertEqual(self.publication_rows()[0]["result"], self.publish().json())
        self.assertEqual(self.posts[0]["published_at"], published_at)

    def test_publish_uncertain_without_publication_never_repeats_put(self):
        self.managed()
        for failure in ("timeout-before", "server"):
            with self.subTest(failure=failure):
                self.put_failure = failure
                with connect() as db:
                    db.execute("DELETE FROM newsletter_telegram_publications")
                self.assertEqual(self.publish().status_code, 502)
                row, = self.publication_rows()
                self.assertIsNone(row["result"])
                count = len(self.puts())
                self.put_failure = None
                self.assertEqual(self.publish().status_code, 409)
                self.assertEqual(self.publish(callback_id="another-click").status_code, 409)
                self.assertEqual(len(self.puts()), count)
                self.assertEqual(self.posts[0]["status"], "draft")

    def test_publish_definitive_rejection_and_updated_at_collision_allow_retry(self):
        self.managed()
        self.put_failure = "reject"
        response = self.publish()
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("private-provider-secret", response.text)
        self.assertEqual(self.publication_rows(), [])
        self.put_failure = None

        def edit(post):
            post.update(title="New concurrent edit", html="<p>Concurrent body</p>",
                        updated_at="2026-10-15T12:30:00Z")

        self.before_put = edit
        self.assertEqual(self.publish().status_code, 502)
        self.assertEqual(self.publication_rows(), [])
        self.assertEqual(self.posts[0]["status"], "draft")
        self.before_put = None
        self.assert_published(self.publish())
        self.assertEqual(self.posts[0]["title"], "New concurrent edit")
        self.assertEqual(self.posts[0]["html"], "<p>Concurrent body</p>")
        self.assertEqual(json.loads(self.puts()[-1].content)["posts"][0]["updated_at"], "2026-10-15T12:30:00Z")
        self.assertEqual(len(self.puts()), 3)

    def test_publish_invalid_url_or_malformed_response_cannot_report_success(self):
        self.managed()
        original = self.posts[0].copy()
        invalid_urls = (None, "", "https://wrong.test/news/", "http://example.test/news/",
                        "//example.test/news/", "javascript:alert(1)", "https://user@example.test/news/",
                        "https://example.test/a b", "https://example.test/" + "x" * 2048)
        malformed = ({}, {"posts": None}, {"posts": []}, {"posts": [None]},
                     {"posts": [original, original]}, {"posts": [{**original, "status": "draft"}]},
                     {"posts": [{**original, "id": self.other_id, "status": "published"}]})
        responses = [{"posts": [{**original, "status": "published", "url": url}]} for url in invalid_urls]
        for body in (*responses, *malformed):
            with self.subTest(body=body):
                with connect() as db:
                    db.execute("DELETE FROM newsletter_telegram_publications")
                self.posts[0] = original.copy()
                self.put_response = body
                response = self.publish()
                self.assertEqual(response.status_code, 502, response.text)
                self.assertIsNone(self.publication_rows()[0]["result"])
                count = len(self.puts())
                # A published status without a usable canonical URL cannot reconcile either.
                self.posts[0]["url"] = "https://wrong.test/news/"
                self.assertEqual(self.publish().status_code, 502)
                self.assertEqual(len(self.puts()), count)
                self.assertIsNone(self.publication_rows()[0]["result"])

    def test_publish_numeric_url_returns_controlled_failure_with_durable_barrier(self):
        self.managed()
        self.put_response = {"posts": [{**self.posts[0], "status": "published", "url": 123}]}
        with TestClient(app_module.app, headers={"Authorization": "Bearer telegram-test"},
                        raise_server_exceptions=False) as bot:
            response = bot.post(self.publish_path, json=self.publish_payload())
        self.assertEqual(len(self.puts()), 1)
        self.assertIsNone(self.publication_rows()[0]["result"])
        self.assertEqual(response.status_code, 502, response.text)

    def test_publish_callback_identity_conflicts_before_ghost_read(self):
        self.managed()
        self.managed(self.other_id)
        self.assert_published(self.publish())
        calls = len(self.calls)
        self.failure = "timeout"
        for changes in ({"telegram_user_id": 999}, {"message_id": 999}):
            self.assertEqual(self.publish(**changes).status_code, 409)
        with patch.dict(os.environ, {"EPINEWS_TELEGRAM_CHAT_ID": "-9"}):
            self.assertEqual(self.publish(telegram_chat_id=-9).status_code, 409)
        self.assertEqual(self.bot.post(self.publish_path.replace(self.post_id, self.other_id),
                                       json=self.publish_payload()).status_code, 409)
        self.assertEqual(len(self.calls), calls)
        self.assertEqual(len(self.puts()), 1)

    def test_publish_additive_schema_and_results_survive_reinitialization(self):
        story = self.managed()
        self.label(story, "ignore")
        with connect() as db:
            before = db.execute("SELECT * FROM newsletter_feedback_events").fetchall()
            db.execute("DROP TABLE newsletter_telegram_publications")
        initialize()
        self.assertEqual(self.publication_rows(), [])
        self.assert_published(self.publish())
        saved = self.publication_rows()
        barrier = Barrier(3)

        def migrate():
            barrier.wait(timeout=10)
            initialize()

        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = [pool.submit(migrate) for _ in range(3)]
            for future in futures:
                future.result(timeout=30)
        self.assertEqual(self.publication_rows(), saved)
        with connect() as db:
            self.assertEqual(db.execute("SELECT * FROM newsletter_feedback_events").fetchall(), before)
            for post_id, callback in ((self.post_id, "new"), (self.other_id, "callback-1")):
                with self.assertRaises(psycopg.errors.UniqueViolation):
                    db.execute("""INSERT INTO newsletter_telegram_publications
                        (ghost_post_id,callback_id,telegram_user_id,telegram_chat_id,message_id)
                        VALUES (%s,%s,123,%s,456)""", (post_id, callback, self.chat_id))
        self.assert_published(self.publish())
        self.assertEqual(len(self.puts()), 1)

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
            self.vote(telegram_chat_id=-9, label="clear")
        configured_chat = os.environ.pop("EPINEWS_TELEGRAM_CHAT_ID")
        try:
            self.vote(callback_id="default-chat", label="clear")
        finally:
            os.environ["EPINEWS_TELEGRAM_CHAT_ID"] = configured_chat

    def test_signed_bigint_and_callback_boundaries_round_trip(self):
        self.managed()
        for user_id, message_id, chat_id, callback_id in (
                (1, 1, -1, "a"),
                (9223372036854775807, 9223372036854775807, -9223372036854775808, "Az09_-" + "x" * 122)):
            with patch.dict(os.environ, {"EPINEWS_TELEGRAM_CHAT_ID": str(chat_id)}):
                event = self.vote(telegram_user_id=user_id, message_id=message_id,
                                  telegram_chat_id=chat_id, callback_id=callback_id, label="clear")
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
            "source_url": story_source(story), "feedback": {"label": None, "event_id": None}, "action": None})
        self.assertEqual(self.bot.get("/api/telegram/drafts?limit=20").status_code, 200)
        page_path = self.path.replace(self.post_id, "c" * 24)
        self.assertEqual(self.bot.get(page_path).status_code, 404)
        self.assertEqual(self.bot.post(page_path, json=self.payload()).status_code, 404)

    def test_draft_list_excludes_historical_shared_votes_without_actions_and_preserves_history(self):
        for index, (provenance, label) in enumerate(
                (source, label) for source in ("staff", "telegram") for label in ("like", "ignore")):
            post_id = f"{index + 1:024x}"
            story = self.managed(post_id)
            with connect() as db:
                identity = {"ghost_staff_id": "a" * 24} if provenance == "staff" else {
                    "telegram_user_id": 123, "telegram_chat_id": self.chat_id,
                    "telegram_message_id": 456 + index, "telegram_callback_id": f"historical-{index}",
                    "telegram_ghost_post_id": post_id}
                write_feedback(db, story["id"], label, semantics_version=SEMANTICS_VERSION, **identity)
        tables = ("newsletter_feedback_events", "newsletter_stories", "newsletter_jobs",
                  "newsletter_publications", "newsletter_draft_actions", "newsletter_telegram_publications")
        with connect() as db:
            before = {table: db.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall() for table in tables}
        self.assertEqual(len(before["newsletter_feedback_events"]), 4)
        self.assertEqual(before["newsletter_draft_actions"], [])
        self.assertEqual(before["newsletter_telegram_publications"], [])
        posts = [post.copy() for post in self.posts]
        for limit in (1, 20):
            with self.subTest(limit=limit):
                result = self.bot.get(f"/api/telegram/drafts?limit={limit}")
                self.assertEqual(result.status_code, 200, result.text)
                self.assertEqual(result.headers["cache-control"], "private, no-store")
                self.assertEqual(result.json(), {"drafts": []})
        with connect() as db:
            for table, rows in before.items():
                self.assertEqual(db.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall(), rows)
        self.assertEqual(self.posts, posts)
        self.assertTrue(all(call.method == "GET" for call in self.calls))

    def test_draft_list_filters_current_shared_votes_before_ordered_limit(self):
        older = self.managed("1" * 24, updated_at="2026-10-15T08:00:00Z")
        newest = self.managed("2" * 24, updated_at="2026-10-15T10:00:00Z")
        middle = self.managed("3" * 24, updated_at="2026-10-15T09:00:00Z")
        liked = self.managed("4" * 24, updated_at="2026-10-15T12:00:00Z")
        ignored = self.managed("5" * 24, updated_at="2026-10-15T11:00:00Z")
        with connect() as db:
            for story, previous, current in ((liked, "ignore", "like"), (ignored, "like", "ignore")):
                write_feedback(db, story["id"], previous, ghost_staff_id="a" * 24)
                write_feedback(db, story["id"], current, semantics_version=SEMANTICS_VERSION,
                               telegram_user_id=123)
        for limit, expected in ((1, [newest]), (2, [newest, middle]), (20, [newest, middle, older])):
            with self.subTest(limit=limit):
                result = self.bot.get(f"/api/telegram/drafts?limit={limit}")
                self.assertEqual(result.status_code, 200, result.text)
                self.assertEqual([row["story_id"] for row in result.json()["drafts"]],
                                 [story["id"] for story in expected])

    def test_draft_list_latest_clear_or_mismatched_semantics_is_pending(self):
        story = self.managed()
        for previous in ("like", "ignore"):
            for label, semantics in (("clear", SEMANTICS_VERSION), ("like", None),
                                     ("ignore", "coverage-feedback-v0")):
                with self.subTest(previous=previous, label=label, semantics=semantics):
                    with connect() as db:
                        write_feedback(db, story["id"], previous, ghost_staff_id="a" * 24)
                        event = write_feedback(db, story["id"], label, semantics_version=semantics,
                                               telegram_user_id=123)
                    result = self.bot.get("/api/telegram/drafts?limit=1")
                    self.assertEqual(result.status_code, 200, result.text)
                    rows = result.json()["drafts"]
                    self.assertEqual([row["story_id"] for row in rows], [story["id"]])
                    self.assertEqual(rows[0]["feedback"], {"label": None, "event_id": event["event_id"]})
                    self.assertIsNone(rows[0]["action"])

    def test_fresh_eligibility_and_ghost_failures_never_write(self):
        self.assertEqual(self.bot.get(self.path).status_code, 404)
        self.assertEqual(self.bot.post(self.path, json=self.payload()).status_code, 404)
        self.managed()
        original = self.posts[0].copy()
        for changes in ({"status": "published"}, {"status": "scheduled"}):
            self.posts[0] = {**original, **changes}
            self.assertEqual(self.bot.get(self.path).status_code, 409)
            response = self.bot.post(self.path, json=self.payload())
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.headers.get("X-EpiNews-Error"), "post_not_draft")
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

    def test_card_vote_after_manual_edit_and_publish(self):
        from test_hermes_voting import plugin, Button, Markup, telegram_modules

        self.managed()

        async def request(method, path, payload=None):
            response = self.bot.request(method, path, **({"json": payload} if payload else {}))
            if payload and "statement" in payload:
                self.assertEqual((response.status_code, response.headers.get("X-EpiNews-Error")),
                                 (409, "post_not_draft"))
            if response.status_code != 200:
                raise plugin.BackendRejected(response.status_code, response.headers.get("X-EpiNews-Error"))
            return response.json()

        async def exercise(home):
            backend = AsyncMock(side_effect=request)
            voting = plugin.Voting(home, "https://example.test", backend, Button, Markup)
            actor = NS(id=123, is_bot=False)
            sent = NS(message_id=456, edit_reply_markup=AsyncMock())
            message = NS(chat=NS(id=self.chat_id), message_id=456, sender_chat=None,
                         from_user=NS(id=987, is_bot=True), reply_text=AsyncMock(return_value=sent))
            context = NS(args=[], bot=NS(id=987, get_chat_member=AsyncMock(return_value=NS(status="member"))))
            update = NS(callback_query=None, effective_message=message, effective_user=actor)
            await voting.command(update, context)
            buttons = sent.edit_reply_markup.call_args.kwargs["reply_markup"].inline_keyboard[0]
            self.assertEqual([button.callback_data.rsplit(":", 1)[1] for button in buttons],
                             ["like", "ignore", "statement"])
            self.posts[0].update(title="Edited in Ghost", html="<p>Editorial edits.</p>", status="published")
            edited = self.posts[0].copy()
            for button in buttons[:2]:
                query = NS(data=button.callback_data, id="after-publish", message=message, from_user=actor,
                           answer=AsyncMock(), edit_message_text=AsyncMock())
                update.callback_query = query
                await voting.callback(update, context)
                query.edit_message_text.assert_awaited_once_with(
                    "لم يعد المقال مسودة.", reply_markup=None, parse_mode=None, disable_web_page_preview=True)
            backend.reset_mock()
            message.reply_text.reset_mock()
            message.reply_text.return_value = NS(message_id=457)
            query = NS(data=buttons[2].callback_data, id="stale-statement", message=message,
                       from_user=actor, answer=AsyncMock(), edit_message_text=AsyncMock())
            update.callback_query = query
            with patch.dict(sys.modules, telegram_modules()):
                await voting.callback(update, context)
                query.answer.assert_awaited_once()
                query.edit_message_text.assert_not_awaited()
                message.reply_text.assert_awaited_once()
                self.assertTrue(message.reply_text.call_args.kwargs["reply_markup"].force_reply)
                backend.assert_not_awaited()
                reply = NS(chat=message.chat, message_id=458, from_user=actor, sender_chat=None,
                           text="  Synthetic expert statement  ", edit_date=None, reply_text=AsyncMock(),
                           reply_to_message=NS(message_id=457, chat=message.chat, from_user=message.from_user))
                await voting.statement(NS(message=reply, effective_message=reply, effective_user=actor,
                                          callback_query=None), context)
                backend.assert_not_awaited()
                await voting.statement_tick(context.bot, lambda: True)
                backend.assert_awaited_once_with("POST", self.path, {
                    "telegram_user_id": actor.id, "telegram_chat_id": self.chat_id,
                    "callback_id": "stale-statement", "message_id": 456, "label": "like",
                    "statement": "Synthetic expert statement", "statement_message_id": 458})
                context.bot.send_message = AsyncMock(return_value=NS(message_id=459))
                await voting.source_deliver(context.bot, lambda: True)
                context.bot.send_message.assert_awaited_once_with(
                    chat_id=self.chat_id,
                    text="لم تعد الموافقة متاحة لهذا الطلب؛ لم يُستبدل البيان المحفوظ. تحقّق من حالة المقال في Ghost.",
                    parse_mode=None, disable_web_page_preview=True, reply_to_message_id=458,
                    allow_sending_without_reply=True)
                with sqlite3.connect(voting.database) as db:
                    self.assertEqual(db.execute("SELECT state,statement,reply FROM statement_prompts").fetchall(),
                                     [("done", "Synthetic expert statement", 458)])
                voting = plugin.Voting(home, "https://example.test", backend, Button, Markup)
                await voting.statement_tick(context.bot, lambda: True)
                await voting.source_deliver(context.bot, lambda: True)
                self.assertEqual(backend.await_count, 1)
                self.assertEqual(context.bot.send_message.await_count, 1)
            self.assertEqual(self.posts[0], edited)

        with tempfile.TemporaryDirectory() as home:
            asyncio.run(exercise(home))
        self.assertTrue(all(call.method == "GET" for call in self.calls))
        with connect() as db:
            for table in ("newsletter_feedback_events", "newsletter_draft_actions", "newsletter_telegram_publications"):
                self.assertEqual(db.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"], 0)

    def test_shared_semantics_snapshots_predictions_and_append_only(self):
        with connect() as db:
            story = self.story(db)
            assessment.freeze_assessment(db, story["id"], request_id=uuid4())
            original = self.complete(db)
        self.managed(story=story)
        with connect() as db:
            before = {table: db.execute(f"SELECT * FROM {table}").fetchall() for table in
                      ("newsletter_stories", "newsletter_jobs", "newsletter_publications")}
        first = self.vote()
        with connect() as db:
            cutoff = db.execute("SELECT clock_timestamp() AS cutoff").fetchone()["cutoff"]
            examples = preference_examples(db, cutoff=cutoff, semantics_version=SEMANTICS_VERSION)["examples"]
            self.assertEqual([e["event_id"] for e in examples], [first["event_id"]])
            staff = write_feedback(db, story["id"], "ignore", ghost_staff_id="a" * 24)
        self.assertEqual(first["action"]["status"], "published")
        with connect() as db:
            write_feedback(db, story["id"], "ignore", semantics_version=SEMANTICS_VERSION,
                           telegram_user_id=999)
            write_feedback(db, story["id"], "clear", semantics_version=SEMANTICS_VERSION,
                           telegram_user_id=123)
        legacy = self.label(story, "like")["feedback"]
        with connect() as db:
            from newsletter.feedback import current_feedback
            self.assertEqual(current_feedback(db, story["id"]), {"label": None, "event_id": legacy["event_id"]})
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
        self.assertEqual(self.bot.post(self.path, json=self.payload(label="ignore", callback_id="callback-2")).status_code, 409)
        self.posts[0]["status"] = "published"
        calls = len(self.calls)
        self.failure = "timeout"
        replay = self.vote()
        self.assertEqual(replay, {**first, "replayed": True})
        self.assertEqual(len(self.calls), calls)
        self.failure = None
        self.assertEqual(self.bot.post(self.path, json=self.payload(callback_id="fresh")).status_code, 409)
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_feedback_events").fetchone()["n"], 1)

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

        payloads = [self.payload(), self.payload(), self.payload(label="like", callback_id="second"),
                    self.payload(label="like", callback_id="third")]
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(submit, payload) for payload in payloads]
            responses = [future.result(timeout=40) for future in futures]
        self.assertTrue(all(response.status_code in (200, 409) for response in responses))
        accepted = [response.json() for response in responses if response.status_code == 200]
        self.assertTrue(accepted)
        self.assertEqual(len({row["event_id"] for row in accepted}), 1)
        with connect() as db:
            events = db.execute("SELECT * FROM newsletter_feedback_events ORDER BY id").fetchall()
        self.assertEqual(len(events), 1)
        self.assertEqual(len(self.puts()), 1)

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
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_feedback_events").fetchone()["n"], 1)
        replay = self.bot.post(self.path, json=self.payload(label=saved["feedback"]["label"]))
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertTrue(replay.json()["replayed"])

    def test_vote_publish_commits_feedback_and_action_before_current_timestamp_write(self):
        story = self.managed(tags=[{"name": "Human tag"}], published_at="2019-01-02T00:00:00Z")
        original = self.posts[0].copy()
        with connect() as db:
            db.execute("UPDATE newsletter_jobs SET source_published_at=%s WHERE id=%s",
                       (date(2019, 1, 2), story["job_id"]))
            tables = ("newsletter_jobs", "newsletter_stories", "newsletter_publications")
            snapshots = {table: db.execute(f"SELECT * FROM {table}").fetchall() for table in tables}

        def committed(post):
            with connect() as db:
                row = db.execute("SELECT * FROM newsletter_draft_actions").fetchone()
                event = db.execute("SELECT * FROM newsletter_feedback_events WHERE id=%s",
                                   (row["event_id"],)).fetchone()
            self.assertEqual(row["action"], "publish")
            self.assertEqual(row["result"]["status"], "uncertain")
            self.assertEqual(event["telegram_callback_id"], "callback-1")

        self.before_put = committed
        started = datetime.now(timezone.utc)
        data = self.vote()
        published_at = self.posts[0]["published_at"]
        self.assertLessEqual(started, datetime.fromisoformat(published_at))
        self.assertLessEqual(datetime.fromisoformat(published_at), datetime.now(timezone.utc))
        self.assertEqual(data["action"], {"ghost_post_id": self.post_id, "status": "published", "url": original["url"]})
        self.assertEqual(self.posts[0]["html"], original["html"])
        self.assertEqual(self.posts[0]["title"], original["title"])
        self.assertEqual(self.posts[0]["tags"], original["tags"])
        self.assertEqual(self.vote(), {**data, "replayed": True})
        self.assert_published(self.publish(callback_id="legacy-publish"))
        self.assertEqual(len(self.puts()), 1)
        self.assertEqual(self.publication_rows(), [])
        self.assertEqual(self.posts[0]["published_at"], published_at)
        with connect() as db:
            for table in tables:
                self.assertEqual(db.execute(f"SELECT * FROM {table}").fetchall(), snapshots[table])

    def test_statement_atomic_publication_replay_and_frozen_origin(self):
        body = {"root": {"type": "root", "version": 1, "children": [{"type": "paragraph", "children": []}]}}
        self.managed(lexical=json.dumps(body))
        statement = 'Human <statement> & evidence\nsecond line'

        def committed(post):
            with connect() as db:
                row = db.execute("SELECT * FROM newsletter_draft_actions").fetchone()
                event = db.execute("SELECT * FROM newsletter_feedback_events WHERE id=%s", (row["event_id"],)).fetchone()
                self.assertEqual(row["statement"], statement)
                self.assertEqual(row["statement_message_id"], 789)
                self.assertEqual(event["telegram_message_id"], 456)
                self.assertEqual(event["telegram_callback_id"], "callback-1")
                self.assertEqual(row["result"]["status"], "uncertain")
        self.before_put = committed
        first = self.vote(statement='  ' + statement + '  ', statement_message_id=789)
        self.assertEqual(first["action"]["status"], "published")
        document = json.loads(self.posts[0]["lexical"])
        self.assertEqual(document["root"]["children"][1:], body["root"]["children"])
        self.assertIn('Human &lt;statement&gt; &amp; evidence\nsecond line', document["root"]["children"][0]["html"])
        self.assertTrue(self.vote(statement=statement, statement_message_id=789)["replayed"])
        for changes in ({"statement": "changed", "statement_message_id": 789},
                        {"statement": statement, "statement_message_id": 790}, {}):
            self.assertEqual(self.bot.post(self.path, json=self.payload(**changes)).status_code, 409)
        initialize()
        with connect() as db:
            for sql in ("UPDATE newsletter_draft_actions SET statement='changed'",
                        "UPDATE newsletter_draft_actions SET statement_message_id=790",
                        "DELETE FROM newsletter_draft_actions"):
                with self.assertRaises(psycopg.errors.RaiseException):
                    db.execute(sql)
        self.assertEqual(len(self.puts()), 1)

    def test_statement_uncertainty_requires_matching_card_never_resends(self):
        self.managed(lexical=json.dumps({"root": {"children": []}}))
        self.put_failure = "timeout-after"
        first = self.vote(statement="Evidence")
        self.assertEqual(first["action"]["status"], "uncertain")
        saved = self.posts[0]["lexical"]
        self.posts[0]["lexical"] = json.dumps({"root": {"children": []}})
        self.assertEqual(self.vote(statement="Evidence")["action"]["status"], "uncertain")
        self.posts[0]["lexical"] = saved
        self.assertEqual(self.vote(statement="Evidence")["action"]["status"], "published")
        self.assertEqual(len(self.puts()), 1)

    def test_statement_missing_lexical_and_existing_published_do_not_accept(self):
        self.managed()
        self.assertEqual(self.bot.post(self.path, json=self.payload(statement="Evidence")).status_code, 409)
        self.posts[0].update(status="published", lexical=json.dumps({"root": {"children": []}}))
        self.assertEqual(self.bot.post(self.path, json=self.payload(statement="Evidence")).status_code, 409)
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_feedback_events").fetchone()["n"], 0)
        self.assertEqual(self.puts(), [])

    def test_staff_like_shared_perform_sets_current_timestamp_once(self):
        from newsletter import draft_actions
        story = self.managed(published_at=None)
        with connect() as db:
            db.execute("UPDATE newsletter_jobs SET source_published_at=%s WHERE id=%s",
                       (date(2019, 1, 2), story["job_id"]))
            job = db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (story["job_id"],)).fetchone()
            snapshot = db.execute("SELECT * FROM newsletter_stories WHERE id=%s", (story["id"],)).fetchone()
            event = write_feedback(db, story["id"], "like", ghost_staff_id="a" * 24)
            row = draft_actions.persist_intent(db, self.post_id, event["event_id"], "publish")
        started = datetime.now(timezone.utc)
        with connect() as db:
            result = draft_actions.perform(db, row, self.posts[0].copy())
        published_at = self.posts[0]["published_at"]
        self.assertEqual(result["status"], "published")
        self.assertLessEqual(started, datetime.fromisoformat(published_at))
        self.assertLessEqual(datetime.fromisoformat(published_at), datetime.now(timezone.utc))
        initialize()
        with connect() as db:
            saved = draft_actions.previous_action(db, self.post_id, "publish")
            self.assertEqual(draft_actions.perform(db, saved), result)
            self.assertEqual(db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (story["job_id"],)).fetchone(), job)
            self.assertEqual(db.execute("SELECT * FROM newsletter_stories WHERE id=%s", (story["id"],)).fetchone(), snapshot)
        self.assertEqual(self.posts[0]["published_at"], published_at)
        self.assertEqual(len(self.puts()), 1)

    def test_ignore_delete_204_persists_tombstone_and_replay_never_writes(self):
        story = self.managed()
        with connect() as db:
            tables = ("newsletter_stories", "newsletter_jobs", "newsletter_publications")
            before = {table: db.execute(f"SELECT * FROM {table}").fetchall() for table in tables}

        def committed():
            with connect() as db:
                row = db.execute("SELECT * FROM newsletter_draft_actions").fetchone()
                self.assertEqual(row["action"], "delete")
                self.assertEqual(db.execute("SELECT story_id FROM newsletter_feedback_events WHERE id=%s",
                                           (row["event_id"],)).fetchone()["story_id"], story["id"])

        self.before_delete = committed
        data = self.vote(label="ignore")
        self.assertEqual(data["action"], {"ghost_post_id": self.post_id, "status": "deleted"})
        self.assertEqual(self.posts, [])
        initialize()
        self.assertEqual(self.vote(label="ignore"), {**data, "replayed": True})
        self.assertEqual(self.bot.post(self.path, json=self.payload(callback_id="opposite")).status_code, 409)
        self.assertEqual(self.publish(callback_id="publish-opposite").status_code, 409)
        self.assertEqual([call.method for call in self.calls].count("DELETE"), 1)
        with connect() as db:
            for table in tables:
                self.assertEqual(db.execute(f"SELECT * FROM {table}").fetchall(), before[table])

    def test_uncertain_delete_read_only_reconciliation_and_definite_failure(self):
        self.managed()
        self.delete_failure = "timeout-after"
        data = self.vote(label="ignore")
        self.assertEqual(data["action"]["status"], "uncertain")
        self.assertEqual(data["feedback"]["label"], "ignore")
        self.assertEqual(self.vote(label="ignore")["action"]["status"], "deleted")
        self.assertEqual([call.method for call in self.calls].count("DELETE"), 1)

    def test_uncertain_delete_with_existing_post_never_repeats_or_changes_action(self):
        self.managed()
        self.delete_failure = "timeout-before"
        data = self.vote(label="ignore")
        self.assertEqual(data["action"]["status"], "uncertain")
        self.delete_failure = None
        initialize()
        self.assertEqual(self.vote(label="ignore"), {**data, "replayed": True})
        for status in ("published", "scheduled", "sent"):
            self.posts[0]["status"] = status
            self.assertEqual(self.vote(label="ignore")["action"]["status"], "uncertain")
        self.post_types[self.post_id] = "page"
        calls = len(self.calls)
        self.assertEqual(self.vote(label="ignore")["action"]["status"], "uncertain")
        self.assertEqual([call.url.path for call in self.calls[calls:]],
                         ["/ghost/api/admin/posts/", "/ghost/api/admin/pages/"])
        self.assertEqual(self.publish(callback_id="other").status_code, 409)
        self.assertEqual([call.method for call in self.calls].count("DELETE"), 1)

    def test_delete_absence_requires_successful_posts_and_pages_reads(self):
        self.managed()
        self.delete_failure = "timeout-after"
        first = self.vote(label="ignore")
        self.assertEqual(first["action"]["status"], "uncertain")
        self.assertEqual(self.posts, [])
        for failure in ("timeout", "http", "invalid"):
            self.pages_failure = failure
            replay = self.vote(label="ignore")
            self.assertEqual(replay["action"]["status"], "uncertain")
            self.assertEqual(replay["event_id"], first["event_id"])
        self.pages_failure = None
        self.assertEqual(self.vote(label="ignore")["action"]["status"], "deleted")
        self.assertEqual([call.method for call in self.calls].count("DELETE"), 1)

    def test_draft_reads_include_stored_action_and_lists_exclude_locked_posts(self):
        story = self.managed()
        self.assertIsNone(self.bot.get(self.path).json()["action"])
        self.put_failure = "timeout-before"
        accepted = self.vote()
        self.managed(self.other_id, updated_at="2026-10-15T10:00:00Z")
        calls = len(self.calls)
        single = self.bot.get(self.path)
        self.assertEqual(single.json()["action"], accepted["action"])
        self.assertEqual(len(self.calls), calls + 1)  # The read never reconciles the action.
        listed = self.bot.get("/api/telegram/drafts?limit=1").json()["drafts"]
        self.assertEqual([item["ghost_post_id"] for item in listed], [self.other_id])
        self.assertIsNone(listed[0]["action"])
        with connect() as db:
            db.execute("INSERT INTO newsletter_telegram_announcements(ghost_post_id,story_id) VALUES (%s,%s)",
                       (self.post_id, story["id"]))
        announcement = self.bot.post(f"/api/telegram/announcements/{self.post_id}/claim",
                                     json={"token": "a" * 24})
        self.assertEqual(announcement.status_code, 200, announcement.text)
        self.assertEqual(announcement.json()["draft"]["action"], accepted["action"])
        self.assertEqual(len(self.puts()), 1)

    def test_legacy_action_barrier_is_exposed_and_excluded_from_fresh_drafts(self):
        self.managed()
        self.put_failure = "timeout-before"
        self.assertEqual(self.publish().status_code, 502)
        self.assertEqual(self.bot.get(self.path).json()["action"],
                         {"ghost_post_id": self.post_id, "status": "uncertain"})
        self.assertEqual(self.bot.get("/api/telegram/drafts").json(), {"drafts": []})

    def test_definitive_delete_failure_returns_saved_feedback_and_is_terminal(self):
        self.managed()
        self.delete_failure = "reject"
        data = self.vote(label="ignore")
        self.assertEqual(data["action"]["status"], "failed")
        self.assertEqual(data["feedback"]["label"], "ignore")
        self.delete_failure = None
        self.assertEqual(self.vote(label="ignore"), {**data, "replayed": True})
        self.assertEqual([call.method for call in self.calls].count("DELETE"), 1)

    def test_publication_timeout_and_invalid_response_return_uncertain_saved_vote(self):
        self.managed()
        self.put_failure = "timeout-before"
        data = self.vote()
        self.assertEqual(data["action"]["status"], "uncertain")
        self.put_failure = None
        self.assertEqual(self.vote(), {**data, "replayed": True})
        self.assertEqual(self.publish(callback_id="legacy-replay").json()["status"], "uncertain")
        self.assertEqual(len(self.puts()), 1)

    def test_malformed_vote_publication_response_keeps_feedback_and_reconciles(self):
        self.managed()
        self.put_response = {"posts": [None]}
        first = self.vote()
        self.assertEqual(first["action"]["status"], "uncertain")
        self.assertEqual(first["feedback"]["label"], "like")
        self.assertEqual(self.vote()["action"]["status"], "published")
        self.assertEqual(len(self.puts()), 1)

    def test_definitive_vote_publication_rejection_returns_failed_saved_vote(self):
        self.managed()
        self.put_failure = "reject"
        first = self.vote()
        self.assertEqual(first["action"]["status"], "failed")
        self.put_failure = None
        self.assertEqual(self.vote(), {**first, "replayed": True})
        self.assertEqual(len(self.puts()), 1)

    def test_legacy_publication_barrier_blocks_new_votes_and_preserves_prior_rows(self):
        self.managed()
        self.put_failure = "timeout-before"
        self.assertEqual(self.publish().status_code, 502)
        before = self.publication_rows()
        for label in ("like", "ignore", "clear"):
            response = self.bot.post(self.path, json=self.payload(label=label, callback_id="vote-new"))
            self.assertEqual(response.status_code, 409, response.text)
            self.assertNotIn("X-EpiNews-Error", response.headers)
        self.assertEqual(self.publication_rows(), before)
        self.assertEqual(len(self.puts()), 1)
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_feedback_events").fetchone()["n"], 0)

    def test_historical_callback_replay_and_initialize_never_backfill_action(self):
        story = self.managed()
        with connect() as db:
            event = write_feedback(db, story["id"], "ignore", semantics_version=SEMANTICS_VERSION,
                telegram_user_id=123, telegram_chat_id=self.chat_id, telegram_message_id=456,
                telegram_callback_id="callback-1", telegram_ghost_post_id=self.post_id)
        initialize()
        data = self.vote(label="ignore")
        self.assertEqual(data["event_id"], event["event_id"])
        self.assertTrue(data["replayed"])
        self.assertIsNone(data["action"])
        self.assertEqual(self.calls, [])
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_draft_actions").fetchone()["n"], 0)

    def test_clear_is_feedback_only_and_new_intent_failure_rolls_back_feedback(self):
        from newsletter import draft_actions
        self.managed()
        cleared = self.vote(label="clear")
        self.assertIsNone(cleared["action"])
        self.assertIsNone(cleared["feedback"]["label"])
        with patch.object(draft_actions, "persist_intent", side_effect=RuntimeError("rollback")):
            with self.assertRaisesRegex(RuntimeError, "rollback"):
                self.bot.post(self.path, json=self.payload(callback_id="rolled-back"))
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_feedback_events").fetchone()["n"], 1)
        self.assertFalse(any(call.method != "GET" for call in self.calls))
        self.assertFalse(self.vote(callback_id="rolled-back")["replayed"])

    def test_callback_replay_after_chat_change_still_requires_valid_configuration(self):
        self.managed()
        accepted = self.vote()
        tables = ("newsletter_feedback_events", "newsletter_draft_actions")
        with connect() as db:
            before = {table: db.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall() for table in tables}
        calls = len(self.calls)
        self.failure = "timeout"
        with patch.dict(os.environ, {"EPINEWS_TELEGRAM_CHAT_ID": "-9"}):
            self.assertEqual(self.vote(), {**accepted, "replayed": True})
            fresh = self.bot.post(self.path, json=self.payload(callback_id="former-chat"))
            self.assertEqual(fresh.status_code, 403, fresh.text)
            self.assertEqual(fresh.json(), {"detail": "Telegram chat not allowed"})
        for chat in ("invalid", "", "0", "123", str(-2**63 - 1)):
            with self.subTest(chat=chat), patch.dict(os.environ, {"EPINEWS_TELEGRAM_CHAT_ID": chat}):
                replay = self.bot.post(self.path, json=self.payload())
                self.assertEqual(replay.status_code, 503, replay.text)
                self.assertEqual(replay.json(), {"detail": "Telegram feedback chat unavailable"})
        self.assertEqual(len(self.calls), calls)
        self.assertEqual(len(self.puts()), 1)
        with connect() as db:
            for table in tables:
                self.assertEqual(db.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall(), before[table])

    def test_callback_replay_keeps_original_event_latest_feedback_and_survives_missing_mapping(self):
        story = self.managed()
        accepted = self.vote()
        operator = self.label(story, "ignore")["feedback"]
        self.assertNotEqual(operator["event_id"], accepted["event_id"])
        expected = {**accepted, "replayed": True,
                    "feedback": {"label": None, "event_id": operator["event_id"]}}
        tables = ("newsletter_feedback_events", "newsletter_draft_actions")
        with connect() as db:
            before = {table: db.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall() for table in tables}
        calls = len(self.calls)
        self.failure = "timeout"
        self.assertEqual(self.vote(), expected)
        staff_path = self.path.replace("/api/telegram/", "/api/ghost/")
        staff = self.api.post(staff_path, json={"label": "like", "ghost_staff_id": "a" * 24})
        self.assertEqual(staff.status_code, 200, staff.text)
        self.assertEqual(staff.json(), {"label": "like", "event_id": accepted["event_id"],
                                       "action": accepted["action"]})
        with connect() as db:
            db.execute("UPDATE newsletter_publications SET ghost_id=NULL WHERE story_id=%s", (story["id"],))
        self.assertEqual(self.vote(), expected)
        staff = self.api.post(staff_path, json={"label": "like", "ghost_staff_id": "a" * 24})
        self.assertEqual(staff.status_code, 404, staff.text)
        self.assertEqual(staff.json(), {"detail": "Record not found"})
        fresh = self.bot.post(self.path, json=self.payload(callback_id="missing-mapping"))
        self.assertEqual(fresh.status_code, 404, fresh.text)
        self.assertEqual(fresh.json(), {"detail": "Managed draft not found"})
        self.assertEqual(len(self.calls), calls)
        self.assertEqual(len(self.puts()), 1)
        with connect() as db:
            for table in tables:
                self.assertEqual(db.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall(), before[table])

    def test_accept_telegram_feedback_holds_session_lock_through_write_and_releases_after_rollback(self):
        story = self.managed()
        persist_intent = draft_actions.persist_intent

        def rollback(*args, **kwargs):
            persist_intent(*args, **kwargs)
            raise RuntimeError("rollback")

        with patch.object(draft_actions, "persist_intent", side_effect=rollback):
            with self.assertRaisesRegex(RuntimeError, "rollback"):
                draft_actions.accept_telegram_feedback(self.post_id, **self.payload())
        with connect() as db:
            self.assertTrue(db.execute("SELECT pg_try_advisory_lock(710301) AS acquired").fetchone()["acquired"])
            for table in ("newsletter_feedback_events", "newsletter_draft_actions"):
                self.assertEqual(db.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"], 0)
        self.assertEqual(self.puts(), [])

        def committed(post):
            with connect() as db:
                self.assertFalse(db.execute("SELECT pg_try_advisory_lock(710301) AS acquired").fetchone()["acquired"])
                row = db.execute("SELECT * FROM newsletter_draft_actions").fetchone()
                self.assertIsNotNone(row)
                self.assertEqual((row["ghost_post_id"], row["action"], row["result"]["status"]),
                                 (self.post_id, "publish", "uncertain"))
                event = db.execute("SELECT * FROM newsletter_feedback_events WHERE id=%s",
                                   (row["event_id"],)).fetchone()
                self.assertEqual((event["story_id"], event["telegram_callback_id"], event["label"]),
                                 (story["id"], "callback-1", "like"))

        self.before_put = committed
        accepted = draft_actions.accept_telegram_feedback(self.post_id, **self.payload())
        self.assertFalse(accepted["replayed"])
        self.assertEqual(accepted["action"]["status"], "published")
        self.assertEqual(len(self.puts()), 1)
        with connect() as db:
            self.assertTrue(db.execute("SELECT pg_try_advisory_lock(710301) AS acquired").fetchone()["acquired"])
            self.assertEqual(db.execute("SELECT event_id,result FROM newsletter_draft_actions").fetchone(),
                             {"event_id": accepted["event_id"], "result": accepted["action"]})


def story_source(story):
    with connect() as db:
        return db.execute("SELECT source_url FROM newsletter_jobs WHERE id=%s", (story["job_id"],)).fetchone()["source_url"]


if __name__ == "__main__":
    unittest.main()
