"""Managed Ghost drafts, shared votes and human publication through Hermes."""
from contextlib import nullcontext
from datetime import datetime, timezone
import hmac
import os
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, StringConstraints, model_validator
from psycopg.types.json import Jsonb

from newsletter import publication
from newsletter import draft_actions
from newsletter.draft_actions import read_posts, published_result
from newsletter.db import connect
from newsletter.feedback import SEMANTICS_VERSION, current_feedback, write_feedback
from newsletter.services import ServiceError


def authorize(authorization: str | None = Header(default=None)):
    token = os.getenv("EPINEWS_TELEGRAM_FEEDBACK_TOKEN", "")
    if (not token.strip() or hmac.compare_digest(token.encode(), os.getenv("APP_TOKEN", "").encode())):
        raise HTTPException(503, "Telegram feedback authentication unavailable")
    if not hmac.compare_digest((authorization or "").encode(), ("Bearer " + token).encode()):
        raise HTTPException(401, "Bearer token required", headers={"WWW-Authenticate": "Bearer"})


router = APIRouter(prefix="/api/telegram", dependencies=[Depends(authorize)])
GhostId = Annotated[str, StringConstraints(strict=True, pattern=r"^[0-9a-f]{24}$")]


class TelegramInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    telegram_user_id: Annotated[int, Field(strict=True, gt=0, le=9223372036854775807)]
    telegram_chat_id: Annotated[int, Field(strict=True, ge=-9223372036854775808, lt=0)]
    callback_id: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=128,
                                                pattern=r"^[A-Za-z0-9_-]+$")]
    message_id: Annotated[int, Field(strict=True, gt=0, le=9223372036854775807)]


class VoteInput(TelegramInput):
    label: Literal["like", "ignore", "clear"] = Field(validation_alias=AliasChoices("label", "value"))
    statement: Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=500)] | None = None
    statement_message_id: Annotated[int, Field(strict=True, gt=0, le=9223372036854775807)] | None = None

    @model_validator(mode="after")
    def validate_statement(self):
        if self.statement is not None and self.label != "like":
            raise ValueError("Only like accepts a statement")
        if self.statement_message_id is not None and self.statement is None:
            raise ValueError("Statement message requires a statement")
        return self


class AnnouncementClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: GhostId


class AnnouncementReceipt(AnnouncementClaim):
    status: Literal["sent", "failed", "uncertain"]
    message_id: Annotated[int, Field(strict=True, gt=0, le=9223372036854775807)] | None


def allowed_chat(payload):
    try:
        chat_id = int(os.getenv("EPINEWS_TELEGRAM_CHAT_ID", "-5042654924"))
        if not -9223372036854775808 <= chat_id < 0:
            raise ValueError
    except ValueError:
        raise HTTPException(503, "Telegram feedback chat unavailable") from None
    if payload.telegram_chat_id != chat_id:
        raise HTTPException(403, "Telegram chat not allowed")


def private(data):
    return JSONResponse(data, headers={"Cache-Control": "private, no-store"})


def draft(db, post, mapping):
    if post["status"] != "draft" or post.get("type", "post") != "post":
        raise HTTPException(409, "Only current Ghost draft posts accept feedback")
    if not isinstance(post.get("title"), str) or not isinstance(post.get("html"), str):
        raise ServiceError("Invalid Ghost draft response")
    return {"story_id": mapping["story_id"], "ghost_post_id": post["id"],
            "title": post["title"], "html": post["html"], "source_url": mapping["source_url"],
            "feedback": current_feedback(db, mapping["story_id"]),
            "action": draft_actions.stored_result(db, post["id"])}


def mapping_for(db, ghost_post_id):
    mapping = db.execute("""SELECT p.story_id,j.source_url FROM newsletter_publications p
        JOIN newsletter_stories s ON s.id=p.story_id JOIN newsletter_jobs j ON j.id=s.job_id
        WHERE p.ghost_id=%s""", (ghost_post_id,)).fetchone()
    if mapping is None:
        raise HTTPException(404, "Managed draft not found")
    return mapping


def live_draft(db, ghost_post_id, mapping):
    posts = read_posts(ghost_post_id=ghost_post_id)
    if not posts:
        raise HTTPException(404, "Managed draft not found")
    if len(posts) != 1 or posts[0]["id"] != ghost_post_id:
        raise ServiceError("Invalid Ghost draft response")
    return draft(db, posts[0], mapping)


@router.get("/announcements")
def announcements():
    with connect() as db:
        posts = db.execute("""SELECT ghost_post_id FROM newsletter_telegram_announcements
            WHERE status='pending' ORDER BY created_at,ghost_post_id LIMIT 20""").fetchall()
        return private({"posts": [row["ghost_post_id"] for row in posts]})


def announcement_for(db, ghost_post_id):
    row = db.execute("""SELECT * FROM newsletter_telegram_announcements
        WHERE ghost_post_id=%s FOR UPDATE""", (ghost_post_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Announcement not found")
    return row


@router.post("/announcements/{ghost_post_id}/claim")
def claim_announcement(ghost_post_id: GhostId, payload: AnnouncementClaim):
    """Retry the response with the same token, never a send after an ambiguous send.

    A crash after claim leaves sending held indefinitely (treat as uncertain).
    Only a definite non-send receipt permits another attempt with a fresh token.
    """
    with connect() as db, db.transaction():
        row = announcement_for(db, ghost_post_id)
        if (row["status"] not in ("pending", "sending")
                or row["status"] == "sending" and row["token"] != payload.token
                or payload.token in row["receipts"]):
            raise HTTPException(409, "Announcement already claimed or completed")
        try:
            mapping = mapping_for(db, ghost_post_id)
            if mapping["story_id"] != row["story_id"]:
                raise HTTPException(404, "Managed draft not found")
            current = live_draft(db, ghost_post_id, mapping)
        except HTTPException as exc:
            if exc.status_code not in (404, 409):
                raise
            # A replay must not destroy an existing sending barrier or its receipt path.
            if row["status"] == "pending":
                db.execute("""UPDATE newsletter_telegram_announcements SET status='skipped'
                    WHERE ghost_post_id=%s""", (ghost_post_id,))
            return private({"draft": None})
        db.execute("""UPDATE newsletter_telegram_announcements SET status='sending',token=%s
            WHERE ghost_post_id=%s""", (payload.token, ghost_post_id))
        return private({"draft": current})


@router.post("/announcements/{ghost_post_id}/receipt")
def announcement_receipt(ghost_post_id: GhostId, payload: AnnouncementReceipt):
    if (payload.status == "sent") != (payload.message_id is not None):
        raise HTTPException(422, "Only sent receipts require a message ID")
    receipt = {"status": payload.status, "message_id": payload.message_id}
    with connect() as db, db.transaction():
        row = announcement_for(db, ghost_post_id)
        previous = row["receipts"].get(payload.token)
        status = "pending" if payload.status == "failed" else payload.status
        if previous is not None:
            if previous != receipt:
                raise HTTPException(409, "Announcement receipt already recorded")
            return private({"status": status})
        if row["status"] != "sending" or row["token"] != payload.token:
            raise HTTPException(409, "Announcement claim token required")
        db.execute("""UPDATE newsletter_telegram_announcements
            SET status=%s,message_id=%s,receipts=receipts || %s WHERE ghost_post_id=%s""",
            (status, payload.message_id, Jsonb({payload.token: receipt}), ghost_post_id))
        return private({"status": status})


@router.get("/drafts")
def drafts(limit: Annotated[int, Query(ge=1, le=20)] = 5,
           page: Annotated[int | None, Query(ge=1)] = None):
    posts = read_posts()
    with connect() as db, (db.transaction() if page is not None else nullcontext()):
        if page is not None:
            # Mapping exclusions and latest feedback must see one DB snapshot,
            # even when a human action commits while this full list is read.
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        mappings = {row["ghost_id"]: row for row in db.execute("""SELECT p.ghost_id,p.story_id,j.source_url
            FROM newsletter_publications p JOIN newsletter_stories s ON s.id=p.story_id
            JOIN newsletter_jobs j ON j.id=s.job_id WHERE p.ghost_id IS NOT NULL
            AND NOT EXISTS (SELECT 1 FROM newsletter_draft_actions a WHERE a.ghost_post_id=p.ghost_id)
            AND NOT EXISTS (SELECT 1 FROM newsletter_telegram_publications t WHERE t.ghost_post_id=p.ghost_id)""")}
        pending = []
        for post in posts:
            if (post["id"] not in mappings or post["status"] != "draft"
                    or post.get("type", "post") != "post"):
                continue
            item = draft(db, post, mappings[post["id"]])
            if item["feedback"]["label"] is None:
                pending.append(item)
                if page is None and len(pending) == limit:
                    break
        if page is None:
            return private({"drafts": pending})
        # Count and slice the same fully filtered, ordered Ghost read. Metadata is
        # current for this request, not a frozen queue across later navigation.
        total = len(pending)
        start = (page - 1) * limit
        return private({"drafts": pending[start:start + limit], "total": total,
                        "page": page, "pages": max(1, (total + limit - 1) // limit),
                        "page_size": limit, "has_more": start + limit < total})


@router.get("/posts/{ghost_post_id}/feedback")
def feedback(ghost_post_id: GhostId):
    with connect() as db:
        return private(live_draft(db, ghost_post_id, mapping_for(db, ghost_post_id)))


@router.post("/posts/{ghost_post_id}/feedback")
def save_feedback(ghost_post_id: GhostId, payload: VoteInput):
    try:
        chat_id = int(os.getenv("EPINEWS_TELEGRAM_CHAT_ID", "-5042654924"))
        if not -9223372036854775808 <= chat_id < 0:
            raise ValueError
    except ValueError:
        raise HTTPException(503, "Telegram feedback chat unavailable") from None
    with connect() as db:
        # Session scope keeps the committed intent exclusive through Ghost mutation.
        db.execute("SELECT pg_advisory_lock(710301)")
        event = db.execute("SELECT * FROM newsletter_feedback_events WHERE telegram_callback_id=%s",
                           (payload.callback_id,)).fetchone()
        replayed = event is not None
        if replayed:
            if (event["telegram_ghost_post_id"], event["label"], event["telegram_user_id"],
                    event["telegram_chat_id"], event["telegram_message_id"]) != (
                    ghost_post_id, payload.label, payload.telegram_user_id, payload.telegram_chat_id, payload.message_id):
                raise HTTPException(409, "Telegram callback identity already used")
            story_id, event_id = event["story_id"], event["id"]
            accepted = db.execute("SELECT * FROM newsletter_draft_actions WHERE event_id=%s", (event_id,)).fetchone()
            if ((accepted or {}).get("statement"), (accepted or {}).get("statement_message_id")) != (
                    payload.statement, payload.statement_message_id):
                raise HTTPException(409, "Telegram callback identity already used")
        else:
            if payload.telegram_chat_id != chat_id:
                raise HTTPException(403, "Telegram chat not allowed")
            mapping = mapping_for(db, ghost_post_id)
            action = {"like": "publish", "ignore": "delete", "clear": None}[payload.label]
            previous = draft_actions.previous_action(db, ghost_post_id, action)
            if previous:
                raise HTTPException(409, "Draft action already accepted")
            legacy_callback = db.execute("SELECT 1 FROM newsletter_telegram_publications WHERE callback_id=%s",
                                         (payload.callback_id,)).fetchone()
            if legacy_callback:
                raise HTTPException(409, "Telegram callback identity already used")
            post = draft_actions.current_draft(ghost_post_id)
            if payload.statement is not None:
                draft_actions.statement_document(post, payload.statement)
            story_id = mapping["story_id"]
            with db.transaction():
                event = write_feedback(db, story_id, payload.label, semantics_version=SEMANTICS_VERSION,
                    telegram_user_id=payload.telegram_user_id, telegram_chat_id=payload.telegram_chat_id,
                    telegram_message_id=payload.message_id, telegram_callback_id=payload.callback_id,
                    telegram_ghost_post_id=ghost_post_id)
                event_id = event["event_id"]
                if payload.label != "clear":
                    draft_actions.persist_intent(db, ghost_post_id, event_id, action,
                        statement=payload.statement, statement_message_id=payload.statement_message_id)
        # Old callback replays never create action intent (no historical backfill).
        row = db.execute("SELECT * FROM newsletter_draft_actions WHERE event_id=%s", (event_id,)).fetchone()
        result = draft_actions.perform(db, row, None if replayed else post) if row else None
        return private({"feedback": current_feedback(db, story_id), "event_id": event_id,
                        "replayed": replayed, "action": result})


@router.post("/posts/{ghost_post_id}/publish")
def publish(ghost_post_id: GhostId, payload: TelegramInput):
    allowed_chat(payload)
    with connect() as db:
        # ponytail: serialize Telegram writes globally; use per-post locks if click volume warrants it.
        # Session lock allows the write barrier to commit before the Ghost request.
        db.execute("SELECT pg_advisory_lock(710301)")
        mapping_for(db, ghost_post_id)
        vote = db.execute("SELECT * FROM newsletter_feedback_events WHERE telegram_callback_id=%s",
                          (payload.callback_id,)).fetchone()
        if vote:
            raise HTTPException(409, "Telegram callback identity already used")
        previous = db.execute("""SELECT * FROM newsletter_telegram_publications
            WHERE ghost_post_id=%s OR callback_id=%s""", (ghost_post_id, payload.callback_id)).fetchall()
        for event in previous:
            if event["callback_id"] == payload.callback_id and (
                    event["ghost_post_id"], event["telegram_user_id"], event["telegram_chat_id"], event["message_id"]) != (
                    ghost_post_id, payload.telegram_user_id, payload.telegram_chat_id, payload.message_id):
                raise HTTPException(409, "Telegram callback identity already used")
        action = draft_actions.previous_action(db, ghost_post_id, "publish", check_legacy=False)
        if action:
            return private(draft_actions.perform(db, action))
        posts = read_posts(ghost_post_id=ghost_post_id)
        if not posts:
            raise HTTPException(404, "Managed draft not found")
        if len(posts) != 1 or posts[0]["id"] != ghost_post_id:
            raise ServiceError("Invalid Ghost draft response")
        post = posts[0]
        if previous:
            # An uncertain write is reconciliation-only, even if Ghost still shows a draft.
            result = published_result(post, ghost_post_id) if post["status"] == "published" else None
            if result is None:
                raise HTTPException(409, "Publication already requested; confirm status in Ghost")
            db.execute("UPDATE newsletter_telegram_publications SET result=%s WHERE ghost_post_id=%s",
                       (Jsonb(result), ghost_post_id))
            return private(result)
        if post["status"] != "draft" or post.get("type", "post") != "post":
            raise HTTPException(409, "Only current managed drafts can be published")
        if not isinstance(post.get("updated_at"), str) or not post["updated_at"]:
            raise ServiceError("Invalid Ghost draft response")
        db.execute("""INSERT INTO newsletter_telegram_publications
            (ghost_post_id,callback_id,telegram_user_id,telegram_chat_id,message_id)
            VALUES (%s,%s,%s,%s,%s)""", (ghost_post_id, payload.callback_id, payload.telegram_user_id,
                                       payload.telegram_chat_id, payload.message_id))
        try:
            with httpx.Client(timeout=30, follow_redirects=False) as client:
                updated = publication.request(client, "PUT", ghost_post_id + "/", params={"save_revision": "true"},
                    json={"posts": [{"updated_at": post["updated_at"], "status": "published",
                                     "published_at": datetime.now(timezone.utc).isoformat()}]})
        except publication.GhostError as exc:
            if exc.definitive:
                db.execute("DELETE FROM newsletter_telegram_publications WHERE ghost_post_id=%s", (ghost_post_id,))
            raise
        if len(updated) != 1 or not isinstance(updated[0], dict):
            raise ServiceError("Ghost publication not confirmed")
        result = published_result(updated[0], ghost_post_id)
        db.execute("UPDATE newsletter_telegram_publications SET result=%s WHERE ghost_post_id=%s",
                   (Jsonb(result), ghost_post_id))
        return private(result)
