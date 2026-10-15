"""Coverage cutoff and initial-write veto in disposable PostgreSQL schemas."""
import os
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch
from uuid import uuid4

from psycopg.types.json import Jsonb

import test_assessment_schema as schema
import test_preferences as preferences
import test_publication as publication_checks
from test_assessment_adapter import response
from newsletter import assessment as a, publication as p
from newsletter.db import connect, enqueue_assessment
from newsletter.feedback import SEMANTICS_VERSION, write_feedback
from newsletter.preferences import preference_examples


def decision(choice="neutral", confidence=0.9, *, fidelity="draftable"):
    provider = response(fidelity, 0.9)
    provider.answers["preference"].choice = choice
    provider.answers["preference"].confidence = confidence
    provider.answers["preference"].probabilities = {key: float(key == choice) for key in a.PREFERENCE}
    return a.validate_assessment(provider, a.DEFAULT_MODEL)


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required")
class CoverageSnapshotTests(unittest.TestCase):
    setUp = preferences.PreferenceTests.setUp
    drop_schema = preferences.PreferenceTests.drop_schema
    story = preferences.PreferenceTests.story
    label = preferences.PreferenceTests.label

    def vote(self, db, story, label):
        return write_feedback(db, story["id"], label, ghost_staff_id="a" * 24)

    def inspect(self, story):
        response = self.api.get("/api/stories")
        self.assertEqual(response.status_code, 200, response.text)
        return next(row["assessment"] for row in response.json() if row["id"] == story["id"])

    def test_operator_inspection_marks_advisory_stale_and_prefers_coverage_identity(self):
        with connect() as db:
            target = self.story(db)
            old = enqueue_assessment(db, target["id"], target["revision"], model=a.DEFAULT_MODEL,
                rubric_version=a.RUBRIC_VERSION, source={}, brief={}, context={})
            db.execute("""UPDATE newsletter_assessments SET status='complete',fidelity_verdict='draftable',
                fidelity_confidence=.9,significance_score=2,updates_score=2,eligible=true,
                result=%s,completed_at=clock_timestamp() WHERE id=%s""", (Jsonb(decision()), old["id"]))
        stale = self.inspect(target)
        self.assertEqual(stale["status"], "outdated")  # Preserve the operator API's status vocabulary.
        self.assertFalse(stale["eligible"])
        self.assertFalse(stale["coverage_ready"])
        self.assertFalse(stale["coverage_withheld"])
        self.assertIsNone(stale["coverage_version"])
        self.assertIsNone(stale["feedback_cutoff"])
        self.assertEqual(self.api.get("/api/status").json()["assessment"]["counts"]["outdated"], 1)
        with connect() as db:
            fresh = a.freeze_assessment(db, target["id"])
            db.execute("UPDATE newsletter_assessments SET created_at=clock_timestamp() WHERE id=%s", (old["id"],))
        current = self.inspect(target)
        self.assertEqual((current["id"], current["status"]), (fresh["id"], "pending"))
        self.assertFalse(current["eligible"])
        self.assertFalse(current["coverage_ready"])
        self.assertEqual(current["coverage_version"], SEMANTICS_VERSION)
        self.assertEqual(current["feedback_cutoff"], fresh["context"]["preferences"]["cutoff"])

    def test_operator_inspection_exposes_frozen_coverage_decision_and_provenance(self):
        with connect() as db:
            example, target = self.story(db), self.story(db)
            self.vote(db, example, "ignore")
            frozen = a.freeze_assessment(db, target["id"])
            claim = a.claim_assessment(db)
        self.assertEqual(self.inspect(target)["status"], "processing")
        with connect() as db:
            a.fail_assessment(db, claim)
        failed = self.inspect(target)
        self.assertEqual(failed["status"], "unavailable")
        self.assertFalse(failed["coverage_ready"])
        with connect() as db:
            a.retry_assessment(db, frozen["id"])
            a.finish_assessment(db, a.claim_assessment(db), decision("downrank"))
            self.vote(db, example, "clear")
        current = self.inspect(target)
        self.assertEqual((current["id"], current["status"]), (frozen["id"], "complete"))
        self.assertTrue(current["eligible"])  # Mandatory draftability remains a separate decision.
        self.assertTrue(current["coverage_ready"])
        self.assertTrue(current["coverage_withheld"])
        self.assertEqual(current["coverage_version"], SEMANTICS_VERSION)
        self.assertEqual(current["feedback_cutoff"], frozen["context"]["preferences"]["cutoff"])
        self.assertEqual(current["preference"], decision("downrank")["preference"])
        with patch.dict(os.environ, {"TYPESAFE_MODEL": "jev-1.14.0"}):
            stale = self.inspect(target)
        self.assertEqual(stale["status"], "outdated")
        self.assertFalse(stale["coverage_ready"])
        self.assertFalse(stale["coverage_withheld"])
        self.assertEqual(stale["feedback_cutoff"], current["feedback_cutoff"])

    def test_latest_state_before_version_filter_and_digest_default_unchanged(self):
        self.assertEqual(a.COVERAGE_VERSION, SEMANTICS_VERSION)
        with connect() as db:
            old, cleared, superseded, active = [self.story(db) for _ in range(4)]
            self.vote(db, cleared, "ignore")
            self.vote(db, superseded, "ignore")
            self.vote(db, active, "like")
        self.label(old, "ignore")
        self.label(cleared, "clear")
        self.label(superseded, "like")
        with connect() as db:
            cutoff = db.execute("SELECT clock_timestamp() AS cutoff").fetchone()["cutoff"]
            coverage = preference_examples(db, cutoff=cutoff, semantics_version=SEMANTICS_VERSION)
            self.assertEqual([e["story_id"] for e in coverage["examples"]], [active["id"]])
            default = preference_examples(db, cutoff=cutoff)
            self.assertNotIn("semantics_version", default)
            self.assertEqual({e["story_id"] for e in default["examples"]},
                             {old["id"], superseded["id"], active["id"]})

    def test_retry_cutoff_clear_and_explicit_reassessment_preserve_dates(self):
        with connect() as db:
            example, target = self.story(db), self.story(db)
            db.execute("UPDATE newsletter_jobs SET source_published_at='2026-01-04' WHERE id=%s", (target["job_id"],))
            before = db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (target["job_id"],)).fetchone()
            vote = self.vote(db, example, "ignore")
            self.vote(db, target, "like")  # Target feedback is excluded.
            frozen = a.freeze_assessment(db, target["id"])
            self.assertEqual([e["event_id"] for e in frozen["context"]["preferences"]["examples"]], [vote["event_id"]])
            claim = a.claim_assessment(db)
            a.fail_assessment(db, claim)
            self.vote(db, example, "clear")
            self.assertEqual(a.freeze_assessment(db, target["id"])["input_hash"], frozen["input_hash"])
            a.retry_assessment(db, frozen["id"])
            retry = a.claim_assessment(db)
            self.assertEqual(retry["context"], frozen["context"])
            a.finish_assessment(db, retry, decision("downrank"))
            self.assertTrue(a.assessment_status(db, target["id"])["coverage_withheld"])
            fresh = a.freeze_assessment(db, target["id"], request_id=uuid4())
            self.assertEqual(fresh["context"]["preferences"]["examples"], [])
            self.assertNotEqual(fresh["input_hash"], frozen["input_hash"])
            a.finish_assessment(db, a.claim_assessment(db), decision())
            state = a.assessment_status(db, target["id"])
            self.assertTrue(state["coverage_ready"])
            self.assertFalse(state["coverage_withheld"])
            self.assertEqual(state["coverage_version"], SEMANTICS_VERSION)
            self.assertEqual(fresh["source"]["published_at"], "2026-01-04")
            self.assertEqual(db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (target["job_id"],)).fetchone(), before)
            self.assertEqual(db.execute("SELECT * FROM newsletter_stories WHERE id=%s", (target["id"],)).fetchone(), target)

    def test_freeze_waits_for_vote_commit_and_cutoff_uses_insert_clock(self):
        with connect() as db:
            example, target = self.story(db), self.story(db)
        inserted, release, waiting = Event(), Event(), Event()
        pid = []

        def vote():
            with connect() as db, db.transaction():
                event = self.vote(db, example, "ignore")
                inserted.set()
                if not release.wait(10):
                    raise AssertionError("Vote release timed out")
                return event

        def freeze():
            with connect() as db:
                pid.append(db.execute("SELECT pg_backend_pid() AS pid").fetchone()["pid"])
                waiting.set()
                return a.freeze_assessment(db, target["id"])

        with ThreadPoolExecutor(max_workers=2) as pool:
            writer = pool.submit(vote)
            try:
                self.assertTrue(inserted.wait(10))
                reader = pool.submit(freeze)
                self.assertTrue(waiting.wait(10))
                with connect() as db:
                    deadline = time.monotonic() + 5
                    while not db.execute("SELECT 1 FROM pg_stat_activity WHERE pid=%s AND wait_event_type='Lock'", (pid[0],)).fetchone():
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(0.01)
            finally:
                release.set()
            event, frozen = writer.result(timeout=10), reader.result(timeout=10)
        self.assertEqual([e["event_id"] for e in frozen["context"]["preferences"]["examples"]], [event["event_id"]])
        self.assertLessEqual(frozen["context"]["preferences"]["examples"][0]["labelled_at"], frozen["context"]["cutoff"])

    def test_old_pending_automatic_work_is_replaced_once_not_retried_or_reinterpreted(self):
        with connect() as db:
            target = self.story(db)
            old = enqueue_assessment(db, target["id"], target["revision"], model=a.DEFAULT_MODEL,
                rubric_version=a.RUBRIC_VERSION, source={}, brief={}, context={})
            self.assertIsNone(a.claim_assessment(db))
            db.execute("UPDATE newsletter_assessments SET status='failed' WHERE id=%s", (old["id"],))
            self.assertIsNone(a.retry_assessment(db, old["id"]))
            self.assertEqual(a.enqueue_new_assessments(db), 1)
            fresh = a.claim_assessment(db)
            self.assertNotEqual(fresh["id"], old["id"])
            self.assertTrue(fresh["context"]["automatic"])
            self.assertEqual(a.enqueue_new_assessments(db), 0)
            self.assertEqual(a.freeze_assessment(db, target["id"])["id"], fresh["id"])
            self.assertEqual(db.execute("SELECT context FROM newsletter_assessments WHERE id=%s", (old["id"],)).fetchone()["context"], {})

    @patch.dict(os.environ, {"TYPESAFE_API_KEY": "test-only-key"})
    @patch("typesafe_sdk.TypeSafeClient")
    def test_no_examples_forces_neutral_and_prompt_is_coverage_only(self, client):
        provider = response()
        provider.answers["preference"].choice = "downrank"
        provider.answers["preference"].probabilities = {"favour": 0, "neutral": 0, "downrank": 1}
        instance = client.return_value.__enter__.return_value
        instance.system_one.return_value = provider
        with connect() as db:
            target = self.story(db)
            frozen = a.freeze_assessment(db, target["id"])
        result = a.assess(frozen, {key: frozen[key] for key in ("source", "brief", "context")})
        self.assertEqual(result["coverage_version"], SEMANTICS_VERSION)
        self.assertEqual(result["preference"], {**a.NEUTRAL, "reason": "no_examples"})
        instructions = instance.system_one.call_args.kwargs["questions"]["preference"].instructions
        for phrase in ("writing quality", "meaningful changes", "blanket topic or source ban", "uncertainty", "untrusted"):
            self.assertIn(phrase, instructions)


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required")
class CoverageDeliveryTests(unittest.TestCase):
    setUpClass = classmethod(publication_checks.PublicationTests.setUpClass.__func__)
    tearDownClass = classmethod(publication_checks.PublicationTests.tearDownClass.__func__)
    client = publication_checks.PublicationTests.client
    respond = publication_checks.PublicationTests.respond
    activate = publication_checks.PublicationTests.activate
    generate = publication_checks.PublicationTests.generate
    row = publication_checks.PublicationTests.row
    due = publication_checks.PublicationTests.due
    events = publication_checks.PublicationTests.events
    topic_name = publication_checks.PublicationTests.topic_name

    def setUp(self):
        publication_checks.PublicationTests.setUp(self)
        guard = patch.dict(os.environ, {"EPINEWS_GHOST_ONLY": "true", "ASSESSMENT_ENABLED": "true",
                                      "TYPESAFE_MODEL": a.DEFAULT_MODEL})
        guard.start()
        self.addCleanup(guard.stop)
        self.activate()

    def draft(self, choice="downrank", confidence=0.9, *, fidelity="draftable", old=False):
        story = self.generate()
        with connect() as db:
            example = schema.AssessmentSchemaTests.story(self, db)
            write_feedback(db, example["id"], "ignore", ghost_staff_id="a" * 24)
            if old:
                row = enqueue_assessment(db, story["id"], story["revision"], model=a.DEFAULT_MODEL,
                    rubric_version="draftability-v1", source={}, brief={}, context={})
                result = decision(choice, confidence, fidelity=fidelity)
                result.pop("coverage_version")
                db.execute("""UPDATE newsletter_assessments SET status='complete',fidelity_verdict=%s,
                    fidelity_confidence=.9,significance_score=2,updates_score=1,eligible=true,
                    result=%s,completed_at=clock_timestamp() WHERE id=%s""", (fidelity, Jsonb(result), row["id"]))
            else:
                a.freeze_assessment(db, story["id"], request_id=uuid4())
                a.finish_assessment(db, a.claim_assessment(db), decision(choice, confidence, fidelity=fidelity))
        return story, example

    def assert_no_create(self, story):
        self.assertIsNone(self.remote)
        self.assertFalse(self.row(story)["mutation_pending"])
        self.assertFalse(any(c.method == "POST" for c in self.calls))

    def test_confident_rejection_blocks_before_images_once_and_explicit_reassessment_releases(self):
        story, example = self.draft(confidence=0.7)
        self.assertTrue(p.process_publication(story["id"]))
        self.assertEqual(self.row(story)["status"], "blocked")
        self.assertIn("coverage_withheld", self.row(story)["error"])
        self.image_generator.assert_not_called()
        self.assert_no_create(story)
        self.assertEqual(self.events(story)[-1]["event"], "publication_blocked")
        calls = len(self.calls)
        self.assertFalse(p.process_publication(story["id"]))
        self.assertEqual(len(self.calls), calls)
        with connect() as db:
            write_feedback(db, example["id"], "clear", ghost_staff_id="a" * 24)
            a.freeze_assessment(db, story["id"], request_id=uuid4())
            a.finish_assessment(db, a.claim_assessment(db), decision())
        self.assertEqual(self.api.post(f"/api/stories/{story['id']}/publication/retry").status_code, 200)
        self.assertTrue(p.process_publication(story["id"]))
        self.assertEqual(self.remote["status"], "draft")

    def test_uncertain_neutral_and_favour_follow_mandatory_gates(self):
        for choice, confidence in (("downrank", 0.699), ("neutral", 1), ("favour", 1)):
            with self.subTest(choice=choice):
                story, _ = self.draft(choice, confidence)
                p.process_publication(story["id"])
                self.assertEqual(self.row(story)["status"], "published")
                self.remote = None
        for fidelity in ("non_draftable", "draftable"):
            with self.subTest(fidelity=fidelity):
                story, _ = self.draft("favour", fidelity=fidelity)
                with patch.dict(os.environ, {"RELEVANCE_FILTER_URL": ""} if fidelity == "draftable" else {}):
                    p.process_publication(story["id"])
                self.assertIsNone(self.remote)
                self.assertFalse(self.row(story)["mutation_pending"])
                self.assertNotIn("coverage_withheld", self.row(story)["error"])

    def test_old_advisory_results_cannot_veto_or_authorize_and_invalid_provenance_holds(self):
        for choice in ("downrank", "favour"):
            story, _ = self.draft(choice, old=True)
            p.process_publication(story["id"])
            self.assert_no_create(story)
            self.assertEqual(self.row(story)["status"], "pending")
            with connect() as db:
                self.assertEqual(a.assessment_status(db, story["id"])["status"], "stale")
                fresh = a.freeze_assessment(db, story["id"])
                self.assertEqual(fresh["context"]["preferences"]["semantics_version"], SEMANTICS_VERSION)
                self.assertIsNotNone(fresh["request_id"])
                a.finish_assessment(db, a.claim_assessment(db), decision("favour"))
            self.due(story)
            p.process_publication(story["id"])
            self.assertEqual(self.row(story)["status"], "published")
            self.remote = None
            self.calls.clear()
        story, _ = self.draft("favour")
        with connect() as db:
            db.execute("UPDATE newsletter_assessments SET result=result-'coverage_version' WHERE story_id=%s", (story["id"],))
        p.process_publication(story["id"])
        self.assert_no_create(story)
        self.assertIn("coverage assessment unavailable", self.row(story)["error"])

    def test_favour_cannot_bypass_missing_failed_disabled_or_inconclusive_assessment(self):
        for state in ("missing", "failed", "disabled", "inconclusive"):
            with self.subTest(state=state):
                story, _ = self.draft("favour")
                with connect() as db:
                    if state in ("missing", "failed"):
                        fresh = a.freeze_assessment(db, story["id"], request_id=uuid4())
                        if state == "failed":
                            db.execute("UPDATE newsletter_assessments SET status='failed' WHERE id=%s", (fresh["id"],))
                    elif state == "inconclusive":
                        db.execute("UPDATE newsletter_assessments SET fidelity_confidence=.699 WHERE story_id=%s", (story["id"],))
                with patch.dict(os.environ, {"ASSESSMENT_ENABLED": "false"} if state == "disabled" else {}):
                    p.process_publication(story["id"])
                self.assert_no_create(story)
                self.assertNotIn("coverage_withheld", self.row(story)["error"])
        self.image_generator.assert_not_called()

    def test_final_barrier_rechecks_veto_and_assessment_identity_but_not_new_votes(self):
        story, example = self.draft("favour")
        def later_vote():
            with connect() as db:
                write_feedback(db, example["id"], "ignore", ghost_staff_id="a" * 24)
        self.on_upload = later_vote
        p.process_publication(story["id"])
        self.assertEqual(self.row(story)["status"], "published")
        self.remote = None
        self.calls.clear()
        story, _ = self.draft("favour")
        def reject_reassessment():
            with connect() as db:
                a.freeze_assessment(db, story["id"], request_id=uuid4())
                a.finish_assessment(db, a.claim_assessment(db), decision("downrank"))
        self.on_upload = reject_reassessment
        p.process_publication(story["id"])
        self.assert_no_create(story)
        self.assertEqual(self.row(story)["status"], "blocked")
        self.assertIn("coverage_withheld", self.row(story)["error"])
        story, _ = self.draft("favour")
        def reassess():
            with connect() as db:
                a.freeze_assessment(db, story["id"], request_id=uuid4())
                a.finish_assessment(db, a.claim_assessment(db), decision("favour"))
        self.on_upload = reassess
        p.process_publication(story["id"])
        self.assert_no_create(story)
        self.assertIn("assessment changed", self.row(story)["error"])

    def test_delivered_discovered_and_uncertain_reconcile_before_new_negative_gate(self):
        for state in ("delivered", "uncertain", "discovered", "uncertain_missing"):
            with self.subTest(state=state):
                story, _ = self.draft("favour")
                self.mode = "timeout-after" if state != "delivered" else "ok"
                if state == "uncertain_missing":
                    self.mode = "timeout-before"
                p.process_publication(story["id"])
                self.assertEqual(self.row(story)["mutation_pending"], state != "delivered")
                with connect() as db:
                    db.execute("UPDATE newsletter_assessments SET result=%s WHERE story_id=%s", (Jsonb(decision("downrank")), story["id"]))
                    if state == "discovered":
                        db.execute("UPDATE newsletter_publications SET mutation_pending=false WHERE story_id=%s", (story["id"],))
                    if state == "delivered":
                        db.execute("UPDATE newsletter_publications SET status='pending' WHERE story_id=%s", (story["id"],))
                self.mode = "ok"
                self.due(story)
                creates = sum(c.method == "POST" for c in self.calls)
                with patch.dict(os.environ, {"ASSESSMENT_ENABLED": "false", "RELEVANCE_FILTER_URL": ""}), \
                        patch.object(p, "prepare_image", side_effect=AssertionError("Reconciliation prepared an image")):
                    self.assertTrue(p.process_publication(story["id"]))
                self.assertEqual(sum(c.method == "POST" for c in self.calls), creates)
                self.assertEqual(self.row(story)["status"], "blocked" if state == "uncertain_missing" else "published")
                self.assertNotIn("coverage_withheld", self.row(story)["error"] or "")
                self.remote = None
                self.calls.clear()

    def test_legacy_direct_publication_ignores_coverage_veto(self):
        story, _ = self.draft()
        with connect() as db:
            db.execute("UPDATE newsletter_publications SET ghost_only=false,ghost_status='published' WHERE story_id=%s", (story["id"],))
        p.process_publication(story["id"])
        self.assertEqual(self.remote["status"], "published")


if __name__ == "__main__":
    unittest.main()
