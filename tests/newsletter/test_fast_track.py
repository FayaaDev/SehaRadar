"""Fast-track validation/intake checks and optional isolated PostgreSQL regressions."""
import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from unittest.mock import MagicMock, patch

import httpx
import psycopg
from fastapi import HTTPException
from fastapi.testclient import TestClient

from fixture import PNG
import test_assessment_schema as schema_checks
from newsletter.app import app
from newsletter.db import connect, initialize
from newsletter.digest import local_today, stories_for
from newsletter.fast_track import Submission, normalize_url, submit
from newsletter.publication import process_publication
from newsletter.services import ServiceError, StoryInput
from newsletter.worker import process_one


class FastTrackValidationTests(unittest.TestCase):
    payload = {"bot_id": 123, "telegram_user_id": 456, "telegram_chat_id": -5042654924,
               "message_id": 789, "url": "https://source.test/article"}

    def test_supplied_source_validation_and_entire_document_preservation(self):
        text = "# خبر المصدر\nSource: https://source.test/article\nImage: https://source.test/photo.png\n" + "أ" * 99900
        for changes in ({}, {"source_text": None, "source_title": None},
                        {"source_text": text, "source_title": "عنوان المصدر"},
                        {"source_text": "أ" * 100000, "source_title": "أ" * 500}):
            payload = Submission.model_validate(self.payload | changes)
            self.assertEqual(payload.source_text, changes.get("source_text"))
            self.assertEqual(payload.source_title, changes.get("source_title"))
        for field, values in (("source_text", ("", " \n\t", "# ---", "\u200b", "text\x00", "text\ud800", "a" * 100001, 123)),
                              ("source_title", ("", " \n", "title\x00", "title\ud800", "a" * 501, 123))):
            for value in values:
                with self.subTest(field=field, value=repr(value)[:80]), self.assertRaises(ValueError):
                    Submission.model_validate(self.payload | {field: value})

    def test_supplied_capture_insert_and_existing_identity_conflicts_without_database(self):
        text = "# Source headline\n\nEntire supplied evidence.\nImage: https://source.test/photo.png"
        title = "Source headline"
        saved = {"job_id": 42, "raw_content": text, "source_title": title,
                 "article_captured_at": datetime.now(timezone.utc)}
        for existing in (None, saved, saved | {"article_captured_at": None},
                         saved | {"raw_content": "Original evidence"}, saved | {"source_title": "Original title"}):
            db = MagicMock()
            db.execute.return_value.fetchone.side_effect = [None, existing, {"id": 42}, {"id": 43}]
            with self.subTest(existing=existing), patch("newsletter.fast_track.connect") as connection, \
                    patch("newsletter.fast_track.allowed_chat"), \
                    patch("newsletter.fast_track.items", return_value=[{"job_id": 42}]) as result:
                connection.return_value.__enter__.return_value = db
                payload = Submission.model_validate(self.payload | {"source_text": text, "source_title": title})
                if existing is not None and existing != saved:
                    with self.assertRaises(HTTPException) as error:
                        submit(payload)
                    self.assertEqual(error.exception.status_code, 409)
                    self.assertIn("existing job retained", error.exception.detail)
                    result.assert_not_called()
                else:
                    self.assertEqual(json.loads(submit(payload).body), {"job_id": 42})
                writes = [call for call in db.execute.call_args_list if "INSERT INTO newsletter_jobs" in call.args[0]]
                self.assertEqual(len(writes), int(existing is None))
                if writes:
                    self.assertEqual(writes[0].args[1], ("telegram-source-v1", title, self.payload["url"], text,
                        self.payload["url"], "telegram-acquisition-v1", "generation", True, True))
                    self.assertIn("statement_timestamp()", writes[0].args[0])
                self.assertFalse(any(call.args[0].startswith("UPDATE") for call in db.execute.call_args_list))

    def test_worker_uses_supplied_capture_without_network_or_acquisition_attempt(self):
        text = "# Source headline\n\nEntire supplied evidence."
        job = {"id": 42, "source_id": None, "fast_track": True, "assessment_policy": None,
               "acquisition_policy": "telegram-acquisition-v1", "article_captured_at": datetime.now(timezone.utc),
               "article_url": self.payload["url"], "raw_content": text, "source_title": "Source headline",
               "source_url": self.payload["url"], "attempts": 0}
        db = MagicMock()
        def execute(query, params=None):
            row = job if "SELECT j.*,j.source_id" in query else {"id": 1, "created_at": datetime.now(timezone.utc), "revision": 1}
            return MagicMock(fetchone=lambda: row, fetchall=lambda: [{"id": 1, "name": "Health", "description": "Health"}])
        db.execute.side_effect = execute
        def model(saved, columns):
            self.assertEqual(saved["raw_content"], text)
            self.assertEqual(saved["source_title"], job["source_title"])
            return StoryInput(headline="خبر", body="الفقرة الأولى.\n\nالفقرة الثانية.", column_id=columns[0]["id"])
        with patch("newsletter.worker.connect") as connection, \
                patch("newsletter.worker.recover_claims"), patch("newsletter.worker.llm_configured", return_value=True), \
                patch("newsletter.worker.record_event") as event, \
                patch("newsletter.worker.generate_story", side_effect=model) as generate, \
                patch("newsletter.worker.render_page", side_effect=AssertionError("supplied capture fetched")), \
                patch("newsletter.worker.screen", side_effect=AssertionError("manual classifier")), \
                patch("newsletter.worker.require_fresh_source", side_effect=AssertionError("manual freshness")):
            connection.return_value.__enter__.return_value = db
            self.assertTrue(process_one(job["id"], fast_track_only=True))
            generate.assert_called_once()
        acquisition = next(call for call in db.execute.call_args_list if "acquisition_attempts=acquisition_attempts+" in call.args[0])
        self.assertEqual(acquisition.args[1], ("generation", 0, 0, job["id"]))
        self.assertTrue(any("SET attempts=attempts+1" in call.args[0] for call in db.execute.call_args_list))
        self.assertIn("generation_completed", [call.args[2] for call in event.call_args_list])
        self.assertNotIn("acquisition_started", [call.args[2] for call in event.call_args_list])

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

    def test_supplied_document_bypasses_fetch_and_preserves_publication_on_replay(self):
        text = "# عنوان المصدر\nSource: https://source.test/article\nImage: https://source.test/photo.png\n" + "أ" * 99000
        item = self.submit(source_text=text, source_title="عنوان المصدر")
        with connect() as db:
            saved = db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (item["job_id"],)).fetchone()
        self.assertEqual(saved["raw_content"], text)
        self.assertEqual(saved["source_title"], "عنوان المصدر")
        self.assertEqual(saved["source_url"], self.payload["url"])
        self.assertIsNotNone(saved["article_captured_at"])
        self.assertEqual(saved["captured_at"], saved["article_captured_at"])
        self.assertEqual((saved["acquisition_phase"], saved["acquisition_attempts"], saved["attempts"]), ("generation", 0, 0))
        self.assertIsNone(saved["acquisition_method"])
        self.assertIsNone(saved["source_image"])
        self.assertIsNone(saved["source_image_url"])
        def model(job, columns):
            self.assertEqual(job["raw_content"], text)
            return StoryInput(headline="خبر", body="الفقرة الأولى.\n\nالفقرة الثانية.", column_id=columns[0]["id"])
        with patch("newsletter.worker.render_page", side_effect=AssertionError("supplied text fetched")), \
                patch("newsletter.worker.generate_story", side_effect=model), \
                patch("newsletter.worker.screen", side_effect=AssertionError("manual classifier")), \
                patch("newsletter.worker.require_fresh_source", side_effect=AssertionError("manual freshness")):
            self.assertTrue(process_one(item["job_id"], fast_track_only=True))
            self.assertFalse(process_one(item["job_id"], fast_track_only=True))
        with connect() as db:
            job = db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (item["job_id"],)).fetchone()
            story = db.execute("SELECT * FROM newsletter_stories WHERE job_id=%s", (item["job_id"],)).fetchone()
            db.execute("UPDATE newsletter_publications SET mutation_pending=true WHERE story_id=%s", (story["id"],))
        self.assertEqual((job["attempts"], job["acquisition_attempts"]), (1, 0))
        for delivered in (False, True):
            with connect() as db:
                if delivered:
                    db.execute("""UPDATE newsletter_publications SET delivered_at=now(),status='published',
                        mutation_pending=false,publication_url='https://public.test/article/' WHERE story_id=%s""", (story["id"],))
                publication = db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s", (story["id"],)).fetchone()
            replay = self.submit(message_id=900, source_text=text, source_title="عنوان المصدر")
            self.assertEqual(replay["job_id"], item["job_id"])
            self.assertEqual(replay["status"], "published" if delivered else "uncertain")
            response = self.api.post(self.path, json=self.payload | {"source_text": "Changed evidence"})
            self.assertEqual(response.status_code, 409)
            with connect() as db:
                self.assertEqual(db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (item["job_id"],)).fetchone(), job)
                self.assertEqual(db.execute("SELECT * FROM newsletter_stories WHERE id=%s", (story["id"],)).fetchone(), story)
                self.assertEqual(db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s", (story["id"],)).fetchone(), publication)

    def test_supplied_text_rejects_existing_uncaptured_url_without_reset(self):
        item = self.submit()
        for status in ("pending", "processing", "failed", "retired"):
            with connect() as db:
                db.execute("UPDATE newsletter_jobs SET status=%s WHERE id=%s", (status, item["job_id"]))
                before = db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (item["job_id"],)).fetchone()
            response = self.api.post(self.path, json=self.payload | {"message_id": 900, "source_text": "Supplied evidence"})
            self.assertEqual(response.status_code, 409, response.text)
            self.assertEqual(self.submit()["job_id"], item["job_id"])
            with connect() as db:
                self.assertEqual(db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (item["job_id"],)).fetchone(), before)
                self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_fast_track").fetchone()["n"], 1)

    def acquisition_failure(self, status="retired", **changes):
        item = self.submit(**changes)
        with connect() as db:
            db.execute("""UPDATE newsletter_jobs SET status=%s,acquisition_attempts=1,
                acquisition_cycle_attempts=1,acquisition_failure_code='access_restricted',
                error='Article acquisition failed: access_restricted' WHERE id=%s""", (status, item["job_id"]))
            db.execute("""INSERT INTO newsletter_events(job_id,event,attempt,detail)
                VALUES (%s,%s,1,'access_restricted')""",
                (item["job_id"], "acquisition_retired" if status == "retired" else "acquisition_failed"))
        return item

    def test_supplied_text_recovers_failed_and_retired_acquisition_preserving_history(self):
        for index, status in enumerate(("failed", "retired")):
            item = self.acquisition_failure(status, url=f"https://source.test/recover/{index}")
            with connect() as db:
                before = db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (item["job_id"],)).fetchone()
                events = db.execute("SELECT * FROM newsletter_events WHERE job_id=%s ORDER BY id", (item["job_id"],)).fetchall()
                provenance = db.execute("SELECT * FROM newsletter_fast_track WHERE job_id=%s", (item["job_id"],)).fetchone()
            payload = {"url": item["url"], "message_id": 900 + index,
                       "source_text": "# Supplied evidence\nEntire document.", "source_title": "Supplied title"}
            recovered = self.submit(**payload)
            self.assertEqual((recovered["job_id"], recovered["status"]), (item["job_id"], "pending"))
            with connect() as db:
                saved = db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (item["job_id"],)).fetchone()
                changed = {key for key in before if before[key] != saved[key]}
                self.assertEqual(changed, {"status", "raw_content", "source_title", "captured_at",
                                          "article_captured_at", "acquisition_phase", "available_at", "error"})
                self.assertEqual(saved["raw_content"], payload["source_text"])
                self.assertEqual(saved["captured_at"], saved["article_captured_at"])
                self.assertEqual(saved["acquisition_phase"], "generation")
                self.assertEqual(db.execute("SELECT * FROM newsletter_events WHERE job_id=%s ORDER BY id", (item["job_id"],)).fetchall()[:len(events)], events)
                self.assertEqual(db.execute("SELECT * FROM newsletter_fast_track WHERE id=%s", (provenance["id"],)).fetchone(), provenance)
            self.assertEqual(self.submit(**payload)["job_id"], item["job_id"])
            with connect() as db:
                self.assertEqual(db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (item["job_id"],)).fetchone(), saved)
            with patch("newsletter.worker.render_page", side_effect=AssertionError("recovered text fetched")), \
                    patch("newsletter.worker.generate_story", side_effect=lambda job, columns: StoryInput(
                        headline="خبر", body="الفقرة الأولى.\n\nالفقرة الثانية.", column_id=columns[0]["id"])):
                self.assertTrue(process_one(item["job_id"], fast_track_only=True))
            with connect() as db:
                generated = db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (item["job_id"],)).fetchone()
                self.assertEqual((generated["status"], generated["attempts"], generated["acquisition_attempts"]), ("complete", 1, 1))
                self.assertEqual(generated["raw_content"], payload["source_text"])

    def test_supplied_recovery_rejects_unsafe_acquisition_states_without_changes(self):
        assignments = ("raw_content='Existing evidence'", "article_captured_at=now()", "captured_at=now()",
                       "attempts=1", "claim_token='00000000-0000-0000-0000-000000000001'",
                       "lease_until=now()-interval '1 second'", "acquisition_phase='generation'",
                       "acquisition_method='http'", "acquisition_failure_code=NULL",
                       "status='processing'", "status='complete'")
        for index, assignment in enumerate(assignments + ("llm_event", "story", "uncertain_publication", "no_failure_event")):
            item = self.acquisition_failure(url=f"https://source.test/unsafe/{index}")
            with connect() as db:
                if assignment == "llm_event":
                    db.execute("INSERT INTO newsletter_events(job_id,event) VALUES (%s,'llm_started')", (item["job_id"],))
                elif assignment in ("story", "uncertain_publication"):
                    story = db.execute("""INSERT INTO newsletter_stories(job_id,column_id,headline,body)
                        SELECT %s,id,'Headline','Body' FROM newsletter_columns LIMIT 1 RETURNING id""", (item["job_id"],)).fetchone()
                    if assignment == "uncertain_publication":
                        db.execute("""INSERT INTO newsletter_publications(story_id,integration_id,mutation_pending)
                            VALUES (%s,'00000000-0000-0000-0000-000000000001',true)""", (story["id"],))
                elif assignment == "no_failure_event":
                    # A matching, durable failure record is required, not just a status.
                    db.execute("UPDATE newsletter_jobs SET acquisition_attempts=2 WHERE id=%s", (item["job_id"],))
                else:
                    db.execute("UPDATE newsletter_jobs SET " + assignment + " WHERE id=%s", (item["job_id"],))
                before = db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (item["job_id"],)).fetchone()
            with self.subTest(assignment=assignment):
                response = self.api.post(self.path, json=self.payload | {"url": item["url"], "message_id": 950, "source_text": "Supplied evidence"})
                self.assertEqual(response.status_code, 409, response.text)
                with connect() as db:
                    self.assertEqual(db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (item["job_id"],)).fetchone(), before)
                    self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_fast_track WHERE job_id=%s", (item["job_id"],)).fetchone()["n"], 1)

    def test_supplied_recovery_serializes_with_worker_claim_and_fences_old_token(self):
        item = self.acquisition_failure("failed")
        payload = self.payload | {"message_id": 900, "source_text": "Supplied evidence"}
        with ThreadPoolExecutor(max_workers=2) as pool:
            with connect() as db, db.transaction():
                db.execute("SELECT id FROM newsletter_jobs WHERE id=%s FOR UPDATE", (item["job_id"],))
                future = pool.submit(self.api.post, self.path, json=payload)
                db.execute("""UPDATE newsletter_jobs SET status='processing',
                    claim_token='00000000-0000-0000-0000-000000000001',lease_until=now()+interval '5 minutes'
                    WHERE id=%s""", (item["job_id"],))
            self.assertEqual(future.result(timeout=10).status_code, 409)
        with connect() as db:
            db.execute("UPDATE newsletter_jobs SET status='failed',claim_token=NULL,lease_until=NULL WHERE id=%s", (item["job_id"],))
        with ThreadPoolExecutor(max_workers=4) as pool:
            responses = list(pool.map(lambda _: self.api.post(self.path, json=payload), range(4)))
        self.assertEqual([r.status_code for r in responses], [200] * 4)
        with connect() as db:
            stale = db.execute("""UPDATE newsletter_jobs SET raw_content='stale worker capture'
                WHERE id=%s AND claim_token='00000000-0000-0000-0000-000000000001'
                AND status='processing' AND lease_until>clock_timestamp() RETURNING id""", (item["job_id"],)).fetchone()
            self.assertIsNone(stale)
            self.assertEqual(db.execute("SELECT raw_content FROM newsletter_jobs WHERE id=%s", (item["job_id"],)).fetchone()["raw_content"], payload["source_text"])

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
