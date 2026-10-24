"""Background read probes; importing this module starts nothing.

Monitor integration: register independent callables ghost_probe(connect=...),
source_probe(connect=...), mysql_probe(). Each returns {events, task, vantage}.
Default batches are one oldest-checked identity, so slow inventories rotate rather
than starve. Poll sources every second, other probes every 30 seconds. Inventories
whose serial reads exceed the API's 65s TTL still become stale; API reads only PG state.
Pass the worker's DISCOVERY_INTERVAL_HOURS to the monitor (not CD's watch timer).
MySQL uses MONITORING_MYSQL_HOST/PORT/USER/PASSWORD/DATABASE, a read-only account.
No Docker socket, workflow locks, business writes or publication processors.
"""

import hashlib
import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from . import publication
from .monitoring_events import validate_event
from .services import ServiceError, cd_request, discovery_interval_hours


def _stamp(value):
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def save_verification(conn, collector, payload, observed_at):
    """Only monitoring-owned SQL. Older/duplicate observations cannot regress state.

    Caller commits. These collectors are owned here, never replayed from SQLite.
    Version increments atomically in PG and survives monitor recreation.
    """
    conn.execute("""INSERT INTO newsletter_monitoring_state
        (collector,projection_version,observed_at,payload) VALUES (%s,1,%s,%s)
        ON CONFLICT(collector) DO UPDATE SET
        projection_version=newsletter_monitoring_state.projection_version+1,
        observed_at=excluded.observed_at,payload=excluded.payload
        WHERE newsletter_monitoring_state.observed_at < excluded.observed_at""",
        (collector, observed_at, Jsonb(payload)))


def _event(component, identity, ok, now, scope=None):
    attempt = str(uuid4())
    references = {scope["kind"] + "_id": scope["id"]} if scope and scope["kind"] in ("job", "source") else {}
    return validate_event({"schema_version": 1, "event_id": attempt,
        "occurred_at": _stamp(now), "component": component, "operation": "read_probe",
        "operation_id": component + ":" + identity, "attempt_id": attempt,
        "kind": "outcome", "outcome": "success" if ok else "failure",
        "severity": "info" if ok else "warning", "code": "read_verified" if ok else "read_unavailable",
        "summary": "Read-only external verification completed." if ok else "External verification unavailable.",
        "scope": scope or {"kind": "dependency", "id": component}, "instance_id": "monitor-verification",
        "version": None, "references": references, "retry": {"state": "none", "attempt": None, "next_at": None}, "detail": {}})


def verify_ghost(client, row, *, now):
    """Read saved Ghost ID even if an editor changed identity tags. No 404 inference
    from generic GhostError: only an actual HTTP 404 establishes absence.
    """
    stamp = _stamp(now)
    status = []
    hook = lambda response: status.append(response.status_code)
    client.event_hooks["response"].append(hook)
    try:
        if row.get("ghost_id"):
            try:
                posts = publication.request(client, "GET", row["ghost_id"] + "/",
                                            params={"formats": "html", "include": "tags"})
            except publication.GhostError:
                if status and status[-1] == 404:
                    posts = []
                else:
                    raise
            if not posts and (not status or status[-1] != 404):
                raise ValueError("Empty Ghost identity response")
            if posts and (len(posts) != 1 or not isinstance(posts[0], dict) or posts[0].get("id") != row["ghost_id"]):
                raise ValueError("Ghost identity mismatch")
            post = posts[0] if posts else None
        else:
            post = publication.lookup(client, row)
        if post is None:
            return {"ghost_verification": {"status": "absent", "verified_at": stamp},
                    "image_verification": {"status": "post_absent", "verified_at": stamp}}, True
        if post.get("status") not in ("draft", "scheduled", "published", "sent"):
            raise ValueError("Unknown Ghost status")
        if (not isinstance(post.get("title"), str) or "feature_image" not in post
                or "feature_image_caption" not in post
                or any(post.get(key) is not None and not isinstance(post[key], str)
                       for key in ("feature_image", "feature_image_caption", "feature_image_alt"))):
            raise ValueError("Incomplete Ghost image read")
        image = verify_image(row, post)
        image["verified_at"] = stamp
        return {"ghost_verification": {"status": post["status"], "ghost_id": post["id"],
                    "verified_at": stamp, "updated_at": post.get("updated_at")},
                "image_verification": image}, True
    except (ServiceError, ValueError, TypeError, KeyError):
        return {"ghost_verification": {"status": "unknown", "verified_at": None},
                "image_verification": {"status": "unknown", "verified_at": None}}, False
    finally:
        client.event_hooks["response"].remove(hook)


def verify_image(row, post):
    """Association proves saved URL/metadata, not that remote image bytes were read.
    Receipt digest is checked against saved bytes; never against a URL hash.
    """
    image = post.get("feature_image")
    expected = row.get("image_url")
    policy = row.get("image_policy")
    uploaded = policy == "telegram-upload-v1"
    source = (policy in publication.SOURCE_IMAGE_POLICIES and row.get("has_source_image", False)
              and not row.get("source_image_rejected") and not row.get("image_attempted"))
    digest = row.get("image_sha256")
    digest_matches = None
    if uploaded and digest and row.get("source_image") is not None:
        digest_matches = hashlib.sha256(bytes(row["source_image"])).hexdigest() == digest
    result = {"policy": policy or "legacy", "receipt_id": str(row["receipt_id"]) if row.get("receipt_id") else None,
              "image_sha256": digest, "saved_digest_matches": digest_matches,
              "receipt_status": row.get("receipt_status"), "receipt_association": "unverified" if digest else "not_applicable",
              "bytes_verified": False, "write_uncertain": bool(row.get("image_mutation_pending"))}
    if image and expected == image:
        caption = publication.source_image_caption(row) if source or uploaded else publication.ILLUSTRATION_LABEL
        matches = post.get("feature_image_caption") == caption
        status = "associated" if matches and digest_matches is not False else "metadata_mismatch"
        if uploaded and matches and digest_matches is None:
            status = "saved_identity_unverified"
        result.update(status=status, url_matches=True, caption_credit_matches=matches)
    elif image:
        result.update(status="editor_image_preserved", url_matches=False,
                      ownership="unattributed_current_image")
    elif expected or row.get("image_attempted") or row.get("image_mutation_pending"):
        result.update(status="missing_after_checkpoint", removal="editor_removal_or_unassociated_upload")
    elif post.get("feature_image_alt") or post.get("feature_image_caption"):
        result.update(status="removal_indicated", removal="metadata_without_image")
    else:
        result.update(status="missing", removal="never_present_or_unrecorded_removal")
    if row.get("receipt_status") == "preserved":
        result["receipt_association"] = "not_applied_preserved"
    elif uploaded and result["status"] == "associated" and digest_matches:
        result["receipt_association"] = "verified"
    return result


def _rows(connect, statement, limit):
    if type(limit) is not int or not 1 <= limit <= 10:
        raise ValueError("Batch must be 1..10")
    with connect() as conn, conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
        conn.execute("SET TRANSACTION READ ONLY")
        conn.execute("SET LOCAL statement_timeout='1s'")
        return cur.execute(statement, (limit,)).fetchall()


def _store(connect, collector, payload, now):
    with connect() as conn, conn.transaction():
        conn.execute("SET LOCAL statement_timeout='1s'")
        with conn.cursor(row_factory=dict_row) as cur:
            previous = cur.execute("SELECT payload FROM newsletter_monitoring_state WHERE collector=%s FOR UPDATE",
                                   (collector,)).fetchone()
        if previous:
            old = previous["payload"]
            if "ghost_verification" in payload:
                for key in ("ghost_verification", "image_verification"):
                    if payload[key]["verified_at"] is None and old.get(key, {}).get("verified_at"):
                        payload[key] = {**old[key], "read_status": "unavailable"}
            elif payload["status"] == "unknown" and old.get("verified_at"):
                payload = {**old, "attempted_at": payload["attempted_at"], "read_status": "unavailable"}
        save_verification(conn, collector, payload, now)


def ghost_probe(*, connect, limit=1, now=None, client=None):
    # ponytail: one oldest identity per poll; batch/shard if inventory outgrows freshness.
    rows = _rows(connect, """SELECT p.story_id,p.integration_id,p.ghost_id,p.image_url,p.image_attempted,
        p.image_mutation_pending,p.source_image_rejected,j.id AS job_id,j.image_policy,j.source_title,
        j.source_image IS NOT NULL AS has_source_image,
        CASE WHEN j.image_policy='telegram-upload-v1' THEN j.source_image END AS source_image,
        i.job_id AS receipt_id,i.status AS receipt_status,i.image_sha256,i.caption,i.credit
        FROM newsletter_publications p JOIN newsletter_stories s ON s.id=p.story_id
        JOIN newsletter_jobs j ON j.id=s.job_id
        LEFT JOIN newsletter_fast_track_images i ON i.job_id=j.id
        LEFT JOIN newsletter_monitoring_state v ON v.collector='verification:job:' || j.id::text
        ORDER BY v.observed_at ASC NULLS FIRST,j.id LIMIT %s""", limit)
    if client is None:
        with httpx.Client(timeout=2, follow_redirects=False, trust_env=False) as client:
            return _ghost_rows(connect, client, rows, now)
    return _ghost_rows(connect, client, rows, now)


def _ghost_rows(connect, client, rows, now):
    events = []
    for row in rows:
        observed = now or datetime.now(timezone.utc)
        payload, ok = verify_ghost(client, row, now=observed)
        payload.update(job_id=str(row["job_id"]), story_id=str(row["story_id"]), attempted_at=_stamp(observed))
        _store(connect, "verification:job:" + str(row["job_id"]), payload, observed)
        events.append(_event("ghost", str(row["job_id"]), ok, observed,
                             {"kind": "job", "id": str(row["job_id"])}))
    return {"events": events, "task": "article_verification", "vantage": "origin"}


def verify_source(client, row, *, now):
    watch = cd_request(client, "GET", "/" + str(row["id"])).json()
    if not isinstance(watch, dict) or type(watch.get("paused")) is not bool:
        raise ValueError("Authoritative watch detail unavailable")
    article_mode = row["article_mode"]
    cadence = discovery_interval_hours() * 3600 if article_mode and "DISCOVERY_INTERVAL_HOURS" in os.environ else None
    basis = "worker_config_unavailable" if article_mode else "watch_snapshot_mode"
    if cadence is not None:
        basis = "worker_DISCOVERY_INTERVAL_HOURS"
    # Match sync_sources: normal cadence OR a one-hour retry after discovery failure.
    effective = min(cadence, 3600) if row["discovery_failed"] and cadence is not None else cadence
    checked = row.get("discovery_checked_at")
    due = checked + timedelta(seconds=effective) if checked and effective is not None else None
    timer = watch.get("time_between_check")
    units = {"weeks": 604800, "days": 86400, "hours": 3600, "minutes": 60, "seconds": 1}
    watch_seconds = None
    if isinstance(timer, dict) and all(type(timer.get(k, 0)) in (int, float) and timer.get(k, 0) >= 0 for k in units):
        watch_seconds = sum(timer.get(k, 0) * v for k, v in units.items()) or None
    return {"status": "verified", "verified_at": _stamp(now), "enabled": not watch["paused"],
        "paused": watch["paused"], "state_basis": "authoritative_watch_detail",
        "cadence_seconds": cadence, "effective_cadence_seconds": effective,
        "cadence_basis": basis,
        "watch_cadence_seconds": watch_seconds,
        "watch_cadence_basis": "watch_detail" if watch_seconds else "inherited_or_unknown",
        "next_due_at": _stamp(due) if due and not watch["paused"] and row["present"] else None,
        "last_attempt_at": _stamp(checked) if checked else None,
        "last_success_at": _stamp(row["last_discovery"]) if row.get("last_discovery") else None}


def source_probe(*, connect, limit=1, now=None, client=None):
    rows = _rows(connect, """SELECT s.id,s.present,s.article_mode,s.discovery_failed,s.discovery_checked_at,s.last_discovery
        FROM newsletter_sources s LEFT JOIN newsletter_monitoring_state v
        ON v.collector='verification:source:' || s.id::text
        ORDER BY v.observed_at ASC NULLS FIRST,s.id LIMIT %s""", limit)
    if client is None:
        with httpx.Client(timeout=2, follow_redirects=False, trust_env=False) as client:
            return _source_rows(connect, client, rows, now)
    return _source_rows(connect, client, rows, now)


def _source_rows(connect, client, rows, now):
    events = []
    for row in rows:
        observed = now or datetime.now(timezone.utc)
        try:
            payload = verify_source(client, row, now=observed)
            ok = True
        except (ServiceError, ValueError, TypeError, KeyError):
            payload, ok = {"status": "unknown", "verified_at": None}, False
        payload.update(source_id=str(row["id"]), attempted_at=_stamp(observed))
        _store(connect, "verification:source:" + str(row["id"]), payload, observed)
        events.append(_event("changedetection", str(row["id"]), ok, observed,
                             {"kind": "source", "id": str(row["id"])}))
    return {"events": events, "task": "watch_verification", "vantage": "origin"}


def mysql_probe(*, now=None, mysql_connect=None):
    """Independent MySQL authenticated read, never inferred from Ghost HTTP health."""
    import pymysql
    now = now or datetime.now(timezone.utc)
    try:
        with (mysql_connect or pymysql.connect)(
                host=os.environ["MONITORING_MYSQL_HOST"], port=int(os.getenv("MONITORING_MYSQL_PORT", "3306")),
                user=os.environ["MONITORING_MYSQL_USER"], password=os.environ["MONITORING_MYSQL_PASSWORD"],
                database=os.environ["MONITORING_MYSQL_DATABASE"], connect_timeout=2, read_timeout=2,
                write_timeout=2, autocommit=False) as conn:
            with conn.cursor() as cur:
                cur.execute("START TRANSACTION READ ONLY")
                cur.execute("SELECT id FROM posts LIMIT 1")
                cur.fetchone()
            conn.rollback()
        ok = True
    except (pymysql.MySQLError, OSError, KeyError, ValueError):
        ok = False
    return {"events": [_event("mysql", "ghost_database", ok, now)],
            "task": "read_probe", "vantage": "database"}
