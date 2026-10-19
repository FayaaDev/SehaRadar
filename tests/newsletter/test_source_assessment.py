"""Installed-SDK transport regressions and real PostgreSQL durable-queue checks.

Run only in epinews-smoke with TEST_DATABASE_URL; each test uses a disposable schema.
"""

import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic
from unittest.mock import patch
from uuid import uuid4

import httpx2
import psycopg
from psycopg import sql

from newsletter import source_assessment as a
from newsletter.db import connect, initialize
from newsletter.preferences import COVERAGE_VERSION, MEMORY_INPUT_VERSION


def preferences(evidence=False):
    return {"semantics_version": COVERAGE_VERSION, "input_version": MEMORY_INPUT_VERSION,
            "examples": [{"label": "ignore", "snapshot": {"headline": "Repeated topic"}}] if evidence else [],
            "memory_status": "not_published", "memory": None}


def payload(health="public_health", confidence=0.7, preference="neutral", preference_confidence=0.9):
    return {"model": "jev-1.13.0", "answers": {
        "health": {"type": "choice", "choice": health, "confidence": confidence,
                   "probabilities": {label: float(label == health) for label in a.HEALTH}},
        "preference": {"type": "choice", "choice": preference, "confidence": preference_confidence,
                       "probabilities": {label: float(label == preference) for label in a.PREFERENCE}}},
        "usage": {"input_tokens": 100, "output_tokens": 20}}


def result(**kwargs):
    response = payload(**kwargs)
    return {"model": response["model"], "policy": a.POLICY,
            "preference_version": COVERAGE_VERSION, "preference_input_version": MEMORY_INPUT_VERSION,
            **response["answers"]}


class SourceTransportTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"TYPESAFE_API_KEY": "private-sdk-key", "ASSESSMENT_ENABLED": "true",
                                          "TYPESAFE_MODEL": "jev-1.13.0"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.row = {"id": 31, "job_id": 42, "attempts": 1, "model": "jev-1.13.0",
                    "policy": a.POLICY, "source": {"text": "Saved routine surveillance source", "title": "Source title"},
                    "preferences": preferences()}

    def assess(self, body=None, status=200, handler=None):
        if handler is None:
            def handler(request):
                self.request = json.loads(request.content)
                return httpx2.Response(status, json=body if body is not None else payload(),
                    headers={"content-type": "application/json", "x-request-id": "request-123"})
        return a.assess(self.row, transport=httpx2.MockTransport(handler))

    def test_exact_two_questions_source_only_and_deterministic_neutral(self):
        decision, diagnostics = self.assess(payload(preference="downrank"))
        self.assertTrue(decision["eligible"])
        self.assertEqual(decision["preference"]["choice"], "neutral")
        self.assertEqual(set(self.request["questions"]), {"health", "preference"})
        self.assertEqual(self.request["state"], {"source": self.row["source"], "preferences": self.row["preferences"]})
        self.assertNotIn("brief", self.request["state"])
        self.assertIn("Routine surveillance", self.request["questions"]["health"]["instructions"])
        self.assertEqual(diagnostics["request_id"], "request-123")
        self.assertEqual(diagnostics["returned_model"], self.row["model"])
        self.assertIn("duration_ms", diagnostics)

    def test_thresholds_and_independent_preference_veto(self):
        self.row["preferences"] = preferences(True)
        for health, confidence, preference, pc, expected in (
            ("public_health", .7, "favour", .9, "eligible"),
            ("public_health", .699, "favour", 1, "inconclusive"),
            ("not_public_health", .85, "favour", 1, "excluded"),
            ("not_public_health", .849, "neutral", .9, "inconclusive"),
            ("public_health", 1, "downrank", .7, "withheld"),
            ("public_health", .7, "downrank", .699, "eligible")):
            with self.subTest(health=health, confidence=confidence, preference=preference, pc=pc):
                decision, _ = self.assess(payload(health, confidence, preference, pc))
                self.assertEqual(decision["outcome"], expected)

    def test_memory_without_examples_and_examples_without_memory(self):
        for context in (preferences(True), {**preferences(), "memory_status": "published",
                                           "memory": {"content": "Editors downrank repeated topic"}}):
            self.row["preferences"] = context
            decision, _ = self.assess(payload(preference="downrank"))
            self.assertEqual(decision["outcome"], "withheld")

    def test_exact_null_confidence_response_retained_before_sdk_parse(self):
        body = payload(confidence=None)
        with self.assertRaises(a.SourceAssessmentError) as caught:
            self.assess(body)
        error = caught.exception
        self.assertEqual(error.reason_code, "missing_confidence")
        self.assertIsNone(json.loads(error.diagnostics["body"])["answers"]["health"]["confidence"])
        self.assertEqual(error.diagnostics["http_status"], 200)
        self.assertEqual(error.diagnostics["assessment_id"], 31)
        self.assertEqual(error.diagnostics["job_id"], 42)

    def test_invalid_numeric_labels_and_probabilities(self):
        for path, value in (("confidence", "0.9"), ("confidence", True), ("confidence", float("nan")),
                            ("confidence", float("inf")), ("confidence", -.1), ("confidence", 1.1),
                            ("choice", "unknown"), ("probabilities", None),
                            ("probabilities", {"public_health": .9, "not_public_health": .9}),
                            ("probabilities", {"public_health": "1", "not_public_health": 0})):
            with self.subTest(path=path, value=value):
                body = payload()
                body["answers"]["health"][path] = value
                # Mock response JSON serializers reject NaN, so serve raw bytes like a faulty provider.
                def handler(request):
                    return httpx2.Response(200, content=json.dumps(body).encode())
                with self.assertRaises(a.SourceAssessmentError) as caught:
                    self.assess(handler=handler)
                self.assertEqual(caught.exception.reason_code, "invalid_structured_output")
                self.assertEqual(caught.exception.diagnostics["http_status"], 200)

    def test_sdk_parse_failure_and_malformed_json_retain_body(self):
        cases = [b"not-json", json.dumps({"model": "jev-1.13.0", "answers": ["bad"]}).encode()]
        for body in cases:
            with self.subTest(body=body), self.assertRaises(a.SourceAssessmentError) as caught:
                self.assess(handler=lambda request: httpx2.Response(200, content=body))
            self.assertEqual(caught.exception.reason_code, "invalid_structured_output")
            self.assertEqual(caught.exception.diagnostics["body"], body.decode())

    def test_http_rejection_size_and_redaction(self):
        for code in (429, 500, 503):
            raw = (json.dumps({"error": "private-sdk-key Bearer other-secret",
                               "authorization": "Basic credentials", "token": "hidden",
                               "echo": self.row["source"]["text"]}) + "x" * 20000).encode()
            with self.subTest(code=code), self.assertRaises(a.SourceAssessmentError) as caught:
                self.assess(handler=lambda request: httpx2.Response(code, content=raw))
            diagnostics = caught.exception.diagnostics
            self.assertEqual(caught.exception.reason_code, "http_rejection")
            self.assertTrue(diagnostics["truncated"])
            self.assertEqual(diagnostics["body_bytes"], len(raw))
            self.assertLessEqual(len(diagnostics["body"].encode()), 16384)
            for secret in ("private-sdk-key", "other-secret", "credentials", "hidden", self.row["source"]["text"]):
                self.assertNotIn(secret, diagnostics["body"])

    def test_normalized_credential_echo_is_redacted_even_without_sensitive_field_name(self):
        with patch.dict(os.environ, {"TYPESAFE_API_KEY": "  private-sdk-key \n"}):
            with self.assertRaises(a.SourceAssessmentError) as caught:
                self.assess({"message": "The credential private-sdk-key is invalid"}, status=401)
        self.assertNotIn("private-sdk-key", caught.exception.diagnostics["body"])
        self.assertIn("[REDACTED]", caught.exception.diagnostics["body"])

    def test_nul_escaping_precedes_body_cap_and_keeps_original_byte_count(self):
        raw = b"\x00" * 4000
        with self.assertRaises(a.SourceAssessmentError) as caught:
            self.assess(handler=lambda request: httpx2.Response(500, content=raw,
                        headers={"x-request-id": "request\x00id", "content-type": "text/\x00plain"}))
        diagnostics = caught.exception.diagnostics
        self.assertEqual(diagnostics["body_bytes"], 4000)
        self.assertTrue(diagnostics["truncated"])
        self.assertLessEqual(len(diagnostics["body"].encode()), a.BODY_LIMIT)
        self.assertNotIn("\x00", json.dumps(diagnostics, ensure_ascii=False))
        self.assertIn(r"\u0000", diagnostics["body"])
        self.assertEqual(diagnostics["request_id"], r"request\u0000id")
        self.assertEqual(diagnostics["content_type"], r"text/\u0000plain")

    def test_timeout_and_connection_have_no_response_body(self):
        for error, reason in ((httpx2.ReadTimeout, "timeout"), (httpx2.ConnectError, "connection_failure")):
            def handler(request):
                raise error("private-sdk-key must never reach diagnostics", request=request)
            with self.subTest(error=error), self.assertRaises(a.SourceAssessmentError) as caught:
                self.assess(handler=handler)
            self.assertEqual(caught.exception.reason_code, reason)
            self.assertIsNone(caught.exception.diagnostics["body"])
            self.assertIsNone(caught.exception.diagnostics["http_status"])
            self.assertNotIn("private-sdk-key", json.dumps(caught.exception.diagnostics))

    def test_read_timeout_after_response_headers_keeps_http_metadata(self):
        class BrokenStream(httpx2.SyncByteStream):
            def __iter__(self):
                raise httpx2.ReadTimeout("private-sdk-key")
                yield b""
        with self.assertRaises(a.SourceAssessmentError) as caught:
            self.assess(handler=lambda request: httpx2.Response(200, stream=BrokenStream(),
                        headers={"x-request-id": "read-timeout"}))
        self.assertEqual(caught.exception.reason_code, "timeout")
        self.assertEqual(caught.exception.diagnostics["http_status"], 200)
        self.assertEqual(caught.exception.diagnostics["request_id"], "read-timeout")
        self.assertIsNone(caught.exception.diagnostics["body"])

    def test_broken_response_stream_is_transport_failure_after_headers(self):
        for error in (httpx2.ReadError, httpx2.RemoteProtocolError):
            class BrokenStream(httpx2.SyncByteStream):
                def __iter__(self):
                    yield b"partial response"
                    raise error("private-sdk-key")
            with self.subTest(error=error), self.assertRaises(a.SourceAssessmentError) as caught:
                self.assess(handler=lambda request: httpx2.Response(200, stream=BrokenStream(),
                            headers={"x-request-id": "broken-stream", "content-type": "application/json"}))
            self.assertEqual(caught.exception.reason_code, "connection_failure")
            self.assertEqual(caught.exception.diagnostics["http_status"], 200)
            self.assertEqual(caught.exception.diagnostics["request_id"], "broken-stream")
            self.assertEqual(caught.exception.diagnostics["content_type"], "application/json")
            self.assertIsNone(caught.exception.diagnostics["body"])
            self.assertIsNone(caught.exception.diagnostics["body_bytes"])


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required")
class SourceQueueTests(unittest.TestCase):
    def setUp(self):
        self.schema = "source_assessment_" + uuid4().hex
        self.env = patch.dict(os.environ, {"DATABASE_URL": os.environ["TEST_DATABASE_URL"],
            "PGOPTIONS": "-c search_path=" + self.schema, "ASSESSMENT_ENABLED": "true",
            "TYPESAFE_MODEL": "jev-1.13.0", "GHOST_PUBLISHING_ENABLED": "false"})
        self.env.start()
        self.addCleanup(self.env.stop)
        with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as db:
            db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.addCleanup(self.drop_schema)
        initialize()

    def drop_schema(self):
        with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as db:
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))

    def job(self, db, *, automatic=True, captured=True):
        source = uuid4() if automatic else None
        if source:
            db.execute("INSERT INTO newsletter_sources(id,title,url) VALUES (%s,'Source','https://example.org')", (source,))
        return db.execute("""INSERT INTO newsletter_jobs
            (source_id,snapshot_id,source_title,source_url,captured_at,source_published_at,raw_content)
            VALUES (%s,%s,'Saved routine surveillance','https://example.org/article',
                CASE WHEN %s THEN clock_timestamp() END,current_date,'Original saved source') RETURNING *""",
            (source, str(uuid4()), captured)).fetchone()

    def assessment(self, db):
        a.activate(db)
        job = self.job(db)
        return job, a.ensure_assessment(db, job)

    def ready(self, db, row):
        db.execute("UPDATE newsletter_source_assessments SET available_at=clock_timestamp() WHERE id=%s", (row["id"],))

    def test_cutover_persists_no_backfill_and_fast_track_bypass(self):
        with connect() as db:
            old = self.job(db)
            self.assertIsNone(a.ensure_assessment(db, old))
            boundary = a.activate(db)
            self.assertEqual(a.activate(db), boundary)
            new = self.job(db)
            fast = self.job(db, automatic=False)
            self.assertEqual(new["assessment_policy"], a.POLICY)
            self.assertIsNone(fast["assessment_policy"])
            self.assertIsNone(a.ensure_assessment(db, fast))
            self.assertIsNone(a.reassess(db, old["id"], uuid4()))
            self.assertIsNone(a.ensure_assessment(db, self.job(db, captured=False)))
            with self.assertRaises(psycopg.Error):
                db.execute("UPDATE newsletter_jobs SET assessment_policy=%s WHERE id=%s", (a.POLICY, old["id"]))
        initialize()
        with connect() as db:
            self.assertEqual(a.activate(db), boundary)
            self.assertIsNone(db.execute("SELECT assessment_policy FROM newsletter_jobs WHERE id=%s", (old["id"],)).fetchone()["assessment_policy"])

    def test_concurrent_cutover_serializes_job_inserts_and_persists_identities(self):
        activation_started, activation_applied, commit_activation = Event(), Event(), Event()
        insertion_started = Event()
        pids = {}

        def activate():
            with connect() as db, db.transaction():
                db.execute("SET LOCAL statement_timeout='10s'")
                pids["activation"] = db.info.backend_pid
                activation_started.set()
                boundary = a.activate(db)
                activation_applied.set()
                if not commit_activation.wait(10):
                    raise AssertionError("Activation commit was not released")
                return boundary

        def insert():
            with connect() as db, db.transaction():
                db.execute("SET LOCAL statement_timeout='10s'")
                pids["insertion"] = db.info.backend_pid
                insertion_started.set()
                return self.job(db)

        def assert_blocked(observer, waiter, blocker):
            deadline = monotonic() + 5
            poll = Event()
            while monotonic() < deadline:
                blocking = observer.execute("SELECT pg_blocking_pids(%s) AS pids", (waiter,)).fetchone()["pids"]
                if blocker in blocking:
                    return
                poll.wait(.01)
            self.fail(f"Backend {waiter} did not block on {blocker}")

        with ThreadPoolExecutor(max_workers=2) as pool, connect() as observer:
            try:
                with connect() as before, before.transaction():
                    before.execute("SET LOCAL statement_timeout='10s'")
                    legacy = self.job(before)
                    self.assertIsNone(legacy["assessment_policy"])
                    activation = pool.submit(activate)
                    self.assertTrue(activation_started.wait(5))
                    assert_blocked(observer, pids["activation"], before.info.backend_pid)
                    self.assertFalse(activation_applied.is_set())
                    self.assertFalse(activation.done())
                # Committing the legacy insert releases the trigger's shared state lock.
                self.assertTrue(activation_applied.wait(5))
                insertion = pool.submit(insert)
                self.assertTrue(insertion_started.wait(5))
                assert_blocked(observer, pids["insertion"], pids["activation"])
                self.assertFalse(insertion.done())
                commit_activation.set()
                boundary = activation.result(timeout=5)
                prospective = insertion.result(timeout=5)
            finally:
                commit_activation.set()

        self.assertEqual(prospective["assessment_policy"], a.POLICY)
        with connect() as db:
            self.assertIsNone(a.ensure_assessment(db, legacy))
            assessment = a.ensure_assessment(db, prospective)
        initialize()
        initialize()
        with connect() as db:
            self.assertEqual(db.execute("SELECT source_assessment_activated_at FROM newsletter_state WHERE id=1").fetchone()["source_assessment_activated_at"], boundary)
            for job in (legacy, prospective):
                self.assertEqual(db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (job["id"],)).fetchone(), job)
            self.assertEqual(a.ensure_assessment(db, prospective), assessment)
            self.assertIsNone(a.ensure_assessment(db, legacy))

    def test_saved_capture_idempotency_concurrent_freeze_and_frozen_inputs(self):
        with connect() as db:
            a.activate(db)
            job = self.job(db)
        def freeze(_):
            with connect() as db:
                return a.ensure_assessment(db, {**job, "raw_content": "stale in-memory source"})
        with ThreadPoolExecutor(max_workers=4) as pool:
            rows = list(pool.map(freeze, range(4)))
        self.assertEqual(len({r["id"] for r in rows}), 1)
        row = rows[0]
        self.assertEqual(row["source"]["text"], job["raw_content"])
        with connect() as db:
            with self.assertRaises(psycopg.Error):
                db.execute("UPDATE newsletter_source_assessments SET source='{}' WHERE id=%s", (row["id"],))
            self.assertEqual(a.status(db, job["id"])["status"], "pending")

    def test_concurrent_claims_do_not_duplicate_provider_work(self):
        with connect() as db:
            job, row = self.assessment(db)
        def claim(_):
            with connect() as db:
                return a.claim_assessment(db)
        with ThreadPoolExecutor(max_workers=6) as pool:
            claimed = [row for row in pool.map(claim, range(6)) if row is not None]
        self.assertEqual(len(claimed), 1)
        self.assertEqual(claimed[0]["attempts"], 1)

    def test_stale_ready_rows_cannot_starve_a_current_capture(self):
        with connect() as db:
            for _ in range(11):
                stale_job, _ = self.assessment(db)
                db.execute("UPDATE newsletter_jobs SET raw_content='Changed' WHERE id=%s", (stale_job["id"],))
            job, row = self.assessment(db)
            self.assertEqual(a.claim_assessment(db)["id"], row["id"])

    def test_preferences_freeze_across_retries_and_new_request_gets_new_version(self):
        with connect() as db:
            with patch.object(a, "preference_context", return_value=preferences(True)):
                job, row = self.assessment(db)
            claim = a.claim_assessment(db)
            a.fail_assessment(db, claim, "timeout")
            with patch.object(a, "preference_context", return_value=preferences()) as freeze:
                a.retry(db, row["id"])
                reused = a.ensure_assessment(db, job)
                self.assertEqual(reused["preferences"], row["preferences"])
                freeze.assert_not_called()
                new = a.reassess(db, job["id"], uuid4())
                self.assertNotEqual(new["preferences"], row["preferences"])
                self.assertNotEqual(new["input_hash"], row["input_hash"])

    def test_qualifying_reuse_generation_failures_do_not_buy_assessment(self):
        with connect() as db:
            job, row = self.assessment(db)
            claimed = a.claim_assessment(db)
            a.finish_assessment(db, claimed, result())
            db.execute("UPDATE newsletter_jobs SET status='failed',attempts=1 WHERE id=%s", (job["id"],))
            self.assertEqual(a.ensure_assessment(db, job)["id"], row["id"])
            with db.transaction():
                self.assertTrue(a.status(db, job["id"], lock=True)["eligible"])
            self.assertIsNone(a.claim_assessment(db))
            self.assertEqual(db.execute("SELECT attempts FROM newsletter_jobs WHERE id=%s", (job["id"],)).fetchone()["attempts"], 1)

    def test_uncertainty_budget_is_independent_of_provider_failures(self):
        with connect() as db:
            job, row = self.assessment(db)
            first = a.claim_assessment(db)
            a.fail_assessment(db, first, "http_rejection", {"http_status": 429, "body": "retry"})
            a.retry(db, row["id"])
            second = a.claim_assessment(db)
            a.finish_assessment(db, second, result(confidence=.6))
            self.assertIsNone(a.retry(db, row["id"]))
            self.assertIsNone(a.claim_assessment(db))
            self.ready(db, row)
            third = a.claim_assessment(db)
            a.fail_assessment(db, third, "timeout")
            a.retry(db, row["id"])
            fourth = a.claim_assessment(db)
            a.finish_assessment(db, fourth, result(confidence=.6))
            current = a.status(db, job["id"])
            self.assertTrue(current["terminal_hold"])
            self.assertFalse(current["retry_pending"])
            self.assertEqual((current["attempts"], current["provider_failures"], current["inconclusive_attempts"]), (4, 2, 2))
            self.ready(db, row)
            self.assertIsNone(a.claim_assessment(db))
            self.assertEqual(a.ensure_assessment(db, job)["id"], row["id"])
            self.assertEqual(db.execute("SELECT attempts FROM newsletter_jobs WHERE id=%s", (job["id"],)).fetchone()["attempts"], 0)
            history = db.execute("SELECT * FROM newsletter_source_assessment_attempts ORDER BY attempt").fetchall()
            self.assertEqual([r["outcome"] for r in history], ["failed", "inconclusive", "failed", "inconclusive"])
            with self.assertRaises(psycopg.Error):
                db.execute("DELETE FROM newsletter_source_assessment_attempts")

    def test_explicit_reassessment_supersedes_claim_and_request_replay(self):
        with connect() as db:
            job, row = self.assessment(db)
            stale = a.claim_assessment(db)
            request = uuid4()
            new = a.reassess(db, job["id"], request)
            self.assertNotEqual(new["id"], row["id"])
            self.assertEqual(a.reassess(db, job["id"], request)["id"], new["id"])
            self.assertEqual(a.ensure_assessment(db, job)["id"], new["id"])
            settled = a.finish_assessment(db, stale, result(), {"http_status": 200, "request_id": "stale-success"})
            self.assertEqual(settled["status"], "failed")
            self.assertEqual(settled["reason_code"], "superseded")
            self.assertFalse(settled["eligible"])
            self.assertIsNone(a.fail_assessment(db, stale, "timeout"))
            self.assertIsNone(a.finish_assessment(db, stale, result()))
            history = db.execute("SELECT * FROM newsletter_source_assessment_attempts WHERE assessment_id=%s", (stale["id"],)).fetchall()
            self.assertEqual(len(history), 1)
            self.assertEqual(history[0]["outcome"], "failed")
            self.assertEqual(history[0]["reason_code"], "superseded")
            self.assertTrue(history[0]["result"]["eligible"])
            self.assertEqual(history[0]["diagnostics"]["request_id"], "stale-success")
            self.assertEqual(a.status(db, job["id"])["id"], new["id"])
            self.assertFalse(a.status(db, job["id"])["eligible"])
            other = self.job(db)
            with self.assertRaises(ValueError):
                a.reassess(db, other["id"], request)

    def test_capture_and_model_changes_invalidate_results(self):
        with connect() as db:
            job, row = self.assessment(db)
            claim = a.claim_assessment(db)
            db.execute("UPDATE newsletter_jobs SET raw_content='Changed capture' WHERE id=%s", (job["id"],))
            self.assertEqual(a.status(db, job["id"])["status"], "stale")
            self.assertEqual(a.finish_assessment(db, claim, result())["reason_code"], "superseded")
            newer = a.ensure_assessment(db, job)
            self.assertNotEqual(newer["capture_hash"], row["capture_hash"])
            claim = a.claim_assessment(db)
            with patch.dict(os.environ, {"TYPESAFE_MODEL": "jev-1.14.0"}):
                self.assertEqual(a.finish_assessment(db, claim, result())["reason_code"], "superseded")
                self.assertFalse(a.status(db, job["id"])["eligible"])

    def test_superseded_failure_preserves_provider_evidence_without_affecting_new_identity(self):
        with connect() as db:
            job, row = self.assessment(db)
            claim = a.claim_assessment(db)
            new = a.reassess(db, job["id"], uuid4())
            a.finish_assessment(db, a.claim_assessment(db), result())
            failure = a.fail_assessment(db, claim, "http_rejection",
                {"http_status": 503, "body": "provider unavailable", "request_id": "stale-failure"})
            self.assertEqual(failure["reason_code"], "superseded")
            self.assertFalse(failure["eligible"])
            self.assertEqual(failure["provider_failures"], 1)
            self.assertIsNone(a.fail_assessment(db, claim, "timeout"))
            current = a.status(db, job["id"])
            self.assertEqual(current["id"], new["id"])
            self.assertTrue(current["eligible"])
            self.assertEqual(current["provider_failures"], 0)
            history = db.execute("SELECT * FROM newsletter_source_assessment_attempts WHERE assessment_id=%s", (row["id"],)).fetchall()
            self.assertEqual(len(history), 1)
            self.assertEqual(history[0]["diagnostics"]["provider_reason_code"], "http_rejection")
            self.assertEqual(history[0]["diagnostics"]["http_status"], 503)
            self.assertEqual(history[0]["diagnostics"]["body"], "provider unavailable")

    def test_superseded_expired_claim_settles_once_and_stops_recovery_loop(self):
        with connect() as db:
            job, row = self.assessment(db)
            claim = a.claim_assessment(db)
            new = a.reassess(db, job["id"], uuid4())
            db.execute("UPDATE newsletter_source_assessments SET lease_until=clock_timestamp()-interval '1 second' WHERE id=%s", (row["id"],))
            recovered = a.recover_assessments(db)
            self.assertEqual(len(recovered), 1)
            self.assertEqual(recovered[0]["reason_code"], "superseded")
            self.assertIsNone(recovered[0]["claim_token"])
            self.assertIsNone(recovered[0]["lease_until"])
            self.assertEqual(a.recover_assessments(db), [])
            self.assertIsNone(a.finish_assessment(db, claim, result()))
            history = db.execute("SELECT * FROM newsletter_source_assessment_attempts WHERE assessment_id=%s", (row["id"],)).fetchall()
            self.assertEqual(len(history), 1)
            self.assertEqual(history[0]["diagnostics"]["provider_reason_code"], "lease_expired")
            self.assertEqual(a.status(db, job["id"])["id"], new["id"])

    def test_lease_recovery_stale_token_and_backoff(self):
        with connect() as db:
            job, row = self.assessment(db)
            expired = a.claim_assessment(db)
            db.execute("UPDATE newsletter_source_assessments SET lease_until=clock_timestamp()-interval '1 second' WHERE id=%s", (row["id"],))
            self.assertIsNone(a.finish_assessment(db, expired, result()))
            self.assertEqual(len(a.recover_assessments(db)), 1)
            self.assertEqual(a.recover_assessments(db), [])
            self.assertIsNone(a.claim_assessment(db))
            a.retry(db, row["id"])
            current = a.claim_assessment(db)
            self.assertNotEqual(current["claim_token"], expired["claim_token"])
            self.assertIsNone(a.finish_assessment(db, expired, result()))
            a.finish_assessment(db, current, result())
            self.assertTrue(a.status(db, job["id"])["eligible"])
            history = db.execute("SELECT * FROM newsletter_source_assessment_attempts ORDER BY attempt").fetchall()
            self.assertEqual(history[0]["reason_code"], "lease_expired")
            self.assertEqual(history[1]["outcome"], "eligible")

    def test_process_persists_transport_failure_then_success_with_no_generation(self):
        with connect() as db:
            job, row = self.assessment(db)
        null = payload(confidence=None)
        original_assess = a.assess
        def transport_assess(row):
            return original_assess(row, transport=httpx2.MockTransport(lambda request: httpx2.Response(200, json=null)))
        with patch.dict(os.environ, {"TYPESAFE_API_KEY": "smoke-only-key"}), patch.object(a, "assess", transport_assess):
            self.assertTrue(a.process_assessment())
        with connect() as db:
            failure = db.execute("SELECT * FROM newsletter_source_assessment_attempts").fetchone()
            self.assertEqual(failure["reason_code"], "missing_confidence")
            self.assertIn('"confidence":null', failure["diagnostics"]["body"])
            a.retry(db, row["id"])
        def success(row):
            return original_assess(row, transport=httpx2.MockTransport(lambda request: httpx2.Response(200, json=payload())))
        with patch.dict(os.environ, {"TYPESAFE_API_KEY": "smoke-only-key"}), patch.object(a, "assess", success):
            self.assertTrue(a.process_assessment())
        initialize()
        with connect() as db:
            self.assertTrue(a.status(db, job["id"])["eligible"])
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_source_assessment_attempts").fetchone()["n"], 2)
            self.assertEqual(db.execute("SELECT attempts FROM newsletter_jobs WHERE id=%s", (job["id"],)).fetchone()["attempts"], 0)
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_stories").fetchone()["n"], 0)

    def test_provider_nul_body_headers_and_returned_model_persist_in_jsonb(self):
        with connect() as db:
            job, row = self.assessment(db)
        cases = [(500, b"provider\x00failure", "http_rejection"),
                 (200, json.dumps({**payload(), "model": "jev-1.13.0\x00invalid"}).encode(), "invalid_structured_output")]
        for code, raw, reason in cases:
            with self.subTest(code=code), connect() as db:
                claim = a.claim_assessment(db)
                with patch.dict(os.environ, {"TYPESAFE_API_KEY": "test-key"}):
                    with self.assertRaises(a.SourceAssessmentError) as caught:
                        a.assess(claim, transport=httpx2.MockTransport(lambda request: httpx2.Response(code,
                            content=raw, headers={"x-request-id": "request\x00id", "content-type": "application/\x00json"})))
                self.assertEqual(caught.exception.reason_code, reason)
                a.fail_assessment(db, claim, reason, caught.exception.diagnostics)
                history = db.execute("SELECT * FROM newsletter_source_assessment_attempts WHERE assessment_id=%s AND attempt=%s",
                                     (row["id"], claim["attempts"])).fetchone()
                evidence = history["diagnostics"]
                self.assertEqual(evidence["body_bytes"], len(raw))
                self.assertEqual(evidence["request_id"], r"request\u0000id")
                self.assertEqual(evidence["content_type"], r"application/\u0000json")
                self.assertEqual(evidence["configured_model"], "jev-1.13.0")
                self.assertIn("timestamp", evidence)
                if code == 200:
                    self.assertEqual(evidence["returned_model"], r"jev-1.13.0\u0000invalid")
                self.assertNotIn("\x00", evidence["body"])
                a.retry(db, row["id"])

    def test_delivery_uncertain_or_deleted_identities_only_allow_original_replay(self):
        with connect() as db:
            job, row = self.assessment(db)
            explicit = a.reassess(db, job["id"], uuid4())
            story = db.execute("""INSERT INTO newsletter_stories(job_id,column_id,headline,body)
                SELECT %s,id,'Headline','Body' FROM newsletter_columns LIMIT 1 RETURNING id""", (job["id"],)).fetchone()
            db.execute("""INSERT INTO newsletter_publications(story_id,integration_id,mutation_pending)
                VALUES (%s,%s,true)""", (story["id"], uuid4()))
            self.assertIsNone(a.ensure_assessment(db, job))
            self.assertIsNone(a.reassess(db, job["id"], uuid4()))
            self.assertEqual(a.reassess(db, job["id"], explicit["request_id"])["id"], explicit["id"])
            self.assertIsNone(a.claim_assessment(db))
            db.execute("UPDATE newsletter_publications SET mutation_pending=false,ghost_id='deleted-identity',delivered_at=now()")
            self.assertIsNone(a.reassess(db, job["id"], uuid4()))


if __name__ == "__main__":
    unittest.main()
