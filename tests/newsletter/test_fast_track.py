"""Fast-track contract and fenced SQL, run only in coordinator's isolated smoke."""
import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from unittest.mock import patch

import httpx
import psycopg
from fastapi.testclient import TestClient

from fixture import PNG
import test_assessment_schema as schema_checks
from newsletter.app import app
from newsletter.db import connect, initialize
from newsletter.digest import local_today, stories_for
from newsletter.fast_track import normalize_url
from newsletter.publication import process_publication
from newsletter.services import ServiceError, StoryInput
from newsletter.worker import process_one


class FastTrackValidationTests(unittest.TestCase):
    def test_url_identity_preserves_query_and_rejects_malformed_urls(self):
        self.assertEqual(normalize_url("HTTPS://Example.COM:443/a?x=1#part"), "https://example.com/a?x=1")
        self.assertNotEqual(normalize_url("https://example.com/a?x=1"), normalize_url("https://example.com/a?x=2"))
        for url in ("file:///tmp/source", "https://user:secret@example.com/a", "https://example.com:0/a",
                    "https://example.com:bad/a", "https://example.com/a\n", "https://example.com/\\a"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                normalize_url(url)


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required")
class FastTrackTests(unittest.TestCase):
    drop_schema = schema_checks.AssessmentSchemaTests.drop_schema
    path = "/api/telegram/fast-track"
    payload = {"bot_id": 123, "telegram_user_id": 456, "telegram_chat_id": -5042654924,
               "message_id": 789, "url": "https://source.test/article"}

    def setUp(self):
        schema_checks.AssessmentSchemaTests.setUp(self)
        env = patch.dict(os.environ, {"APP_TOKEN": "operator-secret", "EPINEWS_TELEGRAM_FEEDBACK_TOKEN": "bot-secret",
            "EPINEWS_TELEGRAM_CHAT_ID": str(self.payload["telegram_chat_id"]),
            "EPINEWS_GHOST_ONLY": "true", "EPINEWS_REQUIRE_APPROVAL": "true",
            "LLM_BASE_URL": "http://model.test", "LLM_API_KEY": "test", "LLM_MODEL": "test",
            "GHOST_API_URL": "http://ghost.test", "GHOST_PUBLIC_URL": "https://public.test",
            "GHOST_ADMIN_API_KEY": "a" * 24 + ":" + "b" * 64, "ASSESSMENT_ENABLED": "false"})
        env.start()
        self.addCleanup(env.stop)
        self.api = TestClient(app, headers={"Authorization": "Bearer bot-secret"})
        self.addCleanup(self.api.close)
        self.posts = []
        self.creates = []
        self.failure = None

    def submit(self, **changes):
        response = self.api.post(self.path, json=self.payload | changes)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        return response.json()

    def generate(self, item, published=None, callback=None, source_image=None):
        page = {"text": "Saved source evidence " * 30, "url": "https://source.test/final",
                "title": "Actual source", "source_published_at": published}
        if source_image:
            page.update(source_image)
        def model(job, columns):
            with connect() as db:
                saved = db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (job["id"],)).fetchone()
                self.assertEqual(saved["raw_content"], page["text"])
                self.assertIsNotNone(saved["article_captured_at"])
            if callback:
                callback(job)
            return StoryInput(headline="خبر المصدر", body="الفقرة الأولى.\n\nالفقرة الثانية.", column_id=columns[0]["id"])
        with patch("newsletter.worker.render_page", return_value=page) as render, \
                patch("newsletter.worker.generate_story", side_effect=model), \
                patch("newsletter.worker.screen", side_effect=AssertionError("manual health gate")), \
                patch("newsletter.worker.require_fresh_source", side_effect=AssertionError("manual freshness gate")):
            self.assertTrue(process_one(item["job_id"], fast_track_only=True))
            render.assert_called_once()
        with connect() as db:
            return db.execute("SELECT id FROM newsletter_stories WHERE job_id=%s", (item["job_id"],)).fetchone()

    def ghost(self, request):
        if request.method == "GET":
            return httpx.Response(200, json={"posts": self.posts})
        self.assertEqual(request.method, "POST")
        payload = json.loads(request.content)["posts"][0]
        self.assertNotIn("published_at", payload)
        self.creates.append(payload)
        if self.failure == "reject":
            return httpx.Response(422, json={"errors": ["private provider detail"]})
        if self.failure == "timeout-before":
            raise httpx.ReadTimeout("private detail", request=request)
        post = payload | {"id": f"{len(self.creates):024x}", "updated_at": "2026-10-17T00:00:00Z", "url": "https://public.test/article/"}
        post["published_at"] = datetime.now(timezone.utc).isoformat()
        post["tags"] = [tag | {"id": f"{i + 1:024x}", "slug": tag.get("slug", tag["name"].lstrip("#")), "visibility": "internal" if tag["name"].startswith("#") else "public"}
                        for i, tag in enumerate(payload["tags"])]
        if self.failure == "scheduled":
            post["status"] = "scheduled"
        self.posts.append(post)
        if self.failure == "timeout-after":
            raise httpx.ReadTimeout("private detail", request=request)
        return httpx.Response(201, json={"posts": [post]})

    def publish(self, story_id):
        client = httpx.Client
        with patch.dict(os.environ, {"GHOST_PUBLISHING_ENABLED": "true"}), \
                patch("newsletter.publication.httpx.Client", side_effect=lambda **kw: client(transport=httpx.MockTransport(self.ghost), **kw)), \
                patch("newsletter.publication.generate_image") as generate_image, \
                patch("newsletter.publication.require_fresh_source", side_effect=AssertionError("manual freshness")), \
                patch("newsletter.publication.relevance_configuration", side_effect=AssertionError("manual classifier")), \
                patch("newsletter.publication.assessment.configured_model", side_effect=AssertionError("manual Jev")):
            self.assertTrue(process_publication(story_id))
            generate_image.assert_not_called()

    def due(self, story_id):
        with connect() as db:
            db.execute("UPDATE newsletter_publications SET available_at=now(),status='pending' WHERE story_id=%s", (story_id,))

    def test_auth_chat_validation_and_credential_isolation(self):
        for token in ("", "operator-secret", "wrong"):
            response = self.api.post(self.path, json=self.payload, headers={"Authorization": "Bearer " + token})
            self.assertEqual(response.status_code, 401)
        self.assertEqual(self.api.get("/api/status").status_code, 401)
        for changes in ({"url": "file:///secret"}, {"policy": "automatic"}, {"bot_id": True},
                        {"message_id": 0}, {"telegram_user_id": -2}, {"url": "https://u:secret@example.test"}):
            response = self.api.post(self.path, json=self.payload | changes)
            self.assertEqual(response.status_code, 422, response.text)
            self.assertNotIn("secret", response.text)
        self.assertEqual(self.api.post(self.path, json=self.payload | {"telegram_chat_id": -99}).status_code, 403)
        with patch.dict(os.environ, {"EPINEWS_TELEGRAM_FEEDBACK_TOKEN": "operator-secret"}):
            self.assertEqual(self.api.post(self.path, json=self.payload).status_code, 503)

    def test_concurrent_dedup_multi_url_and_actor_provenance(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.submit(), range(4)))
        self.assertEqual(len({item["job_id"] for item in results}), 1)
        original = results[0]
        replay = self.submit(message_id=790, url="https://SOURCE.test:443/article#section")
        self.assertEqual(replay["job_id"], original["job_id"])
        other = self.submit(url="https://source.test/other")
        self.assertNotEqual(other["job_id"], original["job_id"])
        self.assertEqual(self.api.post(self.path, json=self.payload | {"telegram_user_id": 999}).status_code, 409)
        response = self.api.get(self.path, params={key: self.payload[key] for key in ("bot_id", "telegram_chat_id", "message_id")})
        self.assertEqual(len(response.json()["items"]), 2)
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_jobs").fetchone()["n"], 2)
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_sources").fetchone()["n"], 0)
            for command in ("UPDATE newsletter_fast_track SET telegram_user_id=999", "DELETE FROM newsletter_fast_track"):
                with self.assertRaises(psycopg.errors.RaiseException):
                    db.execute(command)
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda _: initialize(), range(2)))
        self.assertEqual(self.submit()["job_id"], original["job_id"])

    def test_message_status_does_not_truncate_large_intakes(self):
        for index in range(101):
            self.submit(url=f"https://source.test/article/{index}")
        params = {key: self.payload[key] for key in ("bot_id", "telegram_chat_id", "message_id")}
        response = self.api.get(self.path, params=params)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["items"]), 101)
        del params["message_id"]
        self.assertEqual(len(self.api.get(self.path, params=params).json()["items"]), 100)

    def test_old_missing_future_dates_direct_publication_without_source_image_or_ai(self):
        for index, published in enumerate((None, date(2019, 1, 2), date(2099, 1, 2))):
            with self.subTest(published=published):
                self.posts.clear()
                item = self.submit(message_id=800 + index, url=f"https://source.test/{index}")
                story = self.generate(item, published)
                with connect() as db:
                    publication = db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s", (story["id"],)).fetchone()
                    self.assertEqual((publication["ghost_status"], publication["ghost_only"]), ("published", False))
                    self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_assessments").fetchone()["n"], 0)
                    job = db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (item["job_id"],)).fetchone()
                    snapshot = db.execute("SELECT * FROM newsletter_stories WHERE id=%s", (story["id"],)).fetchone()
                before = datetime.now(timezone.utc)
                self.publish(story["id"])
                after = datetime.now(timezone.utc)
                payload = self.creates[-1]
                self.assertEqual(payload["status"], "published")
                self.assertNotIn("feature_image", payload)
                self.assertIn("https://source.test/final", payload["html"])
                self.assertNotIn("published_at", payload)
                published_at = self.posts[0]["published_at"]
                self.assertLessEqual(before, datetime.fromisoformat(published_at))
                self.assertLessEqual(datetime.fromisoformat(published_at), after)
                replay = self.submit(message_id=900 + index, url=f"https://source.test/{index}")
                self.assertEqual(replay["status"], "published")
                self.assertEqual(replay["publication_url"], "https://public.test/article/")
                self.due(story["id"])
                self.publish(story["id"])
                self.assertEqual(self.posts[0]["published_at"], published_at)
                news_date = published or local_today()
                with connect() as db, patch("newsletter.digest.lookup", return_value=self.posts[0]):
                    selected = stories_for(db, news_date, news_date)
                self.assertEqual([entry["id"] for entry in selected], [story["id"]])
                self.assertEqual(selected[0]["news_date"], news_date.isoformat())
                with connect() as db:
                    self.assertEqual(db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (item["job_id"],)).fetchone(), job)
                    self.assertEqual(job["source_published_at"], published)
                    self.assertEqual(db.execute("SELECT * FROM newsletter_stories WHERE id=%s", (story["id"],)).fetchone(), snapshot)
                # Simulate removal after delivery: neither intake nor reconciliation recreates.
                self.posts.clear()
                self.due(story["id"])
                self.publish(story["id"])
                self.assertEqual(len(self.creates), index + 1)

    def test_captured_source_image_is_uploaded_and_attached_without_ai(self):
        item = self.submit()
        story = self.generate(item, source_image={"source_image": PNG, "source_image_mime": "image/png",
            "source_image_url": "https://source.test/photo.png"})
        with connect() as db:
            job = db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (item["job_id"],)).fetchone()
        self.assertEqual(job["image_policy"], "source-first-v1")
        self.assertEqual(bytes(job["source_image"]), PNG)
        self.assertEqual(job["source_image_mime"], "image/png")
        self.assertEqual(job["source_image_url"], "https://source.test/photo.png")
        image_url = "https://public.test/content/images/2026/10/source.png"
        def upload(client, row):
            self.assertEqual(bytes(row["generated_image"]), PNG)
            self.assertEqual(row["image_mime"], "image/png")
            return image_url
        with patch("newsletter.publication.upload_image", side_effect=upload) as upload_image:
            self.publish(story["id"])
            upload_image.assert_called_once()
        payload = self.creates[-1]
        self.assertEqual(payload["status"], "published")
        self.assertEqual(payload["feature_image"], image_url)
        self.assertEqual(payload["feature_image_alt"], "خبر المصدر")
        self.assertEqual(payload["feature_image_caption"], "المصدر: Actual source")
        with connect() as db:
            publication = db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s", (story["id"],)).fetchone()
        self.assertEqual(publication["status"], "published")
        self.assertEqual(bytes(publication["generated_image"]), PNG)
        self.assertEqual(publication["image_url"], image_url)

    def test_legacy_null_image_policy_fast_track_publishes_without_images(self):
        item = self.submit()
        story = self.generate(item)
        with connect() as db:
            db.execute("UPDATE newsletter_jobs SET image_policy=NULL WHERE id=%s", (item["job_id"],))
        with patch("newsletter.publication.upload_image") as upload_image:
            self.publish(story["id"])
            upload_image.assert_not_called()
        self.assertEqual(self.creates[-1]["status"], "published")
        self.assertNotIn("feature_image", self.creates[-1])

    def test_model_failure_retains_evidence_attempt_budget_and_fencing(self):
        item = self.submit()
        page = {"text": "Saved evidence " * 30, "url": self.payload["url"], "title": "Source", "source_published_at": None}
        with patch("newsletter.worker.render_page", return_value=page) as render, \
                patch("newsletter.worker.generate_story", side_effect=ServiceError("Model unavailable")):
            process_one(item["job_id"], fast_track_only=True)
            with connect() as db:
                row = db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (item["job_id"],)).fetchone()
                self.assertEqual((row["status"], row["attempts"], row["raw_content"]), ("failed", 1, page["text"]))
                db.execute("UPDATE newsletter_jobs SET available_at=now() WHERE id=%s", (item["job_id"],))
            process_one(item["job_id"], fast_track_only=True)
            render.assert_called_once()
        self.assertEqual(self.submit()["status"], "retired")
        second = self.submit(url="https://source.test/fenced")
        def expire(job):
            with connect() as db:
                db.execute("UPDATE newsletter_jobs SET lease_until=now()-interval '1 second' WHERE id=%s", (job["id"],))
        self.assertIsNone(self.generate(second, callback=expire))
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_publications").fetchone()["n"], 0)

    def test_discovery_independence_and_normal_job_compatibility(self):
        item = self.submit()
        self.assertFalse(process_one())
        self.assertIsNotNone(self.generate(item))
        with connect() as db:
            automatic = schema_checks.AssessmentSchemaTests.story(self, db)
            db.execute("UPDATE newsletter_jobs SET status='pending' WHERE id=%s", (automatic["job_id"],))
            db.execute("UPDATE newsletter_sources SET enabled=false")
        self.assertFalse(process_one())
        self.assertFalse(process_one(fast_track_only=True))
        with connect() as db:
            db.execute("UPDATE newsletter_sources SET enabled=true")
        with patch("newsletter.worker.require_fresh_source", side_effect=ServiceError("automatic gate")) as gate, \
                patch("newsletter.worker.generate_story", side_effect=AssertionError("automatic bypass")):
            self.assertTrue(process_one())
            gate.assert_called_once()

    def test_missing_model_and_extraction_failure_never_generate_or_publish(self):
        item = self.submit()
        with patch.dict(os.environ, {"LLM_API_KEY": ""}), \
                patch("newsletter.worker.render_page", side_effect=AssertionError("capture without model")):
            self.assertFalse(process_one(item["job_id"], fast_track_only=True))
        with connect() as db:
            row = db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (item["job_id"],)).fetchone()
            self.assertEqual((row["status"], row["attempts"]), ("pending", 0))
        with patch("newsletter.worker.render_page", side_effect=ServiceError("Rendered page unavailable or invalid")), \
                patch("newsletter.worker.generate_story", side_effect=AssertionError("model after failed extraction")):
            self.assertTrue(process_one(item["job_id"], fast_track_only=True))
        with connect() as db:
            row = db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (item["job_id"],)).fetchone()
            self.assertEqual((row["status"], row["attempts"]), ("failed", 0))
            self.assertIsNone(row["article_captured_at"])
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_publications").fetchone()["n"], 0)

    def test_manual_paragraph_constraint_is_enforced_before_atomic_completion(self):
        item = self.submit()
        page = {"text": "Saved evidence " * 30, "url": self.payload["url"], "title": "Source", "source_published_at": None}
        with connect() as db:
            column_id = db.execute("SELECT id FROM newsletter_columns ORDER BY id LIMIT 1").fetchone()["id"]
        with patch("newsletter.worker.render_page", return_value=page), \
                patch("newsletter.worker.generate_story", return_value=StoryInput(
                    headline="خبر", body="فقرة واحدة فقط.", column_id=column_id)):
            self.assertTrue(process_one(item["job_id"], fast_track_only=True))
        with connect() as db:
            row = db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (item["job_id"],)).fetchone()
            self.assertEqual(row["status"], "failed")
            self.assertEqual(row["raw_content"], page["text"])
            self.assertIn("two paragraphs", row["error"])
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_stories").fetchone()["n"], 0)

    def test_ambiguous_writes_reconcile_and_absence_never_recreates(self):
        for index, failure in enumerate(("timeout-after", "timeout-before", "scheduled", "reject")):
            with self.subTest(failure=failure):
                self.posts.clear()
                self.failure = failure
                item = self.submit(message_id=1000 + index, url=f"https://source.test/failure-{index}")
                story = self.generate(item, date(2099, 1, 2))
                before = len(self.creates)
                self.publish(story["id"])
                with connect() as db:
                    row = db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s", (story["id"],)).fetchone()
                self.assertEqual(row["mutation_pending"], failure != "reject")
                self.assertNotIn("private detail", row["error"])
                self.assertNotIn("future source date", row["error"])
                if failure == "scheduled":
                    self.assertIn("immediate publication", row["error"])
                self.failure = None
                self.due(story["id"])
                self.publish(story["id"])
                self.assertEqual(len(self.creates), before + (2 if failure == "reject" else 1))
                with connect() as db:
                    row = db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s", (story["id"],)).fetchone()
                self.assertEqual(row["status"], "published" if failure in ("timeout-after", "reject") else "blocked")
