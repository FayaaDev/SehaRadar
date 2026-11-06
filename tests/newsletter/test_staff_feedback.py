"""Staff feedback shares the durable action path, with real SQL and simulated Ghost."""
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

import psycopg
from fastapi.testclient import TestClient

import test_telegram_feedback as telegram_tests
from newsletter import draft_actions, publication
import newsletter.app as app_module
from newsletter.db import connect, initialize


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required")
class StaffFeedbackTests(unittest.TestCase):
    setUp = telegram_tests.TelegramFeedbackTests.setUp
    drop_schema = telegram_tests.TelegramFeedbackTests.drop_schema
    story = telegram_tests.TelegramFeedbackTests.story
    label = telegram_tests.TelegramFeedbackTests.label
    managed = telegram_tests.TelegramFeedbackTests.managed
    ghost = telegram_tests.TelegramFeedbackTests.ghost
    payload = telegram_tests.TelegramFeedbackTests.payload
    puts = telegram_tests.TelegramFeedbackTests.puts
    post_id = "1234567890abcdef12345678"
    other_id = "abcdef1234567890abcdef12"
    staff_id = "a" * 24
    chat_id = -5042654924

    @property
    def path(self):
        return f"/api/ghost/posts/{self.post_id}/feedback"

    def vote(self, label="like"):
        return self.api.post(self.path, json={"label": label, "ghost_staff_id": self.staff_id})

    def actions(self):
        with connect() as db:
            return db.execute("SELECT * FROM newsletter_draft_actions").fetchall()

    def test_auth_payload_validation_unmanaged_and_non_draft(self):
        with TestClient(app_module.app) as anonymous:
            self.assertEqual(anonymous.post(self.path).status_code, 401)
        good = {"label": "like", "ghost_staff_id": self.staff_id}
        for payload in ({}, {"label": "like"}, {**good, "extra": "private-invalid"},
                        {**good, "ghost_staff_id": 123}, {**good, "label": True},
                        {**good, "ghost_staff_id": "g" * 24}):
            response = self.api.post(self.path, json=payload)
            self.assertEqual(response.status_code, 422, response.text)
            self.assertNotIn("private-invalid", response.text)
        self.assertEqual(self.vote().status_code, 404)
        self.managed(status="published")
        self.assertEqual(self.vote().status_code, 409)
        self.posts[0]["status"] = "scheduled"
        self.assertEqual(self.vote("ignore").status_code, 409)
        self.assertEqual(self.actions(), [])

    def test_like_commits_feedback_and_intent_before_status_only_publication(self):
        story = self.managed(tags=[{"name": "Human tag"}], custom_excerpt="Edited")
        original = self.posts[0].copy()
        with connect() as db:
            tables = ("newsletter_stories", "newsletter_jobs", "newsletter_publications")
            before = {table: db.execute(f"SELECT * FROM {table}").fetchall() for table in tables}

        def committed(post):
            row, = self.actions()
            self.assertEqual(row["result"]["status"], "uncertain")
            with connect() as db:
                event = db.execute("SELECT * FROM newsletter_feedback_events WHERE id=%s",
                                   (row["event_id"],)).fetchone()
            self.assertEqual(event["ghost_staff_id"], self.staff_id)
            self.assertEqual(event["snapshot"]["body"], story["body"])

        self.before_put = committed
        response = self.vote()
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(set(data), {"label", "event_id", "action"})
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        self.assertEqual(data["action"], {"ghost_post_id": self.post_id, "status": "published",
                                         "url": original["url"]})
        self.assertEqual({k: v for k, v in self.posts[0].items() if k not in ("status", "updated_at", "published_at")},
                         {k: v for k, v in original.items() if k not in ("status", "updated_at", "published_at")})
        self.posts[0]["status"] = "draft"  # A manual unpublish never permits republishing.
        self.assertEqual(self.vote().json(), data)
        self.assertEqual(self.vote("ignore").status_code, 409)
        self.assertEqual(self.vote("clear").status_code, 409)
        self.assertEqual(len(self.puts()), 1)
        with connect() as db:
            for table in tables:
                self.assertEqual(db.execute(f"SELECT * FROM {table}").fetchall(), before[table])
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_feedback_events").fetchone()["n"], 1)

    def test_ignore_204_permanent_tombstone_preserves_feedback_and_never_recreates(self):
        story = self.managed()
        response = self.vote("ignore")
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["action"], {"ghost_post_id": self.post_id, "status": "deleted"})
        self.assertEqual(self.posts, [])
        initialize()
        self.assertEqual(self.vote("ignore").json(), data)
        self.assertEqual(self.vote().status_code, 409)
        with connect() as db:
            db.execute("UPDATE newsletter_publications SET status='pending',available_at=now()")
            saved = db.execute("SELECT * FROM newsletter_stories").fetchone()
            self.assertEqual(saved, story)
            self.assertEqual(db.execute("SELECT ghost_id FROM newsletter_publications").fetchone()["ghost_id"], self.post_id)
            with self.assertRaises(psycopg.errors.RaiseException):
                db.execute("DELETE FROM newsletter_feedback_events")
        with patch.dict(os.environ, {"GHOST_PUBLISHING_ENABLED": "true"}):
            self.assertFalse(publication.process_publication(story["id"]))
        self.assertEqual([call.method for call in self.calls].count("DELETE"), 1)
        self.assertFalse(any(call.method == "POST" for call in self.calls))

    def test_clear_and_operator_votes_do_not_act_or_backfill(self):
        story = self.managed()
        self.label(story, "ignore")
        initialize()
        self.assertEqual(self.actions(), [])
        data = self.vote("clear").json()
        self.assertEqual(data["action"], None)
        self.assertEqual(data["label"], None)
        self.assertEqual(self.api.get(self.path).json(), {"label": None, "event_id": data["event_id"], "action": None})
        self.assertEqual(self.actions(), [])
        self.assertTrue(all(call.method == "GET" for call in self.calls))

    def test_feedback_and_intent_roll_back_together_before_ghost(self):
        self.managed()
        with patch.object(draft_actions, "persist_intent", side_effect=RuntimeError("rollback")):
            with self.assertRaisesRegex(RuntimeError, "rollback"):
                self.vote()
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_feedback_events").fetchone()["n"], 0)
        self.assertEqual(self.actions(), [])
        self.assertEqual(self.puts(), [])

    def test_uncertain_and_definitive_failures_return_saved_feedback_without_repeat(self):
        self.managed()
        self.put_failure = "timeout-after"
        first = self.vote().json()
        self.assertEqual(first["action"]["status"], "uncertain")
        self.assertEqual(first["label"], "like")
        self.assertEqual(self.vote().json()["action"]["status"], "published")
        self.assertEqual(len(self.puts()), 1)

    def test_failed_publish_is_terminal_and_feedback_remains_saved(self):
        self.managed()
        self.put_failure = "reject"
        first = self.vote().json()
        self.assertEqual(first["action"]["status"], "failed")
        self.put_failure = None
        self.assertEqual(self.vote().json(), first)
        self.assertEqual(self.vote("ignore").status_code, 409)
        self.assertEqual(len(self.puts()), 1)

    def test_staff_get_exposes_stored_action_without_reconciliation(self):
        self.managed()
        self.assertEqual(self.api.get(self.path).json(), {"label": None, "event_id": None, "action": None})
        self.put_failure = "timeout-after"
        accepted = self.vote().json()
        self.assertEqual(accepted["action"]["status"], "uncertain")
        calls = len(self.calls)
        self.assertEqual(self.api.get(self.path).json(), accepted)
        self.assertEqual(len(self.calls), calls)
        reconciled = self.vote().json()
        self.assertEqual(reconciled["action"]["status"], "published")
        self.assertEqual(self.api.get(self.path).json(), reconciled)

    def test_staff_get_exposes_deleted_tombstone_without_ghost_reads(self):
        self.managed()
        accepted = self.vote("ignore").json()
        calls = len(self.calls)
        self.assertEqual(self.api.get(self.path).json(), accepted)
        self.assertEqual(len(self.calls), calls)

    def test_staff_ambiguous_delete_reconciles_without_another_delete(self):
        self.managed()
        self.delete_failure = "timeout-after"
        first = self.vote("ignore").json()
        self.assertEqual(first["action"]["status"], "uncertain")
        self.assertEqual(first["label"], "ignore")
        self.assertEqual(self.vote("ignore").json()["action"]["status"], "deleted")
        self.assertEqual([call.method for call in self.calls].count("DELETE"), 1)

    def test_delete_recheck_refuses_post_published_after_acceptance(self):
        self.managed()
        original = draft_actions.current_draft
        calls = 0

        def changed(post_id):
            nonlocal calls
            calls += 1
            if calls == 2:
                self.posts[0]["status"] = "published"
            return original(post_id)

        with patch.object(draft_actions, "current_draft", side_effect=changed):
            result = self.vote("ignore")
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["action"]["status"], "failed")
        self.assertEqual(result.json()["label"], "ignore")
        self.assertFalse(any(call.method == "DELETE" for call in self.calls))

    def test_ghost_and_telegram_competing_actions_first_accepted_wins(self):
        self.managed()
        barrier = Barrier(2)

        def staff():
            barrier.wait(timeout=10)
            return self.vote()

        def bot():
            barrier.wait(timeout=10)
            return self.bot.post(self.path.replace("/api/ghost/", "/api/telegram/"),
                                 json=self.payload(label="ignore"))

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(staff), pool.submit(bot)]
            results = [future.result(timeout=40) for future in futures]
        self.assertEqual(sorted(result.status_code for result in results), [200, 409])
        self.assertEqual(len(self.actions()), 1)
        self.assertEqual(len([call for call in self.calls if call.method in ("PUT", "DELETE")]), 1)

    def test_staff_replay_keeps_original_event_after_operator_feedback_and_requires_mapping(self):
        story = self.managed()
        accepted = self.vote().json()
        operator = self.label(story, "ignore")["feedback"]
        self.assertNotEqual(operator["event_id"], accepted["event_id"])
        tables = ("newsletter_feedback_events", "newsletter_draft_actions")
        with connect() as db:
            before = {table: db.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall() for table in tables}
        calls = len(self.calls)
        self.failure = "timeout"
        replay = self.vote()
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(replay.json(), accepted)
        response = self.bot.post(self.path.replace("/api/ghost/", "/api/telegram/"),
                                 json=self.payload(callback_id="after-staff"))
        self.assertEqual(response.status_code, 409, response.text)
        with connect() as db:
            db.execute("UPDATE newsletter_publications SET ghost_id=NULL WHERE story_id=%s", (story["id"],))
        missing = self.vote()
        self.assertEqual(missing.status_code, 404, missing.text)
        self.assertEqual(missing.json(), {"detail": "Record not found"})
        self.assertEqual(len(self.calls), calls)
        self.assertEqual(len(self.puts()), 1)
        with connect() as db:
            for table in tables:
                self.assertEqual(db.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall(), before[table])

    def test_accept_staff_feedback_holds_session_lock_through_write_and_releases_after_rollback(self):
        story = self.managed()
        persist_intent = draft_actions.persist_intent

        def rollback(*args, **kwargs):
            persist_intent(*args, **kwargs)
            raise RuntimeError("rollback")

        with patch.object(draft_actions, "persist_intent", side_effect=rollback):
            with self.assertRaisesRegex(RuntimeError, "rollback"):
                draft_actions.accept_staff_feedback(self.post_id, "like", ghost_staff_id=self.staff_id)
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
                self.assertEqual((event["story_id"], event["ghost_staff_id"], event["label"]),
                                 (story["id"], self.staff_id, "like"))

        self.before_put = committed
        accepted = draft_actions.accept_staff_feedback(self.post_id, "like", ghost_staff_id=self.staff_id)
        self.assertEqual(accepted["action"]["status"], "published")
        self.assertEqual(len(self.puts()), 1)
        with connect() as db:
            self.assertTrue(db.execute("SELECT pg_try_advisory_lock(710301) AS acquired").fetchone()["acquired"])
            self.assertEqual(db.execute("SELECT event_id,result FROM newsletter_draft_actions").fetchone(),
                             {"event_id": accepted["event_id"], "result": accepted["action"]})


if __name__ == "__main__":
    unittest.main()
