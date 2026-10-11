"""Outgoing social webhooks: once per story and target, never an automatic duplicate, keys never exposed.

PYTHONPATH=backend TEST_DATABASE_URL=postgresql://... python -m unittest discover -s tests/newsletter -p test_social.py -v
"""

import json
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx
import psycopg
from fastapi.testclient import TestClient
from psycopg import sql

from newsletter import social
from newsletter.app import app
from newsletter.db import connect, initialize
from newsletter.services import ServiceError


KEY = "a" * 24 + ":" + "b" * 64
REAL_CLIENT = httpx.Client
IFTTT = "https://maker.ifttt.com/trigger/seharadar_story/with/key/ifttt-secret-key"
MAKE = "https://hook.eu1.make.com/make-secret-path"


class TargetTests(unittest.TestCase):
    def test_targets_are_https_and_identified_by_hash(self):
        with patch.dict(os.environ, {"SOCIAL_WEBHOOK_URLS": f" {IFTTT},\n{MAKE} {IFTTT}"}):
            found = social.targets()
        self.assertEqual(sorted(host for _, host in found.values()), ["hook.eu1.make.com", "maker.ifttt.com"])
        self.assertTrue(all(len(target) == 64 and "secret" not in target for target in found))
        with patch.dict(os.environ, {"SOCIAL_WEBHOOK_URLS": ""}):
            self.assertEqual(social.targets(), {})
        for value in ("http://maker.ifttt.com/x", "https://user:pass@hook.test/x", "https://hook.test:0/x", "ftp://x"):
            with self.subTest(value=value), patch.dict(os.environ, {"SOCIAL_WEBHOOK_URLS": value}):
                with self.assertRaises(ServiceError) as raised:
                    social.targets()
                self.assertNotIn(value, str(raised.exception))
                self.assertIsNotNone(social.social_error())

    def test_texts_fit_the_platforms(self):
        text = social.x_text("ع" * 400, "https://news.test/a/")
        self.assertLessEqual(len(text) - len("https://news.test/a/") + social.X_URL_LENGTH, social.X_LIMIT)
        self.assertTrue(text.endswith("https://news.test/a/\n#رادار_صحة"))
        caption = social.instagram_caption("عنوان", "ن" * 5000, "WHO")
        self.assertLessEqual(len(caption), social.INSTAGRAM_LIMIT)
        self.assertTrue(caption.endswith("المصدر: WHO\nالتفاصيل عبر الرابط في النبذة.\n#رادار_صحة #صحة_عامة"))


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required for PostgreSQL integration")
class SocialDeliveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = "newsletter_social_" + uuid4().hex
        cls.env = patch.dict(os.environ, {
            "DATABASE_URL": os.environ["TEST_DATABASE_URL"], "PGOPTIONS": f"-c search_path={cls.schema}",
            "GHOST_PUBLISHING_ENABLED": "true", "GHOST_API_URL": "http://ghost:2368",
            "GHOST_PUBLIC_URL": "https://news.test", "GHOST_ADMIN_API_KEY": KEY,
            "APP_TOKEN": "", "NEWSROOM_REQUIRE_AUTH": "false", "NEWSLETTER_WEEKDAY": "",
            "SOCIAL_WEBHOOK_URLS": f"{IFTTT} {MAKE}",
        })
        cls.env.start()
        with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as db:
            db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(cls.schema)))
        initialize()

    @classmethod
    def tearDownClass(cls):
        try:
            with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as db:
                db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(cls.schema)))
        finally:
            cls.env.stop()

    def setUp(self):
        with connect() as db:
            db.execute("""TRUNCATE newsletter_sources,newsletter_columns,newsletter_state,newsletter_social_targets
                RESTART IDENTITY CASCADE""")
        initialize()
        self.calls = []
        self.hook = {}  # host -> response factory
        self.posts = {}  # identity slug -> Ghost post
        patcher = patch("newsletter.social.httpx.Client", side_effect=lambda **kwargs: REAL_CLIENT(
            transport=httpx.MockTransport(self.respond), **kwargs))
        patcher.start()
        self.addCleanup(patcher.stop)

    def story(self, ghost_status="published", ghost_post_status="published", delivered="clock_timestamp()"):
        with connect() as db:
            column = db.execute("SELECT min(id) AS id FROM newsletter_columns").fetchone()["id"]
            source = db.execute("SELECT id FROM newsletter_sources LIMIT 1").fetchone() or db.execute(
                "INSERT INTO newsletter_sources(id,title,url) VALUES (%s,'WHO','https://who.test/rss') RETURNING id",
                (uuid4(),)).fetchone()
            job = db.execute("""INSERT INTO newsletter_jobs(source_id,snapshot_id,source_title,source_url,raw_content,status)
                VALUES (%s,%s,'WHO','https://who.test/a','raw','complete') RETURNING id""",
                             (source["id"], uuid4().hex)).fetchone()["id"]
            story = db.execute("""INSERT INTO newsletter_stories(job_id,column_id,headline,body,review_status)
                VALUES (%s,%s,'تفشي الكوليرا','أكدت السلطات 37 حالة.','approved') RETURNING id""",
                               (job, column)).fetchone()["id"]
            integration = uuid4()
            ghost_id = uuid4().hex[:24]
            db.execute(f"""INSERT INTO newsletter_publications(story_id,integration_id,status,ghost_status,ghost_id,
                publication_url,published_revision,delivered_at) VALUES (%s,%s,'published',%s,%s,%s,1,{delivered})""",
                       (story, integration, ghost_status, ghost_id, f"https://news.test/p/{story}/"))
        slug = f"newsroom-{integration}"
        self.posts[slug] = {"id": ghost_id, "updated_at": "2026-10-07T00:00:00.000Z", "html": "<p>x</p>",
                            "url": f"https://news.test/cholera-{story}/", "status": ghost_post_status,
                            "title": "تفشي الكوليرا في عدن", "feature_image": "https://news.test/content/images/a.jpg",
                            "tags": [{"id": uuid4().hex[:24], "slug": slug, "name": "#" + slug, "visibility": "internal"}]}
        return story

    def respond(self, request):
        self.calls.append(request)
        if request.url.host == "ghost":
            self.assertEqual(request.method, "GET", "Social delivery never writes to Ghost")
            slug = request.url.params["filter"].removeprefix("tag:")
            return httpx.Response(200, json={"posts": [self.posts[slug]] if slug in self.posts else []})
        self.assertEqual(request.method, "POST")
        factory = self.hook.get(request.url.host)
        return factory(request) if factory else httpx.Response(200, text="Congratulations!")

    def sent(self, host=None):
        return [json.loads(r.content) for r in self.calls
                if r.url.host != "ghost" and (host is None or r.url.host == host)]

    def drain(self):
        while social.process_social():
            pass

    def deliveries(self, story):
        with connect() as db:
            return {row["host"]: row for row in db.execute("""SELECT t.host,d.* FROM newsletter_social_deliveries d
                JOIN newsletter_social_targets t ON t.target=d.target WHERE d.story_id=%s""", (story,))}

    def due_now(self):
        with connect() as db:
            db.execute("UPDATE newsletter_social_deliveries SET available_at=now()")

    def test_published_stories_are_announced_once_per_target_without_back_catalogue(self):
        old = self.story(delivered="clock_timestamp() - interval '1 day'")
        self.drain()  # Registers the targets; earlier stories are never announced.
        self.assertEqual(self.sent(), [])
        story = self.story()
        draft = self.story(ghost_status="draft")
        self.drain()
        self.drain()
        self.assertEqual(len(self.sent("maker.ifttt.com")), 1)
        self.assertEqual(len(self.sent("hook.eu1.make.com")), 1)
        body = self.sent("maker.ifttt.com")[0]
        self.assertEqual(body["story_id"], story)
        self.assertEqual(body["value2"], f"https://news.test/cholera-{story}/")
        self.assertEqual(body["value3"], "https://news.test/content/images/a.jpg")
        self.assertTrue(body["value1"].startswith("تفشي الكوليرا في عدن\n\nhttps://news.test/cholera-"))
        self.assertIn("المصدر: WHO", body["instagram_caption"])
        self.assertEqual({row["status"] for row in self.deliveries(story).values()}, {"delivered"})
        self.assertEqual(self.deliveries(old), {})
        self.assertEqual(self.deliveries(draft), {})

    def test_only_proven_failures_retry_automatically(self):
        self.drain()
        def refuse(request):
            raise httpx.ConnectError("refused", request=request)
        self.hook = {"maker.ifttt.com": refuse, "hook.eu1.make.com": lambda r: httpx.Response(500)}
        story = self.story()
        for _ in range(5):
            self.drain()
            self.due_now()
        rows = self.deliveries(story)
        self.assertEqual((rows["maker.ifttt.com"]["status"], rows["maker.ifttt.com"]["attempts"]), ("failed", social.MAX_ATTEMPTS))
        self.assertEqual(rows["maker.ifttt.com"]["error"], "Webhook unreachable; nothing was sent")
        # A server error may have posted already: one attempt, then an editor decides.
        self.assertEqual((rows["hook.eu1.make.com"]["status"], rows["hook.eu1.make.com"]["attempts"]), ("uncertain", 1))
        self.assertEqual(len(self.sent("hook.eu1.make.com")), 1)
        for row in rows.values():
            self.assertNotIn("secret", row["error"])
        timeout = self.story()
        self.hook = {"maker.ifttt.com": lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("lost", request=r)),
                     "hook.eu1.make.com": lambda r: httpx.Response(400)}
        self.drain()
        self.due_now()
        self.drain()
        rows = self.deliveries(timeout)
        self.assertEqual(rows["maker.ifttt.com"]["status"], "uncertain")
        self.assertEqual(rows["hook.eu1.make.com"]["error"],
                         "Webhook rejected the request (HTTP 400); check the applet or scenario")

    def test_interrupted_send_is_uncertain_and_unpublished_post_waits(self):
        self.drain()
        story = self.story()
        with connect() as db:
            db.execute("""INSERT INTO newsletter_social_deliveries(story_id,target,status,attempts,updated_at)
                SELECT %s,target,'sending',1,now()-interval '11 minutes' FROM newsletter_social_targets""", (story,))
        self.drain()
        self.assertEqual(self.sent(), [])
        self.assertEqual({row["status"] for row in self.deliveries(story).values()}, {"uncertain"})
        hidden = self.story(ghost_post_status="draft")
        self.drain()
        self.assertEqual(self.sent(), [])
        self.assertEqual({row["error"] for row in self.deliveries(hidden).values()},
                         {"Ghost post is not published; publish it in Ghost, then send again"})

    def test_editor_sends_drafts_and_confirms_resends(self):
        api = TestClient(app)
        self.drain()
        draft = self.story(ghost_status="draft", ghost_post_status="draft")
        status = api.get("/api/status").json()["social"]
        self.assertEqual(status, {"configured": True, "error": None, "targets": ["hook.eu1.make.com", "maker.ifttt.com"]})
        self.drain()
        self.assertEqual(self.sent(), [])
        # Published in Ghost by the editor, then sent from EpiNews.
        self.posts[next(iter(self.posts))]["status"] = "published"
        self.assertEqual(api.post(f"/api/stories/{draft}/social").json()["targets"], 2)
        self.drain()
        self.assertEqual(len(self.sent()), 2)
        again = api.post(f"/api/stories/{draft}/social")
        self.assertEqual(again.status_code, 409)
        self.assertIn("confirm the resend", again.json()["detail"])
        self.assertEqual(api.post(f"/api/stories/{draft}/social", json={"resend": True}).status_code, 200)
        self.drain()
        self.assertEqual(len(self.sent()), 4)
        listed = api.get("/api/stories").text
        self.assertIn("maker.ifttt.com", listed)
        self.assertNotIn("secret", listed + json.dumps(status))
        pending = self.story()
        with connect() as db:
            db.execute("UPDATE newsletter_publications SET status='pending' WHERE story_id=%s", (pending,))
        self.assertEqual(api.post(f"/api/stories/{pending}/social").status_code, 409)
        self.assertEqual(api.post(f"/api/stories/{draft}/social", json={"resend": "yes"}).status_code, 422)
        with patch.dict(os.environ, {"SOCIAL_WEBHOOK_URLS": ""}):
            self.assertEqual(api.post(f"/api/stories/{draft}/social").status_code, 409)
            self.assertFalse(social.process_social())


if __name__ == "__main__":
    unittest.main()
