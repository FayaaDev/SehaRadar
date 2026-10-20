"""Prospective Telegram acquisition: real PostgreSQL claims and recovery transactions."""
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Event
from unittest.mock import patch
from uuid import uuid4

import psycopg

import test_fast_track as fast_track_checks
from newsletter.db import ACQUISITION_POLICY, connect, initialize, record_event
from newsletter.services import ServiceError, StoryInput
from newsletter.worker import process_one, recover_claims


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required")
class AcquisitionTests(unittest.TestCase):
    setUp = fast_track_checks.FastTrackTests.setUp
    drop_schema = fast_track_checks.FastTrackTests.drop_schema
    submit = fast_track_checks.FastTrackTests.submit
    path = fast_track_checks.FastTrackTests.path
    payload = fast_track_checks.FastTrackTests.payload
    page = {"text": "Saved public source evidence " * 30, "url": "https://source.test/final",
            "title": "Actual source", "source_published_at": None, "acquisition_method": "http"}

    def row(self, item):
        with connect() as db:
            return db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (item["job_id"],)).fetchone()

    def due(self, item):
        with connect() as db:
            db.execute("UPDATE newsletter_jobs SET available_at=now() WHERE id=%s", (item["job_id"],))

    def acquisition_failure(self, item, code="timeout", retryable=True):
        error = ServiceError("Private upstream details must not escape")
        error.failure_code, error.retryable = code, retryable
        with patch("newsletter.worker.render_page", side_effect=error), \
                patch("newsletter.worker.generate_story", side_effect=AssertionError("generation during acquisition")):
            self.assertTrue(process_one(item["job_id"], fast_track_only=True))

    def status(self, version=1):
        params = {key: self.payload[key] for key in ("bot_id", "telegram_chat_id", "message_id")}
        if version is not None:
            params["acquisition_version"] = version
        response = self.api.get(self.path, params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["items"][0]

    def recovery(self, item, request_id=None, token="operator-secret"):
        return self.api.post(f"/api/jobs/{item['job_id']}/acquisition/retry",
                             json={"request_id": str(request_id or uuid4())},
                             headers={"Authorization": "Bearer " + token})

    def exhaust(self, item):
        for _ in range(3):
            self.due(item)
            self.acquisition_failure(item)
        self.assertEqual(self.row(item)["status"], "retired")

    def test_three_cycles_backoff_no_generation_and_negotiated_status(self):
        item = self.submit()
        self.assertEqual(self.row(item)["acquisition_policy"], ACQUISITION_POLICY)
        original_keys = set(item)
        self.assertEqual(self.status()["phase"], "acquisition")
        negotiated = self.api.post(self.path + "?acquisition_version=1", json=self.payload)
        self.assertEqual(negotiated.status_code, 200, negotiated.text)
        self.assertEqual(set(negotiated.json()), original_keys | {
            "phase", "failure_code", "retry_at", "acquisition_attempts"})
        self.assertEqual(self.api.post(self.path + "?acquisition_version=2", json=self.payload).status_code, 422)
        for attempt, delay in ((1, 30), (2, 120), (3, 0)):
            self.due(item)
            before = datetime.now(timezone.utc)
            self.acquisition_failure(item)
            row = self.row(item)
            self.assertEqual((row["attempts"], row["acquisition_attempts"], row["acquisition_cycle_attempts"]),
                             (0, attempt, attempt))
            self.assertGreaterEqual((row["available_at"] - before).total_seconds(), delay - 1)
            self.assertLess((row["available_at"] - before).total_seconds(), delay + 10)
            state = self.status()
            self.assertEqual(state["phase"], "acquisition_retry" if attempt < 3 else "acquisition_failed")
            self.assertEqual(state["failure_code"], "timeout")
            self.assertEqual(state["retry_at"] is None, attempt == 3)
            self.assertNotIn("Private upstream", state["error"])
            self.assertEqual(set(self.status(None)), original_keys)
            self.assertFalse(process_one(item["job_id"], fast_track_only=True))
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_events WHERE event='llm_started'").fetchone()["n"], 0)
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_stories").fetchone()["n"], 0)

    def test_terminal_restrictions_and_unknown_failure_code_are_safe(self):
        for code in ("access_restricted", "unsupported", "not-an-allowlisted-code"):
            item = self.submit(url=f"https://source.test/{code}")
            self.acquisition_failure(item, code, code != "not-an-allowlisted-code")
            row = self.row(item)
            self.assertEqual((row["status"], row["attempts"], row["acquisition_attempts"]), ("retired", 0, 1))
            self.assertEqual(row["acquisition_failure_code"], code if code != "not-an-allowlisted-code" else "network")

    def test_success_capture_reused_for_exactly_two_generation_attempts(self):
        item = self.submit()
        self.acquisition_failure(item, "browser_session")
        self.due(item)
        def generation(job, columns):
            row = self.row(item)
            self.assertEqual(row["raw_content"], self.page["text"])
            self.assertIsNotNone(row["article_captured_at"])
            self.assertEqual((row["attempts"], row["acquisition_phase"], row["acquisition_method"]),
                             (1, "generation", "http"))
            self.assertIsNone(row["acquisition_failure_code"])
            self.assertEqual(self.status()["phase"], "generation")
            raise ServiceError("Model unavailable")
        with patch("newsletter.worker.render_page", return_value=self.page) as render, \
                patch("newsletter.worker.generate_story", side_effect=generation):
            self.assertTrue(process_one(item["job_id"], fast_track_only=True))
            render.assert_called_once()
        self.due(item)
        with patch("newsletter.worker.render_page", side_effect=AssertionError("saved capture fetched again")), \
                patch("newsletter.worker.generate_story", side_effect=ServiceError("Model unavailable")):
            self.assertTrue(process_one(item["job_id"], fast_track_only=True))
        row = self.row(item)
        self.assertEqual((row["status"], row["attempts"], row["acquisition_attempts"]), ("retired", 2, 2))
        self.assertEqual(self.status()["phase"], "generation")
        self.assertFalse(process_one(item["job_id"], fast_track_only=True))
        self.assertEqual(self.recovery(item).status_code, 409)

    def test_generation_completion_preserves_publication_identity_and_phase(self):
        item = self.submit()
        def generation(job, columns):
            return StoryInput(headline="خبر", body="الأولى.\n\nالثانية.", column_id=columns[0]["id"])
        with patch("newsletter.worker.render_page", return_value=self.page), \
                patch("newsletter.worker.generate_story", side_effect=generation):
            self.assertTrue(process_one(item["job_id"], fast_track_only=True))
        self.assertEqual(self.status()["phase"], "publishing")
        with connect() as db:
            story = db.execute("SELECT id FROM newsletter_stories WHERE job_id=%s", (item["job_id"],)).fetchone()
            publication = db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s", (story["id"],)).fetchone()
            self.assertEqual(publication["ghost_status"], "published")
            db.execute("UPDATE newsletter_publications SET mutation_pending=true WHERE story_id=%s", (story["id"],))
        state = self.status()
        self.assertEqual((state["status"], state["phase"]), ("uncertain", "publishing"))
        self.assertEqual(self.recovery(item).status_code, 409)
        with connect() as db:
            db.execute("""UPDATE newsletter_publications SET delivered_at=now(),status='published',
                publication_url='https://public.test/article/',mutation_pending=false WHERE story_id=%s""", (story["id"],))
            before = db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s", (story["id"],)).fetchone()
        state = self.status()
        self.assertEqual((state["status"], state["phase"], state["failure_code"], state["retry_at"]),
                         ("published", "published", None, None))
        self.assertEqual(self.submit(message_id=900)["publication_url"], "https://public.test/article/")
        self.assertEqual(self.recovery(item).status_code, 409)
        with connect() as db:
            self.assertEqual(db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s", (story["id"],)).fetchone(), before)

    def test_acquisition_lease_recovery_is_bounded_and_late_writer_fenced(self):
        item = self.submit()
        def expire(*args):
            with connect() as db:
                db.execute("UPDATE newsletter_jobs SET lease_until=now()-interval '1 second' WHERE id=%s", (item["job_id"],))
                recover_claims(db)
            return self.page
        for attempt in range(1, 4):
            self.due(item)
            with patch("newsletter.worker.render_page", side_effect=expire), \
                    patch("newsletter.worker.generate_story", side_effect=AssertionError("late writer generated")):
                self.assertTrue(process_one(item["job_id"], fast_track_only=True))
            row = self.row(item)
            self.assertEqual((row["attempts"], row["acquisition_attempts"]), (0, attempt))
            self.assertIsNone(row["article_captured_at"])
            self.assertEqual(row["status"], "failed" if attempt < 3 else "retired")
        initialize()
        self.assertEqual(self.row(item), row)

    def test_generation_lease_recovery_retains_capture_and_generation_budget(self):
        item = self.submit()
        def expire(job, columns):
            with connect() as db:
                db.execute("UPDATE newsletter_jobs SET lease_until=now()-interval '1 second' WHERE id=%s", (job["id"],))
                recover_claims(db)
            return StoryInput(headline="خبر", body="الأولى.\n\nالثانية.", column_id=columns[0]["id"])
        with patch("newsletter.worker.render_page", return_value=self.page) as render, \
                patch("newsletter.worker.generate_story", side_effect=expire):
            self.assertTrue(process_one(item["job_id"], fast_track_only=True))
            self.assertTrue(process_one(item["job_id"], fast_track_only=True))
            render.assert_called_once()
        row = self.row(item)
        self.assertEqual((row["status"], row["attempts"], row["acquisition_attempts"]), ("retired", 2, 1))
        self.assertIsNotNone(row["article_captured_at"])
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_stories").fetchone()["n"], 0)

    def test_concurrent_workers_cannot_double_claim_acquisition(self):
        item = self.submit()
        entered, release = Event(), Event()
        def render(*args):
            entered.set()
            self.assertTrue(release.wait(15))
            error = ServiceError("Acquisition unavailable")
            error.failure_code, error.retryable = "network", True
            raise error
        with ThreadPoolExecutor(max_workers=2) as pool, patch("newsletter.worker.render_page", side_effect=render):
            first = pool.submit(process_one, item["job_id"], fast_track_only=True)
            try:
                self.assertTrue(entered.wait(15))
                self.assertFalse(pool.submit(process_one, item["job_id"], fast_track_only=True).result(15))
            finally:
                release.set()
            self.assertTrue(first.result(15))
        self.assertEqual(self.row(item)["acquisition_attempts"], 1)

    def test_authenticated_recovery_replays_concurrency_and_reposting(self):
        item = self.submit()
        self.exhaust(item)
        for payload in ({}, {"request_id": "invalid"}, {"request_id": str(uuid4()), "policy": "override"}):
            response = self.api.post(f"/api/jobs/{item['job_id']}/acquisition/retry", json=payload,
                                     headers={"Authorization": "Bearer operator-secret"})
            self.assertEqual(response.status_code, 422)
        for token in ("", "wrong", "bot-secret"):
            self.assertEqual(self.recovery(item, token=token).status_code, 401)
        with patch.dict(os.environ, {"APP_TOKEN": ""}):
            self.assertEqual(self.recovery(item).status_code, 503)
        self.assertEqual(self.submit(message_id=900)["job_id"], item["job_id"])
        self.assertEqual(self.row(item)["status"], "retired")
        requests = [uuid4(), uuid4()]
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda request: self.recovery(item, request), requests))
        self.assertEqual(sorted(r.status_code for r in responses), [200, 409])
        accepted = requests[next(i for i, r in enumerate(responses) if r.status_code == 200)]
        self.assertEqual(self.recovery(item, accepted).status_code, 200)
        self.assertEqual((self.row(item)["acquisition_attempts"], self.row(item)["acquisition_cycle_attempts"]), (3, 0))
        self.exhaust(item)
        self.assertEqual(self.row(item)["acquisition_attempts"], 6)
        self.assertEqual(self.recovery(item, accepted).status_code, 200)
        self.assertEqual(self.row(item)["status"], "retired")
        self.assertEqual(self.recovery(item).status_code, 200)
        with connect() as db:
            records = db.execute("SELECT * FROM newsletter_acquisition_recoveries ORDER BY created_at").fetchall()
            self.assertEqual([r["acquisition_attempts"] for r in records], [3, 6])
            self.assertTrue(all(r["requested_by"] == "operator" for r in records))
            for statement in ("UPDATE newsletter_acquisition_recoveries SET requested_by='operator'", "DELETE FROM newsletter_acquisition_recoveries"):
                with self.assertRaises(psycopg.errors.RaiseException):
                    db.execute(statement)
        initialize()
        self.assertEqual((self.row(item)["status"], self.row(item)["acquisition_attempts"]), ("pending", 6))

    def test_recovery_rejects_capture_generation_story_and_missing_evidence(self):
        for index, mutation in enumerate(("article_captured_at=now()", "captured_at=now()", "raw_content='evidence'",
                                           "attempts=1", "acquisition_method='browser'", "event", "story", "missing")):
            item = self.submit(url=f"https://source.test/ineligible/{index}")
            self.acquisition_failure(item, "unsupported", False)
            with connect() as db:
                if mutation == "event":
                    record_event(db, item["job_id"], "llm_started", attempt=1)
                elif mutation == "story":
                    db.execute("""INSERT INTO newsletter_stories(job_id,column_id,headline,body)
                        SELECT %s,id,'Retained','Retained' FROM newsletter_columns ORDER BY id LIMIT 1""", (item["job_id"],))
                elif mutation == "missing":
                    db.execute("DELETE FROM newsletter_events WHERE job_id=%s", (item["job_id"],))
                else:
                    db.execute("UPDATE newsletter_jobs SET " + mutation + " WHERE id=%s", (item["job_id"],))
            before = self.row(item)
            self.assertEqual(self.recovery(item).status_code, 409, mutation)
            self.assertEqual(self.row(item), before)

    def test_same_recovery_request_concurrent_replay_and_cross_job_conflict(self):
        first = self.submit()
        second = self.submit(url="https://source.test/other")
        self.acquisition_failure(first, "no_article", False)
        self.acquisition_failure(second, "no_article", False)
        request_id = uuid4()
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: self.recovery(first, request_id), range(2)))
        self.assertEqual([r.status_code for r in responses], [200, 200])
        self.assertEqual(self.recovery(second, request_id).status_code, 409)
        self.assertEqual(self.row(second)["status"], "retired")
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_acquisition_recoveries").fetchone()["n"], 1)
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_events WHERE event='acquisition_recovery_requested'").fetchone()["n"], 1)

    def test_generic_retry_cannot_bypass_acquisition_delays_or_budget(self):
        item = self.submit()
        self.acquisition_failure(item)
        before = self.row(item)
        response = self.api.post(f"/api/jobs/{item['job_id']}/retry", headers={"Authorization": "Bearer operator-secret"})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.row(item), before)
        self.assertEqual(self.recovery(item).status_code, 409)

    def test_historical_retired_and_legacy_jobs_keep_null_policy_and_identity(self):
        with connect() as db:
            job = db.execute("""INSERT INTO newsletter_jobs
                (source_id,snapshot_id,source_title,source_url,raw_content,article_url,status,attempts,error)
                VALUES (NULL,'telegram-source-v1','Legacy','https://source.test/article','',
                    'https://source.test/article','retired',2,'Historical acquisition error') RETURNING *""").fetchone()
            db.execute("""INSERT INTO newsletter_fast_track
                (bot_id,telegram_user_id,telegram_chat_id,message_id,original_url,normalized_url,job_id)
                VALUES (%s,%s,%s,%s,%s,%s,%s)""", (self.payload["bot_id"], self.payload["telegram_user_id"],
                    self.payload["telegram_chat_id"], self.payload["message_id"], self.payload["url"], self.payload["url"], job["id"]))
        item = self.submit()
        self.assertEqual(item["job_id"], job["id"])
        initialize()
        self.assertFalse(process_one(job["id"], fast_track_only=True))
        self.assertEqual(self.recovery(item).status_code, 409)
        self.assertEqual(self.row(item), job)
        with connect() as db:
            with self.assertRaises(psycopg.errors.RaiseException):
                db.execute("UPDATE newsletter_jobs SET acquisition_policy=%s WHERE id=%s", (ACQUISITION_POLICY, job["id"]))

    def test_legacy_pending_fast_track_keeps_original_generation_accounting(self):
        with connect() as db:
            job = db.execute("""INSERT INTO newsletter_jobs
                (source_id,snapshot_id,source_title,source_url,raw_content,article_url)
                VALUES (NULL,'telegram-source-v1','Legacy','https://source.test/article','',
                    'https://source.test/article') RETURNING id""").fetchone()
            db.execute("""INSERT INTO newsletter_fast_track
                (bot_id,telegram_user_id,telegram_chat_id,message_id,original_url,normalized_url,job_id)
                VALUES (%s,%s,%s,%s,%s,%s,%s)""", (self.payload["bot_id"], self.payload["telegram_user_id"],
                    self.payload["telegram_chat_id"], self.payload["message_id"], self.payload["url"], self.payload["url"], job["id"]))
        item = self.submit()
        with patch("newsletter.worker.render_page", side_effect=ServiceError("Legacy extraction failure")):
            self.assertTrue(process_one(job["id"], fast_track_only=True))
        row = self.row(item)
        self.assertEqual((row["status"], row["attempts"], row["acquisition_attempts"]), ("failed", 1, 0))
        self.assertIsNone(row["acquisition_policy"])

    def test_legacy_null_policy_and_phase_expired_claims_are_recovered(self):
        with connect() as db:
            jobs = db.execute("""INSERT INTO newsletter_jobs
                (source_id,snapshot_id,source_title,source_url,raw_content,status,attempts,claim_token,lease_until)
                SELECT NULL,'legacy-'||n,'Legacy','https://source.test/legacy','',
                    'processing',n,%s,now()-interval '1 second' FROM generate_series(1,2) n RETURNING *""",
                (uuid4(),)).fetchall()
            recover_claims(db)
            rows = db.execute("SELECT * FROM newsletter_jobs ORDER BY attempts").fetchall()
            self.assertEqual([row["status"] for row in rows], ["pending", "retired"])
            self.assertEqual([row["attempts"] for row in rows], [1, 2])
            self.assertTrue(all(row["claim_token"] is None and row["lease_until"] is None for row in rows))
            self.assertTrue(all(row["acquisition_policy"] is None and row["acquisition_phase"] is None for row in jobs))

    def test_unexpected_acquisition_exceptions_are_redacted_bounded_and_recoverable(self):
        item = self.submit()
        error = RuntimeError("private-token upstream body")
        error.failure_code = ["untrusted-code"]
        with patch("newsletter.worker.render_page", side_effect=error), \
                patch("newsletter.worker.generate_story", side_effect=AssertionError("generation after unknown acquisition error")):
            for attempt in range(1, 4):
                self.due(item)
                self.assertTrue(process_one(item["job_id"], fast_track_only=True))
                row = self.row(item)
                self.assertEqual((row["attempts"], row["acquisition_attempts"]), (0, attempt))
                self.assertEqual(row["acquisition_failure_code"], "network")
                self.assertNotIn("private-token", row["error"])
                self.assertEqual(row["status"], "failed" if attempt < 3 else "retired")
        self.assertEqual(self.recovery(item).status_code, 200)

    def test_crash_after_capture_commit_reuses_capture_without_spending_generation_attempt(self):
        item = self.submit()
        original = record_event
        def interrupt(db, job_id, event, **kwargs):
            if event == "llm_started":
                raise KeyboardInterrupt("simulated process crash before model")
            return original(db, job_id, event, **kwargs)
        with patch("newsletter.worker.render_page", return_value=self.page), \
                patch("newsletter.worker.record_event", side_effect=interrupt), \
                patch("newsletter.worker.generate_story", side_effect=AssertionError("model after crash")):
            with self.assertRaises(KeyboardInterrupt):
                process_one(item["job_id"], fast_track_only=True)
        row = self.row(item)
        self.assertEqual((row["attempts"], row["acquisition_attempts"], row["acquisition_phase"]), (0, 1, "generation"))
        self.assertIsNotNone(row["article_captured_at"])
        with connect() as db:
            db.execute("UPDATE newsletter_jobs SET lease_until=now()-interval '1 second' WHERE id=%s", (item["job_id"],))
            recover_claims(db)
        with patch("newsletter.worker.render_page", side_effect=AssertionError("refetched saved capture")), \
                patch("newsletter.worker.generate_story", side_effect=ServiceError("model unavailable")):
            self.assertTrue(process_one(item["job_id"], fast_track_only=True))
        row = self.row(item)
        self.assertEqual((row["status"], row["attempts"], row["acquisition_attempts"]), ("failed", 1, 1))


if __name__ == "__main__":
    unittest.main()
