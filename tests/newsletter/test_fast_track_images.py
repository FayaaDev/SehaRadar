"""Reply-image intake and real image-worker branches, with offline Ghost transport."""
import base64
import hashlib
import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import httpx
import psycopg
from fastapi import HTTPException
from fastapi.testclient import TestClient

from newsletter.app import app
from newsletter import fast_track as f, publication as p
from newsletter.db import connect, initialize
from newsletter.services import StoryInput
from newsletter.worker import process_one
import test_fast_track as fast_track_tests
from fixture import PNG


PATH = "/api/telegram/fast-track/image"
PAYLOAD = {"bot_id": 123, "telegram_user_id": 999, "telegram_chat_id": -5042654924,
           "message_id": 790, "source_message_id": 789,
           "image_base64": base64.b64encode(PNG).decode(), "image_mime": "image/png"}
TEXT = "# Source\n\nSaved Markdown.\nImage caption: Caption <unsafe>\nImage credit: Credit & owner\n"
SOURCE = {"id": 1, "job_id": 42, "raw_content": TEXT, "article_captured_at": datetime.now(timezone.utc),
          "acquisition_policy": "telegram-acquisition-v1", "acquisition_method": None, "source_image": None,
          "status": "pending", "attempts": 0, "claim_active": False}
ENV = {"APP_TOKEN": "operator-secret", "EPINEWS_TELEGRAM_FEEDBACK_TOKEN": "bot-secret",
       "EPINEWS_TELEGRAM_CHAT_ID": str(PAYLOAD["telegram_chat_id"]), "GHOST_PUBLISHING_ENABLED": "true",
       "GHOST_API_URL": "http://ghost.test", "GHOST_PUBLIC_URL": "https://public.test",
       "GHOST_ADMIN_API_KEY": "a" * 24 + ":" + "b" * 64}
IMAGE_URL = "https://public.test/content/images/upload.png"
REAL_CLIENT = httpx.Client


class ReplyImageTests(unittest.TestCase):
    def intake(self, *, sources=None, previous=None, publication=None, changes=None, occupied=None, db=None):
        db = MagicMock() if db is None else db
        def execute(query, params=None):
            if "SELECT * FROM newsletter_fast_track_images" in query:
                return MagicMock(fetchone=lambda: previous)
            if "SELECT f.id,f.job_id" in query:
                return MagicMock(fetchall=lambda: [SOURCE] if sources is None else sources)
            if "SELECT 1 FROM newsletter_fast_track_images" in query:
                return MagicMock(fetchone=lambda: occupied)
            if "SELECT p.*" in query:
                return MagicMock(fetchone=lambda: publication)
            return MagicMock()
        db.execute.side_effect = execute
        with patch.dict(os.environ, ENV), patch.object(f, "connect") as connection:
            connection.return_value.__enter__.return_value = db
            response = f.submit_image(f.ImageSubmission.model_validate(PAYLOAD | (changes or {})))
        return json.loads(response.body), db

    def test_durable_bytes_metadata_and_different_human_actor(self):
        result, db = self.intake()
        self.assertEqual(result, {"job_id": 42, "message_id": 790, "source_message_id": 789,
                                 "image_sha256": hashlib.sha256(PNG).hexdigest(), "status": "accepted"})
        saved = next(c for c in db.execute.call_args_list if "UPDATE newsletter_jobs" in c.args[0])
        self.assertEqual(saved.args[1], (PNG, "image/png", False, f.UPLOAD_POLICY, 42))
        receipt = next(c for c in db.execute.call_args_list if "INSERT INTO newsletter_fast_track_images" in c.args[0])
        self.assertEqual(receipt.args[1][-3:], ("Caption <unsafe>", "Credit & owner", "accepted"))
        self.assertEqual([c.args[1][0] for c in db.execute.call_args_list if "pg_advisory_xact_lock" in c.args[0]],
                         [710309, 710304, 710306])

    def test_exact_replay_is_read_only_and_conflicts_reject(self):
        previous = PAYLOAD | {"job_id": 42, "image_sha256": hashlib.sha256(PNG).hexdigest(), "status": "accepted"}
        result, db = self.intake(previous=previous)
        self.assertEqual(result["job_id"], 42)
        self.assertFalse(any("UPDATE" in c.args[0] or "INSERT" in c.args[0] for c in db.execute.call_args_list))
        for changes in ({"telegram_user_id": 456}, {"source_message_id": 788},
                        {"image_base64": base64.b64encode(PNG + b"changed").decode()}):
            with self.subTest(changes=changes), self.assertRaises(HTTPException) as caught:
                self.intake(previous=previous, changes=changes)
            self.assertEqual(caught.exception.status_code, 409)
        with self.assertRaises(HTTPException) as caught:
            self.intake(occupied={"job_id": 42})
        self.assertEqual(caught.exception.status_code, 409)

    def test_source_not_ready_ambiguous_and_not_supplied(self):
        for sources, status, detail in (([], 409, "Source attachment not ready"),
                ([SOURCE | {"article_captured_at": None}], 409, "Source attachment not ready"),
                ([SOURCE, SOURCE | {"id": 2}], 409, "exactly one"),
                ([SOURCE | {"acquisition_method": "http"}], 422, "supplied Markdown")):
            with self.subTest(sources=sources), self.assertRaises(HTTPException) as caught:
                self.intake(sources=sources)
            self.assertEqual(caught.exception.status_code, status)
            self.assertIn(detail, caught.exception.detail)

    def test_existing_image_ownership_is_preserved_without_resetting_outbox(self):
        empty = dict.fromkeys(("generated_image", "image_url", "image_attempted", "image_completed", "image_mutation_pending"), None)
        for field in empty:
            result, db = self.intake(publication=empty | {field: True})
            self.assertEqual(result["status"], "preserved")
            update = next(c for c in db.execute.call_args_list if "UPDATE newsletter_jobs" in c.args[0])
            self.assertTrue(update.args[1][2])
            self.assertFalse(any("UPDATE newsletter_publications" in c.args[0] for c in db.execute.call_args_list))

    def test_terminal_undelivered_jobs_reject_without_writing_or_resetting_generation(self):
        for changes in ({"status": "retired"}, {"status": "skipped"}, {"status": "complete"},
                {"status": "failed", "attempts": 2}, {"status": "pending", "attempts": 2},
                {"status": "processing", "attempts": 2, "claim_active": False}):
            db = MagicMock()
            with self.subTest(changes=changes), self.assertRaises(HTTPException) as caught:
                self.intake(sources=[SOURCE | changes], db=db)
            self.assertEqual(caught.exception.status_code, 409)
            self.assertEqual(caught.exception.detail, "Source article has no active generation or delivery")
            self.assertFalse(any(c.args[0].lstrip().startswith(("INSERT", "UPDATE", "DELETE"))
                                 for c in db.execute.call_args_list))

    def test_live_generation_pending_publication_and_delivered_jobs_still_accept(self):
        empty = dict.fromkeys(("generated_image", "image_url", "image_attempted", "image_completed", "image_mutation_pending"), None)
        for changes, publication in (({"status": "failed", "attempts": 1}, None),
                ({"status": "processing", "attempts": 2, "claim_active": True}, None),
                ({"status": "complete"}, empty | {"delivered_at": None}),
                ({"status": "retired"}, empty | {"delivered_at": datetime.now(timezone.utc)})):
            with self.subTest(changes=changes, publication=publication):
                result, _ = self.intake(sources=[SOURCE | changes], publication=publication)
                self.assertEqual(result["status"], "accepted")
        for status in ("retired", "skipped"):
            with self.subTest(status=status), self.assertRaises(HTTPException):
                self.intake(sources=[SOURCE | {"status": status}], publication=empty | {"delivered_at": None})

    def test_route_auth_chat_validation_and_size(self):
        with patch.dict(os.environ, ENV), patch("newsletter.app.initialize"), TestClient(app) as api, \
                patch.object(f, "connect") as connection:
            for token in ("", "operator-secret", "wrong"):
                self.assertEqual(api.post(PATH, json=PAYLOAD, headers={"Authorization": "Bearer " + token}).status_code, 401)
            headers = {"Authorization": "Bearer bot-secret"}
            self.assertEqual(api.post(PATH, json=PAYLOAD | {"telegram_chat_id": -1}, headers=headers).status_code, 403)
            for changes in ({"telegram_user_id": 0}, {"telegram_user_id": True}, {"bot_id": "123"},
                    {"source_message_id": 790}, {"image_base64": "!"}, {"image_mime": "image/jpeg"},
                    {"image_mime": "image/gif"}, {"image_base64": base64.b64encode(b"<svg/>").decode()},
                    {"image_base64": "a" * (4 * ((f.MAX_UPLOAD_BYTES + 2) // 3) + 1)}):
                with self.subTest(changes=str(changes)[:80]):
                    self.assertEqual(api.post(PATH, json=PAYLOAD | changes, headers=headers).status_code, 422)
            connection.assert_not_called()
        # Decoded limit independently enforced at a non-multiple-of-three boundary.
        with patch.object(f, "MAX_UPLOAD_BYTES", len(PNG) - 1), self.assertRaises(HTTPException):
            self.intake()

    def test_metadata_is_single_line_text_and_escaped(self):
        self.assertEqual(f.markdown_image_metadata("image Caption: One\nIMAGE CREDIT: Two\nImage caption: Three"), ("One", "Two"))
        self.assertEqual(f.markdown_image_metadata("Image caption:\nBody text\nImage credit:\n"), ("", ""))
        self.assertEqual(p.source_image_caption({"image_policy": f.UPLOAD_POLICY,
            "caption": "<img onerror=x>", "credit": "A & B"}), "&lt;img onerror=x&gt;<br>A &amp; B")

    def image_worker(self, *, mode="ok", pending=False, generated=None, completed=False, rejected=False):
        row = {"story_id": 1, "integration_id": "identity", "ghost_id": "a" * 24,
               "image_policy": f.UPLOAD_POLICY, "source_image": PNG, "source_image_mime": "image/png",
               "generated_image": generated, "image_mime": "image/png" if generated else None,
               "image_url": None, "image_completed": completed, "image_mutation_pending": pending,
               "image_attempted": False, "source_image_rejected": rejected, "caption": "Caption <unsafe>", "credit": "Owner & Co"}
        post = {"id": "a" * 24, "title": "Edited headline", "html": "<p>Edited body</p>",
                "status": "published", "updated_at": "2026-10-22T00:00:00Z", "url": "https://public.test/article/",
                "tags": [{"id": "b" * 24, "slug": "newsroom-identity", "name": "#newsroom-identity", "visibility": "internal"}]}
        if mode == "draft":
            post["status"] = "draft"
        if mode == "editor-image":
            post["feature_image"] = "https://public.test/content/images/editor.png"
        if mode == "editor-removal":
            post["feature_image_caption"] = "Previous editor image"
        if mode == "all-null-removal":
            post.update(feature_image=None, feature_image_alt=None, feature_image_caption=None)
        db = MagicMock()
        def execute(query, params=None):
            if "pg_try_advisory_lock" in query:
                return MagicMock(fetchone=lambda: {"locked": True})
            if "SELECT p.*" in query:
                return MagicMock(fetchall=lambda: [] if row["image_completed"] else [row.copy()])
            if "SET generated_image=" in query:
                row.update(generated_image=params[0], image_mime=params[1])
            if "SET image_url=" in query:
                row["image_url"] = params[0]
            if "SET image_completed=true" in query:
                row["image_completed"] = True
            if "SET image_mutation_pending=true" in query:
                row["image_mutation_pending"] = True
            return MagicMock()
        db.execute.side_effect = execute
        calls = []
        reads = 0
        def ghost(request):
            nonlocal reads
            calls.append(request)
            if request.method == "GET":
                reads += 1
                if mode == "editor-race" and reads == 2:
                    post["feature_image"] = "https://public.test/content/images/editor.png"
                if mode == "revision-race" and reads % 2 == 0:
                    post["updated_at"] = f"2026-10-22T00:00:{reads:02d}Z"
                return httpx.Response(200, json={"posts": [] if mode == "deleted" else [post]},
                                      headers={"date": "Thu, 22 Oct 2026 00:00:10 GMT"})
            if request.url.path.endswith("images/upload/"):
                self.assertEqual(row["generated_image"], PNG)  # checkpoint precedes network
                return httpx.Response(201, json={"images": [{"url": IMAGE_URL}]})
            self.assertEqual(request.method, "PUT")
            self.assertTrue(row["image_mutation_pending"])
            payload = json.loads(request.content)["posts"][0]
            self.assertEqual(set(payload), {"updated_at", "feature_image", "feature_image_alt", "feature_image_caption"})
            if mode == "timeout":
                raise httpx.ReadTimeout("lost response", request=request)
            post.update(payload)
            return httpx.Response(200, json={"posts": [post]})
        with patch.dict(os.environ, ENV), patch.object(p, "connect") as connection, \
                patch.object(p.httpx, "Client", side_effect=lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(ghost), **kw)), \
                patch.object(p, "generate_image", side_effect=AssertionError("uploaded images never use AI")):
            connection.return_value.__enter__.return_value = db
            for _ in range(2):
                p.process_published_image(1)
        return row, post, calls

    def test_late_upload_uses_saved_bytes_caption_credit_and_image_only_put(self):
        row, post, calls = self.image_worker()
        self.assertTrue(row["image_completed"])
        self.assertEqual(post["feature_image"], IMAGE_URL)
        self.assertEqual(post["feature_image_caption"], "Caption &lt;unsafe&gt;<br>Owner &amp; Co")
        self.assertEqual((post["title"], post["html"], post["status"]), ("Edited headline", "<p>Edited body</p>", "published"))
        self.assertEqual(sum(c.method == "PUT" for c in calls), 1)
        self.assertEqual(sum(c.method == "POST" for c in calls), 1)

    def test_late_worker_preserves_editor_images_removals_deleted_and_unpublished(self):
        for mode in ("editor-image", "editor-removal", "deleted", "draft", "editor-race", "revision-race"):
            with self.subTest(mode=mode):
                row, post, calls = self.image_worker(mode=mode)
                self.assertFalse(any(c.method == "PUT" for c in calls))
                if mode in ("editor-image", "editor-removal", "deleted", "draft"):
                    self.assertFalse(any(c.method == "POST" for c in calls))

    def test_uncertain_image_put_never_repeats_and_restart_reuses_bytes(self):
        for pending, mode, expected in ((False, "timeout", 1), (True, "ok", 0)):
            row, post, calls = self.image_worker(mode=mode, pending=pending, generated=PNG)
            self.assertTrue(row["image_completed"])
            self.assertEqual(sum(c.method == "PUT" for c in calls), expected)

    def test_all_null_native_removal_is_only_preserved_with_recorded_evidence(self):
        # Current GET cannot distinguish a cleared, never-observed native image
        # from no prior image. Do not claim detection based on empty metadata.
        row, post, calls = self.image_worker(mode="all-null-removal")
        self.assertEqual(post["feature_image"], IMAGE_URL)
        self.assertEqual(sum(c.method == "PUT" for c in calls), 1)
        for evidence in ({"completed": True}, {"rejected": True}, {"pending": True}):
            with self.subTest(evidence=evidence):
                row, post, calls = self.image_worker(mode="all-null-removal", **evidence)
                self.assertIsNone(post["feature_image"])
                self.assertFalse(any(c.method in ("POST", "PUT") for c in calls))

    def test_initial_prepare_uses_uploaded_bytes_and_never_generates(self):
        row = {"story_id": 1, "generated_image": None, "image_url": None, "image_policy": f.UPLOAD_POLICY,
               "source_image": PNG, "source_image_mime": "image/png"}
        db = MagicMock()
        def execute(query, params=None):
            saved = {"story_id": 1}
            if "SET generated_image=" in query:
                saved = {"generated_image": params[0], "image_mime": params[1]}
            if "SET image_url=" in query:
                saved = {"image_url": params[0]}
            return MagicMock(fetchone=lambda: saved)
        db.execute.side_effect = execute
        with patch.object(p, "generate_image", side_effect=AssertionError("AI fallback")), \
                patch.object(p, "upload_image", return_value=IMAGE_URL) as upload, patch.dict(os.environ, ENV):
            self.assertTrue(p.prepare_image(db, MagicMock(), row, "token"))
            self.assertEqual(upload.call_args.args[1]["generated_image"], PNG)
            self.assertEqual(row["image_url"], IMAGE_URL)
            row.update(generated_image=None, image_url=None, source_image=None)
            self.assertTrue(p.prepare_image(db, MagicMock(), row, "token"))
            self.assertEqual(upload.call_count, 1)


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required; no database started")
class ReplyImageSQLTests(unittest.TestCase):
    setUp = fast_track_tests.FastTrackTests.setUp
    drop_schema = fast_track_tests.FastTrackTests.drop_schema
    submit = fast_track_tests.FastTrackTests.submit
    path = fast_track_tests.FastTrackTests.path
    payload = fast_track_tests.FastTrackTests.payload
    publish = fast_track_tests.FastTrackTests.publish

    def ghost(self, request):
        if request.url.path.endswith("images/upload/"):
            return httpx.Response(201, json={"images": [{"url": IMAGE_URL}]})
        if request.method == "PUT":
            payload = json.loads(request.content)["posts"][0]
            self.assertEqual(set(payload), {"updated_at", "feature_image", "feature_image_alt", "feature_image_caption"})
            self.posts[0].update(payload)
            return httpx.Response(200, json={"posts": self.posts})
        response = fast_track_tests.FastTrackTests.ghost(self, request)
        response.headers["date"] = "Thu, 22 Oct 2026 00:00:10 GMT"
        return response

    def generate_supplied(self, item):
        with patch("newsletter.worker.generate_story", return_value=StoryInput(
                headline="خبر المصدر", body="الفقرة الأولى.\n\nالفقرة الثانية.", column_id=1)), \
                patch("newsletter.worker.render_page", side_effect=AssertionError("supplied document fetched")):
            self.assertTrue(process_one(item["job_id"], fast_track_only=True))
        with connect() as db:
            return db.execute("SELECT id FROM newsletter_stories WHERE job_id=%s", (item["job_id"],)).fetchone()["id"]

    def test_uploaded_image_before_generation_or_after_publication_uses_same_identity(self):
        for early in (True, False):
            with self.subTest(early=early):
                message_id = 789 if early else 800
                item = self.submit(source_text=TEXT, message_id=message_id, url=f"https://source.test/{message_id}")
                payload = PAYLOAD | {"source_message_id": message_id, "message_id": message_id + 1}
                if early:
                    self.assertEqual(self.api.post(PATH, json=payload).status_code, 200)
                story_id = self.generate_supplied(item)
                self.posts.clear()
                self.publish(story_id)
                original_id = self.posts[0]["id"]
                original_text = self.posts[0]["html"]
                if not early:
                    self.assertNotIn("feature_image", self.posts[0])
                    self.assertEqual(self.api.post(PATH, json=payload).status_code, 200)
                    with patch.dict(os.environ, {"GHOST_PUBLISHING_ENABLED": "true"}), \
                            patch.object(p.httpx, "Client", side_effect=lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(self.ghost), **kw)), \
                            patch.object(p, "generate_image", side_effect=AssertionError("AI fallback")):
                        self.assertTrue(p.process_published_image(story_id))
                self.assertEqual(self.posts[0]["feature_image"], IMAGE_URL)
                self.assertEqual(self.posts[0]["feature_image_caption"], "Caption &lt;unsafe&gt;<br>Credit &amp; owner")
                self.assertEqual((self.posts[0]["id"], self.posts[0]["html"], self.posts[0]["status"]),
                                 (original_id, original_text, "published"))
                with connect() as db:
                    row = db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s", (story_id,)).fetchone()
                    self.assertTrue(row["image_completed"])
                    self.assertEqual(row["generated_image"], PNG)

    def test_concurrent_pending_intake_replay_conflicts_and_schema_reinitialization(self):
        item = self.submit(source_text=TEXT)
        with ThreadPoolExecutor(max_workers=3) as pool:
            responses = list(pool.map(lambda _: self.api.post(PATH, json=PAYLOAD), range(3)))
        self.assertEqual([r.status_code for r in responses], [200] * 3)
        self.assertEqual(len({r.text for r in responses}), 1)
        with connect() as db:
            saved = db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (item["job_id"],)).fetchone()
            self.assertEqual((saved["source_image"], saved["image_policy"]), (PNG, f.UPLOAD_POLICY))
            self.assertEqual(saved["raw_content"], TEXT)
            self.assertEqual(saved["status"], "pending")
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_fast_track_images").fetchone()["n"], 1)
            for query in ("UPDATE newsletter_fast_track_images SET telegram_user_id=1", "DELETE FROM newsletter_fast_track_images"):
                with self.assertRaises(psycopg.errors.RaiseException):
                    db.execute(query)
        initialize()
        self.assertEqual(self.api.post(PATH, json=PAYLOAD).json(), responses[0].json())
        for changes in ({"telegram_user_id": 1}, {"message_id": 791}):
            self.assertEqual(self.api.post(PATH, json=PAYLOAD | changes).status_code, 409)

    def test_not_ready_until_document_is_submitted_and_reject_ambiguous_source(self):
        response = self.api.post(PATH, json=PAYLOAD)
        self.assertEqual((response.status_code, response.json()["detail"]), (409, "Source attachment not ready"))
        self.submit(source_text=TEXT)
        self.submit(source_text=TEXT, url="https://source.test/second")
        self.assertEqual(self.api.post(PATH, json=PAYLOAD).status_code, 409)

    def test_terminal_source_rejection_preserves_job_and_creates_no_image_receipt(self):
        item = self.submit(source_text=TEXT)
        for status, attempts in (("retired", 2), ("skipped", 1), ("complete", 1), ("failed", 2)):
            with self.subTest(status=status), connect() as db:
                db.execute("UPDATE newsletter_jobs SET status=%s,attempts=%s WHERE id=%s",
                           (status, attempts, item["job_id"]))
                before = db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (item["job_id"],)).fetchone()
                response = self.api.post(PATH, json=PAYLOAD)
                self.assertEqual(response.status_code, 409)
                self.assertEqual(response.json()["detail"], "Source article has no active generation or delivery")
                self.assertEqual(db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (item["job_id"],)).fetchone(), before)
                self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_fast_track_images").fetchone()["n"], 0)


if __name__ == "__main__":
    unittest.main()
