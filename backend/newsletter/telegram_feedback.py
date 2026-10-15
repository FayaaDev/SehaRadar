"""Read-only Ghost access and shared votes from the trusted Hermes adapter."""
import hmac
import os
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from newsletter import publication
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


class VoteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: Literal["like", "ignore", "clear"]
    telegram_user_id: Annotated[int, Field(strict=True, gt=0, le=9223372036854775807)]
    telegram_chat_id: Annotated[int, Field(strict=True, ge=-9223372036854775808, lt=0)]
    callback_id: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=128,
                                                pattern=r"^[A-Za-z0-9_-]+$")]
    message_id: Annotated[int, Field(strict=True, gt=0, le=9223372036854775807)]


def private(data):
    return JSONResponse(data, headers={"Cache-Control": "private, no-store"})


def read_posts(*, ghost_post_id=None):
    # Browse with an ID filter so an absent post is an empty result, not an opaque HTTP error.
    # Native Ghost omits type from serialized posts; enforce it in both browse filters.
    params = {"filter": "type:post+status:draft" if ghost_post_id is None else
              f"type:post+id:{ghost_post_id}+status:[draft,published,scheduled]",
              "limit": "all", "order": "updated_at desc", "formats": "html"}
    with httpx.Client(timeout=30, follow_redirects=False) as client:
        posts = publication.request(client, "GET", "", params=params)
    if not all(isinstance(post, dict) and isinstance(post.get("id"), str)
               and isinstance(post.get("status"), str) and isinstance(post.get("type", "post"), str)
               for post in posts):
        raise ServiceError("Invalid Ghost draft response")
    return posts


def draft(db, post, mapping):
    if post["status"] != "draft" or post.get("type", "post") != "post":
        raise HTTPException(409, "Only current Ghost draft posts accept feedback")
    if not isinstance(post.get("title"), str) or not isinstance(post.get("html"), str):
        raise ServiceError("Invalid Ghost draft response")
    return {"story_id": mapping["story_id"], "ghost_post_id": post["id"],
            "title": post["title"], "html": post["html"], "source_url": mapping["source_url"],
            "feedback": current_feedback(db, mapping["story_id"])}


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


@router.get("/drafts")
def drafts(limit: Annotated[int, Query(ge=1, le=20)] = 5):
    posts = read_posts()
    with connect() as db:
        mappings = {row["ghost_id"]: row for row in db.execute("""SELECT p.ghost_id,p.story_id,j.source_url
            FROM newsletter_publications p JOIN newsletter_stories s ON s.id=p.story_id
            JOIN newsletter_jobs j ON j.id=s.job_id WHERE p.ghost_id IS NOT NULL""")}
        posts = [post for post in posts if post["id"] in mappings and post["status"] == "draft"
                 and post.get("type", "post") == "post"][:limit]
        return private({"drafts": [draft(db, post, mappings[post["id"]]) for post in posts]})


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
    with connect() as db, db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(710301)")
        event = db.execute("SELECT * FROM newsletter_feedback_events WHERE telegram_callback_id=%s",
                           (payload.callback_id,)).fetchone()
        replayed = event is not None
        if replayed:
            if (event["telegram_ghost_post_id"], event["label"], event["telegram_user_id"],
                    event["telegram_chat_id"], event["telegram_message_id"]) != (
                    ghost_post_id, payload.label, payload.telegram_user_id, payload.telegram_chat_id, payload.message_id):
                raise HTTPException(409, "Telegram callback identity already used")
            story_id, event_id = event["story_id"], event["id"]
        else:
            if payload.telegram_chat_id != chat_id:
                raise HTTPException(403, "Telegram chat not allowed")
            mapping = mapping_for(db, ghost_post_id)
            live_draft(db, ghost_post_id, mapping)
            story_id = mapping["story_id"]
            event = write_feedback(db, story_id, payload.label, semantics_version=SEMANTICS_VERSION,
                telegram_user_id=payload.telegram_user_id, telegram_chat_id=payload.telegram_chat_id,
                telegram_message_id=payload.message_id, telegram_callback_id=payload.callback_id,
                telegram_ghost_post_id=ghost_post_id)
            event_id = event["event_id"]
        return private({"feedback": current_feedback(db, story_id), "event_id": event_id, "replayed": replayed})
