"""Source-policy worker regressions: synthetic providers, isolated smoke PostgreSQL schemas."""

import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event
from time import monotonic
from unittest.mock import patch
from uuid import uuid4

import httpx2
from fastapi.testclient import TestClient

from newsletter import assessment, source_assessment as a, worker
from newsletter.app import app
from newsletter.db import connect, initialize, preparation_failures, record_event
from newsletter.digest import local_today
from newsletter.services import ServiceError, StoryInput
import test_source_assessment as core


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required")
class SourceWorkerTests(unittest.TestCase):
    drop_schema = core.SourceQueueTests.drop_schema
    job = core.SourceQueueTests.job

    def setUp(self):
        core.SourceQueueTests.setUp(self)
        env = patch.dict(os.environ, {"EPINEWS_GHOST_ONLY": "true", "EPINEWS_REQUIRE_APPROVAL": "true",
            "SOURCE_MAX_AGE_DAYS": "7"})
        env.start()
        self.addCleanup(env.stop)
        self.model = self.start_patch("newsletter.worker.llm_configured", return_value=True)
        self.screen = self.start_patch("newsletter.worker.screen", side_effect=AssertionError("classifier called"))
        self.generate = self.start_patch("newsletter.worker.generate_story", side_effect=self.brief)

    def start_patch(self, name, **kwargs):
        mock = patch(name, **kwargs)
        value = mock.start()
        self.addCleanup(mock.stop)
        return value

    def brief(self, job, columns):
        return StoryInput(headline="خبر", body="الفقرة الأولى.\n\nالفقرة الثانية.", column_id=columns[0]["id"])

    def new_job(self, db, *, article=False):
        a.activate(db)
        job = self.job(db)
        db.execute("UPDATE newsletter_jobs SET source_published_at=%s WHERE id=%s", (local_today(), job["id"]))
        if article:
            db.execute("""UPDATE newsletter_jobs SET article_url=source_url,article_captured_at=NULL,
                captured_at=NULL WHERE id=%s""", (job["id"],))
        return db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (job["id"],)).fetchone()

    def ready_job(self, db, **kwargs):
        job = self.new_job(db)
        row = a.ensure_assessment(db, job)
        a.finish_assessment(db, a.claim_assessment(db), core.result(**kwargs))
        return job, row

    def expedite(self, db, job):
        db.execute("UPDATE newsletter_jobs SET available_at=clock_timestamp() WHERE id=%s", (job["id"],))

    def saved(self, db, job):
        return db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (job["id"],)).fetchone()

    def test_initialize_does_not_activate_and_cutover_holds_legacy_inventory(self):
        with connect() as db:
            old = self.job(db)
            self.assertIsNone(db.execute("SELECT source_assessment_activated_at FROM newsletter_state").fetchone()["source_assessment_activated_at"])
            a.activate(db)
        self.assertFalse(worker.process_one(old["id"]))
        initialize()
        with connect() as db:
            self.assertEqual((self.saved(db, old)["status"], self.saved(db, old)["attempts"]), ("pending", 0))
        self.generate.assert_not_called()

    def test_worker_activates_after_initialize_before_starting_threads(self):
        order = []
        real_activate = a.activate
        def activated(db):
            order.append("activate")
            return real_activate(db)
        def initialized():
            order.append("initialize")
        def thread(**kwargs):
            order.append(kwargs["target"])
            from unittest.mock import Mock
            return Mock()
        with patch("newsletter.worker.initialize", side_effect=initialized), \
                patch("newsletter.worker.source_assessment.activate", side_effect=activated), \
                patch("newsletter.worker.Thread", side_effect=thread), \
                patch("newsletter.worker.sync_sources", side_effect=RuntimeError("stop main")):
            with self.assertRaisesRegex(RuntimeError, "stop main"):
                worker.main()
        self.assertEqual(order[:2], ["initialize", "activate"])
        self.assertIn(worker.source_assessment_loop, order[2:])
        with connect() as db:
            self.assertIsNotNone(db.execute("SELECT source_assessment_activated_at FROM newsletter_state").fetchone()["source_assessment_activated_at"])

    def test_precutover_overbudget_pending_inventory_is_not_automatically_retired(self):
        with connect() as db:
            job = self.job(db)
            db.execute("UPDATE newsletter_jobs SET attempts=2 WHERE id=%s", (job["id"],))
            a.activate(db)
            worker.recover_claims(db)
            self.assertEqual(self.saved(db, job)["status"], "pending")

    def test_legacy_claim_already_recorded_before_cutover_finishes_original_path(self):
        with connect() as db:
            job = self.job(db)
            db.execute("UPDATE newsletter_jobs SET source_published_at=%s WHERE id=%s", (local_today(), job["id"]))
        def legacy_screen(db, job, token):
            a.activate(db)
            return False
        self.screen.side_effect = legacy_screen
        self.assertTrue(worker.process_one(job["id"]))
        with connect() as db:
            self.assertEqual((self.saved(db, job)["status"], self.saved(db, job)["attempts"]), ("complete", 1))
            self.assertIsNone(self.saved(db, job)["assessment_policy"])
        self.screen.assert_called_once()

    def test_capture_is_saved_before_freeze_and_no_generation_attempt_is_spent(self):
        with connect() as db:
            job = self.new_job(db, article=True)
        page = {"text": "Captured original source", "url": "https://example.org/final", "title": "Actual title",
                "source_published_at": local_today(), "source_image": b"photo", "source_image_mime": "image/png"}
        with patch("newsletter.worker.render_page", return_value=page):
            self.assertTrue(worker.process_one(job["id"]))
        with connect() as db:
            saved = self.saved(db, job)
            row = db.execute("SELECT * FROM newsletter_source_assessments WHERE job_id=%s", (job["id"],)).fetchone()
            self.assertEqual(row["source"]["text"], page["text"])
            self.assertIsNotNone(saved["article_captured_at"])
            self.assertEqual(bytes(saved["source_image"]), b"photo")
            self.assertEqual((saved["status"], saved["attempts"]), ("pending", 0))
        self.assertFalse(worker.process_one(job["id"]))
        self.generate.assert_not_called()

    def test_missing_publication_date_is_not_fabricated(self):
        with connect() as db:
            job = self.new_job(db, article=True)
        page = {"text": "Source", "url": job["source_url"], "title": "Title", "source_published_at": None}
        with patch("newsletter.worker.render_page", return_value=page):
            worker.process_one(job["id"])
        with connect() as db:
            self.assertIsNone(self.saved(db, job)["source_published_at"])
            self.assertEqual(self.saved(db, job)["attempts"], 0)
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_source_assessments").fetchone()["n"], 0)

    def test_capture_failures_retire_after_one_retry_without_spending_generation(self):
        with connect() as db:
            job = self.new_job(db, article=True)
        with patch("newsletter.worker.render_page", side_effect=ServiceError("Capture unavailable")) as render:
            for expected in ("failed", "retired"):
                self.assertTrue(worker.process_one(job["id"]))
                with connect() as db:
                    saved = self.saved(db, job)
                    self.assertEqual((saved["status"], saved["attempts"]), (expected, 0))
                    self.assertEqual(saved["error"], "Capture unavailable")
                    delay = db.execute("SELECT extract(epoch FROM available_at-clock_timestamp()) AS delay FROM newsletter_jobs WHERE id=%s", (job["id"],)).fetchone()["delay"]
                    if expected == "failed":
                        self.assertTrue(25 < delay <= 30)
                    self.expedite(db, job)
            self.assertFalse(worker.process_one(job["id"]))
            self.assertEqual(render.call_count, 2)
        initialize()
        with connect() as db:
            self.assertEqual((self.saved(db, job)["status"], self.saved(db, job)["attempts"]), ("retired", 0))
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_events WHERE job_id=%s AND event='generation_retired'", (job["id"],)).fetchone()["n"], 1)
        self.generate.assert_not_called()

    def test_missing_and_future_dates_retire_without_refetch_or_fabrication(self):
        for published in (None, local_today() + timedelta(days=1)):
            with self.subTest(published=published), connect() as db:
                job = self.new_job(db, article=True)
                page = {"text": "Saved source", "url": job["source_url"], "title": "Title",
                        "source_published_at": published}
                with patch("newsletter.worker.render_page", return_value=page) as render:
                    for status in ("failed", "retired"):
                        self.assertTrue(worker.process_one(job["id"]))
                        saved = self.saved(db, job)
                        self.assertEqual((saved["status"], saved["attempts"]), (status, 0))
                        self.assertEqual(saved["source_published_at"], published)
                        self.assertEqual(saved["raw_content"], page["text"])
                        self.assertIsNotNone(saved["article_captured_at"])
                        self.expedite(db, job)
                    self.assertFalse(worker.process_one(job["id"]))
                    render.assert_called_once()
                self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_source_assessments WHERE job_id=%s", (job["id"],)).fetchone()["n"], 0)
        self.generate.assert_not_called()

    def test_historical_failures_retire_before_fetch_and_cannot_be_operator_retried(self):
        api = TestClient(app)
        for status in ("pending", "failed"):
            with self.subTest(status=status), connect() as db:
                job = self.new_job(db, article=True)
                db.execute("UPDATE newsletter_jobs SET status=%s,error='Capture unavailable' WHERE id=%s", (status, job["id"]))
                for _ in range(3):
                    record_event(db, job["id"], "generation_failed", attempt=0, detail="generation_error")
                original = self.saved(db, job)
                self.assertEqual(api.post(f"/api/jobs/{job['id']}/retry").status_code, 409)
                with patch("newsletter.worker.render_page", side_effect=AssertionError("extra fetch")):
                    self.assertTrue(worker.process_one(job["id"]))
                    self.assertFalse(worker.process_one(job["id"]))
                saved = self.saved(db, job)
                self.assertEqual(saved, {**original, "status": "retired"})
                self.assertEqual(preparation_failures(db, job["id"]), 3)
                self.assertEqual(api.post(f"/api/jobs/{job['id']}/retry").status_code, 409)
                self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_events WHERE job_id=%s AND event='generation_retired'", (job["id"],)).fetchone()["n"], 1)
        self.generate.assert_not_called()

    def test_successful_preparation_does_not_spend_generation_retry_budget(self):
        with connect() as db:
            job = self.new_job(db, article=True)
        page = {"text": "Saved source", "url": job["source_url"], "title": "Title",
                "source_published_at": local_today()}
        with patch("newsletter.worker.render_page", side_effect=[ServiceError("Temporary capture failure"), page]):
            self.assertTrue(worker.process_one(job["id"]))
            with connect() as db:
                self.expedite(db, job)
            self.assertTrue(worker.process_one(job["id"]))
        with connect() as db:
            a.finish_assessment(db, a.claim_assessment(db), core.result())
        self.generate.side_effect = ServiceError("Generation unavailable")
        for attempt, status in ((1, "failed"), (2, "retired")):
            with connect() as db:
                self.expedite(db, job)
            self.assertTrue(worker.process_one(job["id"]))
            with connect() as db:
                saved = self.saved(db, job)
                self.assertEqual((saved["attempts"], saved["status"]), (attempt, status))
                self.assertEqual(preparation_failures(db, job["id"]), 1)
        self.assertEqual(self.generate.call_count, 2)

    def test_invalid_assessment_configuration_waits_without_spending_preparation_budget(self):
        with connect() as db:
            job = self.new_job(db)
        with patch("newsletter.source_assessment.configured_model", return_value=None):
            for _ in range(4):
                self.assertTrue(worker.process_one(job["id"]))
                with connect() as db:
                    self.assertEqual((self.saved(db, job)["status"], self.saved(db, job)["attempts"]), ("pending", 0))
                    self.assertEqual(preparation_failures(db, job["id"]), 0)
                    self.expedite(db, job)
        self.assertTrue(worker.process_one(job["id"]))
        with connect() as db:
            self.assertIsNotNone(a.status(db, job["id"])["id"])
        self.generate.assert_not_called()

    def test_assessment_failures_and_terminal_uncertainty_do_not_spend_generation(self):
        for failure in (True, False):
            with self.subTest(technical=failure), connect() as db:
                job = self.new_job(db)
                row = a.ensure_assessment(db, job)
                for _ in range(2):
                    db.execute("UPDATE newsletter_source_assessments SET available_at=clock_timestamp() WHERE id=%s", (row["id"],))
                    claimed = a.claim_assessment(db)
                    if failure:
                        a.fail_assessment(db, claimed, "missing_confidence")
                    else:
                        a.finish_assessment(db, claimed, core.result(confidence=.4))
                self.assertTrue(worker.process_one(job["id"]))
                self.assertFalse(worker.process_one(job["id"]))
                self.assertEqual(self.saved(db, job)["attempts"], 0)
                self.assertEqual(a.status(db, job["id"])["terminal_hold"], not failure)
        self.generate.assert_not_called()

    def test_qualified_source_generates_atomic_story_and_draft_intent(self):
        with connect() as db:
            db.execute("UPDATE newsletter_state SET publication_activated_at=clock_timestamp()")
            job, row = self.ready_job(db)
        self.assertTrue(worker.process_one(job["id"]))
        self.assertFalse(worker.process_one(job["id"]))
        with connect() as db:
            self.assertEqual((self.saved(db, job)["status"], self.saved(db, job)["attempts"]), ("complete", 1))
            story = db.execute("SELECT * FROM newsletter_stories WHERE job_id=%s", (job["id"],)).fetchone()
            self.assertEqual(story["review_status"], "pending")
            self.assertEqual(db.execute("SELECT ghost_status FROM newsletter_publications WHERE story_id=%s", (story["id"],)).fetchone()["ghost_status"], "draft")
            self.assertEqual(a.status(db, job["id"])["id"], row["id"])
            self.assertEqual(assessment.enqueue_new_assessments(db), 0)
            self.assertIsNone(assessment.freeze_assessment(db, story["id"]))
        self.generate.assert_called_once()
        self.screen.assert_not_called()

    def test_separate_assessment_processor_resumes_saved_job_after_reinitialize(self):
        with connect() as db:
            job = self.new_job(db)
        worker.process_one(job["id"])
        self.generate.assert_not_called()
        real_assess = a.assess
        transport = httpx2.MockTransport(lambda request: httpx2.Response(200, json=core.payload()))
        with patch("newsletter.source_assessment.assess", side_effect=lambda row: real_assess(row, transport=transport)):
            self.assertTrue(a.process_assessment())
            self.assertFalse(a.process_assessment())
        initialize()
        with connect() as db:
            self.assertTrue(a.status(db, job["id"])["eligible"])
            self.assertEqual(self.saved(db, job)["attempts"], 0)
            self.expedite(db, job)
        self.assertTrue(worker.process_one(job["id"]))
        self.generate.assert_called_once()

    def test_excluded_and_downranked_sources_do_not_generate(self):
        for kwargs in ({"health": "not_public_health", "confidence": .9}, {"preference": "downrank"}):
            with connect() as db, patch("newsletter.source_assessment.preference_context", return_value=core.preferences(True)):
                job, _ = self.ready_job(db, **kwargs)
            self.assertTrue(worker.process_one(job["id"]))
            self.assertFalse(worker.process_one(job["id"]))
            with connect() as db:
                self.assertEqual(self.saved(db, job)["attempts"], 0)
        self.generate.assert_not_called()

    def test_disabled_gate_blocks_cached_pass_at_each_generation_authorization(self):
        for stage in ("initial", "pre_llm", "completion"):
            with self.subTest(stage=stage), connect() as db:
                job, row = self.ready_job(db)
                db.execute("UPDATE newsletter_state SET publication_activated_at=clock_timestamp()")
                self.generate.reset_mock()
                checks = {"initial": [False], "pre_llm": [True, False], "completion": [True, True, False]}[stage]
                with patch("newsletter.worker.source_assessment.enabled", side_effect=checks) as enabled:
                    self.assertTrue(worker.process_one(job["id"]))
                saved = self.saved(db, job)
                self.assertEqual((saved["status"], saved["attempts"]), ("pending", int(stage == "completion")))
                self.assertEqual(self.generate.call_count, int(stage == "completion"))
                self.assertEqual(enabled.call_count, len(checks))
                self.assertEqual(a.status(db, job["id"])["id"], row["id"])
                self.assertTrue(a.status(db, job["id"])["eligible"])
                self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_stories WHERE job_id=%s", (job["id"],)).fetchone()["n"], 0)
                self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_publications").fetchone()["n"], 0)

    def test_cached_pass_requires_current_enabled_configuration_and_resumes_when_enabled(self):
        with connect() as db:
            job, row = self.ready_job(db)
        with patch.dict(os.environ, {"ASSESSMENT_ENABLED": "false"}):
            self.assertTrue(worker.process_one(job["id"]))
        self.generate.assert_not_called()
        with connect() as db:
            self.assertEqual(self.saved(db, job)["attempts"], 0)
            self.expedite(db, job)
        self.assertTrue(worker.process_one(job["id"]))
        with connect() as db:
            story = db.execute("SELECT source_assessment_id FROM newsletter_stories WHERE job_id=%s", (job["id"],)).fetchone()
            self.assertEqual(story["source_assessment_id"], row["id"])
            self.assertEqual(self.saved(db, job)["attempts"], 1)

    def test_generation_retries_reuse_assessment_and_retire_after_two_llm_attempts(self):
        with connect() as db:
            job, row = self.ready_job(db)
        self.generate.side_effect = ServiceError("Generation unavailable")
        for expected in (1, 2):
            worker.process_one(job["id"])
            with connect() as db:
                saved = self.saved(db, job)
                self.assertEqual(saved["attempts"], expected)
                self.assertEqual(saved["status"], "failed" if expected == 1 else "retired")
                self.assertEqual(a.status(db, job["id"])["id"], row["id"])
                self.assertEqual(a.status(db, job["id"])["attempts"], 1)
                self.expedite(db, job)
        self.assertFalse(worker.process_one(job["id"]))
        self.assertEqual(self.generate.call_count, 2)

    def test_new_explicit_identity_during_generation_cannot_authorize_old_output(self):
        with connect() as db:
            job, original = self.ready_job(db)
        def reassess(job, columns):
            with connect() as db:
                a.reassess(db, job["id"], uuid4())
                a.finish_assessment(db, a.claim_assessment(db), core.result())
            return self.brief(job, columns)
        self.generate.side_effect = reassess
        worker.process_one(job["id"])
        with connect() as db:
            self.assertNotEqual(a.status(db, job["id"])["id"], original["id"])
            self.assertTrue(a.status(db, job["id"])["eligible"])
            self.assertEqual(self.saved(db, job)["attempts"], 1)
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_stories").fetchone()["n"], 0)
            self.expedite(db, job)
        worker.process_one(job["id"])
        with connect() as db:
            self.assertEqual((self.saved(db, job)["status"], self.saved(db, job)["attempts"]), ("retired", 2))
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_stories").fetchone()["n"], 0)
        self.assertFalse(worker.process_one(job["id"]))

    def test_source_or_assessment_change_before_llm_spends_no_attempt(self):
        real_status = a.status
        for change in ("source", "assessment"):
            with self.subTest(change=change), connect() as db:
                job, _ = self.ready_job(db)
                changed = False
                def status(db, job_id, lock=False):
                    nonlocal changed
                    decision = real_status(db, job_id, lock)
                    if not changed:
                        changed = True
                        if change == "source":
                            db.execute("UPDATE newsletter_sources SET enabled=false WHERE id=%s", (job["source_id"],))
                        else:
                            a.reassess(db, job_id, uuid4())
                    return decision
                with patch("newsletter.worker.source_assessment.status", side_effect=status):
                    worker.process_one(job["id"])
                self.assertEqual((self.saved(db, job)["status"], self.saved(db, job)["attempts"]), ("pending", 0))
        self.generate.assert_not_called()

    def test_source_disabled_during_generation_does_not_save_story(self):
        with connect() as db:
            job, _ = self.ready_job(db)
        def disable(job, columns):
            with connect() as db:
                db.execute("UPDATE newsletter_sources SET enabled=false WHERE id=%s", (job["source_id"],))
            return self.brief(job, columns)
        self.generate.side_effect = disable
        worker.process_one(job["id"])
        with connect() as db:
            self.assertEqual((self.saved(db, job)["status"], self.saved(db, job)["attempts"]), ("pending", 1))
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_stories").fetchone()["n"], 0)

    def test_freshness_rechecked_after_generation(self):
        with connect() as db:
            job, _ = self.ready_job(db)
        calls = 0
        from newsletter.services import require_fresh_source
        def freshness(published):
            nonlocal calls
            calls += 1
            require_fresh_source(local_today()-timedelta(days=8) if calls == 3 else published)
        with patch("newsletter.worker.require_fresh_source", side_effect=freshness):
            worker.process_one(job["id"])
        with connect() as db:
            self.assertEqual(self.saved(db, job)["status"], "skipped")
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_stories").fetchone()["n"], 0)
        self.assertEqual(calls, 3)

    def test_capture_and_assessment_continue_without_arabic_model(self):
        self.model.return_value = False
        with connect() as db:
            job = self.new_job(db)
        worker.process_one(job["id"])
        with connect() as db:
            self.assertEqual(a.status(db, job["id"])["status"], "pending")
            self.assertEqual(self.saved(db, job)["attempts"], 0)
        self.generate.assert_not_called()

    def test_expired_source_capture_claims_retire_once_without_spending_generation(self):
        with connect() as db:
            job = self.new_job(db)
            for status in ("failed", "retired"):
                db.execute("""UPDATE newsletter_jobs SET status='processing',claim_token=%s,
                    lease_until=clock_timestamp()-interval '1 second' WHERE id=%s""", (uuid4(), job["id"]))
                before = self.saved(db, job)
                self.assertEqual(TestClient(app).post(f"/api/jobs/{job['id']}/retry").status_code, 409)
                self.assertEqual(self.saved(db, job), before)
                worker.recover_claims(db)
                self.assertEqual((self.saved(db, job)["status"], self.saved(db, job)["attempts"]), (status, 0))
                worker.recover_claims(db)
            events = db.execute("SELECT event FROM newsletter_events WHERE job_id=%s ORDER BY id", (job["id"],)).fetchall()
            self.assertEqual([row["event"] for row in events], ["generation_failed", "generation_retired"])

    def test_late_capture_outcomes_cannot_spend_budget_or_overwrite_recovered_claim(self):
        for fails in (False, True):
            with self.subTest(fails=fails), connect() as db:
                job = self.new_job(db, article=True)
                def late_capture(*args):
                    db.execute("UPDATE newsletter_jobs SET lease_until=clock_timestamp()-interval '1 second' WHERE id=%s", (job["id"],))
                    worker.recover_claims(db)
                    if fails:
                        raise ServiceError("Late failure")
                    return {"text": "Late source", "url": job["source_url"], "title": "Title",
                            "source_published_at": local_today()}
                with patch("newsletter.worker.render_page", side_effect=late_capture):
                    self.assertTrue(worker.process_one(job["id"]))
                saved = self.saved(db, job)
                self.assertEqual((saved["status"], saved["attempts"]), ("failed", 0))
                self.assertEqual(saved["error"], "Worker lease expired")
                self.assertIsNone(saved["article_captured_at"])
                self.assertEqual(saved["raw_content"], job["raw_content"])
                self.assertEqual(preparation_failures(db, job["id"]), 1)
        self.generate.assert_not_called()

    def test_expired_generation_claim_keeps_its_independent_generation_budget(self):
        with connect() as db:
            job, _ = self.ready_job(db)
            record_event(db, job["id"], "llm_started", attempt=1)
            db.execute("""UPDATE newsletter_jobs SET status='processing',attempts=1,claim_token=%s,
                lease_until=clock_timestamp()-interval '1 second' WHERE id=%s""", (uuid4(), job["id"]))
            worker.recover_claims(db)
            self.assertEqual((self.saved(db, job)["status"], self.saved(db, job)["attempts"]), ("pending", 1))
            self.assertEqual(preparation_failures(db, job["id"]), 0)

    def test_preparation_lease_expiring_during_settlement_cannot_record_failure(self):
        with connect() as db:
            job = self.new_job(db)
            token = uuid4()
            db.execute("""UPDATE newsletter_jobs SET status='processing',claim_token=%s,
                lease_until=clock_timestamp()+interval '5 minutes' WHERE id=%s""", (token, job["id"]))
            def expire(db, job_id):
                db.execute("UPDATE newsletter_jobs SET lease_until=clock_timestamp()-interval '1 second' WHERE id=%s", (job_id,))
                return 0
            with db.transaction(), patch("newsletter.worker.preparation_failures", side_effect=expire):
                worker.fail_preparation(db, job, token, "Late failure")
            self.assertEqual(self.saved(db, job)["status"], "processing")
            self.assertEqual(preparation_failures(db, job["id"]), 0)
            worker.recover_claims(db)
            self.assertEqual(self.saved(db, job)["error"], "Worker lease expired")
            self.assertEqual(preparation_failures(db, job["id"]), 1)

    def test_claim_lease_starts_after_advisory_wait_and_previous_llm_event(self):
        with connect() as db:
            job = self.new_job(db, article=True)
            db.execute("UPDATE newsletter_jobs SET attempts=1 WHERE id=%s", (job["id"],))
        connected = Event()
        pids = []
        def worker_connection():
            db = connect()
            pids.append(db.info.backend_pid)
            connected.set()
            return db
        def capture(*args):
            with connect() as db:
                after_previous = db.execute("""SELECT lease_until > (SELECT max(created_at)
                    FROM newsletter_events WHERE job_id=%s AND event='llm_started') + interval '5 minutes'
                    AS after_previous FROM newsletter_jobs WHERE id=%s""", (job["id"], job["id"])).fetchone()["after_previous"]
                self.assertTrue(after_previous)
            raise ServiceError("Capture unavailable")
        with ThreadPoolExecutor(max_workers=1) as pool, connect() as blocker, connect() as observer, \
                patch("newsletter.worker.connect", side_effect=worker_connection), \
                patch("newsletter.worker.render_page", side_effect=capture):
            with blocker.transaction():
                blocker.execute("SELECT pg_advisory_xact_lock(710301)")
                pending = pool.submit(worker.process_one, job["id"])
                self.assertTrue(connected.wait(5))
                deadline = monotonic() + 5
                while blocker.info.backend_pid not in observer.execute("SELECT pg_blocking_pids(%s) AS pids", (pids[0],)).fetchone()["pids"]:
                    if monotonic() > deadline:
                        self.fail("Worker did not wait for the claim lock")
                    Event().wait(.01)
                record_event(observer, job["id"], "llm_started", attempt=1)
            self.assertTrue(pending.result(timeout=5))

    def test_old_automatic_queue_stops_but_explicit_historical_request_can_run(self):
        with connect() as db:
            job = self.job(db)
            story = db.execute("""INSERT INTO newsletter_stories(job_id,column_id,headline,body,review_status)
                SELECT %s,id,'Headline','Body','pending' FROM newsletter_columns LIMIT 1 RETURNING id""", (job["id"],)).fetchone()
            self.assertEqual(assessment.enqueue_new_assessments(db), 1)
            a.activate(db)
            self.assertEqual(assessment.enqueue_new_assessments(db), 0)
            self.assertIsNone(assessment.claim_assessment(db))
            manual = assessment.freeze_assessment(db, story["id"], request_id=uuid4())
            self.assertIsNotNone(manual)
            self.assertEqual(assessment.claim_assessment(db)["id"], manual["id"])


if __name__ == "__main__":
    unittest.main()
