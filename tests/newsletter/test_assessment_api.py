"""Authenticated advisory API checks against disposable PostgreSQL schemas."""
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

import test_assessment_schema as schema_checks
from newsletter import assessment as a
from newsletter.app import app
from newsletter.db import activate_assessments, connect
from test_assessment_worker import supported


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required")
class AssessmentApiTests(unittest.TestCase):
    drop_schema = schema_checks.AssessmentSchemaTests.drop_schema
    story = schema_checks.AssessmentSchemaTests.story

    def setUp(self):
        schema_checks.AssessmentSchemaTests.setUp(self)
        env = patch.dict(os.environ, {
            "APP_TOKEN": "api-test", "TYPESAFE_ENABLED": "true", "TYPESAFE_MODEL": a.DEFAULT_MODEL,
            "TYPESAFE_API_KEY": "", "SOCIAL_WEBHOOK_URLS": "", "EPINEWS_REQUIRE_APPROVAL": "true",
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

    def complete(self, db, scores=(3, 3), *, verdict="draftable", confidence=0.9):
        claim = a.claim_assessment(db)
        self.assertIsNotNone(claim)
        a.finish_assessment(db, claim, {**supported(),
            "fidelity": {"choice": verdict, "confidence": confidence},
            "scores": {name: {"score": score} for name, score in zip(a.RUBRICS, scores)},
            "eligible": verdict == "draftable" and confidence >= 0.7})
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

    def test_retired_mutations_preserve_all_review_states_and_downstream_rows(self):
        with connect() as db:
            stories = [self.story(db, review=review) for review in ("pending", "approved", "rejected")]
            a.freeze_assessment(db, stories[0]["id"])
            db.execute("""INSERT INTO newsletter_publications(story_id,integration_id,ghost_status)
                VALUES (%s,%s,'draft')""", (stories[1]["id"], uuid4()))
            tables = ("newsletter_stories", "newsletter_jobs", "newsletter_assessments",
                      "newsletter_publications", "newsletter_events")
            before = {table: db.execute(f"SELECT * FROM {table}").fetchall() for table in tables}
        for mode in ("false", "true"):
            for approval in ("false", "true"):
                with patch.dict(os.environ, {"EPINEWS_GHOST_ONLY": mode, "EPINEWS_REQUIRE_APPROVAL": approval}), \
                        patch("newsletter.app.connect", side_effect=AssertionError("Retired route touched database")):
                    for story_id in [story["id"] for story in stories] + [99999999]:
                        for method, suffix in (("PATCH", ""), ("POST", "/approve"), ("POST", "/reject")):
                            with self.subTest(mode=mode, approval=approval, story_id=story_id, method=method, suffix=suffix):
                                response = self.api.request(method, f"/api/stories/{story_id}{suffix}", json={"mode": "invalid", "column_id": -1})
                                self.assertEqual(response.status_code, 410, response.text)
        with connect() as db:
            for table in tables:
                self.assertEqual(db.execute(f"SELECT * FROM {table}").fetchall(), before[table])

    def test_historical_revision_fences_in_flight_assessment_and_keeps_frozen_brief(self):
        with connect() as db:
            story, row = self.queued(db)
            claim = a.claim_assessment(db)
            # Historical pre-retirement revision, not an editor operation.
            db.execute("UPDATE newsletter_stories SET headline='Historical correction',revision=2 WHERE id=%s",
                       (story["id"],))
            a.freeze_assessment(db, story["id"])
            a.finish_assessment(db, claim, {**supported(), "fidelity": {"choice": "draftable", "confidence": 0.9},
                "scores": {name: {"score": 4} for name in a.RUBRICS}, "eligible": True})
            old = db.execute("SELECT * FROM newsletter_assessments WHERE id=%s", (row["id"],)).fetchone()
            self.assertFalse(old["eligible"])
            self.assertEqual(old["brief"]["headline"], "Headline")
            self.complete(db)
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_publications").fetchone()["n"], 0)
            self.assertEqual(db.execute("SELECT status FROM newsletter_jobs").fetchone()["status"], "complete")
        current = self.listed(story)
        self.assertEqual((current["revision"], current["assessment"]["story_revision"]), (2, 2))
        self.assertTrue(current["assessment"]["eligible"])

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
            "complete": 0, "inconclusive": 0, "unavailable": 1, "outdated": 0})
        self.assertFalse(summary["configured"])
        self.assertNotIn("api-test", str(summary))
        self.assertEqual(self.retry(story).status_code, 200)
        with connect() as db:
            self.complete(db)
        result = self.listed(story)["assessment"]
        self.assertEqual((result["status"], result["fidelity_verdict"], result["overall_score"]),
                         ("complete", "draftable", None))
        self.assertEqual(result["fidelity_confidence"], 0.9)
        self.assertTrue(result["eligible"])
        self.assertIsNotNone(result["completed_at"])
        self.assertNotIn("source", result)
        with patch.dict(os.environ, {"TYPESAFE_MODEL": "jev-1.14.0"}):
            self.assertEqual(self.listed(story)["assessment"]["status"], "outdated")
            self.assertFalse(self.listed(story)["assessment"]["eligible"])
        with connect() as db:
            db.execute("UPDATE newsletter_stories SET body='Historical revised brief',revision=2 WHERE id=%s",
                       (story["id"],))
        edited = self.listed(story)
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
        with connect() as db:
            db.execute("UPDATE newsletter_stories SET body='Historical revision',revision=2 WHERE id=%s",
                       (story["id"],))
            original = db.execute("SELECT * FROM newsletter_assessments WHERE id=%s", (new_id,)).fetchone()
        replay = self.retry(story, json=request)
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(replay.json()["assessment"]["id"], new_id)
        with connect() as db:
            self.assertEqual(db.execute("SELECT * FROM newsletter_assessments WHERE id=%s", (new_id,)).fetchone(), original)
        with patch.dict(os.environ, {"TYPESAFE_ENABLED": "false"}):
            self.assertEqual(self.retry(story, json={"request_id": str(uuid4())}).status_code, 409)
        with connect() as db:
            self.assertEqual(db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (story["job_id"],)).fetchall(), jobs)
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_publications").fetchone()["n"], 0)

    def test_recommended_significance_id_retains_every_story(self):
        with connect() as db:
            rows = []
            # Significance is descriptive ranking, never a draftability threshold.
            for scores in ((2, 3.4), (3, 2), (3, 2), (1, 2.2), (4, 4)):
                story, row = self.queued(db)
                rows.append(story)
                self.complete(db, scores)
            flagged, row = self.queued(db)
            self.complete(db, (4, 4), verdict="non_draftable")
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

    def test_historical_review_states_block_assessment_retry(self):
        with connect() as db:
            missing = self.story(db)
            failed, row = self.queued(db)
            a.fail_assessment(db, a.claim_assessment(db))
            db.execute("UPDATE newsletter_stories SET review_status='approved',reviewed_at=now()")
        for story in (missing, failed):
            self.assertEqual(self.retry(story, json={"request_id": str(uuid4())}).status_code, 409)
            self.assertFalse(self.listed(story)["assessment"]["eligible"])
        with connect() as db:
            rejected = self.story(db, review="rejected")
        self.assertEqual(self.retry(rejected, json={"request_id": str(uuid4())}).status_code, 409)
        with connect() as db:
            self.assertEqual(db.execute("SELECT ghost_status FROM newsletter_publications").fetchall(), [])
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_assessments").fetchone()["n"], 1)

    def test_concurrent_historical_reassessment_queues_once_with_explicit_opt_in(self):
        with connect() as db:
            historical = self.story(db)
            db.execute("UPDATE newsletter_stories SET created_at=now()-interval '1 year' WHERE id=%s",
                       (historical["id"],))
        request_id = str(uuid4())

        def retry(_):
            with TestClient(app, headers={"Authorization": "Bearer api-test"}) as client:
                return client.post(f'/api/stories/{historical["id"]}/assessment/retry', json={"request_id": request_id})

        self.assertEqual(self.retry(historical).status_code, 409)
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(retry, range(2)))
        for response in responses:
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["revision"], 1)
        self.assertEqual(responses[0].json()["assessment"]["id"], responses[1].json()["assessment"]["id"])
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_assessments WHERE story_id=%s",
                                       (historical["id"],)).fetchone()["n"], 1)

    def test_terminal_uncertainty_inspection_and_request_replay_preserve_history(self):
        from test_assessment_adapter import response
        with connect() as db:
            story, automatic = self.queued(db)
        request = {"request_id": str(uuid4())}
        created = self.retry(story, json=request)
        self.assertEqual(created.status_code, 200, created.text)
        assessment_id = created.json()["assessment"]["id"]
        self.assertNotEqual(assessment_id, automatic["id"])
        with connect() as db:
            for choice in ("draftable", "non_draftable"):
                claim = a.claim_assessment(db)
                self.assertEqual(claim["id"], assessment_id)
                result = a.validate_assessment(response(choice, 0.32), a.DEFAULT_MODEL)
                a.finish_assessment(db, claim, result)
                db.execute("UPDATE newsletter_assessments SET available_at=now() WHERE id=%s", (assessment_id,))
            before = db.execute("SELECT * FROM newsletter_assessments WHERE id=%s", (assessment_id,)).fetchone()
            history = a.evaluation_history(db, assessment_id)
        self.assertEqual(self.retry(story).status_code, 409)
        replay = self.retry(story, json=request)
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(replay.json()["assessment"]["id"], assessment_id)
        self.assertTrue(replay.json()["assessment"]["terminal_hold"])
        self.assertFalse(replay.json()["assessment"]["retry_pending"])
        self.assertEqual(replay.json()["assessment"]["outcome"], "inconclusive")
        state = self.listed(story)["assessment"]
        self.assertEqual((state["status"], state["reason_code"], state["outcome"]),
                         ("inconclusive", "uncertainty", "inconclusive"))
        self.assertEqual(state["inconclusive_attempts"], 2)
        self.assertTrue(state["terminal_hold"])
        self.assertFalse(state["retry_pending"])
        self.assertFalse(state["eligible"])
        self.assertEqual([h["attempt"] for h in state["history"]], [1, 2])
        self.assertEqual(state["rubric_version"], a.RUBRIC_VERSION)
        self.assertEqual(self.api.get("/api/status").json()["assessment"]["counts"]["inconclusive"], 1)
        with connect() as db:
            self.assertEqual(db.execute("SELECT * FROM newsletter_assessments WHERE id=%s", (assessment_id,)).fetchone(), before)
            self.assertEqual(a.evaluation_history(db, assessment_id), history)
            self.assertIsNone(a.claim_assessment(db))
            db.execute("UPDATE newsletter_assessments SET status='failed',reason_code='provider_unavailable' WHERE id=%s",
                       (assessment_id,))
        self.assertEqual(self.retry(story).status_code, 409)
        newer = self.retry(story, json={"request_id": str(uuid4())})
        self.assertEqual(newer.status_code, 200, newer.text)
        self.assertNotEqual(newer.json()["assessment"]["id"], assessment_id)
        with connect() as db:
            claim = a.claim_assessment(db)
            self.assertEqual(claim["id"], newer.json()["assessment"]["id"])
            self.assertEqual(claim["inconclusive_attempts"], 0)
            a.finish_assessment(db, claim, supported())
        self.assertTrue(self.listed(story)["assessment"]["eligible"])
        replay = self.retry(story, json=request).json()["assessment"]
        self.assertEqual(replay["id"], assessment_id)
        self.assertEqual(replay["status"], "outdated")
        self.assertFalse(replay["eligible"])
        self.assertFalse(replay["retry_pending"])

    def test_delivered_pending_snapshot_refuses_new_request_but_replays_original(self):
        with connect() as db:
            story, original = self.queued(db)
            a.fail_assessment(db, a.claim_assessment(db))
            db.execute("""INSERT INTO newsletter_publications(story_id,integration_id,ghost_status,
                status,ghost_id,published_revision,delivered_at)
                VALUES (%s,%s,'draft','published',%s,1,now())""",
                (story["id"], uuid4(), "a" * 24))
        new = self.retry(story, json={"request_id": str(uuid4())})
        self.assertEqual(new.status_code, 409, new.text)
        self.assertEqual(self.retry(story).status_code, 409)
        replay = self.retry(story, json={"request_id": str(original["request_id"])})
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(replay.json()["assessment"]["id"], original["id"])
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_assessments").fetchone()["n"], 1)


if __name__ == "__main__":
    unittest.main()
