import hmac
import os
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid4

import httpx
import psycopg
from fastapi import APIRouter, Body, Depends, FastAPI, Header, HTTPException, Path
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StrictBool, StringConstraints, ValidationError, field_validator
from psycopg.types.json import Jsonb

from newsletter.db import connect, initialize, record_event
from newsletter.services import (ServiceError, StoryInput, approval_required, cd_request, llm_configured, public_url,
                                 sync_sources)
from newsletter.digest import WEEKDAYS, build_digest, epi_system, newsroom_timezone, scheduled_weekday
from newsletter.publication import configuration_error, enabled, ghost_only
from newsletter.screening import embedding_configuration, relevance_configuration
from newsletter.social import request_send, social_error, targets
from newsletter import assessment
from newsletter.preferences import preference_tier


@asynccontextmanager
async def lifespan(app):
    if os.getenv("NEWSROOM_REQUIRE_AUTH", "false").lower() == "true" and not os.getenv("APP_TOKEN", "").strip():
        raise RuntimeError("APP_TOKEN is required when NEWSROOM_REQUIRE_AUTH=true")
    initialize()
    yield


app = FastAPI(title="EpiNews", lifespan=lifespan)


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


class ApprovalInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["publish", "draft"] = "publish"


class SocialInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resend: StrictBool = False


class AssessmentRetryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID


class FeedbackInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: Literal["like", "ignore", "clear"]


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


@api.get("/status")
def status():
    with connect() as db:
        counts = dict.fromkeys(("pending", "processing", "failed", "complete", "skipped"), 0)
        for row in db.execute("SELECT status,count(*) AS count FROM newsletter_jobs GROUP BY status"):
            counts[row["status"]] = row["count"]
        state = db.execute("SELECT last_sync,sync_error FROM newsletter_state WHERE id=1").fetchone()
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
        assessment_counts = dict.fromkeys(("not_assessed", "pending", "processing", "complete", "unavailable", "outdated"), 0)
        for story in select_stories(db):
            if story["review_status"] == "pending":
                assessment_counts[story["assessment"]["status"]] += 1
        assessment_activated = db.execute("SELECT assessment_activated_at FROM newsletter_state WHERE id=1").fetchone()
        return {"llm_configured": llm_configured(), "counts": counts, **state, "publication": publication,
                "assessment": {"enabled": assessment.enabled(),
                               "configured": assessment.configured_model() is not None and bool(os.getenv("TYPESAFE_API_KEY", "").strip()),
                               "model": assessment.configured_model(), "rubric_version": assessment.RUBRIC_VERSION,
                               "activated_at": assessment_activated["assessment_activated_at"], "counts": assessment_counts},
                "review": {"required": approval_required(), "counts": review_counts},
                "newsletter": {"weekday": WEEKDAYS[weekday] if weekday is not None else None,
                               "epi_week_system": epi_system(), "timezone": newsroom_timezone().key},
                "screening": {"relevance": relevance_configuration() is not None,
                              "duplicates": embedding_configuration() is not None},
                "social": {"configured": not social_error() and bool(targets()), "error": social_error(),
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
                -(row["assessment"]["overall_score"] or 0) if row["assessment"]["eligible"] else 0,
                -(row["assessment"]["evidence_score"] or 0) if row["assessment"]["eligible"] else 0,
                -(row["assessment"]["significance_score"] or 0) if row["assessment"]["eligible"] else 0,
                row["id"]))
        return rows


STORY_SELECT = """SELECT s.id,s.job_id,s.column_id,s.headline,s.body,s.revision,s.review_status,s.reviewed_at,j.source_title,j.source_url,
    (SELECT json_build_object('event_id',f.id,'label',f.label,'created_at',f.created_at)
        FROM newsletter_feedback_events f WHERE f.story_id=s.id ORDER BY f.id DESC LIMIT 1) AS feedback,
    s.created_at,j.captured_at,j.source_published_at,p.status AS publication_status,p.ghost_id AS ghost_post_id,p.publication_url,
    p.ghost_status,p.image_url,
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
    a.result->'preference' AS assessment_preference
    FROM newsletter_stories s JOIN newsletter_jobs j ON j.id=s.job_id
    LEFT JOIN newsletter_publications p ON p.story_id=s.id
    LEFT JOIN newsletter_stories d ON d.job_id=j.duplicate_of_job
    LEFT JOIN LATERAL (SELECT * FROM newsletter_assessments WHERE story_id=s.id
        ORDER BY (story_revision=s.revision AND model=%s AND rubric_version=%s) DESC,
        created_at DESC,id DESC LIMIT 1) a ON true"""


def select_stories(db, suffix="", params=()):
    model = assessment.configured_model()
    rows = db.execute(STORY_SELECT + suffix, (model, assessment.RUBRIC_VERSION, *params)).fetchall()
    for row in rows:
        current = (row["story_revision"] == row["revision"] and row["assessment_model"] == model
                   and row["rubric_version"] == assessment.RUBRIC_VERSION)
        if row["assessment_id"] is None:
            state = "not_assessed"
        elif not current:
            state = "outdated"
        elif row["assessment_status"] == "failed":
            state = "unavailable"
        else:
            state = row["assessment_status"]
        eligible = bool(current and row["review_status"] == "pending" and state == "complete"
                        and row["assessment_eligible"] and row["fidelity_verdict"] == "supported"
                        and row["fidelity_confidence"] >= assessment.MIN_FIDELITY_CONFIDENCE)
        fields = {name: row.pop(key) for name, key in (
            ("id", "assessment_id"), ("story_revision", "story_revision"), ("model", "assessment_model"),
            ("rubric_version", "rubric_version"), ("fidelity_verdict", "fidelity_verdict"),
            ("fidelity_confidence", "fidelity_confidence"), ("evidence_score", "evidence_score"),
            ("significance_score", "significance_score"), ("updates_score", "updates_score"),
            ("overall_score", "overall_score"), ("created_at", "assessment_created_at"),
            ("completed_at", "completed_at"), ("attempts", "assessment_attempts"),
            ("available_at", "assessment_available_at"), ("error", "assessment_error"))}
        row.pop("assessment_status")
        row.pop("assessment_eligible")
        row["assessment"] = {"status": state, "eligible": eligible, **fields,
                             "preference": row.pop("assessment_preference")}
    return rows


@api.post("/stories/{story_id}/feedback")
def story_feedback(story_id: Annotated[int, Path(gt=0, le=9223372036854775807)], payload: FeedbackInput):
    with connect() as db, db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(710301)")
        story = require(db.execute("""SELECT s.*,j.source_title,j.source_url,j.captured_at,
            j.source_published_at FROM newsletter_stories s JOIN newsletter_jobs j ON j.id=s.job_id
            WHERE s.id=%s FOR UPDATE OF s""", (story_id,)).fetchone())
        first = db.execute("""SELECT prelabel_assessment_id,prelabel_prediction
            FROM newsletter_feedback_events WHERE story_id=%s ORDER BY id LIMIT 1""", (story_id,)).fetchone()
        prediction_id = prediction = None
        if first:
            prediction_id, prediction = first["prelabel_assessment_id"], first["prelabel_prediction"]
        else:
            # Freeze the current prediction identity before any feedback, even if unfinished.
            row = db.execute("""SELECT * FROM newsletter_assessments WHERE story_id=%s
                AND story_revision=%s AND model=%s AND rubric_version=%s
                ORDER BY created_at DESC,id DESC LIMIT 1 FOR SHARE""",
                (story_id, story["revision"], assessment.configured_model(), assessment.RUBRIC_VERSION)).fetchone()
            if row:
                prediction_id = row["id"]
                if row["status"] == "complete" and row["result"].get("preference"):
                    prediction = {"model": row["model"], "rubric_version": row["rubric_version"],
                                  "completed_at": row["completed_at"].isoformat(),
                                  "preference": row["result"]["preference"]}
        snapshot = {key: story[key] for key in
                    ("id", "revision", "headline", "body", "column_id", "review_status", "source_title", "source_url")}
        for key in ("created_at", "captured_at", "source_published_at"):
            snapshot[key] = story[key].isoformat() if story[key] is not None else None
        db.execute("""INSERT INTO newsletter_feedback_events
            (story_id,label,snapshot,prelabel_assessment_id,prelabel_prediction) VALUES (%s,%s,%s,%s,%s)""",
            (story_id, payload.label, Jsonb(snapshot), prediction_id, Jsonb(prediction) if prediction else None))
        return select_stories(db, " WHERE s.id=%s", (story_id,))[0]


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


def guard_snapshot_action(db, story):
    if ghost_only() or (story["review_status"] == "pending" and db.execute(
            "SELECT story_id FROM newsletter_publications WHERE story_id=%s", (story["id"],)).fetchone()):
        raise HTTPException(409, "Article editing and review belong to Ghost. The original generation snapshot is immutable.")


@api.patch("/stories/{story_id}")
def edit_story(story_id: int, payload: Annotated[dict | None, Body()] = None):
    """Editors may correct a story only while it awaits review; afterwards Ghost owns edits."""
    with connect() as db, db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(710301)")
        story = require(db.execute("SELECT * FROM newsletter_stories WHERE id=%s FOR UPDATE",
                                   (story_id,)).fetchone())
        guard_snapshot_action(db, story)
        # Review state decides first: delivered or decided stories are never edited here.
        if story["review_status"] != "pending":
            raise HTTPException(409, "Article editing belongs to Ghost. EpiNews retains the generation snapshot.")
        try:
            payload = StoryInput.model_validate(payload)
        except ValidationError:
            raise HTTPException(422, "Invalid request payload or identifier") from None
        if not db.execute("SELECT id FROM newsletter_columns WHERE id=%s", (payload.column_id,)).fetchone():
            raise HTTPException(422, "Invalid request payload or identifier")
        if (story["headline"], story["body"], story["column_id"]) != (payload.headline, payload.body, payload.column_id):
            db.execute("UPDATE newsletter_stories SET headline=%s,body=%s,column_id=%s,revision=revision+1 WHERE id=%s",
                       (payload.headline, payload.body, payload.column_id, story_id))
            if assessment.enabled() and assessment.configured_model() is not None:
                queued = assessment.freeze_assessment(db, story_id)
                if queued is None and db.execute("SELECT id FROM newsletter_assessments WHERE story_id=%s LIMIT 1",
                                                  (story_id,)).fetchone():
                    # Historical stories explicitly opted into assessment keep that intent after edits.
                    assessment.freeze_assessment(db, story_id, request_id=uuid4())
            record_event(db, story["job_id"], "story_edited")
        return select_stories(db, " WHERE s.id=%s", (story_id,))[0]


@api.post("/stories/{story_id}/assessment/retry")
def retry_story_assessment(story_id: Annotated[int, Path(gt=0, le=9223372036854775807)],
                           payload: AssessmentRetryInput | None = None):
    with connect() as db, db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(710301)")
        story = require(db.execute("SELECT review_status FROM newsletter_stories WHERE id=%s FOR UPDATE",
                                   (story_id,)).fetchone())
        if story["review_status"] != "pending":
            raise HTTPException(409, "Only stories awaiting review can be assessed")
        if not assessment.enabled() or assessment.configured_model() is None:
            raise HTTPException(409, "Assessment is disabled or its model is not configured")
        if payload is not None:
            try:
                assessment.freeze_assessment(db, story_id, request_id=payload.request_id)
            except ValueError:
                raise HTTPException(409, "Assessment request identity already used") from None
        else:
            current = assessment.assessment_status(db, story_id)
            if current["status"] != "failed" or assessment.retry_assessment(db, current["id"]) is None:
                raise HTTPException(409, "Retry requires a failed current assessment; use a new request_id to reassess")
        return select_stories(db, " WHERE s.id=%s", (story_id,))[0]


@api.post("/stories/{story_id}/approve")
def approve_story(story_id: int, payload: ApprovalInput | None = None):
    """Approval creates initial-delivery intent, once, for stories generated after activation.

    `publish` makes the Ghost post public on delivery; `draft` hands Ghost a draft
    for a final edit, published by an editor in Ghost.
    """
    ghost_status = "draft" if payload and payload.mode == "draft" else "published"
    with connect() as db, db.transaction():
        # Serialize with the publication activation boundary, as story completion does.
        db.execute("SELECT pg_advisory_xact_lock(710301)")
        story = require(db.execute("""SELECT id,job_id,review_status,created_at FROM newsletter_stories
            WHERE id=%s FOR UPDATE""", (story_id,)).fetchone())
        guard_snapshot_action(db, story)
        if story["review_status"] == "approved":
            raise HTTPException(409, "Story already approved")
        db.execute("""UPDATE newsletter_stories SET review_status='approved',reviewed_at=clock_timestamp()
            WHERE id=%s""", (story_id,))
        record_event(db, story["job_id"], "story_approved")
        queued = db.execute("""INSERT INTO newsletter_publications(story_id,integration_id,ghost_status)
            SELECT %s,%s,%s FROM newsletter_state WHERE id=1 AND publication_activated_at <= %s
            ON CONFLICT (story_id) DO NOTHING RETURNING revision""",
                            (story_id, uuid4(), ghost_status, story["created_at"])).fetchone()
        if queued:
            record_event(db, story["job_id"], "publication_queued", revision=queued["revision"])
    return {"message": "Story approved"}


@api.post("/stories/{story_id}/reject")
def reject_story(story_id: int):
    with connect() as db, db.transaction():
        story = require(db.execute("SELECT id,job_id,review_status FROM newsletter_stories WHERE id=%s FOR UPDATE",
                                   (story_id,)).fetchone())
        guard_snapshot_action(db, story)
        if story["review_status"] != "pending":
            raise HTTPException(409, "Only stories awaiting review can be rejected")
        db.execute("""UPDATE newsletter_stories SET review_status='rejected',reviewed_at=clock_timestamp()
            WHERE id=%s""", (story_id,))
        record_event(db, story["job_id"], "story_rejected")
    return {"message": "Story rejected"}


@api.post("/stories/{story_id}/publication/retry")
def retry_publication(story_id: int):
    with connect() as db, db.transaction():
        row = require(db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s FOR UPDATE", (story_id,)).fetchone())
        if row["status"] == "published":
            raise HTTPException(409, "Article handed off to Ghost; edit it in Ghost")
        if row["status"] == "processing":
            raise HTTPException(409, "Publication is processing; worker will recover an expired lease")
        # Never clear mutation_pending: retry is reconciliation, not another create.
        db.execute("""UPDATE newsletter_publications SET status='pending',available_at=now(),error=NULL
            WHERE story_id=%s""", (story_id,))
        job = db.execute("SELECT job_id FROM newsletter_stories WHERE id=%s", (story_id,)).fetchone()
        record_event(db, job["job_id"], "publication_retry_requested", attempt=row["attempts"],
                     revision=row["sent_revision"] if row["mutation_pending"] else row["revision"])
    return {"message": "Publication queued for retry"}


@api.post("/stories/{story_id}/social")
def send_social(story_id: int, payload: SocialInput | None = None):
    """Queue a published story for the social webhooks; the worker sends it. Resending needs explicit consent."""
    try:
        queued = request_send(story_id, resend=bool(payload and payload.resend))
    except LookupError as exc:
        raise HTTPException(409, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    return {"message": "Queued for social media", "targets": queued}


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
        return db.execute("""SELECT id,source_title,source_url,status,attempts,error,created_at,relevance
            FROM newsletter_jobs ORDER BY id DESC""").fetchall()


@api.post("/jobs/{job_id}/retry")
def retry(job_id: int):
    with connect() as db, db.transaction():
        job = require(db.execute("SELECT status,lease_until,attempts FROM newsletter_jobs WHERE id=%s FOR UPDATE", (job_id,)).fetchone())
        if job["status"] == "complete":
            raise HTTPException(409, "Completed stories cannot be regenerated")
        # Retrying a skipped article means "generate anyway": the relevance filter is bypassed.
        updated = db.execute("""UPDATE newsletter_jobs SET status='pending',error=NULL,available_at=now(),
            relevance_override=relevance_override OR status='skipped',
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


app.include_router(api)
