"""Retired article social sends preserve history and never contact configured hooks.

PYTHONPATH=backend TEST_DATABASE_URL=postgresql://... python -m unittest discover -s tests/newsletter -p test_social.py -v
"""

import os
import unittest
from contextlib import ExitStack
from unittest.mock import patch
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient
from psycopg import sql

from newsletter import social, worker
from newsletter.app import app
from newsletter.db import connect, initialize
from newsletter.services import ServiceError


IFTTT = "https://maker.ifttt.com/trigger/seharadar_story/with/key/ifttt-secret-key"
MAKE = "https://hook.eu1.make.com/make-secret-path"


class TargetTests(unittest.TestCase):
    def test_article_social_endpoint_is_retired_and_authenticated(self):
        with patch.dict(os.environ, {"APP_TOKEN": "test-token", "SOCIAL_WEBHOOK_URLS": IFTTT}), \
                patch("httpx.Client") as outbound:
            api = TestClient(app)
            self.assertEqual(api.post("/api/stories/1/social").status_code, 401)
            for body in (None, {"resend": True}, {"resend": "invalid"}):
                response = api.post("/api/stories/999/social", json=body,
                                    headers={"Authorization": "Bearer test-token"})
                self.assertEqual(response.status_code, 410)
            outbound.assert_not_called()

    def test_targets_are_https_and_identified_by_hash(self):
        with patch.dict(os.environ, {"SOCIAL_WEBHOOK_URLS": f" {IFTTT},\n{MAKE} {IFTTT}"}):
            found = social.targets()
            self.assertIsNone(social.social_error())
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

    def test_malformed_inactive_hooks_do_not_block_worker_startup(self):
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, {"SOCIAL_WEBHOOK_URLS": "http://invalid", "POLL_INTERVAL_SECONDS": "30"}))
            for name in ("discovery_interval_hours", "scheduled_weekday", "epi_system", "newsroom_timezone",
                         "validate_screening", "output_format"):
                stack.enter_context(patch.object(worker, name))
            initialized = stack.enter_context(patch.object(worker, "initialize", side_effect=RuntimeError("startup reached database")))
            with self.assertRaisesRegex(RuntimeError, "startup reached database"):
                worker.main()
            initialized.assert_called_once_with()


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required for PostgreSQL integration")
class SocialRetirementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = "newsletter_social_" + uuid4().hex
        cls.env = patch.dict(os.environ, {
            "DATABASE_URL": os.environ["TEST_DATABASE_URL"], "PGOPTIONS": f"-c search_path={cls.schema}",
            "GHOST_PUBLISHING_ENABLED": "true", "SOCIAL_WEBHOOK_URLS": f"{IFTTT} {MAKE}",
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

    def story(self):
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
            db.execute("""INSERT INTO newsletter_publications(story_id,integration_id,status,ghost_status,ghost_id,
                publication_url,published_revision,delivered_at)
                VALUES (%s,%s,'published','published',%s,%s,1,clock_timestamp())""",
                       (story, uuid4(), uuid4().hex[:24], f"https://news.test/p/{story}/"))
        return story

    def inventory(self):
        with connect() as db:
            return (db.execute("SELECT * FROM newsletter_social_targets ORDER BY target").fetchall(),
                    db.execute("SELECT * FROM newsletter_social_deliveries ORDER BY story_id,target").fetchall())

    def exercise_retirement(self, stories, found):
        before = self.inventory()
        with patch("httpx.Client") as client, patch("httpx.post") as post:
            for _ in range(2):
                self.assertFalse(social.process_social())
                with connect() as db:
                    self.assertIsNone(social.enqueue(db, found))
                for story in stories:
                    for resend in (False, True):
                        with self.assertRaisesRegex(ValueError, "retired"):
                            social.request_send(story, resend=resend)
            client.assert_not_called()
            post.assert_not_called()
        self.assertEqual(self.inventory(), before)

    def test_configured_hooks_never_queue_new_published_stories(self):
        self.exercise_retirement([self.story()], social.targets())
        self.assertEqual(self.inventory(), ([], []))

    def test_existing_deliveries_and_uncertain_markers_remain_unchanged(self):
        found = social.targets()
        with connect() as db:
            for target, (_, host) in found.items():
                db.execute("""INSERT INTO newsletter_social_targets(target,host,activated_at)
                    VALUES (%s,%s,now()-interval '1 day')""", (target, host))
        stories = []
        for status in ("pending", "failed", "sending", "uncertain", "delivered"):
            story = self.story()
            stories.append(story)
            with connect() as db:
                db.execute("""INSERT INTO newsletter_social_deliveries
                    (story_id,target,status,attempts,error,available_at,updated_at,delivered_at)
                    SELECT %s,target,%s,1,'Historical outcome marker',now()-interval '1 day',
                    now()-interval '1 day',CASE WHEN %s='delivered' THEN now()-interval '1 day' END
                    FROM newsletter_social_targets""", (story, status, status))
        stories.append(self.story())
        for hooks in (f"{IFTTT} {MAKE}", "http://invalid", ""):
            with self.subTest(hooks=hooks), patch.dict(os.environ, {"SOCIAL_WEBHOOK_URLS": hooks}):
                self.exercise_retirement(stories, found)
        self.assertEqual(len(self.inventory()[1]), 10)


if __name__ == "__main__":
    unittest.main()
