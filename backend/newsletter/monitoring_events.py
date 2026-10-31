"""Bounded operational envelopes; canonical evidence remains in its owning tables."""

import json
import logging
import math
import os
import re
from contextlib import contextmanager
from datetime import datetime, timezone
from urllib.parse import quote

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.pq import TransactionStatus
from psycopg.types.json import Jsonb

from .db import EVENTS


FIELDS = frozenset("schema_version event_id occurred_at component operation operation_id attempt_id kind outcome severity code summary scope instance_id version references retry detail".split())
REFERENCES = frozenset("source_id watch_id job_id story_id revision assessment_id digest_id week ghost_id submission_id image_receipt_id image_sha256 bot_id chat_id message_id request_id buffer_id evidence".split())
EVIDENCE_KEYS = {
    "newsletter_events": {"id"},
    "newsletter_source_assessment_attempts": {"assessment_id", "attempt"},
    **{name: {"id"} for name in (
        "newsletter_sources", "newsletter_jobs", "newsletter_stories", "newsletter_captures",
        "newsletter_source_assessments", "newsletter_feedback_events", "newsletter_editorial_memory_runs",
        "newsletter_editorial_memory_versions", "newsletter_fast_track",
        "newsletter_digests")},
    "newsletter_publications": {"story_id"},
    "newsletter_draft_actions": {"ghost_post_id"},
    "newsletter_fast_track_images": {"job_id"},
    "newsletter_acquisition_recoveries": {"request_id"},
    "newsletter_telegram_announcements": {"ghost_post_id"},
    "newsletter_buffer_x_outbox": {"story_id"},
}
CANONICAL_TABLES = ("newsletter_source_assessment_attempts", "newsletter_events")
TIMES = frozenset("due_at lease_expires_at last_progress_at gap_start gap_end heartbeat_at last_pass_at last_success_at next_due_at completed_deadline execution_started_at".split())
COUNTS = frozenset("dropped_events missed_observations eligible_count".split())
LOOP_STATES = frozenset("running enabled failed disabled paused idle not_due not_applicable unknown waiting".split())
WORKER_TASKS = frozenset("synchronization generation memory weekly publication image source_assessment fast_track buffer".split())
DETAIL_FIELDS = TIMES | COUNTS | {"http_status", "exception_type", "duration_ms", "frames", "execution_state", "thread_state", "active_task"}
TOKEN = re.compile(r"[A-Za-z0-9_:.%-]+\Z")
STAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)\Z")
LOGGER = logging.getLogger(__name__)


def connect():
    return psycopg.connect(os.environ["DATABASE_URL"], autocommit=True,
        row_factory=dict_row, connect_timeout=2,
        options="-c statement_timeout=500 -c lock_timeout=100")


@contextmanager
def _bounded(conn):
    """Savepoint rollback restores settings on failure without rolling back business SQL."""
    with conn.transaction():
        with conn.cursor(row_factory=dict_row) as cur:
            previous = cur.execute("SELECT current_setting('statement_timeout') AS statement_timeout, "
                                   "current_setting('lock_timeout') AS lock_timeout").fetchone()
            cur.execute("SET LOCAL statement_timeout='500ms'")
            cur.execute("SET LOCAL lock_timeout='100ms'")
            yield
            cur.execute("SELECT set_config('statement_timeout',%s,true), set_config('lock_timeout',%s,true)",
                        (previous["statement_timeout"], previous["lock_timeout"]))


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _shape(value, fields, *, exact=True):
    if not isinstance(value, dict) or (set(value) != fields if exact else not set(value) <= fields):
        raise ValueError("Invalid monitoring fields")


def _token(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 200 or not TOKEN.fullmatch(value):
        raise ValueError("Invalid monitoring identity")
    # Credentials accidentally passed as identities must not reach logs or storage.
    if any(secret.strip() and secret.strip() in value for key, secret in os.environ.items()
           if any(word in key.upper() for word in ("TOKEN", "PASSWORD", "SECRET", "API_KEY"))):
        raise ValueError("Sensitive monitoring identity")
    return value


def _timestamp(value):
    if not isinstance(value, str) or not STAMP.fullmatch(value):
        raise ValueError("Invalid monitoring timestamp")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except (ValueError, OverflowError):
        raise ValueError("Invalid monitoring timestamp") from None


def _integer(value, minimum=0, maximum=2**63 - 1):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError("Invalid monitoring number")
    return value


def validate_event(event: dict) -> dict:
    """Reject unknown/raw metadata; redact credential/URL patterns in safe summaries."""
    _shape(event, FIELDS)
    if type(event["schema_version"]) is not int or event["schema_version"] != 1:
        raise ValueError("Invalid monitoring version")
    result = dict(event)
    for key in ("event_id", "component", "operation", "operation_id", "attempt_id", "code", "instance_id"):
        result[key] = _token(event[key])
    result["version"] = None if event["version"] is None else _token(event["version"])
    for key, choices in (("kind", ("attempt", "outcome", "heartbeat", "gap")),
                         ("outcome", (None, "success", "failure", "expected", "attention", "uncertain")),
                         ("severity", ("info", "warning", "error"))):
        if event[key] not in choices:
            raise ValueError("Invalid monitoring category")
    result["occurred_at"] = _timestamp(event["occurred_at"])
    summary = event["summary"]
    if not isinstance(summary, str) or not 1 <= len(summary) <= 512 or any(ord(c) < 32 or ord(c) > 126 for c in summary):
        raise ValueError("Invalid monitoring summary")
    for key, secret in os.environ.items():
        if secret.strip() and any(word in key.upper() for word in ("TOKEN", "PASSWORD", "SECRET", "API_KEY")):
            summary = summary.replace(secret.strip(), "[redacted]")
    summary = re.sub(r"(?i)\b(?:https?://|www\.)\S+|\b(?:bearer|basic)\s+\S+|\b(?:token|password|secret|api[_-]?key|authorization)\s*[:=]\s*\S+", "[redacted]", summary)
    result["summary"] = summary[:512]
    _shape(event["scope"], {"kind", "id"})
    if event["scope"]["kind"] not in ("dependency", "source", "job", "task", "request", "global"):
        raise ValueError("Invalid monitoring scope")
    result["scope"] = {"kind": event["scope"]["kind"], "id": _token(event["scope"]["id"])}
    _shape(event["references"], REFERENCES, exact=False)
    refs = {}
    for key, value in event["references"].items():
        if key == "evidence" and value is not None:
            _shape(value, {"table", "key"})
            table = value["table"]
            if not isinstance(table, str) or table not in EVIDENCE_KEYS:
                raise ValueError("Invalid evidence table")
            _shape(value["key"], EVIDENCE_KEYS[table])
            refs[key] = {"table": table, "key": {k: _token(v) for k, v in value["key"].items()}}
        else:
            refs[key] = None if value is None else _token(value)
    result["references"] = refs
    _shape(event["retry"], {"state", "attempt", "next_at"})
    retry = dict(event["retry"])
    if retry["state"] not in ("none", "scheduled", "running", "exhausted", "held", "unknown"):
        raise ValueError("Invalid retry state")
    if retry["attempt"] is not None:
        _integer(retry["attempt"])
    if retry["next_at"] is not None:
        retry["next_at"] = _timestamp(retry["next_at"])
    result["retry"] = retry
    _shape(event["detail"], DETAIL_FIELDS, exact=False)
    detail = {}
    for key, value in event["detail"].items():
        if key in TIMES:
            detail[key] = _timestamp(value)
        elif key in COUNTS:
            detail[key] = _integer(value)
        elif key == "execution_state":
            if not isinstance(value, str) or value not in LOOP_STATES:
                raise ValueError("Invalid loop state")
            detail[key] = value
        elif key in ("thread_state", "active_task"):
            choices = ("alive", "dead") if key == "thread_state" else WORKER_TASKS
            if not isinstance(value, str) or value not in choices:
                raise ValueError("Invalid worker thread state")
            detail[key] = value
        elif key == "http_status":
            detail[key] = _integer(value, 100, 599)
        elif key == "duration_ms":
            if type(value) not in (int, float) or not 0 <= value <= 2**53 or not math.isfinite(value):
                raise ValueError("Invalid duration")
            detail[key] = value
        elif key == "exception_type":
            detail[key] = _token(value)
        else:
            if not isinstance(value, list) or len(value) > 20:
                raise ValueError("Invalid frames")
            frames = []
            for frame in value:
                _shape(frame, {"module", "function", "line"})
                frames.append({"module": _token(frame["module"]), "function": _token(frame["function"]),
                               "line": _integer(frame["line"], 1, 10000000)})
            detail[key] = frames
    result["detail"] = detail
    if len(_json(detail).encode()) > 8192 or len(_json(result).encode()) > 16384:
        raise ValueError("Monitoring envelope too large")
    return result


def initialize_schema(conn):
    """Add only monitoring-owned storage; caller owns any outer transaction."""
    with _bounded(conn):
        conn.execute("SELECT pg_advisory_xact_lock(710340)")
        conn.execute("""CREATE TABLE IF NOT EXISTS newsletter_monitoring_events (
            event_id text PRIMARY KEY,
            occurred_at timestamptz NOT NULL,
            ingested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            envelope jsonb NOT NULL CHECK (jsonb_typeof(envelope)='object')
        );
        CREATE INDEX IF NOT EXISTS newsletter_monitoring_events_time
            ON newsletter_monitoring_events(occurred_at,event_id);
        -- Existing large databases must first run deployment/monitoring_events_ingested_index.sql.
        CREATE INDEX IF NOT EXISTS newsletter_monitoring_events_ingested
            ON newsletter_monitoring_events(ingested_at,event_id);
        CREATE TABLE IF NOT EXISTS newsletter_monitoring_watermarks (
            table_name text PRIMARY KEY,
            activated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            position jsonb NOT NULL
        )""")


def _insert(conn, event):
    row = conn.execute("""INSERT INTO newsletter_monitoring_events(event_id,occurred_at,envelope)
        VALUES (%s,%s,%s) ON CONFLICT(event_id) DO NOTHING RETURNING event_id""",
        (event["event_id"], event["occurred_at"], Jsonb(event))).fetchone()
    if row:
        return "persisted"
    with conn.cursor(row_factory=dict_row) as cur:
        row = cur.execute("SELECT envelope FROM newsletter_monitoring_events WHERE event_id=%s",
                          (event["event_id"],)).fetchone()
    if row is None or row["envelope"] != event:
        # Independent diagnostic survives batch rollback; never log either conflicting payload.
        LOGGER.error('{"monitoring_collection_error":"event_id_conflict"}')
        raise ValueError("Monitoring event ID conflict")
    return "duplicate"


def ingest_events(conn, events: list[dict]) -> list[str]:
    """Stage the whole batch; even an idle autocommit connection requires caller commit."""
    if not isinstance(events, list) or len(events) > 100:
        raise ValueError("Invalid monitoring batch")
    normalized = [validate_event(event) for event in events]
    if conn.info.transaction_status == TransactionStatus.IDLE:
        conn.execute("BEGIN")
    with _bounded(conn):
        for event in normalized:
            _insert(conn, event)
    return [event["event_id"] for event in normalized]


def record_event(event: dict, *, conn=None) -> str:
    try:
        event = validate_event(event)
    except Exception:
        return "dropped"
    try:
        if conn is not None:
            if conn.info.transaction_status == TransactionStatus.IDLE:
                conn.execute("BEGIN")
            with _bounded(conn):
                return _insert(conn, event)
        with connect() as db, _bounded(db):
            return _insert(db, event)
    except Exception:
        # A caller may still roll back its business transaction. Never leak a success claim.
        if conn is not None and event["outcome"] == "success":
            return "dropped"
        try:
            LOGGER.warning(_json({"monitoring_event": event}))
            return "logged"
        except Exception:
            return "dropped"


def _canonical_event(table, row):
    assessment = table == CANONICAL_TABLES[0]
    key = ({"assessment_id": str(row["assessment_id"]), "attempt": str(row["attempt"])}
           if assessment else {"id": str(row["id"])})
    transition = row["outcome"] if assessment else row["event"]
    event_id = "canonical:" + table + ":" + quote(_json(key), safe="") + ":" + transition
    component = "source_assessment" if assessment else transition.split("_", 1)[0]
    code = transition
    scope = {"kind": "job", "id": str(row["job_id"])}
    if transition == "llm_started":
        component = "generation"
    outcome = None
    if assessment:
        outcome = {"eligible": "success", "excluded": "expected", "withheld": "expected",
                   "inconclusive": "attention", "failed": "failure"}[transition]
        if row.get("reason_code") == "superseded":
            outcome = "expected"
        # The writer uses a fixed TypeSafe endpoint and a frozen pinned model.
        # Local preflight/lease failures are not network attempts.
        provider_result = (transition != "failed" or row.get("reason_code") in
            ("timeout", "connection_failure", "http_rejection", "invalid_structured_output", "missing_confidence"))
        if provider_result and row.get("reason_code") != "superseded":
            model = row.get("model")
            if isinstance(model, str) and re.fullmatch(r"jev-\d+\.\d+\.\d+", model):
                scope = {"kind": "dependency", "id": "typesafe:" + model}
    elif transition in ("generation_failed", "acquisition_failed", "publication_failed"):
        outcome = "failure"
    elif transition in ("generation_completed", "capture_saved", "publication_published"):
        outcome = "success"
    elif transition.endswith(("_retired", "_blocked")):
        outcome = "attention"
    # Recovered means lease/retry recovery in the canonical writers, NOT successful work.
    elif transition.endswith(("_skipped", "_recovered", "_requested", "_queued")):
        outcome = "expected"
    if not assessment and transition == "publication_blocked":
        # Only immutable event detail is evidence; today's outbox is not history.
        detail = row.get("detail")
        if detail == "ghost_revision_unconfirmed":
            outcome = "uncertain"
        elif detail == "source_freshness":
            outcome = "expected"
        if detail in ("ghost_revision_unconfirmed", "source_freshness", "assessment_inconclusive", "jev_non_draftable"):
            code = detail
    refs = {"evidence": {"table": table, "key": key}, "job_id": str(row["job_id"])}
    if assessment:
        refs["assessment_id"] = str(row["assessment_id"])
    elif row["revision"] is not None:
        refs["revision"] = str(row["revision"])
    operation_id = component + ":" + (str(row["assessment_id"]) if assessment else str(row["job_id"]))
    if not assessment and component == "publication":
        operation_id += ":" + str(row["revision"] or 0)
    attempt_id = operation_id + ":" + (str(row["attempt"]) if row["attempt"] is not None else "event:" + str(row["id"]))
    if not assessment and transition == "publication_blocked" and row.get("detail") == "ghost_revision_unconfirmed" and row.get("write_id") is not None:
        operation_id = "publication-write:" + str(row["write_id"])
        attempt_id = row.get("write_attempt_id") or operation_id
        code = "ghost_write_unconfirmed"
    return validate_event({"schema_version": 1, "event_id": event_id,
        "occurred_at": row["completed_at" if assessment else "created_at"].isoformat(),
        "component": component, "operation": "assess" if assessment else component,
        "operation_id": operation_id, "attempt_id": attempt_id,
        "kind": "attempt" if transition.endswith("_started") else "outcome", "outcome": outcome,
        "severity": "error" if outcome in ("failure", "uncertain") else "warning" if outcome == "attention" else "info",
        "code": code, "summary": code.replace("_", " ").capitalize(),
        "scope": scope, "instance_id": "canonical",
        "version": None, "references": refs,
        "retry": {"state": "unknown", "attempt": row["attempt"], "next_at": None}, "detail": {}})


def read_canonical(conn, *, cursor: dict | None, limit: int) -> dict:
    """Persist activation on first read; caller commits it with its consumed cursor.

    Short SHARE locks prevent an earlier uncommitted insert being skipped by a
    watermark. Call in a short dedicated transaction, not a workflow transaction.
    """
    _integer(limit, 1, 100)
    if cursor is not None and not isinstance(cursor, dict):
        raise ValueError("Invalid canonical cursor")
    positions = {} if cursor is None else dict(cursor)
    _shape(positions, set(CANONICAL_TABLES), exact=False)
    for table, position in positions.items():
        if table == "newsletter_events":
            _integer(position)
        else:
            if not isinstance(position, list) or len(position) != 3:
                raise ValueError("Invalid canonical cursor")
            _timestamp(position[0])
            _integer(position[1])
            _integer(position[2])
    events, gaps, missing, activated = [], [], [], []
    if conn.info.transaction_status == TransactionStatus.IDLE:
        conn.execute("BEGIN")
    with _bounded(conn), conn.cursor(row_factory=dict_row) as cur:
        for table in CANONICAL_TABLES:
            try:
                with conn.transaction():
                    cur.execute(sql.SQL("LOCK TABLE {} IN SHARE MODE").format(sql.Identifier(table)))
                    cur.execute("SELECT pg_advisory_xact_lock(710341)")
                    assessment = table == CANONICAL_TABLES[0]
                    if assessment:
                        rows = cur.execute("""SELECT completed_at,assessment_id,attempt FROM
                            newsletter_source_assessment_attempts ORDER BY completed_at DESC,assessment_id DESC,attempt DESC LIMIT 1""").fetchone()
                        high = [rows["completed_at"].isoformat(), rows["assessment_id"], rows["attempt"]] if rows else ["0001-01-01T00:00:00Z", 0, 0]
                    else:
                        high = cur.execute("SELECT COALESCE(max(id),0) AS id FROM newsletter_events").fetchone()["id"]
                    cur.execute("""INSERT INTO newsletter_monitoring_watermarks(table_name,position)
                        VALUES (%s,%s) ON CONFLICT DO NOTHING""", (table, Jsonb(high)))
                    watermark = cur.execute("SELECT * FROM newsletter_monitoring_watermarks WHERE table_name=%s", (table,)).fetchone()
                    activated.append(watermark["activated_at"].isoformat())
                    position = positions.get(table, watermark["position"])
                    if assessment:
                        position = max(position, watermark["position"], key=lambda p: (datetime.fromisoformat(p[0].replace("Z", "+00:00")), p[1], p[2]))
                        rows = cur.execute("""SELECT h.assessment_id,h.attempt,h.completed_at,h.outcome,h.reason_code,a.job_id,a.model
                            FROM newsletter_source_assessment_attempts h JOIN newsletter_source_assessments a ON a.id=h.assessment_id
                            WHERE (h.completed_at,h.assessment_id,h.attempt)>(%s,%s,%s)
                            ORDER BY h.completed_at,h.assessment_id,h.attempt LIMIT %s""", (*position, limit - len(events))).fetchall()
                    else:
                        position = max(position, watermark["position"])
                        rows = cur.execute("""SELECT id,job_id,created_at,event,attempt,revision,detail FROM newsletter_events
                            WHERE id>%s ORDER BY id LIMIT %s""", (position, limit - len(events))).fetchall()
                    for row in rows:
                        position = [row["completed_at"].isoformat(), row["assessment_id"], row["attempt"]] if assessment else row["id"]
                        if not assessment and row["event"] not in EVENTS:
                            gaps.append({"component": table, "code": "unsupported_transition"})
                            continue
                        if not assessment and row["event"] == "publication_blocked" and row["detail"] == "ghost_revision_unconfirmed":
                            # Match the writer's barrier lookup as of this immutable event,
                            # never a later same-revision write or today's publication row.
                            write = cur.execute("""SELECT w.id, (
                                SELECT envelope->>'attempt_id' FROM newsletter_monitoring_events
                                WHERE envelope->>'component'='publication'
                                AND envelope->>'operation'='publication'
                                AND envelope->>'operation_id'='publication-write:' || w.id::text
                                AND envelope->>'outcome'='uncertain'
                                AND envelope->>'code'='ghost_write_unconfirmed'
                                AND envelope->'scope'=jsonb_build_object('kind','job','id',w.job_id::text)
                                AND envelope->'references'->>'job_id'=w.job_id::text
                                AND envelope->'references'->>'revision'=w.revision::text
                                AND envelope->'references'->'evidence'=jsonb_build_object(
                                    'table','newsletter_events','key',jsonb_build_object('id',w.id::text))
                                AND occurred_at<=%s ORDER BY occurred_at,event_id LIMIT 1
                            ) AS attempt_id FROM newsletter_events w WHERE w.job_id=%s
                            AND w.event='publication_write_started' AND w.revision=%s AND w.id<%s
                            ORDER BY w.id DESC LIMIT 1""",
                                (row["created_at"], row["job_id"], row["revision"], row["id"])).fetchone()
                            if write:
                                row.update(write_id=write["id"], write_attempt_id=write["attempt_id"])
                        events.append(_canonical_event(table, row))
                    positions[table] = position
            except Exception:
                missing.append(table)
                gaps.append({"component": table, "code": "canonical_read_unavailable"})
    return {"events": events, "next_cursor": positions, "coverage": {
        "activated_at": min(activated) if activated else None, "host_loss": "unavailable",
        "missing_components": missing, "gaps": gaps,
        "canonical_tables": list(CANONICAL_TABLES), "complete_history": False}}
