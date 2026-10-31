"""Run in epinews-smoke; SQL checks use a disposable TEST_DATABASE_URL schema."""

import json
import os
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from newsletter import monitoring_events as m


def event(**changes):
    return {"schema_version": 1, "event_id": str(uuid4()), "occurred_at": "2026-10-22T12:00:00Z",
            "component": "postgres", "operation": "read_probe", "operation_id": "probe-1",
            "attempt_id": "attempt-1", "kind": "outcome", "outcome": "failure", "severity": "error",
            "code": "unavailable", "summary": "Database probe failed", "scope": {"kind": "dependency", "id": "postgres"},
            "instance_id": "monitor-1", "version": None, "references": {},
            "retry": {"state": "unknown", "attempt": None, "next_at": None}, "detail": {}, **changes}


class ValidationTests(unittest.TestCase):
    def test_explicit_loop_fields_are_typed_and_closed(self):
        detail = {key: "2026-10-22T12:00:00Z" for key in
                  ("heartbeat_at", "last_pass_at", "last_success_at", "last_progress_at",
                   "next_due_at", "lease_expires_at", "completed_deadline")}
        detail.update(execution_state="not_due", eligible_count=3)
        self.assertEqual(m.validate_event(event(detail=detail))["detail"], detail)
        for invalid in ({"execution_state": "secret"}, {"execution_state": []},
                        {"completed_deadline": "yesterday"}, {"eligible_count": True},
                        {"raw_state": "private"}):
            with self.subTest(detail=invalid), self.assertRaises(ValueError):
                m.validate_event(event(detail=invalid))

    def test_normalization_is_detached_and_equivalent(self):
        original = event(occurred_at="2026-10-22T15:00:00+03:00")
        normalized = m.validate_event(original)
        self.assertEqual(normalized["occurred_at"], "2026-10-22T12:00:00Z")
        self.assertEqual(m.validate_event(normalized), normalized)
        normalized["retry"]["state"] = "held"
        self.assertEqual(original["retry"]["state"], "unknown")

    def test_unknown_fields_and_unsafe_nested_values(self):
        cases = [event(headers={}), event(detail={"body": "private"}),
                 event(references={"url": "https://private.test"}),
                 event(references={"job_id": 1}), event(component="https://private.test?q=secret"),
                 event(detail={"frames": [{"module": "/private/path", "function": "run", "line": 1}]}),
                 event(references={"evidence": {"table": "pg_authid", "key": {"id": "1"}}}),
                 event(references={"evidence": {"table": "newsletter_events", "key": {"id": "1", "body": "private"}}}),
                 event(scope={"kind": "job", "id": "1", "extra": 1}), event(summary="bad\nline")]
        for value in cases:
            with self.subTest(value=value), self.assertRaises(ValueError):
                m.validate_event(value)

    def test_timestamp_and_numeric_boundaries(self):
        for stamp in ("2026-10-22", "2026-10-22T12:00:00", "2026-02-30T12:00:00Z", "2026-10-22 12:00:00Z"):
            with self.subTest(stamp=stamp), self.assertRaises(ValueError):
                m.validate_event(event(occurred_at=stamp))
        for detail in ({"http_status": True}, {"http_status": 600}, {"duration_ms": float("nan")},
                       {"duration_ms": -1}, {"duration_ms": 10**400}, {"dropped_events": 1.2}, {"due_at": "today"}):
            with self.subTest(detail=detail), self.assertRaises(ValueError):
                m.validate_event(event(detail=detail))
        with self.assertRaises(ValueError):
            m.validate_event(event(schema_version=True))

    def test_invalid_batches_and_cursors_fail_before_database_use(self):
        for batch in ([event()] * 101, {}, [event(), {}]):
            with self.assertRaises(ValueError):
                m.ingest_events(None, batch)
        for cursor in ([], {"unexpected": 1}, {"newsletter_events": True},
                       {"newsletter_source_assessment_attempts": ["naive", 1, 1]}):
            with self.assertRaises(ValueError):
                m.read_canonical(None, cursor=cursor, limit=100)
        for limit in (0, 101, True):
            with self.assertRaises(ValueError):
                m.read_canonical(None, cursor=None, limit=limit)

    def test_size_and_frame_bounds(self):
        for value in (event(summary="x" * 513), event(event_id="x" * 201),
                      event(detail={"frames": [{"module": "m", "function": "f", "line": 1}] * 21}),
                      event(detail={"frames": [{"module": "m" * 200, "function": "f" * 200, "line": 1}] * 20})):
            with self.assertRaises(ValueError):
                m.validate_event(value)

    def test_redaction_and_log_has_no_raw_exception(self):
        with patch.dict(os.environ, {"TEST_API_KEY": "credential-123"}):
            value = event(summary="Failed credential-123 Bearer abc https://private.test?q=foo token=bar")
            with patch.object(m, "connect", side_effect=RuntimeError("raw-secret")), self.assertLogs(m.LOGGER, level="WARNING") as logs:
                self.assertEqual(m.record_event(value), "logged")
            output = "".join(logs.output)
            for secret in ("credential-123", "abc", "private.test", "foo", "bar", "raw-secret"):
                self.assertNotIn(secret, output)
            with self.assertRaises(ValueError):
                m.validate_event(event(operation_id="credential-123"))
        with patch.object(m.LOGGER, "warning", side_effect=OSError), patch.object(m, "connect", side_effect=OSError):
            self.assertEqual(m.record_event(event()), "dropped")
        self.assertEqual(m.record_event({}), "dropped")

    def test_canonical_identity_outcomes_and_no_payload_copy(self):
        row = {"assessment_id": 12, "attempt": 1, "completed_at": datetime.now(timezone.utc),
               "job_id": 3, "outcome": "failed", "diagnostics": {"body": "SECRET"}}
        failure = m._canonical_event(m.CANONICAL_TABLES[0], row)
        self.assertEqual(failure, m._canonical_event(m.CANONICAL_TABLES[0], row))
        self.assertEqual(failure["references"]["evidence"]["key"], {"assessment_id": "12", "attempt": "1"})
        success = m._canonical_event(m.CANONICAL_TABLES[0], {**row, "attempt": 2, "outcome": "eligible"})
        self.assertNotEqual(failure["event_id"], success["event_id"])
        self.assertNotEqual(failure["attempt_id"], success["attempt_id"])
        self.assertNotIn("SECRET", json.dumps(failure))
        superseded = m._canonical_event(m.CANONICAL_TABLES[0], {**row, "reason_code": "superseded"})
        self.assertEqual(superseded["outcome"], "expected")
        recovered = m._canonical_event("newsletter_events", {"id": 5, "job_id": 3, "attempt": 1,
            "revision": None, "event": "generation_recovered", "created_at": row["completed_at"]})
        self.assertEqual(recovered["outcome"], "expected")
        self.assertEqual(recovered["retry"]["state"], "unknown")

    def test_dedicated_connection_has_monitoring_only_budgets(self):
        with patch.dict(os.environ, {"DATABASE_URL": "postgresql://unused"}), patch.object(m.psycopg, "connect") as connect:
            m.connect()
        self.assertEqual(connect.call_args.kwargs["connect_timeout"], 2)
        self.assertEqual(connect.call_args.kwargs["options"], "-c statement_timeout=500 -c lock_timeout=100")

    def test_provider_scope_uses_frozen_model_and_one_occurrence_per_attempt(self):
        from newsletter import monitor
        now = datetime.now(timezone.utc)
        rows = [{"assessment_id": job + 10, "job_id": job, "attempt": 1,
                 "completed_at": now - timedelta(seconds=3-job), "outcome": "failed",
                 "reason_code": "timeout", "model": "jev-1.13.0",
                 "diagnostics": {"body": "SECRET", "provider": "https://secret.test"}}
                for job in range(1, 4)]
        events = [m._canonical_event(m.CANONICAL_TABLES[0], row) for row in rows]
        self.assertEqual({e["scope"]["id"] for e in events}, {"typesafe:jev-1.13.0"})
        self.assertEqual({e["references"]["job_id"] for e in events}, {"1", "2", "3"})
        self.assertEqual(len({e["attempt_id"] for e in events}), 3)
        self.assertNotIn("SECRET", json.dumps(events))
        self.assertNotIn("https://", json.dumps(events))
        with tempfile.TemporaryDirectory() as directory:
            db = monitor.open_spool(directory + "/monitor.db")
            try:
                for item in events:
                    self.assertEqual(monitor.accept_event(db, item), "stored")
                    self.assertEqual(monitor.accept_event(db, item), "duplicate")
                monitor.collect_once(db, now=now, probes={}, canonical_reader=None)
                incidents = [json.loads(r[0]) for r in db.execute("SELECT payload FROM projections WHERE kind='incidents'")]
                self.assertEqual(len(incidents), 1)
                self.assertEqual(incidents[0]["attempt_count"], 3)
                self.assertIsNotNone(incidents[0]["qualified_at"])
            finally:
                db.close()
        for reason in ("provider_unconfigured", "saved_input_unavailable", "lease_expired", "superseded", "unknown"):
            value = m._canonical_event(m.CANONICAL_TABLES[0], {**rows[0], "reason_code": reason})
            self.assertEqual(value["scope"]["kind"], "job")
        other_model = m._canonical_event(m.CANONICAL_TABLES[0], {**rows[0], "model": "jev-1.14.0"})
        self.assertNotEqual(other_model["scope"], events[0]["scope"])


@unittest.skipUnless(os.environ.get("TEST_DATABASE_URL"), "SQL unavailable: pending isolated smoke integration")
class SQLTests(unittest.TestCase):
    def setUp(self):
        self.schema = "monitoring_test_" + uuid4().hex
        self.admin = psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True)
        self.admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.addCleanup(self.cleanup)
        self.db = self.connection()
        self.addCleanup(self.db.close)
        m.initialize_schema(self.db)
        # Exact adapter columns; no workflow setup or provider calls needed.
        self.db.execute("""CREATE TABLE newsletter_events (
            id bigserial PRIMARY KEY,job_id bigint,created_at timestamptz DEFAULT clock_timestamp(),
            event text,attempt integer,revision bigint,detail text);
            CREATE TABLE newsletter_source_assessments(id bigint PRIMARY KEY,job_id bigint,model text DEFAULT 'jev-1.13.0');
            CREATE TABLE newsletter_source_assessment_attempts (
            assessment_id bigint,attempt integer,completed_at timestamptz DEFAULT clock_timestamp(),
            outcome text,reason_code text,diagnostics jsonb,PRIMARY KEY(assessment_id,attempt));
            CREATE TABLE business(value integer)""")

    def connection(self):
        return psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True, row_factory=dict_row,
                               options="-c search_path=" + self.schema)

    def cleanup(self):
        self.admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))
        self.admin.close()

    def count(self):
        return self.db.execute("SELECT count(*) AS n FROM newsletter_monitoring_events").fetchone()["n"]

    def test_ingested_index_initialization_is_idempotent_and_preserves_data_and_budgets(self):
        value = event()
        with self.db.transaction():
            m.ingest_events(self.db, [value])
        indexes = self.db.execute("""SELECT indexrelid,indisvalid,indisready,
            pg_get_indexdef(indexrelid) AS definition FROM pg_index
            WHERE indrelid='newsletter_monitoring_events'::regclass ORDER BY indexrelid""").fetchall()
        ingested = next(index for index in indexes
                        if "newsletter_monitoring_events_ingested" in index["definition"])
        self.assertTrue(ingested["indisvalid"])
        self.assertTrue(ingested["indisready"])
        self.assertIn("USING btree (ingested_at, event_id)", ingested["definition"])
        with self.db.transaction():
            self.db.execute("SET LOCAL statement_timeout='7s'")
            self.db.execute("SET LOCAL lock_timeout='3s'")
            previous = self.settings()
            for _ in range(2):
                m.initialize_schema(self.db)
                self.assertEqual(self.settings(), previous)
        self.assertEqual(self.db.execute("""SELECT indexrelid,indisvalid,indisready,
            pg_get_indexdef(indexrelid) AS definition FROM pg_index
            WHERE indrelid='newsletter_monitoring_events'::regclass ORDER BY indexrelid""").fetchall(), indexes)
        self.assertEqual(self.db.execute("SELECT envelope FROM newsletter_monitoring_events").fetchall(),
                         [{"envelope": value}])

    def test_ingested_index_avoids_full_scan_and_sort_for_both_cursor_directions(self):
        self.db.execute("DROP INDEX newsletter_monitoring_events_ingested")
        # Tied ingestion times exercise event_id ordering independently of occurred_at.
        self.db.execute("""INSERT INTO newsletter_monitoring_events(event_id,occurred_at,ingested_at,envelope)
            SELECT lpad(n::text,8,'0'), timestamptz '2026-10-22T00:00:00Z' - n * interval '1 second',
                timestamptz '2026-10-22T00:00:00Z' + (n / 10) * interval '1 second',
                jsonb_build_object('padding',repeat('x',256))
            FROM generate_series(1,20000) n""")
        self.db.execute("ANALYZE newsletter_monitoring_events")
        newest = """SELECT ingested_at,event_id FROM newsletter_monitoring_events
            ORDER BY ingested_at DESC,event_id DESC LIMIT 1"""
        forward = """SELECT ingested_at,event_id,envelope FROM newsletter_monitoring_events
            WHERE (ingested_at,event_id)>(%s,%s) ORDER BY ingested_at,event_id LIMIT %s"""
        position = ("2026-10-22T00:33:19Z", "00019995", 50)
        queries = [(newest, (), "Backward"), (forward, position, "Forward")]
        before = []
        for query, params, _ in queries:
            before.append((self.db.execute(query, params).fetchall(),
                self.db.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query,
                                params).fetchone()["QUERY PLAN"][0]["Plan"]))
        m.initialize_schema(self.db)
        for (query, params, direction), (rows, baseline) in zip(queries, before):
            with self.subTest(direction=direction):
                self.assertEqual(self.db.execute(query, params).fetchall(), rows)
                plan = self.db.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query,
                                       params).fetchone()["QUERY PLAN"][0]["Plan"]
                self.assertEqual(plan["Node Type"], "Limit")
                scan = plan["Plans"][0]
                self.assertIn(scan["Node Type"], ("Index Scan", "Index Only Scan"))
                self.assertEqual(scan["Index Name"], "newsletter_monitoring_events_ingested")
                self.assertEqual(scan["Scan Direction"], direction)
                if direction == "Forward":
                    self.assertIn("Index Cond", scan)
                self.assertLess(plan["Shared Hit Blocks"] + plan["Shared Read Blocks"],
                                baseline["Shared Hit Blocks"] + baseline["Shared Read Blocks"])
        self.assertEqual(before[0][0][0]["event_id"], "00020000")
        self.assertEqual([row["event_id"] for row in before[1][0]],
                         [f"{n:08d}" for n in range(19996, 20001)])

    def test_replay_conflict_atomic_batch_and_caller_rollback(self):
        first = event()
        with self.db.transaction():
            self.assertEqual(m.ingest_events(self.db, [first, first]), [first["event_id"]] * 2)
        self.assertEqual(self.count(), 1)
        with self.db.transaction():
            self.db.execute("INSERT INTO business VALUES (1)")
            with self.assertRaises(ValueError):
                m.ingest_events(self.db, [event(), {**first, "summary": "Different"}])
        self.assertEqual(self.count(), 1)
        self.assertEqual(self.db.execute("SELECT count(*) AS n FROM business").fetchone()["n"], 1)
        self.assertEqual(len(m.ingest_events(self.db, [event()])), 1)
        self.db.rollback()
        self.assertEqual(self.count(), 1)

    def test_record_savepoint_failure_and_no_false_success_log(self):
        first = event()
        with self.db.transaction():
            self.assertEqual(m.record_event(first, conn=self.db), "persisted")
            self.assertEqual(m.record_event(first, conn=self.db), "duplicate")
        with self.db.transaction():
            self.db.execute("INSERT INTO business VALUES (2)")
            self.db.execute("ALTER TABLE newsletter_monitoring_events RENAME TO unavailable")
            with self.assertLogs(m.LOGGER, level="WARNING"):
                self.assertEqual(m.record_event(event(), conn=self.db), "logged")
            with patch.object(m.LOGGER, "warning") as log:
                self.assertEqual(m.record_event(event(outcome="success"), conn=self.db), "dropped")
                log.assert_not_called()
            self.db.execute("ALTER TABLE unavailable RENAME TO newsletter_monitoring_events")
        self.assertEqual(self.db.execute("SELECT count(*) AS n FROM business").fetchone()["n"], 1)
        m.record_event(event(outcome="success"), conn=self.db)
        self.db.rollback()
        self.assertEqual(self.count(), 1)

    def test_concurrent_initialization_and_replay(self):
        self.db.execute("DROP TABLE newsletter_monitoring_events,newsletter_monitoring_watermarks")
        value = event()
        def write(_):
            with self.connection() as conn:
                m.initialize_schema(conn)
                with conn.transaction():
                    return m.record_event(value, conn=conn)
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(write, range(2))), ["persisted", "duplicate"])
        self.assertEqual(self.count(), 1)

    def test_activation_pagination_attempts_and_retained_failures(self):
        self.db.execute("INSERT INTO newsletter_events(job_id,event) VALUES (3,'generation_failed')")
        self.db.execute("INSERT INTO newsletter_source_assessments(id,job_id) VALUES (12,3)")
        with self.db.transaction():
            baseline = m.read_canonical(self.db, cursor=None, limit=1)
        self.assertEqual(baseline["events"], [])
        self.db.execute("""INSERT INTO newsletter_source_assessment_attempts(assessment_id,attempt,outcome,diagnostics)
            VALUES (12,1,'failed','{"body":"SECRET"}'),(12,2,'eligible','{}')""")
        self.db.execute("INSERT INTO newsletter_events(job_id,event,attempt) VALUES (3,'generation_completed',1)")
        cursor, collected = baseline["next_cursor"], []
        for _ in range(4):
            with self.db.transaction():
                page = m.read_canonical(self.db, cursor=cursor, limit=1)
            self.assertFalse(page["coverage"]["missing_components"])
            self.assertLessEqual(len(page["events"]), 1)
            collected.extend(page["events"])
            cursor = page["next_cursor"]
        self.assertEqual([e["outcome"] for e in collected], ["failure", "success", "success"])
        self.assertEqual(len({e["event_id"] for e in collected}), 3)
        with self.db.transaction():
            replay = m.read_canonical(self.db, cursor=baseline["next_cursor"], limit=100)
        self.assertEqual(replay["events"], collected)
        self.assertNotIn("SECRET", json.dumps(collected))

    def test_partial_coverage_does_not_abort_caller(self):
        self.db.execute("DROP TABLE newsletter_source_assessment_attempts")
        with self.db.transaction():
            page = m.read_canonical(self.db, cursor=None, limit=100)
            self.db.execute("INSERT INTO business VALUES (3)")
        self.assertIn(m.CANONICAL_TABLES[0], page["coverage"]["missing_components"])
        self.assertEqual(page["coverage"]["host_loss"], "unavailable")
        self.assertFalse(page["coverage"]["complete_history"])
        self.assertTrue(page["coverage"]["gaps"])

    def settings(self):
        return self.db.execute("SELECT current_setting('statement_timeout') AS statement_timeout, "
                               "current_setting('lock_timeout') AS lock_timeout").fetchone()

    def test_monitoring_table_lock_is_bounded_and_business_commit_survives(self):
        with self.connection() as blocker, blocker.transaction():
            blocker.execute("LOCK newsletter_monitoring_events IN ACCESS EXCLUSIVE MODE")
            with self.db.transaction():
                self.db.execute("SET LOCAL statement_timeout='7s'")
                self.db.execute("SET LOCAL lock_timeout='3s'")
                previous = self.settings()
                self.db.execute("INSERT INTO business VALUES (4)")
                start = time.monotonic()
                with self.assertLogs(m.LOGGER, level="WARNING"):
                    self.assertEqual(m.record_event(event(), conn=self.db), "logged")
                self.assertLess(time.monotonic() - start, 1.5)
                self.assertEqual(self.settings(), previous)
                self.db.execute("INSERT INTO business VALUES (5)")
        self.assertEqual(self.db.execute("SELECT count(*) AS n FROM business").fetchone()["n"], 2)
        with self.db.transaction():
            self.db.execute("SET LOCAL statement_timeout='7s'")
            self.db.execute("SET LOCAL lock_timeout='3s'")
            previous = self.settings()
            self.assertEqual(m.record_event(event(), conn=self.db), "persisted")
            self.assertEqual(self.settings(), previous)

    def test_slow_monitoring_statement_is_bounded_without_business_rollback(self):
        self.db.execute("""CREATE FUNCTION slow_monitoring() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN PERFORM pg_sleep(5); RETURN NEW; END $$;
            CREATE TRIGGER slow_monitoring BEFORE INSERT ON newsletter_monitoring_events
            FOR EACH ROW EXECUTE FUNCTION slow_monitoring()""")
        with self.db.transaction():
            self.db.execute("SET LOCAL statement_timeout='7s'")
            self.db.execute("SET LOCAL lock_timeout='3s'")
            previous = self.settings()
            self.db.execute("INSERT INTO business VALUES (6)")
            start = time.monotonic()
            with patch.object(m.LOGGER, "warning") as log:
                self.assertEqual(m.record_event(event(outcome="success"), conn=self.db), "dropped")
                log.assert_not_called()
            self.assertLess(time.monotonic() - start, 1.5)
            self.assertEqual(self.settings(), previous)
        self.assertEqual(self.db.execute("SELECT count(*) AS n FROM business").fetchone()["n"], 1)

    def test_canonical_table_and_advisory_locks_have_bounded_partial_coverage(self):
        for lock in ("LOCK newsletter_events IN ACCESS EXCLUSIVE MODE", "SELECT pg_advisory_xact_lock(710341)"):
            with self.subTest(lock=lock), self.connection() as blocker, blocker.transaction():
                blocker.execute(lock)
                with self.db.transaction():
                    self.db.execute("SET LOCAL statement_timeout='7s'")
                    self.db.execute("SET LOCAL lock_timeout='3s'")
                    previous = self.settings()
                    self.db.execute("INSERT INTO business VALUES (7)")
                    start = time.monotonic()
                    page = m.read_canonical(self.db, cursor=None, limit=100)
                    self.assertLess(time.monotonic() - start, 1.5)
                    self.assertIn("newsletter_events", page["coverage"]["missing_components"])
                    self.assertEqual(self.settings(), previous)
        self.assertEqual(self.db.execute("SELECT count(*) AS n FROM business").fetchone()["n"], 2)

    def test_actual_canonical_writer_details_are_classified_without_mutable_outbox(self):
        from newsletter.db import record_event
        with self.db.transaction():
            baseline = m.read_canonical(self.db, cursor=None, limit=100)
        cases = [("publication_blocked", "source_freshness", "expected"),
                 ("publication_blocked", "ghost_revision_unconfirmed", "uncertain"),
                 ("publication_blocked", "assessment_inconclusive", "attention"),
                 ("publication_blocked", "jev_non_draftable", "attention"),
                 ("publication_blocked", None, "attention"),
                 ("publication_failed", "ghost_error", "failure"),
                 ("publication_published", "ghost_reconciled", "success")]
        with self.db.transaction():
            for transition, detail, _ in cases:
                record_event(self.db, 3, transition, attempt=1, revision=2, detail=detail)
        with self.db.transaction():
            previous = self.settings()
            page = m.read_canonical(self.db, cursor=baseline["next_cursor"], limit=100)
            self.assertEqual(self.settings(), previous)
        self.assertEqual([e["outcome"] for e in page["events"]], [case[2] for case in cases])
        self.assertEqual(page["events"][1]["code"], "ghost_revision_unconfirmed")
        # Generic ghost_error never proves an ambiguous historical write.
        self.assertEqual(page["events"][5]["code"], "publication_failed")
        self.assertFalse(page["coverage"]["missing_components"])

    def test_unconfirmed_boundary_reuses_original_attempt_not_later_same_revision_write(self):
        from newsletter import monitor
        from newsletter.db import record_event
        from newsletter.monitoring_observations import observe
        with self.db.transaction():
            baseline = m.read_canonical(self.db, cursor=None, limit=100)
            record_event(self.db, 3, "publication_write_started", attempt=1, revision=2)
            record_event(self.db, 3, "publication_failed", attempt=1, revision=2, detail="ghost_error")
            record_event(self.db, 3, "publication_write_started", attempt=2, revision=2)
            write_id = self.db.execute("SELECT max(id) AS id FROM newsletter_events").fetchone()["id"]
            operation_id = "publication-write:" + str(write_id)
            attempt_id = str(uuid4())
            self.assertEqual(observe("publication", "publication", "uncertain", conn=self.db,
                code="ghost_write_unconfirmed", operation_id=operation_id, attempt_id=attempt_id,
                scope={"kind": "job", "id": "3"}, references={"job_id": 3, "revision": 2,
                    "evidence": {"table": "newsletter_events", "key": {"id": str(write_id)}}}), "persisted")
            record_event(self.db, 3, "publication_blocked", attempt=3, revision=2, detail="ghost_revision_unconfirmed")
            # A later same-revision barrier must not change historical identity.
            record_event(self.db, 3, "publication_write_started", attempt=4, revision=2)
        with self.db.transaction():
            page = m.read_canonical(self.db, cursor=baseline["next_cursor"], limit=100)
        self.assertFalse(page["coverage"]["missing_components"])
        blocked = next(e for e in page["events"] if e["event_id"].endswith(":publication_blocked"))
        original = self.db.execute("SELECT envelope FROM newsletter_monitoring_events").fetchone()["envelope"]
        for field in ("operation_id", "attempt_id", "code", "scope"):
            self.assertEqual(blocked[field], original[field])
        self.assertNotEqual(blocked["references"]["evidence"], original["references"]["evidence"])
        with tempfile.TemporaryDirectory() as directory:
            spool = monitor.open_spool(directory + "/monitor.db")
            try:
                for item in (original, blocked):
                    self.assertEqual(monitor.accept_event(spool, item), "stored")
                monitor.collect_once(spool, now=datetime.now(timezone.utc), probes={}, canonical_reader=None)
                incidents = [json.loads(r[0]) for r in spool.execute("SELECT payload FROM projections WHERE kind='incidents'")]
                self.assertEqual(len(incidents), 1)
                self.assertEqual(incidents[0]["attempt_count"], 1)
                self.assertEqual(spool.execute("SELECT count(*) FROM projections WHERE kind='alerts'").fetchone()[0], 1)
            finally:
                spool.close()

    def test_unconfirmed_boundary_without_observation_uses_immutable_barrier(self):
        from newsletter.db import record_event
        with self.db.transaction():
            baseline = m.read_canonical(self.db, cursor=None, limit=100)
            record_event(self.db, 3, "publication_write_started", attempt=1, revision=2)
            write_id = self.db.execute("SELECT max(id) AS id FROM newsletter_events").fetchone()["id"]
            record_event(self.db, 3, "publication_blocked", attempt=2, revision=2, detail="ghost_revision_unconfirmed")
            record_event(self.db, 3, "publication_blocked", attempt=3, revision=2, detail="ghost_revision_unconfirmed")
        with self.db.transaction():
            page = m.read_canonical(self.db, cursor=baseline["next_cursor"], limit=100)
        self.assertFalse(page["coverage"]["missing_components"])
        blocked = [e for e in page["events"] if e["outcome"] == "uncertain"]
        self.assertEqual(len(blocked), 2)
        self.assertEqual({e["operation_id"] for e in blocked}, {"publication-write:" + str(write_id)})
        self.assertEqual(len({e["attempt_id"] for e in blocked}), 1)


if __name__ == "__main__":
    unittest.main()
