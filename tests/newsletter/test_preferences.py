"""Prospective feedback: real transactions, immutable inputs and calibration."""
import os
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient

import test_assessment_schema as schema_checks
from newsletter import assessment as a
from newsletter.app import app
import newsletter.app as app_module
from newsletter.db import activate_assessments, connect, initialize
from newsletter.preferences import preference_examples


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required")
class PreferenceTests(unittest.TestCase):
    drop_schema = schema_checks.AssessmentSchemaTests.drop_schema
    story = schema_checks.AssessmentSchemaTests.story

    def setUp(self):
        schema_checks.AssessmentSchemaTests.setUp(self)
        env = patch.dict(os.environ, {"APP_TOKEN": "feedback-test", "ASSESSMENT_ENABLED": "true",
                                     "TYPESAFE_MODEL": a.DEFAULT_MODEL})
        env.start()
        self.addCleanup(env.stop)
        self.api = TestClient(app, headers={"Authorization": "Bearer feedback-test"})
        self.addCleanup(self.api.close)
        with connect() as db:
            activate_assessments(db)

    def label(self, story, label):
        response = self.api.post(f'/api/stories/{story["id"]}/feedback', json={"label": label})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def complete(self, db, choice="favour", *, reason=None):
        row = a.claim_assessment(db)
        preference = {"choice": choice, "confidence": 0.9,
                      "probabilities": {key: float(key == choice) for key in a.PREFERENCE}}
        if reason:
            preference.update(reason=reason, confidence=1.0)
        a.finish_assessment(db, row, {"fidelity": {"choice": "draftable", "confidence": 0.9},
            "scores": {name: {"score": 3} for name in a.RUBRICS}, "eligible": True,
            "preference": preference})
        return row

    def test_auth_validation_reviewed_story_append_only_and_no_mutations(self):
        with connect() as db:
            story = self.story(db, review="approved")
            before = db.execute("SELECT * FROM newsletter_jobs").fetchall()
        path = f'/api/stories/{story["id"]}/feedback'
        with TestClient(app) as anonymous:
            self.assertEqual(anonymous.post(path, json={"label": "like"}).status_code, 401)
            self.assertEqual(anonymous.get('/api/preferences/calibration').status_code, 401)
        for payload in ({}, {"label": "secret-invalid"}, {"label": True},
                        {"label": "like", "body": "secret-invalid"}):
            result = self.api.post(path, json=payload)
            self.assertEqual(result.status_code, 422)
            self.assertNotIn("secret-invalid", result.text)
        for label in ("like", "ignore", "clear"):
            self.assertEqual(self.label(story, label)["feedback"]["label"], label)
        with connect() as db:
            self.assertEqual(db.execute("SELECT * FROM newsletter_stories").fetchone(), story)
            self.assertEqual(db.execute("SELECT * FROM newsletter_jobs").fetchall(), before)
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_publications").fetchone()["n"], 0)
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_feedback_events").fetchone()["n"], 3)
            for query in ("UPDATE newsletter_feedback_events SET label='like'", "DELETE FROM newsletter_feedback_events"):
                with self.assertRaises(psycopg.errors.RaiseException):
                    db.execute(query)
        initialize()
        self.assertEqual(self.api.get('/api/preferences/calibration').json()["labelled"], 1)

    def test_prelabel_completed_prediction_only_first_label_no_replay_leakage(self):
        with connect() as db:
            story = self.story(db)
            a.freeze_assessment(db, story["id"])
            self.complete(db)
            late = self.story(db)
            a.freeze_assessment(db, late["id"])
        self.label(story, "ignore")
        self.label(story, "like")
        self.label(story, "clear")
        self.label(late, "like")
        with connect() as db:
            self.complete(db)
            a.freeze_assessment(db, story["id"], request_id=uuid4())
            self.complete(db, "downrank")
        self.label(late, "ignore")
        stats = self.api.get('/api/preferences/calibration').json()
        self.assertEqual((stats["labelled"], stats["predicted"], stats["false_favour"], stats["agreement"]),
                         (2, 1, 1, 0))
        self.assertEqual(stats["breakdown"][0]["rubric_version"], "draftability-v1")

    def test_weekly_first_label_dates_and_neutral_are_not_directional_evidence(self):
        with patch.dict(os.environ, {"EPINEWS_TIMEZONE": "Asia/Riyadh"}), connect() as db:
            stories = []
            for choice, date, reason in (("favour", "2026-01-04T21:30:00Z", None),
                                         ("neutral", "2025-12-31T12:00:00Z", "no_examples")):
                story = self.story(db)
                stories.append(story)
                a.freeze_assessment(db, story["id"])
                claim = self.complete(db, choice, reason=reason)
                db.execute("UPDATE newsletter_assessments SET completed_at=%s::timestamptz-interval '1 hour' WHERE id=%s",
                           (date, claim["id"]))
                db.execute("""INSERT INTO newsletter_feedback_events
                    (story_id,label,snapshot,created_at,prelabel_assessment_id,prelabel_prediction)
                    SELECT story_id,'like',brief,%s,id,jsonb_build_object('model',model,
                        'rubric_version',rubric_version,'completed_at',completed_at,
                        'preference',result->'preference') FROM newsletter_assessments WHERE id=%s""",
                    (date, claim["id"]))
            missing = self.story(db)
            db.execute("""INSERT INTO newsletter_feedback_events(story_id,label,snapshot,created_at)
                VALUES (%s,'ignore','{}','2026-01-06T12:00:00Z')""", (missing["id"],))
            before = self.api.get('/api/preferences/calibration').json()
            # Relabels in another week must not move the first label's cohort or outcome.
            for story in stories:
                self.label(story, "ignore")
                self.label(story, "clear")
            after = self.api.get('/api/preferences/calibration').json()
        self.assertEqual(after, before)
        self.assertEqual(after["timezone"], "Asia/Riyadh")
        self.assertEqual((after["labelled"], after["predicted"], after["confident"],
                          after["neutral"], after["agreement_rate"]), (3, 2, 1, 1, 1.0))
        self.assertEqual([week["week_start"] for week in after["weekly"]], ["2025-12-29", "2026-01-05"])
        self.assertEqual((after["weekly"][0]["neutral"], after["weekly"][0]["confident"]), (1, 0))
        self.assertEqual((after["weekly"][1]["labelled"], after["weekly"][1]["predicted"]), (2, 1))
        self.assertEqual((after["breakdown"][0]["predicted"], after["breakdown"][0]["confident"]), (2, 1))

    def test_feedback_capture_fences_concurrent_assessment_completion(self):
        with connect() as db:
            story = self.story(db)
            a.freeze_assessment(db, story["id"])
            claim = a.claim_assessment(db)
        captured, release, completing = Event(), Event(), Event()
        original = app_module.select_stories
        pid = []

        def hold_feedback(*args, **kwargs):
            captured.set()  # Feedback is inserted; its assessment share lock remains held.
            if not release.wait(10):
                raise AssertionError("Feedback release timed out")
            return original(*args, **kwargs)

        def finish():
            with connect() as db:
                pid.append(db.execute("SELECT pg_backend_pid() AS pid").fetchone()["pid"])
                completing.set()
                return a.finish_assessment(db, claim, {
                    "fidelity": {"choice": "draftable", "confidence": 0.9},
                    "scores": {name: {"score": 3} for name in a.RUBRICS}, "eligible": True,
                    "preference": {"choice": "favour", "confidence": 0.9}})

        with ThreadPoolExecutor(max_workers=2) as pool, patch.object(app_module, "select_stories", hold_feedback):
            feedback = pool.submit(self.label, story, "like")
            try:
                self.assertTrue(captured.wait(10))
                completion = pool.submit(finish)
                self.assertTrue(completing.wait(10))
                with connect() as db:
                    deadline = time.monotonic() + 5
                    while not db.execute("SELECT pid FROM pg_stat_activity WHERE pid=%s AND wait_event_type='Lock'",
                                         (pid[0],)).fetchone():
                        self.assertLess(time.monotonic(), deadline, "Completion did not wait for feedback lock")
                        time.sleep(0.01)
            finally:
                release.set()
            feedback.result(timeout=10)
            self.assertIsNotNone(completion.result(timeout=10))
        self.label(story, "ignore")
        with connect() as db:
            events = db.execute("SELECT * FROM newsletter_feedback_events ORDER BY id").fetchall()
            self.assertTrue(all(event["prelabel_assessment_id"] == claim["id"] for event in events))
            self.assertTrue(all(event["prelabel_prediction"] is None for event in events))
            completed = db.execute("SELECT completed_at FROM newsletter_assessments WHERE id=%s", (claim["id"],)).fetchone()
            self.assertLess(events[0]["created_at"], completed["completed_at"])
        self.assertEqual(self.api.get('/api/preferences/calibration').json()["predicted"], 0)

    def test_bounded_balanced_snapshot_cutoff_exclusion_clear_and_frozen_replay(self):
        with connect() as db:
            stories = [self.story(db) for _ in range(5)]
        for story, label in zip(stories, ("like", "like", "like", "ignore", "ignore")):
            self.label(story, label)
        with connect() as db:
            cutoff = db.execute("SELECT clock_timestamp() AS cutoff").fetchone()["cutoff"]
            context = preference_examples(db, cutoff=cutoff, exclude_story_ids=(stories[0]["id"],), limit=4)
            self.assertEqual([e["label"] for e in context["examples"]], ["like", "ignore", "like", "ignore"])
            candidate = self.story(db)
            frozen = a.freeze_assessment(db, candidate["id"])
            db.execute("UPDATE newsletter_stories SET body='Later edit' WHERE id=%s", (stories[1]["id"],))
        self.label(stories[1], "ignore")
        self.label(stories[2], "clear")
        with connect() as db:
            self.assertEqual(preference_examples(db, cutoff=cutoff, exclude_story_ids=(stories[0]["id"],), limit=4), context)
            self.assertTrue(all(e["snapshot"]["body"] == "Brief" for e in context["examples"]))
            self.assertEqual(a.freeze_assessment(db, candidate["id"]), frozen)
            small = preference_examples(db, cutoff=cutoff, byte_budget=512)
            self.assertGreater(small["omitted"], 0)
            with self.assertRaises(psycopg.errors.RaiseException):
                db.execute("UPDATE newsletter_assessments SET context='{}' WHERE id=%s", (frozen["id"],))

    def test_recommended_preference_tiers_cannot_override_fidelity(self):
        with connect() as db:
            stories = []
            for choice in ("downrank", "neutral", "favour", "favour"):
                story = self.story(db)
                stories.append(story)
                a.freeze_assessment(db, story["id"])
                claim = self.complete(db, choice)
                if len(stories) == 4:
                    db.execute("UPDATE newsletter_assessments SET eligible=false WHERE id=%s", (claim["id"],))
        rows = self.api.get('/api/stories?order=recommended').json()
        self.assertEqual([row["id"] for row in rows], [stories[i]["id"] for i in (2, 1, 0, 3)])
        self.assertEqual(rows[0]["assessment"]["preference"]["choice"], "favour")


if __name__ == "__main__":
    unittest.main()
