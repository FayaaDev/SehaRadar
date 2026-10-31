"""Offline engine checks: real SQLite files, synthetic PG/transport, no live sends."""

import errno
import io
import json
import logging
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import closing, contextmanager, redirect_stderr
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from newsletter import monitor as m


NOW = datetime(2026, 10, 22, 12, tzinfo=timezone.utc)


def event(seconds=0, **changes):
    identity = str(uuid4())
    return {"schema_version": 1, "event_id": identity, "occurred_at": m._stamp(NOW + timedelta(seconds=seconds)),
            "component": "postgres", "operation": "read_probe", "operation_id": identity,
            "attempt_id": identity, "kind": "outcome", "outcome": "failure", "severity": "error",
            "code": "unavailable", "summary": "Database probe failed", "scope": {"kind": "dependency", "id": "postgres"},
            "instance_id": "monitor-1", "version": None, "references": {},
            "retry": {"state": "unknown", "attempt": None, "next_at": None}, "detail": {}, **changes}


class Crash(BaseException):
    pass


class PG:
    """Transactional receiver with injectable commit-loss, not a SQL emulator."""
    def __init__(self):
        self.events = {}
        self.projections = {}
        self.committed = {}
        self.crash = None
        self.calls = []
        self.rowcount = 0
        self.completions = {}
        self.memberships = set()
        self.attempts = {}
        self.committed_completion = {}
        self.committed_memberships = set()
        self.committed_attempts = {}
        self.result = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    @contextmanager
    def transaction(self):
        old = dict(self.events), dict(self.completions), set(self.memberships), dict(self.attempts)
        try:
            yield self
        except BaseException:
            self.events, self.completions, self.memberships, self.attempts = old
            raise

    def commit(self):
        if self.crash == "before":
            self.events = dict(self.committed)
            self.completions = dict(self.committed_completion)
            self.memberships = set(self.committed_memberships)
            self.attempts = dict(self.committed_attempts)
            raise Crash()
        self.committed = dict(self.events)
        self.committed_completion = dict(self.completions)
        self.committed_memberships = set(self.memberships)
        self.committed_attempts = dict(self.attempts)
        if self.crash == "after":
            raise Crash()

    def execute(self, query, values=()):
        self.calls.append((query, values))
        self.result = []
        if query.startswith("SELECT e.event_id,e.envelope,c.digest"):
            self.result = [{"event_id": key, "envelope": self.events[key], "digest": self.completions.get(key)}
                           for key in values[0] if key in self.events]
        elif query.startswith("INSERT INTO newsletter_monitoring_completions(event_id,digest)"):
            self.completions.setdefault(*values)
        elif query.startswith("INSERT INTO newsletter_monitoring_attempts(incident_id,attempt_id,successful,occurred_at)"):
            self.attempts.setdefault(tuple(values[:3]), values[3])
        elif query.startswith("SELECT incident_id,attempt_id,successful,occurred_at FROM newsletter_monitoring_attempts"):
            self.result = [{"incident_id": key[0], "attempt_id": key[1], "successful": key[2], "occurred_at": value}
                           for key, value in self.attempts.items() if key[1] in values[0]]
        elif query.startswith("INSERT INTO newsletter_monitoring_incident_events(incident_id,event_id)"):
            incident, identity, envelope = values
            if self.events.get(identity) == envelope.obj:
                self.memberships.add((incident, identity))
        elif query.startswith("SELECT 1 FROM newsletter_monitoring_incident_events m"):
            incident, identity, envelope = values
            if (incident, identity) in self.memberships and self.events.get(identity) == envelope.obj:
                self.result = [(1,)]
        return self

    def fetchone(self):
        return self.result[0] if self.result else None

    def fetchall(self):
        return self.result

    @contextmanager
    def cursor(self, **kwargs):
        yield self

    def ingest(self, conn, events):
        assert conn is self
        for item in events:
            if item["event_id"] in self.events and self.events[item["event_id"]] != item:
                raise ValueError("conflict")
            self.events[item["event_id"]] = item
        return [item["event_id"] for item in events]


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.telegram = patch.dict(os.environ, {"MONITORING_TELEGRAM_ENABLED": "true"})
        self.telegram.start()
        self.addCleanup(self.telegram.stop)
        self.directory = tempfile.TemporaryDirectory()
        self.path = str(Path(self.directory.name) / "monitor.db")
        self.db = m.open_spool(self.path)
        self.pg = PG()

    def tearDown(self):
        self.db.close()
        self.directory.cleanup()
        m._running.clear()

    def records(self, kind):
        return [json.loads(row[0]) for row in self.db.execute("SELECT payload FROM projections WHERE kind=? ORDER BY id", (kind,))]

    def collect(self, seconds=0, probes=None, canonical_reader=None):
        return m.collect_once(self.db, now=NOW + timedelta(seconds=seconds), probes=probes or {}, canonical_reader=canonical_reader)

    def add(self, *events, seconds=0):
        for item in events:
            self.assertEqual(m.accept_event(self.db, item), "stored")
        return self.collect(seconds)

    def qualify(self):
        self.add(event(), event(30), seconds=30)
        return self.records("incidents")[0]

    def send(self, seconds=30, sender=None):
        return m.send_alerts_once(self.db, now=NOW + timedelta(seconds=seconds),
                                 send=sender or (lambda text, identity: {"outcome": "sent", "message_id": "42", "code": "sent"}))

    def replay(self):
        with patch.object(m, "ingest_events", self.pg.ingest):
            return m.replay_once(self.db, now=NOW + timedelta(seconds=60), connect=lambda: self.pg)

    def test_durable_accept_duplicate_conflict_and_validation(self):
        item = event()
        self.assertEqual(m.accept_event(self.db, item), "stored")
        self.db.close()
        self.db = m.open_spool(self.path)
        self.assertEqual(m.accept_event(self.db, item), "duplicate")
        self.assertEqual(m.accept_event(self.db, dict(item, summary="Different")), "conflict")
        self.assertEqual(m.accept_event(self.db, dict(item, secret="private")), "dropped")
        self.assertEqual(self.db.execute("PRAGMA journal_mode").fetchone()[0], "delete")
        self.assertEqual(self.db.execute("PRAGMA synchronous").fetchone()[0], 2)
        self.assertEqual(m._get(self.db, "state", "gap:event_id_conflict")["dropped_events"], 1)

    def test_exact_outage_recovery_and_recurrence(self):
        self.add(event())
        self.assertEqual(self.records("alerts"), [])
        self.add(event(30), seconds=30)
        self.assertEqual(len(self.records("alerts")), 1)
        self.send()
        self.add(event(60, outcome="success", code="available"), seconds=60)
        self.assertEqual(self.records("incidents")[0]["lifecycle"], "active")
        self.add(event(90, outcome="success", code="available"), seconds=90)
        self.assertEqual(self.records("incidents")[0]["lifecycle"], "recovered")
        self.assertEqual(len(self.records("alerts")), 2)
        self.add(event(120), event(150), seconds=150)
        self.assertEqual(len(self.records("incidents")), 2)
        self.assertEqual(len(self.records("alerts")), 3)

    def test_opposite_result_resets_outage_streak(self):
        self.add(event(), event(10, outcome="success"), event(20), seconds=20)
        self.assertEqual(self.records("alerts"), [])
        self.add(event(30), seconds=30)
        self.assertEqual(len(self.records("alerts")), 1)

    def test_three_distinct_attempts_window_excludes_exact_lower_boundary(self):
        self.add(event(-600, operation="generate"), event(-599, operation="generate"),
                 event(-10, operation="generate"), seconds=0)
        self.assertEqual(self.records("alerts"), [])
        self.add(event(0, operation="generate"), seconds=0)
        self.assertEqual(len(self.records("alerts")), 1)

    def test_multiple_boundaries_same_attempt_count_once(self):
        self.add(event(attempt_id="same", operation="generate"), event(1, attempt_id="same", operation="generate"),
                 event(2, attempt_id="same", operation="generate"), seconds=2)
        incident = self.records("incidents")[0]
        self.assertEqual((incident["occurrence_count"], incident["attempt_count"]), (3, 1))
        self.assertEqual(self.records("alerts"), [])

    def test_expected_paused_and_old_failures_do_not_alert(self):
        self.add(event(-700), event(-650), event(-601), event(outcome="expected"))
        self.assertEqual(self.records("alerts"), [])
        sample = {"execution_state": "paused", "eligible_count": 5, "next_due_at": m._stamp(NOW - timedelta(days=1))}
        self.collect(30, {"worker": lambda: sample})
        self.assertEqual(self.records("alerts"), [])
        self.assertEqual(self.records("incidents")[0]["lifecycle"], "active")

    def test_uncertain_needs_bound_success_and_names_uncertain_opening(self):
        self.add(event(outcome="uncertain", operation_id="write-1", references={"job_id": "1"}))
        self.send(0, lambda *_: {"outcome": "uncertain"})
        self.add(event(30, outcome="success"), event(60, outcome="success"), seconds=60)
        self.assertEqual(self.records("incidents")[0]["lifecycle"], "active")
        self.add(event(90, outcome="success", code="operation_reconciled", operation_id="write-1", references={"job_id": "1", "ghost_id": "2"}),
                 event(120, outcome="success", references={"job_id": "1"}), seconds=120)
        recovered = [a for a in self.records("alerts") if a["transition"] == "recovered"][0]
        self.assertIn("uncertain", recovered["text"])

    def test_recovery_does_not_notify_without_attempted_opening(self):
        self.qualify()
        self.add(event(60, outcome="success"), event(90, outcome="success"), seconds=90)
        self.assertEqual(len(self.records("alerts")), 1)

    def test_late_replay_cannot_reopen_recovered_episode(self):
        incident = self.qualify()
        self.add(event(60, outcome="success"), event(90, outcome="success"), seconds=90)
        self.add(event(20), seconds=100)
        self.assertEqual(len(self.records("incidents")), 1)
        self.assertEqual(self.records("incidents")[0]["lifecycle"], "recovered")
        self.assertEqual(self.db.execute("SELECT incident_id FROM events WHERE occurred_at=?", (m._stamp(NOW + timedelta(seconds=20)),)).fetchone()[0], incident["incident_id"])

    def test_terminal_qualifies_and_alert_transport_does_not_recurse(self):
        retry = {"state": "exhausted", "attempt": 2, "next_at": None}
        self.add(event(retry=retry), event(component="alert_transport", outcome="uncertain"))
        self.assertEqual(len(self.records("alerts")), 1)

    def test_disabled_telegram_keeps_incidents_suppresses_queue_and_preserves_receipts(self):
        self.qualify()
        self.send()
        sent = self.records("alerts")[0]
        with self.db:
            for state in ("pending", "failed"):
                m._put(self.db, "alerts", state, dict(sent, state=state, next_attempt_at=m._stamp(NOW)), NOW)
        self.db.close()
        self.db = m.open_spool(self.path)
        with patch.dict(os.environ, {"MONITORING_TELEGRAM_ENABLED": "false"}):
            self.add(event(60, outcome="success"), event(90, outcome="success"), seconds=90)
            self.add(event(120, component="monitor", operation="replay", code="replay_unavailable"),
                     event(150, component="monitor", operation="replay", code="replay_unavailable"), seconds=150)
            for _ in range(4):
                self.send(150, lambda *_: self.fail("Disabled monitoring must never call Telegram"))
            self.assertEqual(len(self.records("incidents")), 2)
            self.assertEqual(sum(a["state"] == "suppressed" for a in self.records("alerts")), 2)
            self.assertEqual(m._get(self.db, "alerts", sent["alert_id"]), sent)
            self.replay()
            self.assertTrue(self.pg.events)
        with patch.dict(os.environ):
            os.environ.pop("MONITORING_TELEGRAM_ENABLED", None)
            self.assertFalse(m._telegram_eligible({"component": "monitor", "code": "replay_unavailable"}))

    def test_routine_canonical_incidents_remain_dashboard_only(self):
        from newsletter.monitoring_events import _canonical_event
        for index, (transition, detail) in enumerate((
                ("generation_retired", None), ("publication_blocked", "assessment_inconclusive"),
                ("publication_blocked", "jev_non_draftable"), ("generation_skipped", None))):
            with self.subTest(transition=transition, detail=detail):
                item = _canonical_event("newsletter_events", {
                    "id": index, "job_id": index, "event": transition, "detail": detail,
                    "created_at": NOW, "attempt": 2, "revision": 1})
                self.add(item)
        self.assertEqual(len(self.records("incidents")), 3)
        self.assertTrue(any(i["qualified_at"] for i in self.records("incidents")))
        self.assertEqual(self.records("alerts"), [])
        self.replay()
        self.assertTrue(all(item["event_id"] in self.pg.events for item in
                            [json.loads(r[0]) for r in self.db.execute("SELECT envelope FROM events")]))

    def test_legacy_routine_open_and_recovery_queue_suppressed_receipts_retained(self):
        with patch.object(m, "_telegram_eligible", return_value=True):
            self.add(event(component="generation", operation="generation", code="generation_retired",
                           outcome="attention", scope={"kind": "job", "id": "1"}))
            self.send(0)
            self.add(event(10, component="generation", operation="generation", code="generation_retired",
                           outcome="success", scope={"kind": "job", "id": "1"}),
                     event(20, component="generation", operation="generation", code="generation_retired",
                           outcome="success", scope={"kind": "job", "id": "1"}), seconds=20)
        opening = next(a for a in self.records("alerts") if a["transition"] == "open")
        incident = self.records("incidents")[0]
        incident.pop("failure_outcome")  # Pre-policy spool, including already recovered episodes.
        with self.db:
            m._put(self.db, "incidents", incident["incident_id"], incident, NOW)
            for state in ("pending", "failed"):
                m._put(self.db, "alerts", state, dict(opening, state=state, next_attempt_at=m._stamp(NOW)), NOW)
        self.db.close()
        self.db = m.open_spool(self.path)
        for _ in range(4):
            self.send(30, lambda *_: self.fail("Routine legacy queue must not send"))
        self.assertEqual(m._get(self.db, "alerts", opening["alert_id"]), opening)
        self.assertEqual(sum(a["state"] == "suppressed" for a in self.records("alerts")), 3)
        self.assertEqual(self.records("incidents")[0]["lifecycle"], "recovered")

    def test_source_uncertainty_dashboard_only_but_failures_and_writes_notify(self):
        for component, outcome, code in (("source_assessment", "attention", "inconclusive"),
                                         ("source", "uncertain", "source_uncertain")):
            self.add(event(component=component, outcome=outcome, code=code,
                           retry={"state": "exhausted", "attempt": 2, "next_at": None}))
        self.assertEqual(len(self.records("incidents")), 2)
        self.assertEqual(self.records("alerts"), [])
        for component, operation, outcome, code in (
                ("generation", "provider_request", "failure", "provider_unavailable"),
                ("source_assessment", "assess", "failure", "failed"),
                ("ghost", "read_probe", "failure", "read_unavailable"),
                ("worker", "progress_probe", "failure", "work_overdue"),
                ("publication", "publication", "uncertain", "publication_blocked")):
            self.add(event(component=component, operation=operation, outcome=outcome, code=code,
                           scope={"kind": "job", "id": component},
                           retry={"state": "exhausted", "attempt": 2, "next_at": None}))
        for _ in range(5):
            self.assertEqual(self.send(0)["sent"], 1)
        self.assertEqual(sum(a["state"] == "sent" for a in self.records("alerts")), 5)
        # Exact uncertain write reconciliation still emits recovery after policy filtering.
        write = next(i for i in self.records("incidents") if i["component"] == "publication")
        operation_id = next(iter(write["unresolved_operations"]))
        self.add(event(30, component="publication", operation="publication", outcome="success",
                       code="operation_reconciled", operation_id=operation_id,
                       scope={"kind": "job", "id": "publication"}),
                 event(60, component="publication", operation="publication", outcome="success",
                       scope={"kind": "job", "id": "publication"}), seconds=60)
        self.assertEqual(self.send(60)["sent"], 1)

    def test_pg_down_two_cycles_alert_attempt_under_sixty_seconds(self):
        def fail():
            raise OSError("private connection details")
        self.collect(0, {"postgres": fail})
        self.collect(30, {"postgres": fail})
        sent = []
        self.send(35, lambda text, key: sent.append(key) or {"outcome": "sent"})
        self.assertEqual(len(sent), 1)
        self.assertEqual(self.records("alerts")[0]["latency_seconds"], 5)
        self.assertIn("mysql", m._get(self.db, "state", "monitor")["missing_components"])

    def test_loop_staleness_deadline_boundaries_idle_and_unknown(self):
        base = {"execution_state": "running", "heartbeat_at": m._stamp(NOW - timedelta(seconds=65)),
                "eligible_count": 1, "next_due_at": m._stamp(NOW - timedelta(seconds=299))}
        self.collect(0, {"worker": lambda: base})
        self.assertFalse(self.records("incidents"))
        self.collect(30, {"worker": lambda: base})
        self.assertEqual(len(self.records("alerts")), 1)  # overdue is immediate
        self.collect(60, {"worker": lambda: base})
        self.assertEqual(len(self.records("alerts")), 2)  # second stale heartbeat
        self.collect(90, {"worker": lambda: {"execution_state": "idle", "eligible_count": 0}})
        self.assertEqual(sum(i["lifecycle"] == "active" for i in self.records("incidents")), 2)
        self.collect(120, {"worker": lambda: {"execution_state": "running", "eligible_count": 1, "heartbeat_at": m._stamp(NOW + timedelta(seconds=120))}})
        self.assertEqual(self.records("health")[0]["coverage_reason"], "deadline_unknown")

    def test_active_lease_takes_precedence_over_due(self):
        sample = {"execution_state": "running", "heartbeat_at": m._stamp(NOW), "eligible_count": 1,
                  "next_due_at": m._stamp(NOW - timedelta(days=1)), "lease_expires_at": m._stamp(NOW)}
        self.collect(0, {"worker": lambda: sample})
        self.assertEqual(self.records("alerts"), [])

    def test_send_barrier_survives_crash_before_and_after_possible_acceptance(self):
        self.qualify()
        calls = []
        def crash(text, key):
            barrier = m._get(self.db, "alerts", key)
            self.assertEqual(barrier["state"], "sending")
            self.assertTrue(barrier["attempt_id"])
            calls.append(key)
            raise Crash()
        with self.assertRaises(Crash):
            self.send(sender=crash)
        self.db.close()
        self.db = m.open_spool(self.path)
        self.assertEqual(self.records("alerts")[0]["state"], "uncertain")
        self.send(120, lambda *_: self.fail("uncertain must not resend"))
        self.assertEqual(len(calls), 1)

    def test_send_barrier_failure_prevents_network(self):
        self.qualify()
        with patch.object(m, "_put", side_effect=sqlite3.OperationalError("full")):
            result = self.send(sender=lambda *_: self.fail("No durable barrier"))
        self.assertEqual(result["errors"][0]["code"], "send_barrier_unavailable")

    def test_successful_send_result_write_failure_restarts_uncertain_without_resend(self):
        self.qualify()
        original, calls = m._put, []
        def fail_result(db, kind, key, payload, now):
            if kind == "alerts" and payload.get("state") == "sent":
                raise sqlite3.OperationalError("full")
            return original(db, kind, key, payload, now)
        with patch.object(m, "_put", side_effect=fail_result):
            result = self.send(sender=lambda text, key: calls.append(key) or {"outcome": "sent", "message_id": "42"})
        self.assertEqual(result["errors"], [{"code": "send_result_unavailable"}])
        barrier = self.records("alerts")[0]
        self.assertEqual(barrier["state"], "sending")
        self.db.close()
        self.db = m.open_spool(self.path)
        alert = self.records("alerts")[0]
        self.assertEqual((alert["alert_id"], alert["attempt_id"]), (barrier["alert_id"], barrier["attempt_id"]))
        self.assertEqual(alert["state"], "uncertain")
        self.send(120, lambda *_: self.fail("Lost send result must not cause a retry"))
        self.assertEqual(calls, [barrier["alert_id"]])

    def test_transport_timeout_is_held_and_confirmed_rejection_retries(self):
        self.qualify()
        self.send(sender=lambda *_: {"outcome": "failed", "retry_after_seconds": 45, "code": "rate_limited"})
        self.send(74, lambda *_: self.fail("Too early"))
        def timeout(*_):
            raise TimeoutError()
        self.send(75, timeout)
        self.send(1000, lambda *_: self.fail("Unknown outcome must not resend"))
        self.assertEqual(self.records("alerts")[0]["state"], "uncertain")

    def test_replay_crash_before_commit_keeps_pending(self):
        self.add(event())
        self.pg.crash = "before"
        with self.assertRaises(Crash):
            self.replay()
        self.assertEqual(m.spool_health(self.db)["pending_count"], 1)
        self.assertEqual(self.pg.committed, {})
        self.pg.crash = None
        self.assertEqual(self.replay()["accepted"], 1)

    def test_replay_crash_after_commit_is_idempotent_and_never_sends(self):
        self.qualify()
        self.pg.crash = "after"
        with self.assertRaises(Crash):
            self.replay()
        self.assertEqual(len(self.pg.committed), 2)
        self.assertEqual(m.spool_health(self.db)["pending_count"], 2)
        self.pg.crash = None
        self.assertEqual(self.replay()["accepted"], 2)
        self.assertEqual(len(self.pg.committed), 2)
        self.assertEqual(self.records("alerts")[0]["state"], "pending")
        self.assertTrue(any("projection_version < excluded.projection_version" in q for q, _ in self.pg.calls))

    def reclaim(self):
        with patch.object(m, "BUDGET", 1024), self.db:
            m._room(self.db, 0, NOW)

    def test_reclaimed_canonical_and_log_duplicates_wait_for_pg_without_reprojection(self):
        items = [event(), event(30)]
        self.add(*items, seconds=30)
        self.send()
        self.replay()
        self.replay()  # Includes transport history and the final sent projection.
        incidents, alerts = self.records("incidents"), self.records("alerts")
        members = set(self.pg.memberships)
        self.assertTrue(all(e["event_id"] in self.pg.completions for e in items))
        self.reclaim()
        self.assertTrue(m._cursor(self.db, "durable_dedup"))
        self.db.close()
        self.db = m.open_spool(self.path)
        path = Path(self.directory.name) / "returning.jsonl"
        path.write_text("")
        self.collect(60, {"returning": {"path": str(path)}})
        path.write_text(json.dumps({"monitoring_event": items[1]}) + "\n")
        result = self.collect(90, {"returning": {"path": str(path)}}, canonical_reader=lambda **_: {
            "events": [items[0]], "next_cursor": {"position": 1}, "coverage": {}})
        self.assertEqual(result["processed"], 0)
        self.assertEqual(self.records("incidents"), incidents)
        self.replay()
        self.collect(120)
        self.assertEqual(self.records("incidents"), incidents)
        self.assertEqual(self.records("alerts"), alerts)
        self.assertEqual(self.pg.memberships, members)
        self.send(120, lambda *_: self.fail("Returning identity must not resend"))
        self.assertEqual(self.db.execute("SELECT count(*) FROM events WHERE blocked=4").fetchone()[0], 2)

    def test_pg_preinsert_is_not_a_completion_and_conflict_is_not_projected(self):
        with self.db:
            m._set_cursor(self.db, "durable_dedup", True)
        item = event(outcome="uncertain")
        self.pg.events[item["event_id"]] = m.validate_event(item)
        m.accept_event(self.db, item)
        self.collect()
        self.assertFalse(self.records("incidents"))
        self.replay()
        self.assertNotIn(item["event_id"], self.pg.completions)
        self.collect()
        self.assertEqual(self.records("incidents")[0]["occurrence_count"], 1)
        self.replay()
        self.assertIn(item["event_id"], self.pg.completions)
        self.reclaim()
        m.accept_event(self.db, dict(item, summary="Conflicting returning body"))
        before = self.records("incidents")
        self.replay()
        self.collect()
        self.assertEqual(m._get(self.db, "incidents", before[0]["incident_id"]), before[0])
        self.assertEqual(self.db.execute("SELECT blocked FROM events WHERE event_id=?", (item["event_id"],)).fetchone()[0], 1)

    def test_completion_commit_loss_restart_and_reclamation_remain_idempotent(self):
        item = event(outcome="uncertain")
        self.add(item)
        before = self.records("incidents"), self.records("alerts")
        self.pg.crash = "after"
        with self.assertRaises(Crash):
            self.replay()
        self.assertIn(item["event_id"], self.pg.committed_completion)
        self.reclaim()
        self.assertIsNotNone(self.db.execute("SELECT 1 FROM events WHERE event_id=?", (item["event_id"],)).fetchone())
        self.db.close()
        self.db = m.open_spool(self.path)
        self.pg.crash = None
        self.replay()
        self.reclaim()
        self.assertIsNone(self.db.execute("SELECT 1 FROM events WHERE event_id=?", (item["event_id"],)).fetchone())
        m.accept_event(self.db, item)
        self.replay()
        self.collect()
        self.assertEqual((self.records("incidents"), self.records("alerts")), before)

    def test_legacy_empty_bodies_reconcile_only_exact_saved_envelopes_without_fake_membership(self):
        assigned, unassigned, missing, conflict = [event(outcome="expected") for _ in range(4)]
        self.add(assigned, unassigned, missing, conflict)
        with self.db:
            m._membership(self.db, assigned["event_id"], "recorded-assignment")
            self.db.execute("UPDATE events SET envelope='',acknowledged=0,blocked=2")
        for item in (assigned, unassigned):
            self.pg.events[item["event_id"]] = m.validate_event(item)
        self.pg.events[conflict["event_id"]] = dict(m.validate_event(conflict), summary="Different")
        result = self.replay()
        self.assertTrue(any(e["code"] == "legacy_body_unavailable" for e in result["errors"]))
        self.assertEqual(set(self.pg.completions), {assigned["event_id"], unassigned["event_id"]})
        self.assertEqual(self.pg.memberships, {("recorded-assignment", assigned["event_id"])})
        self.assertFalse(self.records("incidents"))
        self.reclaim()
        for item in (missing, conflict):
            row = self.db.execute("SELECT envelope,acknowledged,blocked FROM events WHERE event_id=?", (item["event_id"],)).fetchone()
            self.assertEqual(tuple(row), ("", 0, 2))
        self.assertGreaterEqual(m.spool_health(self.db)["pending_count"], 2)

    def test_pg_outage_holds_unchecked_body_and_capacity_cursor_but_fresh_probes_work(self):
        with self.db:
            m._set_cursor(self.db, "durable_dedup", True)
        item = event(outcome="uncertain")
        m.accept_event(self.db, item)
        def unavailable():
            raise OSError("Synthetic PG outage")
        m.replay_once(self.db, now=NOW, connect=unavailable)
        self.collect()
        self.assertFalse([i for i in self.records("incidents") if i["component"] == "postgres"])
        with patch.object(m, "BUDGET", 1024):
            result = self.collect(canonical_reader=lambda **_: {
                "events": [event()], "next_cursor": {"position": 1}, "coverage": {}})
        self.assertTrue(result["errors"])
        self.assertIsNone(m._cursor(self.db, "canonical"))
        self.assertEqual(self.db.execute("SELECT envelope FROM events WHERE event_id=?", (item["event_id"],)).fetchone()[0],
                         m._json(m.validate_event(item)))
        self.collect(30, {"postgres": lambda: event(30)})
        self.collect(60, {"postgres": lambda: event(60)})
        self.assertEqual(len(self.records("alerts")), 1)

    def test_unresolved_legacy_prefix_does_not_starve_later_completion_migration(self):
        with self.db:
            for n in range(141):
                self.db.execute("INSERT INTO events VALUES (?,?,?,?,0,1,NULL,2)",
                                ("legacy:" + str(n), m._stamp(NOW), "", "missing"))
        item = event(outcome="expected")
        self.add(item)
        for _ in range(3):
            self.replay()
        self.assertIn(item["event_id"], self.pg.completions)
        self.assertEqual(self.db.execute("SELECT count(*) FROM events WHERE event_id LIKE 'legacy:%' AND blocked=2").fetchone()[0], 141)

    def test_completion_waits_for_all_projection_pages_before_local_reclamation(self):
        item = event(outcome="uncertain")
        self.add(item)
        with self.db:
            for n in range(105):
                m._put(self.db, "health", "extra:" + str(n), {"status": "unknown"}, NOW)
        self.replay()
        self.assertNotIn(item["event_id"], self.pg.completions)
        self.reclaim()
        self.assertIsNotNone(self.db.execute("SELECT 1 FROM events WHERE event_id=?", (item["event_id"],)).fetchone())
        self.replay()
        self.assertIn(item["event_id"], self.pg.completions)
        self.reclaim()
        self.assertIsNone(self.db.execute("SELECT 1 FROM events WHERE event_id=?", (item["event_id"],)).fetchone())

    def test_archived_attempts_restore_before_projection_even_after_two_replays(self):
        self.add(event(-700, operation="generate", attempt_id="shared-attempt"))
        incident = self.records("incidents")[0]
        self.replay()
        self.assertEqual(self.db.execute("SELECT count(*) FROM attempts").fetchone()[0], 0)
        self.assertIn((incident["incident_id"], "shared-attempt", False), self.pg.attempts)
        late = event(-690, operation="generate", attempt_id="shared-attempt")
        m.accept_event(self.db, late)
        self.collect()
        self.assertEqual(self.records("incidents")[0]["occurrence_count"], 1)
        self.replay()
        self.replay()  # Must not prune the restored key while its event is pending.
        self.collect()
        updated = self.records("incidents")[0]
        self.assertEqual((updated["occurrence_count"], updated["attempt_count"]), (2, 1))
        self.replay()
        self.assertEqual(self.db.execute("SELECT count(*) FROM attempts").fetchone()[0], 0)
        self.assertFalse(self.records("alerts"))

    def test_replay_conflict_isolated_and_batches_bounded(self):
        items = [event() for _ in range(105)]
        for item in items:
            m.accept_event(self.db, item)
        self.pg.events[items[0]["event_id"]] = dict(items[0], summary="Conflict")
        first = self.replay()
        self.assertLessEqual(first["accepted"], 100)
        second = self.replay()
        third = self.replay()
        self.assertEqual(first["accepted"] + second["accepted"] + third["accepted"], 105)  # includes collection failure
        self.assertEqual(third["remaining"], 1)
        self.assertEqual(len(self.pg.events), 106)
        self.assertEqual(m._get(self.db, "state", "gap:replay_conflict")["dropped_events"], 1)

    def test_canonical_cursor_atomic_with_admission_and_shared_reader_contract(self):
        item = event()
        calls = []
        def reader(*, cursor, limit):
            calls.append((cursor, limit))
            return {"events": [item], "next_cursor": {"newsletter_events": 42}, "coverage": {"host_loss": "unavailable"}}
        with patch.object(m, "_room", return_value=False):
            self.collect(canonical_reader=reader)
        self.assertIsNone(m._cursor(self.db, "canonical"))
        self.collect(canonical_reader=reader)
        self.assertEqual(m._cursor(self.db, "canonical"), {"newsletter_events": 42})
        self.assertEqual(calls, [(None, 100), (None, 100)])

    def test_canonical_pressure_commits_prefix_and_maintenance_without_advancing_cursor(self):
        items = [event(), event(1), event(2)]
        batch = {"events": items, "next_cursor": {"position": 3}, "coverage": {}}
        def room(db, size, now):
            if db.execute("SELECT count(*) FROM events").fetchone()[0] == 1:
                m._set_cursor(db, "event_repack_through", 42)
                return False
            return True
        with patch.object(m, "_room", side_effect=room):
            failed = self.collect(canonical_reader=lambda **_: batch)
        self.assertTrue(failed["errors"])
        self.assertEqual(failed["stored"], 1)
        self.assertIsNone(m._cursor(self.db, "canonical"))
        self.assertEqual(m._cursor(self.db, "event_repack_through"), 42)
        self.db.close()
        self.db = m.open_spool(self.path)
        self.assertEqual(self.db.execute("SELECT event_id FROM events WHERE event_id=?", (items[0]["event_id"],)).fetchone()[0], items[0]["event_id"])
        recovered = self.collect(30, canonical_reader=lambda **_: batch)
        self.assertFalse(recovered["errors"])
        self.assertEqual((recovered["stored"], recovered["duplicate"]), (2, 1))
        self.assertEqual(m._cursor(self.db, "canonical"), {"position": 3})
        self.assertEqual(self.db.execute("SELECT count(*) FROM events WHERE event_id IN (?,?,?)",
                                        [item["event_id"] for item in items]).fetchone()[0], 3)

    def test_log_cursor_persistence_rotation_and_atomic_admission(self):
        path = Path(self.directory.name) / "source.log"
        path.write_text("")
        self.collect(0, {"backend_log": {"path": str(path)}})
        line = json.dumps({"monitoring_event": event()}) + "\n"
        path.write_text(line)
        with patch.object(m, "_room", return_value=False):
            self.collect(30, {"backend_log": {"path": str(path)}})
        self.assertEqual(m._cursor(self.db, "log:backend_log")["offset"], 0)
        self.collect(60, {"backend_log": {"path": str(path)}})
        self.assertEqual(m._cursor(self.db, "log:backend_log")["offset"], len(line))
        path.rename(path.with_suffix(".old"))
        path.write_text(json.dumps({"monitoring_event": event(90)}) + "\n")
        self.collect(90, {"backend_log": {"path": str(path)}})
        self.assertIsNotNone(m._get(self.db, "state", "gap:log_rotation_or_truncation"))

    def test_actual_aggregate_files_and_free_reserve(self):
        log = Path(self.directory.name) / "input.log"
        log.write_bytes(b"x" * 8192)
        m._set_cursor(self.db, "input_logs", [str(log)])
        journal = Path(self.path + "-journal")
        self.assertGreater(journal.stat().st_size, 0)
        health = m.spool_health(self.db)
        self.assertEqual(health["used_bytes"], os.path.getsize(self.path) + journal.stat().st_size + 8192)
        self.db.commit()
        disk = m.shutil.disk_usage(self.directory.name)
        with patch.object(m.shutil, "disk_usage", return_value=type(disk)(disk.total, disk.total - m.RESERVE, m.RESERVE)):
            self.assertEqual(m.accept_event(self.db, event()), "dropped")
        self.assertEqual(m._get(self.db, "state", "gap:admission_dropped")["dropped_events"], 1)
        self.assertEqual(m.BUDGET, 64 * 1024 * 1024)
        self.assertEqual(m.RESERVE, 128 * 1024 * 1024)

    def test_full_file_budget_rejects_but_preserves_alert_identity(self):
        self.qualify()
        identity = self.records("alerts")[0]["alert_id"]
        log = Path(self.directory.name) / "large.log"
        with log.open("wb") as stream:
            stream.truncate(m.BUDGET)
        with self.db:
            m._set_cursor(self.db, "input_logs", [str(log)])
        self.assertEqual(m.accept_event(self.db, event(60)), "dropped")
        self.assertEqual(self.records("alerts")[0]["alert_id"], identity)
        self.assertIsNotNone(m._get(self.db, "state", "gap:admission_dropped"))

    def test_old_detail_and_uncertain_barriers_survive_maintenance_and_restart(self):
        self.qualify()
        self.send(sender=lambda *_: {"outcome": "uncertain"})
        before = {table: [tuple(r) for r in self.db.execute(f"SELECT * FROM {table}")]
                  for table in ("events", "incident_events", "attempts", "successful_attempts", "conflicts", "groups")}
        projections = self.records("incidents") + self.records("alerts")
        future = NOW + timedelta(days=31)
        def unavailable():
            self.fail("Size maintenance must not connect to PostgreSQL")
        result = m.cleanup_once(self.db, now=future, connect=unavailable)
        self.db.close()
        self.db = m.open_spool(self.path)
        self.assertEqual({table: [tuple(r) for r in self.db.execute(f"SELECT * FROM {table}")] for table in before}, before)
        self.assertEqual(self.records("incidents") + self.records("alerts"), projections)
        self.send(31 * 86400, lambda *_: self.fail("Uncertain must not resend"))
        self.assertEqual(result["errors"], [])
        self.assertIsNone(m._get(self.db, "state", "gap:detail_expired"))

    def test_old_pending_detail_replays_after_maintenance_and_restart(self):
        item = event(-31 * 86400)
        self.add(item)
        m.cleanup_once(self.db, now=NOW, connect=lambda: self.fail("No PG cleanup"))
        self.db.close()
        self.db = m.open_spool(self.path)
        self.assertEqual(self.replay()["accepted"], 1)
        self.assertEqual(self.pg.events[item["event_id"]], m.validate_event(item))
        self.assertEqual(self.replay()["accepted"], 0)

    def test_size_maintenance_does_not_touch_postgres_at_any_age(self):
        self.add(event())
        for days in (30, 31, 365):
            result = m.cleanup_once(self.db, now=NOW + timedelta(days=days), connect=lambda: self.fail("No PG cleanup"))
            self.assertEqual((result["sqlite_deleted"], result["postgres_deleted"]), (0, 0))
        self.assertEqual(self.db.execute("SELECT count(*) FROM events").fetchone()[0], 1)
        self.assertEqual(self.pg.calls, [])
        self.assertEqual(m.spool_health(self.db)["limit_bytes"], m.BUDGET)

    def test_maintenance_pressure_preserves_unacknowledged_body(self):
        item = event()
        self.add(item)
        with patch.object(m, "BUDGET", 1024):
            result = m.cleanup_once(self.db, now=NOW + timedelta(days=31), connect=lambda: self.fail("No PG cleanup"))
        self.assertFalse(result["errors"])
        self.assertEqual(tuple(self.db.execute("SELECT envelope,acknowledged,blocked FROM events WHERE event_id=?",
                                              (item["event_id"],)).fetchone()), (m._json(m.validate_event(item)), 0, 0))
        self.assertEqual(m.accept_event(self.db, item), "duplicate")
        self.assertIsNone(m._get(self.db, "state", "gap:spool_pressure"))

    def test_acknowledged_tombstones_without_completion_proof_are_not_reclaimed(self):
        with self.db:
            item = event()
            raw = m._json(m.validate_event(item))
            self.db.execute("INSERT INTO events VALUES (?,?,?,?,?,?,?,?)",
                            (item["event_id"], item["occurred_at"], raw, "digest", 1, 1, None, 0))
            for n in range(1100):
                self.db.execute("INSERT INTO events VALUES (?,?,?,?,?,?,?,?)",
                                (str(n), m._stamp(NOW), "", "digest", 1, 1, None, 0))
            m._set_cursor(self.db, "event_repack_through", 0)
        before = dict(self.db.execute("SELECT event_id,rowid FROM events"))
        with patch.object(m, "BUDGET", 1024):
            with self.db:
                m._room(self.db, 0, NOW)
        after = dict(self.db.execute("SELECT event_id,rowid FROM events"))
        self.assertEqual({key: after[key] for key in before if key != item["event_id"]},
                         {key: value for key, value in before.items() if key != item["event_id"]})
        self.assertEqual(after[item["event_id"]], before[item["event_id"]])
        self.assertEqual(tuple(self.db.execute("SELECT digest,envelope,acknowledged,processed,blocked FROM events WHERE event_id=?",
                                               (item["event_id"],)).fetchone()), ("digest", raw, 1, 1, 0))
        self.assertEqual(m._cursor(self.db, "event_repack_through"), 0)
        self.assertIsNone(m._get(self.db, "state", "gap:spool_pressure"))

    def test_retention_metadata_does_not_require_age_verification(self):
        self.collect()
        self.assertEqual(m._get(self.db, "state", "monitor")["diagnostic_retention"], "external_stderr_policy_not_observed")
        self.assertEqual(m.spool_health(self.db)["input_log_retention"], "unconfigured")
        with self.db:
            m._set_cursor(self.db, "input_logs", [str(Path(self.directory.name) / "producer.jsonl")])
        self.assertEqual(m.spool_health(self.db)["input_log_retention"], "size_bounded_no_age_expiry")

    def test_projection_ddl_exposes_filter_columns_without_commit(self):
        m.initialize_projection_schema(self.pg)
        ddl = "\n".join(query for query, _ in self.pg.calls)
        for name in ("newsletter_monitoring_incidents", "newsletter_monitoring_health", "newsletter_monitoring_alerts", "newsletter_monitoring_state"):
            self.assertIn(name, ddl)
        for column in ("projection_version bigint", "payload jsonb", "scope_kind text", "last_occurred_at timestamptz", "attempted_at timestamptz"):
            self.assertIn(column, ddl)
        self.assertEqual(self.pg.committed, {})

    def test_unknown_and_disabled_probes_never_green_or_resolve(self):
        self.qualify()
        self.collect(60, {"postgres": None, "worker": lambda: {"execution_state": "disabled"}})
        health = {row["component"]: row for row in self.records("health")}
        self.assertEqual(health["postgres"]["status"], "unknown")
        self.assertEqual(health["worker"]["status"], "disabled")
        self.assertEqual(self.records("incidents")[0]["lifecycle"], "active")

    def test_repeated_attention_is_not_three_failed_attempts(self):
        self.add(event(outcome="attention", operation="assess"), event(1, outcome="attention", operation="assess"),
                 event(2, outcome="attention", operation="assess"), seconds=2)
        self.assertEqual(self.records("alerts"), [])

    def test_slow_probe_cannot_serialize_other_probes_and_keeps_one_thread(self):
        release = m.threading.Event()
        called = []
        def slow():
            release.wait(8)
            return event(outcome="success")
        def fast():
            called.append(time.monotonic())
            return event(outcome="success", component="ghost")
        started = time.monotonic()
        try:
            self.collect(0, {"slow": slow, "ghost": fast})
            self.assertLess(called[0] - started, 1)
            self.assertLess(time.monotonic() - started, 5.5)
            self.assertIn("slow", m._running)
            self.assertEqual(m._running["slow"][0].is_alive(), True)
            self.assertEqual([r for r in self.records("health") if r["component"] == "ghost"][0]["status"], "success")
        finally:
            release.set()
            m._running["slow"][0].join(1)

    def test_retained_opening_identity_allows_recovery_after_thirty_days(self):
        self.qualify()
        self.send()
        later = NOW + timedelta(days=31)
        m.cleanup_once(self.db, now=later, connect=lambda: self.pg)
        self.assertEqual(self.records("alerts")[0]["state"], "sent")
        self.add(event(31 * 86400, outcome="success"), event(31 * 86400 + 30, outcome="success"), seconds=31 * 86400 + 30)
        self.assertEqual(len(self.records("alerts")), 2)

    def test_old_completion_sample_cannot_resolve_new_overdue_work(self):
        sample = {"execution_state": "running", "eligible_count": 1, "heartbeat_at": m._stamp(NOW),
                  "next_due_at": m._stamp(NOW - timedelta(seconds=300))}
        self.collect(0, {"worker": lambda: sample})
        sample = {"execution_state": "idle", "eligible_count": 0, "last_progress_at": m._stamp(NOW - timedelta(seconds=1))}
        self.collect(30, {"worker": lambda: sample})
        self.collect(60, {"worker": lambda: sample})
        incident = [r for r in self.records("incidents") if r["code"] == "work_overdue"][0]
        self.assertEqual(incident["lifecycle"], "active")

    def test_collect_event_projection_and_intent_rollback_together(self):
        m.accept_event(self.db, event(outcome="uncertain"))
        original = m._put
        def disk_full(db, kind, *args):
            if kind == "incidents":
                raise sqlite3.OperationalError("full")
            return original(db, kind, *args)
        with patch.object(m, "_put", disk_full):
            self.collect()
        self.assertEqual(self.records("alerts"), [])
        self.assertEqual(self.db.execute("SELECT processed FROM events").fetchone()[0], 0)
        self.collect()
        self.assertEqual(len(self.records("alerts")), 1)

    def test_real_process_exit_after_durable_send_barrier(self):
        self.qualify()
        result = subprocess.run([sys.executable, "-c",
            "import os,sys; from newsletter import monitor as m; "
            "db=m.open_spool(sys.argv[1]); "
            "m.send_alerts_once(db,now='2026-10-22T12:01:00Z',send=lambda *_: os._exit(73))", self.path],
            check=False, timeout=10, capture_output=True)
        self.assertEqual(result.returncode, 73, result.stderr)
        self.db.close()
        self.db = m.open_spool(self.path)
        self.assertEqual(self.records("alerts")[0]["state"], "uncertain")
        self.send(120, lambda *_: self.fail("Process crash must not cause a retry"))

    def test_overflow_keeps_dedup_tombstones_and_never_marks_ingested(self):
        item = event()
        self.add(item)
        before = self.records("incidents")[0]["occurrence_count"]
        with patch.object(m, "BUDGET", 1024):
            self.assertEqual(m.accept_event(self.db, event(1)), "dropped")
        row = self.db.execute("SELECT envelope,acknowledged,blocked FROM events WHERE event_id=?", (item["event_id"],)).fetchone()
        self.assertEqual(tuple(row), (m._json(m.validate_event(item)), 0, 0))
        self.assertEqual(m.accept_event(self.db, item), "duplicate")
        self.collect(30)
        self.assertEqual(self.records("incidents")[0]["occurrence_count"], before)

    def test_read_inputs_uses_same_transaction_and_activation_watermark(self):
        item = event()
        class Reader(PG):
            def cursor(self, **kwargs):
                return self

            def execute(self, query, values=()):
                super().execute(query, values)
                self.query = query
                return self

            def fetchone(self):
                if "SELECT position" in self.query:
                    return {"position": [m._stamp(NOW), "baseline"]}
                return {"ingested_at": NOW + timedelta(seconds=300), "event_id": "latest"}

            def fetchall(self):
                return [{"ingested_at": NOW + timedelta(seconds=1), "event_id": item["event_id"], "envelope": item}]
        reader = Reader()
        def canonical(conn, *, cursor, limit):
            self.assertIs(conn, reader)
            self.assertIsNone(cursor)
            self.assertEqual(limit, 50)
            return {"events": [], "next_cursor": {"newsletter_events": 1}, "coverage": {"host_loss": "unavailable"}}
        with patch.object(m, "read_canonical", canonical):
            result = m.read_inputs(reader, cursor=None, limit=100)
        self.assertEqual(result["events"], [item])
        self.assertEqual(result["next_cursor"]["canonical"], {"newsletter_events": 1})
        self.assertEqual(result["coverage"]["lag_seconds"], 299)
        m.collect_once(self.db, now=NOW, probes={}, canonical_reader=lambda **_: result)
        self.assertEqual(m._get(self.db, "state", "canonical_collection")["lag_seconds"], 299)
        sql = [query for query, _ in reader.calls]
        self.assertLess(sql.index("LOCK TABLE newsletter_monitoring_events IN SHARE MODE"),
                        next(i for i, query in enumerate(sql) if "WHERE (ingested_at,event_id)>" in query))
        self.assertEqual(reader.committed, {})

    def test_late_failure_retains_original_episode_after_recurrence(self):
        first = self.qualify()
        self.add(event(60, outcome="success"), event(90, outcome="success"), seconds=90)
        self.add(event(120), event(150), seconds=150)
        late = event(20)
        self.add(late, seconds=180)
        self.assertEqual(self.db.execute("SELECT incident_id FROM events WHERE event_id=?", (late["event_id"],)).fetchone()[0], first["incident_id"])
        self.assertEqual(m._get(self.db, "incidents", first["incident_id"])["occurrence_count"], 3)

    def test_recovery_after_queued_opening_attempt_gets_one_notification(self):
        self.qualify()
        self.add(event(60, outcome="success"), event(90, outcome="success"), seconds=90)
        self.send(100)
        self.assertEqual(len(self.records("alerts")), 2)
        self.send(105)
        self.assertEqual(len(self.records("alerts")), 2)

    def test_metadata_reservation_remains_available_for_existing_send_barrier(self):
        self.qualify()
        pages = self.db.execute("PRAGMA page_count").fetchone()[0]
        self.db.execute(f"PRAGMA max_page_count={pages + 16}")
        self.assertEqual(m.accept_event(self.db, event(60)), "dropped")
        self.assertEqual(self.send()["sent"], 1)
        self.assertIsNotNone(m._get(self.db, "state", "gap:admission_dropped"))

    def test_legacy_empty_envelopes_without_pg_proof_preserve_identities_and_barriers(self):
        self.add(event(outcome="uncertain", component="ghost", operation_id="unknown-write"))
        self.send(0, lambda *_: {"outcome": "uncertain"})
        unknown = self.records("alerts")[0]
        incident = self.records("incidents")[0]
        m._expected_tasks(self.db, NOW)
        with self.db:
            for state in ("sent", "pending", "failed", "sending"):
                m._put(self.db, "alerts", state, dict(unknown, state=state, next_attempt_at=None), NOW)
        protected = {state: m._get(self.db, "alerts", state) for state in ("sent", "pending", "failed", "sending")}
        pending = [event(component="mysql", outcome="expected") for _ in range(4)]
        for item in pending:
            self.assertEqual(m.accept_event(self.db, item), "stored")
        with self.db:
            self.db.executemany("UPDATE events SET processed=1 WHERE event_id=?", [(item["event_id"],) for item in pending])
            # A packed prefix forces reclamation beyond the first bounded pass.
            for _ in range(1100):
                identity = str(uuid4())
                self.db.execute("INSERT INTO events VALUES (?,?,?,?,?,?,?,?)",
                                (identity, m._stamp(NOW), "", "saved-digest", 1, 1, None, 0))
        cap = self.db.execute("PRAGMA max_page_count").fetchone()[0]
        page_size = self.db.execute("PRAGMA page_size").fetchone()[0]
        target = cap - (m.METADATA_RESERVE - 65536) // page_size
        detail = {"frames": [{"module": "m" * 160, "function": "f" * 160, "line": 1} for _ in range(4)]}
        first, n = None, 0
        # Real, page-spanning event history. UPDATE removes the envelopes but
        # leaves a small tombstone and a large hole in each live leaf page.
        with self.db:
            while self.db.execute("PRAGMA page_count").fetchone()[0] < target:
                item = event(-31 * 86400, outcome="expected", detail=detail)
                first = first or item
                raw = m._json(m.validate_event(item))
                self.db.execute("INSERT INTO events VALUES (?,?,?,?,?,?,?,?)",
                                (item["event_id"], item["occurred_at"], raw, m.hashlib.sha256(raw.encode()).hexdigest(),
                                 n % 2, 1, incident["incident_id"] if n < 10 else None, 0 if n % 2 else 2))
                if n < 10:
                    m._membership(self.db, item["event_id"], incident["incident_id"])
                n += 1
        self.assertEqual(m.accept_event(self.db, dict(first, summary="Conflicting identity")), "conflict")
        with self.db:
            self.db.execute("UPDATE events SET envelope='' WHERE event_id NOT IN (?,?,?,?)",
                            [item["event_id"] for item in pending])
        live = self.db.execute("PRAGMA page_count").fetchone()[0] - self.db.execute("PRAGMA freelist_count").fetchone()[0]
        self.assertLessEqual((cap - live) * page_size,
                             m.METADATA_RESERVE + 65536)
        unused = self.db.execute("SELECT sum(unused) FROM dbstat WHERE name='events'").fetchone()[0]
        self.assertGreater(unused, 8 * m.MIB)
        before = {r["event_id"]: tuple(r) for r in self.db.execute("SELECT * FROM events")}
        tombstones = {identity: row for identity, row in before.items() if row[2] == ""}
        identities = {table: [tuple(r) for r in self.db.execute(f"SELECT * FROM {table} ORDER BY 1,2")]
                      for table in ("incident_events", "conflicts", "attempts", "successful_attempts", "groups")}
        rowids = dict(self.db.execute("SELECT event_id,rowid FROM events"))
        with self.db:
            self.assertFalse(m._room(self.db, 0, NOW))
        self.assertEqual({r["event_id"]: tuple(r) for r in self.db.execute("SELECT * FROM events")}, before)
        self.assertIsNone(m._get(self.db, "state", "gap:spool_pressure"))
        self.assertEqual({table: [tuple(r) for r in self.db.execute(f"SELECT * FROM {table} ORDER BY 1,2")]
                          for table in identities}, identities)
        self.assertEqual(dict(self.db.execute("SELECT event_id,rowid FROM events")), rowids)
        self.assertEqual(m._get(self.db, "alerts", unknown["alert_id"]), unknown)
        self.assertEqual(m._get(self.db, "incidents", incident["incident_id"]), incident)
        self.assertEqual({state: m._get(self.db, "alerts", state) for state in protected}, protected)
        self.assertTrue(all(h["status"] == "unknown" for h in self.records("health") if h["component"] != "postgres"))
        self.assertEqual(self.db.execute("PRAGMA max_page_count").fetchone()[0], cap)
        self.assertLessEqual(m.spool_health(self.db)["used_bytes"], m.BUDGET)
        self.db.close()
        self.db = m.open_spool(self.path)
        self.assertEqual(m._get(self.db, "alerts", unknown["alert_id"]), unknown)
        self.assertEqual(m._get(self.db, "incidents", incident["incident_id"]), incident)
        self.assertEqual(m.accept_event(self.db, first), "duplicate")
        self.assertEqual(m.accept_event(self.db, dict(first, summary="Conflicting identity")), "conflict")
        self.assertEqual({r["event_id"]: tuple(r) for r in self.db.execute("SELECT * FROM events")
                          if r["event_id"] in tombstones}, tombstones)

    def test_out_of_order_failures_qualify_active_episode(self):
        self.add(event(30, operation="generate"), seconds=30)
        self.add(event(10, operation="generate"), event(20, operation="generate"), seconds=40)
        incident = self.records("incidents")[0]
        self.assertEqual(incident["attempt_count"], 3)
        self.assertEqual(incident["last_occurred_at"], m._stamp(NOW + timedelta(seconds=30)))
        self.assertEqual(len(self.records("alerts")), 1)

    def test_late_uncertainty_requires_each_operation_reconciliation(self):
        self.add(event(30, references={"job_id": "A"}), seconds=30)
        self.add(event(10, outcome="uncertain", operation_id="B", references={"job_id": "B"}),
                 event(20, outcome="uncertain", operation_id="C", references={"job_id": "C"}), seconds=40)
        self.add(event(50, outcome="success", references={"job_id": "A"}),
                 event(60, outcome="success", references={"job_id": "A"}), seconds=60)
        self.assertEqual(self.records("incidents")[0]["lifecycle"], "active")
        self.add(event(70, outcome="success", code="operation_reconciled", operation_id="B", references={"job_id": "B", "ghost_id": "9"}), seconds=70)
        self.assertEqual(set(self.records("incidents")[0]["unresolved_operations"]), {"C"})
        self.add(event(80, outcome="success", code="operation_reconciled", operation_id="C", references={"job_id": "C"}),
                 event(90, outcome="success"), seconds=90)
        self.assertEqual(self.records("incidents")[0]["lifecycle"], "recovered")

    def test_duplicate_failure_boundary_does_not_reset_recovery(self):
        self.add(event(attempt_id="old"), event(30, outcome="success"),
                 event(40, attempt_id="old"), event(60, outcome="success"), seconds=60)
        self.assertEqual(self.records("incidents")[0]["lifecycle"], "recovered")

    def test_late_reconciliation_binds_write_without_backdating_success_streak(self):
        self.add(event(30), seconds=30)
        self.add(event(10, outcome="uncertain", operation_id="write", references={"job_id": "1", "ghost_id": None}), seconds=40)
        self.add(event(5, outcome="success", code="operation_reconciled", operation_id="write", references={"job_id": "1"}), seconds=45)
        self.assertTrue(self.records("incidents")[0]["uncertain"])
        self.add(event(20, outcome="success", code="operation_reconciled", operation_id="write",
                       references={"job_id": "1", "ghost_id": "2"}), seconds=50)
        self.assertFalse(self.records("incidents")[0]["uncertain"])
        self.assertEqual(self.records("incidents")[0]["success_streak"], 0)
        self.add(event(60, outcome="success"), event(90, outcome="success"), seconds=90)
        self.assertEqual(self.records("incidents")[0]["lifecycle"], "recovered")

    def test_completed_overdue_work_confirms_twice_with_or_without_other_work(self):
        for remaining in (0, 1):
            task = "task" + str(remaining)
            deadline = m._stamp(NOW - timedelta(seconds=300))
            sample = {"task": task, "execution_state": "running", "heartbeat_at": m._stamp(NOW),
                      "eligible_count": 1, "next_due_at": deadline}
            self.collect(0, {task: lambda: sample})
            sample.update(eligible_count=remaining, next_due_at=m._stamp(NOW + timedelta(hours=1)),
                          completed_deadline=deadline, last_progress_at=m._stamp(NOW + timedelta(seconds=10)))
            self.collect(30, {task: lambda: sample})
            self.collect(60, {task: lambda: sample})
        overdue = [i for i in self.records("incidents") if i["code"] == "work_overdue"]
        self.assertEqual(len(overdue), 2)
        self.assertTrue(all(i["lifecycle"] == "recovered" for i in overdue))

    def test_delivery_history_survives_retry_replay_restart(self):
        self.qualify()
        self.send(30, lambda *_: {"outcome": "failed", "code": "rejected"})
        self.send(60, lambda *_: {"outcome": "failed", "code": "rejected"})
        self.send(90)
        self.replay()
        self.db.close()
        self.db = m.open_spool(self.path)
        results = [json.loads(r[0]) for r in self.db.execute("SELECT envelope FROM events")]
        results = [e for e in results if e["component"] == "alert_transport" and e["kind"] == "outcome"]
        self.assertEqual([e["outcome"] for e in results], ["failure", "failure", "success"])
        self.assertEqual(len({e["attempt_id"] for e in results}), 3)
        self.assertTrue(all(e["event_id"] in self.pg.events for e in results))

    def test_maintenance_retains_all_old_projections_without_redirtying(self):
        with self.db:
            for n in range(230):
                m._put(self.db, "incidents", f"{n:03}", {"lifecycle": "active" if n < 120 else "recovered",
                       "last_occurred_at": m._stamp(NOW)}, NOW)
        later = NOW + timedelta(days=31)
        for _ in range(6):
            m.cleanup_once(self.db, now=later, connect=lambda: self.pg)
        self.assertEqual(len(self.records("incidents")), 230)
        self.assertTrue(all(i["projection_version"] == 1 for i in self.records("incidents")))
        with self.db:
            data = m._get(self.db, "incidents", "000")
            m._put(self.db, "incidents", "000", dict(data, lifecycle="recovered"), later)
        for _ in range(3):
            m.cleanup_once(self.db, now=later, connect=lambda: self.pg)
        self.assertEqual(m._get(self.db, "incidents", "000")["lifecycle"], "recovered")
        self.assertEqual(m._get(self.db, "incidents", "000")["projection_version"], 2)

    def test_maintenance_errors_persist_occurrences_and_success_times(self):
        def fail():
            raise OSError("private")
        with patch.object(m, "_diagnostic") as log:
            m.replay_once(self.db, now=NOW, connect=fail)
            with patch.object(m, "_room", side_effect=[sqlite3.OperationalError("full"), True]):
                m.cleanup_once(self.db, now=NOW, connect=fail)
        self.assertGreaterEqual(log.call_count, 2)
        for name in ("replay", "cleanup"):
            state = m._get(self.db, "state", name)
            self.assertEqual(state["last_attempted_at"], m._stamp(NOW))
            self.assertNotIn("last_successful_at", state)
        self.replay()
        self.assertIsNotNone(m._get(self.db, "state", "replay")["last_successful_at"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM events").fetchone()[0], 2)

    def run_scheduler(self, probes, connect, sender, duration=66, through_main=False, time_jump=0):
        clock = [0.0]
        real_sleep, stamp = time.sleep, m._stamp
        def sleep(seconds):
            nonlocal time_jump
            clock[0] = round(clock[0] + seconds, 6)
            clock[0] += time_jump
            time_jump = 0
            real_sleep(0.0005)
        def reader(**_):
            return {"events": [], "next_cursor": {}, "coverage": {}}
        kwargs = dict(probes=probes, canonical_reader=reader, connect=connect, send=sender,
                      stop=lambda: clock[0] >= duration)
        scheduler = m._scheduler
        with patch.object(m.time, "monotonic", side_effect=lambda: clock[0]), \
             patch.object(m.time, "sleep", side_effect=sleep), \
             patch.object(m, "_stamp", side_effect=lambda value=None: stamp(value or NOW + timedelta(seconds=clock[0]))):
            if through_main:
                with patch.dict(os.environ, {"MONITORING_SPOOL_PATH": self.path, "MONITORING_PROBES": "[]"}), \
                     patch.object(m, "open_spool", return_value=self.db), \
                      patch.object(m, "_scheduler", side_effect=lambda spool, **configured:
                                   scheduler(spool, **{**kwargs, "send": sender or configured["send"]})):
                    m.main()
            else:
                scheduler(self.db, **kwargs)

    def test_internal_collection_drains_faster_than_external_probe_cadence(self):
        starts = {name: [] for name in ("canonical", "replay", "probe")}

        def work(name):
            def collect(*args, **kwargs):
                starts[name].append(time.monotonic())
                yield lambda: None
            return collect

        def probe():
            starts["probe"].append(time.monotonic())
            return event(outcome="success")

        with patch.object(m, "_canonical_check", side_effect=work("canonical")), \
             patch.object(m, "_replay", side_effect=work("replay")):
            self.run_scheduler({"postgres": probe}, lambda: self.pg,
                               lambda *_: {"outcome": "sent"}, duration=66)
        for name in ("canonical", "replay"):
            self.assertGreaterEqual(len(starts[name]), 13)
            self.assertLessEqual(max(b - a for a, b in zip(starts[name], starts[name][1:])), 5.1)
        self.assertEqual(len(starts["probe"]), 3)
        self.assertGreaterEqual(min(b - a for a, b in zip(starts["probe"], starts["probe"][1:])), 30)

    def scheduler_maintenance_trace(self, *, lag=66, duration=2, delays=None, caught_up_at=None):
        starts, overlaps, active = [], [], set()
        probes = []
        delays = delays or {}
        with self.db:
            m._put(self.db, "state", "canonical_collection", {"lag_seconds": lag}, NOW)

        class Thread:
            def __init__(self, ready):
                self.ready = ready

            def is_alive(self):
                return time.monotonic() < self.ready

        class Results(m.queue.Queue):
            def empty(self):
                return time.monotonic() < self.ready

        def start(key, call):
            results = Results()
            results.ready = time.monotonic() + delays.get(key, 0)
            results.put((True, call()))
            thread = Thread(results.ready)
            m._running[key] = (thread, results)
            return thread, results

        def work(name):
            def run(*args, **kwargs):
                if active:
                    overlaps.append((name, set(active)))
                starts.append((name, time.monotonic()))
                active.add(name)
                try:
                    yield lambda: None
                    if name == "canonical" and caught_up_at is not None and time.monotonic() >= caught_up_at:
                        with self.db:
                            m._put(self.db, "state", "canonical_collection", {"lag_seconds": 65}, m._stamp())
                except TimeoutError:
                    pass
                finally:
                    active.remove(name)
            return run

        def probe():
            probes.append(time.monotonic())
            return event(outcome="success")

        with patch.object(m, "_start_probe", side_effect=start), \
             patch.object(m, "_canonical_check", side_effect=work("canonical")), \
             patch.object(m, "_replay", side_effect=work("replay")), \
             patch.object(m, "_recovery_check", side_effect=work("recovery")):
            self.run_scheduler({"postgres": probe}, lambda: self.pg,
                               lambda *_: self.fail("Empty queue must not send"), duration=duration)
        return starts, overlaps, probes

    def test_scheduler_lag_accelerates_both_passes_fairly(self):
        starts, _, _ = self.scheduler_maintenance_trace(delays={"canonical": 0.2, "replay": 0.2})
        pair = [(name, tick) for name, tick in starts if name != "recovery"]
        self.assertEqual([name for name, _ in pair[:6]], ["canonical", "replay"] * 3)
        for name in ("canonical", "replay"):
            ticks = [tick for key, tick in pair if key == name]
            self.assertGreaterEqual(len(ticks), 4)
            self.assertTrue(all(0.05 <= b - a < 0.6 for a, b in zip(ticks, ticks[1:])))

    def test_scheduler_pair_never_overlaps_pending_generators(self):
        _, overlaps, _ = self.scheduler_maintenance_trace(delays={"canonical": 0.2, "replay": 0.2})
        self.assertFalse([(name, owners) for name, owners in overlaps
                          if name in ("canonical", "replay") and owners & {"canonical", "replay"}])

    def test_scheduler_pair_waits_for_timed_out_transport_but_probes_are_independent(self):
        for blocked in ("canonical", "replay"):
            with self.subTest(blocked=blocked):
                m._running.clear()
                starts, _, probes = self.scheduler_maintenance_trace(duration=66, delays={blocked: 12})
                first = next(tick for name, tick in starts if name == blocked)
                pair = [(name, tick) for name, tick in starts if name in ("canonical", "replay")]
                self.assertFalse([(name, tick) for name, tick in pair if first < tick < first + 12])
                self.assertTrue(any(tick >= first + 12 for _, tick in pair))
                self.assertEqual(probes, [0, 30, 60])
                self.assertEqual([tick for name, tick in starts if name == "recovery"], [0, 30, 60])

    def test_scheduler_normal_cadence_and_automatic_return_from_catchup(self):
        for caught_up_at in (None, 0.5):
            with self.subTest(caught_up_at=caught_up_at):
                m._running.clear()
                starts, _, _ = self.scheduler_maintenance_trace(
                    lag=65 if caught_up_at is None else 66, duration=16, caught_up_at=caught_up_at)
                for name in ("canonical", "replay"):
                    ticks = [tick for key, tick in starts if key == name]
                    if caught_up_at is not None:
                        self.assertGreater(len([t for t in ticks if t < 1]), 2)
                    gaps = [b - a for a, b in zip(ticks, ticks[1:]) if b > 1]
                    self.assertGreaterEqual(len(gaps), 2)
                    self.assertTrue(all(5 - 1e-6 <= gap <= 5.05 for gap in gaps), ticks)

    def test_configured_telegram_scheduler_rejection_backoff_and_recovery_without_pg(self):
        incident = self.qualify()
        requests = []
        collector_alerts = []
        client_type = m.httpx.Client
        def transport(request):
            self.assertEqual(str(request.url), "https://api.telegram.org/botsynthetic-only/sendMessage")
            self.assertEqual(json.loads(request.content)["chat_id"], "-1")
            with sqlite3.connect(self.path) as reader:
                payload, = reader.execute("SELECT payload FROM projections WHERE kind='alerts' "
                    "AND json_extract(payload,'$.state')='sending' AND json_extract(payload,'$.text')=?",
                    (json.loads(request.content)["text"],)).fetchone()
            barrier = json.loads(payload)
            if barrier["incident_id"] != incident["incident_id"]:
                collector_alerts.append(barrier["alert_id"])
                return m.httpx.Response(200, json={"ok": True, "result": {"message_id": 100}})
            requests.append((barrier["alert_id"], barrier["attempt_id"], m._dt(m._stamp())))
            if len(requests) == 1:
                return m.httpx.Response(429, json={"ok": False, "parameters": {"retry_after": 30}})
            return m.httpx.Response(200, json={"ok": True, "result": {"message_id": len(requests)}})
        def pg_down():
            raise OSError("Synthetic PostgreSQL outage")
        with patch.dict(os.environ, {"MONITORING_TELEGRAM_BOT_TOKEN": "synthetic-only", "MONITORING_TELEGRAM_CHAT_ID": "-1"}), \
                patch.object(m.httpx, "Client", side_effect=lambda **kwargs:
                             client_type(transport=m.httpx.MockTransport(transport), **kwargs)):
            with patch(__name__ + ".NOW", NOW + timedelta(seconds=30)):
                self.run_scheduler({}, pg_down, None, duration=36, through_main=True)
            self.assertEqual(len(requests), 2)
            self.assertEqual([r[0] for r in requests], [incident["incident_id"] + ":open"] * 2)
            self.assertNotEqual(requests[0][1], requests[1][1])
            retry_seconds = (requests[1][2] - requests[0][2]).total_seconds()
            self.assertGreaterEqual(retry_seconds, 30)
            self.assertEqual(self.records("alerts")[0]["state"], "sent")
            self.assertTrue(m._get(self.db, "state", "replay")["errors"])
            self.assertTrue(collector_alerts)
            self.assertFalse(m._get(self.db, "state", "cleanup")["errors"])
            self.add(event(70, outcome="success"), event(100, outcome="success"), seconds=100)
            with patch(__name__ + ".NOW", NOW + timedelta(seconds=100)), patch.object(m, "ingest_events", self.pg.ingest):
                self.run_scheduler({}, lambda: self.pg, None, duration=1, through_main=True)
        self.assertEqual(len(requests), 3)
        self.assertEqual(requests[2][0], incident["incident_id"] + ":recovered")
        self.assertEqual({a["state"] for a in self.records("alerts")}, {"sent"})
        outcomes = [json.loads(r[0])["outcome"] for r in self.db.execute("SELECT envelope FROM events WHERE "
                    "json_extract(envelope,'$.component')='alert_transport' AND json_extract(envelope,'$.kind')='outcome' "
                    "AND incident_id=? ORDER BY occurred_at", (incident["incident_id"],))]
        self.assertEqual(outcomes, ["failure", "success", "success"])
        print(m._json({"configured_telegram_requests": len(requests), "synthetic_clock_retry_seconds": retry_seconds,
                       "pg_independent_dispatch": True, "recovery_notifications": 1}))

    def test_configured_telegram_scheduler_timeout_and_ambiguous_restart_never_resend(self):
        requests = []
        client_type = m.httpx.Client
        def transport(request):
            requests.append(mode)
            if mode == "timeout":
                raise m.httpx.ReadTimeout("Synthetic lost Telegram response", request=request)
            return m.httpx.Response(500, json={"ok": False})
        with patch.dict(os.environ, {"MONITORING_TELEGRAM_BOT_TOKEN": "synthetic-only", "MONITORING_TELEGRAM_CHAT_ID": "-1"}), \
                patch.object(m.httpx, "Client", side_effect=lambda **kwargs:
                             client_type(transport=m.httpx.MockTransport(transport), **kwargs)), \
                patch.object(m, "ingest_events", self.pg.ingest):
            for mode in ("timeout", "ambiguous"):
                with self.subTest(mode=mode):
                    self.add(event(outcome="uncertain", scope={"kind": "task", "id": mode}))
                    pending = next(a for a in self.records("alerts") if a["state"] == "pending")
                    self.run_scheduler({}, lambda: self.pg, None, duration=1, through_main=True)
                    alert = m._get(self.db, "alerts", pending["alert_id"])
                    self.assertEqual(alert["state"], "uncertain")
                    retained = self.records("alerts")
                    self.db.close()
                    self.db = m.open_spool(self.path)
                    restored = m._get(self.db, "alerts", alert["alert_id"])
                    self.assertEqual((restored["state"], restored["attempt_id"]), ("uncertain", alert["attempt_id"]))
                    self.assertFalse(self.replay()["errors"])
                    with patch(__name__ + ".NOW", NOW + timedelta(seconds=100)):
                        self.run_scheduler({}, lambda: self.pg, None, duration=1, through_main=True)
                    self.assertEqual(len(requests), len(retained))
        self.assertEqual(requests, ["timeout", "ambiguous"])

    def test_scheduler_burst_and_probe_deadlines_ignore_slow_maintenance_and_sender(self):
        self.add(*(event(outcome="uncertain", scope={"kind": "task", "id": str(n)}) for n in range(64)))
        release = m.threading.Event()
        sent, starts = [], []
        def slow_connect():
            release.wait(5)
            raise OSError()
        def sender(text, identity):
            sent.append((identity, time.monotonic()))
            release.wait(5)
            return {"outcome": "sent"}
        def probe():
            starts.append(time.monotonic())
            raise OSError()
        try:
            with patch.object(m, "_diagnostic"):
                self.run_scheduler({"ghost": probe}, slow_connect, sender, through_main=True)
            self.assertEqual(len(sent), 64)
            self.assertLess(max(t for _, t in sent), 60)
            self.assertEqual(len(starts), 3)
            self.assertTrue(all(abs((b - a) - 30) < 0.2 for a, b in zip(starts, starts[1:])), starts)
            incident = next(i for i in self.records("incidents") if i["component"] == "ghost")
            self.assertLessEqual((m._dt(incident["qualified_at"]) - NOW).total_seconds(), 65)
            self.assertFalse(m._get(self.db, "state", "cleanup")["errors"])
            self.assertTrue(m._get(self.db, "state", "replay")["errors"])
            self.assertEqual(m._get(self.db, "state", "probe:ghost")["missed_deadlines"], 0)
            missing = m._get(self.db, "state", "monitor")["missing_tasks"]
            self.assertIn(["generation", "loop"], missing)
            self.assertIn(["telegram_native", "source_task"], missing)
        finally:
            release.set()
            for thread, _ in list(m._running.values()):
                thread.join(1)

    def test_configured_tasks_and_vantages_do_not_replace_each_other(self):
        specs = [{"component": "worker", "operation": task, "vantage": vantage,
                  "kind": "http", "url": "https://synthetic.invalid"}
                 for task, vantage in (("generate", "local"), ("publish", "local"), ("publish", "external"))]
        def configured(spec):
            def run():
                if spec.get("operation") == "generate":
                    raise OSError()
                return True
            return run
        with patch.object(m, "_configured_probe", side_effect=configured):
            probes, _ = m._configured_probes(specs, self.path)
        self.assertEqual(sum(getattr(p, "component", None) == "worker" for p in probes.values()), 3)
        for seconds in (0, 30, 60):
            self.collect(seconds, probes)
        health = [h for h in self.records("health") if h["component"] == "worker"]
        self.assertEqual({(h["task"], h["vantage"]) for h in health},
                         {("generate", "local"), ("publish", "local"), ("publish", "external")})
        self.assertEqual(len([i for i in self.records("incidents") if i["component"] == "worker"]), 1)
        self.assertNotIn("worker", m._get(self.db, "state", "monitor")["missing_components"])

    def test_scheduler_healthy_transport_sends_whole_burst(self):
        self.add(*(event(outcome="uncertain", scope={"kind": "task", "id": str(n)}) for n in range(64)))
        sent = []
        with patch.object(m, "ingest_events", self.pg.ingest):
            self.run_scheduler({}, lambda: self.pg,
                               lambda text, identity: sent.append((identity, time.monotonic())) or {"outcome": "sent"},
                               duration=2)
        self.assertEqual(len({identity for identity, _ in sent}), 64)
        self.assertLess(max(t for _, t in sent), 60)
        self.assertTrue(all(a["state"] == "sent" for a in self.records("alerts")))

    def test_scheduler_checks_empty_sender_queue_once_per_batch(self):
        queries = []
        self.db.set_trace_callback(queries.append)
        try:
            with patch.object(m, "ingest_events", self.pg.ingest):
                self.run_scheduler({}, lambda: self.pg,
                                   lambda *_: self.fail("Empty queue must not send"), duration=11)
        finally:
            self.db.set_trace_callback(None)
        reads = [q for q in queries if q.startswith("SELECT id,payload FROM projections WHERE kind='alerts'")]
        self.assertEqual(len(reads), 3)  # One query at 0, 5 and 10 seconds, rather than 192.

    def test_scheduler_keeps_suppressing_after_a_dashboard_only_alert(self):
        self.add(*(event(outcome="uncertain", scope={"kind": "task", "id": str(n)}) for n in range(3)))
        self.assertEqual(len(self.records("alerts")), 3)
        with patch.dict(os.environ, {"MONITORING_TELEGRAM_ENABLED": "false"}), \
             patch.object(m, "ingest_events", self.pg.ingest):
            self.run_scheduler({}, lambda: self.pg,
                               lambda *_: self.fail("Dashboard-only alerts must not send"), duration=1)
        self.assertEqual([a["state"] for a in self.records("alerts")], ["suppressed"] * 3)

    def test_same_success_attempt_extra_boundary_is_not_second_success(self):
        self.add(event(attempt_id="failure"), event(10, outcome="success", attempt_id="success"),
                 event(20, attempt_id="failure"), event(30, outcome="success", attempt_id="success"), seconds=30)
        self.assertEqual(self.records("incidents")[0]["lifecycle"], "active")
        self.add(event(40, outcome="success"), seconds=40)
        self.assertEqual(self.records("incidents")[0]["lifecycle"], "recovered")

    def test_overdue_other_completion_and_idle_alone_do_not_recover(self):
        deadline = m._stamp(NOW - timedelta(seconds=300))
        sample = {"execution_state": "running", "eligible_count": 1, "heartbeat_at": m._stamp(NOW),
                  "next_due_at": deadline}
        self.collect(0, {"worker": lambda: sample})
        sample.update(execution_state="idle", eligible_count=0,
                      last_progress_at=m._stamp(NOW + timedelta(seconds=10)),
                      completed_deadline=m._stamp(NOW - timedelta(seconds=301)))
        self.collect(30, {"worker": lambda: sample})
        self.collect(60, {"worker": lambda: sample})
        self.assertEqual(self.records("incidents")[0]["lifecycle"], "active")

    def test_collection_error_persistence_failure_still_diagnoses(self):
        with patch.object(m, "_put", side_effect=sqlite3.OperationalError("full")), \
             patch.object(m, "_diagnostic") as log:
            m._collector_status(self.db, "cleanup", NOW, [{"code": "postgres_cleanup_unavailable"}])
        self.assertEqual([call.args[0] for call in log.call_args_list],
                         ["postgres_cleanup_unavailable", "collector_status_unavailable"])

    def test_scheduler_stuck_probe_reports_again_without_overlapping_calls(self):
        release = m.threading.Event()
        starts = []
        def stuck():
            starts.append(time.monotonic())
            release.wait(5)
            return event(outcome="success")
        try:
            with patch.object(m, "ingest_events", self.pg.ingest):
                self.run_scheduler({"postgres": stuck}, lambda: self.pg, lambda *_: {"outcome": "sent"})
            self.assertEqual(len(starts), 1)
            incident = next(i for i in self.records("incidents") if i["component"] == "postgres")
            self.assertLessEqual((m._dt(incident["qualified_at"]) - NOW).total_seconds(), 65)
            self.assertEqual(incident["lifecycle"], "active")
        finally:
            release.set()
            for thread, _ in list(m._running.values()):
                thread.join(1)

    def test_boundary_helper_heartbeats_passes_and_progress_keep_actual_times(self):
        from newsletter import monitoring_observations as observations
        captured = []
        with patch.object(observations, "record_event", side_effect=lambda e: captured.append(e) or "persisted"), \
             patch.object(observations, "queue_sample", return_value={}):
            observations.heartbeat("generation")
            observations.observe("generation", "loop", "expected", code="loop_pass_completed")
            observations.observe("generation", "save", "success", progress=True)
            observations.heartbeat("publication")
        for n, e in enumerate(captured):
            e["occurred_at"] = m._stamp(NOW + timedelta(seconds=n * 10))
            for field in tuple(e["detail"]):
                if field.endswith("_at"):
                    e["detail"][field] = e["occurred_at"]
        self.add(*captured, seconds=30)
        health = m._get(self.db, "health", m._json(["generation", "loop", "local"]))
        self.assertIsNone(health["heartbeat_at"])
        self.assertEqual(health["pass_entered_at"], m._stamp(NOW))
        self.assertEqual(health["last_pass_at"], m._stamp(NOW + timedelta(seconds=10)))
        self.assertEqual(health["last_success_at"], m._stamp(NOW + timedelta(seconds=20)))
        self.assertEqual(health["last_progress_at"], health["last_success_at"])
        self.assertIsNone(health["eligible_count"])
        self.assertIsNone(health["next_due_at"])
        self.assertEqual(health["status"], "unknown")  # heartbeat is known, queue sample is not
        old = dict(captured[0], event_id=str(uuid4()), occurred_at=m._stamp(NOW - timedelta(seconds=10)))
        old["detail"] = {"heartbeat_at": old["occurred_at"]}
        self.add(old, seconds=120)
        health = m._get(self.db, "health", m._json(["generation", "loop", "local"]))
        self.assertIsNone(health["heartbeat_at"])
        self.assertEqual(health["last_boundary_at"], m._stamp(NOW + timedelta(seconds=20)))
        self.assertEqual(health["status"], "unknown")  # old entry is not independent liveness

    def test_exact_membership_includes_all_corresponding_incidents(self):
        self.add(event(code="one"), event(1, code="two"), seconds=1)
        success = event(30, outcome="success", code="available")
        self.add(success, seconds=30)
        members = self.db.execute("SELECT incident_id FROM incident_events WHERE event_id=?", (success["event_id"],)).fetchall()
        self.assertEqual({r[0] for r in members}, {i["incident_id"] for i in self.records("incidents")})
        self.db.close()
        self.db = m.open_spool(self.path)
        self.assertEqual(self.db.execute("SELECT count(*) FROM incident_events WHERE event_id=?", (success["event_id"],)).fetchone()[0], 2)

    def test_boundary_pass_is_not_progress_or_uncertain_reconciliation(self):
        failure = event(component="generation", operation="loop", code="loop_failed")
        heartbeat = event(10, component="generation", operation="loop", kind="heartbeat", outcome=None, code="loop_entered")
        passed = event(20, component="generation", operation="loop", outcome="expected", code="loop_pass_completed")
        self.add(failure, heartbeat, passed, seconds=20)
        health = m._get(self.db, "health", m._json(["generation", "loop", "local"]))
        self.assertEqual(health["last_pass_at"], passed["occurred_at"])
        self.assertNotIn("last_progress_at", health)
        self.assertNotIn("last_success_at", health)
        self.assertEqual(self.records("incidents")[0]["lifecycle"], "active")

    @contextmanager
    def real_pg(self):
        dsn = os.environ.get("MONITOR_TEST_DATABASE_URL")
        if not dsn:
            self.skipTest("requires disposable MONITOR_TEST_DATABASE_URL")
        schema = "monitor_check_" + uuid4().hex
        with m.psycopg.connect(dsn, autocommit=True) as admin:
            admin.execute(f"CREATE SCHEMA {schema}")
            def connect():
                return m.psycopg.connect(dsn, options=f"-c search_path={schema}")
            try:
                from newsletter.monitoring_events import initialize_schema
                with connect() as conn:
                    initialize_schema(conn)
                    m.initialize_projection_schema(conn)
                    m.initialize_projection_schema(conn)
                yield connect
            finally:
                admin.execute(f"DROP SCHEMA {schema} CASCADE")

    def test_real_pg_old_recovered_projections_and_membership_replay(self):
        with self.real_pg() as connect:
            first = self.qualify()
            self.add(event(60, outcome="success"), event(90, outcome="success"), seconds=90)
            self.add(event(120), event(150), seconds=150)
            late = event(20)
            self.add(late, seconds=180)
            # One success can correspond to multiple error categories, not just
            # the final incident_id in the legacy single-assignment column.
            self.add(event(160, code="other"), seconds=180)
            success = event(190, outcome="success", code="available")
            self.add(success, seconds=190)
            expected = {tuple(r) for r in self.db.execute("SELECT incident_id,event_id FROM incident_events")}
            for _ in range(3):
                result = m.replay_once(self.db, now=NOW + timedelta(seconds=200), connect=connect)
                self.assertFalse(result["errors"])
            with connect() as conn:
                actual = set(conn.execute("SELECT incident_id,event_id FROM newsletter_monitoring_incident_events").fetchall())
                self.assertEqual(actual, expected)
                self.assertEqual({i for i, e in actual if e == late["event_id"]}, {first["incident_id"]})
                self.assertEqual(len([i for i, e in actual if e == success["event_id"]]), 2)
            future = NOW + timedelta(days=31)
            # Dirty recovered projections/memberships must still replay at >30
            # days after a fresh spool connection.
            with self.db:
                self.db.execute("UPDATE projections SET dirty=1")
                self.db.execute("UPDATE incident_events SET acknowledged=0")
            self.db.close()
            self.db = m.open_spool(self.path)
            for _ in range(4):
                self.assertFalse(m.cleanup_once(self.db, now=future, connect=connect)["errors"])
                self.assertFalse(m.replay_once(self.db, now=future, connect=connect)["errors"])
            with connect() as conn:
                self.assertEqual(set(conn.execute("SELECT incident_id,event_id FROM newsletter_monitoring_incident_events").fetchall()), expected)
                self.assertTrue(all(not r[0] for r in conn.execute("SELECT detail_expired FROM newsletter_monitoring_incidents")))
                self.assertEqual(conn.execute("SELECT count(*) FROM newsletter_monitoring_incidents").fetchone()[0], 3)
            self.assertEqual({tuple(r) for r in self.db.execute("SELECT incident_id,event_id FROM incident_events")}, expected)

    def test_real_pg_native_preinsert_completion_reentry_and_archived_attempt(self):
        with self.real_pg() as connect:
            item = event(-700, operation="generate", attempt_id="durable-attempt")
            with connect() as conn:
                m.ingest_events(conn, [item])
            with self.db:
                m._set_cursor(self.db, "durable_dedup", True)
            m.accept_event(self.db, item)
            self.collect()
            self.assertFalse(self.records("incidents"))
            m.replay_once(self.db, now=NOW, connect=connect)
            with connect() as conn:
                self.assertEqual(conn.execute("SELECT count(*) FROM newsletter_monitoring_completions").fetchone()[0], 0)
            self.collect()
            before = self.records("incidents")[0]
            self.assertFalse(m.replay_once(self.db, now=NOW, connect=connect)["errors"])
            with connect() as conn:
                self.assertEqual(conn.execute("SELECT digest FROM newsletter_monitoring_completions WHERE event_id=%s",
                                              (item["event_id"],)).fetchone()[0],
                                 m.hashlib.sha256(m._json(m.validate_event(item)).encode()).hexdigest())
                self.assertEqual(conn.execute("SELECT incident_id,attempt_id,successful FROM newsletter_monitoring_attempts").fetchall(),
                                 [(before["incident_id"], "durable-attempt", False)])
                members = conn.execute("SELECT incident_id,event_id FROM newsletter_monitoring_incident_events").fetchall()
            self.reclaim()
            m.accept_event(self.db, item)
            m.replay_once(self.db, now=NOW, connect=connect)
            self.collect()
            self.assertEqual(self.records("incidents"), [before])
            late = event(-690, operation="generate", attempt_id="durable-attempt")
            m.accept_event(self.db, late)
            m.replay_once(self.db, now=NOW, connect=connect)
            m.replay_once(self.db, now=NOW, connect=connect)
            self.collect()
            self.assertEqual((self.records("incidents")[0]["occurrence_count"], self.records("incidents")[0]["attempt_count"]), (2, 1))
            with connect() as conn:
                self.assertEqual(conn.execute("SELECT incident_id,event_id FROM newsletter_monitoring_incident_events").fetchall(), members)

    def test_real_pg_saturated_legacy_spool_migrates_and_resumes_cursor(self):
        """Real page cap, COPY-built PG evidence, no patched storage allowance."""
        with self.real_pg() as connect:
            seeds = [event(), event(30)]
            self.add(*seeds, seconds=30)
            self.send()
            for _ in range(3):
                self.assertFalse(m.replay_once(self.db, now=NOW, connect=connect)["errors"])
            retained = {kind: self.records(kind) for kind in ("incidents", "alerts")}
            members = {tuple(r) for r in self.db.execute("SELECT incident_id,event_id FROM incident_events")}
            with self.db:
                self.db.execute("UPDATE events SET envelope='',acknowledged=0,blocked=2")
                self.db.execute("UPDATE incident_events SET acknowledged=0")
            with connect() as conn:
                conn.execute("DELETE FROM newsletter_monitoring_completions")
                conn.execute("DELETE FROM newsletter_monitoring_incident_events")
                template = m.validate_event(event(outcome="expected"))
                cap = self.db.execute("PRAGMA max_page_count").fetchone()[0]
                page_size = self.db.execute("PRAGMA page_size").fetchone()[0]
                target = cap - (m.METADATA_RESERVE + 65536) // page_size
                count = 0
                # Fill actual live pages with legacy identity records, not a
                # synthetic BUDGET override or an unrelated padding table.
                with conn.cursor().copy("COPY newsletter_monitoring_events(event_id,occurred_at,envelope) FROM STDIN") as copy:
                    for batch in range(1000):
                        live = (self.db.execute("PRAGMA page_count").fetchone()[0]
                                - self.db.execute("PRAGMA freelist_count").fetchone()[0])
                        if live >= target:
                            break
                        tombstones = []
                        for n in range(100):
                            identity = f"legacy:{batch:04}:{n:03}:" + "i" * 120
                            item = dict(template, event_id=identity, operation_id=identity, attempt_id=identity)
                            raw = m._json(item)
                            digest = m.hashlib.sha256(raw.encode()).hexdigest()
                            copy.write_row((identity, item["occurred_at"], m.Jsonb(item)))
                            tombstones.append((identity, item["occurred_at"], "", digest, n % 2, 1, None, 0 if n % 2 else 2))
                        with self.db:
                            self.db.executemany("INSERT INTO events VALUES (?,?,?,?,?,?,?,?)", tombstones)
                        count += len(tombstones)
                    else:
                        self.fail("Legacy fixture did not reach the real page boundary")
            self.assertGreater(count, 1000)
            legacy_count = self.db.execute("SELECT count(*) FROM events").fetchone()[0]
            self.db.close()
            self.db = m.open_spool(self.path)
            self.assertEqual(self.db.execute("PRAGMA max_page_count").fetchone()[0], cap)
            with self.db:
                self.assertFalse(m._room(self.db, 0, NOW))
            fresh = event(60, outcome="expected")
            batch = {"events": [fresh], "next_cursor": {"position": 1}, "coverage": {}}
            with patch.object(m, "_diagnostic"):
                blocked = self.collect(60, canonical_reader=lambda **_: batch)
            self.assertTrue(blocked["errors"])
            self.assertIsNone(m._cursor(self.db, "canonical"))
            self.assertIsNone(self.db.execute("SELECT 1 FROM events WHERE event_id=?", (fresh["event_id"],)).fetchone())
            # Each pass migrates at most 100 completion proofs; leave a small
            # fixed margin for dirty projections and the failed collection event.
            for _ in range((legacy_count + 99) // 100 + 10):
                self.assertFalse(m.replay_once(self.db, now=NOW + timedelta(seconds=60), connect=connect)["errors"])
                if not self.db.execute("SELECT 1 FROM events WHERE envelope='' AND blocked<>4 LIMIT 1").fetchone():
                    break
            else:
                self.fail("Bounded legacy completion migration did not finish")
            with connect() as conn:
                proofs = dict(conn.execute("SELECT event_id,digest FROM newsletter_monitoring_completions"))
                for row in self.db.execute("SELECT event_id,digest FROM events WHERE envelope=''"):
                    self.assertEqual(proofs[row["event_id"]], row["digest"])
                self.assertEqual(set(conn.execute("SELECT incident_id,event_id FROM newsletter_monitoring_incident_events")), members)
            before_live = (self.db.execute("PRAGMA page_count").fetchone()[0]
                           - self.db.execute("PRAGMA freelist_count").fetchone()[0])
            for _ in range((legacy_count + 999) // 1000 + 1):
                with self.db:
                    if m._room(self.db, len(m._json(fresh)), NOW):
                        break
            else:
                self.fail("Committed proofs did not release page headroom")
            after_live = (self.db.execute("PRAGMA page_count").fetchone()[0]
                          - self.db.execute("PRAGMA freelist_count").fetchone()[0])
            self.assertLess(after_live, before_live)
            self.assertTrue(m._cursor(self.db, "durable_dedup"))
            self.assertIsNone(self.db.execute("SELECT 1 FROM events WHERE event_id=?", (seeds[0]["event_id"],)).fetchone())
            self.assertFalse(self.collect(60, canonical_reader=lambda **_: batch)["errors"])
            self.assertEqual(m._cursor(self.db, "canonical"), {"position": 1})
            for _ in range(4):
                self.assertFalse(m.replay_once(self.db, now=NOW + timedelta(seconds=60), connect=connect)["errors"])
                self.collect(60)
            self.assertEqual(tuple(self.db.execute("SELECT acknowledged,processed,blocked FROM events WHERE event_id=?",
                                                   (fresh["event_id"],)).fetchone()), (1, 1, 4))
            self.db.close()
            self.db = m.open_spool(self.path)
            returning = {"events": seeds + [fresh], "next_cursor": {"position": 2}, "coverage": {}}
            self.assertFalse(self.collect(60, canonical_reader=lambda **_: returning)["errors"])
            for _ in range(3):
                self.assertFalse(m.replay_once(self.db, now=NOW + timedelta(seconds=60), connect=connect)["errors"])
                self.collect(60)
            self.assertEqual(m._cursor(self.db, "canonical"), {"position": 2})
            self.send(60, lambda *_: self.fail("Migration/restart must not resend"))
            self.assertEqual({kind: self.records(kind) for kind in retained}, retained)
            with connect() as conn:
                self.assertEqual(set(conn.execute("SELECT incident_id,event_id FROM newsletter_monitoring_incident_events")), members)
                for alert in retained["alerts"]:
                    self.assertEqual(conn.execute("SELECT payload FROM newsletter_monitoring_alerts WHERE alert_id=%s",
                                                  (alert["alert_id"],)).fetchone()[0], alert)

    def test_real_pg_replay_yield_preserves_newer_boundary_and_alert_versions(self):
        with self.real_pg() as connect:
            first = event(attempt_id="yield-attempt", operation="generate",
                          retry={"state": "exhausted", "attempt": 2, "next_at": None})
            self.add(first)
            incident = self.records("incidents")[0]
            alert = self.records("alerts")[0]
            work = m._replay(self.db, now=NOW + timedelta(seconds=700), connect=connect)
            transfer = next(work)  # Snapshot includes the old attempt eligible for archival.
            boundary = event(10, attempt_id=first["attempt_id"], operation="generate")
            self.add(boundary, seconds=30)
            calls = []
            self.send(30, lambda text, key: calls.append(key) or {"outcome": "sent", "message_id": "yield-receipt"})
            newer = {kind: self.records(kind)[0] for kind in ("incidents", "alerts")}
            self.assertEqual((newer["incidents"]["occurrence_count"], newer["incidents"]["attempt_count"]), (2, 1))
            with self.assertRaises(StopIteration) as done:
                work.send(transfer())
            self.assertFalse(done.exception.value["errors"])
            for kind, old in (("incidents", incident), ("alerts", alert)):
                key = old["incident_id"] if kind == "incidents" else old["alert_id"]
                row = self.db.execute("SELECT version,dirty,payload FROM projections WHERE kind=? AND id=?", (kind, key)).fetchone()
                self.assertGreater(row["version"], old["projection_version"])
                self.assertEqual(row["dirty"], 1)
                self.assertEqual(json.loads(row["payload"]), newer[kind])
            expected = {tuple(r) for r in self.db.execute("SELECT incident_id,event_id FROM incident_events")}
            self.assertTrue({(incident["incident_id"], e["event_id"]) for e in (first, boundary)} <= expected)
            for _ in range(4):
                self.assertFalse(m.replay_once(self.db, now=NOW + timedelta(seconds=700), connect=connect)["errors"])
            self.db.close()
            self.db = m.open_spool(self.path)
            # A further boundary must restore the archived attempt before it is
            # projected, rather than incrementing the distinct-attempt count.
            late = event(20, attempt_id=first["attempt_id"], operation="generate")
            self.assertEqual(m.accept_event(self.db, late), "stored")
            self.assertFalse(m.replay_once(self.db, now=NOW + timedelta(seconds=700), connect=connect)["errors"])
            self.collect(700)
            updated = m._get(self.db, "incidents", incident["incident_id"])
            self.assertEqual((updated["occurrence_count"], updated["attempt_count"]), (3, 1))
            expected.add((incident["incident_id"], late["event_id"]))
            for _ in range(3):
                self.assertFalse(m.replay_once(self.db, now=NOW + timedelta(seconds=700), connect=connect)["errors"])
            self.send(700, lambda *_: self.fail("Yield/restart must not resend"))
            self.assertEqual(calls, [alert["alert_id"]])
            with connect() as conn:
                self.assertEqual(set(conn.execute("SELECT incident_id,event_id FROM newsletter_monitoring_incident_events")), expected)
                self.assertEqual(conn.execute("SELECT occurrence_count,attempt_count FROM newsletter_monitoring_incidents WHERE incident_id=%s",
                                              (incident["incident_id"],)).fetchone(), (3, 1))
                self.assertEqual(conn.execute("SELECT payload FROM newsletter_monitoring_alerts WHERE alert_id=%s",
                                              (alert["alert_id"],)).fetchone()[0], newer["alerts"])
                self.assertEqual(conn.execute("SELECT count(*) FROM newsletter_monitoring_attempts WHERE incident_id=%s AND attempt_id=%s AND NOT successful",
                                              (incident["incident_id"], first["attempt_id"])).fetchone()[0], 1)

    def test_real_pg_scheduled_cleanup_preserves_uncertainty_and_canonical_sentinels(self):
        with self.real_pg() as connect:
            # Minimal canonical sentinels, confined to the disposable schema.
            canonical = {
                "newsletter_captures": "id bigint PRIMARY KEY, captured_at timestamptz, raw_content text",
                "newsletter_source_assessments": "id bigint PRIMARY KEY, result jsonb",
                "newsletter_publications": "story_id bigint PRIMARY KEY, mutation_pending boolean",
            }
            with connect() as conn:
                for table, columns in canonical.items():
                    conn.execute(f"CREATE TABLE {table} ({columns})")
                conn.execute("INSERT INTO newsletter_captures VALUES (1,%s,'Saved source')", (NOW,))
                conn.execute("INSERT INTO newsletter_source_assessments VALUES (1,'{\"evidence\":\"saved\"}')")
                conn.execute("INSERT INTO newsletter_publications VALUES (1,true)")
                before = {table: conn.execute(f"SELECT row_to_json(t) FROM {table} t").fetchall() for table in canonical}
            for _ in range(105):
                self.assertEqual(m.accept_event(self.db, event(outcome="expected")), "stored")
            self.collect()
            self.collect()  # Collection is bounded to 100 events per pass.
            incident = self.qualify()
            self.send(sender=lambda *_: {"outcome": "uncertain"})
            alert = self.records("alerts")[0]
            recent = event(2 * 86400, outcome="expected")
            self.add(recent, seconds=60)
            for _ in range(3):
                self.assertFalse(m.replay_once(self.db, now=NOW + timedelta(seconds=60), connect=connect)["errors"])
            with connect() as conn:
                self.assertGreater(conn.execute("SELECT count(*) FROM newsletter_monitoring_events").fetchone()[0], 100)
                details_before = conn.execute("SELECT event_id,envelope FROM newsletter_monitoring_events ORDER BY event_id").fetchall()
            sqlite_before = [tuple(r) for r in self.db.execute("SELECT * FROM events ORDER BY event_id")]
            members_before = [tuple(r) for r in self.db.execute("SELECT * FROM incident_events ORDER BY incident_id,event_id")]
            self.db.close()
            self.db = m.open_spool(self.path)
            future = NOW + timedelta(days=31)
            with patch(__name__ + ".NOW", future):
                self.run_scheduler({}, connect, lambda *_: self.fail("Uncertain send must stay held"), duration=125)
            cleanup = m._get(self.db, "state", "cleanup")
            self.assertFalse(cleanup["errors"])
            self.assertGreaterEqual(m._dt(cleanup["last_attempted_at"]), future + timedelta(seconds=120))
            self.assertEqual([tuple(r) for r in self.db.execute("SELECT * FROM events ORDER BY event_id")], sqlite_before)
            self.assertEqual([tuple(r) for r in self.db.execute("SELECT * FROM incident_events ORDER BY incident_id,event_id")], members_before)
            retained = m._get(self.db, "alerts", alert["alert_id"])
            self.assertEqual((retained["state"], retained["attempt_id"]), ("uncertain", alert["attempt_id"]))
            self.assertEqual(retained, alert)
            self.assertFalse(m._get(self.db, "incidents", incident["incident_id"])["detail_expired"])
            with connect() as conn:
                self.assertEqual(conn.execute("SELECT event_id,envelope FROM newsletter_monitoring_events ORDER BY event_id").fetchall(), details_before)
                self.assertEqual(conn.execute("SELECT state,attempt_id,detail_expired FROM newsletter_monitoring_alerts WHERE alert_id=%s",
                                              (alert["alert_id"],)).fetchone(), ("uncertain", alert["attempt_id"], False))
                self.assertEqual(conn.execute("SELECT lifecycle,detail_expired FROM newsletter_monitoring_incidents WHERE incident_id=%s",
                                              (incident["incident_id"],)).fetchone(), ("active", False))
                self.assertEqual({table: conn.execute(f"SELECT row_to_json(t) FROM {table} t").fetchall() for table in canonical}, before)

    def test_real_pg_membership_after_event_ack_and_actual_commit_crash(self):
        with self.real_pg() as connect:
            item = event(outcome="uncertain")
            m.accept_event(self.db, item)
            self.assertFalse(m.replay_once(self.db, now=NOW, connect=connect)["errors"])
            self.collect()
            expected = self.db.execute("SELECT incident_id,event_id FROM incident_events").fetchone()
            # Pressure may evict already-ingested envelope bytes before the
            # newly assigned membership has reached PostgreSQL.
            with self.db:
                self.db.execute("UPDATE events SET envelope='' WHERE acknowledged=1")
            class CommitCrash:
                def __enter__(wrapper):
                    wrapper.conn = connect()
                    return wrapper
                def __exit__(wrapper, *args):
                    wrapper.conn.close()
                def __getattr__(wrapper, name):
                    return getattr(wrapper.conn, name)
                def commit(wrapper):
                    wrapper.conn.commit()
                    raise Crash()
            with self.assertRaises(Crash):
                m.replay_once(self.db, now=NOW, connect=CommitCrash)
            self.assertEqual(self.db.execute("SELECT acknowledged FROM incident_events").fetchone()[0], 0)
            stale = self.db.execute("SELECT * FROM projections WHERE kind='incidents'").fetchall()
            with self.db:
                data = self.records("incidents")[0]
                m._put(self.db, "incidents", data["incident_id"], dict(data, occurrence_count=99), NOW)
            self.assertFalse(m.replay_once(self.db, now=NOW, connect=connect)["errors"])
            with connect() as conn:
                m._project_pg(conn, stale)
                self.assertEqual(conn.execute("SELECT incident_id,event_id FROM newsletter_monitoring_incident_events").fetchall(), [tuple(expected)])
                self.assertEqual(conn.execute("SELECT occurrence_count FROM newsletter_monitoring_incidents").fetchone()[0], 99)
            self.assertEqual(self.db.execute("SELECT acknowledged FROM incident_events").fetchone()[0], 1)

    def test_real_pg_first_replay_after_31_days_preserves_detail_and_legacy_expired_data(self):
        with self.real_pg() as connect:
            self.qualify()
            self.send()
            self.add(event(60, outcome="success"), event(90, outcome="success"), seconds=90)
            self.send(100)
            incident = self.records("incidents")[0]
            with self.db:
                # Existing compatibility records are evidence, not a request to
                # restore lost text or reset historical expiry markers.
                alert = self.records("alerts")[0]
                alert["detail_expired"] = True
                alert.pop("text")
                m._put(self.db, "alerts", alert["alert_id"], alert, NOW)
                m._gap(self.db, "multiple", "detail_expired", NOW, 2)
            before = {kind: self.records(kind) for kind in ("incidents", "alerts")}
            events = {r[0]: json.loads(r[1]) for r in self.db.execute("SELECT event_id,envelope FROM events")}
            members = {tuple(r) for r in self.db.execute("SELECT incident_id,event_id FROM incident_events")}
            later = NOW + timedelta(days=31)
            m.cleanup_once(self.db, now=later, connect=connect)
            self.db.close()
            self.db = m.open_spool(self.path)
            result = m.replay_once(self.db, now=later, connect=connect)
            self.assertFalse(result["errors"])
            self.assertEqual(result["accepted"], len(events))
            for kind in before:
                self.assertEqual(self.records(kind), before[kind])
            with connect() as conn:
                self.assertEqual(dict(conn.execute("SELECT event_id,envelope FROM newsletter_monitoring_events").fetchall()), events)
                self.assertEqual(set(conn.execute("SELECT incident_id,event_id FROM newsletter_monitoring_incident_events").fetchall()), members)
                for kind in before:
                    key = next(iter(m.PROJECTIONS[kind]))
                    self.assertEqual([r[0] for r in conn.execute(f"SELECT payload FROM newsletter_monitoring_{kind} ORDER BY {key}")], before[kind])
            self.assertEqual(m._get(self.db, "incidents", incident["incident_id"])["lifecycle"], "recovered")
            self.assertEqual(m._get(self.db, "state", "gap:detail_expired")["dropped_events"], 2)
            self.assertTrue(all(r[0] for r in self.db.execute("SELECT acknowledged FROM incident_events")))

    def test_real_pg_conflicting_event_never_gets_membership(self):
        with self.real_pg() as connect:
            item = event(outcome="uncertain")
            self.add(item)
            with connect() as conn:
                m.ingest_events(conn, [dict(item, summary="Different original")])
            result = m.replay_once(self.db, now=NOW, connect=connect)
            self.assertEqual(result["errors"][0]["code"], "replay_conflict")
            with connect() as conn:
                self.assertEqual(conn.execute("SELECT count(*) FROM newsletter_monitoring_incident_events").fetchone()[0], 0)

    def test_real_pg_membership_rollback_and_no_age_expiry(self):
        with self.real_pg() as connect:
            self.qualify()
            class Rollback:
                def __enter__(wrapper):
                    wrapper.conn = connect()
                    wrapper.depth = 0
                    return wrapper
                def __exit__(wrapper, *args):
                    wrapper.conn.close()
                def __getattr__(wrapper, name):
                    return getattr(wrapper.conn, name)
                def transaction(wrapper):
                    @contextmanager
                    def transaction():
                        wrapper.depth += 1
                        try:
                            with wrapper.conn.transaction():
                                yield
                                if wrapper.depth == 1:
                                    raise Crash()
                        finally:
                            wrapper.depth -= 1
                    return transaction()
            with self.assertRaises(Crash):
                m.replay_once(self.db, now=NOW + timedelta(seconds=30), connect=Rollback)
            with connect() as conn:
                self.assertEqual(conn.execute("SELECT count(*) FROM newsletter_monitoring_incident_events").fetchone()[0], 0)
                self.assertEqual(conn.execute("SELECT count(*) FROM newsletter_monitoring_events").fetchone()[0], 0)
            self.assertTrue(all(r[0] == 0 for r in self.db.execute("SELECT acknowledged FROM incident_events")))
            m.replay_once(self.db, now=NOW + timedelta(seconds=30), connect=connect)
            m.cleanup_once(self.db, now=NOW + timedelta(days=30), connect=connect)
            with connect() as conn:
                self.assertEqual(conn.execute("SELECT count(*) FROM newsletter_monitoring_incident_events").fetchone()[0], 2)
            m.cleanup_once(self.db, now=NOW + timedelta(days=31), connect=connect)
            with connect() as conn:
                self.assertEqual(conn.execute("SELECT count(*) FROM newsletter_monitoring_incident_events").fetchone()[0], 2)

    def test_boundary_staleness_without_new_events_and_native_task_identity(self):
        samples = [event(component="generation", operation="loop", kind="heartbeat", outcome=None,
                         detail={"execution_state": "idle", "heartbeat_at": m._stamp(NOW), "eligible_count": 0})]
        samples += [event(component="telegram_native", operation=task, code=task, kind="heartbeat", outcome=None)
                    for task in ("announcement_task", "source_task")]
        self.add(*samples)
        self.collect(66)
        self.collect(96)
        incidents = [i for i in self.records("incidents") if i["code"] == "heartbeat_missing"]
        self.assertEqual(len(incidents), 3)
        self.assertTrue(all(i["qualified_at"] for i in incidents))
        self.assertEqual({h["task"] for h in self.records("health")}, {"loop", "announcement_task", "source_task"})
        self.assertTrue(all(h["status"] == "stale" for h in self.records("health")))

    def test_boundary_unknown_sample_clears_queue_but_candidates_never_imply_eligibility(self):
        deadline = m._stamp(NOW - timedelta(hours=1))
        self.add(event(component="generation", operation="loop", kind="heartbeat", outcome=None,
                       detail={"execution_state": "enabled", "eligible_count": 9, "next_due_at": deadline}))
        health = m._get(self.db, "health", m._json(["generation", "loop", "local"]))
        self.assertEqual(health["candidate_count"], 9)
        self.assertIsNone(health["eligible_count"])
        self.assertFalse(self.records("alerts"))
        self.add(event(30, component="generation", operation="loop", kind="heartbeat", outcome=None,
                       detail={"execution_state": "unknown"}), seconds=30)
        health = m._get(self.db, "health", m._json(["generation", "loop", "local"]))
        self.assertIsNone(health["candidate_count"])
        self.assertIsNone(health["next_due_at"])
        self.assertIsNone(health["lease_expires_at"])
        self.assertEqual(health["execution_state"], "unknown")

    def test_progress_without_any_heartbeat_keeps_availability_unknown(self):
        self.add(event(component="image", operation="upload", outcome="success",
                       detail={"last_progress_at": m._stamp(NOW)}))
        self.collect(120)
        health = m._get(self.db, "health", m._json(["image", "loop", "local"]))
        self.assertEqual(health["status"], "unknown")
        self.assertIsNone(health.get("heartbeat_at"))
        self.assertEqual(health["last_progress_at"], m._stamp(NOW))
        self.assertFalse(self.records("incidents"))

    def test_shared_dependency_groups_jobs_and_preserves_each_failure_membership(self):
        failures = [event(n, component="provider", operation="generate", references={"job_id": str(n)},
                          scope={"kind": "dependency", "id": "generation_provider"}) for n in range(3)]
        self.add(*failures, seconds=3)
        self.assertEqual(len(self.records("incidents")), 1)
        self.assertEqual(len(self.records("alerts")), 1)
        incident = self.records("incidents")[0]
        self.assertEqual((incident["occurrence_count"], incident["attempt_count"]), (3, 3))
        members = self.db.execute("SELECT event_id FROM incident_events WHERE incident_id=?", (incident["incident_id"],)).fetchall()
        self.assertEqual({r[0] for r in members}, {e["event_id"] for e in failures})
        for e in failures:
            self.assertEqual(m.accept_event(self.db, e), "duplicate")
        self.db.close()
        self.db = m.open_spool(self.path)
        self.assertEqual(self.records("alerts")[0]["alert_id"], incident["incident_id"] + ":open")

    def test_boundary_active_lease_completion_requires_matching_deadline(self):
        deadline = m._stamp(NOW - timedelta(seconds=300))
        self.add(event(component="publication", operation="loop", kind="heartbeat", outcome=None,
                       detail={"execution_state": "running", "eligible_count": 1, "lease_expires_at": deadline}))
        self.assertEqual(len(self.records("alerts")), 1)
        self.add(event(10, component="publication", operation="write", outcome="success",
                       detail={"last_progress_at": m._stamp(NOW + timedelta(seconds=10)), "completed_deadline": deadline}), seconds=10)
        for seconds in (30, 60):
            self.add(event(seconds, component="publication", operation="loop", kind="heartbeat", outcome=None,
                           detail={"execution_state": "idle", "eligible_count": 0}), seconds=seconds)
        self.assertEqual(next(i for i in self.records("incidents") if i["code"] == "work_overdue")["lifecycle"], "recovered")

    def test_recovery_alert_qualification_uses_transition_not_original_opening(self):
        incident = self.qualify()
        self.send()
        self.add(event(600, outcome="success"), event(630, outcome="success"), seconds=635)
        recovered = next(a for a in self.records("alerts") if a["transition"] == "recovered")
        self.assertEqual(recovered["qualified_at"], m._stamp(NOW + timedelta(seconds=635)))
        self.assertEqual(recovered["incident_qualified_at"], incident["qualified_at"])
        self.send(640)
        recovered = next(a for a in self.records("alerts") if a["transition"] == "recovered")
        self.assertEqual(recovered["latency_seconds"], 5)

    def test_delayed_opening_attempt_does_not_move_recovery_qualification(self):
        self.qualify()
        self.add(event(60, outcome="success"), event(90, outcome="success"), seconds=95)
        self.send(150)
        recovered = next(a for a in self.records("alerts") if a["transition"] == "recovered")
        self.assertEqual(recovered["qualified_at"], m._stamp(NOW + timedelta(seconds=95)))
        self.assertEqual(recovered["queued_at"], m._stamp(NOW + timedelta(seconds=150)))

    def test_scheduler_delay_and_collection_failure_are_visible(self):
        with patch.object(m, "ingest_events", self.pg.ingest), patch.object(m, "_diagnostic") as diagnostic:
            self.run_scheduler({"postgres": lambda: event(outcome="success")}, lambda: self.pg,
                               lambda *_: {"outcome": "sent"}, duration=67, time_jump=65)
        self.assertTrue(m._get(self.db, "state", "scheduler")["errors"])
        self.assertIsNotNone(m._get(self.db, "state", "gap:probe_deadline_missed"))
        self.assertTrue(diagnostic.called)
        self.assertGreater(m._get(self.db, "state", "probe:postgres")["missed_deadlines"], 0)

    def test_retained_rotations_drain_backlog_across_restart_and_count_all_bytes(self):
        path = Path(self.directory.name) / "producer.jsonl"
        path.write_text("")
        probes = {"producer": {"path": str(path)}}
        self.collect(0, probes)
        items = [event(outcome="expected") for _ in range(240)]
        def lines(events):
            return "".join(json.dumps({"monitoring_event": e}) + "\n" for e in events)
        path.write_text(lines(items[:220]))
        self.collect(30, probes)
        path.rename(str(path) + ".1")
        path.write_text(lines(items[220:]))
        self.db.close()
        self.db = m.open_spool(self.path)
        for seconds in (60, 90, 120):
            self.collect(seconds, probes)
        self.assertEqual(self.db.execute("SELECT count(*) FROM events").fetchone()[0], 240)
        self.assertIsNone(m._get(self.db, "state", "gap:log_retained_backlog_lost"))
        with self.db:
            m._set_cursor(self.db, "input_logs", [str(path)])
        health = m.spool_health(self.db)
        expected = os.path.getsize(self.path) + sum(os.path.getsize(p) for p in m.producer_log_files(str(path)))
        self.assertEqual(health["used_bytes"], expected)
        before = m._cursor(self.db, "log:producer")
        self.collect(150, probes)
        self.assertEqual(m._cursor(self.db, "log:producer"), before)

    def test_log_truncation_lost_segment_and_incomplete_tail_are_explicit(self):
        path = Path(self.directory.name) / "producer.jsonl"
        path.write_text("")
        self.collect(0, {"log": {"path": str(path)}})
        path.write_text("".join(json.dumps({"monitoring_event": event(outcome="expected")}) + "\n" for _ in range(300)))
        self.collect(30, {"log": {"path": str(path)}})
        path.rename(str(path) + ".1")
        path.write_text("{\"monitoring_event\":")
        self.collect(60, {"log": {"path": str(path)}})
        Path(str(path) + ".1").unlink()
        self.collect(90, {"log": {"path": str(path)}})
        self.assertIsNotNone(m._get(self.db, "state", "gap:log_rotation_or_truncation"))
        self.assertIsNotNone(m._get(self.db, "state", "gap:log_retained_backlog_lost"))
        path.write_text("")
        self.collect(120, {"log": {"path": str(path)}})
        self.assertEqual(m._cursor(self.db, "log:log")["offset"], 0)

    def test_sustained_actual_cap_admission_eviction_replay_and_barriers(self):
        from newsletter import monitoring_logging as logging_owner
        # Four real producer allocations remain present throughout the test;
        # deliberately omit input_logs configuration to exercise local accounting.
        for producer in ("backend", "worker", "renderer", "native"):
            directory = Path(self.directory.name) / producer
            directory.mkdir()
            for segment in range(4):
                with (directory / ("events.jsonl" + ("." + str(segment) if segment else ""))).open("wb") as stream:
                    stream.truncate(logging_owner.MAX_BYTES)
        self.qualify()
        self.send(sender=lambda *_: {"outcome": "uncertain"})
        alert_id = self.records("alerts")[0]["alert_id"]
        pages = self.db.execute("PRAGMA max_page_count").fetchone()[0]
        page_size = self.db.execute("PRAGMA page_size").fetchone()[0]
        self.assertEqual(pages, (logging_owner.SPOOL_BUDGET - m.METADATA_RESERVE) // (2 * page_size))
        self.assertEqual(m.spool_health(self.db)["input_log_bytes"], 4 * logging_owner.BUDGET)
        # Real 64-MiB policy and SQLite page cap, no patched storage allowance.
        detail = {"frames": [{"module": "m" * 180, "function": "f" * 180, "line": 1} for _ in range(20)]}
        admitted, peak, pressure = 0, 0, False
        for batch in range(720):  # More lifetime IDs than the 71,739-tombstone incident.
            with self.db:
                for n in range(100):
                    item = event(outcome="expected", detail=detail)
                    result = m._accept(self.db, item, NOW)
                    admitted += result == "stored"
                    if result == "stored":
                        self.db.execute("UPDATE events SET processed=1 WHERE event_id=?", (item["event_id"],))
                in_transaction = m.spool_health(self.db)["used_bytes"]
                peak = max(peak, in_transaction)
                self.assertLessEqual(in_transaction, m.BUDGET)
            self.assertFalse(self.replay()["errors"])
            if batch % 10 == 0:
                self.assertFalse(m.cleanup_once(self.db, now=NOW, connect=lambda: self.pg)["errors"])
            health = m.spool_health(self.db)
            peak = max(peak, health["used_bytes"])
            self.assertLessEqual(health["used_bytes"], m.BUDGET)
            self.assertLessEqual(health["spool_used_bytes"], logging_owner.SPOOL_BUDGET)
            pressure = pressure or bool(m._cursor(self.db, "durable_dedup"))
        # Hold an actual broad update open so rollback-journal bytes coexist
        # with the populated spool and all four full producer allocations.
        self.db.execute("BEGIN")
        try:
            self.db.execute("UPDATE events SET acknowledged=1-acknowledged")
            journal = Path(self.path + "-journal").stat().st_size
            worst = m.spool_health(self.db)
            peak = max(peak, worst["used_bytes"])
            self.assertGreater(journal, m.MIB)
            self.assertLessEqual(worst["spool_used_bytes"], logging_owner.SPOOL_BUDGET)
            self.assertLessEqual(worst["used_bytes"], logging_owner.SHARED_BUDGET)
        finally:
            self.db.rollback()
        self.assertEqual(admitted, 72000)
        self.assertGreater(peak, 20 * m.MIB)
        self.assertTrue(pressure)
        print(m._json({"cap_test_admitted": admitted, "peak_disk_bytes": peak, "limit_bytes": m.BUDGET,
                       "four_producer_bytes": 4 * logging_owner.BUDGET, "held_journal_bytes": journal,
                       "spool_limit_bytes": logging_owner.SPOOL_BUDGET, "pressure_detail_evicted": pressure}))
        self.assertEqual(m._get(self.db, "alerts", alert_id)["state"], "uncertain")

        self.assertEqual(m.accept_event(self.db, event(outcome="expected")), "stored")
        self.db.close()
        self.db = m.open_spool(self.path)
        self.assertEqual(m._get(self.db, "alerts", alert_id)["state"], "uncertain")

    def test_shared_budget_reservation_and_unconfigured_local_overflow(self):
        from newsletter import monitoring_logging as logging_owner
        self.assertEqual(m.BUDGET, logging_owner.SHARED_BUDGET)
        self.assertEqual(m.SPOOL_BUDGET, logging_owner.SPOOL_BUDGET)
        self.assertEqual(m.SPOOL_BUDGET, 48 * m.MIB)
        self.assertEqual(m.spool_health(self.db)["producer_reserved_bytes"], 16 * m.MIB)
        path = Path(self.directory.name) / "unconfigured.jsonl.3"
        with path.open("wb") as stream:
            stream.truncate(logging_owner.SHARED_BUDGET)
        self.assertIsNone(m._cursor(self.db, "input_logs"))
        self.assertGreaterEqual(m.spool_health(self.db)["used_bytes"], logging_owner.SHARED_BUDGET)
        self.assertEqual(m.accept_event(self.db, event()), "dropped")
        with self.assertRaises(OSError):
            m._configured_probe({"kind": "storage", "path": self.path})()
        path.unlink()
        self.assertEqual(m.accept_event(self.db, event(outcome="expected")), "stored")

    def test_actual_native_task_handler_log_ingestion_and_independent_staleness(self):
        from newsletter.monitoring_logging import ProducerLogHandler
        from test_hermes_voting import plugin
        path = Path(self.directory.name) / "native.jsonl"
        handler = ProducerLogHandler(path)
        class Clock:
            @staticmethod
            def now(tz=None):
                return NOW
        try:
            self.collect(0, {"native": {"path": str(path)}})
            plugin.log.addHandler(handler)
            with patch.object(plugin, "datetime", Clock), patch.object(plugin.log, "propagate", False):
                plugin.observe("announcement_task", "success")
                plugin.observe("source_task", "success")
            self.collect(30, {"native": {"path": str(path)}})
            health = [h for h in self.records("health") if h["component"] == "telegram_native"]
            self.assertEqual({h["task"] for h in health}, {"announcement_task", "source_task"})
            self.assertTrue(all(h["heartbeat_at"] == m._stamp(NOW) for h in health))
            self.collect(66)
            self.collect(96)
            self.assertEqual(len([i for i in self.records("incidents") if i["code"] == "heartbeat_missing"]), 2)
        finally:
            plugin.log.removeHandler(handler)
            handler.close()

    def test_existing_oversized_spool_cannot_silently_expand_new_allocation(self):
        path = str(Path(self.directory.name) / "oversized.db")
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE retained_barrier(data BLOB)")
            db.execute("INSERT INTO retained_barrier VALUES (zeroblob(?))", (m.SPOOL_BUDGET // 2,))
        with patch.object(m, "_diagnostic") as diagnostic:
            with self.assertRaises(sqlite3.OperationalError):
                m.open_spool(path)
        diagnostic.assert_called_once_with("spool_allocation_exceeded")
        with sqlite3.connect(path) as db:
            self.assertEqual(db.execute("SELECT length(data) FROM retained_barrier").fetchone()[0], m.SPOOL_BUDGET // 2)

    def test_verification_registry_returned_events_use_actual_monitor_projection(self):
        from newsletter import monitoring_verification as verification
        specs = [{"kind": "ghost", "component": "ghost"}, {"kind": "source", "component": "changedetection"},
                 {"kind": "mysql", "component": "mysql"}]
        env = {"GHOST_API_URL": "http://synthetic.invalid", "GHOST_PUBLIC_URL": "https://example.test",
               "GHOST_ADMIN_API_KEY": "a" * 24 + ":" + "b" * 64,
               "CHANGEDETECTION_URL": "http://synthetic.invalid", "CHANGEDETECTION_API_KEY": "synthetic-read-key",
               "MONITORING_MYSQL_HOST": "synthetic.invalid", "MONITORING_MYSQL_USER": "reader",
               "MONITORING_MYSQL_PASSWORD": "synthetic-mysql-check", "MONITORING_MYSQL_DATABASE": "ghost"}
        connector = lambda: self.pg
        returned = {"ghost": {"events": [event(component="ghost", outcome="success")], "task": "article_verification", "vantage": "origin"},
                    "source": {"events": [event(component="changedetection", outcome="success")], "task": "watch_verification", "vantage": "origin"},
                    "mysql": {"events": [event(component="mysql", outcome="failure")], "task": "read_probe", "vantage": "database"}}
        with patch.dict(os.environ, env), \
             patch.object(verification, "ghost_probe", return_value=returned["ghost"]) as ghost, \
             patch.object(verification, "source_probe", return_value=returned["source"]) as source, \
             patch.object(verification, "mysql_probe", return_value=returned["mysql"]) as mysql:
            probes, _ = m._configured_probes(specs, self.path, connect=connector)
            keys = [m._json([s["component"], returned[s["kind"]]["task"], returned[s["kind"]]["vantage"]]) for s in specs]
            self.assertTrue(all(k in probes for k in keys))
            self.collect(0, {k: probes[k] for k in keys})
            ghost.assert_called_once_with(connect=connector)
            source.assert_called_once_with(connect=connector)
            mysql.assert_called_once_with()
        health = {(h["component"], h["task"], h["vantage"]): h for h in self.records("health")}
        self.assertEqual(set(health), {("ghost", "article_verification", "origin"),
                                      ("changedetection", "watch_verification", "origin"), ("mysql", "read_probe", "database")})
        self.assertEqual(health[("mysql", "read_probe", "database")]["status"], "failure")
        self.assertEqual(self.db.execute("SELECT count(*) FROM events WHERE processed=1").fetchone()[0], 3)
        self.assertEqual(self.records("incidents")[0]["component"], "mysql")

    def test_verification_missing_configuration_is_unknown_without_calls(self):
        from newsletter import monitoring_verification as verification
        with patch.dict(os.environ, {}, clear=True), \
             patch.object(verification, "ghost_probe") as ghost, patch.object(verification, "source_probe") as source, \
             patch.object(verification, "mysql_probe") as mysql:
            probes, _ = m._configured_probes([{"component": c, "kind": k} for c, k in
                                            (("ghost", "ghost"), ("changedetection", "source"), ("mysql", "mysql"))], self.path)
            chosen = {k: p for k, p in probes.items() if getattr(p, "component", None) in ("ghost", "changedetection", "mysql")}
            self.collect(0, chosen)
            self.collect(120, chosen)
            ghost.assert_not_called()
            source.assert_not_called()
            mysql.assert_not_called()
        self.assertFalse(self.records("incidents"))
        self.assertTrue(all(h["status"] == "unknown" and h["coverage_reason"] == "verification_not_configured"
                            for h in self.records("health")))

    def test_main_reuses_source_http_client_and_closes_it_on_exit(self):
        from newsletter import monitoring_verification as verification
        for fail in (False, True):
            clients = []
            def scheduler(spool, *, probes, **kwargs):
                probe = next(p for p in probes.values() if getattr(p, "task", None) == "watch_verification")
                with self.assertRaises(OSError):
                    probe()
                probe()
                client = source.call_args.kwargs["client"]
                self.assertIs(source.call_args_list[0].kwargs["client"], client)
                self.assertFalse(client.is_closed)
                self.assertFalse(client.follow_redirects)
                self.assertEqual(client.timeout.read, 2)
                clients.append(client)
                if fail:
                    raise RuntimeError("Synthetic shutdown")
            with self.subTest(fail=fail), patch.dict(os.environ, {
                "DATABASE_URL": "synthetic", "MONITORING_SPOOL_PATH": self.path,
                "MONITORING_PROBES": '[{"component":"changedetection","kind":"source"}]',
                "CHANGEDETECTION_URL": "http://synthetic.invalid", "CHANGEDETECTION_API_KEY": "synthetic",
            }), patch.object(m, "open_spool", return_value=self.db), \
                    patch.object(m, "_scheduler", side_effect=scheduler), \
                    patch.object(verification, "source_probe", side_effect=[OSError(), {"events": []}]) as source:
                if fail:
                    with self.assertRaisesRegex(RuntimeError, "Synthetic shutdown"):
                        m.main()
                else:
                    m.main()
                self.assertEqual(source.call_count, 2)
                self.assertTrue(clients[0].is_closed)

    def test_empty_verification_inventory_preserves_probe_identity_unknown(self):
        from newsletter import monitoring_verification as verification
        with patch.dict(os.environ, {"MONITORING_MYSQL_HOST": "synthetic", "MONITORING_MYSQL_USER": "reader",
                                    "MONITORING_MYSQL_PASSWORD": "synthetic-private", "MONITORING_MYSQL_DATABASE": "ghost"}), \
             patch.object(verification, "mysql_probe", return_value={"events": [], "task": "read_probe", "vantage": "database"}):
            probes, _ = m._configured_probes([{"component": "mysql", "kind": "mysql"}], self.path)
            self.collect(0, {k: p for k, p in probes.items() if getattr(p, "component", None) == "mysql"})
        health = self.records("health")[0]
        self.assertEqual((health["component"], health["task"], health["vantage"]), ("mysql", "read_probe", "database"))
        self.assertEqual(health["status"], "unknown")
        self.assertEqual(health["coverage_reason"], "no_verifiable_identities")

    def test_expected_tasks_are_unknown_until_observed_then_stale_independently(self):
        m._expected_tasks(self.db, NOW)
        self.collect(120)
        self.assertEqual(len(self.records("health")), len(m.EXPECTED_TASKS))
        self.assertTrue(all(h["status"] == "unknown" and not h.get("heartbeat_at") for h in self.records("health")))
        self.assertFalse(self.records("incidents"))
        self.add(event(130, component="generation", operation="loop", kind="heartbeat", outcome=None,
                       detail={"execution_state": "idle"}), seconds=130)
        self.collect(210)
        self.collect(240)
        stale = m._get(self.db, "health", m._json(["generation", "loop", "local"]))
        self.assertEqual(stale["status"], "stale")
        self.assertTrue(self.records("incidents")[0]["qualified_at"])
        self.assertEqual(m._get(self.db, "health", m._json(["telegram_native", "source_task", "local"]))["status"], "unknown")

    def test_real_pg_verification_registry_projects_actual_helper_reads_and_monitor_health(self):
        from newsletter import db
        from test_monitoring_verification import VerificationHTTP, VerificationSQL
        fixture = VerificationHTTP()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        with self.real_pg() as connect:
            def business_connect():
                conn = connect()
                conn.row_factory = m.dict_row
                return conn
            with patch.object(db, "connect", business_connect):
                db.initialize()
                source, job = VerificationSQL.seed(fixture)
                probes, _ = m._configured_probes([{"component": "ghost", "kind": "ghost"},
                                                 {"component": "changedetection", "kind": "source"}],
                                                self.path, connect=business_connect)
                chosen = {k: p for k, p in probes.items() if getattr(p, "component", None) in ("ghost", "changedetection")}
                result = m.collect_once(self.db, now=datetime.now(timezone.utc), probes=chosen, canonical_reader=None)
                self.assertFalse(result["errors"])
                self.assertEqual(result["processed"], 2)
                health = {(h["component"], h["task"], h["vantage"]): h for h in self.records("health")}
                self.assertEqual(health[("ghost", "article_verification", "origin")]["status"], "success")
                self.assertEqual(health[("changedetection", "watch_verification", "origin")]["status"], "success")
                replay = m.replay_once(self.db, now=datetime.now(timezone.utc), connect=business_connect)
                self.assertFalse(replay["errors"])
                with connect() as conn:
                    collectors = {r[0] for r in conn.execute("SELECT collector FROM newsletter_monitoring_state")}
                    self.assertIn("verification:job:" + job, collectors)
                    self.assertIn("verification:source:" + source, collectors)
                    self.assertEqual(conn.execute("SELECT count(*) FROM newsletter_monitoring_health WHERE status='success'").fetchone()[0], 2)
        self.assertTrue(all(method == "GET" for method, _ in fixture.requests))

    def test_canonical_conflict_quarantines_and_cursor_advances_to_next_event(self):
        original = event()
        self.add(original)
        conflict = dict(original, summary="Different payload for same identity")
        following = event(30, outcome="success")
        def reader(*, cursor, limit):
            if cursor is None:
                return {"events": [conflict, following], "next_cursor": {"position": 2}, "coverage": {}}
            self.assertEqual(cursor, {"position": 2})
            return {"events": [], "next_cursor": cursor, "coverage": {}}
        result = self.collect(30, canonical_reader=reader)
        self.assertEqual((result["conflict"], result["stored"]), (1, 1))
        self.assertFalse(result["errors"])
        self.assertEqual(m._cursor(self.db, "canonical"), {"position": 2})
        self.assertEqual(json.loads(self.db.execute("SELECT envelope FROM events WHERE event_id=?", (original["event_id"],)).fetchone()[0]), m.validate_event(original))
        self.assertEqual(self.db.execute("SELECT processed FROM events WHERE event_id=?", (following["event_id"],)).fetchone()[0], 1)
        self.db.close()
        self.db = m.open_spool(self.path)
        self.assertEqual(self.db.execute("SELECT count(*) FROM conflicts").fetchone()[0], 1)
        self.collect(60, canonical_reader=reader)
        self.assertEqual(m.accept_event(self.db, conflict), "conflict")
        self.assertEqual(m._get(self.db, "state", "gap:event_id_conflict")["dropped_events"], 1)

    def test_canonical_capacity_drop_keeps_cursor_retryable_after_conflict(self):
        original = event()
        self.add(original)
        following = event(30)
        def reader(**_):
            return {"events": [dict(original, summary="Conflict"), following], "next_cursor": {"position": 2}, "coverage": {}}
        with patch.object(m, "_room", return_value=False):
            failed = self.collect(30, canonical_reader=reader)
        self.assertTrue(failed["errors"])
        self.assertIsNone(m._cursor(self.db, "canonical"))
        self.assertIsNone(self.db.execute("SELECT 1 FROM events WHERE event_id=?", (following["event_id"],)).fetchone())
        recovered = self.collect(60, canonical_reader=reader)
        self.assertEqual((recovered["conflict"], recovered["stored"]), (1, 1))
        self.assertEqual(m._cursor(self.db, "canonical"), {"position": 2})

    def test_entry_heartbeat_and_unexpired_lease_never_claim_independent_liveness(self):
        lease = m._stamp(NOW + timedelta(seconds=600))
        self.add(event(component="generation", operation="loop", kind="heartbeat", outcome=None, code="loop_entered",
                       detail={"heartbeat_at": m._stamp(NOW), "execution_state": "running", "lease_expires_at": lease,
                               "eligible_count": 1}))
        self.collect(90)
        self.collect(120)
        health = m._get(self.db, "health", m._json(["generation", "loop", "local"]))
        self.assertIsNone(health.get("heartbeat_at"))
        self.assertEqual(health["status"], "unknown")
        self.assertEqual(health["coverage_reason"], "inflight_lease_no_liveness")
        self.assertFalse(self.records("incidents"))
        self.collect(901)
        self.assertTrue(any(i["code"] == "work_overdue" for i in self.records("incidents")))
        self.assertFalse(any(i["code"] == "heartbeat_missing" for i in self.records("incidents")))

    def test_supervisor_liveness_survives_long_task_and_explicit_death_beats_lease(self):
        lease = m._stamp(NOW + timedelta(seconds=600))
        self.add(event(component="generation", operation="loop", kind="heartbeat", outcome=None, code="loop_entered",
                       detail={"execution_state": "running", "lease_expires_at": lease}))
        for seconds in (0, 30, 60, 90, 120):
            self.add(event(seconds, component="generation", operation="loop", kind="heartbeat", outcome=None,
                           code="loop_supervised", detail={"heartbeat_at": m._stamp(NOW + timedelta(seconds=seconds)),
                                                           "thread_state": "alive", "execution_state": "running",
                                                           "lease_expires_at": lease}), seconds=seconds)
        self.assertFalse(self.records("incidents"))
        # A missing supervisor may be deferred by an unexpired lease, but it
        # cannot manufacture a corresponding success or recover an incident.
        self.collect(210)
        self.assertEqual(m._get(self.db, "health", m._json(["generation", "loop", "local"]))["status"], "unknown")
        for seconds in (240, 270):
            self.add(event(seconds, component="generation", operation="loop", kind="heartbeat", outcome=None,
                           code="loop_thread_dead", detail={"thread_state": "dead", "execution_state": "failed",
                                                            "lease_expires_at": lease}), seconds=seconds)
        incident = next(i for i in self.records("incidents") if i["code"] == "heartbeat_missing")
        self.assertIsNotNone(incident["qualified_at"])
        self.assertEqual(m._get(self.db, "health", m._json(["generation", "loop", "local"]))["status"], "failure")

    def test_shared_thread_wait_is_liveness_not_queue_deadline_or_progress(self):
        for seconds in (0, 30, 60, 90):
            self.add(event(seconds, component="weekly", operation="loop", kind="heartbeat", outcome=None,
                           code="loop_supervised", detail={"heartbeat_at": m._stamp(NOW + timedelta(seconds=seconds)),
                                                           "execution_state": "waiting", "thread_state": "alive",
                                                           "active_task": "generation", "execution_started_at": m._stamp(NOW)}), seconds=seconds)
        self.collect(120)
        health = m._get(self.db, "health", m._json(["weekly", "loop", "local"]))
        self.assertEqual(health["status"], "waiting")
        self.assertEqual(health["active_task"], "generation")
        self.assertIsNone(health.get("next_due_at"))
        self.assertIsNone(health.get("last_progress_at"))
        self.assertFalse(self.records("incidents"))
        self.collect(180)
        self.collect(210)
        self.assertTrue(any(i["code"] == "heartbeat_missing" and i["qualified_at"] for i in self.records("incidents")))

    def test_actual_worker_supervisor_events_project_long_work_and_shared_wait(self):
        from newsletter import monitoring_observations as observations
        class ThreadState:
            alive = True
            def is_alive(self):
                return self.alive
        class Clock:
            @staticmethod
            def now(tz=None):
                return NOW + timedelta(seconds=180)
        thread = ThreadState()
        lease = m._stamp(NOW + timedelta(seconds=600))
        captured = []
        try:
            observations.register_worker_thread(thread, ("generation", "weekly"))
            observations.WORKER_THREADS[thread]["active"] = ("generation", "actual-invocation", m._stamp(NOW), 0)
            def queue(task):
                return {"execution_state": "running", "lease_expires_at": lease} if task == "generation" else {
                    "execution_state": "enabled", "eligible_count": 4, "next_due_at": m._stamp(NOW - timedelta(hours=1))}
            with patch.object(observations, "datetime", Clock), patch.object(observations, "queue_sample", side_effect=queue), \
                 patch.object(observations, "record_event", side_effect=lambda e: captured.append(e) or "persisted"):
                observations.supervise_once(thread, clock=lambda: 180)
            self.assertEqual(len(captured), 2)
            self.add(*captured, seconds=180)
            self.collect(210)
            self.assertFalse(self.records("incidents"))
            working = m._get(self.db, "health", m._json(["generation", "loop", "local"]))
            waiting = m._get(self.db, "health", m._json(["weekly", "loop", "local"]))
            self.assertEqual(working["thread_state"], "alive")
            self.assertEqual(working["heartbeat_at"], m._stamp(NOW + timedelta(seconds=180)))
            self.assertEqual(waiting["status"], "waiting")
            self.assertEqual(waiting["active_task"], "generation")
            self.assertIsNone(waiting.get("last_progress_at"))
        finally:
            observations.WORKER_THREADS.pop(thread, None)

    @unittest.skipUnless(os.environ.get("MONITOR_REAL_THREAD_CHECK") == "1", "opt-in real-clock worker/monitor runtime check")
    def test_real_worker_threads_jsonl_independent_monitor_dead_and_overdue(self):
        from newsletter import monitoring_events, monitoring_logging, monitoring_observations as observations, worker
        directory = Path(self.directory.name)
        log_path, stop_path = directory / "worker.jsonl", directory / "stop"
        logger = logging.getLogger("worker-runtime-" + uuid4().hex)
        logger.propagate = False
        handler = monitoring_logging.configure_producer_logging(logger, path=str(log_path))
        self.addCleanup(logger.removeHandler, handler)
        self.addCleanup(handler.close)
        monitor_code = """
import sys
from pathlib import Path
from unittest.mock import patch
from newsletter import monitor as m
from test_monitor import PG
spool = m.open_spool(sys.argv[1])
receiver = PG()
try:
    with patch.object(m, 'ingest_events', receiver.ingest):
        m._scheduler(spool, probes={'worker_logs': {'path': sys.argv[2]}},
            canonical_reader=lambda **_: {'events': [], 'next_cursor': {}, 'coverage': {}},
            connect=lambda: receiver, send=lambda *_: {'outcome': 'sent', 'message_id': 'synthetic'},
            stop=lambda: Path(sys.argv[3]).exists())
finally:
    spool.close()
"""
        started = {task: m.threading.Event() for task in ("fast_track", "source_assessment")}
        release = {task: m.threading.Event() for task in (*started, "buffer")}
        observer_stop, failures, threads, observers = m.threading.Event(), [], [], []
        overdue_at = datetime.now(timezone.utc) + timedelta(seconds=45)
        lease = m._stamp(overdue_at - timedelta(seconds=300))
        samples = {
            "fast_track": {"execution_state": "running", "eligible_count": 1,
                           "lease_expires_at": m._stamp(overdue_at + timedelta(minutes=10))},
            "source_assessment": {"execution_state": "running", "eligible_count": 1, "lease_expires_at": lease},
            "buffer": {"execution_state": "idle", "eligible_count": 0},
        }
        def blocked(task):
            started[task].set()
            release[task].wait(180)
            raise SystemExit()
        def run(loop):
            try:
                loop(30)
            except SystemExit:
                pass
            except BaseException as exc:
                failures.append(type(exc).__name__)
        def wait_for(predicate, seconds):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                self.assertIsNone(process.poll(), "Independent monitor exited")
                if predicate():
                    return
                time.sleep(0.05)
            self.fail("Worker/monitor runtime condition timed out")
        def delivered(component, code):
            return [alert for incident in self.records("incidents")
                    if incident["component"] == component and incident["code"] == code and incident.get("qualified_at")
                    for alert in self.records("alerts")
                    if alert["incident_id"] == incident["incident_id"] and alert["state"] == "sent"]
        self.db.close()
        with (directory / "monitor-output.log").open("wb") as output, \
                patch.object(observations, "queue_sample", side_effect=lambda task: dict(samples[task])), \
                patch.object(monitoring_events, "LOGGER", logger), \
                patch.object(monitoring_events, "connect", side_effect=OSError("Synthetic PG outage")), \
                patch.object(worker, "process_one", side_effect=lambda **_: blocked("fast_track")), \
                patch.object(worker.source_assessment, "process_assessment", side_effect=lambda: blocked("source_assessment")):
            process = subprocess.Popen([sys.executable, "-c", monitor_code, self.path, str(log_path), str(stop_path)],
                                       stdout=output, stderr=output)
            self.db = sqlite3.connect(Path(self.path).as_uri() + "?mode=ro", uri=True, timeout=2)
            try:
                wait_for(lambda: m._cursor(self.db, "log:worker_logs") is not None, 10)
                for task, loop in (("fast_track", worker.fast_track_loop), ("source_assessment", worker.source_assessment_loop)):
                    thread = m.threading.Thread(target=run, args=(loop,), daemon=True)
                    observations.register_worker_thread(thread, (task,))
                    threads.append(thread)
                    thread.start()
                    self.assertTrue(started[task].wait(5))
                idle = m.threading.Thread(target=lambda: release["buffer"].wait(180), daemon=True)
                observations.register_worker_thread(idle, ("buffer",))
                threads.append(idle)
                idle.start()
                runtime_started = time.monotonic()
                for thread in threads:
                    observer = m.threading.Thread(target=observations.supervise_worker_thread,
                                                  args=(thread, observer_stop), daemon=True)
                    observers.append(observer)
                    observer.start()
                wait_for(lambda: m._get(self.db, "health", m._json(["fast_track", "loop", "local"]), {}).get("thread_state") == "alive", 40)
                release["fast_track"].set()
                threads[0].join(5)
                self.assertFalse(threads[0].is_alive())
                died_at = datetime.now(timezone.utc)
                wait_for(lambda: delivered("fast_track", "heartbeat_missing") and delivered("source_assessment", "work_overdue")
                         and time.monotonic() - runtime_started >= 66, 130)
                death, overdue = delivered("fast_track", "heartbeat_missing")[0], delivered("source_assessment", "work_overdue")[0]
                death_seconds = (m._dt(death["qualified_at"]) - died_at).total_seconds()
                overdue_seconds = (m._dt(overdue["qualified_at"]) - overdue_at).total_seconds()
                # Supervisor cadence + log collection + two boundary checks; not the active-service 65s probe bound.
                self.assertGreaterEqual(death_seconds, 0)
                self.assertLessEqual(death_seconds, 130)
                self.assertGreaterEqual(overdue_seconds, 0)
                self.assertLessEqual(overdue_seconds, 35)
                for alert in (death, overdue):
                    self.assertLessEqual((m._dt(alert["attempted_at"]) - m._dt(alert["qualified_at"])).total_seconds(), 60)
                self.assertTrue(threads[1].is_alive())
                for task in started:
                    health = m._get(self.db, "health", m._json([task, "loop", "local"]))
                    self.assertIsNone(health.get("last_progress_at"))
                    self.assertIsNone(health.get("last_pass_at"))
                self.assertFalse(any(i["component"] == "buffer" for i in self.records("incidents")))
                codes = {json.loads(line)["monitoring_event"]["code"] for line in log_path.read_text().splitlines()}
                self.assertTrue({"loop_entered", "loop_supervised", "loop_thread_dead"} <= codes)
                print(m._json({"real_worker_thread_dead_seconds": death_seconds, "real_blocked_overdue_seconds": overdue_seconds,
                               "dead_attempt_seconds": death["latency_seconds"], "overdue_attempt_seconds": overdue["latency_seconds"],
                               "blocked_alive_seconds": time.monotonic() - runtime_started, "independent_monitor_pid": process.pid}))
            finally:
                observer_stop.set()
                for signal in release.values():
                    signal.set()
                for thread in observers + threads:
                    thread.join(5)
                for thread in threads:
                    observations.WORKER_THREADS.pop(thread, None)
                stop_path.touch()
                try:
                    process.wait(timeout=10)
                finally:
                    if process.poll() is None:
                        process.kill()
                        process.wait()
            self.assertEqual(process.returncode, 0, (directory / "monitor-output.log").read_text())
            self.assertEqual(failures, [])
            self.assertFalse(any(thread.is_alive() for thread in observers + threads))

    @unittest.skipUnless(os.environ.get("MONITOR_FULL_FS_DIR"), "requires a dedicated disposable tmpfs larger than 128MiB")
    def test_actual_filesystem_enospc_preserves_barriers_and_recovers(self):
        self.qualify()
        self.send(sender=lambda *_: {"outcome": "uncertain"})
        self.add(event(60, outcome="uncertain", scope={"kind": "task", "id": "pending"}), seconds=60)
        before = {a["alert_id"]: (a["state"], a.get("attempt_id")) for a in self.records("alerts")}
        with tempfile.TemporaryDirectory(dir=os.environ["MONITOR_FULL_FS_DIR"]) as directory:
            path = str(Path(directory) / "monitor.sqlite3")
            spool = m.open_spool(path)
            self.addCleanup(spool.close)
            self.db.backup(spool)
            filler = Path(directory) / "filler"
            block = b"x" * m.MIB
            diagnostics = io.StringIO()
            try:
                with filler.open("wb", buffering=0) as stream:
                    while m.shutil.disk_usage(directory).free >= m.RESERVE - m.MIB:
                        stream.write(block)
                    self.assertEqual(m.accept_event(spool, event()), "dropped")
                    self.assertIsNotNone(m._get(spool, "state", "gap:admission_dropped"))
                    with self.assertRaises(OSError) as full:
                        while True:
                            stream.write(block)
                    self.assertEqual(full.exception.errno, errno.ENOSPC)
                with redirect_stderr(diagnostics):
                    self.assertEqual(m.accept_event(spool, event()), "dropped")
                    result = m.send_alerts_once(spool, now=NOW + timedelta(seconds=120),
                                                send=lambda *_: self.fail("Full filesystem cannot persist a send barrier"))
                self.assertEqual(result["errors"], [{"code": "send_barrier_unavailable"}])
                self.assertIn("admission_unavailable", diagnostics.getvalue())
                self.assertIn("send_barrier_unavailable", diagnostics.getvalue())
                print(m._json({"actual_errno": full.exception.errno, "full_free_bytes": m.shutil.disk_usage(directory).free,
                               "preserved_alerts": len(before), "independent_diagnostics": True}))
            finally:
                filler.unlink(missing_ok=True)
                spool.close()
            with closing(m.open_spool(path)) as restored:
                self.assertEqual(restored.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                after = [json.loads(row[0]) for row in restored.execute("SELECT payload FROM projections WHERE kind='alerts'")]
                self.assertEqual({a["alert_id"]: (a["state"], a.get("attempt_id")) for a in after}, before)
                self.assertIsNotNone(m._get(restored, "state", "gap:admission_dropped"))
                self.assertEqual(m.accept_event(restored, event(outcome="expected")), "stored")

    def test_real_pg_collected_conflict_gap_and_following_event_both_replay(self):
        with self.real_pg() as connect:
            original = event()
            self.add(original)
            following = event(30, outcome="success")
            result = self.collect(30, canonical_reader=lambda **_: {
                "events": [dict(original, summary="Conflicting collected observation"), following],
                "next_cursor": {"position": 2}, "coverage": {}})
            self.assertEqual(result["conflict"], 1)
            self.assertFalse(m.replay_once(self.db, now=NOW + timedelta(seconds=30), connect=connect)["errors"])
            with connect() as conn:
                stored = conn.execute("SELECT envelope FROM newsletter_monitoring_events WHERE event_id=%s", (original["event_id"],)).fetchone()[0]
                self.assertEqual(stored, m.validate_event(original))
                self.assertIsNotNone(conn.execute("SELECT event_id FROM newsletter_monitoring_events WHERE event_id=%s", (following["event_id"],)).fetchone())
                gap = conn.execute("SELECT payload FROM newsletter_monitoring_state WHERE collector='gap:event_id_conflict'").fetchone()[0]
                self.assertEqual(gap["dropped_events"], 1)
            m.cleanup_once(self.db, now=NOW + timedelta(days=31), connect=connect)
            self.db.close()
            self.db = m.open_spool(self.path)
            self.assertEqual(self.db.execute("SELECT count(*) FROM conflicts").fetchone()[0], 1)
            self.assertEqual(m.accept_event(self.db, dict(original, summary="Conflicting collected observation")), "conflict")
            self.assertEqual(m._get(self.db, "state", "gap:event_id_conflict")["dropped_events"], 1)

    def test_lease_only_suppresses_missing_liveness_never_recovers_it(self):
        self.add(event(component="generation", operation="loop", kind="heartbeat", outcome=None, code="loop_supervised",
                       detail={"thread_state": "alive", "execution_state": "enabled", "heartbeat_at": m._stamp(NOW)}))
        self.collect(90)
        self.collect(120)
        incident = next(i for i in self.records("incidents") if i["code"] == "heartbeat_missing")
        self.assertIsNotNone(incident["qualified_at"])
        self.add(event(130, component="generation", operation="loop", kind="heartbeat", outcome=None, code="loop_entered",
                       detail={"execution_state": "running", "lease_expires_at": m._stamp(NOW + timedelta(seconds=600))}), seconds=130)
        self.collect(160)
        self.collect(190)
        current = m._get(self.db, "incidents", incident["incident_id"])
        self.assertEqual(current["lifecycle"], "active")
        self.assertEqual(current["success_streak"], 0)

    def test_legacy_entry_projection_without_liveness_basis_is_unknown_after_restart(self):
        key = m._json(["generation", "loop", "local"])
        with self.db:
            m._put(self.db, "health", key, {"component": "generation", "task": "loop", "vantage": "local",
                   "observation_source": "boundary", "heartbeat_at": m._stamp(NOW), "execution_state": "enabled",
                   "status": "observed"}, NOW)
        self.db.close()
        self.db = m.open_spool(self.path)
        self.collect(120)
        self.collect(150)
        self.assertFalse(self.records("incidents"))
        health = m._get(self.db, "health", key)
        self.assertEqual(health["status"], "unknown")
        self.assertEqual(health["coverage_reason"], "independent_liveness_not_observed")


if __name__ == "__main__":
    unittest.main()
