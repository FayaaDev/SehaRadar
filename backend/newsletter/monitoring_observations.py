"""Small best-effort boundary adapter; never changes workflow transactions or retries."""

import os
import time
from datetime import datetime, timezone
from threading import Event, current_thread
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

from .monitoring_events import record_event, validate_event


INSTANCE_ID = str(uuid4())
WORKER_THREADS = {}


def observe(component, operation, outcome, *, scope=None, references=None, conn=None,
            attempt_id=None, operation_id=None, code=None, kind="outcome", progress=False, detail=None):
    """Call with fixed categories and identity-only references, never exception text.

    A supplied connection retains its transaction ownership. The outer transaction
    below also keeps record_event from leaving an idle autocommit connection in BEGIN.
    Success staged in an outer business transaction disappears on business rollback.
    """
    try:
        identity = str(uuid4())
        now = datetime.now(timezone.utc).isoformat()
        detail = dict(detail or {})
        if operation == "loop" and code in ("loop_pass_completed", "loop_failed"):
            watched = WORKER_THREADS.get(current_thread())
            if watched and watched["active"] and watched["active"][0] == component:
                watched["active"] = None
            detail = {**queue_sample(component), **detail, "last_pass_at": now}
            if code == "loop_pass_completed":
                detail["last_success_at"] = now
        if progress and outcome == "success":
            detail["last_progress_at"] = now
        scope = scope or {"kind": "task", "id": component}
        event = {"schema_version": 1, "event_id": identity, "occurred_at": now,
                 "component": component, "operation": operation,
                  "operation_id": str(operation_id) if operation_id is not None else component + ":" + operation + ":" + scope["id"],
                 "attempt_id": str(attempt_id) if attempt_id is not None else identity,
                 "kind": kind, "outcome": outcome,
                 "severity": "error" if outcome == "failure" else
                             "warning" if outcome in ("attention", "uncertain") else "info",
                 "code": code or operation,
                 "summary": (code or operation).replace("_", " ").capitalize(),
                 "scope": scope, "instance_id": INSTANCE_ID, "version": None,
                 "references": {key: str(value) if key != "evidence" else value
                                for key, value in (references or {}).items() if value is not None},
                 "retry": {"state": "unknown", "attempt": None, "next_at": None},
                  "detail": detail}
        event = validate_event(event)
        if conn is None:
            return record_event(event)
        with conn.transaction():
            return record_event(event, conn=conn)
    except Exception:
        return "dropped"


def heartbeat(task, *, operation_id=None, detail=None):
    try:
        watched = WORKER_THREADS.get(current_thread())
        if watched and task in watched["tasks"]:
            watched["active"] = (task, operation_id, datetime.now(timezone.utc).isoformat(), time.monotonic())
        return observe(task, "loop", None, kind="heartbeat", code="loop_entered",
                       operation_id=operation_id,
                       detail={**queue_sample(task), **(detail or {}),
                               "heartbeat_at": datetime.now(timezone.utc).isoformat()})
    except Exception:
        return "dropped"


def register_worker_thread(thread, tasks):
    """Register before starting business work; each thread has at most one active task."""
    WORKER_THREADS[thread] = {"tasks": tuple(tasks), "active": None}


def supervise_once(thread, *, clock=time.monotonic):
    """Liveness only. No pass, success, useful progress or reconciliation claims."""
    watched = WORKER_THREADS[thread]
    for task in watched["tasks"]:
        try:
            try:
                detail = {key: value for key, value in queue_sample(task).items()
                          if key in ("execution_state", "eligible_count", "next_due_at", "lease_expires_at")}
            except Exception:
                detail = {"execution_state": "unknown"}
            active = watched["active"]  # Atomic tuple snapshot, never held across I/O.
            alive = thread.is_alive()
            detail["thread_state"] = "alive" if alive else "dead"
            code = "loop_supervised"
            if alive:
                detail["heartbeat_at"] = datetime.now(timezone.utc).isoformat()
            else:
                detail["execution_state"] = "failed"
                code = "loop_thread_dead"
            if active:
                detail.update(active_task=active[0], execution_started_at=active[2])
                if alive and detail.get("execution_state") not in ("disabled", "not_applicable"):
                    if active[0] != task:
                        detail["execution_state"] = "waiting"
                    elif detail.get("execution_state") != "unknown":
                        detail["execution_state"] = "running"
                    if active[0] == task and clock() - active[3] > 65 and not detail.get("lease_expires_at"):
                        detail["execution_state"] = "unknown"
                        code = "execution_deadline_unknown"
            observe(task, "loop", None, kind="heartbeat", code=code,
                    operation_id=active[1] if active and active[0] == task else None, detail=detail)
        except Exception:
            # Observability failure must not kill another task's supervision.
            continue


def supervise_worker_thread(thread, stop=None, *, interval=30, clock=time.monotonic):
    """One observer per actual thread bounds unrelated sampling/sink delays."""
    stop = stop if stop is not None else Event()
    next_at = clock()
    while not stop.is_set():
        supervise_once(thread, clock=clock)
        next_at += interval
        delay = next_at - clock()
        if delay <= 0:
            next_at = clock() + interval
            delay = interval
        if stop.wait(delay):
            break


def queue_sample(task):
    """Read-only claim/scan candidates, not proof of downstream editorial eligibility.

    Never invent a deadline for an unrecorded first run or a scan without a lease.
    Never infer completed_deadline from an empty queue: another consumer, a hold,
    deletion or failure can also remove a candidate. Actual completion owns that field.
    """
    try:
        from .db import MAX_GENERATION_ATTEMPTS
        from . import source_assessment, publication, buffer_x
        from .services import discovery_interval_hours, llm_configured

        params = ()
        if task == "legacy_assessment":
            return {"execution_state": "disabled"}
        if task == "source_assessment" and not source_assessment.enabled():
            return {"execution_state": "disabled"}
        if task in ("publication", "image", "weekly") and not publication.enabled():
            return {"execution_state": "disabled"}
        if task == "buffer" and not buffer_x.enabled():
            return {"execution_state": "disabled"}
        if task == "buffer":
            buffer_x.configuration()
        if ((task in ("generation", "fast_track", "memory") and not llm_configured())
                or (task in ("publication", "image", "weekly") and publication.configuration_error())
                or (task == "source_assessment" and source_assessment.configured_model() is None)):
            return {"execution_state": "unknown"}
        if task in ("generation", "fast_track"):
            query = """SELECT j.available_at AS due, j.lease_until AS lease,
                j.status='processing' AS active FROM newsletter_jobs j
                LEFT JOIN newsletter_sources s ON s.id=j.source_id
                WHERE j.status IN ('pending','failed','processing') AND (j.status='processing' OR j.attempts<%s)
                AND ((%s AND j.source_id IS NULL AND EXISTS (SELECT 1 FROM newsletter_fast_track f
                    WHERE f.job_id=j.id AND f.policy='telegram-source-v1'))
                    OR (NOT %s AND s.enabled AND s.present AND (NOT s.article_mode OR j.article_url IS NOT NULL)))
                AND (j.acquisition_policy IS DISTINCT FROM 'telegram-acquisition-v1'
                    OR j.article_captured_at IS NOT NULL OR j.acquisition_cycle_attempts<3 OR j.status='processing')
                AND (%s OR j.assessment_policy='source-editorial-v1' OR NOT EXISTS (
                    SELECT 1 FROM newsletter_state WHERE id=1 AND source_assessment_activated_at IS NOT NULL))"""
            params = (MAX_GENERATION_ATTEMPTS, task == "fast_track", task == "fast_track", task == "fast_track")
        elif task == "source_assessment":
            query = """SELECT a.available_at AS due,a.lease_until AS lease,a.status='processing' AS active
                FROM newsletter_source_assessments a JOIN newsletter_jobs j ON j.id=a.job_id
                JOIN newsletter_sources s ON s.id=j.source_id
                WHERE j.assessment_policy='source-editorial-v1' AND j.status<>'retired' AND s.enabled AND s.present
                AND a.id=(SELECT max(id) FROM newsletter_source_assessments WHERE job_id=j.id)
                AND a.status IN ('pending','failed','inconclusive','processing') AND a.inconclusive_attempts<2
                AND a.model=%s AND NOT EXISTS (SELECT 1 FROM newsletter_stories st
                    JOIN newsletter_publications p ON p.story_id=st.id WHERE st.job_id=j.id
                    AND (p.delivered_at IS NOT NULL OR p.ghost_id IS NOT NULL OR p.published_revision>0 OR p.mutation_pending))"""
            params = (source_assessment.configured_model(),)
        elif task == "publication":
            query = """SELECT p.available_at AS due,p.lease_until AS lease,p.status='processing' AS active
                FROM newsletter_publications p WHERE p.status IN ('pending','failed','processing')
                AND NOT EXISTS (SELECT 1 FROM newsletter_draft_actions a
                    WHERE a.ghost_post_id=p.ghost_id AND a.action='delete')"""
        elif task == "image":
            query = """SELECT NULL::timestamptz AS due,NULL::timestamptz AS lease,false AS active
                FROM newsletter_publications p JOIN newsletter_stories s ON s.id=p.story_id
                JOIN newsletter_jobs j ON j.id=s.job_id
                WHERE j.image_policy IN ('source-first-v1','telegram-upload-v1') AND p.delivered_at IS NOT NULL
                AND p.status='published' AND NOT p.image_completed AND NOT EXISTS (
                    SELECT 1 FROM newsletter_draft_actions a WHERE a.ghost_post_id=p.ghost_id AND a.action='delete')"""
        elif task == "buffer":
            query = """SELECT b.available_at AS due,b.lease_until AS lease,b.status='processing' AS active
                FROM newsletter_buffer_x_outbox b JOIN newsletter_publications p ON p.story_id=b.story_id
                WHERE (b.status IN ('waiting','failed','submitted','processing') OR (b.status='held' AND b.buffer_post_id IS NOT NULL))
                AND (b.buffer_post_id IS NOT NULL OR b.mutation_pending OR p.ghost_id IS NOT NULL
                    OR p.delivered_at IS NOT NULL OR p.published_revision>0)"""
        elif task == "memory":
            query = """SELECT available_at AS due,NULL::timestamptz AS lease,false AS active
                FROM newsletter_editorial_memory_runs WHERE status='pending'"""
        elif task == "weekly":
            # Only persisted refresh candidates. First creation has no recorded due time.
            query = """SELECT updated_at+interval '1 hour' AS due,NULL::timestamptz AS lease,false AS active
                FROM newsletter_digests WHERE managed_html IS NOT NULL AND ghost_id IS NOT NULL
                AND (first_published_at IS NULL OR mutation_pending)"""
        elif task == "synchronization":
            query = """SELECT discovery_checked_at + (%s * interval '1 hour') AS due,
                NULL::timestamptz AS lease,false AS active FROM newsletter_sources
                WHERE enabled AND present AND article_mode AND NOT discovery_failed
                UNION ALL SELECT discovery_checked_at + (LEAST(%s,1) * interval '1 hour'),
                NULL::timestamptz,false FROM newsletter_sources
                WHERE enabled AND present AND article_mode AND discovery_failed"""
            params = (discovery_interval_hours(), discovery_interval_hours())
        else:
            return {}
        with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True, row_factory=dict_row,
                             connect_timeout=2) as db, db.transaction():
            db.execute("SET TRANSACTION READ ONLY")
            db.execute("SET LOCAL statement_timeout='2s'")
            row = db.execute("""WITH candidates AS (""" + query + """) SELECT
                count(*) FILTER (WHERE active OR due IS NULL OR due<=clock_timestamp()) AS eligible_count,
                min(due) FILTER (WHERE NOT active) AS next_due_at,
                min(lease) FILTER (WHERE active) AS lease_expires_at,
                count(*) AS candidate_count, bool_or(active) AS active FROM candidates""", params).fetchone()
        detail = {key: row[key].isoformat() for key in ("next_due_at", "lease_expires_at") if row[key] is not None}
        state = "idle"
        if row["active"]:
            state = "running"
        elif row["eligible_count"]:
            state = "enabled"
        elif row["candidate_count"]:
            state = "not_due"
        detail.update(eligible_count=row["eligible_count"], execution_state=state)
        return detail
    except Exception:
        return {"execution_state": "unknown"}
