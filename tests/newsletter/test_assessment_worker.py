"""Real durable assessment transitions; no live provider or normal stack."""
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event, Thread
from unittest.mock import patch
from uuid import uuid4

import test_assessment_schema as schema_checks
from newsletter import assessment as a
from newsletter.db import activate_assessments, connect, enqueue_assessment, initialize
from test_assessment_adapter import response


def supported():
    return a.validate_assessment(response(confidence=0.9, scores=(3,)), a.DEFAULT_MODEL)


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required")
class AssessmentWorkerTests(unittest.TestCase):
    setUp = schema_checks.AssessmentSchemaTests.setUp
    drop_schema = schema_checks.AssessmentSchemaTests.drop_schema
    story = schema_checks.AssessmentSchemaTests.story

    def enable(self):
        guard = patch.dict(os.environ, {"TYPESAFE_ENABLED": "true", "TYPESAFE_MODEL": a.DEFAULT_MODEL})
        guard.start()
        self.addCleanup(guard.stop)

    def queued(self, db):
        activate_assessments(db)
        story = self.story(db)
        return story, a.freeze_assessment(db, story["id"])

    def test_default_off_activation_and_pending_only(self):
        with patch.dict(os.environ):
            os.environ.pop("TYPESAFE_ENABLED", None)
            self.assertFalse(a.enabled())
            self.assertFalse(a.process_assessment())
        with connect() as db:
            old = self.story(db)
            self.assertEqual(a.enqueue_new_assessments(db), 0)
            self.enable()
            a.enqueue_new_assessments(db)  # Establish activation before new arrivals.
            fresh = self.story(db)
            self.story(db, review="approved")
            self.story(db, review="rejected")
            self.assertEqual(a.enqueue_new_assessments(db), 1)
            self.assertEqual(a.enqueue_new_assessments(db), 0)
            db.execute("UPDATE newsletter_stories SET revision=2 WHERE id=%s", (old["id"],))
            self.assertEqual(a.enqueue_new_assessments(db), 0)
            self.assertEqual(db.execute("SELECT story_id FROM newsletter_assessments").fetchone()["story_id"], fresh["id"])
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_publications").fetchone()["n"], 0)

    def test_delivered_or_uncertain_identity_refuses_new_work_but_preserves_replay(self):
        self.enable()
        for marker in ("ghost_id='saved-ghost-id'", "delivered_at=clock_timestamp()",
                       "published_revision=1", "mutation_pending=true"):
            with self.subTest(marker=marker), connect() as db:
                story = self.story(db)
                request = uuid4()
                original = a.freeze_assessment(db, story["id"], request_id=request)
                a.finish_assessment(db, a.claim_assessment(db), supported())
                queued = a.freeze_assessment(db, story["id"], request_id=uuid4())
                db.execute("""INSERT INTO newsletter_publications(story_id,integration_id,ghost_status)
                    VALUES (%s,%s,'draft')""", (story["id"], uuid4()))
                db.execute("UPDATE newsletter_publications SET " + marker + " WHERE story_id=%s", (story["id"],))
                before = db.execute("SELECT * FROM newsletter_assessments WHERE story_id=%s ORDER BY id",
                                    (story["id"],)).fetchall()
                history = a.evaluation_history(db, original["id"])
                with patch.object(a, "preference_context", side_effect=AssertionError("must not freeze new inputs")):
                    self.assertIsNone(a.freeze_assessment(db, story["id"], request_id=uuid4()))
                self.assertIsNone(enqueue_assessment(db, story["id"], story["revision"],
                    model=original["model"], rubric_version=original["rubric_version"],
                    source=original["source"], brief=original["brief"], context=original["context"], request_id=uuid4()))
                self.assertIsNone(a.claim_assessment(db))
                self.assertEqual(a.enqueue_new_assessments(db), 0)
                self.assertEqual(a.freeze_assessment(db, story["id"], request_id=request), before[0])
                self.assertEqual(a.freeze_assessment(db, story["id"], request_id=queued["request_id"]), before[1])
                self.assertEqual(db.execute("SELECT * FROM newsletter_assessments WHERE story_id=%s ORDER BY id",
                                            (story["id"],)).fetchall(), before)
                self.assertEqual(a.evaluation_history(db, original["id"]), history)

    def test_concurrent_claims_restart_recovery_and_stale_fencing(self):
        self.enable()
        with connect() as db:
            story, queued = self.queued(db)
        barrier = Barrier(4)

        def claim(_):
            barrier.wait(timeout=10)
            with connect() as db:
                return a.claim_assessment(db)

        with ThreadPoolExecutor(max_workers=4) as pool:
            claims = [r for r in pool.map(claim, range(4)) if r]
        self.assertEqual(len(claims), 1)
        first = claims[0]
        with connect() as db:
            db.execute("UPDATE newsletter_assessments SET lease_until=now()-interval '1 second'")
            self.assertIsNone(a.finish_assessment(db, first, supported()))
            self.assertIsNone(a.fail_assessment(db, first))
            self.assertEqual(len(a.recover_assessments(db)), 1)
            self.assertIsNone(a.claim_assessment(db))  # Recovery backoff is durable.
            self.assertIsNotNone(a.retry_assessment(db, queued["id"]))
        with connect() as db:  # Fresh connection after simulated restart.
            second = a.claim_assessment(db)
            self.assertEqual(second["attempts"], 2)
            self.assertNotEqual(first["claim_token"], second["claim_token"])
            self.assertEqual(second["input_hash"], first["input_hash"])
            self.assertIsNone(a.retry_assessment(db, queued["id"]))
            self.assertIsNone(a.finish_assessment(db, first, supported()))
            self.assertIsNone(a.fail_assessment(db, first))
            self.assertIsNotNone(a.finish_assessment(db, second, supported()))
            self.assertTrue(a.assessment_status(db, story["id"])["eligible"])

    def test_outage_backoff_reuses_inputs_and_other_stories_progress(self):
        self.enable()
        with connect() as db:
            story, first = self.queued(db)
            other, second = self.queued(db)
            before = db.execute("SELECT * FROM newsletter_stories ORDER BY id").fetchall()
        with patch.object(a, "assess", side_effect=RuntimeError("secret-provider-body")):
            self.assertTrue(a.process_assessment())
        with connect() as db:
            failed = db.execute("SELECT * FROM newsletter_assessments WHERE id=%s", (first["id"],)).fetchone()
            delay = db.execute("SELECT extract(epoch from available_at-clock_timestamp()) AS seconds FROM newsletter_assessments WHERE id=%s",
                               (first["id"],)).fetchone()["seconds"]
            self.assertGreater(delay, 25)
            self.assertNotIn("secret", failed["error"])
            db.execute("UPDATE newsletter_jobs SET raw_content='changed'")
            self.story(db, review="approved")
        with patch.object(a, "assess", return_value=supported()):
            self.assertTrue(a.process_assessment())  # Backed-off first story cannot block second.
        with connect() as db:
            self.assertTrue(a.assessment_status(db, other["id"])["eligible"])
            self.assertIsNotNone(a.retry_assessment(db, first["id"]))
        with patch.object(a, "assess", return_value=supported()) as provider:
            self.assertTrue(a.process_assessment())
            frozen = provider.call_args.args[1]
            self.assertEqual(frozen, {k: first[k] for k in ("source", "brief", "context")})
        with connect() as db:
            self.assertEqual(db.execute("SELECT * FROM newsletter_stories WHERE id IN (%s,%s) ORDER BY id",
                                        (story["id"], other["id"])).fetchall(), before)
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_publications").fetchone()["n"], 0)

    def test_missing_key_is_recoverable_without_story_or_publication_changes(self):
        self.enable()
        with connect() as db:
            story, row = self.queued(db)
        with patch.dict(os.environ, {"TYPESAFE_API_KEY": ""}), patch("typesafe_sdk.TypeSafeClient") as client:
            self.assertTrue(a.process_assessment())
            client.assert_not_called()
        with connect() as db:
            failed = db.execute("SELECT * FROM newsletter_assessments WHERE id=%s", (row["id"],)).fetchone()
            self.assertEqual(failed["status"], "failed")
            self.assertEqual(failed["error"], "TypeSafe assessment unavailable; retry scheduled")
            self.assertFalse(a.assessment_status(db, story["id"])["eligible"])
            self.assertEqual(db.execute("SELECT * FROM newsletter_stories WHERE id=%s", (story["id"],)).fetchone(), story)
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_publications").fetchone()["n"], 0)
            self.assertIsNotNone(a.retry_assessment(db, row["id"]))

    def test_inconclusive_decision_retries_without_becoming_a_pass(self):
        self.enable()
        with connect() as db:
            story, row = self.queued(db)
        uncertain = supported()
        uncertain["fidelity"]["confidence"] = 0.699
        with patch.object(a, "assess", return_value=uncertain):
            self.assertTrue(a.process_assessment())
        with connect() as db:
            state = a.assessment_status(db, story["id"])
            self.assertEqual(state["status"], "inconclusive")
            self.assertFalse(state["eligible"])
            self.assertEqual(state["reason_code"], "uncertainty")
            self.assertEqual(state["inconclusive_attempts"], 1)
            self.assertIsNone(a.retry_assessment(db, row["id"]))
            self.assertIsNone(a.claim_assessment(db))
            db.execute("UPDATE newsletter_assessments SET available_at=now() WHERE id=%s", (row["id"],))
        with patch.object(a, "assess", return_value=supported()):
            self.assertTrue(a.process_assessment())
        with connect() as db:
            result = db.execute("SELECT * FROM newsletter_assessments WHERE id=%s", (row["id"],)).fetchone()
            self.assertEqual(result["input_hash"], row["input_hash"])
            self.assertIsNone(result["evidence_score"])
            self.assertIsNone(result["overall_score"])
            self.assertTrue(a.assessment_status(db, story["id"])["eligible"])

    def test_insufficient_source_never_calls_provider(self):
        self.enable()
        with connect() as db:
            activate_assessments(db)
            for text in ("", "ص" * a.SOURCE_BYTES):
                story = self.story(db)
                db.execute("UPDATE newsletter_jobs SET raw_content=%s WHERE id=%s", (text, story["job_id"]))
                a.freeze_assessment(db, story["id"])
        with patch.object(a, "assess", side_effect=AssertionError("must not call")) as provider:
            self.assertTrue(a.process_assessment())
            self.assertTrue(a.process_assessment())
            provider.assert_not_called()
        with connect() as db:
            for row in db.execute("SELECT * FROM newsletter_assessments"):
                self.assertEqual(row["status"], "failed")
                self.assertIsNone(row["fidelity_verdict"])
                self.assertIsNone(row["result"])
                self.assertFalse(row["eligible"])
                self.assertEqual(row["reason_code"], "saved_input_unavailable")
                self.assertEqual(row["inconclusive_attempts"], 0)
                self.assertEqual(a.evaluation_history(db, row["id"]), [])

    def test_low_confidence_both_choices_keep_validated_result_and_exact_retry(self):
        self.enable()
        for choice in ("draftable", "non_draftable"):
            with self.subTest(choice=choice):
                with connect() as db:
                    story, row = self.queued(db)
                result = a.validate_assessment(response(choice, 0.32, scores=(2,)), a.DEFAULT_MODEL)
                with patch.object(a, "assess", return_value=result):
                    self.assertTrue(a.process_assessment())
                with connect() as db:
                    state = a.assessment_status(db, story["id"])
                    self.assertEqual((state["status"], state["outcome"], state["reason_code"]),
                                     ("inconclusive", "inconclusive", "uncertainty"))
                    self.assertEqual(state["inconclusive_attempts"], 1)
                    self.assertIsNone(state["error"])
                    self.assertFalse(state["eligible"])
                    self.assertFalse(state["terminal_hold"])
                    self.assertTrue(state["retry_pending"])
                    self.assertEqual(state["result"]["fidelity"], result["fidelity"])
                    self.assertEqual(state["significance_score"], 2)
                    score = result["scores"]["significance"]
                    self.assertEqual(state["result"]["scores"]["significance"],
                                     {**score, "probabilities": {str(k): v for k, v in score["probabilities"].items()}})
                    self.assertEqual(len(state["history"]), 1)
                    self.assertEqual(state["history"][0]["result"], state["result"])
                    seconds = db.execute("""SELECT extract(epoch from available_at-completed_at) AS seconds
                        FROM newsletter_assessments WHERE id=%s""", (row["id"],)).fetchone()["seconds"]
                    self.assertAlmostEqual(float(seconds), 30, delta=0.1)
                    self.assertIsNone(a.claim_assessment(db))

    def test_two_uncertainties_provider_failure_restart_and_replay_do_not_reset_budget(self):
        self.enable()
        with connect() as db:
            story, row = self.queued(db)
        uncertain = a.validate_assessment(response(confidence=0.24), a.DEFAULT_MODEL)
        with patch.object(a, "assess", return_value=uncertain):
            self.assertTrue(a.process_assessment())
        with connect() as db:
            db.execute("UPDATE newsletter_assessments SET available_at=now() WHERE id=%s", (row["id"],))
        with patch.object(a, "assess", side_effect=RuntimeError("Bearer secret-key provider body")):
            self.assertTrue(a.process_assessment())
        with connect() as db:
            state = a.assessment_status(db, story["id"])
            self.assertEqual((state["status"], state["reason_code"], state["inconclusive_attempts"]),
                             ("failed", "provider_unavailable", 1))
            self.assertEqual(len(state["history"]), 1)
            self.assertEqual(state["result"]["fidelity"], uncertain["fidelity"])
            self.assertIsNotNone(a.retry_assessment(db, row["id"]))
        with patch.object(a, "assess", return_value=uncertain):
            self.assertTrue(a.process_assessment())
        initialize()
        with connect() as db:
            saved = a.assessment_status(db, story["id"])
            self.assertEqual((saved["attempts"], saved["inconclusive_attempts"]), (3, 2))
            self.assertTrue(saved["terminal_hold"])
            self.assertFalse(saved["retry_pending"])
            self.assertEqual([h["attempt"] for h in saved["history"]], [1, 3])
            before = db.execute("SELECT * FROM newsletter_assessments WHERE id=%s", (row["id"],)).fetchone()
            self.assertEqual(a.freeze_assessment(db, story["id"]), before)
            db.execute("UPDATE newsletter_assessments SET available_at=now() WHERE id=%s", (row["id"],))
            for _ in range(3):
                self.assertEqual(a.recover_assessments(db), [])
                self.assertIsNone(a.claim_assessment(db))
                self.assertIsNone(a.retry_assessment(db, row["id"]))
            # Even a retained service-failure state cannot reopen exhausted uncertainty.
            db.execute("UPDATE newsletter_assessments SET status='failed',reason_code='provider_unavailable' WHERE id=%s",
                       (row["id"],))
            self.assertIsNone(a.retry_assessment(db, row["id"]))
            self.assertIsNone(a.claim_assessment(db))
            self.assertEqual(a.evaluation_history(db, row["id"]), saved["history"])

    def test_duplicate_concurrent_completion_records_one_evaluation(self):
        self.enable()
        with connect() as db:
            story, row = self.queued(db)
            claim = a.claim_assessment(db)
        barrier = Barrier(2)
        uncertain = a.validate_assessment(response(confidence=0.34), a.DEFAULT_MODEL)

        def finish(_):
            barrier.wait(timeout=10)
            with connect() as db:
                return a.finish_assessment(db, claim, uncertain)

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(result is not None for result in pool.map(finish, range(2))), 1)
        with connect() as db:
            self.assertEqual(a.assessment_status(db, story["id"])["inconclusive_attempts"], 1)
            self.assertEqual(len(a.evaluation_history(db, row["id"])), 1)
            self.assertIsNone(a.finish_assessment(db, claim, supported()))
            self.assertFalse(a.assessment_status(db, story["id"])["eligible"])

    def test_expired_low_confidence_result_cannot_enter_history_or_consume_budget(self):
        self.enable()
        with connect() as db:
            story, row = self.queued(db)
            claim = a.claim_assessment(db)
            db.execute("UPDATE newsletter_assessments SET lease_until=now()-interval '1 second'")
            uncertain = a.validate_assessment(response(confidence=0.2), a.DEFAULT_MODEL)
            self.assertIsNone(a.finish_assessment(db, claim, uncertain))
            self.assertEqual(a.evaluation_history(db, row["id"]), [])
            a.recover_assessments(db)
            state = a.assessment_status(db, story["id"])
            self.assertEqual(state["reason_code"], "lease_expired")
            self.assertEqual(state["inconclusive_attempts"], 0)
            self.assertIsNone(state["result"])

    def test_stale_low_confidence_completion_preserves_budget_result_and_history(self):
        self.enable()
        for change in ("revision", "model", "rubric", "coverage", "explicit", "review",
                       "result_model", "result_rubric"):
            with self.subTest(change=change), connect() as db, patch.dict(os.environ), \
                    patch.object(a, "RUBRIC_VERSION", a.RUBRIC_VERSION), \
                    patch.object(a, "COVERAGE_VERSION", a.COVERAGE_VERSION):
                story, row = self.queued(db)
                uncertain = a.validate_assessment(response(confidence=0.24), a.DEFAULT_MODEL)
                a.finish_assessment(db, a.claim_assessment(db), uncertain)
                db.execute("UPDATE newsletter_assessments SET available_at=now() WHERE id=%s", (row["id"],))
                claim = a.claim_assessment(db)
                history = a.evaluation_history(db, row["id"])
                if change == "revision":
                    db.execute("UPDATE newsletter_stories SET revision=revision+1 WHERE id=%s", (story["id"],))
                elif change == "model":
                    os.environ["TYPESAFE_MODEL"] = "jev-1.14.0"
                elif change == "rubric":
                    a.RUBRIC_VERSION = "future-significance-rubric"
                elif change == "coverage":
                    a.COVERAGE_VERSION = "future-coverage-version"
                elif change == "explicit":
                    explicit = a.freeze_assessment(db, story["id"], request_id=uuid4())
                    newer_claim = a.claim_assessment(db)
                    self.assertEqual(newer_claim["id"], explicit["id"])
                    a.finish_assessment(db, newer_claim, supported())
                    newer = a.assessment_status(db, story["id"])
                elif change == "review":
                    db.execute("UPDATE newsletter_stories SET review_status='rejected' WHERE id=%s", (story["id"],))
                elif change == "result_model":
                    uncertain["model"] = "jev-1.14.0"
                else:
                    uncertain["rubric_version"] = "future-significance-rubric"
                self.assertIsNone(a.finish_assessment(db, claim, uncertain))
                self.assertEqual(db.execute("SELECT * FROM newsletter_assessments WHERE id=%s",
                                             (row["id"],)).fetchone(), claim)
                self.assertEqual(a.evaluation_history(db, row["id"]), history)
                if change == "explicit":
                    self.assertEqual(a.assessment_status(db, story["id"]), newer)

    def test_history_write_failure_rolls_back_completion_without_provider_failure(self):
        self.enable()
        with connect() as db:
            story, row = self.queued(db)
            db.execute("""CREATE FUNCTION reject_evaluation() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN RAISE EXCEPTION 'synthetic database failure'; END $$;
                CREATE TRIGGER reject_evaluation BEFORE INSERT ON newsletter_assessment_evaluations
                FOR EACH ROW EXECUTE FUNCTION reject_evaluation()""")
        with patch.object(a, "assess", return_value=a.validate_assessment(response(confidence=0.24), a.DEFAULT_MODEL)), \
                patch.object(a, "fail_assessment", wraps=a.fail_assessment) as fail:
            with self.assertRaisesRegex(Exception, "synthetic database failure"):
                a.process_assessment()
            fail.assert_not_called()
        with connect() as db:
            saved = db.execute("SELECT * FROM newsletter_assessments WHERE id=%s", (row["id"],)).fetchone()
            self.assertEqual(saved["status"], "processing")
            self.assertEqual(saved["inconclusive_attempts"], 0)
            self.assertIsNone(saved["result"])
            self.assertIsNone(saved["reason_code"])
            self.assertEqual(a.evaluation_history(db, row["id"]), [])
            db.execute("UPDATE newsletter_assessments SET lease_until=now()-interval '1 second' WHERE id=%s", (row["id"],))
            a.recover_assessments(db)
            self.assertEqual(a.assessment_status(db, story["id"])["reason_code"], "lease_expired")

    def test_explicit_request_supersedes_inflight_and_newer_automatic_work(self):
        self.enable()
        with connect() as db:
            story, automatic = self.queued(db)
            stale = a.claim_assessment(db)
            explicit = a.freeze_assessment(db, story["id"], request_id=uuid4())
            a.finish_assessment(db, stale, supported())
            self.assertFalse(db.execute("SELECT eligible FROM newsletter_assessments WHERE id=%s",
                                        (automatic["id"],)).fetchone()["eligible"])
            self.assertEqual(a.evaluation_history(db, automatic["id"])[0]["outcome"], "ineligible")
            self.assertEqual(a.freeze_assessment(db, story["id"])["id"], automatic["id"])
            claim = a.claim_assessment(db)
            self.assertEqual(claim["id"], explicit["id"])
            a.finish_assessment(db, claim, supported())
            self.assertEqual(a.assessment_status(db, story["id"])["id"], explicit["id"])
            self.assertTrue(a.assessment_status(db, story["id"])["eligible"])
            self.assertIsNone(a.finish_assessment(db, stale, supported()))
            other = self.story(db)
            explicit_first = a.freeze_assessment(db, other["id"], request_id=uuid4())
            automatic_later = a.freeze_assessment(db, other["id"])
            self.assertGreater(automatic_later["id"], explicit_first["id"])
            self.assertEqual(a.claim_assessment(db)["id"], explicit_first["id"])
            self.assertEqual(a.assessment_status(db, other["id"])["id"], explicit_first["id"])

    def test_validation_provider_reasons_are_distinct_and_secret_safe(self):
        self.enable()
        for error, reason in ((a.AssessmentError("secret malformed response"), "invalid_response"),
                              (RuntimeError("secret transport headers"), "provider_unavailable")):
            with self.subTest(reason=reason):
                with connect() as db:
                    story, row = self.queued(db)
                with patch.object(a, "assess", side_effect=error):
                    self.assertTrue(a.process_assessment())
                with connect() as db:
                    state = a.assessment_status(db, story["id"])
                    self.assertEqual(state["reason_code"], reason)
                    self.assertNotIn("secret", str(state))
                    self.assertEqual(state["history"], [])
                    self.assertEqual(state["inconclusive_attempts"], 0)

    def test_revision_model_rubric_and_review_invalidate_eligibility(self):
        self.enable()
        with connect() as db:
            story, row = self.queued(db)
            claim = a.claim_assessment(db)
            db.execute("UPDATE newsletter_stories SET revision=2,body='Editorial correction' WHERE id=%s", (story["id"],))
            a.finish_assessment(db, claim, supported())
            self.assertEqual(a.assessment_status(db, story["id"])["status"], "stale")
            self.assertIsNone(a.claim_assessment(db))
            a.freeze_assessment(db, story["id"])
            a.finish_assessment(db, a.claim_assessment(db), supported())
            self.assertTrue(a.assessment_status(db, story["id"])["eligible"])
            with patch.dict(os.environ, {"TYPESAFE_MODEL": "jev-1.14.0"}):
                self.assertFalse(a.assessment_status(db, story["id"])["eligible"])
                self.assertIsNone(a.claim_assessment(db))
            with patch.object(a, "RUBRIC_VERSION", "different-health-rubric"):
                self.assertFalse(a.assessment_status(db, story["id"])["eligible"])
            db.execute("UPDATE newsletter_stories SET review_status='approved' WHERE id=%s", (story["id"],))
            self.assertFalse(a.assessment_status(db, story["id"])["eligible"])

    def test_backoff_grows_and_is_capped(self):
        self.enable()
        with connect() as db:
            story, row = self.queued(db)
            for attempts, expected in ((1, 30), (2, 60), (8, 3600), (100, 3600)):
                db.execute("UPDATE newsletter_assessments SET status='pending',attempts=%s,available_at=now() WHERE id=%s",
                           (attempts - 1, row["id"]))
                claim = a.claim_assessment(db)
                a.fail_assessment(db, claim)
                seconds = db.execute("SELECT extract(epoch from available_at-clock_timestamp()) AS seconds FROM newsletter_assessments WHERE id=%s",
                                     (row["id"],)).fetchone()["seconds"]
                self.assertGreater(seconds, expected - 2)
                self.assertLessEqual(seconds, expected)

    def test_daemon_outage_does_not_hold_other_worker_paths(self):
        from newsletter import worker
        from newsletter import publication
        from newsletter.services import StoryInput
        self.enable()
        entered, release = Event(), Event()
        with connect() as db:
            assessed, frozen = self.queued(db)
            saved = db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (assessed["job_id"],)).fetchone()
            generation_job = db.execute("""INSERT INTO newsletter_jobs
                (source_id,snapshot_id,source_title,source_url,captured_at,raw_content,source_published_at)
                VALUES (%s,%s,%s,%s,%s,%s,(now() AT TIME ZONE 'Asia/Riyadh')::date) RETURNING id""",
                (saved["source_id"], str(frozen["id"]), saved["source_title"], saved["source_url"],
                 saved["captured_at"], saved["raw_content"])).fetchone()["id"]
            delivered = self.story(db, review="approved")
            db.execute("INSERT INTO newsletter_publications(story_id,integration_id) VALUES (%s,gen_random_uuid())",
                       (delivered["id"],))

        def blocked_provider(*args):
            entered.set()
            if not release.wait(timeout=10):
                raise AssertionError("test release timed out")
            raise RuntimeError("provider down")

        class StopLoop(Exception):
            pass

        def stop_loop(_):
            raise StopLoop()

        errors = []
        def run():
            try:
                a.assessment_loop(1)
            except StopLoop:
                pass
            except Exception as exc:
                errors.append(exc)

        with patch.object(a, "assess", side_effect=blocked_provider), patch.object(a.time, "sleep", side_effect=stop_loop):
            thread = Thread(target=run, daemon=True)
            thread.start()
            try:
                self.assertTrue(entered.wait(timeout=5))
                with patch.dict(os.environ, {"EPINEWS_REQUIRE_APPROVAL": "true", "RELEVANCE_FILTER_URL": "https://classifier.test",
                                             "EMBEDDING_MODEL": ""}), \
                        patch.object(worker, "check_relevance", return_value=(False, 0.95)), \
                        patch.object(worker, "llm_configured", return_value=True), \
                        patch.object(worker, "generate_story", return_value=StoryInput(
                            headline="Generated while Jev is blocked", body="Saved evidence", column_id=assessed["column_id"])):
                    self.assertTrue(worker.process_one())
                with patch.dict(os.environ, {"SOCIAL_WEBHOOK_URLS": "", "GHOST_PUBLISHING_ENABLED": "true"}), \
                        patch.object(publication, "configuration_error", return_value=None), \
                        patch.object(publication, "request", side_effect=publication.GhostError("Ghost fixture unavailable")) as ghost:
                    self.assertTrue(publication.process_publication())
                    ghost.assert_called_once()
                self.assertTrue(thread.is_alive())
                with connect() as db:
                    generated = db.execute("SELECT * FROM newsletter_stories WHERE job_id=%s", (generation_job,)).fetchone()
                    self.assertEqual(generated["review_status"], "pending")
                    self.assertEqual(db.execute("SELECT status FROM newsletter_jobs WHERE id=%s", (generation_job,)).fetchone()["status"], "complete")
                    self.assertEqual(db.execute("SELECT status FROM newsletter_publications WHERE story_id=%s", (delivered["id"],)).fetchone()["status"], "failed")
                    self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_publications").fetchone()["n"], 1)
                    self.assertEqual(db.execute("SELECT status FROM newsletter_assessments WHERE id=%s", (frozen["id"],)).fetchone()["status"], "processing")
            finally:
                release.set()
                thread.join(timeout=10)
            self.assertFalse(thread.is_alive())
            self.assertEqual(errors, [])

    def test_main_wires_separate_daemon_loops(self):
        from newsletter import worker
        class StopMain(Exception):
            pass
        with patch.object(worker, "Thread") as threads, patch.object(worker, "sync_sources"), \
                patch.object(worker, "process_one", return_value=False), \
                patch.object(worker, "scheduled_digest"), \
                patch.object(worker.time, "sleep", side_effect=StopMain):
            with self.assertRaises(StopMain):
                worker.main()
        targets = [worker.publication_loop, a.assessment_loop, worker.source_assessment_loop,
                   worker.fast_track_loop, worker.buffer_loop]
        business_threads = [c for c in threads.call_args_list if c.kwargs["target"] in targets]
        self.assertEqual([c.kwargs["target"] for c in business_threads], targets)
        supervisors = [c for c in threads.call_args_list
                       if c.kwargs["target"] is worker.supervise_worker_thread]
        self.assertEqual([c.kwargs["args"] for c in supervisors],
                         [(threads.return_value,)] * 4 + [(worker.current_thread(),)])
        self.assertTrue(all(c.kwargs["daemon"] for c in threads.call_args_list))
        interval = float(os.getenv("POLL_INTERVAL_SECONDS", "30"))
        self.assertEqual([c.kwargs["args"] for c in business_threads],
                         [(interval,), (interval,), (interval,), (min(interval, 2),), (interval,)])
