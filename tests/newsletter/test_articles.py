"""Real PostgreSQL, isolated schema, mocked CD render/model HTTP.

PYTHONPATH=backend TEST_DATABASE_URL=postgresql://... python -m unittest discover -s tests/newsletter -p test_articles.py -v
"""

import base64
import hashlib
import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from unittest.mock import patch
from uuid import uuid4

import httpx
import psycopg
from fastapi.testclient import TestClient
from psycopg import sql

from newsletter.db import connect, initialize
from newsletter.app import app
from newsletter.articles import render_page
from newsletter.images import MAX_IMAGE_BYTES
from newsletter.services import ServiceError, sync_sources
from newsletter.worker import process_one


WATCH = "12345678-1234-4234-8234-123456789abc"
REAL_CLIENT = httpx.Client


class RenderDateTests(unittest.TestCase):
    def test_optional_image_validation_does_not_discard_text(self):
        page = {"url": "https://publisher.test/article", "title": "Article", "text": "Body " * 50, "links": []}
        with REAL_CLIENT(transport=httpx.MockTransport(lambda request: httpx.Response(200, json=page))) as client:
            for data, mime in ((b"\x89PNG\r\n\x1a\nimage", "image/png"), (b"\xff\xd8\xffimage", "image/jpeg"),
                               (b"RIFF1234WEBPimage", "image/webp")):
                page.update(source_image=base64.b64encode(data).decode(), source_image_mime=mime,
                            source_image_url="https://cdn.publisher.test/photo#fragment")
                result = render_page(client, page["url"], "article")
                self.assertEqual((result["source_image"], result["source_image_mime"], result["source_image_url"]),
                                 (data, mime, "https://cdn.publisher.test/photo"))
            valid = dict(page)
            for invalid in ({"source_image": "!!!!"}, {"source_image": ""}, {"source_image": False},
                            {"source_image": "A" * (4 * ((MAX_IMAGE_BYTES + 2) // 3) + 1)},
                            {"source_image": base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"x" * (MAX_IMAGE_BYTES - 7)).decode()},
                            {"source_image": base64.b64encode(b"<svg/>").decode()},
                            {"source_image_mime": "image/png"}, {"source_image_url": "file:///tmp/a"},
                            {"source_image_url": "https://user:secret@publisher.test/a"},
                            {"source_image_url": "https://publisher.test/%0aa"},
                            {"source_image_url": "https://publisher.test/" + "x" * 4096},
                            {"source_image_url": None}, {"source_image_url": "https://publisher.test:0/a"}):
                with self.subTest(invalid=str(invalid)[:120]):
                    page.clear()
                    page.update(valid, **invalid)
                    result = render_page(client, page["url"], "article")
                    self.assertEqual(result["text"], valid["text"])
                    self.assertTrue(all(result[key] is None for key in
                                        ("source_image", "source_image_mime", "source_image_url")))

    def test_optional_canonical_calendar_date_boundary(self):
        page = {"url": "https://publisher.test/article", "title": "Article", "text": "Body " * 50, "links": []}
        with REAL_CLIENT(transport=httpx.MockTransport(lambda request: httpx.Response(200, json=page))) as client:
            self.assertIsNone(render_page(client, page["url"], "article")["source_published_at"])
            for value, expected in ((None, None), ("2024-02-29", date(2024, 2, 29)),
                                    ("0001-01-01", date(1, 1, 1))):
                with self.subTest(value=value):
                    page["source_published_at"] = value
                    self.assertEqual(render_page(client, page["url"], "article")["source_published_at"], expected)
            for value in ("", "2023-02-29", "2024-02-30", "2024-13-01", "0000-01-01",
                          "20240229", "2024-W09-4", "2024-2-29", " 2024-02-29", "2024-02-29\n",
                          "2024-02-29T00:00:00Z", 20240229, False, [], {}):
                with self.subTest(value=value):
                    page["source_published_at"] = value
                    with self.assertRaises(ServiceError):
                        render_page(client, page["url"], "article")


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required for PostgreSQL integration")
class ArticleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = "newsletter_articles_" + uuid4().hex
        cls.env = patch.dict(os.environ, {
            "DATABASE_URL": os.environ["TEST_DATABASE_URL"],
            "PGOPTIONS": f"-c search_path={cls.schema}",
            "CHANGEDETECTION_URL": "http://cd.test",
            "CHANGEDETECTION_API_KEY": "fixture-cd-key",
            "LLM_BASE_URL": "http://model.test/v1",
            "LLM_API_KEY": "fixture-model-key", "LLM_MODEL": "fixture",
            "GHOST_PUBLISHING_ENABLED": "false",
            "APP_TOKEN": "", "EPINEWS_REQUIRE_AUTH": "false",
            # Legacy cadence for existing suites; dedicated tests cover the defaults.
            "DISCOVERY_INTERVAL_HOURS": "0", "DISCOVERY_NEW_ONLY": "false", "EPINEWS_REQUIRE_APPROVAL": "false",
            "RELEVANCE_FILTER_URL": "https://classifier.test", "EMBEDDING_MODEL": "", "SOCIAL_WEBHOOK_URLS": "", "IMAGE_OUTPUT_FORMAT": "",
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
        clock = patch("newsletter.digest.local_today", return_value=date(2024, 3, 1))
        clock.start()
        self.addCleanup(clock.stop)
        config = patch.dict(os.environ, {"SOURCE_MAX_AGE_DAYS": "7"})
        config.start()
        self.addCleanup(config.stop)
        classifier = patch("newsletter.worker.check_relevance", return_value=(False, 0.95))
        classifier.start()
        self.addCleanup(classifier.stop)
        with connect() as db:
            db.execute("TRUNCATE newsletter_sources,newsletter_columns,newsletter_state RESTART IDENTITY CASCADE")
        initialize()
        self.watch = {"url": "https://publisher.test/news", "title": "Publisher",
                      "paused": False, "fetch_backend": "html_webdriver"}
        self.present = True
        self.history = {"1700000000": "Listing snapshot, never model input"}
        self.links = [{"url": f"https://publisher.test/article/{i}", "title": f"Article {i}"} for i in range(3)]
        self.requests = []
        self.model_inputs = []
        self.fail_articles = set()
        self.fail_model = False
        self.fail_discovery = False
        self.fail_history = False
        self.capture_hook = None
        self.model_hook = None
        self.body = "Verified main article body. " * 20
        self.final_url = None
        self.article_metadata = {"source_published_at": "2024-02-29"}
        self.client_patch = patch("httpx.Client", side_effect=lambda **kwargs: REAL_CLIENT(
            transport=httpx.MockTransport(self.respond), **kwargs))
        self.client_patch.start()
        self.addCleanup(self.client_patch.stop)

    def respond(self, request):
        self.requests.append(request)
        if request.url.host == "cd.test":
            self.assertEqual(request.headers["x-api-key"], "fixture-cd-key")
            path = request.url.path
            if path == "/api/v1/watch":
                return httpx.Response(200, json={WATCH: {"url": self.watch["url"]}} if self.present else {})
            if path == f"/api/v1/watch/{WATCH}":
                return httpx.Response(200, json=self.watch)
            if path.endswith("/history"):
                return httpx.Response(503 if self.fail_history else 200,
                                      json={key: "snapshot" for key in self.history})
            if "/history/" in path:
                return httpx.Response(200, text=self.history[path.rsplit("/", 1)[-1]])
            self.assertEqual(path, "/api/v1/epinews/render")
            self.assertEqual(request.method, "POST")
            payload = json.loads(request.content)
            self.assertEqual(set(payload), {"url", "mode"})
            if payload["mode"] == "discover":
                self.assertEqual(payload["url"], self.watch["url"])
                return httpx.Response(503 if self.fail_discovery else 200, json={
                    "url": self.watch["url"], "title": "Listing", "text": "Listing text", "links": self.links})
            self.assertEqual(payload["mode"], "article")
            if self.capture_hook:
                self.capture_hook()
            if payload["url"] in self.fail_articles:
                return httpx.Response(503, text="fixture-cd-key must not escape")
            return httpx.Response(200, json={"url": self.final_url or payload["url"], "title": "Article title",
                                           "text": self.body, "links": [], **self.article_metadata})
        self.assertEqual(str(request.url), "http://model.test/v1/chat/completions")
        payload = json.loads(request.content)
        self.model_inputs.append(json.loads(payload["messages"][1]["content"]))
        if self.model_hook:
            self.model_hook()
        if self.fail_model:
            return httpx.Response(503, text="fixture-model-key must not escape")
        with connect() as db:
            column = db.execute("SELECT min(id) AS id FROM newsletter_columns").fetchone()["id"]
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({
            "headline": "Verified headline", "body": "Verified summary", "column_id": column})}}]})

    def jobs(self):
        with connect() as db:
            return db.execute("SELECT * FROM newsletter_jobs ORDER BY id").fetchall()

    def renders(self, mode):
        return [json.loads(request.content) for request in self.requests
                if request.url.path == "/api/v1/epinews/render" and json.loads(request.content)["mode"] == mode]

    def retry(self, job_id):
        with connect() as db:
            db.execute("UPDATE newsletter_jobs SET available_at=now() WHERE id=%s", (job_id,))

    def age_discovery(self, hours):
        with connect() as db:
            db.execute("UPDATE newsletter_sources SET discovery_checked_at=clock_timestamp() - %s * interval '1 hour'",
                       (hours,))

    def test_daily_discovery_cadence_with_manual_and_failure_retry(self):
        with patch.dict(os.environ, {"DISCOVERY_INTERVAL_HOURS": "24"}):
            sync_sources()
            self.assertEqual(len(self.renders("discover")), 1)
            self.assertEqual(len(self.jobs()), 3)
            sync_sources()
            self.assertEqual(len(self.renders("discover")), 1, "Automatic sync waits for the daily cadence")
            self.links.append({"url": "https://publisher.test/article/new", "title": "New"})
            with TestClient(app) as api:
                self.assertEqual(api.post("/api/sync").status_code, 200)
            self.assertEqual(len(self.renders("discover")), 2, "Manual sync checks sources immediately")
            self.assertEqual(len(self.jobs()), 4)
            self.age_discovery(23)
            sync_sources()
            self.assertEqual(len(self.renders("discover")), 2)
            self.age_discovery(24)
            sync_sources()
            self.assertEqual(len(self.renders("discover")), 3)
            # A failed attempt stays visible and retries hourly, not daily.
            self.fail_discovery = True
            with self.assertRaises(ServiceError):
                sync_sources(force=True)
            self.fail_discovery = False
            with self.assertRaises(ServiceError):
                sync_sources()
            self.assertEqual(len(self.renders("discover")), 4)
            with connect() as db:
                self.assertIn("Article discovery failed", db.execute("SELECT error FROM newsletter_sources").fetchone()["error"])
            self.age_discovery(1)
            sync_sources()
            self.assertEqual(len(self.renders("discover")), 5)
            with connect() as db:
                source = db.execute("SELECT error,discovery_failed FROM newsletter_sources").fetchone()
            self.assertEqual((source["error"], source["discovery_failed"]), (None, False))
        for invalid in ("-1", "721", "nan", "daily"):
            with self.subTest(invalid=invalid), patch.dict(os.environ, {"DISCOVERY_INTERVAL_HOURS": invalid}):
                with self.assertRaises(ServiceError):
                    sync_sources()

    def test_first_discovery_records_existing_articles_without_generation(self):
        with patch.dict(os.environ, {"DISCOVERY_NEW_ONLY": "true"}):
            sync_sources()
            self.assertEqual(self.jobs(), [])
            with connect() as db:
                baseline = {row["article_url"] for row in db.execute("SELECT article_url FROM newsletter_baseline_articles")}
            self.assertEqual(baseline, {link["url"] for link in self.links})
            self.assertFalse(process_one())
            self.links.insert(0, {"url": "https://publisher.test/article/fresh", "title": "Fresh"})
            sync_sources(force=True)
            self.assertEqual([job["article_url"] for job in self.jobs()], ["https://publisher.test/article/fresh"])
            # Later discoveries never revisit the baseline, even if it is listed again.
            sync_sources(force=True)
            self.assertEqual(len(self.jobs()), 1)
            self.assertTrue(process_one())
            self.assertEqual(len(self.model_inputs), 1)
            # A failed first discovery leaves the baseline for the first success.
            with connect() as db:
                db.execute("TRUNCATE newsletter_sources RESTART IDENTITY CASCADE")
            self.fail_discovery = True
            with self.assertRaises(ServiceError):
                sync_sources()
            self.fail_discovery = False
            sync_sources(force=True)
            self.assertEqual(self.jobs(), [])

    def test_listing_archive_and_multiple_independent_articles(self):
        for backend in ("html_webdriver", "html_requests"):
            self.watch["fetch_backend"] = backend
            sync_sources()
        jobs = self.jobs()
        self.assertEqual(len(jobs), 3)
        self.assertEqual(len(self.renders("discover")), 2)
        for job in jobs:
            self.assertEqual(job["raw_content"], "")
            self.assertIsNone(job["article_captured_at"])
            self.assertIsNone(job["image_policy"])
            self.assertIsNone(job["captured_at"])
            self.assertIsNotNone(job["discovered_at"])
            self.assertEqual(job["source_title"], "Publisher")
            self.assertEqual(job["source_url"], job["article_url"])
            self.assertEqual(job["snapshot_id"], "article:" + hashlib.sha256(job["article_url"].encode()).hexdigest())
        with connect() as db:
            captures = db.execute("SELECT * FROM newsletter_captures").fetchall()
            self.assertEqual(len(captures), 1)
            self.assertEqual(captures[0]["raw_content"], self.history["1700000000"])
        for _ in jobs:
            self.assertTrue(process_one())
        self.assertFalse(process_one())
        for job in self.jobs():
            self.assertEqual(job["status"], "complete")
            self.assertEqual(job["image_policy"], "source-first-v1")
            self.assertIsNone(job["source_image"])
            self.assertEqual(job["raw_content"], self.body)
            self.assertEqual(job["captured_at"], job["article_captured_at"])
            self.assertGreaterEqual(job["article_captured_at"], job["discovered_at"])
        self.assertEqual({data["source_url"] for data in self.model_inputs}, {link["url"] for link in self.links})
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_publications").fetchone()["n"], 0)
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_events WHERE event='capture_saved'").fetchone()["n"], 3)
            db.execute("UPDATE newsletter_stories SET body='Editorial revision'")
        sync_sources()
        self.assertFalse(process_one())
        with connect() as db:
            self.assertEqual({row["body"] for row in db.execute("SELECT body FROM newsletter_stories")}, {"Editorial revision"})

    def test_discovery_without_history_and_bounded_unseen_progress(self):
        self.history = {}
        self.links = [{"url": f"https://publisher.test/article/{i}", "title": str(i)} for i in range(100)]
        self.links += [{"url": self.links[0]["url"] + "#fragment", "title": "Duplicate"}]
        for count in (25, 50, 75, 100, 100):
            sync_sources()
            self.assertEqual(len(self.jobs()), count)
        self.assertEqual(len(self.renders("discover")), 5)
        self.fail_history = True
        self.links = [{"url": "https://publisher.test/new", "title": "New"}]
        with self.assertRaises(ServiceError):
            sync_sources()
        self.assertEqual(len(self.jobs()), 101)
        with connect() as db:
            source = db.execute("SELECT * FROM newsletter_sources").fetchone()
            self.assertFalse(source["discovery_failed"])
            self.assertIn("Listing history", source["error"])

    def test_capture_failure_does_not_block_siblings_and_retries(self):
        sync_sources()
        first = self.jobs()[0]
        self.fail_articles.add(first["article_url"])
        for _ in range(3):
            self.assertTrue(process_one())
        jobs = self.jobs()
        self.assertEqual([job["status"] for job in jobs], ["failed", "complete", "complete"])
        self.assertEqual(jobs[0]["raw_content"], "")
        self.assertIsNone(jobs[0]["article_captured_at"])
        self.assertGreater(jobs[0]["available_at"], jobs[0]["discovered_at"])
        self.assertNotIn("fixture-cd-key", jobs[0]["error"])
        self.fail_articles.clear()
        self.retry(first["id"])
        self.assertTrue(process_one())
        self.assertEqual(self.jobs()[0]["status"], "complete")

    def test_model_retry_reuses_committed_capture(self):
        self.links = self.links[:1]
        self.article_metadata = {"source_published_at": "2024-02-29"}
        image = b"\x89PNG\r\n\x1a\nsource photo"
        self.article_metadata.update(source_image=base64.b64encode(image).decode(), source_image_mime="image/png",
                                     source_image_url="https://cdn.publisher.test/photo.png")
        sync_sources()
        self.fail_model = True

        def assert_saved_before_model():
            job = self.jobs()[0]
            self.assertEqual(job["raw_content"], self.body)
            self.assertEqual(job["source_published_at"], date(2024, 2, 29))
            self.assertIsNotNone(job["article_captured_at"])
            self.assertEqual(bytes(job["source_image"]), image)
            self.assertEqual(job["source_image_mime"], "image/png")
            self.assertEqual(job["source_image_url"], "https://cdn.publisher.test/photo.png")
            self.assertEqual(job["image_policy"], "source-first-v1")

        self.model_hook = assert_saved_before_model
        process_one()
        saved = self.jobs()[0]
        self.assertEqual(saved["status"], "failed")
        self.assertNotIn("fixture-model-key", saved["error"])
        self.fail_model = False
        self.article_metadata = {"source_published_at": "2025-03-01"}
        self.retry(saved["id"])
        process_one()
        self.assertEqual(len(self.renders("article")), 1)
        self.assertEqual(self.jobs()[0]["article_captured_at"], saved["article_captured_at"])
        self.assertEqual(self.jobs()[0]["status"], "complete")
        self.assertEqual(self.jobs()[0]["source_published_at"], saved["source_published_at"])
        for key in ("source_image", "source_image_mime", "source_image_url", "image_policy"):
            self.assertEqual(self.jobs()[0][key], saved[key])

    def test_source_date_persisted_returned_and_exposed_without_changing_capture(self):
        self.links = self.links[:1]
        self.article_metadata = {"source_published_at": "2024-02-29"}
        sync_sources()
        from newsletter.worker import generate_story

        def generate(job, columns):
            self.assertEqual(job["source_published_at"], date(2024, 2, 29))
            self.assertEqual(self.jobs()[0]["source_published_at"], job["source_published_at"])
            return generate_story(job, columns)

        with patch("newsletter.worker.generate_story", side_effect=generate):
            self.assertTrue(process_one())
        job = self.jobs()[0]
        self.assertEqual(job["captured_at"], job["article_captured_at"])
        self.assertNotEqual(job["captured_at"].date(), job["source_published_at"])
        with patch("httpx.Client", REAL_CLIENT), patch.dict(os.environ, {"APP_TOKEN": "", "EPINEWS_REQUIRE_AUTH": "false"}), TestClient(app) as api:
            response = api.get("/api/stories")
            self.assertEqual(response.status_code, 200)
            story = response.json()[0]
            self.assertEqual(story["source_published_at"], "2024-02-29")
            edited = api.patch(f"/api/stories/{story['id']}", json={
                "headline": "Editorial", "body": "Edited", "column_id": story["column_id"]})
            self.assertEqual(edited.status_code, 410)
            self.assertIn("Ghost", edited.json()["detail"])
            self.assertEqual(api.get("/api/stories").json()[0], story)

    def test_missing_and_null_renderer_date_remain_null(self):
        self.links = self.links[:2]
        self.article_metadata = {}
        sync_sources()
        process_one()
        self.article_metadata = {"source_published_at": None}
        process_one()
        self.assertTrue(all(job["status"] == "failed" and job["source_published_at"] is None for job in self.jobs()))
        self.assertTrue(all(job["article_captured_at"] is not None and job["raw_content"] == self.body for job in self.jobs()))
        self.assertEqual(self.model_inputs, [])

    def test_freshness_after_committed_capture_and_before_classifier_or_generation(self):
        self.links = self.links[:1]
        for published, status in (("2024-03-01", "complete"), ("2024-02-23", "complete"),
                                  ("2024-02-22", "skipped"), (None, "failed"), ("2024-03-02", "failed")):
            with self.subTest(published=published):
                self.links = [{"url": "https://publisher.test/article/" + str(published), "title": "Article"}]
                self.article_metadata = {"source_published_at": published}
                sync_sources()
                job = self.jobs()[-1]
                with patch("newsletter.worker.screen", return_value=False) as screen:
                    self.assertTrue(process_one(job_id=job["id"]))
                    self.assertEqual(screen.call_count, int(status == "complete"))
                saved = self.jobs()[-1]
                self.assertEqual((saved["id"], saved["snapshot_id"]), (job["id"], job["snapshot_id"]))
                self.assertEqual(saved["status"], status)
                self.assertEqual(saved["raw_content"], self.body)
                self.assertIsNotNone(saved["article_captured_at"])
                self.assertIsNone(saved["claim_token"])
                self.assertIsNone(saved["lease_until"])
                with connect() as db:
                    events = [row["event"] for row in db.execute(
                        "SELECT event FROM newsletter_events WHERE job_id=%s ORDER BY id", (job["id"],))]
                self.assertEqual(events[:2], ["generation_started", "capture_saved"])
                self.assertEqual("llm_started" in events, status == "complete")
                if status != "complete":
                    self.assertIn("Source freshness held", saved["error"])
        self.assertEqual(len(self.model_inputs), 2)

    def test_missing_and_future_dates_exhaust_budget_without_acceptance_or_recapture(self):
        for published in (None, "2024-03-02"):
            self.links = [{"url": "https://publisher.test/article/hold-" + str(published), "title": "Article"}]
            self.article_metadata = {"source_published_at": published}
            sync_sources()
            job_id = self.jobs()[-1]["id"]
            process_one(job_id=job_id)
            saved = self.jobs()[-1]
            self.retry(job_id)
            process_one(job_id=job_id)
            retired = self.jobs()[-1]
            self.assertEqual((retired["status"], retired["attempts"]), ("retired", 2))
            for key in ("id", "snapshot_id", "raw_content", "source_published_at", "captured_at", "article_captured_at"):
                self.assertEqual(retired[key], saved[key])
            with patch("newsletter.digest.local_today", return_value=date(2024, 3, 2)):
                self.assertFalse(process_one(job_id=job_id))
        self.assertEqual(len(self.renders("article")), 2)
        self.assertEqual(self.model_inputs, [])

    def test_stale_capture_cannot_skip_under_a_lost_claim(self):
        from newsletter.services import require_fresh_source
        self.links = self.links[:1]
        self.article_metadata = {"source_published_at": "2024-02-22"}
        sync_sources()
        job_id = self.jobs()[0]["id"]

        def lose_claim(published):
            with connect() as db:
                db.execute("UPDATE newsletter_jobs SET claim_token=%s WHERE id=%s", (uuid4(), job_id))
            require_fresh_source(published)

        with patch("newsletter.worker.require_fresh_source", side_effect=lose_claim):
            process_one(job_id=job_id)
        self.assertEqual(self.jobs()[0]["status"], "processing")
        self.assertEqual(self.jobs()[0]["raw_content"], self.body)
        self.assertEqual(self.model_inputs, [])
        with connect() as db:
            self.assertEqual([r["event"] for r in db.execute(
                "SELECT event FROM newsletter_events WHERE job_id=%s ORDER BY id", (job_id,))],
                ["generation_started", "capture_saved"])

    def test_malformed_date_cannot_persist_capture_or_call_model(self):
        self.links = self.links[:1]
        self.article_metadata = {"source_published_at": "2024-02-29T23:30:00-05:00"}
        sync_sources()
        process_one()
        job = self.jobs()[0]
        self.assertEqual(job["status"], "failed")
        self.assertEqual(job["raw_content"], "")
        self.assertIsNone(job["captured_at"])
        self.assertIsNone(job["source_published_at"])
        self.assertEqual(self.model_inputs, [])

    def test_capture_event_failure_rolls_back_content_and_date(self):
        self.links = self.links[:1]
        self.article_metadata = {"source_published_at": "2024-02-29"}
        self.article_metadata.update(source_image=base64.b64encode(b"\xff\xd8\xffphoto").decode(),
                                     source_image_mime="image/jpeg", source_image_url="https://publisher.test/photo")
        sync_sources()
        with connect() as db:
            db.execute("""CREATE FUNCTION reject_capture() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN IF NEW.event='capture_saved' THEN RAISE EXCEPTION 'test rollback'; END IF;
                RETURN NEW; END $$""")
            db.execute("""CREATE TRIGGER reject_capture BEFORE INSERT ON newsletter_events
                FOR EACH ROW EXECUTE FUNCTION reject_capture()""")
        try:
            process_one()
            job = self.jobs()[0]
            self.assertEqual(job["status"], "failed")
            self.assertEqual(job["raw_content"], "")
            self.assertIsNone(job["source_published_at"])
            self.assertIsNone(job["captured_at"])
            self.assertIsNone(job["article_captured_at"])
            for key in ("source_image", "source_image_mime", "source_image_url", "image_policy"):
                self.assertIsNone(job[key])
            self.assertEqual(self.model_inputs, [])
        finally:
            with connect() as db:
                db.execute("DROP TRIGGER reject_capture ON newsletter_events")
                db.execute("DROP FUNCTION reject_capture()")

    def test_source_date_migration_preserves_legacy_jobs(self):
        del self.watch["fetch_backend"]
        sync_sources()
        process_one()
        legacy = self.jobs()[0]
        with connect() as db:
            db.execute("ALTER TABLE newsletter_jobs DROP COLUMN source_published_at")
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda _: initialize(), range(4)))
        migrated = self.jobs()[0]
        self.assertIsNone(migrated.pop("source_published_at"))
        legacy.pop("source_published_at")
        self.assertEqual(migrated, legacy)
        with connect() as db:
            column = db.execute("""SELECT data_type,is_nullable FROM information_schema.columns
                WHERE table_schema=%s AND table_name='newsletter_jobs' AND column_name='source_published_at'""",
                                (self.schema,)).fetchone()
        self.assertEqual(column, {"data_type": "date", "is_nullable": "YES"})
        with patch("httpx.Client", REAL_CLIENT), patch.dict(os.environ, {"APP_TOKEN": "", "EPINEWS_REQUIRE_AUTH": "false"}), TestClient(app) as api:
            self.assertEqual(api.get("/api/stories").json(), [])
        self.assertIn("missing article publication date", migrated["error"])

    def test_source_image_schema_upgrade_is_additive_and_preserves_old_captures(self):
        self.links = self.links[:1]
        sync_sources()
        # Existing captures must not be reclassified by migration or a retry.
        with connect() as db:
            db.execute("""UPDATE newsletter_jobs SET raw_content=%s,article_captured_at=now(),captured_at=now(),
                source_published_at='2024-02-29'""", (self.body,))
        original = self.jobs()[0]
        columns = ("source_image", "source_image_mime", "source_image_url", "image_policy")
        with connect() as db:
            for column in columns:
                db.execute(sql.SQL("ALTER TABLE newsletter_jobs DROP COLUMN {}").format(sql.Identifier(column)))
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda _: initialize(), range(4)))
        self.assertEqual(self.jobs()[0], original)
        process_one()
        self.assertEqual(self.renders("article"), [])
        saved = self.jobs()[0]
        self.assertEqual(saved["article_captured_at"], original["article_captured_at"])
        for column in columns:
            self.assertIsNone(saved[column])

    def test_rendered_article_attribution_survives_redirect(self):
        self.links = self.links[:1]
        self.final_url = "https://publisher.test/article/canonical"
        sync_sources()
        process_one()
        job = self.jobs()[0]
        self.assertEqual(job["article_url"], self.links[0]["url"])
        self.assertEqual(job["source_url"], self.final_url)
        self.assertEqual(job["source_title"], "Article title")
        self.assertEqual(self.model_inputs[0]["source_url"], self.final_url)
        self.assertEqual(self.model_inputs[0]["source_title"], "Article title")

    def test_article_pipeline_events_capture_before_llm_and_fetch_failure(self):
        self.links = self.links[:1]
        sync_sources()
        job_id = self.jobs()[0]["id"]

        def events():
            with connect() as db:
                return db.execute("SELECT event,attempt FROM newsletter_events WHERE job_id=%s ORDER BY id",
                                  (job_id,)).fetchall()

        self.fail_articles.add(self.links[0]["url"])
        process_one()
        self.assertEqual(events(), [{"event": "generation_started", "attempt": 1},
                                    {"event": "generation_failed", "attempt": 1}])
        self.assertEqual(self.model_inputs, [])
        self.fail_articles.clear()
        self.retry(job_id)

        def assert_committed_before_model():
            self.assertEqual(self.jobs()[0]["raw_content"], self.body)
            self.assertIsNotNone(self.jobs()[0]["article_captured_at"])
            self.assertEqual(events()[-3:], [{"event": "generation_started", "attempt": 2},
                                            {"event": "capture_saved", "attempt": None},
                                            {"event": "llm_started", "attempt": 2}])

        self.model_hook = assert_committed_before_model
        process_one()
        self.assertEqual(events()[-1], {"event": "generation_completed", "attempt": 2})
        self.assertEqual(len(self.model_inputs), 1)

    def test_llm_started_requires_current_processing_claim_and_live_lease(self):
        self.links = self.links[:1]
        sync_sources()
        job_id = self.jobs()[0]["id"]
        original_execute = psycopg.Connection.execute
        for change in ("claim_token=NULL", "status='pending'", "lease_until=now()-interval '1 second'"):
            def invalidate_after_columns(db, query, *args, **kwargs):
                result = original_execute(db, query, *args, **kwargs)
                if str(query) == "SELECT id,name,description FROM newsletter_columns ORDER BY id":
                    with connect() as other:
                        other.execute(f"UPDATE newsletter_jobs SET {change} WHERE id=%s", (job_id,))
                return result

            with self.subTest(change=change), patch.object(psycopg.Connection, "execute", new=invalidate_after_columns):
                self.assertTrue(process_one())
            self.assertEqual(self.model_inputs, [])
            with connect() as db:
                self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_events WHERE job_id=%s AND event='llm_started'",
                                            (job_id,)).fetchone()["n"], 0)
                db.execute("UPDATE newsletter_jobs SET status='pending',attempts=0,claim_token=NULL,lease_until=NULL WHERE id=%s", (job_id,))
        self.assertEqual(len(self.renders("article")), 1)

    def test_capture_fencing_expired_or_replaced_claim(self):
        self.links = self.links[:1]
        self.article_metadata = {"source_published_at": "2024-02-29"}
        self.article_metadata.update(source_image=base64.b64encode(b"\xff\xd8\xffphoto").decode(),
                                     source_image_mime="image/jpeg", source_image_url="https://publisher.test/photo")
        sync_sources()
        job_id = self.jobs()[0]["id"]
        for replacement in (False, True):
            def invalidate():
                with connect() as db:
                    if replacement:
                        db.execute("UPDATE newsletter_jobs SET claim_token=%s WHERE id=%s", (uuid4(), job_id))
                    else:
                        db.execute("UPDATE newsletter_jobs SET lease_until=now()-interval '1 second' WHERE id=%s", (job_id,))
            self.capture_hook = invalidate
            self.assertTrue(process_one())
            job = self.jobs()[0]
            self.assertEqual(job["raw_content"], "")
            self.assertIsNone(job["article_captured_at"])
            self.assertIsNone(job["source_published_at"])
            for key in ("source_image", "source_image_mime", "source_image_url", "image_policy"):
                self.assertIsNone(job[key])
            self.assertEqual(self.model_inputs, [])
            with connect() as db:
                db.execute("UPDATE newsletter_jobs SET status='pending',attempts=0,claim_token=NULL,lease_until=NULL WHERE id=%s", (job_id,))
        self.capture_hook = None
        process_one()
        self.assertEqual(self.jobs()[0]["status"], "complete")

    def test_paused_missing_and_unconfigured_sources(self):
        self.watch["paused"] = True
        sync_sources()
        self.assertEqual(self.jobs(), [])
        self.assertEqual(self.renders("discover"), [])
        self.watch["paused"] = False
        sync_sources()
        self.watch["paused"] = True
        sync_sources()
        self.assertFalse(process_one())
        self.watch["paused"] = False
        sync_sources()
        self.present = False
        sync_sources()
        self.assertFalse(process_one())
        self.present = True
        sync_sources()
        with patch.dict(os.environ, {"LLM_API_KEY": ""}):
            self.assertFalse(process_one())
        self.assertEqual(self.renders("article"), [])

    def test_disabled_during_fetch_cannot_save_capture_or_call_model(self):
        self.links = self.links[:1]
        sync_sources()

        def disable():
            with connect() as db:
                db.execute("UPDATE newsletter_sources SET enabled=false WHERE id=%s", (WATCH,))

        self.capture_hook = disable
        process_one()
        job = self.jobs()[0]
        self.assertEqual(job["raw_content"], "")
        self.assertIsNone(job["captured_at"])
        self.assertEqual(self.model_inputs, [])

    def test_model_lease_expiry_keeps_capture_but_cannot_complete(self):
        self.links = self.links[:1]
        sync_sources()

        def expire():
            with connect() as db:
                db.execute("UPDATE newsletter_jobs SET lease_until=now()-interval '1 second'")

        self.model_hook = expire
        process_one()
        job = self.jobs()[0]
        self.assertEqual(job["status"], "processing")
        self.assertEqual(job["raw_content"], self.body)
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_stories").fetchone()["n"], 0)
        self.model_hook = None
        process_one()
        self.assertEqual(len(self.renders("article")), 1)
        self.assertEqual(self.jobs()[0]["status"], "complete")

    def test_listing_and_fragment_links_are_not_duplicate_article_jobs(self):
        self.links += [{"url": self.watch["url"] + "#section", "title": "Home"},
                       {"url": self.links[0]["url"] + "#body", "title": "Duplicate"}]
        sync_sources()
        self.assertEqual(len(self.jobs()), 3)

    def test_discovery_failure_is_durable_and_never_falls_back(self):
        self.fail_discovery = True
        with self.assertRaises(ServiceError):
            sync_sources()
        self.assertEqual(self.jobs(), [])
        with connect() as db:
            source = db.execute("SELECT * FROM newsletter_sources").fetchone()
            self.assertTrue(source["discovery_failed"])
            self.assertIn("discovery failed", source["error"])
        self.fail_discovery = False
        sync_sources()
        with connect() as db:
            source = db.execute("SELECT * FROM newsletter_sources").fetchone()
            self.assertFalse(source["discovery_failed"])
            self.assertIsNone(source["error"])
        del self.watch["fetch_backend"]
        with self.assertRaises(ServiceError):
            sync_sources()
        self.assertEqual(len(self.jobs()), 3)
        self.assertTrue(all(job["article_url"] for job in self.jobs()))

    def test_transition_blocks_pending_homepage_without_false_completion(self):
        del self.watch["fetch_backend"]
        sync_sources()
        self.assertEqual(len(self.jobs()), 1)
        self.watch["fetch_backend"] = "html_requests"
        sync_sources()
        legacy = self.jobs()[0]
        self.assertEqual(legacy["status"], "failed")
        self.assertIn("excluded from generation", legacy["error"])
        # Even manual retry cannot make a superseded homepage job claimable.
        with connect() as db:
            db.execute("UPDATE newsletter_jobs SET status='pending',available_at=now() WHERE id=%s", (legacy["id"],))
        for _ in range(3):
            process_one()
        self.assertFalse(process_one())
        self.assertEqual(self.jobs()[0]["attempts"], 0)
        self.assertTrue(all(data["source_url"] != self.watch["url"] for data in self.model_inputs))

    def test_short_body_is_rejected_before_model(self):
        self.links = self.links[:1]
        sync_sources()
        self.body = "Navigation only"
        process_one()
        self.assertEqual(self.jobs()[0]["status"], "failed")
        self.assertIsNone(self.jobs()[0]["article_captured_at"])
        self.assertEqual(self.model_inputs, [])

    def test_transition_preserves_completed_legacy_story_and_editorial_revision(self):
        del self.watch["fetch_backend"]
        sync_sources()
        with connect() as db:
            db.execute("UPDATE newsletter_jobs SET source_published_at='2024-02-29'")
        process_one()
        legacy = self.jobs()[0]
        with connect() as db:
            db.execute("UPDATE newsletter_stories SET body='Legacy editorial revision'")
        self.watch["fetch_backend"] = "html_webdriver"
        sync_sources()
        with connect() as db:
            self.assertEqual(db.execute("SELECT status FROM newsletter_jobs WHERE id=%s",
                                        (legacy["id"],)).fetchone()["status"], "complete")
            self.assertEqual(db.execute("SELECT body FROM newsletter_stories WHERE job_id=%s",
                                        (legacy["id"],)).fetchone()["body"], "Legacy editorial revision")


if __name__ == "__main__":
    unittest.main()
