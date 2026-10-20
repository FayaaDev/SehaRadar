"""Manual Telegram source lane API contract (same scoped credential as votes).

POST /api/telegram/fast-track: JSON {bot_id: positive int,
telegram_user_id: positive int, telegram_chat_id: negative int,
message_id: positive int, url: HTTP(S) string}. One request per URL; no callback.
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
"""
from typing import Annotated
from urllib.parse import urlsplit, urlunsplit

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from newsletter.articles import article_url
from newsletter.db import ACQUISITION_FAILURES, ACQUISITION_POLICY, connect
from newsletter.telegram_feedback import authorize, allowed_chat, private

POLICY = "telegram-source-v1"
PositiveId = Annotated[int, Field(strict=True, gt=0, le=9223372036854775807)]
ChatId = Annotated[int, Field(strict=True, ge=-9223372036854775808, lt=0)]
router = APIRouter(prefix="/api/telegram", dependencies=[Depends(authorize)])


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

    @field_validator("url")
    @classmethod
    def valid_url(cls, value):
        normalize_url(value)
        return value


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
        existing = db.execute("""SELECT job_id FROM newsletter_fast_track
            WHERE telegram_chat_id=%s AND normalized_url=%s LIMIT 1""",
            (payload.telegram_chat_id, normalized)).fetchone()
        if existing:
            job_id = existing["job_id"]
        else:
            job_id = db.execute("""INSERT INTO newsletter_jobs
                (source_id,snapshot_id,source_title,source_url,raw_content,article_url,acquisition_policy,acquisition_phase)
                VALUES (NULL,%s,%s,%s,'',%s,%s,'acquisition') RETURNING id""",
                (POLICY, normalized, normalized, normalized, ACQUISITION_POLICY)).fetchone()["id"]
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
