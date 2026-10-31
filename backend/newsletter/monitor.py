"""Independent monitor; one process owns the persistent SQLite file.

API projection contract: all four PG tables have ``payload jsonb``,
``projection_version bigint``, ``observed_at timestamptz`` and the explicit
columns in PROJECTIONS below. Payload contains the complete plain-dict record;
SQL columns are its indexed/filterable subset. Health IDs are JSON tuples
[component, task, vantage]; state IDs are collector names. No API reads SQLite.

MONITORING_PROBES is a JSON list of {component, operation, vantage, kind,
url|dsn_env|path}. Kinds: http, postgres, loop, log. HTTP checks are read-only;
loop files contain the timing fields in LOOP_FIELDS. Log files contain bounded
{"monitoring_event": Event} lines. Mount persistent producer logs explicitly;
no container socket is used. Missing required names stay unknown. Probe callables
may instead be injected as {name: callable}; return an Event, list of Events, or
a loop observation dict. canonical_reader(*, cursor, limit) returns the shared
read_canonical result and must commit its own short PG transaction before return.
"""

import hashlib
import json
import os
import queue
import shutil
import sqlite3
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .monitoring_events import ingest_events, read_canonical, validate_event
from .monitoring_logging import SHARED_BUDGET, SPOOL_BUDGET, producer_log_files

MIB = 1024 * 1024
BUDGET = SHARED_BUDGET
RESERVE = 128 * MIB
METADATA_RESERVE = MIB
REQUIRED = ("postgres", "mysql", "backend", "monitoring_api", "changedetection",
            "browser", "ghost", "origin", "reader_page", "reader_media", "storage",
             "worker", "native_bot", "telegram", "buffer")
EXPECTED_TASKS = [(name, "loop") for name in ("synchronization", "generation", "source_assessment",
                  "fast_track", "publication", "image", "memory", "weekly", "buffer", "legacy_assessment")]
EXPECTED_TASKS += [("telegram_native", task) for task in ("announcement_task", "source_task")]
LOOP_FIELDS = ("heartbeat_at", "last_pass_at", "last_success_at", "last_progress_at",
               "next_due_at", "lease_expires_at", "eligible_count", "execution_state")
# These definitions are also the authoritative schema handoff to the API owner.
PROJECTIONS = {
    "incidents": {"incident_id": "text PRIMARY KEY", "group_key": "text", "component": "text",
                  "operation": "text", "scope_kind": "text", "scope_id": "text", "code": "text",
                  "severity": "text", "lifecycle": "text", "first_occurred_at": "timestamptz",
                  "last_occurred_at": "timestamptz", "qualified_at": "timestamptz",
                  "recovered_at": "timestamptz", "occurrence_count": "bigint", "attempt_count": "bigint",
                  "detected_at": "timestamptz", "retry_state": "text", "source_id": "text", "job_id": "text",
                  "recovery_evidence": "text", "detail_expired": "boolean"},
    "health": {"health_id": "text PRIMARY KEY", "component": "text", "task": "text", "vantage": "text",
               "status": "text", "heartbeat_at": "timestamptz", "last_pass_at": "timestamptz",
               "last_success_at": "timestamptz", "last_progress_at": "timestamptz",
               "next_due_at": "timestamptz", "lease_expires_at": "timestamptz",
               "eligible_count": "bigint", "execution_state": "text", "coverage_reason": "text"},
    "alerts": {"alert_id": "text PRIMARY KEY", "incident_id": "text", "transition": "text",
               "state": "text", "detected_at": "timestamptz", "qualified_at": "timestamptz",
               "queued_at": "timestamptz", "attempted_at": "timestamptz", "next_attempt_at": "timestamptz",
               "attempt_id": "text", "message_id": "text", "code": "text", "latency_seconds": "double precision",
               "detail_expired": "boolean"},
    "state": {"collector": "text PRIMARY KEY", "heartbeat_at": "timestamptz", "activated_at": "timestamptz"},
}
_running = {}


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _dt(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None:
        raise ValueError("Timezone required")
    return value.astimezone(timezone.utc)


def _stamp(value=None):
    return _dt(value or datetime.now(timezone.utc)).isoformat(timespec="microseconds").replace("+00:00", "Z")


def initialize_projection_schema(conn):
    """Run after event DDL; additive startup, never commit the caller's transaction."""
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(710342)")
        for kind, columns in PROJECTIONS.items():
            fields = ",".join(name + " " + sqltype for name, sqltype in columns.items())
            conn.execute(f"CREATE TABLE IF NOT EXISTS newsletter_monitoring_{kind} ({fields},"
                         "projection_version bigint NOT NULL, observed_at timestamptz NOT NULL, payload jsonb NOT NULL)")
        conn.execute("CREATE INDEX IF NOT EXISTS newsletter_monitoring_incidents_time "
                     "ON newsletter_monitoring_incidents(last_occurred_at,incident_id)")
        conn.execute("CREATE TABLE IF NOT EXISTS newsletter_monitoring_incident_events ("
                     "incident_id text NOT NULL, event_id text NOT NULL REFERENCES newsletter_monitoring_events(event_id) "
                     "ON DELETE CASCADE, PRIMARY KEY(incident_id,event_id))")
        conn.execute("CREATE INDEX IF NOT EXISTS newsletter_monitoring_incident_events_event "
                      "ON newsletter_monitoring_incident_events(event_id)")
        conn.execute("CREATE TABLE IF NOT EXISTS newsletter_monitoring_completions ("
                     "event_id text PRIMARY KEY REFERENCES newsletter_monitoring_events(event_id),"
                     "digest text NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS newsletter_monitoring_attempts ("
                     "incident_id text NOT NULL REFERENCES newsletter_monitoring_incidents(incident_id),"
                     "attempt_id text NOT NULL, successful boolean NOT NULL, occurred_at timestamptz NOT NULL,"
                     "PRIMARY KEY(incident_id,attempt_id,successful))")
        conn.execute("CREATE INDEX IF NOT EXISTS newsletter_monitoring_attempts_identity "
                     "ON newsletter_monitoring_attempts(attempt_id)")


def _get(db, kind, key, default=None):
    row = db.execute("SELECT payload FROM projections WHERE kind=? AND id=?", (kind, key)).fetchone()
    return json.loads(row[0]) if row else default


def _put(db, kind, key, payload, now):
    old = db.execute("SELECT version FROM projections WHERE kind=? AND id=?", (kind, key)).fetchone()
    payload = dict(payload, projection_version=(old[0] + 1 if old else 1), observed_at=_stamp(now))
    payload[next(iter(PROJECTIONS[kind]))] = key
    db.execute("INSERT INTO projections VALUES (?,?,?,?,1) ON CONFLICT(kind,id) DO UPDATE SET "
               "version=excluded.version,payload=excluded.payload,dirty=1",
               (kind, key, payload["projection_version"], _json(payload)))
    return payload


def open_spool(path: str):
    db = sqlite3.connect(path, timeout=2)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=DELETE")
    db.execute("PRAGMA synchronous=FULL")
    db.execute("PRAGMA auto_vacuum=INCREMENTAL")
    # The logging owner reserves the producer allocation separately; this half
    # leaves the rest of SPOOL_BUDGET for a worst-case rollback journal.
    page_size = db.execute("PRAGMA page_size").fetchone()[0]
    max_pages = (SPOOL_BUDGET - METADATA_RESERVE) // (2 * page_size)
    if db.execute(f"PRAGMA max_page_count={max_pages}").fetchone()[0] > max_pages:
        # SQLite cannot lower the limit beneath an existing file's page count.
        db.close()
        _diagnostic("spool_allocation_exceeded")
        raise sqlite3.OperationalError("Existing spool exceeds allocation")
    # Event blocked states: 0 ready, 1 conflict, 2 legacy missing body,
    # 3 awaiting durable dedup lookup, 4 committed projection completion.
    db.executescript("""
        CREATE TABLE IF NOT EXISTS events (
          event_id TEXT PRIMARY KEY, occurred_at TEXT NOT NULL, envelope TEXT NOT NULL,
          digest TEXT NOT NULL, acknowledged INTEGER NOT NULL DEFAULT 0,
          processed INTEGER NOT NULL DEFAULT 0, incident_id TEXT, blocked INTEGER NOT NULL DEFAULT 0);
        CREATE INDEX IF NOT EXISTS events_pending ON events(acknowledged,blocked,occurred_at,event_id);
        CREATE INDEX IF NOT EXISTS events_attempt_pending
          ON events(json_extract(NULLIF(envelope,''),'$.attempt_id')) WHERE processed=0;
        CREATE TABLE IF NOT EXISTS projections (
          kind TEXT NOT NULL,id TEXT NOT NULL,version INTEGER NOT NULL,payload TEXT NOT NULL,
          dirty INTEGER NOT NULL,PRIMARY KEY(kind,id));
        CREATE TABLE IF NOT EXISTS cursors (name TEXT PRIMARY KEY,payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS groups (
          group_key TEXT PRIMARY KEY,incident_id TEXT NOT NULL,last_order TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS attempts (
          incident_id TEXT,attempt_id TEXT,occurred_at TEXT,PRIMARY KEY(incident_id,attempt_id));
        CREATE TABLE IF NOT EXISTS successful_attempts (
          incident_id TEXT,attempt_id TEXT,occurred_at TEXT,PRIMARY KEY(incident_id,attempt_id));
        CREATE TABLE IF NOT EXISTS incident_events (
          incident_id TEXT NOT NULL,event_id TEXT NOT NULL,acknowledged INTEGER NOT NULL DEFAULT 0,
          PRIMARY KEY(incident_id,event_id));
        CREATE INDEX IF NOT EXISTS incident_events_event ON incident_events(event_id);
        CREATE TABLE IF NOT EXISTS conflicts (
          event_id TEXT NOT NULL,digest TEXT NOT NULL,occurred_at TEXT NOT NULL,
          producer TEXT NOT NULL,quarantined_at TEXT NOT NULL,PRIMARY KEY(event_id,digest));
    """)
    with db:
        # Upgrade only recorded assignments. Never reconstruct membership from scope/time.
        db.execute("INSERT OR IGNORE INTO incident_events(incident_id,event_id) "
                   "SELECT incident_id,event_id FROM events WHERE incident_id IS NOT NULL")
        if not _get(db, "state", "monitor"):
            _put(db, "state", "monitor", {"instance_id": str(uuid.uuid4()), "activated_at": _stamp(),
                                         "host_loss": "unavailable"}, _stamp())
        for row in db.execute("SELECT id,payload FROM projections WHERE kind='alerts'").fetchall():
            alert = json.loads(row["payload"])
            if alert["state"] == "sending":
                alert.update(state="uncertain", code="restart_during_send")
                _put(db, "alerts", row["id"], alert, _stamp())
                _delivery_event(db, alert, "result", _stamp())
                incident = _get(db, "incidents", alert["incident_id"], {})
                if alert["transition"] == "open" and incident.get("lifecycle") == "recovered":
                    _intent(db, incident, "recovered", _stamp())
    return db


def _cursor(db, name):
    row = db.execute("SELECT payload FROM cursors WHERE name=?", (name,)).fetchone()
    return json.loads(row[0]) if row else None


def _set_cursor(db, name, value):
    db.execute("INSERT INTO cursors VALUES (?,?) ON CONFLICT(name) DO UPDATE SET payload=excluded.payload",
               (name, _json(value)))


def _storage_usage(path, logs):
    spool_paths = [path, path + "-journal", path + "-wal", path + "-shm"]
    # Persisted configuration is not a prerequisite for enforcing the allocation
    # or counting local producer files, including rotated-only retained segments.
    local = [p for root in (Path(path).parent, Path("/var/log/producers")) if root.is_dir()
             for pattern in ("*.jsonl*", "*.log*", "*/*.jsonl*", "*/*.log*") for p in root.glob(pattern) if p.is_file()]
    log_paths = set(map(str, local)) | {segment for base in logs for segment in producer_log_files(base)}
    spool_used = sum(os.path.getsize(p) for p in set(spool_paths) if p and os.path.isfile(p))
    used = spool_used + sum(os.path.getsize(p) for p in log_paths - set(spool_paths) if os.path.isfile(p))
    return used, spool_used


def spool_health(db):
    path = db.execute("PRAGMA database_list").fetchone()[2]
    logs = _cursor(db, "input_logs") or []
    used, spool_used = _storage_usage(path, logs)
    free = shutil.disk_usage(os.path.dirname(path) or ".").free
    pending = db.execute("SELECT count(*),min(occurred_at) FROM events WHERE acknowledged=0").fetchone()
    return {"used_bytes": used, "limit_bytes": BUDGET, "free_bytes": free, "reserve_bytes": RESERVE,
            "spool_used_bytes": spool_used, "spool_limit_bytes": SPOOL_BUDGET,
            "input_log_bytes": used - spool_used, "producer_reserved_bytes": SHARED_BUDGET - SPOOL_BUDGET,
            "pending_count": pending[0], "oldest_pending_at": pending[1],
            "input_log_retention": "size_bounded_no_age_expiry" if logs else "unconfigured"}


def _gap(db, producer, reason, now, count=1, start=None):
    # One bounded aggregate per reason, never an unbounded second event queue.
    key = "gap:" + reason
    data = _get(db, "state", key, {})
    data.update(gap_start=data.get("gap_start", start or _stamp(now)), gap_end=_stamp(now),
                dropped_events=data.get("dropped_events", 0) + count, reason=reason,
                producer=producer[:200], host_loss="unavailable")
    _put(db, "state", key, data, now)


def _diagnostic(code, **identities):
    # No payloads/exceptions. Deployment must bound stderr retention too.
    print(_json({"monitoring_error": code, **identities}), file=sys.stderr)


def _room(db, size, now):
    needed = max(65536, size * 4)
    def available():
        health = spool_health(db)
        page_size = db.execute("PRAGMA page_size").fetchone()[0]
        live = db.execute("PRAGMA page_count").fetchone()[0] - db.execute("PRAGMA freelist_count").fetchone()[0]
        cap = db.execute("PRAGMA max_page_count").fetchone()[0]
        return (health["used_bytes"] + needed < BUDGET - METADATA_RESERVE
                and health["spool_used_bytes"] + needed < SPOOL_BUDGET - METADATA_RESERVE
                and health["free_bytes"] - needed >= RESERVE
                and (cap - live) * page_size > METADATA_RESERVE + needed)
    if available():
        return True
    # blocked=4 means the envelope, exact memberships AND projections have a
    # committed PG completion receipt. Ingest acknowledgement alone is insufficient.
    for _ in range(10):
        rows = db.execute("SELECT event_id FROM events e WHERE acknowledged=1 AND processed=1 AND blocked=4 "
                          "AND NOT EXISTS (SELECT 1 FROM incident_events m WHERE m.event_id=e.event_id AND m.acknowledged=0) "
                          "ORDER BY occurred_at,event_id LIMIT 100").fetchall()
        if not rows:
            break
        # Once any local identity is removed, unknown external IDs must pass the
        # asynchronous PG receipt check before projection, including log intake.
        if not _cursor(db, "durable_dedup"):
            _set_cursor(db, "durable_dedup", True)
            db.execute("UPDATE events SET blocked=3 WHERE processed=0 AND blocked=0")
        db.executemany("DELETE FROM incident_events WHERE event_id=? AND acknowledged=1", rows)
        db.executemany("DELETE FROM events WHERE event_id=?", rows)
        if available():
            return True
    return available()


def _accept(db, event, now, *, fresh=False):
    event = validate_event(event)
    raw = _json(event)
    digest = hashlib.sha256(raw.encode()).hexdigest()
    old = db.execute("SELECT digest FROM events WHERE event_id=?", (event["event_id"],)).fetchone()
    if old:
        if old[0] == digest:
            return "duplicate"
        inserted = db.execute("INSERT OR IGNORE INTO conflicts VALUES (?,?,?,?,?)",
                              (event["event_id"], digest, _stamp(event["occurred_at"]), event["component"], _stamp(now))).rowcount
        if inserted:
            _gap(db, event["component"], "event_id_conflict", now)
        return "conflict"
    if not _room(db, len(raw.encode()), now):
        _gap(db, event["component"], "admission_dropped", now)
        return "dropped"
    db.execute("INSERT INTO events(event_id,occurred_at,envelope,digest,blocked) VALUES (?,?,?,?,?)",
               (event["event_id"], _stamp(event["occurred_at"]), raw, digest,
                3 if not fresh and _cursor(db, "durable_dedup") else 0))
    return "stored"


def accept_event(spool, event: dict) -> str:
    try:
        with spool:
            return _accept(spool, event, _stamp())
    except (ValueError, OSError, sqlite3.Error):
        _diagnostic("admission_unavailable")
        return "dropped"


def _telegram_eligible(incident):
    if os.environ.get("MONITORING_TELEGRAM_ENABLED", "false").lower() != "true":
        return False
    # Delivery policy only: routine outcomes still qualify dashboard incidents.
    code = incident.get("code", "")
    uncertain = (incident.get("uncertain") or incident.get("failure_outcome") == "uncertain"
                 or "unresolved_operations" in incident)
    if uncertain:
        return incident.get("component") not in ("source", "source_assessment", "assessment")
    return (incident.get("failure_outcome") not in ("attention", "expected")
            and not code.endswith(("_retired", "_blocked", "_skipped", "_excluded", "_withheld", "_inconclusive"))
            and code not in ("inconclusive", "excluded", "withheld", "assessment_inconclusive", "jev_non_draftable"))


def _intent(db, incident, transition, now):
    if not _telegram_eligible(incident):
        return
    key = incident["incident_id"] + ":" + transition
    if _get(db, "alerts", key):
        return
    opening = _get(db, "alerts", incident["incident_id"] + ":open", {})
    if transition == "recovered" and not opening.get("attempted_at"):
        return
    text = (f"{transition.upper()}: {incident['component']} / {incident['operation']} ({incident['code']}). "
            f"Impact: {incident['scope_kind']} {incident['scope_id']}. "
            f"First: {incident['first_occurred_at']}; last: {incident['last_occurred_at']}. "
            f"Retry: {incident['retry']['state']}; reconciliation: {'required' if incident['uncertain'] else 'not indicated'}. "
            f"Incident: {incident['incident_id']}. https://seharadar.com/monitoring/")
    if transition == "recovered":
        text += f" Opening delivery: {opening['state']}."
    _put(db, "alerts", key, {"incident_id": incident["incident_id"], "transition": transition,
         "state": "pending", "text": text, "detected_at": incident["detected_at"],
         "qualified_at": (incident.get("recovery_qualified_at") or incident["recovered_at"]) if transition == "recovered" else incident["qualified_at"],
         "incident_qualified_at": incident["qualified_at"], "queued_at": _stamp(now), "attempted_at": None,
         "next_attempt_at": _stamp(now), "attempt_id": None, "message_id": None, "code": None,
         "detail_expired": False}, now)


def _membership(db, event_id, incident_id):
    if incident_id:
        db.execute("INSERT OR IGNORE INTO incident_events(incident_id,event_id) VALUES (?,?)", (incident_id, event_id))
    return incident_id


def _project(db, event, now):
    when = _stamp(event["occurred_at"])
    group = _json([event["component"], event["operation"], event["scope"]["kind"], event["scope"]["id"], event["code"]])
    order = _json([when, event["event_id"]])
    row = db.execute("SELECT * FROM groups WHERE group_key=?", (group,)).fetchone()
    incident = _get(db, "incidents", row["incident_id"]) if row else None
    failure = event["outcome"] in ("failure", "uncertain", "attention")
    reconciliation = event["outcome"] == "success" and event.get("reconciliation_code", event["code"]) == "operation_reconciled"
    late_event = bool(row and order <= row["last_order"])
    if late_event:
        # Late failures can qualify an active episode, but never reopen history.
        assigned = db.execute("SELECT payload FROM projections WHERE kind='incidents' "
                              "AND json_extract(payload,'$.group_key')=? AND json_extract(payload,'$.first_occurred_at')<=? "
                              "ORDER BY json_extract(payload,'$.first_occurred_at') DESC LIMIT 1", (group, when)).fetchone()
        if not assigned:
            assigned = db.execute("SELECT payload FROM projections WHERE kind='incidents' "
                                  "AND json_extract(payload,'$.group_key')=? "
                                  "ORDER BY json_extract(payload,'$.first_occurred_at') LIMIT 1", (group,)).fetchone()
        incident = json.loads(assigned[0]) if assigned else None
        if not incident or (not failure and not (reconciliation and incident["lifecycle"] == "active")):
            return _membership(db, event["event_id"], incident["incident_id"] if incident else None)
    if not failure and event["outcome"] != "success":
        return None
    if not incident or (incident["lifecycle"] == "recovered" and not late_event):
        if not failure:
            return None
        incident = {"incident_id": str(uuid.uuid4()), "group_key": group, "component": event["component"],
                    "operation": event["operation"], "scope_kind": event["scope"]["kind"],
                    "scope_id": event["scope"]["id"], "code": event["code"], "severity": event["severity"],
                    "lifecycle": "active", "first_occurred_at": when, "last_occurred_at": when,
                    "detected_at": _stamp(now), "qualified_at": None, "recovered_at": None,
                    "occurrence_count": 0, "attempt_count": 0, "failure_streak": 0, "success_streak": 0,
                    "uncertain": False, "detail_expired": False, "references": event["references"],
                    "recovery_evidence": None, "last_attempt_id": None}
    key = incident["incident_id"]
    if failure:
        incident["first_occurred_at"] = min(incident["first_occurred_at"], when)
    incident["last_occurred_at"] = max(incident["last_occurred_at"], when)
    if not late_event:
        incident["retry"] = event["retry"]
        incident["retry_state"] = event["retry"]["state"]
        incident["source_id"] = event["references"].get("source_id")
        incident["job_id"] = event["references"].get("job_id")
    fresh = _dt(now) - timedelta(seconds=600) < _dt(when) <= _dt(now)
    if failure:
        incident["failure_outcome"] = event["outcome"]
        incident["occurrence_count"] += 1
        inserted = (db.execute("INSERT OR IGNORE INTO attempts VALUES (?,?,?)", (key, event["attempt_id"], when)).rowcount
                    if event["outcome"] in ("failure", "uncertain") else 0)
        incident["attempt_count"] += inserted
        # Extra boundaries for an already-counted attempt are history, not new failures.
        if inserted and when > incident.get("last_success_at", ""):
            incident["failure_streak"] += 1
            incident["success_streak"] = 0
            incident["last_failure_at"] = max(incident.get("last_failure_at", ""), when)
        if event["outcome"] == "uncertain":
            unresolved = incident.setdefault("unresolved_operations", {})
            write = unresolved.setdefault(event["operation_id"], {}).setdefault(event["attempt_id"], {
                "references": event["references"], "occurred_at": when})
            write["occurred_at"] = min(write["occurred_at"], when)
            incident["success_streak"] = 0
        incident["uncertain"] = incident["uncertain"] or event["outcome"] == "uncertain"
        count = db.execute("SELECT count(*) FROM attempts WHERE incident_id=? AND occurred_at>? AND occurred_at<=?",
                           (key, _stamp(_dt(now) - timedelta(seconds=600)), _stamp(now))).fetchone()[0]
        immediate = (event["outcome"] == "uncertain" or event["retry"]["state"] == "exhausted"
                     or event["code"] in ("work_overdue", "weekly_failed", "terminal_failure")
                     or event["code"].endswith(("_retired", "_exhausted"))
                     or (event["component"] in ("digest", "weekly") and event["outcome"] == "failure"))
        outage = event["operation"] in ("read_probe", "heartbeat_probe", "storage_probe")
        if incident["lifecycle"] == "active" and fresh and not incident["qualified_at"] and (immediate or (outage and incident["failure_streak"] >= 2) or (not outage and count >= 3)):
            incident["qualified_at"] = _stamp(now)
            if event["component"] != "alert_transport":
                _intent(db, incident, "open", now)
    else:
        # Contract handoff: operation_reconciled explicitly confirms operation_id;
        # ordinary success, even with identical references, is never reconciliation.
        unresolved = incident.get("unresolved_operations", {})
        writes = unresolved.get(event["operation_id"])
        if reconciliation and writes is not None:
            for attempt, write in list(writes.items()):
                if when >= write["occurred_at"] and all(event["references"].get(k) == v for k, v in write["references"].items()
                                                       if v is not None and k not in ("evidence", "request_id")):
                    incident["recovery_operation"] = {"operation_id": event["operation_id"],
                                                       "references": event["references"]}
                    del writes[attempt]
            if not writes:
                del unresolved[event["operation_id"]]
        bound = not incident["uncertain"] or ("unresolved_operations" in incident and not unresolved)
        if bound:
            incident["uncertain"] = False
        new_success = bound and not late_event and db.execute("INSERT OR IGNORE INTO successful_attempts VALUES (?,?,?)",
                                          (key, event["attempt_id"], when)).rowcount
        if new_success:
            incident["failure_streak"] = 0
            incident["success_streak"] += 1
            incident["last_success_at"] = when
            if incident["success_streak"] >= 2:
                incident.update(lifecycle="recovered", recovered_at=when, recovery_qualified_at=_stamp(now),
                                recovery_evidence=event["event_id"])
                if incident["qualified_at"]:
                    _intent(db, incident, "recovered", now)
    if not late_event:
        incident["last_attempt_id"] = event["attempt_id"]
    _put(db, "incidents", key, incident, now)
    if not late_event:
        db.execute("INSERT INTO groups VALUES (?,?,?) ON CONFLICT(group_key) DO UPDATE SET "
                   "incident_id=excluded.incident_id,last_order=excluded.last_order", (group, key, order))
    return _membership(db, event["event_id"], key)


def _event(db, component, operation, code, outcome, now, *, scope=None, detail=None):
    identity = str(uuid.uuid4())
    return {"schema_version": 1, "event_id": identity, "occurred_at": _stamp(now),
            "component": component, "operation": operation, "operation_id": identity, "attempt_id": identity,
            "kind": "outcome", "outcome": outcome, "severity": "info" if outcome == "success" else "warning",
            "code": code, "summary": "Monitoring check completed.",
            "scope": scope or {"kind": "dependency", "id": component},
            "instance_id": _get(db, "state", "monitor")["instance_id"], "version": None,
            "references": {}, "retry": {"state": "none", "attempt": None, "next_at": None}, "detail": detail or {}}


def _delivery_event(db, alert, phase, now):
    event = _event(db, "alert_transport", "send", "alert_delivery", None, now,
                   scope={"kind": "task", "id": alert["alert_id"]})
    event.update(event_id=alert["attempt_id"] + ":" + phase, operation_id=alert["alert_id"],
                 attempt_id=alert["attempt_id"], kind="attempt" if phase == "attempt" else "outcome")
    if phase != "attempt":
        event.update(outcome={"sent": "success", "failed": "failure", "uncertain": "uncertain"}[alert["state"]],
                     code=alert.get("code") or "transport_result")
    raw = _json(validate_event(event))
    # Delivery history shares the reserved barrier budget; a full disk aborts the send.
    db.execute("INSERT OR IGNORE INTO events(event_id,occurred_at,envelope,digest,processed,incident_id) VALUES (?,?,?,?,1,?)",
               (event["event_id"], _stamp(now), raw, hashlib.sha256(raw.encode()).hexdigest(), alert["incident_id"]))
    _membership(db, event["event_id"], alert["incident_id"])


def _collector_status(db, name, now, errors, *, attempted_at=None):
    for error in errors:
        _diagnostic(error["code"], collector=name)
    try:
        with db:
            state = _get(db, "state", name, {})
            state.update(last_attempted_at=_stamp(attempted_at or now), completed_at=_stamp(now), errors=errors[:50])
            if not errors:
                state["last_successful_at"] = _stamp(now)
            for error in errors[:50]:
                _gap(db, name, error["code"], now)
                _accept(db, _event(db, "monitor", name, error["code"], "failure", now), now, fresh=True)
            _put(db, "state", name, state, now)
    except (sqlite3.Error, OSError, ValueError):
        _diagnostic("collector_status_unavailable", collector=name)


def _loop_events(db, name, sample, now):
    state = sample.get("execution_state", "unknown")
    if state not in ("running", "enabled", "failed", "disabled", "paused", "idle", "not_due", "not_applicable", "unknown", "waiting"):
        raise ValueError("Invalid loop state")
    for field in LOOP_FIELDS[:6]:
        if sample.get(field) is not None:
            _dt(sample[field])
    if sample.get("eligible_count") is not None and (type(sample["eligible_count"]) is not int or sample["eligible_count"] < 0):
        raise ValueError("Invalid eligible count")
    health = {field: sample.get(field) for field in LOOP_FIELDS}
    health.update(component=name, task=sample.get("task", name), vantage=sample.get("vantage", "local"))
    if sample.get("coverage_reason"):
        health["coverage_reason"] = sample["coverage_reason"]
    heartbeat = sample.get("heartbeat_at")
    dead = sample.get("liveness_state") == "failed"
    fresh = heartbeat and 0 <= (_dt(now) - _dt(heartbeat)).total_seconds() <= 65
    missing = dead or not fresh
    lease = sample.get("lease_expires_at")
    deferred = not dead and missing and state == "running" and lease and _dt(now) < _dt(lease)
    trusted = sample.get("heartbeat_trusted", True)
    health["status"] = "failure" if dead else "unknown" if deferred or not trusted else "stale" if missing else "observed"
    if deferred:
        health["coverage_reason"] = "inflight_lease_no_liveness"
    elif not trusted:
        health["coverage_reason"] = "independent_liveness_not_observed"
    if (state in ("disabled", "paused", "not_applicable") or (state == "unknown" and not heartbeat and not dead)
            or (state in ("idle", "not_due", "unknown") and not missing)):
        health["status"] = state
    if state == "waiting" and not missing:
        health["status"] = "waiting"
    events = []
    if (state not in ("disabled", "paused", "not_applicable") and not deferred and trusted
            and (heartbeat or state != "unknown" or dead)):
        identity = hashlib.sha256(_json([name, health["task"], health["vantage"]]).encode()).hexdigest()
        events.append(_event(db, name, "heartbeat_probe", "heartbeat_missing", "failure" if missing else "success", now,
                             scope={"kind": "task", "id": identity}))
    deadline = sample.get("lease_expires_at") or sample.get("next_due_at")
    deadline = _stamp(deadline) if deadline else None
    completed_deadline = _stamp(sample["completed_deadline"]) if sample.get("completed_deadline") else None
    health_id = _json([name, health["task"], health["vantage"]])
    previous = _get(db, "health", health_id, {})
    overdue_work = previous.get("overdue_work", {})
    if sample.get("eligible_count", 0) and state not in ("disabled", "paused", "idle", "not_applicable", "unknown", "waiting"):
        if deadline:
            overdue = _dt(now) >= _dt(deadline) + timedelta(seconds=300)
            if overdue and not (deadline == completed_deadline and sample.get("last_progress_at")):
                work = hashlib.sha256(_json([health["task"], health["vantage"], deadline]).encode()).hexdigest()
                overdue_work.setdefault(work, {"deadline": deadline, "detected_at": now, "confirmations": 0})
                events.append(_event(db, name, "progress_probe", "work_overdue", "failure", now,
                                     scope={"kind": "task", "id": work}))
        else:
            health["coverage_reason"] = "deadline_unknown"
    # Producer handoff: completed_deadline identifies the completed due/lease;
    # last_progress_at alone might belong to unrelated work in the same queue.
    for work, pending in list(overdue_work.items()):
        if (completed_deadline == pending["deadline"] and sample.get("last_progress_at")
                and _dt(sample["last_progress_at"]) > _dt(pending["detected_at"])):
            pending["completed_at"] = sample["last_progress_at"]
        if pending.get("completed_at") and not missing and trusted and state not in ("disabled", "paused", "unknown"):
            events.append(_event(db, name, "progress_probe", "work_overdue", "success", now,
                                 scope={"kind": "task", "id": work}, detail={"last_progress_at": pending["completed_at"]}))
            pending["confirmations"] += 1
            if pending["confirmations"] >= 2:
                del overdue_work[work]
    health["overdue_work"] = overdue_work
    _put(db, "health", health_id, health, now)
    return events


def _boundary_health(db, event, now):
    """Project the boundary helper's component-local loop, not invented queue state."""
    native_task = event["component"] == "telegram_native" and event["operation"].endswith("_task")
    detail = event["detail"]
    heartbeat = event["kind"] == "heartbeat" and (event["operation"] == "loop" or native_task)
    entry = heartbeat and event["code"] == "loop_entered"
    supervised = heartbeat and event["code"] in ("loop_supervised", "loop_thread_dead", "execution_deadline_unknown")
    passed = (event["operation"] == "loop" and event["code"] == "loop_pass_completed") or (native_task and heartbeat)
    progress = event["detail"].get("last_progress_at") if event["outcome"] == "success" else None
    loop_failure = (event["operation"] == "loop" or native_task) and event["outcome"] == "failure"
    if not (heartbeat or passed or progress or loop_failure):
        return
    component = event["component"]
    task = event["operation"] if native_task else "loop"
    key = _json([component, task, "local"])
    health = _get(db, "health", key, {})
    when = _stamp(event["occurred_at"])
    health.update(component=component, task=task, vantage="local", observation_source="boundary")
    if (heartbeat or passed or loop_failure) and when >= health.get("sample_at", ""):
        # A new unknown/partial sampler result replaces old queue knowledge.
        health.update(sample_at=when, execution_state=detail.get("execution_state", "unknown"),
                      eligible_count=None, candidate_count=detail.get("eligible_count"),
                      eligibility_basis="claim_scan_candidates", next_due_at=detail.get("next_due_at"),
                      lease_expires_at=detail.get("lease_expires_at"),
                      coverage_reason="candidate_eligibility_unverified" if "eligible_count" in detail else "queue_sample_unknown")
    if entry:
        health["pass_entered_at"] = max(when, health.get("pass_entered_at", ""))
        if not health.get("heartbeat_trusted"):
            health.update(heartbeat_at=None, heartbeat_trusted=False)
    if supervised and when >= health.get("liveness_observed_at", ""):
        thread_state = detail.get("thread_state", "unknown")
        health.update(liveness_observed_at=when, liveness_state="failed" if thread_state == "dead" else thread_state,
                      thread_state=thread_state, active_task=detail.get("active_task"),
                      execution_started_at=detail.get("execution_started_at"),
                      heartbeat_trusted=(thread_state == "alive" and bool(detail.get("heartbeat_at"))) or thread_state == "dead")
    elif heartbeat and not entry and not supervised:
        health["heartbeat_trusted"] = True
    if detail.get("completed_deadline") and progress and when >= health.get("completion_evidence_at", ""):
        health.update(completed_deadline=detail["completed_deadline"], completion_evidence_at=when)
    for field, value in (("heartbeat_at", (detail.get("heartbeat_at") if supervised else when) if heartbeat and not entry else None),
                         ("last_pass_at", detail.get("last_pass_at", when) if passed or loop_failure else None),
                         ("last_success_at", detail.get("last_success_at", when if event["outcome"] == "success" or (native_task and passed) else None)),
                         ("last_progress_at", progress)):
        value = _stamp(value) if value else None
        if value and value > (health.get(field) or ""):
            health[field] = value
    if when >= health.get("last_boundary_at", ""):
        health.update(last_boundary_at=when, instance_id=event["instance_id"],
                      status="failure" if loop_failure else "observed")
    # Late replay cannot make historical observations look currently fresh.
    latest = max(when, health.get("observed_at", when))
    if not health.get("heartbeat_at"):
        health["status"] = "unknown"
    elif (_dt(now) - _dt(health["heartbeat_at"])).total_seconds() > 65:
        health["status"] = "stale"
    _put(db, "health", key, health, latest)


def _boundary_checks(db, now):
    for row in db.execute("SELECT id,payload FROM projections WHERE kind='health' "
                          "AND json_extract(payload,'$.observation_source')='boundary' ORDER BY id LIMIT 100").fetchall():
        health = json.loads(row["payload"])
        last = health.get("last_checked_at")
        if last and _dt(now) < _dt(last) + timedelta(seconds=30):
            continue
        sample = dict(health)
        sample["heartbeat_trusted"] = health.get("heartbeat_trusted", False)
        # Scan candidates do not establish downstream eligibility. An active
        # recorded lease does establish unfinished claimed work worth checking.
        sample["eligible_count"] = int(health.get("execution_state") == "running" and bool(health.get("lease_expires_at")))
        events = _loop_events(db, health["component"], sample, now)
        checked = _get(db, "health", row["id"])
        health.update(status=checked["status"], coverage_reason=checked.get("coverage_reason", health.get("coverage_reason")),
                      overdue_work=checked["overdue_work"], last_checked_at=now)
        _put(db, "health", row["id"], health, now)
        for event in events:
            if _accept(db, event, now, fresh=True) == "stored":
                incident = _project(db, event, now)
                db.execute("UPDATE events SET processed=1,incident_id=? WHERE event_id=?", (incident, event["event_id"]))


def _read_log(db, name, path, now):
    cursor = _cursor(db, "log:" + name)
    segments = producer_log_files(path)
    if not segments:
        raise OSError("Producer log unavailable")
    old = (cursor or {}).get("segments", {})
    if cursor and "segments" not in cursor:
        old[_json(cursor["identity"])] = {"offset": cursor["offset"], "size": cursor["offset"], "path": path}
    current, remaining = {}, 100
    for segment in segments:
        with open(segment, "rb") as stream:
            stat = os.fstat(stream.fileno())
            identity = [stat.st_dev, stat.st_ino]
            key = _json(identity)
            previous = old.get(key)
            offset = previous["offset"] if previous else (stat.st_size if cursor is None else 0)
            discard = previous.get("discard", False) if previous else False
            if cursor is None and offset:
                _gap(db, name, "log_activation_history_unavailable", now, count=0)
            if previous and (previous.get("path") != segment or stat.st_size < previous.get("size", offset)):
                _gap(db, name, "log_rotation_or_truncation", now, count=int(stat.st_size < previous.get("size", offset)))
            if stat.st_size < offset:
                offset, discard = 0, False
            stream.seek(offset)
            while remaining:
                line = stream.readline(17000)
                if not line:
                    break
                remaining -= 1
                if discard:
                    discard = not line.endswith(b"\n")
                    offset = stream.tell()
                    continue
                if not line.endswith(b"\n"):
                    if len(line) >= 17000:
                        _gap(db, name, "log_line_oversized", now)
                        offset, discard = stream.tell(), True
                    break
                try:
                    raw = json.loads(line)
                    result = _accept(db, raw["monitoring_event"], now)
                    if result == "dropped":
                        remaining = 0
                        break
                except (ValueError, KeyError, TypeError):
                    _gap(db, name, "log_line_invalid", now)
                offset = stream.tell()
            current[key] = {"offset": offset, "size": stat.st_size, "path": segment, "discard": discard}
    for key, previous in old.items():
        if key not in current:
            lost = previous["offset"] < previous.get("size", previous["offset"])
            _gap(db, name, "log_retained_backlog_lost" if lost else "log_rotation_or_truncation", now, count=int(lost))
    active = next((k for k, v in current.items() if v["path"] == path), next(reversed(current)))
    _set_cursor(db, "log:" + name, {"segments": current, "identity": json.loads(active), "offset": current[active]["offset"]})


def _start_probe(name, call):
    if name in _running:
        thread, results = _running[name]
        if thread.is_alive():
            return thread, results
        # A result returned after its deadline is not a current observation.
        del _running[name]
    results = queue.Queue(maxsize=1)
    def run():
        try:
            results.put((True, call()))
        except Exception:
            results.put((False, None))
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    _running[name] = (thread, results)
    return thread, results


def collect_once(spool, *, now, probes, canonical_reader, _ready=None) -> dict:
    """probes maps safe names to bounded callables, or log descriptors {path: ...}."""
    now = _stamp(now)
    counts = {"stored": 0, "duplicate": 0, "conflict": 0, "dropped": 0, "processed": 0, "errors": []}
    due = []
    for name, probe in list(probes.items())[:64]:
        last = _cursor(spool, "probe:" + name)
        if _ready is None and last and _dt(now) < _dt(last) + timedelta(seconds=30):
            continue
        due.append((name, probe))
        if callable(probe) and _ready is None:
            _start_probe(name, probe)
    deadline = time.monotonic() + 5
    for name, probe in due:
        try:
            with spool:
                if isinstance(probe, dict) and "path" in probe:
                    _read_log(spool, name, probe["path"], now)
                elif probe is None:
                    _put(spool, "health", _json([name, name, "local"]),
                         {"component": name, "task": name, "vantage": "local", "status": "unknown",
                          "coverage_reason": "probe_not_configured"}, now)
                else:
                    if _ready is not None:
                        ok, result = _ready[name]
                    else:
                        thread, results = _running[name]
                        try:
                            ok, result = results.get(timeout=max(0, deadline - time.monotonic()))
                            del _running[name]
                        except queue.Empty:
                            ok, result = False, None
                    component = getattr(probe, "component", name)
                    if not ok:
                        result = {"events": [_event(spool, component, getattr(probe, "operation", "read_probe"),
                                                     "probe_unavailable", "failure", now,
                                                     scope=getattr(probe, "scope", None))],
                                   "task": getattr(probe, "task", getattr(probe, "operation", name)),
                                   "vantage": getattr(probe, "vantage", "local")}
                    if isinstance(result, dict) and "execution_state" in result:
                        events = _loop_events(spool, component, result, now)
                    else:
                        observation = result if isinstance(result, dict) and "events" in result else {}
                        events = observation.get("events", result if isinstance(result, list) else [result])
                        last = events[-1] if events else {}
                        component = last.get("component", component)
                        task, vantage = observation.get("task", name), observation.get("vantage", "local")
                        health_id = _json([component, task, vantage])
                        health = _get(spool, "health", health_id, {})
                        health.update(component=component, task=task, vantage=vantage, heartbeat_at=now,
                                      last_pass_at=now, next_due_at=_stamp(_dt(now) + timedelta(seconds=30)),
                                       status=last.get("outcome", "unknown"))
                        if not events:
                            health["coverage_reason"] = "no_verifiable_identities"
                        if last.get("outcome") == "success":
                            health["last_success_at"] = now
                        _put(spool, "health", health_id, health, now)
                    for event in events[:100]:
                        # Probe callables produce new observations, unlike replayable
                        # canonical/log inputs. They must still work during PG loss.
                        counts[_accept(spool, event, now, fresh=True)] += 1
                _set_cursor(spool, "probe:" + name, now)
        except Exception:
            counts["errors"].append({"component": name, "code": "collection_unavailable"})
            try:
                with spool:
                    _gap(spool, name, "collection_unavailable", now)
            except (sqlite3.Error, OSError):
                _diagnostic("collection_gap_unavailable")
    if canonical_reader:
        try:
            result = canonical_reader(cursor=_cursor(spool, "canonical"), limit=100)
            if len(result["events"]) > 100:
                raise ValueError("Unbounded canonical batch")
            admitted = {"stored": 0, "duplicate": 0, "conflict": 0}
            with spool:
                for event in result["events"]:
                    outcome = _accept(spool, event, now)
                    if outcome not in admitted:
                        break
                    admitted[outcome] += 1
                else:
                    _set_cursor(spool, "canonical", result["next_cursor"])
                    _put(spool, "state", "canonical", result["coverage"], now)
                    state = _get(spool, "state", "canonical_collection", {})
                    state["lag_seconds"] = result["coverage"].get("lag_seconds", 0)
                    _put(spool, "state", "canonical_collection", state, now)
            for outcome, count in admitted.items():
                counts[outcome] += count
            # Keep the admitted prefix and bounded compaction progress on pressure.
            # The unchanged cursor retries the batch; saved event IDs deduplicate it.
            if sum(admitted.values()) != len(result["events"]):
                raise ValueError("Canonical admission incomplete")
        except Exception:
            counts["errors"].append({"component": "canonical", "code": "collection_unavailable"})
    try:
        with spool:
            for row in spool.execute("SELECT event_id,envelope FROM events WHERE processed=0 AND blocked=0 AND envelope<>'' "
                                     "ORDER BY occurred_at,event_id LIMIT 100").fetchall():
                event = json.loads(row["envelope"])
                _boundary_health(spool, event, now)
                incident = _project(spool, event, now)
                # Success codes normally differ from failure codes. Match the
                # corresponding operation/scope, never unrelated reachability.
                if event["outcome"] == "success":
                    matches = spool.execute("SELECT payload FROM projections WHERE kind='incidents' "
                        "AND json_extract(payload,'$.lifecycle')='active' "
                        "AND json_extract(payload,'$.component')=? AND json_extract(payload,'$.operation')=? "
                        "AND json_extract(payload,'$.scope_kind')=? AND json_extract(payload,'$.scope_id')=? LIMIT 100",
                        (event["component"], event["operation"], event["scope"]["kind"], event["scope"]["id"])).fetchall()
                    for match in matches:
                        candidate = json.loads(match[0])
                        if candidate["code"] != event["code"]:
                            incident = _project(spool, dict(event, code=candidate["code"], reconciliation_code=event["code"]), now)
                spool.execute("UPDATE events SET processed=1,incident_id=? WHERE event_id=?", (incident, row["event_id"]))
                counts["processed"] += 1
            _boundary_checks(spool, now)
            state = _get(spool, "state", "monitor")
            missed = max(0, int((_dt(now) - _dt(state.get("heartbeat_at") or now)).total_seconds() // 30) - 1)
            state.update(heartbeat_at=now, spool=spool_health(spool), errors=counts["errors"][:50],
                         missed_observations=state.get("missed_observations", 0) + missed,
                         diagnostic_retention="external_stderr_policy_not_observed")
            if probes and _ready is None:
                configured = {getattr(probe, "component", name) for name, probe in probes.items() if probe}
                state["missing_components"] = [name for name in REQUIRED if name not in configured]
            _put(spool, "state", "monitor", state, now)
    except (sqlite3.Error, OSError):
        counts["errors"].append({"component": "spool", "code": "durability_unavailable"})
    if canonical_reader:
        _collector_status(spool, "canonical_collection", now,
                          [error for error in counts["errors"] if error.get("component") == "canonical"])
    other_errors = [error for error in counts["errors"] if error.get("component") != "canonical"]
    if other_errors:
        _collector_status(spool, "collection", now, other_errors)
    return counts


def _project_pg(conn, rows, deadline=None):
    projected = []
    for row in rows:
        if deadline is not None and time.monotonic() >= deadline:
            break
        kind = row["kind"]
        data = json.loads(row["payload"])
        columns = list(PROJECTIONS[kind]) + ["projection_version", "observed_at", "payload"]
        values = [data.get(col) for col in columns[:-1]] + [Jsonb(data)]
        key = columns[0]
        updates = ",".join(f"{col}=excluded.{col}" for col in columns[1:])
        table = "newsletter_monitoring_" + kind
        conn.execute(f"INSERT INTO {table} ({','.join(columns)}) VALUES ({','.join(['%s'] * len(columns))}) "
                     f"ON CONFLICT({key}) DO UPDATE SET {updates} WHERE {table}.projection_version < excluded.projection_version", values)
        projected.append(row)
    return projected


def _complete(work):
    """Synchronous public API; main drives the same generators without blocking."""
    try:
        call = next(work)
        while True:
            try:
                value = call()
            except Exception as exc:
                call = work.throw(exc)
            else:
                call = work.send(value)
    except StopIteration as done:
        return done.value


def replay_once(spool, *, now, connect) -> dict:
    return _complete(_replay(spool, now=now, connect=connect))


def _saved_events(conn, identities):
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute("SELECT e.event_id,e.envelope,c.digest FROM newsletter_monitoring_events e "
                           "LEFT JOIN newsletter_monitoring_completions c USING(event_id) "
                           "WHERE e.event_id=ANY(%s)", (list(identities),)).fetchall()
    return {row["event_id"]: row for row in rows}


def _saved_attempts(conn, identities):
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute("SELECT incident_id,attempt_id,successful,occurred_at FROM newsletter_monitoring_attempts "
                           "WHERE attempt_id=ANY(%s) LIMIT 10101", (list(identities),)).fetchall()
    if len(rows) > 10100:
        raise ValueError("Unbounded attempt history")
    return rows


def _replay(spool, *, now, connect, clock=None):
    # Keep each pass bounded; the scheduler accelerates starts during canonical lag.
    errors, accepted = [], []
    rows = spool.execute("SELECT * FROM events WHERE ((acknowledged=0 AND blocked=0) OR blocked=3) AND envelope<>'' "
                         "ORDER BY occurred_at,event_id LIMIT 100").fetchall()
    projections = spool.execute("SELECT * FROM projections WHERE dirty=1 ORDER BY kind,id LIMIT 100").fetchall()
    # These are locally processed facts, not producer preinserts. Include legacy
    # empty envelopes; their digest must match PG before migrating completion.
    position = _cursor(spool, "completion_through") or 0
    candidate_where = ("processed=1 AND (blocked IN (0,2) OR (blocked=4 AND EXISTS "
                       "(SELECT 1 FROM incident_events m WHERE m.event_id=events.event_id AND m.acknowledged=0))) ")
    candidates = spool.execute("SELECT rowid AS queue_rowid,* FROM events WHERE " + candidate_where +
                               "AND rowid>? ORDER BY rowid LIMIT 100", (position,)).fetchall()
    if not candidates:
        candidates = spool.execute("SELECT rowid AS queue_rowid,* FROM events WHERE " + candidate_where +
                                   "ORDER BY rowid LIMIT 100").fetchall()
    dirty = spool.execute("SELECT count(*) FROM projections WHERE dirty=1 AND kind<>'state'").fetchone()[0]
    cutoff = _stamp(_dt(now) - timedelta(seconds=600))
    pending_attempt = ("NOT EXISTS (SELECT 1 FROM events e WHERE e.processed=0 "
                       "AND json_extract(NULLIF(e.envelope,''),'$.attempt_id')=a.attempt_id) ")
    attempts = spool.execute("SELECT incident_id,attempt_id,occurred_at,0 AS successful FROM attempts a WHERE occurred_at<=? AND " + pending_attempt +
                             "UNION ALL SELECT incident_id,attempt_id,occurred_at,1 AS successful FROM successful_attempts "
                             "a WHERE occurred_at<=? AND " + pending_attempt + "LIMIT 100", (cutoff, cutoff)).fetchall()
    memberships = spool.execute("SELECT m.incident_id,m.event_id,e.envelope,e.digest FROM incident_events m "
                                "JOIN events e ON e.event_id=m.event_id WHERE m.acknowledged=0 "
                                "AND e.processed=1 AND e.blocked IN (0,2,4) "
                                "AND e.event_id IN (" + ",".join("?" for _ in candidates) + ") "
                                "ORDER BY e.occurred_at,m.event_id,m.incident_id LIMIT 10100",
                                [r["event_id"] for r in candidates]).fetchall()
    required = {row["event_id"]: [tuple(member) for member in spool.execute(
        "SELECT incident_id,event_id FROM incident_events WHERE event_id=? AND acknowledged=0", (row["event_id"],))]
        for row in candidates}
    def transfer():
        transferred, conflicts, linked, completed, archived = [], [], [], [], []
        with connect() as conn:
            deadline = time.monotonic() + 3
            # Each envelope gets a savepoint so one conflicting ID cannot poison the batch.
            with conn.transaction():
                for row in rows:
                    if time.monotonic() >= deadline:
                        break
                    try:
                        with conn.transaction():
                            transferred.extend(ingest_events(conn, [json.loads(row["envelope"])]))
                    except ValueError:
                        conflicts.append({"event_id": row["event_id"], "code": "replay_conflict"})
                projected = _project_pg(conn, projections, deadline)
                saved_events = _saved_events(conn, {r["event_id"] for r in rows + candidates + memberships})
                for member in memberships:
                    if time.monotonic() >= deadline:
                        break
                    record = saved_events.get(member["event_id"])
                    if not record or hashlib.sha256(_json(record["envelope"]).encode()).hexdigest() != member["digest"]:
                        continue
                    predicate = "e.event_id=%s AND e.envelope=%s"
                    values = (member["incident_id"], member["event_id"], Jsonb(record["envelope"]))
                    conn.execute("INSERT INTO newsletter_monitoring_incident_events(incident_id,event_id) "
                                 "SELECT %s,event_id FROM newsletter_monitoring_events e WHERE "
                                 + predicate + " ON CONFLICT DO NOTHING", values)
                    saved = conn.execute("SELECT 1 FROM newsletter_monitoring_incident_events m "
                                         "JOIN newsletter_monitoring_events e ON e.event_id=m.event_id "
                                         "WHERE m.incident_id=%s AND " + predicate,
                                         values).fetchone()
                    if saved:
                        linked.append((member["incident_id"], member["event_id"]))
                # A receipt covers all processing effects at this SQLite snapshot.
                # Never infer completion from event presence, or invent membership
                # for old tombstones that had no recorded assignment.
                all_projected = sum(r["kind"] != "state" for r in projected) == dirty
                for row in candidates:
                    if time.monotonic() >= deadline or not all_projected:
                        break
                    record = saved_events.get(row["event_id"])
                    if not record or hashlib.sha256(_json(record["envelope"]).encode()).hexdigest() != row["digest"]:
                        if not row["envelope"] and not any(e["code"] == "legacy_body_unavailable" for e in conflicts):
                            conflicts.append({"event_id": row["event_id"], "code": "legacy_body_unavailable"})
                        continue
                    if any(member not in linked for member in required[row["event_id"]]):
                        continue
                    if record["digest"] is not None and record["digest"] != row["digest"]:
                        raise ValueError("Completion digest conflict")
                    conn.execute("INSERT INTO newsletter_monitoring_completions(event_id,digest) VALUES (%s,%s) "
                                 "ON CONFLICT DO NOTHING", (row["event_id"], row["digest"]))
                    completed.append(row["event_id"])
                duplicates = [row["event_id"] for row in rows if row["blocked"] == 3
                              and (record := saved_events.get(row["event_id"]))
                              and record["digest"] == row["digest"] and row["event_id"] in transferred]
                restored = _saved_attempts(conn, {json.loads(r["envelope"])["attempt_id"] for r in rows
                                                 if r["blocked"] == 3 and r["event_id"] in transferred
                                                 and r["event_id"] not in duplicates})
                if all_projected:
                    for attempt in attempts:
                        if time.monotonic() >= deadline:
                            break
                        conn.execute("INSERT INTO newsletter_monitoring_attempts(incident_id,attempt_id,successful,occurred_at) "
                                     "VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                                     (attempt["incident_id"], attempt["attempt_id"], bool(attempt["successful"]), attempt["occurred_at"]))
                        archived.append(attempt)
            conn.commit()
        return transferred, conflicts, projected, linked, completed, duplicates, archived, restored
    try:
        accepted, errors, projections, linked, completed, duplicates, archived, restored = yield transfer
        # A crash above this line only repeats idempotent PG writes, never delivery.
        with spool:
            spool.executemany("UPDATE events SET acknowledged=1 WHERE event_id=?", [(key,) for key in accepted])
            spool.executemany("UPDATE events SET blocked=0 WHERE event_id=? AND blocked=3", [(key,) for key in accepted])
            spool.executemany("UPDATE events SET acknowledged=1,processed=1,blocked=4 WHERE event_id=?",
                              [(key,) for key in completed + duplicates])
            if candidates:
                _set_cursor(spool, "completion_through", candidates[-1]["queue_rowid"])
            if archived and not _cursor(spool, "durable_dedup"):
                _set_cursor(spool, "durable_dedup", True)
                spool.execute("UPDATE events SET blocked=3 WHERE processed=0 AND blocked=0")
            for attempt in archived:
                table = "successful_attempts" if attempt["successful"] else "attempts"
                spool.execute(f"DELETE FROM {table} WHERE incident_id=? AND attempt_id=? AND occurred_at=?",
                              (attempt["incident_id"], attempt["attempt_id"], attempt["occurred_at"]))
            for attempt in restored:
                table = "successful_attempts" if attempt["successful"] else "attempts"
                spool.execute(f"INSERT OR IGNORE INTO {table} VALUES (?,?,?)",
                              (attempt["incident_id"], attempt["attempt_id"], _stamp(attempt["occurred_at"])))
            spool.executemany("UPDATE incident_events SET acknowledged=1 WHERE incident_id=? AND event_id=?", linked)
            for row in projections:
                spool.execute("UPDATE projections SET dirty=0 WHERE kind=? AND id=? AND version=?",
                              (row["kind"], row["id"], row["version"]))
            for error in errors:
                if error["code"] == "replay_conflict":
                    spool.execute("UPDATE events SET blocked=1 WHERE event_id=?", (error["event_id"],))
            state = _get(spool, "state", "monitor")
            state["last_replay_at"] = clock() if clock else _stamp(now)
            _put(spool, "state", "monitor", state, now)
    except Exception:
        accepted = []
        errors.append({"code": "replay_unavailable"})
    _collector_status(spool, "replay", clock() if clock else now, errors, attempted_at=now)
    health = spool_health(spool)
    return {"accepted": len(accepted), "remaining": health["pending_count"],
            "oldest_pending_at": health["oldest_pending_at"], "errors": errors}


def send_alerts_once(spool, *, now, send) -> dict:
    return _complete(_send_alert(spool, now=now, send=send))


def _send_alert(spool, *, now, send, clock=None):
    counts = {"sent": 0, "failed": 0, "uncertain": 0, "errors": []}
    # One durable transition; the scheduler runs a bounded concurrent batch.
    row = spool.execute("SELECT id,payload FROM projections WHERE kind='alerts' "
                        "AND json_extract(payload,'$.state') IN ('pending','failed') "
                        "AND json_extract(payload,'$.next_attempt_at')<=? "
                        "ORDER BY json_extract(payload,'$.queued_at'),id LIMIT 1", (_stamp(now),)).fetchone()
    if not row:
        return dict(counts, empty=True)
    alert = json.loads(row["payload"])
    incident = _get(spool, "incidents", alert["incident_id"], {})
    if not _telegram_eligible(incident):
        with spool:
            alert.update(state="suppressed", code="dashboard_only", next_attempt_at=None)
            _put(spool, "alerts", row["id"], alert, now)
        return counts
    if alert["transition"] == "recovered" and "text" in alert:
        opening = _get(spool, "alerts", alert["incident_id"] + ":open", {})
        alert["text"] = alert["text"].split(" Opening delivery:", 1)[0] + f" Opening delivery: {opening.get('state', 'unknown')}."
    try:
        with spool:
            alert.update(state="sending", attempted_at=_stamp(now), attempt_id=str(uuid.uuid4()))
            alert["latency_seconds"] = (_dt(now) - _dt(alert["qualified_at"])).total_seconds()
            alert = _put(spool, "alerts", row["id"], alert, now)
            _delivery_event(spool, alert, "attempt", now)
    except (sqlite3.Error, OSError):
        counts["errors"].append({"code": "send_barrier_unavailable"})
        _diagnostic("send_barrier_unavailable", alert_id=row["id"])
        return counts
    try:
        result = yield lambda: send(alert.get("text", "Monitoring incident " + alert["incident_id"] + ": " + alert["transition"]), row["id"])
        if result["outcome"] not in ("sent", "failed", "uncertain"):
            raise ValueError("Invalid sender result")
        finished_at = clock() if clock else now
        delay = max(30, float(result.get("retry_after_seconds") or 30))
        next_attempt = _stamp(_dt(finished_at) + timedelta(seconds=delay)) if result["outcome"] == "failed" else None
    except Exception:
        result = {"outcome": "uncertain", "code": "send_outcome_unknown"}
        next_attempt = None
        finished_at = clock() if clock else now
    alert = _get(spool, "alerts", row["id"])
    alert.update(state=result["outcome"], message_id=str(result["message_id"])[:200] if result.get("message_id") else None,
                 code=result.get("code") if result.get("code") in ("sent", "rejected", "rate_limited", "not_configured") else "transport_result")
    alert["next_attempt_at"] = next_attempt
    if result["outcome"] != "sent":
        _diagnostic("alert_delivery_" + result["outcome"], alert_id=row["id"], attempt_id=alert["attempt_id"])
    try:
        with spool:
            _put(spool, "alerts", row["id"], alert, finished_at)
            _delivery_event(spool, alert, "result", finished_at)
            incident = _get(spool, "incidents", alert["incident_id"], {})
            if alert["transition"] == "open" and incident.get("lifecycle") == "recovered":
                _intent(spool, incident, "recovered", now)
        counts[result["outcome"]] += 1
    except (sqlite3.Error, OSError):
        # Keep sending barrier; restart promotes it to uncertain.
        counts["errors"].append({"code": "send_result_unavailable"})
        _diagnostic("send_result_unavailable", alert_id=row["id"], attempt_id=alert["attempt_id"])
    return counts


def cleanup_once(spool, *, now, connect) -> dict:
    """Size maintenance only; connect is retained for existing callers."""
    result = {"sqlite_deleted": 0, "postgres_deleted": 0, "errors": []}
    try:
        with spool:
            before = spool.execute("SELECT count(*) FROM events").fetchone()[0]
            _room(spool, 0, now)
            result["sqlite_deleted"] = before - spool.execute("SELECT count(*) FROM events").fetchone()[0]
            # Recovered episodes never count further success boundaries. Failure
            # attempt identities remain necessary for late distinct event IDs.
            spool.execute("DELETE FROM successful_attempts WHERE incident_id IN (SELECT id FROM projections "
                          "WHERE kind='incidents' AND json_extract(payload,'$.lifecycle')='recovered')")
        spool.execute("PRAGMA incremental_vacuum(64)")
    except (OSError, sqlite3.Error):
        result["errors"].append({"code": "spool_cleanup_unavailable"})
    _collector_status(spool, "cleanup", now, result["errors"], attempted_at=now)
    result.update(spool_health(spool))
    result["gaps"] = [json.loads(row[0]) for row in spool.execute("SELECT payload FROM projections WHERE kind='state' AND id LIKE 'gap:%' LIMIT 20")]
    return result


def _configured_probe(spec):
    def run():
        kind = spec["kind"]
        if kind == "loop":
            with open(spec["path"], "rb") as stream:
                return json.loads(stream.read(16385))
        if kind == "storage":
            path = spec["path"]
            used, spool_used = _storage_usage(path, spec.get("logs", []))
            if (used >= BUDGET - METADATA_RESERVE or spool_used >= SPOOL_BUDGET - METADATA_RESERVE
                    or shutil.disk_usage(os.path.dirname(path) or ".").free < RESERVE):
                raise OSError("Storage pressure")
            return True
        if kind == "postgres":
            with psycopg.connect(os.environ[spec["dsn_env"]], connect_timeout=3, options="-c statement_timeout=2000") as conn:
                conn.execute("SELECT 1")
            return True
        if kind == "http":
            with httpx.Client(timeout=4, follow_redirects=False) as client:
                with client.stream("GET", spec["url"]) as response:
                    response.raise_for_status()
            return True
        raise ValueError("Unknown probe")
    return run


def read_inputs(conn, *, cursor, limit):
    """Canonical and already-persisted envelopes on the SAME caller transaction.

    SHARE locks exclude in-flight inserts before advancing the timestamp cursor;
    without this, commit-order inversion can silently skip an older timestamp.
    Caller must commit activation watermarks before advancing the SQLite cursor.
    """
    cursor = cursor or {}
    if not 2 <= limit <= 100:
        raise ValueError("Invalid input batch")
    with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
        result = read_canonical(conn, cursor=cursor.get("canonical"), limit=limit // 2)
        cur.execute("SET LOCAL lock_timeout='1s'")
        cur.execute("LOCK TABLE newsletter_monitoring_events IN SHARE MODE")
        cur.execute("SELECT pg_advisory_xact_lock(710343)")
        high = cur.execute("SELECT ingested_at,event_id FROM newsletter_monitoring_events "
                           "ORDER BY ingested_at DESC,event_id DESC LIMIT 1").fetchone()
        position = [_stamp(high["ingested_at"]), high["event_id"]] if high else ["0001-01-01T00:00:00.000000Z", ""]
        cur.execute("INSERT INTO newsletter_monitoring_watermarks(table_name,position) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                    ("newsletter_monitoring_events", Jsonb(position)))
        watermark = cur.execute("SELECT position FROM newsletter_monitoring_watermarks WHERE table_name=%s",
                                ("newsletter_monitoring_events",)).fetchone()["position"]
        position = cursor.get("operational", watermark)
        rows = cur.execute("SELECT ingested_at,event_id,envelope FROM newsletter_monitoring_events "
                           "WHERE (ingested_at,event_id)>(%s,%s) ORDER BY ingested_at,event_id LIMIT %s",
                           (*position, limit - len(result["events"]))).fetchall()
        if rows:
            position = [_stamp(rows[-1]["ingested_at"]), rows[-1]["event_id"]]
        result["coverage"]["lag_seconds"] = max(0, (high["ingested_at"] - _dt(position[0])).total_seconds()) if high else 0
        result["events"].extend(row["envelope"] for row in rows)
        result["next_cursor"] = {"canonical": result["next_cursor"], "operational": position}
        return result


def _configured_probes(specs, path, *, connect=None, source_client=None):
    specs = list(specs)
    if not any(spec["component"] == "storage" for spec in specs):
        specs.insert(0, {"component": "storage", "kind": "storage", "path": path,
                         "operation": "storage_probe", "logs": [s["path"] for s in specs if s["kind"] == "log"]})
    probes = dict.fromkeys(REQUIRED)
    log_paths = []
    for spec in specs[:64]:
        name = spec["component"]
        defaults = {"ghost": ("article_verification", "origin"), "source": ("watch_verification", "origin"),
                    "mysql": ("read_probe", "database")}
        operation, vantage = defaults.get(spec["kind"], ("read_probe", "local"))
        operation, vantage = spec.get("operation", operation), spec.get("vantage", vantage)
        spec = dict(spec, operation=operation, vantage=vantage)
        key = _json([name, operation, vantage])
        if key in probes:
            raise ValueError("Duplicate probe identity")
        scope = {"kind": "dependency", "id": hashlib.sha256(key.encode()).hexdigest()}
        if spec.get("enabled") is False:
            def probe(operation=operation, vantage=vantage):
                return {"execution_state": "disabled", "task": operation, "vantage": vantage}
        elif spec["kind"] == "log":
            probes[key] = {"path": spec["path"], "component": name}
            probes.pop(name, None)
            log_paths.append(spec["path"])
            continue
        elif spec["kind"] in ("ghost", "source", "mysql"):
            def probe(spec=spec, operation=operation, vantage=vantage):
                from . import monitoring_verification as verification
                kind = spec["kind"]
                required = {"ghost": ("GHOST_API_URL", "GHOST_ADMIN_API_KEY", "GHOST_PUBLIC_URL"),
                            "source": ("CHANGEDETECTION_URL", "CHANGEDETECTION_API_KEY"),
                            "mysql": ("MONITORING_MYSQL_HOST", "MONITORING_MYSQL_USER", "MONITORING_MYSQL_PASSWORD",
                                      "MONITORING_MYSQL_DATABASE")}[kind]
                configured = all(os.environ.get(key, "").strip() for key in required)
                configured = configured and (kind == "mysql" or connect is not None)
                if kind == "ghost" and configured:
                    configured = verification.publication.configuration_error() is None
                if not configured:
                    return {"execution_state": "unknown", "coverage_reason": "verification_not_configured",
                            "task": operation, "vantage": vantage}
                call = getattr(verification, kind + "_probe")
                if kind == "source" and source_client is not None:
                    return call(connect=connect, client=source_client)
                return call() if kind == "mysql" else call(connect=connect)
        elif spec["kind"] in ("http", "postgres", "loop", "storage"):
            if spec["kind"] == "postgres" and not os.environ.get(spec.get("dsn_env", "")):
                call = lambda: {"execution_state": "unknown", "coverage_reason": "credentials_not_configured"}
            else:
                call = _configured_probe(spec)
            def probe(call=call, name=name, spec=spec, scope=scope):
                value = call()
                if isinstance(value, dict):
                    return dict(value, task=value.get("task", spec["operation"]), vantage=value.get("vantage", spec["vantage"]))
                # No SQLite access in probe threads.
                identity = str(uuid.uuid4())
                event = {"schema_version": 1, "event_id": identity, "occurred_at": _stamp(), "component": name,
                    "operation": spec.get("operation", "read_probe"), "operation_id": identity, "attempt_id": identity,
                    "kind": "outcome", "outcome": "success", "severity": "info", "code": "probe_unavailable",
                    "summary": "Monitoring check completed.", "scope": scope,
                    "instance_id": "monitor", "version": None, "references": {},
                    "retry": {"state": "none", "attempt": None, "next_at": None}, "detail": {}}
                return {"events": [event], "task": spec.get("operation", "read_probe"), "vantage": spec.get("vantage", "local")}
        else:
            raise ValueError("Unknown probe kind")
        probe.component, probe.task, probe.vantage, probe.scope = name, operation, vantage, scope
        probe.operation = "read_probe" if spec["kind"] in ("ghost", "source", "mysql") else operation
        probes[key] = probe
        probes.pop(name, None)
    return probes, log_paths


def _expected_tasks(spool, now):
    with spool:
        for component, task in EXPECTED_TASKS:
            key = _json([component, task, "local"])
            if not _get(spool, "health", key):
                _put(spool, "health", key, {"component": component, "task": task, "vantage": "local",
                     "status": "unknown", "execution_state": "unknown", "observation_source": "boundary",
                     "heartbeat_trusted": False, "coverage_reason": "heartbeat_not_observed"}, now)


def _probe_check(spool, name, probe, started_at, missed, blocked=False, delay=0):
    ok, value = True, None
    if callable(probe):
        try:
            if blocked:
                raise TimeoutError()
            value = yield probe
        except Exception:
            ok = False
    completed_at = _stamp()
    collect_once(spool, now=completed_at, probes={name: probe}, canonical_reader=None,
                 _ready={name: (ok, value)})
    with spool:
        state = _get(spool, "state", "probe:" + name, {})
        state.update(started_at=started_at, completed_at=completed_at,
                     start_delay_ms=max(0, delay * 1000),
                     late_starts=state.get("late_starts", 0) + int(delay > 0.1),
                     missed_deadlines=state.get("missed_deadlines", 0) + missed,
                     status="success" if ok else "failure")
        _put(spool, "state", "probe:" + name, state, completed_at)


def _canonical_check(spool, reader):
    now = _stamp()
    try:
        cursor = _cursor(spool, "canonical")
        result = yield lambda: reader(cursor=cursor, limit=100)
        collect_once(spool, now=_stamp(), probes={}, canonical_reader=lambda **_: result)
    except Exception:
        _collector_status(spool, "canonical_collection", now, [{"code": "collection_unavailable"}])


def _read_recovery(connect, incident, target):
    """Confirm the saved write identity with SELECTs and a Ghost GET only."""
    from . import digest, publication

    refs = target["references"]
    component, operation = incident["component"], incident["operation"]
    with connect() as conn, conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
        conn.execute("SET TRANSACTION READ ONLY")
        conn.execute("SET LOCAL statement_timeout='2s'")
        if component == "weekly":
            row = cur.execute("SELECT * FROM newsletter_digests WHERE id=%s", (refs.get("digest_id"),)).fetchone()
            if (not row or row["mutation_pending"] or row["pending_update"] is not None
                    or str(row["revision"]) != refs.get("revision") or row["status"] != "delivered"
                    or target["operation_id"] != f"weekly-{operation}:{row['id']}:{row['revision']}"):
                return None
        else:
            row = cur.execute("""SELECT p.story_id,p.integration_id,p.ghost_id,p.status,p.ghost_status,
                p.sent_revision,p.published_revision,p.mutation_pending,p.image_completed,p.image_url,
                s.job_id,j.image_policy,i.caption,i.credit,i.image_sha256,
                (SELECT id FROM newsletter_events WHERE job_id=s.job_id
                 AND event='publication_write_started' AND revision=p.sent_revision ORDER BY id DESC LIMIT 1) AS write_id
                FROM newsletter_publications p JOIN newsletter_stories s ON s.id=p.story_id
                JOIN newsletter_jobs j ON j.id=s.job_id
                LEFT JOIN newsletter_fast_track_images i ON i.job_id=j.id WHERE p.story_id=%s""",
                (refs.get("story_id"),)).fetchone()
            if not row or str(row["job_id"]) != refs.get("job_id") or row["status"] != "published":
                return None
            if component == "publication":
                if (row["mutation_pending"] or str(row["sent_revision"]) != refs.get("revision")
                        or row["published_revision"] != row["sent_revision"]
                        or target["operation_id"] != "publication-write:" + str(row["write_id"])):
                    return None
            elif (not row["image_completed"]
                  or (refs.get("image_sha256") is not None and row["image_sha256"] != refs["image_sha256"])
                  or target["operation_id"] != "image-write:" + str(row["ghost_id"]) + ":" + hashlib.sha256(
                      (row["image_url"] or "").encode()).hexdigest()):
                return None
    if not row["ghost_id"] or (refs.get("ghost_id") is not None and row["ghost_id"] != refs["ghost_id"]):
        return None
    with httpx.Client(timeout=4, follow_redirects=False) as client:
        post = publication.lookup(client, row)
    if not post:
        return None
    if component == "publication":
        verified = publication.acknowledged(post, row)
    elif component == "weekly":
        verified = (post.get("status") in ("draft", "scheduled", "published") and bool(row["managed_html"])
                    and digest.managed_section(post.get("html", "")) == row["managed_html"])
    else:
        uploaded = row["image_policy"] == "telegram-upload-v1"
        verified = (bool(row["image_url"]) and isinstance(post.get("title"), str)
                    and post.get("feature_image") == row["image_url"]
                    and post.get("feature_image_alt") == (post["title"] if uploaded else
                        publication.ILLUSTRATION_LABEL + ": " + post["title"])[:191]
                    and post.get("feature_image_caption") == (publication.source_image_caption(row) if uploaded
                        else publication.ILLUSTRATION_LABEL))
    if not verified:
        return None
    identity = str(uuid.uuid4())
    return validate_event({"schema_version": 1, "event_id": identity, "occurred_at": _stamp(),
        "component": component, "operation": operation, "operation_id": target["operation_id"],
        "attempt_id": identity, "kind": "outcome", "outcome": "success", "severity": "info",
        "code": "operation_reconciled", "summary": "Saved write identity verified by read-only follow-up.",
        "scope": {"kind": incident["scope_kind"], "id": incident["scope_id"]},
        "instance_id": "monitor-recovery", "version": None, "references": refs,
        "retry": {"state": "none", "attempt": None, "next_at": None}, "detail": {}})


def _recovery_check(spool, connect):
    # ponytail: one rotating incident/30s; batch if recovery inventory grows.
    rows = spool.execute("SELECT id,payload FROM projections WHERE kind='incidents' "
        "AND json_extract(payload,'$.lifecycle')='active' "
        "AND ((json_extract(payload,'$.component')='publication' AND json_extract(payload,'$.operation')='publication') "
        "OR (json_extract(payload,'$.component')='image' AND json_extract(payload,'$.operation')='association') "
        "OR (json_extract(payload,'$.component')='weekly' AND json_extract(payload,'$.operation') IN ('create','refresh'))) "
        "AND (json_type(payload,'$.recovery_operation') IS NOT NULL "
        "OR json_type(payload,'$.unresolved_operations') IS NOT NULL) "
        "ORDER BY id<=?,id LIMIT 1", (_cursor(spool, "recovery") or "",)).fetchall()
    for row in rows:
        incident = json.loads(row["payload"])
        target = incident.get("recovery_operation")
        for operation_id, writes in incident.get("unresolved_operations", {}).items():
            if writes:
                target = {"operation_id": operation_id, "references": next(iter(writes.values()))["references"]}
                break
        if not target:
            prior = spool.execute("SELECT e.envelope FROM events e JOIN incident_events m USING(event_id) "
                "WHERE m.incident_id=? AND e.envelope<>'' AND json_extract(e.envelope,'$.code')='operation_reconciled' "
                "AND json_extract(e.envelope,'$.outcome')='success' ORDER BY e.occurred_at DESC,e.event_id DESC LIMIT 1",
                (row["id"],)).fetchone()
            if prior:
                target = json.loads(prior[0])
        with spool:
            _set_cursor(spool, "recovery", row["id"])
        if target:
            event = yield lambda: _read_recovery(connect, incident, target)
            if event:
                with spool:
                    _accept(spool, event, _stamp(), fresh=True)
                collect_once(spool, now=_stamp(), probes={}, canonical_reader=None)


def _scheduler(spool, *, probes, canonical_reader, connect, send, stop=lambda: False):
    """Only this thread touches SQLite. Yielded network calls cannot stall probes."""
    pending, due = {}, {}

    def launch(key, work, timeout):
        try:
            call = next(work)
        except StopIteration as result:
            return result.value
        except Exception:
            _collector_status(spool, key.split(":", 1)[0], _stamp(), [{"code": "monitor_pass_failed"}])
            return
        thread, results = _start_probe(key, call)
        pending[key] = (work, thread, results, time.monotonic() + timeout)

    while not stop():
        tick = time.monotonic()
        for key, (work, thread, results, deadline) in list(pending.items()):
            if results.empty() and tick < deadline:
                continue
            del pending[key]
            try:
                if tick >= deadline:
                    work.throw(TimeoutError())
                else:
                    ok, value = results.get_nowait()
                    _running.pop(key, None)
                    if ok:
                        work.send(value)
                    else:
                        work.throw(OSError("Monitoring transport unavailable"))
            except StopIteration:
                pass
            except Exception:
                _collector_status(spool, key.split(":", 1)[0], _stamp(), [{"code": "monitor_pass_failed"}])

        # One authoritative monotonic next-start per component/task/vantage.
        for name, probe in probes.items():
            # Rotate watch evidence within its 65s TTL; slow/large inventories still expire.
            interval = 1 if getattr(probe, "task", None) == "watch_verification" else 30
            key = "probe:" + name
            started = time.monotonic()
            next_due = due.get(key, started)
            if started < next_due or key in pending:
                continue
            missed = max(0, int((started - next_due) // interval))
            if missed or started - next_due > 1:
                _collector_status(spool, "scheduler", _stamp(), [{"code": "probe_deadline_missed"}])
            due[key] = next_due + (missed + 1) * interval
            blocked = key in _running and _running[key][0].is_alive()
            launch(key, _probe_check(spool, name, probe, _stamp(), missed, blocked, started - next_due), 4.9)

        # All ready transitions (up to the 64-probe bound) get a barrier and
        # independent transport call in this tick, rather than one per 5 seconds.
        if tick >= due.get("sender", 0):
            for slot in range(64):
                key = "send:" + str(slot)
                if key not in pending and not (key in _running and _running[key][0].is_alive()):
                    result = launch(key, _send_alert(spool, now=_stamp(), send=send, clock=_stamp), 10)
                    if result and result.get("empty"):
                        break
            due["sender"] = tick + 5
        interval = 0.05 if (_get(spool, "state", "canonical_collection", {}).get("lag_seconds") or 0) > 65 else 5
        pair = ("canonical", "replay")
        # Store last starts so a lag change immediately adjusts both cadences.
        # Oldest due wins; a timed-out but live transport still owns the slot.
        if not any(key in pending or (key in _running and _running[key][0].is_alive()) for key in pair):
            key = min(pair, key=lambda name: due.get(name, -5))
            if tick >= due.get(key, -5) + interval:
                due[key] = tick
                work = (_canonical_check(spool, canonical_reader) if key == "canonical" else
                        _replay(spool, now=_stamp(), connect=connect, clock=_stamp))
                launch(key, work, 10)
        for key, interval, work in (
            ("recovery", 30, lambda: _recovery_check(spool, connect)),
        ):
            if tick >= due.get(key, 0) and key not in pending and not (key in _running and _running[key][0].is_alive()):
                due[key] = tick + interval
                launch(key, work(), 10)
        if tick >= due.get("cleanup", 0):
            due["cleanup"] = tick + 60
            cleanup_once(spool, now=_stamp(), connect=connect)
        if tick >= due.get("heartbeat", 0):
            try:
                collected = collect_once(spool, now=_stamp(), probes={}, canonical_reader=None)
                _collector_status(spool, "collection", _stamp(), collected["errors"])
                with spool:
                    state = _get(spool, "state", "monitor")
                    configured = {getattr(p, "component", n) if not isinstance(p, dict) else p.get("component", n)
                                  for n, p in probes.items() if p}
                    state["missing_components"] = [n for n in REQUIRED if n not in configured]
                    state["missing_tasks"] = []
                    for identity in EXPECTED_TASKS:
                        health = _get(spool, "health", _json([*identity, "local"]), {})
                        if not health.get("heartbeat_at") or not health.get("heartbeat_trusted"):
                            state["missing_tasks"].append(list(identity))
                    state["stale_tasks"] = [list(identity) for identity in EXPECTED_TASKS
                        if _get(spool, "health", _json([*identity, "local"]), {}).get("status") == "stale"]
                    _put(spool, "state", "monitor", state, _stamp())
            except (sqlite3.Error, OSError):
                _collector_status(spool, "collection", _stamp(), [{"code": "collection_unavailable"}])
            due["heartbeat"] = tick + 5
        time.sleep(0.05)


def main() -> None:
    path = os.environ.get("MONITORING_SPOOL_PATH", "/var/lib/epinews-monitor/monitor.sqlite3")
    spool = open_spool(path)
    def connect():
        return psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=3, options="-c statement_timeout=2000 -c lock_timeout=1000")
    def canonical_reader(*, cursor, limit):
        with connect() as conn, conn.transaction():
            return read_inputs(conn, cursor=cursor, limit=limit)
    def send(text, alert_id):
        token, chat = os.environ.get("MONITORING_TELEGRAM_BOT_TOKEN"), os.environ.get("MONITORING_TELEGRAM_CHAT_ID")
        if not token or not chat:
            return {"outcome": "failed", "code": "not_configured"}
        with httpx.Client(timeout=10) as client:
            response = client.post(f"https://api.telegram.org/bot{token}/sendMessage", json={"chat_id": chat, "text": text})
            data = response.json()
            if data.get("ok") is True:
                return {"outcome": "sent", "code": "sent", "message_id": data["result"]["message_id"]}
            if data.get("ok") is False and response.status_code in (400, 401, 403, 429):
                return {"outcome": "failed", "code": "rejected", "retry_after_seconds": data.get("parameters", {}).get("retry_after", 30)}
            return {"outcome": "uncertain"}
    with httpx.Client(timeout=2, follow_redirects=False, trust_env=False) as source_client:
        probes, log_paths = _configured_probes(json.loads(os.environ.get("MONITORING_PROBES", "[]")), path,
            connect=connect if os.environ.get("DATABASE_URL") else None, source_client=source_client)
        _expected_tasks(spool, _stamp())
        with spool:
            _set_cursor(spool, "input_logs", log_paths)
        _scheduler(spool, probes=probes, canonical_reader=canonical_reader, connect=connect, send=send)


if __name__ == "__main__":
    main()
