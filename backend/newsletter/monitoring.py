"""Owner-only monitoring reads. Mount router directly, outside APP_TOKEN routers.

GET /monitoring/api/auth is the nginx internal auth-request target. The integrator
must protect shell/assets and apply private no-store headers there as well.
MONITORING_PUBLIC_ORIGIN is the exact browser origin permitted for telemetry.
Synthetic JWKS files require MONITORING_ENVIRONMENT=epinews-smoke explicitly.
"""

import base64
import hashlib
import json
import os
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, unquote, urlencode, urlsplit, urlunsplit
from uuid import UUID

import httpx
import jwt
import psycopg
from fastapi import APIRouter, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute
from psycopg.rows import dict_row

from .db import EVENTS, EVENT_DETAILS, MAX_GENERATION_ATTEMPTS, connect
from .monitoring_events import record_event, validate_event

PRIVATE = {"Cache-Control": "private, no-store", "CDN-Cache-Control": "no-store"}
REQUIRED_COMPONENTS = ("postgres", "mysql", "backend", "monitoring_api", "changedetection",
    "browser", "ghost", "origin", "reader_page", "reader_media", "storage", "worker",
    "native_bot", "telegram", "buffer")
FILTERS = {"from", "to", "component", "severity", "source_id", "job_id", "code", "retry_state", "lifecycle", "incident_id", "alert_id", "live_only", "outcome", "activity"}
TOKEN = re.compile(r"[A-Za-z0-9_:.%-]{1,200}\Z")
_keys_lock = threading.Lock()
_keys = {"config": None, "keys": {}, "expires": 0, "attempted": -float("inf"), "failed": False}


def _fail(status, code):
    raise HTTPException(status, code, headers=PRIVATE)


def _stamp(value):
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _date(value):
    try:
        result = value if isinstance(value, datetime) else datetime.fromisoformat(value.replace("Z", "+00:00"))
        if result.tzinfo is None:
            raise ValueError()
        return result.astimezone(timezone.utc)
    except (AttributeError, TypeError, ValueError, OverflowError):
        _fail(422, "invalid_timestamp")


def _auth_config():
    domain = os.getenv("MONITORING_ACCESS_TEAM_DOMAIN", "")
    domain = domain.removeprefix("https://")
    audience = os.getenv("MONITORING_ACCESS_AUD", "")
    owner = os.getenv("MONITORING_OWNER_EMAIL", "")
    fixture = os.getenv("MONITORING_ACCESS_TEST_JWKS_FILE", "")
    smoke = os.getenv("MONITORING_ENVIRONMENT") == "epinews-smoke"
    if (not re.fullmatch(r"[a-z0-9-]+\.cloudflareaccess\.com", domain)
            or not audience or not owner or "@" not in owner or (fixture and not smoke)):
        _fail(503, "authentication_unavailable")
    return "https://" + domain, audience, owner, fixture


def _signing_key(issuer, fixture, kid):
    # One bounded refresh per process per 30 seconds, including failed lookups.
    # A storm of attacker-chosen kids cannot force one network request per token.
    if not _keys_lock.acquire(timeout=5):
        _fail(503, "authentication_unavailable")
    try:
        now = time.monotonic()
        config = (issuer, fixture)
        if _keys["config"] != config:
            _keys.update(config=config, keys={}, expires=0, attempted=-float("inf"), failed=False)
        if now < _keys["expires"] and kid in _keys["keys"]:
            return _keys["keys"][kid]
        if now - _keys["attempted"] >= 30:
            _keys["attempted"] = now
            try:
                if fixture:
                    with Path(fixture).open("rb") as stream:
                        raw = stream.read(65537)
                else:
                    raw = b""
                    deadline = time.monotonic() + 5
                    with httpx.stream("GET", issuer + "/cdn-cgi/access/certs", timeout=5,
                                      follow_redirects=False, trust_env=False) as response:
                        response.raise_for_status()
                        for chunk in response.iter_bytes():
                            raw += chunk
                            if len(raw) > 65536 or time.monotonic() > deadline:
                                raise ValueError()
                if len(raw) > 65536:
                    raise ValueError()
                document = json.loads(raw)
                entries = document["keys"]
                if not isinstance(entries, list) or not 1 <= len(entries) <= 32:
                    raise ValueError()
                keys = {}
                for item in entries:
                    if not isinstance(item, dict):
                        raise ValueError()
                    if item.get("kty") != "RSA" or item.get("alg", "RS256") != "RS256" or item.get("use", "sig") != "sig":
                        continue
                    key_id = item["kid"]
                    if not isinstance(key_id, str) or not 1 <= len(key_id) <= 200 or key_id in keys:
                        raise ValueError()
                    key = jwt.PyJWK.from_dict(item, algorithm="RS256").key
                    if key.key_size < 2048:
                        raise ValueError()
                    keys[key_id] = key
                if not keys:
                    raise ValueError()
                _keys.update(keys=keys, expires=time.monotonic() + 300, failed=False)
            except (OSError, ValueError, KeyError, TypeError, AttributeError, httpx.HTTPError, jwt.PyJWTError):
                _keys["failed"] = True
                _fail(503, "authentication_unavailable")
        if _keys["failed"] or time.monotonic() >= _keys["expires"]:
            _fail(503, "authentication_unavailable")
        if kid not in _keys["keys"]:
            _fail(401, "invalid_access_token")
        return _keys["keys"][kid]
    finally:
        _keys_lock.release()


def authorize_monitoring(request) -> dict:
    issuer, audience, owner, fixture = _auth_config()
    tokens = request.headers.getlist("cf-access-jwt-assertion")
    if len(tokens) != 1 or not tokens[0] or len(tokens[0]) > 16384:
        _fail(401, "invalid_access_token")
    token = tokens[0]
    try:
        header = jwt.get_unverified_header(token)
        kid = header.get("kid")
        if header.get("alg") != "RS256" or not isinstance(kid, str) or not 1 <= len(kid) <= 200:
            _fail(401, "invalid_access_token")
        key = _signing_key(issuer, fixture, kid)
        claims = jwt.decode(token, key, algorithms=["RS256"], issuer=issuer,
            audience=audience, leeway=30, options={"require": ["exp", "iat", "email", "iss", "aud"]})
        if (type(claims["exp"]) not in (int, float) or type(claims["iat"]) not in (int, float)
                or claims["exp"] <= claims["iat"] or not isinstance(claims["email"], str)
                or ("nbf" in claims and type(claims["nbf"]) not in (int, float))):
            _fail(401, "invalid_access_token")
    except (jwt.PyJWTError, ValueError, TypeError, OverflowError):
        _fail(401, "invalid_access_token")
    if claims["email"] != owner:
        _fail(403, "owner_required")
    return claims


def _safe_text(value, maximum=512):
    if value is None:
        return None
    value = unquote(str(value))
    for name, secret in os.environ.items():
        if secret and any(word in name.upper() for word in ("TOKEN", "PASSWORD", "SECRET", "API_KEY")):
            value = value.replace(secret, "[redacted]")
    return re.sub(r"(?i)https?://\S+|\b(?:bearer|basic)\s+\S+|\b(?:token|password|secret|api[_-]?key|authorization)\s*[:=]\s*\S+",
                  "[redacted]", value)[:maximum]


def _safe_url(value):
    try:
        url = urlsplit(value or "")
        if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password:
            return None
        path = unquote(url.path)
        if _safe_text(path, len(path)) != path:
            return None
        return urlunsplit((url.scheme, url.netloc, url.path, "", ""))[:2048]
    except ValueError:
        return None


def _filters(values):
    values = dict(values or {})
    if set(values) - FILTERS:
        _fail(422, "unknown_filter")
    for key, value in values.items():
        if key in ("from", "to"):
            values[key] = _stamp(_date(value))
        elif not isinstance(value, str) or not TOKEN.fullmatch(value):
            _fail(422, "invalid_filter")
    for key, choices in (("severity", ("info", "warning", "error")),
            ("outcome", ("success", "failure", "expected", "attention", "uncertain")),
            ("activity", ("captured", "generated", "draft_delivery", "discovered", "article_capture")),
            ("live_only", ("true", "false")),
            ("retry_state", ("none", "scheduled", "running", "exhausted", "held", "unknown")),
            ("lifecycle", ("active", "recovered"))):
        if key in values and values[key] not in choices:
            _fail(422, "invalid_filter")
    if "source_id" in values:
        try:
            values["source_id"] = str(UUID(values["source_id"]))
        except ValueError:
            _fail(422, "invalid_filter")
    if "job_id" in values and (not values["job_id"].isdigit() or not 0 < int(values["job_id"]) < 2**63):
        _fail(422, "invalid_filter")
    if "from" in values and "to" in values and _date(values["from"]) >= _date(values["to"]):
        _fail(422, "invalid_range")
    return values


def _meta(now, filters):
    return {"schema_version": 1, "as_of": _stamp(now),
        "timezone": os.getenv("EPINEWS_TIMEZONE", "Asia/Riyadh"),
        "range": {"from": filters.get("from"), "to": filters.get("to")},
        "freshness": {"state": "unknown", "observed_at": None, "stale_after_seconds": 65},
        "coverage": {"activated_at": None, "detail_from": None, "host_loss": "unavailable",
                     "missing_components": list(REQUIRED_COMPONENTS), "gaps": []},
        "partial": True, "errors": []}


def _error(meta, component, code):
    item = {"component": component, "code": code, "summary": "Monitoring evidence is unavailable for this component."}
    if item not in meta["errors"]:
        meta["errors"].append(item)
    meta["partial"] = True


def _query(conn, statement, params=(), *, meta, component):
    # Savepoints preserve other readable capabilities on partially migrated installs.
    try:
        with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
            return cur.execute(statement, params).fetchall()
    except (psycopg.errors.UndefinedTable, psycopg.errors.UndefinedColumn):
        _error(meta, component, "capability_unavailable")
        return None


def _coverage(conn, meta, now):
    rows = _query(conn, "SELECT activated_at,heartbeat_at,observed_at FROM newsletter_monitoring_state WHERE collector='monitor'",
                  meta=meta, component="monitor")
    if rows:
        row = rows[0]
        observed = row["heartbeat_at"]
        activated = row["activated_at"]
        meta["coverage"]["activated_at"] = _stamp(activated) if activated else None
        meta["coverage"]["detail_from"] = _stamp(activated) if activated else None
        meta["freshness"].update(observed_at=_stamp(observed) if observed else None,
            state=("fresh" if timedelta(0) <= now - observed <= timedelta(seconds=65) else "stale") if observed else "unknown")
    if not rows:
        _error(meta, "monitor", "collection_unknown")
    health = _query(conn, "SELECT component FROM newsletter_monitoring_health WHERE observed_at >= %s AND observed_at <= %s AND status NOT IN ('unknown','unavailable')",
                    (now - timedelta(seconds=65), now), meta=meta, component="services")
    meta["coverage"]["missing_components"] = sorted(set(REQUIRED_COMPONENTS) - {r["component"] for r in health or []})
    gaps = _query(conn, "SELECT event_id,occurred_at FROM newsletter_monitoring_events WHERE envelope->>'kind'='gap' ORDER BY occurred_at DESC,event_id DESC LIMIT 20",
                  meta=meta, component="events")
    meta["coverage"]["gaps"] = [{"event_id": r["event_id"], "occurred_at": _stamp(r["occurred_at"]),
        "href": "/monitoring/api/events/" + quote(r["event_id"], safe="")} for r in gaps or []]
    # Host-wide observation is deliberately deferred: never claim complete coverage.
    meta["partial"] = True


def _cursor(resource, filters, cursor, now):
    digest = hashlib.sha256(json.dumps(filters, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    result = {"v": 1, "resource": resource, "filters_hash": digest, "as_of": _stamp(now), "last": None}
    if not cursor:
        return result
    try:
        if not isinstance(cursor, str) or len(cursor) > 2048 or not re.fullmatch(r"[A-Za-z0-9_-]+", cursor):
            raise ValueError()
        parsed = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        if (set(parsed) != set(result) or type(parsed["v"]) is not int or parsed["v"] != 1
                or parsed["resource"] != resource or parsed["filters_hash"] != digest
                or not isinstance(parsed["last"], list) or len(parsed["last"]) != 2
                or any(not isinstance(v, str) or len(v) > 512 for v in parsed["last"])):
            raise ValueError()
        stamp = _date(parsed["as_of"])
        if stamp > now + timedelta(seconds=30):
            raise ValueError()
        return parsed
    except (ValueError, TypeError, KeyError):
        _fail(422, "invalid_cursor")
def _encode_cursor(value):
    return base64.urlsafe_b64encode(json.dumps(value, separators=(",", ":")).encode()).decode().rstrip("=")


SOURCE_COLUMNS = "id,title,url,enabled,present,article_mode,last_capture,discovery_failed,last_discovery,discovery_checked_at"
JOB_COLUMNS = "id,source_id,source_title,source_url,captured_at,article_captured_at,source_published_at,created_at,status,attempts,available_at,lease_until,assessment_policy,acquisition_policy,acquisition_phase,acquisition_attempts,acquisition_failure_code,image_policy,EXISTS (SELECT 1 FROM newsletter_fast_track f WHERE f.job_id=newsletter_jobs.id) AS fast_track"
INCIDENT_COLUMNS = "incident_id,component,operation,scope_kind,scope_id,code,severity,lifecycle,first_occurred_at,last_occurred_at,qualified_at,recovered_at,occurrence_count,attempt_count,detected_at,retry_state,source_id,job_id,recovery_evidence,detail_expired,observed_at"
HEALTH_COLUMNS = "health_id,component,task,vantage,status,heartbeat_at,last_pass_at,last_success_at,last_progress_at,next_due_at,lease_expires_at,eligible_count,execution_state,coverage_reason,observed_at"
JOB_RETRY = f"CASE WHEN status='retired' OR (status IN ('pending','failed') AND attempts>={MAX_GENERATION_ATTEMPTS}) THEN 'exhausted' WHEN status='processing' THEN 'running' WHEN status='failed' THEN 'scheduled' ELSE 'none' END"
RESOURCES = {
    "sources": ("newsletter_sources", SOURCE_COLUMNS, "id", "id"),
    "jobs": ("newsletter_jobs", JOB_COLUMNS, "id", "id"),
    "incidents": ("newsletter_monitoring_incidents", INCIDENT_COLUMNS, "incident_id", "last_occurred_at"),
    "services": ("newsletter_monitoring_health", HEALTH_COLUMNS, "health_id", "health_id"),
    "events": ("newsletter_monitoring_events", "event_id,occurred_at,ingested_at,envelope", "event_id", "occurred_at"),
    "canonical-events": ("newsletter_events", "id,job_id,created_at,event,attempt,revision,detail", "id", "id"),
    "alerts": ("newsletter_monitoring_alerts", "alert_id,incident_id,transition,state,detected_at,qualified_at,queued_at,attempted_at,next_attempt_at,attempt_id,message_id,code,latency_seconds,detail_expired", "alert_id", "alert_id"),
    "source-submissions": ("newsletter_fast_track", "id,job_id,bot_id,telegram_chat_id,telegram_user_id,message_id,policy,created_at", "id", "id"),
    "assessments": ("newsletter_source_assessments", "id,job_id,policy,model,status,attempts,provider_failures,inconclusive_attempts,available_at,lease_until,reason_code,eligible,created_at,completed_at,capture_hash,input_hash,preference_version,preference_input_version,preferences->>'cutoff' AS preference_cutoff,preferences->>'memory_status' AS memory_status,preferences->'memory'->>'version_id' AS memory_version_id,result->'health'->>'choice' AS health_choice,result->'health'->>'confidence' AS health_confidence,result->'preference'->>'choice' AS preference_choice,result->'preference'->>'confidence' AS preference_confidence", "id", "id"),
    "assessment-attempts": ("(SELECT a.*,s.job_id,a.assessment_id::text || ':' || a.attempt::text AS attempt_key FROM newsletter_source_assessment_attempts a JOIN newsletter_source_assessments s ON s.id=a.assessment_id) evidence", "attempt_key,job_id,assessment_id,attempt,claimed_at,completed_at,outcome,reason_code", "attempt_key", "attempt_key"),
    "legacy-assessments": ("(SELECT a.*,s.job_id FROM newsletter_assessments a JOIN newsletter_stories s ON s.id=a.story_id) evidence", "id,job_id,story_id,story_revision,model,rubric_version,status,attempts,available_at,lease_until,fidelity_verdict,fidelity_confidence,eligible,reason_code,created_at,completed_at", "id", "id"),
    "weekly": ("newsletter_digests", "id,week_start,status,story_count,ghost_id,mutation_pending,attempts,created_at,updated_at,revision,first_published_at", "id", "id"),
}


def _project(resource, row, now, meta):
    if resource == "canonical-events":
        return {"id": str(row["id"]), "job_id": str(row["job_id"]), "occurred_at": _stamp(row["created_at"]),
            "event": row["event"] if row["event"] in EVENTS else "unknown", "attempt": row["attempt"],
            "revision": row["revision"], "code": row["detail"] if row["detail"] in EVENT_DETAILS else None}
    if resource == "events":
        try:
            return validate_event(row["envelope"]) | {"ingested_at": _stamp(row["ingested_at"])}
        except (ValueError, TypeError):
            _error(meta, "events", "invalid_stored_event")
            return {"event_id": row["event_id"], "occurred_at": _stamp(row["occurred_at"]), "code": "invalid_stored_event"}
    result = {}
    for key, value in row.items():
        if key.endswith("_id") or key == "id":
            result[key] = str(value) if value is not None else None
        elif isinstance(value, (datetime, date)):
            result[key] = _stamp(value) if isinstance(value, datetime) else value.isoformat()
        elif key in ("url", "source_url"):
            result[key] = _safe_url(value)
        elif isinstance(value, str):
            result[key] = _safe_text(value)
        else:
            result[key] = value
    if resource == "sources":
        result.update(paused=not row["enabled"], state_basis="last_synchronized_watch_detail",
            observed_at=None, next_due_at=None, cadence_seconds=None,
            last_attempt_at=result["discovery_checked_at"], last_success_at=result["last_discovery"])
    elif resource == "jobs":
        result["observed_at"] = _stamp(now)
        result["route"] = "telegram-source-v1" if row["fast_track"] else row["assessment_policy"] or "legacy"
        result["retry_state"] = {"processing": "running", "failed": "scheduled", "retired": "exhausted"}.get(row["status"], "none")
        if row["status"] in ("pending", "failed") and row["attempts"] >= MAX_GENERATION_ATTEMPTS:
            result["retry_state"] = "exhausted"
    elif resource == "services":
        result["recorded_status"] = result["status"]
        if not row["observed_at"] or not timedelta(0) <= now - row["observed_at"] <= timedelta(seconds=65):
            result["status"] = "stale"
    elif resource == "incidents":
        result["events_href"] = "/monitoring/api/events?" + urlencode({"incident_id": row["incident_id"]})
        start = row.get("first_occurred_at")
        end = row.get("recovered_at") if row["lifecycle"] == "recovered" else now
        result["duration_seconds"] = (end - start).total_seconds() if start and end and end >= start else None
        result["duration_basis"] = "first_occurrence_to_recovery" if row["lifecycle"] == "recovered" else "first_occurrence_to_as_of"
        result["freshness"] = "fresh" if row.get("observed_at") and timedelta(0) <= now - row["observed_at"] <= timedelta(seconds=65) else "stale"
    elif resource == "alerts":
        result["events_href"] = "/monitoring/api/events?" + urlencode({"alert_id": row["alert_id"]})
    return result


def _verification_rows(conn, collectors, meta):
    rows = _query(conn, "SELECT collector,payload FROM newsletter_monitoring_state WHERE collector=ANY(%s)",
                  (collectors,), meta=meta, component="verification")
    return {row["collector"]: row["payload"] for row in rows or [] if isinstance(row["payload"], dict)}


def _verification(evidence, now):
    # Projection payloads are not unrestricted API responses; expose only scalars.
    fields = ("status", "verified_at", "updated_at", "ghost_id", "policy", "receipt_id", "image_sha256",
              "saved_digest_matches", "bytes_verified", "write_uncertain", "url_matches", "caption_credit_matches",
              "ownership", "removal", "receipt_status", "receipt_association", "read_status", "enabled", "paused", "state_basis", "cadence_seconds",
              "effective_cadence_seconds", "cadence_basis", "watch_cadence_seconds", "watch_cadence_basis",
              "next_due_at", "last_attempt_at", "last_success_at", "attempted_at")
    if not isinstance(evidence, dict):
        evidence = {}
    result = {key: _safe_text(value) if isinstance(value, str) else value for key, value in evidence.items()
              if key in fields and (value is None or type(value) in (str, bool, int, float))}
    result.setdefault("status", "unknown")
    result.setdefault("verified_at", None)
    try:
        verified_at = datetime.fromisoformat(result["verified_at"].replace("Z", "+00:00"))
        fresh = timedelta(0) <= now - verified_at <= timedelta(seconds=65)
    except (AttributeError, TypeError, ValueError, OverflowError):
        fresh = False
    result["freshness"] = "stale" if result["verified_at"] else "unknown"
    if fresh and result.get("read_status") != "unavailable":
        result["freshness"] = "fresh"
    return result


def _list(conn, resource, filters, page, limit, meta, now, record_id=None, live_only=False):
    table, columns, identity, sort = RESOURCES[resource]
    where, params = [], []
    descending = resource in ("events", "incidents")
    if live_only:
        where.append("status IN ('pending','processing','failed')")
    if resource == "events":
        where.append("ingested_at <= %s")
        params.append(page["as_of"])
    if record_id is not None:
        if identity == "id" and resource != "sources" and (not record_id.isdigit() or not 0 < int(record_id) < 2**63):
            _fail(404, "not_found")
        if resource == "sources":
            try:
                record_id = str(UUID(record_id))
            except ValueError:
                _fail(404, "not_found")
        where.append(identity + " = %s")
        params.append(record_id)
    for key, value in filters.items():
        expression = None
        if key == "activity":
            if resource != "jobs":
                _fail(422, "filter_not_supported")
            activity_table, timestamp, predicate = {
                "captured": ("newsletter_events e", "e.created_at", "e.job_id=newsletter_jobs.id AND e.event='capture_saved'"),
                "generated": ("newsletter_stories e", "e.created_at", "e.job_id=newsletter_jobs.id"),
                "draft_delivery": ("newsletter_publications e JOIN newsletter_stories s ON s.id=e.story_id", "e.delivered_at", "s.job_id=newsletter_jobs.id AND e.ghost_status='draft' AND e.delivered_at IS NOT NULL"),
                "discovered": ("newsletter_jobs e", "e.discovered_at", "e.id=newsletter_jobs.id AND e.discovered_at IS NOT NULL"),
                "article_capture": ("newsletter_jobs e", "e.article_captured_at", "e.id=newsletter_jobs.id AND e.article_captured_at IS NOT NULL"),
            }[value]
            conditions = [predicate]
            for bound in ("from", "to"):
                if bound in filters:
                    conditions.append(timestamp + (" >= %s" if bound == "from" else " < %s"))
                    params.append(filters[bound])
            where.append(f"EXISTS (SELECT 1 FROM {activity_table} WHERE " + " AND ".join(conditions) + ")")
            continue
        if key == "live_only":
            if resource != "jobs":
                _fail(422, "filter_not_supported")
            if value == "true":
                where.append("status IN ('pending','processing','failed')")
            continue
        if key == "incident_id" and resource == "events":
            where.append("EXISTS (SELECT 1 FROM newsletter_monitoring_incident_events m WHERE m.event_id=newsletter_monitoring_events.event_id AND m.incident_id=%s)")
            params.append(value)
            continue
        if key == "alert_id" and resource == "events":
            where.append("envelope->>'component'='alert_transport' AND envelope->>'operation_id'=%s")
            params.append(value)
            continue
        if key in ("from", "to"):
            # History selection never removes current backlog/health rows.
            if resource == "events":
                expression = "occurred_at " + (">=" if key == "from" else "<")
            elif resource == "canonical-events":
                expression = "created_at " + (">=" if key == "from" else "<")
            elif resource == "incidents":
                expression = ("recovered_at " if filters.get("lifecycle") == "recovered" else "last_occurred_at ") + (">=" if key == "from" else "<")
        elif resource in ("canonical-events", "source-submissions", "legacy-assessments", "assessments", "assessment-attempts") and key == "job_id":
            expression = "job_id ="
        elif resource == "alerts" and key == "incident_id":
            expression = "incident_id ="
        elif resource == "events":
            if key == "lifecycle":
                _fail(422, "filter_not_supported")
            expression = ({"source_id": "envelope->'references'->>'source_id'", "job_id": "envelope->'references'->>'job_id'",
                           "retry_state": "envelope->'retry'->>'state'"}.get(key, "envelope->>'" + key + "'")) + " ="
        elif resource == "incidents" and key in ("component", "severity", "source_id", "job_id", "code", "retry_state", "lifecycle", "incident_id"):
            expression = key + " ="
        elif resource == "jobs" and key in ("source_id", "job_id", "retry_state"):
            expression = {"source_id": "source_id =", "job_id": "id =", "retry_state":
                JOB_RETRY + " ="}[key]
        elif resource == "sources" and key == "source_id":
            expression = "id ="
        elif resource == "services" and key == "component":
            expression = "component ="
        else:
            _fail(422, "filter_not_supported")
        if expression:
            where.append(expression + " %s")
            params.append(value)
    if page["last"] is not None:
        last_sort, last_id = page["last"]
        if descending:
            _date(last_sort)
            where.append(f"({sort},{identity}) < (%s,%s)")
            params.extend((last_sort, last_id))
        else:
            if identity == "id" and resource != "sources" and (not last_id.isdigit() or not 0 < int(last_id) < 2**63):
                _fail(422, "invalid_cursor")
            if resource == "sources":
                try:
                    UUID(last_id)
                except ValueError:
                    _fail(422, "invalid_cursor")
            where.append(identity + " > %s")
            params.append(last_id)
    direction = "DESC" if descending else "ASC"
    order = f"{sort} {direction},{identity} {direction}" if sort != identity else f"{identity} ASC"
    rows = _query(conn, f"SELECT {columns} FROM {table}" + (" WHERE " + " AND ".join(where) if where else "")
                  + f" ORDER BY {order} LIMIT %s", (*params, limit + 1), meta=meta, component=resource)
    if rows is None:
        return {"items": [], "next_cursor": None, "available": False}
    next_cursor = None
    if len(rows) > limit:
        last = rows[limit - 1]
        value = _stamp(last[sort]) if isinstance(last[sort], datetime) else str(last[sort])
        next_cursor = _encode_cursor(page | {"last": [value, str(last[identity])]})
    items = [_project(resource, row, now, meta) for row in rows[:limit]]
    if resource == "sources" and items:
        evidence = _verification_rows(conn, ["verification:source:" + item["id"] for item in items], meta)
        for item in items:
            verified = _verification(evidence.get("verification:source:" + item["id"], {}), now)
            item["watch_verification"] = verified
            if verified["verified_at"]:
                item["recorded_enabled"] = item["enabled"]
                for key in ("enabled", "paused", "state_basis", "cadence_seconds", "effective_cadence_seconds",
                            "watch_cadence_seconds", "next_due_at", "last_attempt_at", "last_success_at"):
                    item[key] = verified.get(key)
                item["observed_at"] = verified["verified_at"]
            if verified["freshness"] != "fresh":
                _error(meta, "sources", "watch_freshness_unavailable")
            _source_detail(conn, item, filters, meta, now)
    return {"items": items, "next_cursor": next_cursor,
        "href": "/monitoring/api/" + resource + ("?" + urlencode(filters) if filters else "")}


def _source_detail(conn, item, filters, meta, now):
    # Count saved article identities, not discovery attempts or the mutable failure flag.
    upper = filters.get("to", _stamp(now))
    lower = filters.get("from", _stamp(_date(upper) - timedelta(hours=24)))
    rows = _query(conn, """SELECT
        count(*) FILTER (WHERE discovered_at >= %s AND discovered_at < %s) AS discovered,
        count(*) FILTER (WHERE article_captured_at >= %s AND article_captured_at < %s) AS captured
        FROM newsletter_jobs WHERE source_id=%s""", (lower, upper, lower, upper, item["id"]),
        meta=meta, component="sources")
    item["recent_counts"] = {"available": rows is not None, "unit": "article",
        "range": {"from": lower, "to": upper}, "basis": "saved_job_discovery_and_article_capture_timestamps",
        "discovered": rows[0]["discovered"] if rows else None, "captured": rows[0]["captured"] if rows else None,
        "coverage": "Saved jobs only; baseline discoveries and unsaved articles are not counted."}
    for name, activity in (("discovered", "discovered"), ("captured", "article_capture")):
        item["recent_counts"][name + "_href"] = "/monitoring/api/jobs?" + urlencode({
            "source_id": item["id"], "activity": activity, "from": lower, "to": upper})
    subset = {"source_id": item["id"], "lifecycle": "active"}
    item["current_incidents"] = _list(conn, "incidents", subset, _cursor("incidents", subset, None, now), 50, meta, now)
    for incident in item["current_incidents"]["items"]:
        incident["impact_scope"] = "article" if incident["job_id"] is not None else "source"
    success = item.get("last_success_at")
    try:
        age = (now - _date(success)).total_seconds() if success else None
    except HTTPException:
        age = None
    item["seconds_since_last_success"] = age if age is not None and age >= 0 else None
    item["duration_basis"] = "recorded_last_success_not_proof_of_continuous_outage"


def _job_detail(conn, item, meta, now):
    job_id = item["id"]
    rows = _query(conn, """SELECT s.id AS story_id,s.revision,s.source_assessment_id,p.ghost_id,p.ghost_status AS intended_status,
        p.status,p.delivered_at,p.mutation_pending,p.image_attempted,p.image_completed,p.image_mutation_pending,p.source_image_rejected
        FROM newsletter_stories s LEFT JOIN newsletter_publications p ON p.story_id=s.id WHERE s.job_id=%s""",
        (job_id,), meta=meta, component="publication")
    publication = _project("publication", rows[0], now, meta) if rows else None
    item["publication"] = publication
    item["ghost_verification"] = {"status": "unknown", "verified_at": None}
    item["image_verification"] = {"status": "unknown", "verified_at": None}
    verified = _verification_rows(conn, ["verification:job:" + job_id], meta)
    evidence = verified.get("verification:job:" + job_id, {})
    for key in ("ghost_verification", "image_verification"):
        if key in evidence:
            item[key] = _verification(evidence[key], now)
    if item["ghost_verification"].get("freshness") != "fresh":
        _error(meta, "ghost", "current_state_unverified")
    item["stages"] = [{"stage": stage, "state": "not_applicable" if item["route"] == "telegram-source-v1" else "unknown"}
                      for stage in ("discovery", "freshness", "source_assessment")]
    item["stages"] += [{"stage": "capture", "state": "saved" if item["article_captured_at"] else "unknown"},
                       {"stage": "generation", "state": "unknown"}]
    generation = _query(conn, "SELECT event,attempt,created_at FROM newsletter_events WHERE job_id=%s AND event IN ('llm_started','generation_completed','generation_failed') ORDER BY id DESC LIMIT 1",
        (job_id,), meta=meta, component="generation")
    state = "completed" if publication else "unknown"
    if not publication and generation:
        evidence = generation[0]
        state = {"generation_completed": "completed", "generation_failed": "failed"}.get(evidence["event"], "unknown")
        if evidence["event"] == "llm_started" and item["status"] == "processing" and evidence["attempt"] == item["attempts"] and item["lease_until"] and _date(item["lease_until"]) > now:
            state = "running"
    item["stages"][-1]["state"] = state
    frozen = _query(conn, """SELECT j.snapshot_id,j.captured_at,j.article_captured_at,
        s.id AS story_id,s.revision,s.created_at AS generated_at,s.source_assessment_id
        FROM newsletter_jobs j LEFT JOIN newsletter_stories s ON s.job_id=j.id WHERE j.id=%s""",
        (job_id,), meta=meta, component="generation")
    item["generation_evidence"] = {"available": frozen is not None,
        "snapshot": _project("generation", frozen[0], now, meta) if frozen else None,
        "model": None, "prompt_version": None,
        "coverage": "Canonical snapshot and timeline references only; generation model/prompt versions were not frozen in PostgreSQL."}
    branches = {}
    branches["image_receipts"] = _query(conn, """SELECT job_id,source_submission_id,bot_id,telegram_chat_id,telegram_user_id,message_id,source_message_id,image_sha256,status,created_at
        FROM newsletter_fast_track_images WHERE job_id=%s LIMIT 51""", (job_id,), meta=meta, component="image_receipts")
    branches["buffer"] = _query(conn, """SELECT b.story_id,b.status,b.reason_code,b.buffer_post_id,b.buffer_status,
        b.mutation_pending,b.attempts,b.checked_at,b.submitted_at,b.sent_at FROM newsletter_buffer_x_outbox b
        JOIN newsletter_stories s ON s.id=b.story_id WHERE s.job_id=%s LIMIT 51""", (job_id,), meta=meta, component="buffer")
    branches["announcements"] = _query(conn, """SELECT a.story_id,a.ghost_post_id,a.status,a.message_id,a.created_at
        FROM newsletter_telegram_announcements a JOIN newsletter_stories s ON s.id=a.story_id
        WHERE s.job_id=%s LIMIT 51""", (job_id,), meta=meta, component="announcements")
    branches["weekly"] = _query(conn, """SELECT d.id,d.week_start,d.status,d.revision,d.ghost_id,
        d.mutation_pending,d.updated_at FROM newsletter_digests d
        WHERE EXISTS (SELECT 1 FROM jsonb_array_elements(
            CASE WHEN jsonb_typeof(d.selection_inputs->'stories')='array'
                 THEN d.selection_inputs->'stories' ELSE '[]'::jsonb END) article
            JOIN newsletter_stories s ON s.id::text=article->>'id' WHERE s.job_id=%s)
        ORDER BY d.id LIMIT 51""", (job_id,), meta=meta, component="weekly")
    item["branches"] = {name: {"items": [_project(name, row, now, meta) for row in rows[:50]] if rows is not None else [],
        "available": rows is not None, "truncated": rows is not None and len(rows) > 50} for name, rows in branches.items()}
    for name in ("source-submissions", "legacy-assessments", "assessments", "assessment-attempts"):
        subset = {"job_id": job_id}
        item["branches"][name.replace("-", "_")] = _list(conn, name, subset, _cursor(name, subset, None, now), 50, meta, now)
    item["branches"]["native_intake"] = {"items": [], "available": False,
        "coverage": "Native SQLite intake is not projected into PostgreSQL; submission/message identities do not prove native intake or send outcomes."}
    item["canonical_timeline"] = _list(conn, "canonical-events", {"job_id": job_id}, _cursor("canonical-events", {"job_id": job_id}, None, now), 50, meta, now)
    item["events_href"] = "/monitoring/api/events?job_id=" + job_id
    item["events"] = _list(conn, "events", {"job_id": job_id}, _cursor("events", {"job_id": job_id}, None, now), 50, meta, now)
    return item


def read_monitoring(conn, resource: str, *, record_id=None, filters=None, cursor=None, limit=50, now=None) -> dict:
    now = _date(now or datetime.now(timezone.utc))
    filters = _filters(filters)
    if resource not in (*RESOURCES, "overview"):
        _fail(404, "not_found")
    if type(limit) is not int or not 1 <= limit <= 100:
        _fail(422, "invalid_limit")
    page = _cursor(resource, filters, cursor, now)
    meta = _meta(now, filters)
    meta["as_of"] = page["as_of"]
    _coverage(conn, meta, now)
    if resource == "overview":
        if cursor or record_id:
            _fail(422, "invalid_cursor")
        # Global categorical filters apply to occurrence history; live sections remain current.
        history = {k: v for k, v in filters.items() if k not in ("lifecycle", "live_only")}
        source_filter = {k: v for k, v in filters.items() if k in ("source_id", "from", "to")}
        job_filter = {k: v for k, v in filters.items() if k in ("source_id", "job_id", "retry_state")} | {"live_only": "true"}
        data = {}
        for name, target, subset in (("live_jobs", "jobs", job_filter), ("attention", "incidents", {k: v for k, v in filters.items() if k not in ("from", "to", "live_only", "outcome")} | {"lifecycle": "active"}),
                ("source_health", "sources", source_filter), ("recent_changes", "events", history),
                ("services", "services", {k: v for k, v in filters.items() if k == "component"})):
            data[name] = _list(conn, target, subset, _cursor(target, subset, None, now), 50, meta, now, live_only=name == "live_jobs")
            data[name]["href"] = "/monitoring/api/" + target + ("?" + urlencode(subset) if subset else "")
        attention = _query(conn, """SELECT j.id,j.source_id,j.source_url,j.status,j.attempts,j.available_at,j.lease_until,
            s.id AS story_id,p.ghost_id,v.payload->'ghost_verification' AS ghost_verification,
            CASE WHEN p.mutation_pending THEN 'ghost_write_uncertain'
                 WHEN p.image_mutation_pending THEN 'image_write_uncertain'
                 WHEN b.mutation_pending THEN 'buffer_write_uncertain'
                  WHEN j.status='retired' OR (j.status IN ('failed','pending') AND j.attempts>=%s) THEN 'processing_exhausted'
                 WHEN a.status='inconclusive' THEN 'assessment_uncertain'
                  WHEN p.assessment_hold_id IS NOT NULL THEN 'assessment_hold'
                  ELSE 'reviewable_managed_draft' END AS reason
            FROM newsletter_jobs j LEFT JOIN newsletter_stories s ON s.job_id=j.id
            LEFT JOIN newsletter_publications p ON p.story_id=s.id
            LEFT JOIN newsletter_buffer_x_outbox b ON b.story_id=s.id
            LEFT JOIN newsletter_monitoring_state v ON v.collector='verification:job:' || j.id::text
            LEFT JOIN LATERAL (SELECT CASE
                WHEN pg_input_is_valid(v.payload->'ghost_verification'->>'verified_at','timestamp with time zone')
                    AND v.payload->'ghost_verification'->>'verified_at' ~ '(Z|[+-][0-9]{2}:[0-9]{2})$'
                THEN (v.payload->'ghost_verification'->>'verified_at')::timestamptz END AS verified_at) stamp ON true
            LEFT JOIN LATERAL (SELECT p.ghost_id IS NOT NULL
                AND v.payload->'ghost_verification'->>'ghost_id'=p.ghost_id
                AND v.payload->'ghost_verification'->>'status'='draft'
                AND (v.payload->'ghost_verification'->>'read_status') IS DISTINCT FROM 'unavailable'
                AND stamp.verified_at >= %s AND stamp.verified_at <= %s AS reviewable) draft ON true
            LEFT JOIN LATERAL (SELECT status FROM newsletter_source_assessments WHERE job_id=j.id ORDER BY id DESC LIMIT 1) a ON true
            WHERE j.status='retired' OR (j.status IN ('failed','pending') AND j.attempts>=%s) OR p.mutation_pending OR p.image_mutation_pending OR b.mutation_pending
                OR a.status='inconclusive' OR p.assessment_hold_id IS NOT NULL OR draft.reviewable
            ORDER BY j.id LIMIT 51""", (MAX_GENERATION_ATTEMPTS, now - timedelta(seconds=65), now, MAX_GENERATION_ATTEMPTS), meta=meta, component="attention")
        for row in attention or []:
            row["ghost_verification"] = _verification(row["ghost_verification"], now)
            row["href"] = "/monitoring/jobs/" + str(row["id"])
            row["ghost_href"] = "/ghost/#/editor/post/" + row["ghost_id"] if re.fullmatch(r"[0-9a-f]{24}", row["ghost_id"] or "") else None
            row["why"] = ("A fresh identity-matched Ghost read confirms a managed draft awaiting editorial review."
                if row["reason"] == "reviewable_managed_draft" else "Saved processing evidence requires attention; inspect the job for details.")
        data["attention"]["jobs"] = {"items": [_project("attention", row, now, meta) for row in (attention or [])[:50]],
            "available": attention is not None, "truncated": len(attention or []) > 50, "scope": "all_jobs",
            "href": "/monitoring/api/jobs"}
        where, params = ["ingested_at <= %s"], [page["as_of"]]
        for key in ("from", "to"):
            if key in filters:
                where.append("occurred_at " + (">=" if key == "from" else "<") + " %s")
                params.append(filters[key])
        for key, value in (history | {"outcome": "failure"}).items():
            if key in ("from", "to"):
                continue
            field = {"source_id": "envelope->'references'->>'source_id'", "job_id": "envelope->'references'->>'job_id'", "retry_state": "envelope->'retry'->>'state'"}.get(key, "envelope->>'" + key + "'")
            where.append(field + " = %s")
            params.append(value)
        counts = _query(conn, "SELECT count(*) AS failures FROM newsletter_monitoring_events WHERE " + " AND ".join(where), params, meta=meta, component="events")
        backlog = _query(conn, "SELECT count(*) AS backlog FROM newsletter_jobs WHERE status IN ('pending','processing','failed')", meta=meta, component="jobs")
        data["counts"] = [
            {"name": "failure_occurrences", "value": counts[0]["failures"] if counts else None, "unit": "occurrence", "basis": "history", "range": meta["range"],
             "href": "/monitoring/api/events?" + urlencode(history | {"outcome": "failure"})},
            {"name": "backlog", "value": backlog[0]["backlog"] if backlog else None, "unit": "article", "basis": "current", "as_of": _stamp(now), "range": {"from": None, "to": None}, "scope": "all_jobs",
             "href": "/monitoring/api/jobs?live_only=true"}]
        # Canonical activity is separate from operational occurrences. A delivery
        # acknowledgement deliberately does not count as a currently live draft.
        for name, table, count, predicate, timestamp, unit, basis in (
            ("captured_articles", "newsletter_events", "count(DISTINCT job_id)", "event='capture_saved'", "created_at", "article", "history"),
            ("generated_articles", "newsletter_stories", "count(*)", "true", "created_at", "article", "history"),
            ("draft_delivery_acknowledgements", "newsletter_publications", "count(*)", "ghost_status='draft' AND delivered_at IS NOT NULL", "delivered_at", "article", "history"),
            ("active_incidents", "newsletter_monitoring_incidents", "count(*)", "lifecycle='active'", "last_occurred_at", "incident", "current"),
            ("recovered_incidents", "newsletter_monitoring_incidents", "count(*)", "lifecycle='recovered'", "recovered_at", "incident", "history")):
            conditions, arguments = [predicate], []
            if basis == "history":
                for key in ("from", "to"):
                    if key in filters:
                        conditions.append(timestamp + (" >= %s" if key == "from" else " < %s"))
                        arguments.append(filters[key])
            rows = _query(conn, f"SELECT {count} AS n FROM {table} WHERE " + " AND ".join(conditions), arguments, meta=meta, component=name)
            target, subset = {
                "captured_articles": ("jobs", {"activity": "captured"}),
                "generated_articles": ("jobs", {"activity": "generated"}),
                "draft_delivery_acknowledgements": ("jobs", {"activity": "draft_delivery"}),
                "active_incidents": ("incidents", {"lifecycle": "active"}),
                "recovered_incidents": ("incidents", {"lifecycle": "recovered"}),
            }[name]
            if basis == "history":
                subset.update({k: v for k, v in filters.items() if k in ("from", "to")})
            data["counts"].append({"name": name, "value": rows[0]["n"] if rows else None, "unit": unit,
                "basis": basis, "as_of": _stamp(now), "range": meta["range"] if basis == "history" else {"from": None, "to": None},
                "scope": "all_records", "href": "/monitoring/api/" + target + "?" + urlencode(subset)})
    else:
        data = _list(conn, resource, filters, page, limit, meta, now, str(record_id) if record_id is not None else None)
        if record_id is not None:
            if data.get("available") is False:
                data = None
            elif not data["items"]:
                _fail(404, "not_found")
            else:
                data = data["items"][0]
                if resource == "jobs":
                    data = _job_detail(conn, data, meta, now)
                elif resource == "sources":
                    data["jobs_href"] = "/monitoring/api/jobs?source_id=" + data["id"]
                    data["events_href"] = "/monitoring/api/events?source_id=" + data["id"]
                elif resource == "incidents":
                    for target in ("alerts", "events"):
                        subset = {"incident_id": str(record_id)}
                        data[target] = _list(conn, target, subset, _cursor(target, subset, None, now), 50, meta, now)
    meta["current_state_as_of"] = _stamp(now)
    meta["pagination"] = "retained_events_watermark" if resource == "events" else "live_not_snapshot"
    return {"data": data, "meta": meta}


class PrivateRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def private(request):
            try:
                # Also protects unknown API paths and errors before parameter parsing.
                from starlette.concurrency import run_in_threadpool
                await run_in_threadpool(authorize_monitoring, request)
                response = await handler(request)
            except HTTPException as exc:
                meta = _meta(datetime.now(timezone.utc), {})
                _error(meta, "monitoring_api", exc.detail)
                response = JSONResponse({"data": None, "meta": meta, "error": exc.detail}, status_code=exc.status_code)
            except psycopg.Error:
                meta = _meta(datetime.now(timezone.utc), {})
                _error(meta, "postgres", "database_unavailable")
                response = JSONResponse({"data": None, "meta": meta}, status_code=503)
            except RequestValidationError:
                meta = _meta(datetime.now(timezone.utc), {})
                _error(meta, "monitoring_api", "invalid_request")
                response = JSONResponse({"data": None, "meta": meta}, status_code=422)
            except Exception:
                meta = _meta(datetime.now(timezone.utc), {})
                _error(meta, "monitoring_api", "read_unavailable")
                response = JSONResponse({"data": None, "meta": meta}, status_code=500)
            response.headers.update(PRIVATE)
            return response
        return private


router = APIRouter(prefix="/monitoring/api", route_class=PrivateRoute)


@router.get("/auth")
def auth():
    return Response(status_code=204, headers=PRIVATE)


TELEMETRY_ROUTES = {"/monitoring/", "/monitoring/incidents", "/monitoring/incidents/:id",
    "/monitoring/sources", "/monitoring/sources/:id", "/monitoring/jobs", "/monitoring/jobs/:id", "/monitoring/services",
    *('/monitoring/api/' + name for name in ("overview", *RESOURCES, *(name + "/:id" for name in RESOURCES)))}


@router.post("/telemetry")
async def telemetry(request: Request):
    origin = os.getenv("MONITORING_PUBLIC_ORIGIN", "")
    parsed = urlsplit(origin)
    if (not origin or parsed.scheme not in ("https", "http") or not parsed.netloc
            or parsed.path or parsed.query or parsed.fragment or parsed.username
            or (parsed.scheme == "http" and os.getenv("MONITORING_ENVIRONMENT") != "epinews-smoke")):
        _fail(503, "telemetry_origin_unavailable")
    if request.headers.get("origin") != origin or request.headers.get("sec-fetch-site", "same-origin") != "same-origin":
        _fail(403, "same_origin_required")
    if request.headers.get("content-type", "").split(";", 1)[0].lower() != "application/json":
        _fail(422, "json_required")
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > 4096:
            _fail(413, "telemetry_too_large")
    try:
        value = json.loads(body)
        if not isinstance(value, dict) or set(value) != {"event_id", "occurred_at", "kind", "code", "route", "request_id"}:
            raise ValueError()
        event_id = str(UUID(value["event_id"]))
        if (value["kind"] not in ("unhandled", "render", "request") or value["route"] not in TELEMETRY_ROUTES
                or not isinstance(value["code"], str) or not TOKEN.fullmatch(value["code"])
                or (value["request_id"] is not None and (not isinstance(value["request_id"], str) or not TOKEN.fullmatch(value["request_id"])))):
            raise ValueError()
        occurred = _date(value["occurred_at"])
        now = datetime.now(timezone.utc)
        if occurred > now + timedelta(seconds=30):
            raise ValueError()
        event = validate_event({"schema_version": 1, "event_id": event_id, "occurred_at": _stamp(occurred),
            "component": "dashboard", "operation": value["kind"], "operation_id": event_id, "attempt_id": event_id,
            "kind": "outcome", "outcome": "failure", "severity": "error", "code": value["code"],
            "summary": "Dashboard " + value["kind"] + " failed.", "scope": {"kind": "request", "id": event_id},
            "instance_id": "owner-browser", "version": None,
            "references": {"request_id": value["request_id"]},
            "retry": {"state": "none", "attempt": None, "next_at": None}, "detail": {}})
    except (ValueError, TypeError, KeyError, AttributeError):
        _fail(422, "invalid_telemetry")
    from starlette.concurrency import run_in_threadpool
    outcome = await run_in_threadpool(record_event, event)
    if outcome not in ("persisted", "duplicate", "logged"):
        _fail(503, "telemetry_unavailable")
    return JSONResponse({"event_id": event_id, "durability": "persisted" if outcome == "duplicate" else outcome}, status_code=202)


@router.get("/{resource}")
@router.get("/{resource}/{record_id:path}")
def read_api(request: Request, resource: str, record_id: str | None = None):
    pairs = request.query_params.multi_items()
    if len({key for key, _ in pairs}) != len(pairs):
        _fail(422, "duplicate_parameter")
    params = dict(pairs)
    cursor = params.pop("cursor", None)
    try:
        limit = int(params.pop("limit", "50"))
    except ValueError:
        _fail(422, "invalid_limit")
    # Validate before opening a database connection, including unknown API paths.
    _filters(params)
    if resource not in (*RESOURCES, "overview") or (resource == "overview" and record_id is not None):
        _fail(404, "not_found")
    with connect() as conn, conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY")
        conn.execute("SET LOCAL statement_timeout = '5s'")
        result = read_monitoring(conn, resource, record_id=record_id, filters=params, cursor=cursor, limit=limit)
    return JSONResponse(jsonable_encoder(result), headers=PRIVATE)


@router.api_route("", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
@router.api_route("/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
def reject_route(request: Request, path: str = ""):
    _fail(404 if request.method == "GET" else 405, "not_found" if request.method == "GET" else "method_not_allowed")
