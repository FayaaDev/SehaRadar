"""Source-policy operator HTTP/DB regressions; run in isolated epinews-smoke."""

import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from newsletter import operator, source_assessment as a
from newsletter.app import app
from newsletter.db import connect
from newsletter.feedback import write_feedback
import test_source_assessment as source_checks


class SourceOperatorCommandsTests(unittest.TestCase):
    def test_source_commands_use_job_routes_and_explicit_uuid(self):
        request_id = str(uuid4())
        for argv, method, path, payload in (
            (["source-assessment", "7"], "GET", "jobs/7/assessment", None),
            (["source-assessment-retry", "7"], "POST", "jobs/7/assessment/retry", None),
            (["source-assessment-retry", "7", "--request-id", request_id], "POST",
             "jobs/7/assessment/retry", {"request_id": request_id}),
            (["assessment-retry", "7"], "POST", "stories/7/assessment/retry", None),
        ):
            with self.subTest(argv=argv), patch.object(operator, "request", return_value={}) as request:
                args = operator.parser().parse_args(["--base-url", "http://localhost:19080", *argv])
                operator.execute(args)
                request.assert_called_once_with("http://localhost:19080", method, path, payload)


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required")
class SourceOperatorApiTests(unittest.TestCase):
    # Reuse the source queue's disposable schema and real job fixture, not its tests.
    drop_schema = source_checks.SourceQueueTests.drop_schema
    job = source_checks.SourceQueueTests.job
    ready = source_checks.SourceQueueTests.ready

    def setUp(self):
        source_checks.SourceQueueTests.setUp(self)
        env = patch.dict(os.environ, {"APP_TOKEN": "source-api-test", "TYPESAFE_API_KEY": "",
                                     "SOCIAL_WEBHOOK_URLS": ""})
        env.start()
        self.addCleanup(env.stop)
        self.api = TestClient(app, headers={"Authorization": "Bearer source-api-test"})
        self.addCleanup(self.api.close)

    def queued(self, db):
        a.activate(db)
        job = self.job(db)
        return job, a.ensure_assessment(db, job)

    def inspect(self, job):
        response = self.api.get(f'/api/jobs/{job["id"]}/assessment')
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def retry(self, job, request_id=None):
        return self.api.post(f'/api/jobs/{job["id"]}/assessment/retry',
                             **({"json": {"request_id": str(request_id)}} if request_id else {}))

    def story(self, db, job, assessment):
        return db.execute("""INSERT INTO newsletter_stories
            (job_id,column_id,headline,body,source_assessment_id)
            VALUES (%s,(SELECT min(id) FROM newsletter_columns),'Saved headline','Saved brief',%s)
            RETURNING *""", (job["id"], assessment["id"])).fetchone()

    def test_auth_validation_missing_and_api_startup_does_not_activate(self):
        with TestClient(app) as anonymous:
            for method, path in (("get", "/api/jobs/1/assessment"),
                                 ("post", "/api/jobs/1/assessment/retry")):
                self.assertEqual(getattr(anonymous, method)(path).status_code, 401)
        with connect() as db:
            self.assertIsNone(db.execute("SELECT source_assessment_activated_at FROM newsletter_state").fetchone()["source_assessment_activated_at"])
            job, _ = self.queued(db)
        with patch.dict(os.environ, {"APP_TOKEN": ""}):
            self.assertEqual(self.api.get(f'/api/jobs/{job["id"]}/assessment').status_code, 503)
            self.assertEqual(self.retry(job).status_code, 503)
        for identifier in ("invalid", "0", "-1", "9223372036854775808"):
            for suffix in ("assessment", "assessment/retry"):
                response = self.api.request("POST" if suffix.endswith("retry") else "GET",
                                            f"/api/jobs/{identifier}/{suffix}")
                self.assertEqual(response.status_code, 422)
        for payload in ({}, {"request_id": "private-invalid"}, {"request_id": str(uuid4()), "extra": True}):
            response = self.api.post(f'/api/jobs/{job["id"]}/assessment/retry', json=payload)
            self.assertEqual(response.status_code, 422)
            self.assertNotIn("private-invalid", response.text)
        self.assertEqual(self.api.get("/api/jobs/999999/assessment").status_code, 404)
        self.assertEqual(self.api.post("/api/jobs/999999/assessment/retry").status_code, 404)

    def test_history_metadata_never_exports_response_body_or_unknown_diagnostics(self):
        with connect() as db:
            job, row = self.queued(db)
            claim = a.claim_assessment(db)
            a.fail_assessment(db, claim, "missing_confidence", {"body": "PRIVATE_RESPONSE_BODY",
                "extra": {"body": "PRIVATE_NESTED_BODY"}, "http_status": 200,
                "duration_ms": 12, "body_bytes": 103, "truncated": True, "request_id": "provider-id"})
        response = self.inspect(job)
        self.assertEqual(response["status"], "failed")
        attempt = response["history"][0]
        self.assertEqual(attempt["reason_code"], "missing_confidence")
        self.assertEqual(attempt["diagnostics"]["http_status"], 200)
        self.assertEqual(attempt["diagnostics"]["duration_ms"], 12)
        self.assertEqual(attempt["diagnostics"]["body_bytes"], 103)
        self.assertTrue(attempt["claimed_at"] and attempt["completed_at"])
        self.assertNotIn("body", attempt["diagnostics"])
        self.assertNotIn("extra", attempt["diagnostics"])
        self.assertEqual(self.retry(job).status_code, 200)
        with connect() as db:
            claim = a.claim_assessment(db)
            a.finish_assessment(db, claim, source_checks.result())
            self.assertEqual(db.execute("SELECT diagnostics->>'body' AS body FROM newsletter_source_assessment_attempts WHERE assessment_id=%s AND attempt=1", (row["id"],)).fetchone()["body"], "PRIVATE_RESPONSE_BODY")
        response = self.inspect(job)
        self.assertEqual([h["outcome"] for h in response["history"]], ["failed", "eligible"])
        self.assertTrue(response["eligible"])
        self.assertEqual(self.retry(job).status_code, 409)
        for path in (f'/api/jobs/{job["id"]}/assessment', "/api/jobs", "/api/status", "/api/stories"):
            text = self.api.get(path).text
            for private in ("PRIVATE_RESPONSE_BODY", "PRIVATE_NESTED_BODY", "Original saved source"):
                self.assertNotIn(private, text)

    def test_explicit_uncertainty_and_exclusion_reassessment_replay_and_collision(self):
        with connect() as db:
            job, row = self.queued(db)
            for _ in range(2):
                self.ready(db, row)
                a.finish_assessment(db, a.claim_assessment(db), source_checks.result(confidence=.6))
        self.assertTrue(self.inspect(job)["terminal_hold"])
        self.assertEqual(self.retry(job).status_code, 409)
        request_id = uuid4()
        response = self.retry(job, request_id)
        self.assertEqual(response.status_code, 200, response.text)
        new_id = response.json()["id"]
        self.assertNotEqual(new_id, row["id"])
        with connect() as db:
            a.finish_assessment(db, a.claim_assessment(db), source_checks.result(health="not_public_health", confidence=.9))
            other = self.job(db)
        self.assertEqual(self.inspect(job)["result"]["outcome"], "excluded")
        self.assertEqual(self.retry(job).status_code, 409)
        self.assertEqual(self.retry(other, request_id).status_code, 409)
        self.assertEqual(self.retry(job, uuid4()).status_code, 200)
        replay = self.retry(job, request_id).json()
        self.assertEqual(replay["requested_assessment_id"], new_id)
        self.assertNotEqual(replay["id"], new_id)
        self.assertEqual(len(replay["history"]), 3)
        with connect() as db:
            self.assertEqual(db.execute("SELECT attempts FROM newsletter_jobs WHERE id=%s", (job["id"],)).fetchone()["attempts"], 0)
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_source_assessments WHERE job_id=%s", (job["id"],)).fetchone()["n"], 3)

    def test_generated_identity_rejects_both_new_reassessment_routes_but_allows_replay(self):
        with connect() as db:
            job, _ = self.queued(db)
        request_id = uuid4()
        row = self.retry(job, request_id).json()
        with connect() as db:
            a.finish_assessment(db, a.claim_assessment(db), source_checks.result())
            story = self.story(db, job, row)
            db.execute("""INSERT INTO newsletter_publications(story_id,integration_id,ghost_status)
                VALUES (%s,%s,'draft')""", (story["id"], uuid4()))
        for response in (self.retry(job, uuid4()), self.retry(job),
                         self.api.post(f'/api/stories/{story["id"]}/assessment/retry', json={"request_id": str(uuid4())})):
            self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.retry(job, request_id).status_code, 200)
        listed = self.api.get("/api/stories?order=recommended")
        self.assertEqual(listed.status_code, 200, listed.text)
        assessment = listed.json()[0]["assessment"]
        self.assertTrue(assessment["eligible"])
        self.assertFalse(assessment["significance_gate"])
        self.assertIsNone(assessment["significance_score"])
        with connect() as db:
            self.assertEqual(db.execute("SELECT source_assessment_id FROM newsletter_stories WHERE id=%s", (story["id"],)).fetchone()["source_assessment_id"], row["id"])
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_assessments").fetchone()["n"], 0)
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_source_assessments").fetchone()["n"], 2)

    def test_votes_freeze_bound_source_prediction_and_calibration_provenance(self):
        with connect() as db:
            with patch.object(a, "preference_context", return_value=source_checks.preferences(True)):
                job, row = self.queued(db)
            a.finish_assessment(db, a.claim_assessment(db), source_checks.result(preference="favour"))
            story = self.story(db, job, row)
            write_feedback(db, story["id"], "like", ghost_staff_id="a" * 24)
            first = db.execute("SELECT * FROM newsletter_feedback_events WHERE story_id=%s", (story["id"],)).fetchone()
            prediction = first["prelabel_prediction"]
            self.assertIsNone(first["prelabel_assessment_id"], "Source IDs cannot use the legacy assessment identity")
            self.assertEqual(prediction["source_assessment_id"], row["id"])
            self.assertEqual(prediction["policy"], a.POLICY)
            self.assertEqual(prediction["input_hash"], row["input_hash"])
            self.assertEqual(prediction["preference"]["choice"], "favour")
            newer = a.reassess(db, job["id"], uuid4())
            a.finish_assessment(db, a.claim_assessment(db), source_checks.result(preference="neutral"))
            self.assertNotEqual(newer["id"], row["id"])
            write_feedback(db, story["id"], "ignore", ghost_staff_id="a" * 24)
            votes = db.execute("SELECT prelabel_prediction FROM newsletter_feedback_events WHERE story_id=%s ORDER BY id", (story["id"],)).fetchall()
            self.assertEqual([v["prelabel_prediction"] for v in votes], [prediction, prediction])
        calibration = self.api.get("/api/preferences/calibration")
        self.assertEqual(calibration.status_code, 200, calibration.text)
        self.assertEqual(calibration.json()["predicted"], 1)
        self.assertEqual(calibration.json()["agreement"], 1)

    def test_cutover_status_and_legacy_fast_track_retired_uncaptured_refusals(self):
        with connect() as db:
            legacy = self.job(db)
            boundary = a.activate(db)
            fresh = self.job(db)
            fast = self.job(db, automatic=False)
            uncaptured = self.job(db, captured=False)
            retired = self.job(db)
            db.execute("UPDATE newsletter_jobs SET status='retired' WHERE id=%s", (retired["id"],))
        for job in (legacy, fast, uncaptured, retired):
            self.assertEqual(self.retry(job, uuid4()).status_code, 409)
        self.assertEqual(self.api.post(f'/api/jobs/{legacy["id"]}/retry').status_code, 409)
        response = self.api.get("/api/status")
        self.assertEqual(response.status_code, 200, response.text)
        state = response.json()
        self.assertEqual(state["source_assessment"]["policy"], a.POLICY)
        self.assertEqual(state["source_assessment"]["counts"]["not_assessed"], 3)
        self.assertTrue(state["source_assessment"]["legacy_automatic_held"])
        self.assertEqual(state["source_assessment"]["activated_at"], boundary.isoformat())
        self.assertFalse(state["screening"]["relevance"])
        self.assertFalse(state["screening"]["legacy_classifier_active"])
        rows = {row["id"]: row for row in self.api.get("/api/jobs").json()}
        self.assertTrue(rows[legacy["id"]]["legacy_held"])
        self.assertFalse(rows[fast["id"]]["legacy_held"])
        self.assertEqual(rows[fresh["id"]]["assessment_policy"], a.POLICY)
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_source_assessments").fetchone()["n"], 0)


if __name__ == "__main__":
    unittest.main()
