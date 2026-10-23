"""Manual Telegram source lane API contract (same scoped credential as votes).

POST /api/telegram/fast-track: JSON {bot_id: positive int,
telegram_user_id: positive int, telegram_chat_id: negative int,
message_id: positive int, url: HTTP(S) string, source_text?: string|null,
source_title?: string|null}. One request per URL; no callback.
The plugin verifies current human membership and ignores edits before submission.
GET /api/telegram/fast-track?bot_id=...&telegram_chat_id=...&message_id=...
returns {items: [...]}; all message results, or latest 100 when message_id is absent.
POST returns one item: {id, job_id, story_id, url, normalized_url, status,
error, publication_url}. Status: pending/processing/failed/retired/publishing/
uncertain/blocked/published. publication_url is set only after confirmed handoff.
401 wrong credential; 403 wrong chat; 409 message actor identity reused;
422 malformed input. Responses are private/no-store. Replays and repeated URLs
within the configured chat reuse the same job, including failed/deleted identities.
Normalization strips fragments, lowercases host/scheme and removes default ports;
path/query are preserved. Original URL and per-message actor provenance persist.
Policy is server-fixed telegram-source-v1, never accepted from the caller.
New jobs also freeze telegram-acquisition-v1; existing URL identities retain their policy.
GET/POST ?acquisition_version=1 adds phase, failure_code, retry_at (ISO or null),
and cumulative acquisition_attempts. Without negotiation the original shape is retained.
Supplied source_text is the plugin's entire cleaned UTF-8 document, at most 100000
characters with at least one letter or number; source_title is at most 500 characters.
Both reject NUL/non-UTF-8 strings. Text is saved verbatim as an already captured
job, bypassing network acquisition; title defaults to normalized URL. Image metadata
remains text, not an uploaded image. Generation retains its existing 40000-character
input limit. Existing URLs accept identical captured text (and title if supplied),
or recover recorded failed/retired acquisition jobs without capture, generation,
story or active claim. Recovery preserves identity, provenance and attempt history;
conflicting captures and unsafe jobs return 409.
"""
import base64
import binascii
import hashlib
import re
from typing import Annotated, Literal
from urllib.parse import urlsplit, urlunsplit

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from newsletter.articles import article_url
from newsletter.db import ACQUISITION_FAILURES, ACQUISITION_POLICY, MAX_GENERATION_ATTEMPTS, connect, record_event
from newsletter.monitoring_observations import observe
from newsletter.telegram_feedback import authorize, allowed_chat, private
from newsletter.images import image_type
from newsletter.services import ServiceError

POLICY = "telegram-source-v1"
PositiveId = Annotated[int, Field(strict=True, gt=0, le=9223372036854775807)]
ChatId = Annotated[int, Field(strict=True, ge=-9223372036854775808, lt=0)]
router = APIRouter(prefix="/api/telegram", dependencies=[Depends(authorize)])
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
UPLOAD_POLICY = "telegram-upload-v1"


def normalize_url(value):
    parsed = urlsplit(article_url(value))
    if "\\" in value or any(ord(c) == 127 for c in value) or parsed.port == 0:
        raise ValueError("Invalid article URL")
    host = parsed.hostname.lower()
    host = "[" + host + "]" if ":" in host else host
    port = parsed.port
    if port is not None and (parsed.scheme, port) not in (("http", 80), ("https", 443)):
        host += ":" + str(port)
    return urlunsplit((parsed.scheme.lower(), host, parsed.path or "/", parsed.query, ""))


class Submission(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bot_id: PositiveId
    telegram_user_id: PositiveId
    telegram_chat_id: ChatId
    message_id: PositiveId
    url: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=4096)]
    source_text: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=100000)] | None = None
    source_title: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=500)] | None = None

    @field_validator("source_text", "source_title")
    @classmethod
    def valid_source(cls, value):
        if value is not None:
            if "\x00" in value or not any(char.isalnum() for char in value):
                raise ValueError("Source must contain meaningful text without NUL")
            try:
                value.encode("utf-8")
            except UnicodeEncodeError:
                raise ValueError("Source must be valid UTF-8") from None
        return value

    @field_validator("url")
    @classmethod
    def valid_url(cls, value):
        normalize_url(value)
        return value


class ImageSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bot_id: PositiveId
    telegram_user_id: PositiveId
    telegram_chat_id: ChatId
    message_id: PositiveId
    source_message_id: PositiveId
    image_base64: Annotated[str, StringConstraints(strict=True, min_length=1,
        max_length=4 * ((MAX_UPLOAD_BYTES + 2) // 3))]
    image_mime: Literal["image/jpeg", "image/png", "image/webp"]


def markdown_image_metadata(text):
    """Read single-line document fields as text, never as caller-supplied HTML."""
    fields = {}
    for match in re.finditer(r"(?im)^\s*Image (caption|credit):[^\S\r\n]*([^\r\n]*)", text):
        fields.setdefault(match[1].lower(), match[2].strip())
    return fields.get("caption", ""), fields.get("credit", "")


@router.post("/fast-track/image")
def submit_image(payload: ImageSubmission):
    refs = {"bot_id": payload.bot_id, "chat_id": payload.telegram_chat_id, "message_id": payload.message_id}
    scope = {"kind": "request", "id": f"{payload.bot_id}:{payload.telegram_chat_id}:{payload.message_id}"}
    allowed_chat(payload)
    if payload.message_id == payload.source_message_id:
        raise HTTPException(422, "Image must reply to a source attachment")
    try:
        data = base64.b64decode(payload.image_base64, validate=True)
        if not data or len(data) > MAX_UPLOAD_BYTES or image_type(data) != payload.image_mime:
            raise ValueError
    except (ValueError, binascii.Error, ServiceError):
        observe("telegram_image", "receipt", "expected", scope=scope, references=refs, code="image_input_rejected")
        raise HTTPException(422, "Invalid JPEG, PNG or WebP image (maximum 10 MB)") from None
    digest = hashlib.sha256(data).hexdigest()
    with connect() as db, db.transaction():
        # Same intake lock as source submission; image/publication session locks fence
        # checkpoints without ever performing network work inside this transaction.
        for lock in (710309, 710304, 710306):
            db.execute("SELECT pg_advisory_xact_lock(%s)", (lock,))
        previous = db.execute("""SELECT * FROM newsletter_fast_track_images
            WHERE bot_id=%s AND telegram_chat_id=%s AND message_id=%s""",
            (payload.bot_id, payload.telegram_chat_id, payload.message_id)).fetchone()
        if previous:
            if (previous["telegram_user_id"], previous["source_message_id"], previous["image_sha256"],
                    previous["image_mime"]) != (payload.telegram_user_id, payload.source_message_id, digest, payload.image_mime):
                raise HTTPException(409, "Telegram image identity already used")
            return private({key: previous[key] for key in
                ("job_id", "message_id", "source_message_id", "image_sha256", "status")})
        sources = db.execute("""SELECT f.id,f.job_id,j.raw_content,j.article_captured_at,
            j.acquisition_policy,j.acquisition_method,j.source_image,j.status,j.attempts,
            j.lease_until>clock_timestamp() AS claim_active FROM newsletter_fast_track f
            JOIN newsletter_jobs j ON j.id=f.job_id WHERE f.bot_id=%s AND f.telegram_chat_id=%s
            AND f.message_id=%s FOR UPDATE OF j""",
            (payload.bot_id, payload.telegram_chat_id, payload.source_message_id)).fetchall()
        if not sources:
            raise HTTPException(409, "Source attachment not ready")
        if len(sources) != 1:
            raise HTTPException(409, "Source attachment must identify exactly one article")
        source = sources[0]
        publication = db.execute("""SELECT p.* FROM newsletter_publications p
            JOIN newsletter_stories s ON s.id=p.story_id WHERE s.job_id=%s FOR UPDATE OF p""",
            (source["job_id"],)).fetchone()
        if not publication or publication.get("delivered_at") is None:
            generating = source["status"] in ("pending", "processing", "failed") and (
                source["attempts"] < MAX_GENERATION_ATTEMPTS
                or (source["status"] == "processing" and source["claim_active"]))
            publishing = source["status"] == "complete" and publication is not None
            if not generating and not publishing:
                raise HTTPException(409, "Source article has no active generation or delivery")
        if source["article_captured_at"] is None or not source["raw_content"]:
            raise HTTPException(409, "Source attachment not ready")
        if source["acquisition_policy"] != ACQUISITION_POLICY or source["acquisition_method"] is not None:
            raise HTTPException(422, "Source attachment must contain supplied Markdown text")
        if source["source_image"] is not None or db.execute(
                "SELECT 1 FROM newsletter_fast_track_images WHERE job_id=%s", (source["job_id"],)).fetchone():
            raise HTTPException(409, "Source article already has an image submission")
        # Never reset previous image ownership, attempts or uncertain writes.
        preserve = publication is not None and any(publication[key] for key in
            ("generated_image", "image_url", "image_attempted", "image_completed", "image_mutation_pending"))
        status = "preserved" if preserve else "accepted"
        caption, credit = markdown_image_metadata(source["raw_content"])
        db.execute("""INSERT INTO newsletter_fast_track_images
            (job_id,source_submission_id,bot_id,telegram_chat_id,telegram_user_id,message_id,source_message_id,
             image_sha256,image_mime,caption,credit,status) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (source["job_id"], source["id"], payload.bot_id, payload.telegram_chat_id, payload.telegram_user_id,
             payload.message_id, payload.source_message_id, digest, payload.image_mime, caption, credit, status))
        db.execute("""UPDATE newsletter_jobs SET source_image=%s,source_image_mime=%s,
            image_policy=CASE WHEN %s THEN image_policy ELSE %s END WHERE id=%s""",
             (data, payload.image_mime, preserve, UPLOAD_POLICY, source["job_id"]))
        observe("telegram_image", "receipt", "success", scope=scope, conn=db,
                references={**refs, "job_id": source["job_id"], "submission_id": source["id"], "image_sha256": digest,
                            "evidence": {"table": "newsletter_fast_track_images", "key": {"job_id": str(source["job_id"])}}},
                code="image_receipt_preserved" if preserve else "image_receipt_accepted")
        return private({"job_id": source["job_id"], "message_id": payload.message_id,
            "source_message_id": payload.source_message_id, "image_sha256": digest, "status": status})


def items(db, bot_id, chat_id, message_id=None, submission_id=None, *, acquisition_version=None):
    rows = db.execute("""SELECT f.id,f.job_id,s.id AS story_id,f.original_url AS url,
        f.normalized_url,j.status AS job_status,j.error AS job_error,
        j.acquisition_policy,j.acquisition_phase,j.acquisition_failure_code,j.acquisition_attempts,
        j.article_captured_at,j.available_at,
        p.status AS publication_status,p.error AS publication_error,p.mutation_pending,
        p.delivered_at,p.publication_url FROM newsletter_fast_track f
        JOIN newsletter_jobs j ON j.id=f.job_id
        LEFT JOIN newsletter_stories s ON s.job_id=j.id
        LEFT JOIN newsletter_publications p ON p.story_id=s.id
        WHERE f.bot_id=%s AND f.telegram_chat_id=%s
        AND (%s::bigint IS NULL OR f.message_id=%s)
        AND (%s::bigint IS NULL OR f.id=%s) ORDER BY f.id DESC
        LIMIT CASE WHEN %s::bigint IS NULL THEN 100 ELSE NULL END""",
        (bot_id, chat_id, message_id, message_id, submission_id, submission_id, message_id)).fetchall()
    result = []
    for row in rows:
        status = row["job_status"]
        if row["delivered_at"]:
            status = "published"
        elif row["mutation_pending"]:
            status = "uncertain"
        elif row["publication_status"] in ("failed", "blocked"):
            status = row["publication_status"]
        elif status == "complete":
            status = "publishing"
        result.append({key: row[key] for key in ("id", "job_id", "story_id", "url", "normalized_url")} | {
            "status": status, "error": row["publication_error"] or row["job_error"],
            "publication_url": row["publication_url"] if row["delivered_at"] else None})
        if acquisition_version == 1:
            phase = "generation"
            code = None
            retry_at = None
            if status == "published":
                phase = "published"
            elif row["job_status"] == "complete" or row["publication_status"]:
                phase = "publishing"
            elif row["acquisition_policy"] == ACQUISITION_POLICY and row["article_captured_at"] is None:
                phase = "acquisition"
                code = row["acquisition_failure_code"]
                if code not in ACQUISITION_FAILURES:
                    code = None
                if row["job_status"] == "retired":
                    phase = "acquisition_failed"
                elif row["job_status"] == "failed":
                    phase = "acquisition_retry"
                    retry_at = row["available_at"].isoformat()
            result[-1].update(phase=phase, failure_code=code, retry_at=retry_at,
                              acquisition_attempts=row["acquisition_attempts"])
    return result


@router.post("/fast-track")
def submit(payload: Submission, acquisition_version: Annotated[int | None, Query(ge=1, le=1)] = None):
    allowed_chat(payload)
    normalized = normalize_url(payload.url)
    with connect() as db, db.transaction():
        # Serialize intake only; processing and network work hold no intake lock.
        db.execute("SELECT pg_advisory_xact_lock(710309)")
        previous = db.execute("""SELECT telegram_user_id FROM newsletter_fast_track
            WHERE bot_id=%s AND telegram_chat_id=%s AND message_id=%s LIMIT 1""",
            (payload.bot_id, payload.telegram_chat_id, payload.message_id)).fetchone()
        if previous and previous["telegram_user_id"] != payload.telegram_user_id:
            raise HTTPException(409, "Telegram message identity already used")
        existing = db.execute("""SELECT f.job_id,j.raw_content,j.source_title,j.article_captured_at
            FROM newsletter_fast_track f JOIN newsletter_jobs j ON j.id=f.job_id
            WHERE f.telegram_chat_id=%s AND f.normalized_url=%s LIMIT 1 FOR UPDATE OF j""",
            (payload.telegram_chat_id, normalized)).fetchone()
        if existing:
            job_id = existing["job_id"]
            if payload.source_text is not None and existing["article_captured_at"] is None and not existing["raw_content"]:
                recovered = db.execute("""UPDATE newsletter_jobs j SET raw_content=%s,source_title=%s,
                    captured_at=statement_timestamp(),article_captured_at=statement_timestamp(),
                    acquisition_phase='generation',status='pending',available_at=clock_timestamp(),error=NULL
                    WHERE j.id=%s AND j.source_id IS NULL AND j.acquisition_policy=%s
                    AND j.status IN ('failed','retired') AND j.acquisition_phase='acquisition'
                    AND j.attempts=0 AND j.article_captured_at IS NULL AND j.captured_at IS NULL
                    AND j.raw_content='' AND j.acquisition_method IS NULL
                    AND j.claim_token IS NULL AND j.lease_until IS NULL
                    AND NOT EXISTS (SELECT 1 FROM newsletter_stories WHERE job_id=j.id)
                    AND NOT EXISTS (SELECT 1 FROM newsletter_events WHERE job_id=j.id
                        AND event IN ('capture_saved','generation_started','llm_started','generation_completed',
                            'publication_queued','publication_write_started','publication_published'))
                    AND EXISTS (SELECT 1 FROM newsletter_events WHERE job_id=j.id
                        AND event=CASE WHEN j.status='retired' THEN 'acquisition_retired' ELSE 'acquisition_failed' END
                        AND attempt=j.acquisition_attempts AND detail=j.acquisition_failure_code)
                    RETURNING acquisition_attempts,acquisition_failure_code""",
                    (payload.source_text, payload.source_title or normalized, job_id, ACQUISITION_POLICY)).fetchone()
                if recovered:
                    record_event(db, job_id, "acquisition_recovery_requested",
                                 attempt=recovered["acquisition_attempts"], detail=recovered["acquisition_failure_code"])
                    record_event(db, job_id, "capture_saved")
                    existing = existing | {"raw_content": payload.source_text,
                        "source_title": payload.source_title or normalized, "article_captured_at": True}
            if payload.source_text is not None and (
                    existing["article_captured_at"] is None
                    or existing["raw_content"] != payload.source_text
                    or (payload.source_title is not None and existing["source_title"] != payload.source_title)):
                raise HTTPException(409, "Source text conflicts with existing URL identity; existing job retained")
        else:
            job_id = db.execute("""INSERT INTO newsletter_jobs
                (source_id,snapshot_id,source_title,source_url,raw_content,article_url,
                 acquisition_policy,acquisition_phase,article_captured_at,captured_at)
                VALUES (NULL,%s,%s,%s,%s,%s,%s,%s,
                    CASE WHEN %s THEN statement_timestamp() END,
                    CASE WHEN %s THEN statement_timestamp() END) RETURNING id""",
                (POLICY, payload.source_title or normalized, normalized, payload.source_text or "", normalized,
                 ACQUISITION_POLICY, "generation" if payload.source_text is not None else "acquisition",
                 payload.source_text is not None, payload.source_text is not None)).fetchone()["id"]
        row = db.execute("""INSERT INTO newsletter_fast_track
            (bot_id,telegram_user_id,telegram_chat_id,message_id,original_url,normalized_url,job_id)
            VALUES (%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (bot_id,telegram_chat_id,message_id,normalized_url)
            DO NOTHING RETURNING id""",
            (payload.bot_id, payload.telegram_user_id, payload.telegram_chat_id, payload.message_id,
             payload.url, normalized, job_id)).fetchone()
        if row is None:
            row = db.execute("""SELECT id FROM newsletter_fast_track WHERE bot_id=%s
                AND telegram_chat_id=%s AND message_id=%s AND normalized_url=%s""",
                (payload.bot_id, payload.telegram_chat_id, payload.message_id, normalized)).fetchone()
        return private(items(db, payload.bot_id, payload.telegram_chat_id, submission_id=row["id"],
                             acquisition_version=acquisition_version)[0])


@router.get("/fast-track")
def status(bot_id: Annotated[int, Query(gt=0, le=9223372036854775807)],
           telegram_chat_id: Annotated[int, Query(ge=-9223372036854775808, lt=0)],
           message_id: Annotated[int | None, Query(gt=0, le=9223372036854775807)] = None,
           acquisition_version: Annotated[int | None, Query(ge=1, le=1)] = None):
    allowed_chat(Submission.model_construct(telegram_chat_id=telegram_chat_id))
    with connect() as db:
        return private({"items": items(db, bot_id, telegram_chat_id, message_id,
                                       acquisition_version=acquisition_version)})
