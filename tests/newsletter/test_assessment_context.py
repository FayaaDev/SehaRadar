"""Bounded saved context, using disposable schemas from the schema checks."""
import hashlib
import json
import os
import unittest
from datetime import timedelta
from unittest.mock import Mock
from uuid import uuid4

import test_assessment_schema as schema_checks
from newsletter.assessment import BRIEF_BYTES, CONTEXT_BYTES, SOURCE_BYTES, _bytes, freeze_assessment
from newsletter.db import activate_assessments, connect


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required")
class AssessmentContextTests(unittest.TestCase):
    setUp = schema_checks.AssessmentSchemaTests.setUp
    drop_schema = schema_checks.AssessmentSchemaTests.drop_schema
    story = schema_checks.AssessmentSchemaTests.story

    def test_exact_window_boundaries_ties_and_deterministic_prefix(self):
        with connect() as db:
            activate_assessments(db)
            cutoff = db.execute("SELECT clock_timestamp() AS cutoff").fetchone()["cutoff"]
            start = cutoff - timedelta(days=14)
            candidates = []
            for date in (start - timedelta(microseconds=1), start, cutoff,
                         cutoff, cutoff + timedelta(microseconds=1)):
                story = self.story(db)
                db.execute("UPDATE newsletter_stories SET created_at=%s WHERE id=%s", (date, story["id"]))
                candidates.append(story["id"])
            candidate = self.story(db)
            frozen_db = Mock(wraps=db)
            frozen_db.execute.side_effect = lambda query, *args: (
                Mock(fetchone=lambda: {"cutoff": cutoff}) if query == "SELECT clock_timestamp() AS cutoff"
                else db.execute(query, *args))
            first = freeze_assessment(frozen_db, candidate["id"], request_id=uuid4())
            second = freeze_assessment(frozen_db, candidate["id"], request_id=uuid4())
            self.assertEqual([e["id"] for e in first["context"]["stories"]],
                             [candidates[3], candidates[2], candidates[1]])
            self.assertEqual(first["context"], second["context"])
            self.assertEqual(first["input_hash"], second["input_hash"])
            # A too-large newest entry omits the entire suffix, including small older entries.
            db.execute("UPDATE newsletter_stories SET body=%s WHERE id=%s",
                       ("ص" * CONTEXT_BYTES, candidates[3]))
            omitted = freeze_assessment(frozen_db, candidate["id"], request_id=uuid4())["context"]
            self.assertEqual(omitted["stories"], [])
            self.assertEqual(omitted["omitted"], 3)
            self.assertEqual(omitted["coverage_status"], "unknown")
            self.assertLessEqual(_bytes(omitted), CONTEXT_BYTES)

    def test_states_window_self_and_frozen_replay(self):
        with connect() as db:
            activate_assessments(db)
            approved = self.story(db, review="approved")
            pending = self.story(db)
            self.story(db, review="rejected")
            old = self.story(db)
            db.execute("UPDATE newsletter_stories SET created_at=now()-interval '15 days' WHERE id=%s", (old["id"],))
            candidate = self.story(db)
            first = freeze_assessment(db, candidate["id"])
            entries = first["context"]["stories"]
            self.assertEqual([e["id"] for e in entries], [pending["id"], approved["id"]])
            self.assertEqual([e["editorial_state"] for e in entries], ["pending", "approved"])
            self.story(db)
            db.execute("UPDATE newsletter_jobs SET raw_content='Changed source'")
            self.assertEqual(freeze_assessment(db, candidate["id"]), first)
            serialized = json.dumps({k: first[k] for k in ("source", "brief", "context")},
                                    ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            self.assertEqual(first["input_hash"], hashlib.sha256(serialized.encode()).hexdigest())

    def test_utf8_budgets_omissions_and_missing_evidence(self):
        with connect() as db:
            activate_assessments(db)
            for _ in range(8):
                story = self.story(db, review="approved")
                db.execute("UPDATE newsletter_stories SET body=%s WHERE id=%s", ("ص" * 2000, story["id"]))
            candidate = self.story(db)
            row = freeze_assessment(db, candidate["id"])
            self.assertGreater(row["context"]["omitted"], 0)
            self.assertEqual(row["context"]["coverage_status"], "partial")
            self.assertLessEqual(_bytes(row["context"]), CONTEXT_BYTES)
            self.assertTrue(all(e["body"] == "ص" * 2000 for e in row["context"]["stories"]))
            for text, reason in [("ص" * SOURCE_BYTES, "oversized_source"), ("  ", "missing_source")]:
                other = self.story(db)
                db.execute("UPDATE newsletter_jobs SET raw_content=%s WHERE id=%s", (text, other["job_id"]))
                saved = freeze_assessment(db, other["id"])
                self.assertEqual(saved["source"]["evidence_status"], reason)
                self.assertNotIn("text", saved["source"])
                self.assertLessEqual(_bytes(saved["source"]), SOURCE_BYTES)
            other = self.story(db)
            db.execute("UPDATE newsletter_stories SET body=%s WHERE id=%s", ("ص" * BRIEF_BYTES, other["id"]))
            self.assertEqual(freeze_assessment(db, other["id"])["brief"]["evidence_status"], "oversized_brief")

    def test_repeated_event_and_material_update_are_supplied_verbatim(self):
        with connect() as db:
            activate_assessments(db)
            previous = self.story(db, review="approved")
            db.execute("UPDATE newsletter_stories SET body='10 confirmed cases' WHERE id=%s", (previous["id"],))
            for body in ("10 confirmed cases", "20 confirmed cases; new guidance"):
                story = self.story(db)
                db.execute("UPDATE newsletter_stories SET body=%s WHERE id=%s", (body, story["id"]))
                saved = freeze_assessment(db, story["id"])
                self.assertEqual(saved["brief"]["body"], body)
                self.assertEqual(next(e for e in saved["context"]["stories"] if e["id"] == previous["id"])["body"],
                                 "10 confirmed cases")

    def test_escaped_bytes_and_future_coverage_are_not_silently_truncated(self):
        with connect() as db:
            activate_assessments(db)
            future = self.story(db)
            db.execute("UPDATE newsletter_stories SET created_at=now()+interval '1 day' WHERE id=%s", (future["id"],))
            candidate = self.story(db)
            # JSON escaping, not character count, determines the frozen budget.
            text = '\\"\n' * (SOURCE_BYTES // 5)
            self.assertLess(len(text.encode()), SOURCE_BYTES)
            db.execute("UPDATE newsletter_jobs SET raw_content=%s WHERE id=%s", (text, candidate["job_id"]))
            row = freeze_assessment(db, candidate["id"])
            self.assertEqual(row["source"]["evidence_status"], "oversized_source")
            self.assertEqual(row["context"]["stories"], [])
            self.assertEqual(row["context"]["coverage_status"], "unknown")
