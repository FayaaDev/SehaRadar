"""Authenticated advisory API checks against disposable PostgreSQL schemas."""
import os
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

import test_assessment_schema as schema_checks
from newsletter import assessment as a
from newsletter.app import app
from newsletter.db import activate_assessments, connect


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required")
class AssessmentApiTests(unittest.TestCase):
    drop_schema = schema_checks.AssessmentSchemaTests.drop_schema
    story = schema_checks.AssessmentSchemaTests.story

    def setUp(self):
        schema_checks.AssessmentSchemaTests.setUp(self)
        env = patch.dict(os.environ, {
            "APP_TOKEN": "api-test", "TYPESAFE_ENABLED": "true", "TYPESAFE_MODEL": a.DEFAULT_MODEL,
            "TYPESAFE_API_KEY": "", "SOCIAL_WEBHOOK_URLS": "", "NEWSROOM_REQUIRE_APPROVAL": "true",
        })
        env.start()
        self.addCleanup(env.stop)
        self.api = TestClient(app, headers={"Authorization": "Bearer api-test"})
        self.addCleanup(self.api.close)
        with connect() as db:
            activate_assessments(db)

    def queued(self, db):
        story = self.story(db)
        return story, a.freeze_assessment(db, story["id"])

    def listed(self, story):
        response = self.api.get("/api/stories")
        self.assertEqual(response.status_code, 200, response.text)
        return next(row for row in response.json() if row["id"] == story["id"])

    def retry(self, story, **kwargs):
        return self.api.post(f'/api/stories/{story["id"]}/assessment/retry', **kwargs)

    def edit(self, story, **changes):
        return self.api.patch(f'/api/stories/{story["id"]}', json={
            **{name: story[name] for name in ("headline", "body", "column_id")}, **changes})

    def complete(self, db, scores=(3, 3, 3), *, verdict="supported", confidence=0.9):
        claim = a.claim_assessment(db)
        self.assertIsNotNone(claim)
        a.finish_assessment(db, claim, {
            "fidelity": {"choice": verdict, "confidence": confidence},
            "scores": {name: {"score": score} for name, score in zip(a.WEIGHTS, scores)},
            "eligible": verdict == "supported" and confidence >= 0.7})
        return claim

    def test_auth_and_request_validation(self):
        with connect() as db:
            story, row = self.queued(db)
        route = f'/api/stories/{story["id"]}/assessment/retry'
        with TestClient(app) as anonymous:
            for method, path in (("get", "/api/stories"), ("get", "/api/status"), ("post", route)):
                self.assertEqual(getattr(anonymous, method)(path).status_code, 401)
        for payload in ({}, {"request_id": None}, {"request_id": "secret-invalid"},
                        {"request_id": str(uuid4()), "resend": True}, [], True):
            response = self.retry(story, json=payload)
            self.assertEqual(response.status_code, 422, response.text)
            self.assertNotIn("secret-invalid", response.text)
        self.assertEqual(self.api.get("/api/stories?order=secret-invalid").status_code, 422)
        self.assertEqual(self.api.post("/api/stories/99999/assessment/retry").status_code, 404)
        self.assertEqual(self.api.post("/api/stories/not-an-id/assessment/retry").status_code, 422)
        for identifier in (0, -1, 9223372036854775808):
            self.assertEqual(self.api.post(f"/api/stories/{identifier}/assessment/retry").status_code, 422)
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_assessments").fetchone()["n"], 1)

    def test_noop_actual_edits_and_atomic_enqueue(self):
        with connect() as db:
            story, row = self.queued(db)
        response = self.edit(story)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["revision"], 1)
        self.assertEqual(self.edit(story, column_id=99999).status_code, 422)
        with patch.object(a, "freeze_assessment", side_effect=RuntimeError("enqueue failed")):
            with self.assertRaises(RuntimeError):
                self.edit(story, headline="Must roll back")
        with connect() as db:
            self.assertEqual(db.execute("SELECT * FROM newsletter_stories").fetchone(), story)
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_events").fetchone()["n"], 0)
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_assessments").fetchone()["n"], 1)
            claim = a.claim_assessment(db)
        response = self.edit(story, headline="Corrected headline")
        self.assertEqual(response.status_code, 200, response.text)
        corrected = response.json()
        self.assertEqual(corrected["revision"], 2)
        self.assertEqual(corrected["assessment"]["story_revision"], 2)
        self.assertEqual(corrected["assessment"]["status"], "pending")
        with connect() as db:
            a.finish_assessment(db, claim, {"fidelity": {"choice": "supported", "confidence": 0.9},
                "scores": {name: {"score": 4} for name in a.WEIGHTS}, "eligible": True})
            old = db.execute("SELECT * FROM newsletter_assessments WHERE id=%s", (row["id"],)).fetchone()
            self.assertFalse(old["eligible"])
            self.assertEqual(old["brief"]["headline"], "Headline")
            self.complete(db)
            other_column = db.execute("SELECT id FROM newsletter_columns WHERE id<>%s LIMIT 1",
                                      (story["column_id"],)).fetchone()["id"]
        self.assertTrue(self.listed(story)["assessment"]["eligible"])
        for changes in ({"body": "Corrected brief"}, {"column_id": other_column}):
            response = self.edit(corrected, **changes)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["revision"], corrected["revision"] + 1)
            corrected = response.json()
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_publications").fetchone()["n"], 0)
            self.assertEqual(db.execute("SELECT status FROM newsletter_jobs").fetchone()["status"], "complete")

    def test_status_scores_and_outdated_projection(self):
        with connect() as db:
            unassessed = self.story(db)
            story, row = self.queued(db)
        self.assertEqual(self.listed(unassessed)["assessment"]["status"], "not_assessed")
        self.assertEqual(self.listed(story)["assessment"]["status"], "pending")
        with connect() as db:
            claim = a.claim_assessment(db)
        self.assertEqual(self.listed(story)["assessment"]["status"], "processing")
        with connect() as db:
            a.fail_assessment(db, claim)
        self.assertEqual(self.listed(story)["assessment"]["status"], "unavailable")
        summary = self.api.get("/api/status").json()["assessment"]
        self.assertEqual(summary["counts"], {"not_assessed": 1, "pending": 0, "processing": 0,
            "complete": 0, "unavailable": 1, "outdated": 0})
        self.assertFalse(summary["configured"])
        self.assertNotIn("api-test", str(summary))
        self.assertEqual(self.retry(story).status_code, 200)
        with connect() as db:
            self.complete(db)
        result = self.listed(story)["assessment"]
        self.assertEqual((result["status"], result["fidelity_verdict"], result["overall_score"]),
                         ("complete", "supported", 75))
        self.assertEqual(result["fidelity_confidence"], 0.9)
        self.assertTrue(result["eligible"])
        self.assertIsNotNone(result["completed_at"])
        self.assertNotIn("source", result)
        with patch.dict(os.environ, {"TYPESAFE_MODEL": "jev-1.14.0"}):
            self.assertEqual(self.listed(story)["assessment"]["status"], "outdated")
            self.assertFalse(self.listed(story)["assessment"]["eligible"])
        with patch.dict(os.environ, {"TYPESAFE_ENABLED": "false"}):
            edited = self.edit(story, body="New brief").json()
        self.assertEqual(edited["assessment"]["status"], "outdated")
        self.assertFalse(edited["assessment"]["eligible"])

    def test_retry_frozen_inputs_and_explicit_idempotent_reassessment(self):
        with connect() as db:
            story, row = self.queued(db)
            jobs = db.execute("SELECT * FROM newsletter_jobs").fetchall()
            self.assertEqual(self.retry(story).status_code, 409)
            claim = a.claim_assessment(db)
            self.assertEqual(self.retry(story).status_code, 409)
            a.fail_assessment(db, claim)
        response = self.retry(story)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["assessment"]["id"], row["id"])
        with connect() as db:
            retry = db.execute("SELECT * FROM newsletter_assessments").fetchone()
            for key in ("source", "brief", "context", "input_hash", "attempts"):
                self.assertEqual(retry[key], row[key] if key != "attempts" else 1)
            self.complete(db)
        self.assertEqual(self.retry(story).status_code, 409)
        request = {"request_id": str(uuid4())}
        response = self.retry(story, json=request)
        self.assertEqual(response.status_code, 200, response.text)
        new_id = response.json()["assessment"]["id"]
        self.assertNotEqual(new_id, row["id"])
        self.assertEqual(self.retry(story, json=request).json()["assessment"]["id"], new_id)
        self.assertFalse(self.listed(story)["assessment"]["eligible"])
        with connect() as db:
            other = self.story(db)
            db.execute("UPDATE newsletter_stories SET created_at=now()-interval '1 year' WHERE id=%s", (other["id"],))
        self.assertEqual(self.retry(other).status_code, 409)
        self.assertEqual(self.retry(other, json=request).status_code, 409)
        self.assertEqual(self.retry(other, json={"request_id": str(uuid4())}).status_code, 200)
        self.assertEqual(self.edit(story, body="Edited brief").status_code, 200)
        self.assertEqual(self.retry(story, json=request).status_code, 409)
        with patch.dict(os.environ, {"TYPESAFE_ENABLED": "false"}):
            self.assertEqual(self.retry(story, json={"request_id": str(uuid4())}).status_code, 409)
        with connect() as db:
            self.assertEqual(db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (story["job_id"],)).fetchall(), jobs)
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_publications").fetchone()["n"], 0)

    def test_recommended_total_evidence_significance_id_retains_every_story(self):
        with connect() as db:
            rows = []
            # First two tie on total/evidence; significance breaks tie. Next ties break on ID.
            for scores in ((3, 2, 3.4), (3, 3, 2), (3, 3, 2), (2, 4, 2.2), (4, 4, 4)):
                story, row = self.queued(db)
                rows.append(story)
                self.complete(db, scores)
            flagged, row = self.queued(db)
            self.complete(db, (4, 4, 4), verdict="needs_correction")
            low, row = self.queued(db)
            self.complete(db, (4, 4, 4), confidence=0.6)
            missing = self.story(db)
            db.execute("UPDATE newsletter_stories SET created_at=now()")
        response = self.api.get("/api/stories?order=recommended")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([r["id"] for r in response.json()],
                         [rows[i]["id"] for i in (4, 1, 2, 0, 3)] + [flagged["id"], low["id"], missing["id"]])
        self.assertEqual([r["id"] for r in self.api.get("/api/stories").json()],
                         sorted([r["id"] for r in response.json()], reverse=True))

    def test_manual_review_independent_and_reviewed_retry_blocked(self):
        with connect() as db:
            missing = self.story(db)
            failed, row = self.queued(db)
            a.fail_assessment(db, a.claim_assessment(db))
            db.execute("UPDATE newsletter_state SET publication_activated_at=now()-interval '1 day'")
        for story in (missing, failed):
            response = self.api.post(f'/api/stories/{story["id"]}/approve', json={"mode": "draft"})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(self.retry(story, json={"request_id": str(uuid4())}).status_code, 409)
            self.assertEqual(self.edit(story).status_code, 409)
            self.assertFalse(self.listed(story)["assessment"]["eligible"])
        with connect() as db:
            rejected = self.story(db)
        self.assertEqual(self.api.post(f'/api/stories/{rejected["id"]}/reject').status_code, 200)
        self.assertEqual(self.retry(rejected, json={"request_id": str(uuid4())}).status_code, 409)
        with connect() as db:
            self.assertEqual(db.execute("SELECT ghost_status FROM newsletter_publications").fetchall(),
                             [{"ghost_status": "draft"}, {"ghost_status": "draft"}])
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_assessments").fetchone()["n"], 1)

    def test_concurrent_edits_queue_once_and_historical_requires_opt_in(self):
        with connect() as db:
            story, row = self.queued(db)
            historical = self.story(db)
            db.execute("UPDATE newsletter_stories SET created_at=now()-interval '1 year' WHERE id=%s",
                       (historical["id"],))
        barrier = Barrier(2)

        def edit(_):
            barrier.wait(timeout=10)
            with TestClient(app, headers={"Authorization": "Bearer api-test"}) as client:
                return client.patch(f'/api/stories/{story["id"]}', json={
                    "headline": "Concurrent correction", "body": story["body"], "column_id": story["column_id"]})

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(edit, range(2)))
        for response in responses:
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["revision"], 2)
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_assessments WHERE story_id=%s",
                                       (story["id"],)).fetchone()["n"], 2)
        edited = self.edit(historical, body="Historical correction")
        self.assertEqual(edited.status_code, 200, edited.text)
        self.assertEqual(edited.json()["assessment"]["status"], "not_assessed")
        self.assertEqual(self.retry(historical, json={"request_id": str(uuid4())}).status_code, 200)
        edited = self.edit(edited.json(), body="Second historical correction")
        self.assertEqual(edited.status_code, 200, edited.text)
        self.assertEqual((edited.json()["revision"], edited.json()["assessment"]["story_revision"]), (3, 3))
        self.assertEqual(edited.json()["assessment"]["status"], "pending")

    def test_edit_acquires_activation_lock_before_story_lock(self):
        with connect() as db:
            story, row = self.queued(db)
        with ThreadPoolExecutor(max_workers=1) as pool:
            with connect() as db, db.transaction():
                db.execute("SELECT pg_advisory_xact_lock(710301)")
                future = pool.submit(self.edit, story, body="Lock-order correction")
                deadline = time.monotonic() + 5
                while not db.execute("""SELECT pid FROM pg_locks WHERE locktype='advisory'
                        AND classid=0 AND objid=710301 AND NOT granted""").fetchone():
                    self.assertLess(time.monotonic(), deadline, "API did not wait for activation lock")
                    time.sleep(0.01)
                # A story-first edit would hold this lock while waiting for the advisory lock.
                db.execute("SELECT id FROM newsletter_stories WHERE id=%s FOR UPDATE NOWAIT", (story["id"],))
            response = future.result(timeout=10)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["assessment"]["story_revision"], 2)


if __name__ == "__main__":
    unittest.main()
