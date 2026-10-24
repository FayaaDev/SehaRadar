import hmac
import logging
import os
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import UUID, uuid4

import httpx
import psycopg
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Path, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StrictBool, StringConstraints, field_validator
from starlette.concurrency import run_in_threadpool
from starlette.middleware.errors import ServerErrorMiddleware

from newsletter.db import (ACQUISITION_FAILURES, ACQUISITION_POLICY, MAX_GENERATION_ATTEMPTS,
                           MAX_PREPARATION_FAILURES, connect, initialize, preparation_failures, record_event)
from newsletter.services import (ServiceError, approval_required, cd_request, llm_configured, public_url,
                                 sync_sources)
from newsletter.digest import WEEKDAYS, build_digest, epi_system, newsroom_timezone, scheduled_weekday
from newsletter.publication import configuration_error, enabled, release_assessment_holds
from newsletter.screening import embedding_configuration, relevance_configuration
from newsletter.social import social_error, targets
from newsletter import assessment, draft_actions, editorial_memory, source_assessment
from newsletter.preferences import preference_tier
from newsletter.feedback import current_feedback, feedback_state, write_feedback
from newsletter.telegram_feedback import router as telegram_router
from newsletter.fast_track import router as fast_track_router
from newsletter.monitoring import router as monitoring_router
from newsletter.monitoring_observations import observe
from newsletter import physical


@asynccontextmanager
async def lifespan(app):
    if os.getenv("EPINEWS_REQUIRE_AUTH", "false").lower() == "true" and not os.getenv("APP_TOKEN", "").strip():
        raise RuntimeError("APP_TOKEN is required when EPINEWS_REQUIRE_AUTH=true")
    initialize()
    yield


app = FastAPI(title="EpiNews", lifespan=lifespan)


class RequestObservations:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        # Generate locally: caller-controlled IDs cannot inject identities or credentials.
        request_id = str(uuid4())
        scope.setdefault("state", {})["request_id"] = request_id
        status = 500
        failed = False

        async def respond(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message = {**message, "headers": [
                    (key, value) for key, value in message.get("headers", [])
                    if key.lower() != b"x-request-id"
                ] + [(b"x-request-id", request_id.encode())]}
                if scope["path"].startswith("/api/public/weekly/") or (
                        scope["path"].startswith("/api/ghost/posts/") and "/print" in scope["path"]):
                    message["headers"] = [(key, value) for key, value in message["headers"]
                                          if key.lower() != b"cache-control"] + [(b"cache-control", b"private, no-store")]
            await send(message)

        try:
            await self.app(scope, receive, respond)
        except Exception:
            failed = True
            raise
        finally:
            if failed or status >= 400:
                route = getattr(scope.get("route"), "path", "unmatched")
                method = scope.get("method")
                method = method if method in {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE", "CONNECT"} else "OTHER"
                # Encode code-owned templates into the existing identity validator's alphabet.
                operation = method + ":" + quote(route, safe="")
                if len(operation) > 200:
                    operation = method + ":unmatched"
                if failed:
                    code = "request_unhandled"
                elif status in (401, 403):
                    code = "request_auth_denied"
                elif status >= 500:
                    code = "request_failed"
                else:
                    code = "request_rejected"
                try:
                    if route == "/monitoring/api/telemetry":
                        # A broken sink reports locally, never back into its own sink.
                        logging.getLogger(__name__).warning("monitoring_telemetry_request_failed")
                    else:
                        result = await run_in_threadpool(observe, "api", operation,
                            "failure" if failed or status >= 500 else "expected",
                            scope={"kind": "request", "id": request_id},
                            references={"request_id": request_id}, operation_id=request_id,
                            code=code, detail={"http_status": status})
                        if result == "dropped":
                            logging.getLogger(__name__).warning("monitoring_request_observation_dropped")
                except Exception:
                    # No exception text, traceback, request metadata or recursive observation.
                    try:
                        logging.getLogger(__name__).warning("monitoring_request_observation_failed")
                    except Exception:
                        pass


app.add_middleware(RequestObservations)


@app.exception_handler(Exception)
async def unhandled_error(request, exc):
    # Retain Starlette's default 500 body and its re-raise to the server.
    response = ServerErrorMiddleware(app).error_response(request, exc)
    response.headers["X-Request-ID"] = request.state.request_id
    if request.url.path.startswith("/api/public/weekly/"):
        response.headers["Cache-Control"] = "private, no-store"
    return response


def authorize(authorization: str | None = Header(default=None)):
    token = os.getenv("APP_TOKEN", "")
    if token and not hmac.compare_digest((authorization or "").encode(), ("Bearer " + token).encode()):
        raise HTTPException(401, "Bearer token required", headers={"WWW-Authenticate": "Bearer"})


api = APIRouter(prefix="/api", dependencies=[Depends(authorize)])


@app.exception_handler(ServiceError)
async def service_error(request, exc):
    return JSONResponse(status_code=502, content={"detail": str(exc)})


@app.exception_handler(psycopg.Error)
async def database_error(request, exc):
    if isinstance(exc, (psycopg.errors.UniqueViolation, psycopg.errors.ForeignKeyViolation)):
        return JSONResponse(status_code=409, content={"detail": "Conflicting name or referenced record"})
    return JSONResponse(status_code=503, content={"detail": "Database unavailable"})


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    # Pydantic's default response echoes invalid input (potentially credentials).
    return JSONResponse(status_code=422, content={"detail": "Invalid request payload or identifier"})


class ColumnInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: Annotated[str, StringConstraints(min_length=1, max_length=100)]
    description: Annotated[str, StringConstraints(max_length=2000)] = ""


class SourceInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    url: Annotated[str, StringConstraints(min_length=1, max_length=2048)]
    title: Annotated[str, StringConstraints(min_length=1, max_length=200)]

    @field_validator("url")
    @classmethod
    def validate_url(cls, value):
        return public_url(value)


class AssessmentRetryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID


class FeedbackInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: Literal["like", "ignore", "clear"]


GhostId = Annotated[str, StringConstraints(strict=True, pattern=r"^[0-9a-f]{24}$")]


class StaffFeedbackInput(FeedbackInput):
    ghost_staff_id: GhostId


def require_feedback_token():
    # This server-to-server route must fail closed even in optional-auth local mode.
    if not os.getenv("APP_TOKEN", "").strip():
        raise HTTPException(503, "Staff feedback authentication unavailable")


class SourcePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool


def require(row):
    if row is None:
        raise HTTPException(404, "Record not found")
    return row


@app.get("/health")
def health():
    with connect() as db:
        db.execute("SELECT 1")
    return {"status": "ok"}


@app.api_route("/api/staff/weekly", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"])
@app.api_route("/api/staff/weekly/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"])
def staff_weekly(path: str = ""):
    return JSONResponse({"detail": "Weekly staff workspace is retired"}, status_code=410,
                        headers={"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex, nofollow"})


@api.get("/status")
def status():
    with connect() as db:
        counts = dict.fromkeys(("pending", "processing", "failed", "complete", "skipped", "retired"), 0)
        for row in db.execute("SELECT status,count(*) AS count FROM newsletter_jobs GROUP BY status"):
            counts[row["status"]] = row["count"]
        state = db.execute("SELECT last_sync,sync_error,source_assessment_activated_at FROM newsletter_state WHERE id=1").fetchone()
        boundary = state.pop("source_assessment_activated_at")
        source_counts = dict.fromkeys(("not_assessed", "pending", "processing", "failed", "inconclusive", "complete"), 0)
        for row in db.execute("""SELECT COALESCE(a.status,'not_assessed') AS status,count(*) AS count
                FROM newsletter_jobs j LEFT JOIN LATERAL (SELECT status FROM newsletter_source_assessments
                    WHERE job_id=j.id ORDER BY id DESC LIMIT 1) a ON true
                WHERE j.assessment_policy=%s GROUP BY a.status""", (source_assessment.POLICY,)):
            source_counts[row["status"]] = row["count"]
        publication_counts = dict.fromkeys(("pending", "processing", "published", "failed", "blocked"), 0)
        for row in db.execute("SELECT status,count(*) AS count FROM newsletter_publications GROUP BY status"):
            publication_counts[row["status"]] = row["count"]
        activated = db.execute("SELECT publication_activated_at FROM newsletter_state WHERE id=1").fetchone()
        error = configuration_error()
        latest_error = db.execute("""SELECT error FROM newsletter_publications WHERE error IS NOT NULL
            ORDER BY available_at DESC LIMIT 1""").fetchone()
        review_counts = dict.fromkeys(("pending", "approved", "rejected"), 0)
        for row in db.execute("SELECT review_status,count(*) AS count FROM newsletter_stories GROUP BY review_status"):
            review_counts[row["review_status"]] = row["count"]
        publication = {"enabled": enabled(), "configured": error is None,
                       "activated_at": activated["publication_activated_at"], "counts": publication_counts,
                       "error": (error if enabled() else None) or (latest_error["error"] if latest_error else None)}
        weekday = scheduled_weekday()
        assessment_counts = dict.fromkeys(("not_assessed", "pending", "processing", "complete", "inconclusive", "unavailable", "outdated"), 0)
        for story in select_stories(db):
            if story["review_status"] == "pending" and story["assessment_policy"] != source_assessment.POLICY:
                assessment_counts[story["assessment"]["status"]] += 1
        assessment_activated = db.execute("SELECT assessment_activated_at FROM newsletter_state WHERE id=1").fetchone()
        return {"llm_configured": llm_configured(), "counts": counts, **state, "publication": publication,
                "assessment": {"enabled": assessment.enabled(),
                               "historical": True, "automatic_active": boundary is None,
                               "configured": assessment.configured_model() is not None and bool(os.getenv("TYPESAFE_API_KEY", "").strip()),
                               "model": assessment.configured_model(), "rubric_version": assessment.RUBRIC_VERSION,
                               "activated_at": assessment_activated["assessment_activated_at"], "counts": assessment_counts},
                "source_assessment": {"policy": source_assessment.POLICY, "activated_at": boundary,
                                      "enabled": source_assessment.enabled(),
                                      "configured": assessment.configured_model() is not None and bool(os.getenv("TYPESAFE_API_KEY", "").strip()),
                                      "model": assessment.configured_model(), "counts": source_counts,
                                      "legacy_automatic_held": boundary is not None},
                "review": {"required": approval_required(), "counts": review_counts},
                "newsletter": {"weekday": WEEKDAYS[weekday] if weekday is not None else None,
                               "epi_week_system": epi_system(), "timezone": newsroom_timezone().key},
                "screening": {"relevance": boundary is None and relevance_configuration() is not None,
                              "legacy_classifier_active": boundary is None,
                              "duplicates": embedding_configuration() is not None},
                "social": {"configured": False, "error": social_error(),
                           "targets": [] if social_error() else sorted({host for _, host in targets().values()})}}


@api.get("/columns")
def columns():
    with connect() as db:
        return db.execute("SELECT id,name,description FROM newsletter_columns ORDER BY id").fetchall()


@api.post("/columns", status_code=201)
def create_column(payload: ColumnInput):
    with connect() as db:
        return db.execute("INSERT INTO newsletter_columns(name,description) VALUES (%s,%s) RETURNING *",
                          (payload.name, payload.description)).fetchone()


@api.patch("/columns/{column_id}")
def edit_column(column_id: int, payload: ColumnInput):
    with connect() as db:
        return require(db.execute("UPDATE newsletter_columns SET name=%s,description=%s WHERE id=%s RETURNING *",
                                  (payload.name, payload.description, column_id)).fetchone())


@api.delete("/columns/{column_id}")
def delete_column(column_id: int):
    with connect() as db, db.transaction():
        # Serialize deletions, including the last-column check.
        db.execute("SELECT pg_advisory_xact_lock(710303)")
        require(db.execute("SELECT id FROM newsletter_columns WHERE id=%s FOR UPDATE", (column_id,)).fetchone())
        if db.execute("SELECT count(*) AS n FROM newsletter_columns").fetchone()["n"] <= 1:
            raise HTTPException(409, "At least one column is required")
        if db.execute("SELECT id FROM newsletter_stories WHERE column_id=%s LIMIT 1", (column_id,)).fetchone():
            raise HTTPException(409, "Move stories before deleting this column")
        db.execute("DELETE FROM newsletter_columns WHERE id=%s", (column_id,))
    return {"message": "Column deleted"}


@api.get("/sources")
def sources():
    with connect() as db:
        return db.execute("SELECT id,title,url,enabled,last_capture,error FROM newsletter_sources WHERE present ORDER BY title,id").fetchall()


@api.post("/sources", status_code=201)
def create_source(payload: SourceInput):
    with connect() as db:
        db.execute("SELECT pg_advisory_lock(710302)")
        with httpx.Client(timeout=30, follow_redirects=False) as client:
            response = cd_request(client, "POST", "", json={"url": payload.url, "title": payload.title,
                                  "fetch_backend": "html_requests", "time_between_check": {"hours": 24}})
            try:
                watch_id = UUID(response.json()["uuid"])
            except (ValueError, KeyError, TypeError):
                raise ServiceError("Invalid ChangeDetection create response; synchronize to import the watch") from None
        return db.execute("""INSERT INTO newsletter_sources(id,title,url) VALUES (%s,%s,%s)
            ON CONFLICT(id) DO UPDATE SET title=EXCLUDED.title,url=EXCLUDED.url,present=true
            RETURNING id,title,url,enabled,last_capture,error""",
                          (watch_id, payload.title, payload.url)).fetchone()


@api.patch("/sources/{source_id}")
def edit_source(source_id: UUID, payload: SourcePatch):
    with connect() as db:
        db.execute("SELECT pg_advisory_lock(710302)")
        require(db.execute("SELECT id FROM newsletter_sources WHERE id=%s AND present", (source_id,)).fetchone())
        with httpx.Client(timeout=30, follow_redirects=False) as client:
            cd_request(client, "PUT", f"/{source_id}", json={"paused": not payload.enabled})
        return db.execute("""UPDATE newsletter_sources SET enabled=%s WHERE id=%s
                          RETURNING id,title,url,enabled,last_capture,error""",
                          (payload.enabled, source_id)).fetchone()


@api.post("/sync")
def sync():
    # Manual synchronization checks every active source now, regardless of the daily cadence.
    return {"message": sync_sources(force=True)}


@api.get("/stories")
def stories(order: Literal["newest", "recommended"] = "newest"):
    with connect() as db:
        rows = select_stories(db, " ORDER BY s.created_at DESC,s.id DESC")
        if order == "recommended":
            rows.sort(key=lambda row: (
                not row["assessment"]["eligible"],
                preference_tier(row["assessment"]["preference"]) if row["assessment"]["eligible"] else 1,
                -(row["assessment"]["significance_score"] or 0) if row["assessment"]["eligible"] else 0,
                row["id"]))
        return rows


STORY_SELECT = """SELECT s.id,s.job_id,s.source_assessment_id,j.assessment_policy,s.column_id,s.headline,s.body,s.revision,s.review_status,s.reviewed_at,j.source_title,j.source_url,
    (SELECT json_build_object('event_id',f.id,'label',f.label,'created_at',f.created_at)
        FROM newsletter_feedback_events f WHERE f.story_id=s.id ORDER BY f.id DESC LIMIT 1) AS feedback,
    s.created_at,j.captured_at,j.source_published_at,p.status AS publication_status,p.ghost_id AS ghost_post_id,p.publication_url,
    p.ghost_status,p.image_url,p.assessment_hold_id,p.assessment_hold_reason,
    (SELECT COALESCE(json_agg(json_build_object('host',t.host,'status',d.status,'error',d.error,
        'delivered_at',d.delivered_at) ORDER BY t.host,d.target),'[]'::json)
     FROM newsletter_social_deliveries d JOIN newsletter_social_targets t ON t.target=d.target
     WHERE d.story_id=s.id) AS social,
    p.error AS publication_error,p.revision AS publication_revision,p.published_revision,
    j.duplicate_score,d.id AS duplicate_story_id,d.headline AS duplicate_headline,
    a.id AS assessment_id,a.story_revision,a.model AS assessment_model,a.rubric_version,
    a.status AS assessment_status,a.eligible AS assessment_eligible,a.fidelity_verdict,a.fidelity_confidence,
    a.evidence_score,a.significance_score,a.updates_score,a.overall_score,
    a.created_at AS assessment_created_at,a.completed_at,a.attempts AS assessment_attempts,
    a.available_at AS assessment_available_at,a.error AS assessment_error,
    a.context AS assessment_context,a.result AS assessment_result,a.request_id AS assessment_request_id,
    a.inconclusive_attempts,a.reason_code,
    (p.ghost_status='draft' AND p.ghost_id IS NULL AND p.published_revision=0 AND NOT p.mutation_pending) AS draft_pending
    FROM newsletter_stories s JOIN newsletter_jobs j ON j.id=s.job_id
    LEFT JOIN newsletter_publications p ON p.story_id=s.id
    LEFT JOIN newsletter_stories d ON d.job_id=j.duplicate_of_job
    LEFT JOIN LATERAL (SELECT * FROM newsletter_assessments WHERE story_id=s.id
        AND (%s::bigint IS NULL OR id=%s)
        ORDER BY (story_revision=s.revision AND model=%s AND rubric_version=%s
            AND context->'preferences'->>'semantics_version'=%s) DESC NULLS LAST,
         (context->>'automatic' IS DISTINCT FROM 'true') DESC,
         created_at DESC,id DESC LIMIT 1) a ON true"""


def select_stories(db, suffix="", params=(), *, assessment_id=None):
    model = assessment.configured_model()
    rows = db.execute(STORY_SELECT + suffix,
                      (assessment_id, assessment_id, model, assessment.RUBRIC_VERSION,
                       assessment.COVERAGE_VERSION, *params)).fetchall()
    for row in rows:
        context = row.pop("assessment_context") or {}
        result = row.pop("assessment_result") or {}
        current = (row["story_revision"] == row["revision"] and row["assessment_model"] == model
                   and row["rubric_version"] == assessment.RUBRIC_VERSION
                   and context.get("preferences", {}).get("semantics_version") == assessment.COVERAGE_VERSION)
        if row["assessment_id"] is None:
            state = "not_assessed"
        elif not current:
            state = "outdated"
        elif row["assessment_status"] == "failed":
            state = "unavailable"
        else:
            state = row["assessment_status"]
        draft_pending = row.pop("draft_pending")
        eligible = bool(current and (row["review_status"] == "pending" or
                        (row["review_status"] == "approved" and draft_pending)) and state == "complete"
                        and row["assessment_eligible"] and row["fidelity_verdict"] == "draftable"
                        and row["fidelity_confidence"] >= assessment.MIN_FIDELITY_CONFIDENCE)
        fields = {name: row.pop(key) for name, key in (
            ("id", "assessment_id"), ("story_revision", "story_revision"), ("model", "assessment_model"),
            ("rubric_version", "rubric_version"), ("fidelity_verdict", "fidelity_verdict"),
            ("fidelity_confidence", "fidelity_confidence"), ("evidence_score", "evidence_score"),
            ("significance_score", "significance_score"), ("updates_score", "updates_score"),
            ("overall_score", "overall_score"), ("created_at", "assessment_created_at"),
            ("completed_at", "completed_at"), ("attempts", "assessment_attempts"),
             ("available_at", "assessment_available_at"), ("error", "assessment_error"),
             ("request_id", "assessment_request_id"), ("inconclusive_attempts", "inconclusive_attempts"),
             ("reason_code", "reason_code"))}
        row.pop("assessment_status")
        stored_eligible = row.pop("assessment_eligible")
        coverage = assessment.coverage_status({"rubric_version": fields["rubric_version"],
                                               "context": context, "result": result})
        for key in ("coverage_ready", "coverage_withheld"):
            coverage[key] = bool(current and state == "complete" and coverage[key])
        terminal = bool(current and (fields["inconclusive_attempts"] or 0) >= assessment.MAX_INCONCLUSIVE_ATTEMPTS)
        outcome = None
        if result:
            outcome = "eligible" if stored_eligible else "ineligible"
            if fields["fidelity_confidence"] is not None and fields["fidelity_confidence"] < assessment.MIN_FIDELITY_CONFIDENCE:
                outcome = "inconclusive"
        row["assessment"] = {"status": state, "eligible": eligible, **fields, **coverage,
                              "preference": result.get("preference"), "result": result or None,
                              "terminal_hold": terminal, "outcome": outcome,
                              "retry_pending": bool(current and not terminal and state in
                                                    ("pending", "unavailable", "inconclusive")),
                               "history": assessment.evaluation_history(db, fields["id"]) if fields["id"] else []}
        if row["assessment_policy"] == source_assessment.POLICY:
            source = source_assessment_view(db, row["job_id"])
            result = source.get("result") or {}
            # Retain legacy keys for consumers/sorting, without implying a significance gate.
            row["assessment"] = {**dict.fromkeys(fields), **source,
                "eligible": bool(source["eligible"] and source["id"] == row["source_assessment_id"]),
                "preference": result.get("preference"), "outcome": result.get("outcome"),
                "coverage_ready": source["status"] == "complete",
                "coverage_withheld": result.get("outcome") == "withheld",
                "significance_gate": False}
    return rows


@api.post("/stories/{story_id}/feedback")
def story_feedback(story_id: Annotated[int, Path(gt=0, le=9223372036854775807)], payload: FeedbackInput):
    with connect() as db, db.transaction():
        require(write_feedback(db, story_id, payload.label))
        return select_stories(db, " WHERE s.id=%s", (story_id,))[0]


@api.get("/ghost/posts/{ghost_post_id}/feedback", dependencies=[Depends(require_feedback_token)])
def staff_feedback(ghost_post_id: GhostId):
    with connect() as db:
        publication = require(db.execute("SELECT story_id FROM newsletter_publications WHERE ghost_id=%s",
                                         (ghost_post_id,)).fetchone())
        return JSONResponse({**current_feedback(db, publication["story_id"]),
                             "action": draft_actions.stored_result(db, ghost_post_id)},
                            headers={"Cache-Control": "private, no-store"})


@api.post("/ghost/posts/{ghost_post_id}/feedback", dependencies=[Depends(require_feedback_token)])
def save_staff_feedback(ghost_post_id: GhostId, payload: StaffFeedbackInput):
    # Ghost verifies the session, edit permission and staff identity before forwarding.
    with connect() as db:
        db.execute("SELECT pg_advisory_lock(710301)")
        publication = require(db.execute("SELECT story_id FROM newsletter_publications WHERE ghost_id=%s",
                                          (ghost_post_id,)).fetchone())
        action = {"like": "publish", "ignore": "delete", "clear": None}[payload.label]
        previous = draft_actions.previous_action(db, ghost_post_id, action)
        if previous:
            event = db.execute("SELECT label,id AS event_id FROM newsletter_feedback_events WHERE id=%s",
                               (previous["event_id"],)).fetchone()
            return JSONResponse({**feedback_state(event), "action": draft_actions.perform(db, previous)},
                                headers={"Cache-Control": "private, no-store"})
        post = draft_actions.current_draft(ghost_post_id)
        with db.transaction():
            event = require(write_feedback(db, publication["story_id"], payload.label,
                                           ghost_staff_id=payload.ghost_staff_id))
            row = (draft_actions.persist_intent(db, ghost_post_id, event["event_id"], action)
                   if payload.label != "clear" else None)
        state = {**feedback_state(event), "action": draft_actions.perform(db, row, post) if row else None}
    return JSONResponse(state, headers={"Cache-Control": "private, no-store"})


def require_editorial_memory_token():
    if not os.getenv("APP_TOKEN", "").strip():
        raise HTTPException(503, "Editorial memory authentication unavailable")


@api.get("/preferences/editorial-memory", dependencies=[Depends(require_editorial_memory_token)])
def inspect_editorial_memory():
    with connect() as db:
        state = editorial_memory.memory_status(db)
        memory = (editorial_memory.memory_context(db, version_id=state["version_id"])
                  if state["version_id"] is not None else None)
    return JSONResponse({**state, "memory": memory,
                         "character_count": len(memory["content"]) if memory else 0,
                         "max_characters": editorial_memory.MAX_CHARACTERS,
                         "rebuild_days": editorial_memory.REBUILD_DAYS},
                        headers={"Cache-Control": "private, no-store"})


@api.post("/preferences/editorial-memory/rebuild", dependencies=[Depends(require_editorial_memory_token)])
def rebuild_editorial_memory():
    with connect() as db, db.transaction():
        requested = editorial_memory.request_rebuild(db)
    return JSONResponse({**requested, "pending": True}, status_code=202,
                        headers={"Cache-Control": "private, no-store"})


@api.get("/preferences/calibration")
def preference_calibration():
    with connect() as db:
        rows = db.execute("""SELECT * FROM (SELECT DISTINCT ON (story_id)
            story_id,label,created_at,prelabel_prediction FROM newsletter_feedback_events
            WHERE label<>'clear' ORDER BY story_id,id) first_labels""").fetchall()
    def counts():
        return {"labelled": 0, "predicted": 0, "confident": 0, "agreement": 0,
                "false_favour": 0, "false_downrank": 0, "neutral": 0}
    total, breakdown, weekly = counts(), {}, {}
    timezone = newsroom_timezone()
    for row in rows:
        date = row["created_at"].astimezone(timezone).date()
        week_start = (date - timedelta(days=date.weekday())).isoformat()
        week = weekly.setdefault(week_start, counts())
        for bucket in (total, week):
            bucket["labelled"] += 1
        prediction = row["prelabel_prediction"]
        if not prediction:
            continue
        key = (prediction["model"], prediction["rubric_version"])
        group = breakdown.setdefault(key, counts())
        group["labelled"] += 1
        preference = prediction["preference"]
        for bucket in (total, group, week):
            bucket["predicted"] += 1
            if preference["choice"] == "neutral":
                bucket["neutral"] += 1
                continue
            if preference["confidence"] < 0.7:
                continue
            bucket["confident"] += 1
            expected = "favour" if row["label"] == "like" else "downrank"
            bucket["agreement"] += preference["choice"] == expected
            bucket["false_favour"] += preference["choice"] == "favour" and expected == "downrank"
            bucket["false_downrank"] += preference["choice"] == "downrank" and expected == "favour"
    return {**total, "agreement_rate": total["agreement"] / total["confident"] if total["confident"] else None,
            "timezone": timezone.key,
            "weekly": [{"week_start": week_start, **value} for week_start, value in sorted(weekly.items())],
            "breakdown": [{"model": model, "rubric_version": rubric, **value}
                          for (model, rubric), value in sorted(breakdown.items())]}


@api.patch("/stories/{story_id}")
@api.post("/stories/{story_id}/approve")
@api.post("/stories/{story_id}/reject")
def retired_story_action():
    raise HTTPException(410, "Article editing and review belong to Ghost. The original generation snapshot is immutable.")


@api.post("/stories/{story_id}/assessment/retry")
def retry_story_assessment(story_id: Annotated[int, Path(gt=0, le=9223372036854775807)],
                           payload: AssessmentRetryInput | None = None):
    with connect() as db, db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(710301)")
        job = require(db.execute("""SELECT j.assessment_policy FROM newsletter_stories s
            JOIN newsletter_jobs j ON j.id=s.job_id WHERE s.id=%s""", (story_id,)).fetchone())
        if job["assessment_policy"] == source_assessment.POLICY:
            raise HTTPException(409, "Source-policy stories cannot use historical story reassessment; generated assessment identity is fixed")
        if payload is not None:
            original = db.execute("SELECT * FROM newsletter_assessments WHERE request_id=%s",
                                  (payload.request_id,)).fetchone()
            if original:
                if original["story_id"] != story_id:
                    raise HTTPException(409, "Assessment request identity already used")
                latest = select_stories(db, " WHERE s.id=%s", (story_id,))[0]
                response = select_stories(db, " WHERE s.id=%s", (story_id,), assessment_id=original["id"])[0]
                if latest["assessment"]["id"] != original["id"]:
                    response["assessment"].update(status="outdated", eligible=False,
                        terminal_hold=False, retry_pending=False, coverage_ready=False, coverage_withheld=False)
                return response
        story = require(db.execute("SELECT review_status FROM newsletter_stories WHERE id=%s FOR UPDATE",
                                   (story_id,)).fetchone())
        if story["review_status"] not in ("pending", "approved") or (story["review_status"] == "approved" and not db.execute("""SELECT 1 FROM newsletter_publications
                WHERE story_id=%s AND ghost_status='draft' AND ghost_id IS NULL AND published_revision=0
                AND NOT mutation_pending""", (story_id,)).fetchone()):
            raise HTTPException(409, "Only pending snapshots or undelivered legacy drafts can be assessed")
        if not assessment.enabled() or assessment.configured_model() is None:
            raise HTTPException(409, "Assessment is disabled or its model is not configured")
        if payload is not None:
            try:
                if assessment.freeze_assessment(db, story_id, request_id=payload.request_id) is None:
                    raise HTTPException(409, "Only undelivered snapshots without uncertain Ghost writes can be assessed")
            except ValueError:
                raise HTTPException(409, "Assessment request identity already used") from None
        else:
            current = assessment.assessment_status(db, story_id)
            if current["status"] != "failed" or assessment.retry_assessment(db, current["id"]) is None:
                raise HTTPException(409, "Retry requires a failed current assessment; use a new request_id to reassess")
        return select_stories(db, " WHERE s.id=%s", (story_id,))[0]


@api.post("/stories/{story_id}/publication/retry")
def retry_publication(story_id: int):
    with connect() as db, db.transaction():
        release_assessment_holds(db, story_id)
        row = require(db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s FOR UPDATE", (story_id,)).fetchone())
        if row["status"] == "published":
            raise HTTPException(409, "Article handed off to Ghost; edit it in Ghost")
        if row["status"] == "processing":
            raise HTTPException(409, "Publication is processing; worker will recover an expired lease")
        if row["assessment_hold_id"] is not None and not (row["mutation_pending"] or row["ghost_id"] or row["published_revision"]):
            raise HTTPException(409, "Assessment hold requires a qualifying new request_id reassessment")
        # Never clear mutation_pending: retry is reconciliation, not another create.
        db.execute("""UPDATE newsletter_publications SET status='pending',available_at=now(),error=NULL
            WHERE story_id=%s""", (story_id,))
        job = db.execute("SELECT job_id FROM newsletter_stories WHERE id=%s", (story_id,)).fetchone()
        record_event(db, job["job_id"], "publication_retry_requested", attempt=row["attempts"],
                     revision=row["sent_revision"] if row["mutation_pending"] else row["revision"])
    return {"message": "Publication queued for retry"}


@api.post("/stories/{story_id}/social")
def send_social(story_id: int):
    raise HTTPException(410, "Individual articles are private weekly approvals; social sending is retired")


DIGEST_FIELDS = ("id,week_start,epi_year,epi_week,epi_system,status,title,story_count,ghost_id,ghost_url,"
                 "attempts,error,created_at,updated_at")


@api.get("/digests")
def digests():
    with connect() as db:
        return db.execute(f"SELECT {DIGEST_FIELDS} FROM newsletter_digests ORDER BY week_start DESC LIMIT 52").fetchall()


@api.post("/digests")
def prepare_digest():
    """Prepare or resume this week's newsletter draft in Ghost."""
    row = build_digest()
    return {key: row[key] for key in DIGEST_FIELDS.split(",")}


@api.get("/jobs")
def jobs():
    with connect() as db:
        return db.execute("""SELECT j.id,j.source_title,j.source_url,j.status,j.attempts,j.error,j.created_at,j.relevance,
            j.acquisition_policy,j.acquisition_phase,j.acquisition_attempts,j.acquisition_cycle_attempts,
            j.acquisition_failure_code,j.acquisition_method,j.available_at,
            j.assessment_policy,a.id AS source_assessment_id,a.status AS source_assessment_status,
            a.reason_code AS source_assessment_reason,a.result->>'outcome' AS source_assessment_outcome,
            (j.source_id IS NOT NULL AND j.assessment_policy IS NULL AND EXISTS (SELECT 1
                FROM newsletter_state WHERE id=1 AND source_assessment_activated_at IS NOT NULL)) AS legacy_held
            FROM newsletter_jobs j LEFT JOIN LATERAL (SELECT id,status,reason_code,result
                FROM newsletter_source_assessments WHERE job_id=j.id ORDER BY id DESC LIMIT 1) a ON true
            ORDER BY j.id DESC""").fetchall()


def source_assessment_view(db, job_id):
    current = source_assessment.status(db, job_id)
    history = db.execute("""SELECT a.id AS assessment_id,a.request_id,a.policy,a.model,a.automatic,
        h.attempt,h.claimed_at,h.completed_at,h.outcome,h.reason_code,h.result,
        h.diagnostics FROM newsletter_source_assessments a JOIN newsletter_source_assessment_attempts h
            ON h.assessment_id=a.id WHERE a.job_id=%s ORDER BY a.id,h.attempt""", (job_id,)).fetchall()
    for attempt in history:
        diagnostics = attempt["diagnostics"]
        attempt["diagnostics"] = {key: diagnostics.get(key) for key in (
            "assessment_id", "job_id", "attempt", "configured_model", "returned_model",
            "http_status", "content_type", "request_id", "timestamp", "duration_ms", "body_bytes",
            "truncated", "reason_code", "provider_reason_code")}
    return {"job_id": job_id, **current, "history": history}


@api.get("/jobs/{job_id}/assessment", dependencies=[Depends(require_editorial_memory_token)])
def job_assessment(job_id: Annotated[int, Path(gt=0, le=9223372036854775807)]):
    with connect() as db:
        require(db.execute("SELECT id FROM newsletter_jobs WHERE id=%s", (job_id,)).fetchone())
        return source_assessment_view(db, job_id)


@api.post("/jobs/{job_id}/assessment/retry", dependencies=[Depends(require_editorial_memory_token)])
def retry_source_assessment(job_id: Annotated[int, Path(gt=0, le=9223372036854775807)],
                            payload: AssessmentRetryInput | None = None):
    with connect() as db, db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(710301)")
        job = require(db.execute("SELECT * FROM newsletter_jobs WHERE id=%s FOR UPDATE", (job_id,)).fetchone())
        original = None
        if payload is not None:
            original = db.execute("SELECT id,job_id,request_id FROM newsletter_source_assessments WHERE request_id=%s",
                                  (payload.request_id,)).fetchone()
            if original and original["job_id"] != job_id:
                raise HTTPException(409, "Assessment request identity already used")
        if original is None:
            if job["assessment_policy"] != source_assessment.POLICY:
                raise HTTPException(409, "Only prospective source-policy jobs can be assessed; no historical migration")
            if db.execute("SELECT id FROM newsletter_stories WHERE job_id=%s", (job_id,)).fetchone():
                raise HTTPException(409, "Generated story assessment identity is fixed; new reassessment could strand its bound draft")
            if not source_assessment.enabled() or source_assessment.configured_model() is None:
                raise HTTPException(409, "Assessment is disabled or its model is not configured")
            if payload is not None:
                try:
                    original = source_assessment.reassess(db, job_id, payload.request_id)
                except ValueError:
                    raise HTTPException(409, "Assessment request identity already used") from None
                except source_assessment.SourceAssessmentError as exc:
                    raise HTTPException(409, str(exc)) from None
            else:
                current = source_assessment.status(db, job_id)
                original = source_assessment.retry(db, current["id"]) if current["id"] else None
            if original is None:
                raise HTTPException(409, "Retry requires a failed current assessment; new request_id requires a captured, non-retired source job")
        return {**source_assessment_view(db, job_id), "requested_assessment_id": original["id"],
                "requested_request_id": original["request_id"]}


def require_acquisition_token():
    if not os.getenv("APP_TOKEN", "").strip():
        raise HTTPException(503, "Acquisition recovery authentication unavailable")


@api.post("/jobs/{job_id}/acquisition/retry", dependencies=[Depends(require_acquisition_token)])
def retry_acquisition(job_id: Annotated[int, Path(gt=0, le=9223372036854775807)],
                      payload: AssessmentRetryInput):
    with connect() as db, db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(710301)")
        job = require(db.execute("SELECT * FROM newsletter_jobs WHERE id=%s FOR UPDATE", (job_id,)).fetchone())
        original = db.execute("SELECT * FROM newsletter_acquisition_recoveries WHERE request_id=%s",
                              (payload.request_id,)).fetchone()
        if original:
            if original["job_id"] != job_id:
                raise HTTPException(409, "Acquisition recovery request identity already used")
            return {"job_id": job_id, "request_id": payload.request_id, "status": job["status"],
                    "acquisition_attempts": job["acquisition_attempts"]}
        eligible = (job["acquisition_policy"] == ACQUISITION_POLICY and job["status"] == "retired"
                    and job["acquisition_phase"] == "acquisition" and job["attempts"] == 0
                    and job["article_captured_at"] is None and job["captured_at"] is None
                    and not job["raw_content"] and job["acquisition_failure_code"] in ACQUISITION_FAILURES
                    and job["source_id"] is None and job["acquisition_method"] is None)
        if (not eligible or not db.execute("""SELECT 1 FROM newsletter_fast_track WHERE job_id=%s
                AND policy='telegram-source-v1'""", (job_id,)).fetchone()
                or db.execute("SELECT 1 FROM newsletter_stories WHERE job_id=%s", (job_id,)).fetchone()
                or db.execute("""SELECT 1 FROM newsletter_events WHERE job_id=%s
                    AND event IN ('generation_started','llm_started','generation_completed','publication_queued',
                        'publication_write_started','publication_published')""", (job_id,)).fetchone()
                or not db.execute("""SELECT 1 FROM newsletter_events WHERE job_id=%s
                    AND event='acquisition_retired' AND attempt=%s AND detail=%s""",
                    (job_id, job["acquisition_attempts"], job["acquisition_failure_code"])).fetchone()):
            raise HTTPException(409, "Only recorded acquisition failures without capture or generation history can be recovered")
        db.execute("""INSERT INTO newsletter_acquisition_recoveries
            (request_id,job_id,acquisition_attempts,failure_code) VALUES (%s,%s,%s,%s)""",
            (payload.request_id, job_id, job["acquisition_attempts"], job["acquisition_failure_code"]))
        db.execute("""UPDATE newsletter_jobs SET status='pending',acquisition_cycle_attempts=0,
            available_at=clock_timestamp(),claim_token=NULL,lease_until=NULL WHERE id=%s""", (job_id,))
        record_event(db, job_id, "acquisition_recovery_requested", attempt=job["acquisition_attempts"],
                     detail=job["acquisition_failure_code"])
        return {"job_id": job_id, "request_id": payload.request_id, "status": "pending",
                "acquisition_attempts": job["acquisition_attempts"]}


@api.post("/jobs/{job_id}/retry")
def retry(job_id: int):
    with connect() as db, db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(710301)")
        job = require(db.execute("SELECT status,lease_until,attempts,source_id,assessment_policy,acquisition_policy,article_captured_at FROM newsletter_jobs WHERE id=%s FOR UPDATE", (job_id,)).fetchone())
        if job["acquisition_policy"] == ACQUISITION_POLICY and job["article_captured_at"] is None:
            raise HTTPException(409, "Acquisition retries use their own bounded cycle and acquisition recovery endpoint")
        if job["source_id"] is not None and job["assessment_policy"] is None and db.execute("""SELECT 1
                FROM newsletter_state WHERE id=1 AND source_assessment_activated_at IS NOT NULL""").fetchone():
            raise HTTPException(409, "Legacy automatic jobs are held after source-policy cutover; retry cannot migrate them")
        if job["status"] == "complete":
            raise HTTPException(409, "Completed stories cannot be regenerated")
        if job["status"] == "retired" or job["attempts"] >= MAX_GENERATION_ATTEMPTS:
            raise HTTPException(409, "Job generation attempt limit reached; retired jobs cannot be retried")
        if job["assessment_policy"] == source_assessment.POLICY:
            if preparation_failures(db, job_id) >= MAX_PREPARATION_FAILURES:
                raise HTTPException(409, "Source preparation attempt limit reached; retry cannot reset its history")
            if job["status"] == "processing":
                raise HTTPException(409, "Source-policy claims must be settled by worker recovery before retry")
        # Retry preserves the recorded policy and never bypasses its assessment gate.
        updated = db.execute("""UPDATE newsletter_jobs SET status='pending',error=NULL,available_at=now(),
            claim_token=NULL,lease_until=NULL WHERE id=%s AND
            (status != 'processing' OR lease_until < now()) RETURNING id""", (job_id,)).fetchone()
        if not updated:
            raise HTTPException(409, "Job is currently processing")
        record_event(db, job_id, "generation_retry_requested", attempt=job["attempts"])
    return {"message": "Job queued for retry"}


@api.get("/jobs/{job_id}/events")
def job_events(job_id: int):
    with connect() as db:
        require(db.execute("SELECT id FROM newsletter_jobs WHERE id=%s", (job_id,)).fetchone())
        return db.execute("""SELECT id,created_at,event,attempt,revision,detail
            FROM newsletter_events WHERE job_id=%s ORDER BY id""", (job_id,)).fetchall()


api.include_router(physical.staff_router, dependencies=[Depends(require_feedback_token)])
app.include_router(api)
app.include_router(physical.public_router)
app.include_router(telegram_router)
app.include_router(fast_track_router)
app.include_router(monitoring_router)
