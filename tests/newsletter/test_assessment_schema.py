"""Real SQL checks: PYTHONPATH=backend TEST_DATABASE_URL=postgresql://... python -m
unittest discover -s tests/newsletter -p test_assessment_schema.py -v.
Only disposable schemas are mutated; no provider or normal worker is used.
"""

import hashlib
import json
import os
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from newsletter.db import activate_assessments, connect, enqueue_assessment, initialize


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required")
class AssessmentSchemaTests(unittest.TestCase):
    def setUp(self):
        self.schema = "assessment_schema_" + uuid4().hex
        self.env = patch.dict(os.environ, {
            "DATABASE_URL": os.environ["TEST_DATABASE_URL"],
            "PGOPTIONS": f"-c search_path={self.schema}",
            "GHOST_PUBLISHING_ENABLED": "false", "TYPESAFE_ENABLED": "false",
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as db:
            db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.addCleanup(self.drop_schema)
        initialize()

    def drop_schema(self):
        with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as db:
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))

    def story(self, db, *, review="pending"):
        source = uuid4()
        db.execute("""INSERT INTO newsletter_sources(id,title,url)
            VALUES (%s,'Saved source','https://example.com/news')""", (source,))
        job = db.execute("""INSERT INTO newsletter_jobs
            (source_id,snapshot_id,source_title,source_url,captured_at,raw_content,status)
            VALUES (%s,%s,'Saved source','https://example.com/news',now(),'Saved evidence','complete')
            RETURNING id""", (source, str(uuid4()))).fetchone()["id"]
        return db.execute("""INSERT INTO newsletter_stories
            (job_id,column_id,headline,body,review_status,created_at)
            SELECT %s,id,'Headline','Brief',%s,clock_timestamp()
            FROM newsletter_columns ORDER BY id LIMIT 1 RETURNING *""", (job, review)).fetchone()

    def enqueue(self, db, story, **kwargs):
        inputs = {"model": "jev-1.13.0", "rubric_version": "health-v1",
                  "source": {"text": "Saved evidence", "captured_at": "2026-10-10T00:00:00Z"},
                  "brief": {"headline": "Headline", "body": "Brief"},
                  "context": {"cutoff": "2026-10-10T01:00:00Z", "stories": [], "omitted": 0}}
        inputs.update(kwargs)
        return enqueue_assessment(db, story["id"], story["revision"], **inputs)

    def test_canonical_flag_controls_startup_activation(self):
        with patch.dict(os.environ, {"ASSESSMENT_ENABLED": "false", "TYPESAFE_ENABLED": "true"}):
            initialize()
        with connect() as db:
            self.assertIsNone(db.execute("SELECT assessment_activated_at FROM newsletter_state").fetchone()["assessment_activated_at"])
        with patch.dict(os.environ, {"ASSESSMENT_ENABLED": "true", "TYPESAFE_ENABLED": "false"}):
            initialize()
        with connect() as db:
            self.assertIsNotNone(db.execute("SELECT assessment_activated_at FROM newsletter_state").fetchone()["assessment_activated_at"])

    def test_fresh_schema_and_database_validation(self):
        with connect() as db:
            activate_assessments(db)
            story = self.story(db)
            row = self.enqueue(db, story)
            self.assertEqual(story["revision"], 1)
            self.assertEqual((row["status"], row["attempts"]), ("pending", 0))
            for name in ("claim_token", "lease_until", "fidelity_verdict", "overall_score", "result"):
                self.assertIsNone(row[name])
            for assignment in ("status='published'", "attempts=-1", "fidelity_confidence=1.1",
                               "evidence_score=5", "significance_score='NaN'", "updates_score=-1",
                               "fidelity_verdict='approve'", "status='complete'"):
                with self.subTest(assignment=assignment), self.assertRaises(psycopg.errors.CheckViolation):
                    db.execute("UPDATE newsletter_assessments SET " + assignment + " WHERE id=%s", (row["id"],))

    def test_existing_schema_concurrent_migration_preserves_publication(self):
        with connect() as db:
            story = self.story(db, review="approved")
            integration = uuid4()
            db.execute("""INSERT INTO newsletter_publications
                (story_id,integration_id,ghost_id,status,revision,published_revision,delivered_at)
                VALUES (%s,%s,'ghost-kept','published',3,3,now())""", (story["id"], integration))
            before = db.execute("SELECT * FROM newsletter_publications").fetchone()
            job = db.execute("SELECT * FROM newsletter_jobs").fetchone()
            db.execute("DROP TABLE newsletter_assessments")
            db.execute("ALTER TABLE newsletter_stories DROP COLUMN revision")
            db.execute("ALTER TABLE newsletter_state DROP COLUMN assessment_activated_at")
        barrier = Barrier(4)

        def migrate(_):
            barrier.wait(timeout=10)
            initialize()

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(migrate, range(4)))
        with connect() as db:
            self.assertEqual(db.execute("SELECT * FROM newsletter_publications").fetchone(), before)
            self.assertEqual(db.execute("SELECT * FROM newsletter_jobs").fetchone(), job)
            migrated = db.execute("SELECT * FROM newsletter_stories").fetchone()
            self.assertEqual((migrated["revision"], migrated["review_status"]), (1, "approved"))
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_assessments").fetchone()["n"], 0)

    def test_concurrent_fresh_startup_seeds_once(self):
        self.drop_schema()
        with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as db:
            db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        barrier = Barrier(4)

        def migrate(_):
            barrier.wait(timeout=10)
            initialize()

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(migrate, range(4)))
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_state").fetchone()["n"], 1)
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_columns").fetchone()["n"], 6)
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_assessments").fetchone()["n"], 0)

    def test_activation_persists_and_never_backfills_edited_history(self):
        with connect() as db:
            old = self.story(db)
            self.assertIsNone(self.enqueue(db, old))
        with patch.dict(os.environ, {"TYPESAFE_ENABLED": "true"}):
            initialize()
        with connect() as db:
            activated = db.execute("SELECT assessment_activated_at FROM newsletter_state").fetchone()
            old = db.execute("""UPDATE newsletter_stories SET revision=revision+1,body='Edited'
                WHERE id=%s RETURNING *""", (old["id"],)).fetchone()
            self.assertIsNone(self.enqueue(db, old))
            self.assertIsNotNone(self.enqueue(db, old, request_id=uuid4()))
            self.assertIsNotNone(self.enqueue(db, self.story(db)))
        initialize()  # disabling keeps the boundary and eligibility
        with patch.dict(os.environ, {"TYPESAFE_ENABLED": "true"}):
            initialize()
        with connect() as db:
            self.assertEqual(db.execute("SELECT assessment_activated_at FROM newsletter_state").fetchone(), activated)

    def test_idempotent_concurrent_enqueue_and_explicit_identity(self):
        with connect() as db:
            activate_assessments(db)
            story = self.story(db)
        barrier = Barrier(6)

        def enqueue(_):
            barrier.wait(timeout=10)
            with connect() as db:
                return self.enqueue(db, story)["id"]

        with ThreadPoolExecutor(max_workers=6) as pool:
            ids = list(pool.map(enqueue, range(6)))
        self.assertEqual(len(set(ids)), 1)
        request = uuid4()
        with connect() as db:
            original = self.enqueue(db, story)
            replay = self.enqueue(db, story, context={"stories": [{"id": 999}]})
            self.assertEqual(replay, original)
            encoded = json.dumps({key: original[key] for key in ("source", "brief", "context")},
                                 ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            self.assertEqual(original["input_hash"], hashlib.sha256(encoded.encode()).hexdigest())
            explicit = self.enqueue(db, story, request_id=request)
            self.assertNotEqual(explicit["id"], original["id"])
            self.assertEqual(self.enqueue(db, story, request_id=request)["id"], explicit["id"])
            self.assertNotEqual(self.enqueue(db, story, request_id=uuid4())["id"], explicit["id"])
            with self.assertRaises(ValueError):
                self.enqueue(db, self.story(db), request_id=request)
            self.assertNotEqual(self.enqueue(db, story, model="jev-1.14.0")["id"], original["id"])

    def test_revisions_retain_history_and_frozen_inputs(self):
        with connect() as db:
            activate_assessments(db)
            story = self.story(db)
            old = self.enqueue(db, story)
            for assignment in ("source='{}'::jsonb", "brief='{}'::jsonb", "context='{}'::jsonb",
                               "model='jev-1.14.0'", "story_revision=2", "input_hash=repeat('0',64)"):
                with self.subTest(assignment=assignment), self.assertRaises(psycopg.errors.RaiseException):
                    db.execute("UPDATE newsletter_assessments SET " + assignment + " WHERE id=%s", (old["id"],))
            revised = db.execute("""UPDATE newsletter_stories SET revision=revision+1,body='Correction'
                WHERE id=%s RETURNING *""", (story["id"],)).fetchone()
            self.assertIsNone(self.enqueue(db, story))
            new = self.enqueue(db, revised, brief={"headline": "Headline", "body": "Correction"})
            self.assertNotEqual(old["id"], new["id"])
            self.assertEqual(db.execute("SELECT * FROM newsletter_assessments WHERE id=%s", (old["id"],)).fetchone(), old)
            db.execute("UPDATE newsletter_stories SET review_status='approved' WHERE id=%s", (story["id"],))
            self.assertIsNone(self.enqueue(db, revised, request_id=uuid4()))
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_publications").fetchone()["n"], 0)

    def test_results_survive_process_recreation_and_initialize(self):
        with connect() as db:
            activate_assessments(db)
            story = self.story(db)
            row = self.enqueue(db, story)
            token = uuid4()
            db.execute("""UPDATE newsletter_assessments SET status='processing',attempts=1,
                claim_token=%s,lease_until=now()+interval '5 minutes' WHERE id=%s""", (token, row["id"]))
            result = {"fidelity": {"choice": "supported", "confidence": 0.9},
                      "scores": {"evidence": {"score": 4}, "significance": {"score": 3}, "updates": {"score": 2}}}
            saved = db.execute("""UPDATE newsletter_assessments SET status='complete',claim_token=NULL,
                lease_until=NULL,fidelity_verdict='supported',fidelity_confidence=0.9,
                evidence_score=4,significance_score=3,updates_score=2,eligible=true,
                result=%s,completed_at=clock_timestamp() WHERE id=%s RETURNING *""",
                (Jsonb(result), row["id"])).fetchone()
            self.assertAlmostEqual(saved["overall_score"], 78.75)
        subprocess.run([sys.executable, "-c", """
from newsletter.db import connect, initialize
initialize()
with connect() as db:
    row = db.execute('SELECT * FROM newsletter_assessments').fetchone()
    assert row['status'] == 'complete' and row['overall_score'] == 78.75
    assert row['result']['fidelity']['choice'] == 'supported'
    assert row['model'] == 'jev-1.13.0' and row['rubric_version'] == 'health-v1'
"""], check=True, timeout=30)
        with connect() as db:
            self.assertEqual(db.execute("SELECT * FROM newsletter_assessments WHERE id=%s", (row["id"],)).fetchone(), saved)


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL required")
class LegacyAssessmentSchemaTests(unittest.TestCase):
    def setUp(self):
        self.schema = "legacy_assessment_" + uuid4().hex
        self.env = patch.dict(os.environ, {
            "DATABASE_URL": os.environ["TEST_DATABASE_URL"],
            "PGOPTIONS": f"-c search_path={self.schema}",
            "GHOST_PUBLISHING_ENABLED": "false", "TYPESAFE_ENABLED": "false",
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as db:
            db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
            db.execute("""CREATE TABLE newsletter_state (
                id integer PRIMARY KEY CHECK (id = 1), last_sync timestamptz, sync_error text);
                INSERT INTO newsletter_state(id,last_sync) VALUES (1,'2026-10-01T00:00:00Z');
                CREATE TABLE newsletter_editions (id bigserial PRIMARY KEY);
                CREATE TABLE newsletter_assessments (
                    edition_id bigint NOT NULL REFERENCES newsletter_editions(id),
                    story_id bigint NOT NULL, assessment jsonb, assessed_at timestamptz,
                    selected_rank integer, PRIMARY KEY (edition_id,story_id));""")
        self.addCleanup(self.drop_schema)

    def drop_schema(self):
        with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as db:
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))

    def test_legacy_edition_assessments_are_preserved_before_current_schema(self):
        initialize()
        with connect() as db:
            self.assertIsNotNone(db.execute("SELECT last_sync FROM newsletter_state WHERE id=1").fetchone()["last_sync"])
            self.assertEqual(db.execute("SELECT count(*) AS n FROM newsletter_legacy_assessments").fetchone()["n"], 0)
            self.assertIsNotNone(db.execute("SELECT request_id FROM newsletter_assessments LIMIT 1").description)


if __name__ == "__main__":
    unittest.main()
