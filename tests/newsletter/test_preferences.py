"""Prospective feedback: real transactions, immutable inputs and calibration."""
import os
import time
import unittest
from datetime import date
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient

import test_assessment_schema as schema_checks
from newsletter import assessment as a
from newsletter import digest
from newsletter.app import app
import newsletter.app as app_module
from newsletter.db import activate_assessments, connect, initialize
from newsletter.editorial_memory import memory_context
from newsletter.feedback import write_feedback
from newsletter.preferences import preference_context, preference_examples
from newsletter.services import ServiceError
from test_assessment_worker import supported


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
        a.finish_assessment(db, row, {**supported(), "fidelity": {"choice": "draftable", "confidence": 0.9},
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
        self.assertEqual(stats["breakdown"][0]["rubric_version"], a.RUBRIC_VERSION)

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
                return a.finish_assessment(db, claim, {**supported(),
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

    def publish_memory(self, db, content, event_ids):
        run = db.execute("""INSERT INTO newsletter_editorial_memory_runs
            (vote_cutoff,rebuild,rebuild_requested,covered_event_ids,active_event_ids,input_event_ids,
             provider,model,prompt_version,status) VALUES (%s,true,0,%s,%s,%s,
             'https://memory.example/v1','memory-test','editorial-memory-v1','complete') RETURNING id""",
            (max(event_ids, default=0), event_ids, event_ids, event_ids)).fetchone()["id"]
        version = db.execute("""INSERT INTO newsletter_editorial_memory_versions(run_id,content)
            VALUES (%s,%s) RETURNING id""", (run, content)).fetchone()["id"]
        db.execute("UPDATE newsletter_editorial_memory_state SET version_id=%s WHERE id=1", (version,))
        return memory_context(db)

    def test_published_memory_old_votes_failed_refresh_retry_and_explicit_reassessment(self):
        with connect() as db:
            events = []
            for _ in range(14):
                example = self.story(db)
                events.append(write_feedback(db, example["id"], "ignore", ghost_staff_id="a" * 24)["event_id"])
            target = self.story(db)
            cutoff = db.execute("SELECT clock_timestamp() AS cutoff").fetchone()["cutoff"]
            recent = preference_examples(db, cutoff=cutoff, semantics_version=a.COVERAGE_VERSION)
            self.assertNotIn(events[0], [e["event_id"] for e in recent["examples"]])
            memory = self.publish_memory(db, "# EditorialMemory\nPreserve the oldest supported pattern.\n", events)
            frozen = a.freeze_assessment(db, target["id"])
            self.assertEqual(frozen["context"]["preferences"]["memory"], memory)
            self.assertEqual(frozen["context"]["preferences"]["examples"], [])
            claim = a.claim_assessment(db)
            a.fail_assessment(db, claim)
            # An unavailable refresh cannot expose its unfinished summary.
            pending = db.execute("""INSERT INTO newsletter_editorial_memory_runs
                (vote_cutoff,rebuild,rebuild_requested,covered_event_ids,active_event_ids,input_event_ids,
                 provider,model,prompt_version,summary,error) VALUES (0,true,0,'{}','{}','{}',
                 'https://memory.example/v1','memory-test','editorial-memory-v1','UNPUBLISHED',
                 'Editorial memory update unavailable; retry scheduled') RETURNING id""").fetchone()["id"]
            newer = a.freeze_assessment(db, target["id"], request_id=uuid4())
            self.assertEqual(newer["context"]["preferences"]["memory"], memory)
            refresh_claim = a.claim_assessment(db)
            self.assertEqual(refresh_claim["id"], newer["id"])
            a.fail_assessment(db, refresh_claim)
            db.execute("UPDATE newsletter_editorial_memory_runs SET status='complete' WHERE id=%s", (pending,))
            updated = self.publish_memory(db, "New cumulative pattern", events)
            replay = a.freeze_assessment(db, target["id"])
            for field in ("id", "request_id", "story_id", "story_revision", "model", "rubric_version",
                          "source", "brief", "context", "input_hash", "created_at"):
                self.assertEqual(replay[field], frozen[field], field)
            self.assertIsNotNone(a.retry_assessment(db, frozen["id"]))
            self.assertIsNone(a.claim_assessment(db))  # Older automatic retry cannot replace explicit work.
            self.assertIsNotNone(a.retry_assessment(db, newer["id"]))
            retry = a.claim_assessment(db)
            self.assertEqual(retry["id"], newer["id"])  # Explicit requests outrank automatic replays.
            self.assertEqual(retry["context"], newer["context"])
            self.assertEqual(retry["input_hash"], newer["input_hash"])
            explicit = a.freeze_assessment(db, target["id"], request_id=uuid4())
            self.assertEqual(explicit["context"]["preferences"]["memory"], updated)
            self.assertNotEqual(explicit["input_hash"], frozen["input_hash"])
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_publications").fetchone()["n"], 0)

    def test_no_memory_and_self_label_omit_whole_summary_not_other_examples(self):
        with connect() as db:
            target, other = self.story(db), self.story(db)
            self_vote = write_feedback(db, target["id"], "ignore", ghost_staff_id="a" * 24)["event_id"]
            other_vote = write_feedback(db, other["id"], "like", ghost_staff_id="a" * 24)["event_id"]
            cutoff = db.execute("SELECT clock_timestamp() AS cutoff").fetchone()["cutoff"]
            missing = preference_context(db, cutoff=cutoff, exclude_story_ids=(target["id"],))
            self.assertIsNone(missing["memory"])
            self.assertEqual(missing["memory_status"], "not_published")
            memory = self.publish_memory(db, "Target's own label must not leak", [self_vote, other_vote])
            excluded = a.freeze_assessment(db, target["id"])["context"]["preferences"]
            self.assertIsNone(excluded["memory"])
            self.assertEqual(excluded["memory_status"], "excluded_self")
            self.assertEqual(excluded["excluded_memory_version_id"], memory["version_id"])
            self.assertEqual([e["event_id"] for e in excluded["examples"]], [other_vote])
            self.assertNotIn(memory["content"], str(excluded))
            # Digest's shared caller applies the same exclusion across its candidate set.
            cutoff = db.execute("SELECT clock_timestamp() AS cutoff").fetchone()["cutoff"]
            digest = preference_context(db, cutoff=cutoff, exclude_story_ids=(target["id"], other["id"]))
            self.assertIsNone(digest["memory"])
            self.assertEqual(digest["examples"], [])

    def test_exact_memory_is_not_truncated_to_fit_recent_coverage(self):
        with connect() as db:
            for _ in range(8):
                story = self.story(db)
                db.execute("UPDATE newsletter_stories SET body=%s WHERE id=%s", ("ص" * 2000, story["id"]))
            # Worst-case JSON escaping at the memory character limit.
            memory = self.publish_memory(db, "\x01" * 2200, [])
            row = a.freeze_assessment(db, self.story(db)["id"])
            self.assertEqual(row["context"]["preferences"]["memory"], memory)
            self.assertLessEqual(a._bytes(row["context"]), a.CONTEXT_BYTES)
            self.assertGreater(row["context"]["omitted"], 0)

    def test_digest_freezes_memory_on_provider_failure_and_still_includes_every_article(self):
        with connect() as db:
            memory = self.publish_memory(db, "Prefer consequential developments", [])
        stories = [{"id": index, "headline": f"خبر {index}", "body": f"النص الكامل {index}",
                    "source_url": "https://example.com/news"} for index in (1001, 1002)]
        highlights = digest.DigestInput(intro="أخبار الأسبوع", top_story_ids=[1001])

        def publish_during_ghost_read(*args):
            # A separate writer commits after build_digest freezes its cutoff, before
            # it selects preferences following slow Ghost reads.
            with connect() as db:
                example = self.story(db)
                event = write_feedback(db, example["id"], "ignore", ghost_staff_id="a" * 24)["event_id"]
                self.publish_memory(db, "Post-cutoff vote and memory must not leak", [event])
            return stories

        with patch.object(digest, "enabled", return_value=True), \
                patch.object(digest, "configuration_error", return_value=None), \
                patch.object(digest, "stories_for", side_effect=publish_during_ghost_read) as fetch, \
                patch.object(digest, "llm_configured", return_value=True), \
                patch.object(digest.surveillance, "prepare", return_value={"rows": []}), \
                patch.object(digest, "create_draft"), \
                patch.object(digest, "generate_digest", side_effect=ServiceError("Model request failed")) as generate:
            with self.assertRaises(ServiceError):
                digest.build_digest(date(2026, 10, 18))
            with connect() as db:
                frozen = db.execute("SELECT selection_inputs FROM newsletter_digests").fetchone()["selection_inputs"]
                self.assertEqual(frozen["preferences"]["memory"], memory)
                self.publish_memory(db, "A newer preference must not enter this retry", [])
            fetch.side_effect = AssertionError("Retry must reuse frozen stories")
            generate.side_effect = None
            generate.return_value = highlights
            row = digest.build_digest(date(2026, 10, 18))
        self.assertEqual(generate.call_args.args[1], frozen["preferences"])
        self.assertEqual(row["selection_inputs"], frozen)
        self.assertEqual(row["story_count"], 2)
        for story in stories:
            self.assertIn(story["body"], row["managed_html"])

    def test_memory_cutoff_before_first_publication_and_exact_version_boundary(self):
        with connect() as db:
            cutoff = db.execute("SELECT clock_timestamp() AS cutoff").fetchone()["cutoff"]
            memory = self.publish_memory(db, "Published after cutoff", [])
            before = preference_context(db, cutoff=cutoff)
            self.assertIsNone(before["memory"])
            self.assertEqual(before["memory_status"], "not_published")
            boundary = db.execute("SELECT created_at FROM newsletter_editorial_memory_versions WHERE id=%s",
                                  (memory["version_id"],)).fetchone()["created_at"]
            self.assertEqual(preference_context(db, cutoff=boundary)["memory"], memory)

    def test_memory_cutoff_rejects_future_contributing_evidence(self):
        with connect() as db:
            memory = self.publish_memory(db, "Eligible prior version", [])
            example = self.story(db)
            event = db.execute("""INSERT INTO newsletter_feedback_events
                (story_id,label,snapshot,semantics_version,created_at)
                VALUES (%s,'ignore','{}',%s,clock_timestamp()+interval '1 day') RETURNING id""",
                (example["id"], a.COVERAGE_VERSION)).fetchone()["id"]
            self.publish_memory(db, "Future evidence must not enter frozen context", [event])
            cutoff = db.execute("SELECT clock_timestamp() AS cutoff").fetchone()["cutoff"]
            self.assertEqual(preference_context(db, cutoff=cutoff)["memory"], memory)


if __name__ == "__main__":
    unittest.main()
