"""First-delivery intent and bot handoff against disposable PostgreSQL schemas."""
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

import test_telegram_feedback as feedback_checks
from newsletter import publication
from newsletter.db import connect, initialize


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required")
class TelegramAnnouncementTests(unittest.TestCase):
    setUp = feedback_checks.TelegramFeedbackTests.setUp
    drop_schema = feedback_checks.TelegramFeedbackTests.drop_schema
    story = feedback_checks.TelegramFeedbackTests.story
    ghost = feedback_checks.TelegramFeedbackTests.ghost
    managed = feedback_checks.TelegramFeedbackTests.managed
    post_id = feedback_checks.TelegramFeedbackTests.post_id
    other_id = feedback_checks.TelegramFeedbackTests.other_id
    chat_id = feedback_checks.TelegramFeedbackTests.chat_id
    token = "a" * 24
    other_token = "b" * 24
    path = "/api/telegram/announcements"

    def rows(self):
        with connect() as db:
            return db.execute("SELECT * FROM newsletter_telegram_announcements ORDER BY created_at,ghost_post_id").fetchall()

    def ready(self, post_id=None):
        post_id = post_id or self.post_id
        story = self.managed(post_id)
        with connect() as db:
            db.execute("INSERT INTO newsletter_telegram_announcements(ghost_post_id,story_id) VALUES (%s,%s)",
                       (post_id, story["id"]))
        return story

    def claim(self, token=None, post_id=None):
        return self.bot.post(f"{self.path}/{post_id or self.post_id}/claim", json={"token": token or self.token})

    def receipt(self, status="sent", message_id=42, token=None):
        return self.bot.post(f"{self.path}/{self.post_id}/receipt",
                             json={"token": token or self.token, "status": status, "message_id": message_id})

    def assert_result(self, response, result):
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), result)
        self.assertEqual(response.headers["cache-control"], "private, no-store")

    def finish_fixture(self, **changes):
        with connect() as db:
            story = self.story(db)
            row = db.execute("""INSERT INTO newsletter_publications
                (story_id,integration_id,status,ghost_status,sent_revision,claim_token,lease_until)
                VALUES (%s,%s,'processing','draft',1,%s,clock_timestamp()+interval '5 minutes') RETURNING *""",
                (story["id"], uuid4(), uuid4())).fetchone()
            if changes:
                assignments = ",".join(key + "=%s" for key in changes)
                row = db.execute(f"UPDATE newsletter_publications SET {assignments} WHERE story_id=%s RETURNING *",
                                 (*changes.values(), story["id"])).fetchone()
        row["job_id"] = story["job_id"]
        post = {"id": self.post_id, "url": "https://example.test/news/", "status": "draft", "tags": []}
        return row, row["claim_token"], post

    def test_finish_enqueues_atomically_once_and_failed_event_rolls_back(self):
        row, token, post = self.finish_fixture()
        with connect() as db:
            with patch.object(publication, "record_event", side_effect=RuntimeError("rollback")):
                with self.assertRaisesRegex(RuntimeError, "rollback"):
                    publication.finish(db, row, token, post)
            self.assertEqual(self.rows(), [])
            saved = db.execute("SELECT * FROM newsletter_publications").fetchone()
            self.assertEqual(saved["status"], "processing")
            self.assertIsNone(saved["delivered_at"])
            publication.finish(db, row, token, post)
            publication.finish(db, row, token, post)
            self.assertEqual(len(self.rows()), 1)
            self.assertIsNotNone(db.execute("SELECT delivered_at FROM newsletter_publications").fetchone()["delivered_at"])
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_events").fetchone()["n"], 1)
        initialize()
        self.assertEqual(len(self.rows()), 1)

    def test_finish_gates_fencing_intent_live_status_and_existing_delivery(self):
        cases = ({"ghost_status": "published"}, {"ghost_id": self.other_id}, {"published_revision": 1},
                 {"delivered_at": "2026-01-01T00:00:00Z"}, {"lease_until": "2020-01-01T00:00:00Z"})
        for changes in cases:
            with self.subTest(changes=changes):
                row, token, post = self.finish_fixture(**changes)
                post["id"] = f'{row["story_id"]:024x}'
                with connect() as db:
                    publication.finish(db, row, token, post)
        for status in ("published", "scheduled", None):
            row, token, post = self.finish_fixture()
            post.update(id=f'{row["story_id"]:024x}', status=status)
            with connect() as db:
                publication.finish(db, row, token, post)
        row, token, post = self.finish_fixture()
        with connect() as db:
            publication.finish(db, row, uuid4(), post)
        row, token, post = self.finish_fixture()
        post["type"] = "page"
        with connect() as db:
            publication.finish(db, row, token, post)
        self.assertEqual(self.rows(), [])

    def test_activation_never_backfills_or_requeues_stale_finish(self):
        row, token, post = self.finish_fixture(delivered_at="2026-01-01T00:00:00Z")
        # The stale caller thinks this is first delivery; the locked DB row is authoritative.
        row["delivered_at"] = None
        with connect() as db:
            db.execute("DROP TABLE newsletter_telegram_announcements")
        initialize()
        self.assertEqual(self.rows(), [])
        with connect() as db:
            publication.finish(db, row, token, post)
        self.assertEqual(self.rows(), [])
        # Conversely a caller already aware of delivery cannot announce it either.
        row, token, post = self.finish_fixture()
        post["id"] = self.other_id
        row["delivered_at"] = "2026-01-01T00:00:00Z"
        with connect() as db:
            publication.finish(db, row, token, post)
        self.assertEqual(self.rows(), [])

    def test_concurrent_finish_only_enqueues_once_and_reprocessed_delivery_stays_silent(self):
        row, token, post = self.finish_fixture()
        barrier = Barrier(2)

        def finish():
            barrier.wait(timeout=10)
            with connect() as db:
                publication.finish(db, row, token, post)

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(finish) for _ in range(2)]
            for future in futures:
                future.result(timeout=30)
        self.assertEqual(len(self.rows()), 1)
        with connect() as db:
            # Simulate a historical delivered row being claimed for reconciliation.
            db.execute("DELETE FROM newsletter_telegram_announcements")
            db.execute("""UPDATE newsletter_publications SET status='processing',claim_token=%s,
                lease_until=clock_timestamp()+interval '5 minutes' WHERE story_id=%s""", (token, row["story_id"]))
            publication.finish(db, row, token, post)
        self.assertEqual(self.rows(), [])

    def test_pending_list_oldest_first_drains_beyond_twenty_without_ghost_reads(self):
        ids = [f"{index:024x}" for index in range(25)]
        for post_id in ids:
            self.ready(post_id)
        self.assert_result(self.bot.get(self.path), {"posts": ids[:20]})
        self.assertEqual(self.calls, [])
        for post_id in ids[:20]:
            response = self.claim(post_id=post_id)
            self.assertEqual(response.status_code, 200, response.text)
        self.assert_result(self.bot.get(self.path), {"posts": ids[20:]})

    def test_claim_replay_uses_live_draft_and_crash_stays_held(self):
        self.ready()
        response = self.claim()
        self.assertEqual(response.status_code, 200, response.text)
        expected = response.json()
        self.assertEqual(set(expected), {"draft"})
        self.assertEqual(expected["draft"]["title"], "Live edited title")
        self.assert_result(self.claim(), expected)
        self.posts[0]["title"] = "Latest edit"
        self.assertEqual(self.claim().json()["draft"]["title"], "Latest edit")
        self.assertEqual(self.claim(self.other_token).status_code, 409)
        initialize()
        self.assert_result(self.bot.get(self.path), {"posts": []})
        self.assertEqual(self.rows()[0]["status"], "sending")
        self.assert_result(self.receipt(), {"status": "sent"})
        self.assertEqual(self.rows()[0]["message_id"], 42)
        self.failure = "timeout"
        self.assert_result(self.receipt(), {"status": "sent"})
        self.assertEqual(self.receipt(message_id=43).status_code, 409)
        self.assertEqual(self.receipt(token=self.other_token).status_code, 409)
        self.assertEqual(self.claim().status_code, 409)

    def test_failed_retry_and_delayed_receipt_cannot_undo_new_attempt(self):
        self.ready()
        self.assertEqual(self.receipt().status_code, 409)
        self.claim()
        self.assert_result(self.receipt("failed", None), {"status": "pending"})
        self.assert_result(self.receipt("failed", None), {"status": "pending"})
        self.assert_result(self.bot.get(self.path), {"posts": [self.post_id]})
        self.assertEqual(self.claim().status_code, 409)  # New attempt needs a new nonce.
        self.assertEqual(self.claim(self.other_token).status_code, 200)
        self.assert_result(self.receipt("failed", None), {"status": "pending"})
        self.assertEqual(self.rows()[0]["status"], "sending")
        self.assert_result(self.receipt("uncertain", None, self.other_token), {"status": "uncertain"})
        self.assert_result(self.receipt("uncertain", None, self.other_token), {"status": "uncertain"})
        initialize()
        self.assert_result(self.bot.get(self.path), {"posts": []})
        self.assertEqual(self.claim(self.other_token).status_code, 409)

    def test_non_draft_deleted_page_and_unmanaged_are_skipped(self):
        for index, change in enumerate(("published", "scheduled", "deleted", "page", "unmanaged")):
            post_id = f"{index:024x}"
            self.ready(post_id)
            if change in ("published", "scheduled"):
                self.posts[-1]["status"] = change
            elif change == "deleted":
                self.posts.pop()
            elif change == "page":
                self.post_types[post_id] = "page"
            else:
                with connect() as db:
                    db.execute("UPDATE newsletter_publications SET ghost_id=NULL WHERE ghost_id=%s", (post_id,))
            self.assert_result(self.claim(post_id=post_id), {"draft": None})
        self.assertTrue(all(row["status"] == "skipped" for row in self.rows()))
        self.assert_result(self.bot.get(self.path), {"posts": []})

    def test_ghost_failure_rolls_back_pending_and_sending_replay_keeps_receipt_path(self):
        self.ready()
        for failure in ("timeout", "http", "invalid"):
            self.failure = failure
            response = self.claim()
            self.assertEqual(response.status_code, 502, response.text)
            self.assertNotIn("private-provider-secret", response.text)
            self.assertEqual(self.rows()[0]["status"], "pending")
            self.assertIsNone(self.rows()[0]["token"])
        self.failure = None
        self.posts[0]["html"] = None
        self.assertEqual(self.claim().status_code, 502)
        self.assertEqual(self.rows()[0]["status"], "pending")
        self.posts[0]["html"] = "<p>Edited</p>"
        self.claim()
        self.posts.clear()
        self.assert_result(self.claim(), {"draft": None})
        self.assertEqual(self.rows()[0]["status"], "sending")
        self.assert_result(self.receipt(), {"status": "sent"})

    def test_concurrent_claims_and_receipts_serialize(self):
        self.ready()
        barrier = Barrier(3)

        def claim(token):
            barrier.wait(timeout=10)
            return self.claim(token)

        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = [pool.submit(claim, token) for token in (self.token, self.token, self.other_token)]
            responses = [future.result(timeout=40) for future in futures]
        winner = self.rows()[0]["token"]
        for token, response in zip((self.token, self.token, self.other_token), responses):
            self.assertEqual(response.status_code, 200 if token == winner else 409, response.text)
        barrier = Barrier(2)

        def receipt():
            barrier.wait(timeout=10)
            return self.receipt(token=winner)

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = [future.result(timeout=40) for future in [pool.submit(receipt), pool.submit(receipt)]]
        for response in responses:
            self.assert_result(response, {"status": "sent"})
        self.assertEqual(self.rows()[0]["message_id"], 42)

    def test_auth_strict_validation_and_missing_intent(self):
        claim_path = f"{self.path}/{self.post_id}/claim"
        receipt_path = f"{self.path}/{self.post_id}/receipt"
        for client in (self.api, TestClient(self.bot.app)):
            try:
                self.assertEqual(client.get(self.path).status_code, 401)
                self.assertEqual(client.post(claim_path, json={"token": self.token}).status_code, 401)
                self.assertEqual(client.post(receipt_path, json={"token": self.token, "status": "sent",
                                                                "message_id": 42}).status_code, 401)
            finally:
                if client is not self.api:
                    client.close()
        for token in ("", " ", "feedback-test"):
            with patch.dict(os.environ, {"EPINEWS_TELEGRAM_FEEDBACK_TOKEN": token}):
                self.assertEqual(self.bot.get(self.path).status_code, 503)
                self.assertEqual(self.claim().status_code, 503)
                self.assertEqual(self.receipt().status_code, 503)
        self.assertEqual(self.claim().status_code, 404)
        self.assertEqual(self.receipt().status_code, 404)
        for token in (True, 1, "", "A" * 24, "a" * 23, "a" * 25, "a" * 24 + "\n"):
            self.assertEqual(self.bot.post(claim_path, json={"token": token}).status_code, 422)
        for payload in ({}, {"token": self.token, "extra": 1}):
            self.assertEqual(self.bot.post(claim_path, json=payload).status_code, 422)
        for status, message in (("sent", None), ("sent", True), ("sent", "42"), ("sent", 0),
                                ("sent", 2**63), ("failed", 42), ("uncertain", 42), ("other", None)):
            self.assertEqual(self.receipt(status, message).status_code, 422)
        self.assertEqual(self.bot.post(claim_path.replace(self.post_id, "invalid"),
                                       json={"token": self.token}).status_code, 422)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
