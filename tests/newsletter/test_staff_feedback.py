"""Trusted-server feedback API and append-only storage, using disposable SQL schemas."""
import os
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from unittest.mock import patch
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient

import test_preferences as preferences
import newsletter.app as app_module
from newsletter import assessment
from newsletter.db import connect, initialize
from newsletter.feedback import SEMANTICS_VERSION, write_feedback
from newsletter.preferences import preference_examples


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required")
class StaffFeedbackTests(unittest.TestCase):
    setUp = preferences.PreferenceTests.setUp
    drop_schema = preferences.PreferenceTests.drop_schema
    story = preferences.PreferenceTests.story
    label = preferences.PreferenceTests.label
    complete = preferences.PreferenceTests.complete
    post_id = "1234567890abcdef12345678"
    staff_id = "abcdef1234567890abcdef12"

    @property
    def path(self):
        return f"/api/ghost/posts/{self.post_id}/feedback"

    def managed_story(self, db):
        story = self.story(db)
        db.execute("""INSERT INTO newsletter_publications(story_id,integration_id,ghost_id,ghost_status)
            VALUES (%s,%s,%s,'draft')""", (story["id"], uuid4(), self.post_id))
        return story

    def vote(self, label, staff_id=None):
        response = self.api.post(self.path, json={"label": label, "ghost_staff_id": staff_id or self.staff_id})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        self.assertEqual(set(response.json()), {"label", "event_id"})
        return response.json()

    def test_auth_exact_payload_ids_and_unmanaged_posts(self):
        with TestClient(app_module.app) as anonymous:
            for method in (anonymous.get, anonymous.post):
                self.assertEqual(method(self.path).status_code, 401)
                self.assertEqual(method(self.path, headers={"Authorization": "Bearer wrong"}).status_code, 401)
            with patch.dict(os.environ, {"APP_TOKEN": ""}), patch.object(app_module, "connect",
                    side_effect=AssertionError("Unauthenticated route touched storage")):
                self.assertEqual(anonymous.get(self.path).status_code, 503)
                self.assertEqual(anonymous.post(self.path, json={"label": "like",
                    "ghost_staff_id": self.staff_id}).status_code, 503)
        good = {"label": "like", "ghost_staff_id": self.staff_id}
        for payload in ({}, {"label": "like"}, {**good, "ghost_staff_id": None},
                        {**good, "ghost_staff_id": 123}, {**good, "ghost_staff_id": " "},
                        {**good, "ghost_staff_id": "g" * 24}, {**good, "label": True},
                        {**good, "label": "private-invalid"}, {**good, "story_id": 1},
                        {**good, "semantics_version": SEMANTICS_VERSION}, {**good, "body": "private-invalid"}):
            result = self.api.post(self.path, json=payload)
            self.assertEqual(result.status_code, 422, result.text)
            self.assertNotIn("private-invalid", result.text)
        self.assertEqual(self.api.post(self.path, content="{").status_code, 422)
        for method in (self.api.get, self.api.post):
            self.assertEqual(method(self.path.replace(self.post_id, "invalid")).status_code, 422)
        self.assertEqual(self.api.get(self.path).status_code, 404)
        self.assertEqual(self.api.post(self.path, json=good).status_code, 404)
        self.assertEqual(self.api.delete(self.path).status_code, 405)
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_feedback_events").fetchone()["n"], 0)

    def test_change_clear_provenance_and_legacy_semantics_preserve_snapshots(self):
        with connect() as db:
            story = self.managed_story(db)
            before = {table: db.execute(f"SELECT * FROM {table}").fetchall() for table in
                      ("newsletter_stories", "newsletter_jobs", "newsletter_publications")}
        self.assertEqual(self.api.get(self.path).json(), {"label": None, "event_id": None})
        legacy = self.label(story, "ignore")["feedback"]
        self.assertEqual(self.api.get(self.path).json(), {"label": None, "event_id": legacy["event_id"]})
        up = self.vote("like")
        down = self.vote("ignore", "b" * 24)
        clear = self.vote("clear")
        self.assertEqual((up["label"], down["label"], clear["label"]), ("like", "ignore", None))
        self.assertLess(up["event_id"], down["event_id"])
        self.assertLess(down["event_id"], clear["event_id"])
        legacy = self.label(story, "like")["feedback"]
        self.assertEqual(self.api.get(self.path).json(), {"label": None, "event_id": legacy["event_id"]})
        self.assertEqual(self.api.get(self.path).headers["cache-control"], "private, no-store")
        with connect() as db:
            events = db.execute("SELECT * FROM newsletter_feedback_events ORDER BY id").fetchall()
            self.assertEqual([e["label"] for e in events], ["ignore", "like", "ignore", "clear", "like"])
            self.assertEqual([e["semantics_version"] for e in events],
                             [None, SEMANTICS_VERSION, SEMANTICS_VERSION, SEMANTICS_VERSION, None])
            self.assertEqual([e["ghost_staff_id"] for e in events],
                             [None, self.staff_id, "b" * 24, self.staff_id, None])
            self.assertTrue(all(e["snapshot"] == events[0]["snapshot"] for e in events))
            self.assertEqual(events[0]["snapshot"]["body"], story["body"])
            for table, rows in before.items():
                self.assertEqual(db.execute(f"SELECT * FROM {table}").fetchall(), rows)
            for query in ("UPDATE newsletter_feedback_events SET ghost_staff_id='changed'",
                          "DELETE FROM newsletter_feedback_events"):
                with self.assertRaises(psycopg.errors.RaiseException):
                    db.execute(query)

    def test_operator_override_removes_active_panel_vote_and_coverage_example(self):
        with connect() as db:
            story = self.managed_story(db)
        for label in ("clear", "like", "ignore"):
            with self.subTest(label=label):
                vote = self.vote("ignore")
                self.assertEqual(self.api.get(self.path).json(), vote)
                legacy = self.label(story, label)["feedback"]
                self.assertEqual(self.api.get(self.path).json(),
                                 {"label": None, "event_id": legacy["event_id"]})
                with connect() as db:
                    cutoff = db.execute("SELECT clock_timestamp() AS cutoff").fetchone()["cutoff"]
                    self.assertEqual(preference_examples(db, cutoff=cutoff,
                        semantics_version=SEMANTICS_VERSION)["examples"], [])
        vote = self.vote("like")
        self.assertEqual(self.api.get(self.path).json(), vote)

    def test_shared_prelabel_prediction_remains_prospective(self):
        with connect() as db:
            story = self.managed_story(db)
            assessment.freeze_assessment(db, story["id"])
            original = self.complete(db)
        self.vote("ignore")
        with connect() as db:
            assessment.freeze_assessment(db, story["id"], request_id=uuid4())
            self.complete(db, "downrank")
        self.label(story, "like")
        self.vote("clear")
        with connect() as db:
            events = db.execute("SELECT * FROM newsletter_feedback_events ORDER BY id").fetchall()
        self.assertTrue(all(e["prelabel_assessment_id"] == original["id"] for e in events))
        self.assertTrue(all(e["prelabel_prediction"] == events[0]["prelabel_prediction"] for e in events))
        self.assertEqual(events[0]["prelabel_prediction"]["preference"]["choice"], "favour")
        stats = self.api.get("/api/preferences/calibration").json()
        self.assertEqual((stats["labelled"], stats["predicted"], stats["false_favour"]), (1, 1, 1))

    def test_existing_volume_concurrent_initialization_preserves_unversioned_history(self):
        with connect() as db:
            story = self.managed_story(db)
        self.label(story, "ignore")
        with connect() as db:
            old = db.execute("SELECT * FROM newsletter_feedback_events").fetchone()
            db.execute("ALTER TABLE newsletter_feedback_events DROP COLUMN ghost_staff_id, DROP COLUMN semantics_version")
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
        self.assertEqual(self.api.get(self.path).json(), {"label": None, "event_id": old["id"]})
        self.vote("like")

    def test_serialized_commit_order_and_insert_clock_after_wait(self):
        with connect() as db:
            self.managed_story(db)
        inserted, release, waiting = Event(), Event(), Event()
        second = {}

        def hold_first(db, story_id, label, **kwargs):
            if label == "clear":
                second.update(db.execute("SELECT pg_backend_pid() AS pid,now() AS started").fetchone())
                waiting.set()
            result = write_feedback(db, story_id, label, **kwargs)
            if label == "like":
                inserted.set()
                if not release.wait(10):
                    raise AssertionError("First writer release timed out")
            return result

        with ThreadPoolExecutor(max_workers=2) as pool, patch.object(app_module, "write_feedback", hold_first):
            first = pool.submit(self.vote, "like")
            try:
                self.assertTrue(inserted.wait(10))
                last = pool.submit(self.vote, "clear", "b" * 24)
                self.assertTrue(waiting.wait(10))
                with connect() as db:
                    deadline = time.monotonic() + 5
                    while not db.execute("SELECT 1 FROM pg_stat_activity WHERE pid=%s AND wait_event_type='Lock'",
                                         (second["pid"],)).fetchone():
                        self.assertLess(time.monotonic(), deadline, "Second writer did not serialize")
                        time.sleep(0.01)
                    cutoff = db.execute("SELECT clock_timestamp() AS cutoff").fetchone()["cutoff"]
                    self.assertEqual(self.api.get(self.path).json(), {"label": None, "event_id": None})
            finally:
                release.set()
            up, clear = first.result(timeout=10), last.result(timeout=10)
        self.assertGreater(clear["event_id"], up["event_id"])
        self.assertEqual(self.api.get(self.path).json(), clear)
        self.assertIsNone(clear["label"])
        with connect() as db:
            event = db.execute("SELECT * FROM newsletter_feedback_events WHERE id=%s", (clear["event_id"],)).fetchone()
        self.assertGreater(event["created_at"], cutoff)
        self.assertGreater(event["created_at"], second["started"])

    def test_rollback_does_not_replace_committed_state(self):
        with connect() as db:
            story = self.managed_story(db)
        up = self.vote("like")
        with connect() as db:
            with self.assertRaisesRegex(RuntimeError, "rollback"):
                with db.transaction():
                    write_feedback(db, story["id"], "clear", ghost_staff_id=self.staff_id)
                    raise RuntimeError("rollback")
        self.assertEqual(self.api.get(self.path).json(), up)


if __name__ == "__main__":
    unittest.main()
