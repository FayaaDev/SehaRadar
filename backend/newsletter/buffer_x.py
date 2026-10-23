"""New-only, image-required X delivery through https://api.buffer.com.

Configuration: BUFFER_PUBLISHING_ENABLED=true, BUFFER_API_KEY, and optionally
BUFFER_X_CHANNEL_ID. Without an ID exactly one connected, unlocked twitter
channel across all accessible organizations is required. Activation freezes the
channel. No API key or raw provider error is stored or logged.

Contracts checked against developers.buffer.com on 2026-10-20:
guides/agent-setup.md; types/{Service,CreatePostInput,PostInput,PostStatus}.md.
Readback: account{organizations{id}}, channels(input:{organizationId:...}),
post(input:{id:...}). Creation uses shareNow, automatic, and one image asset.

Inspection SQL: SELECT * FROM newsletter_buffer_x_state;
SELECT story_id,status,reason_code,buffer_post_id,buffer_status,external_link,
       attempts,checked_at FROM newsletter_buffer_x_outbox ORDER BY story_id;

An unknown create is held permanently, never resubmitted. After independently
verifying the exact Buffer post (including image), an operator may attach its ID:
UPDATE newsletter_buffer_x_outbox SET buffer_post_id='<verified ID>',
available_at=clock_timestamp() WHERE story_id=<id> AND status='held'
AND mutation_pending AND buffer_post_id IS NULL;
Only readback follows; absent/mismatched results never authorize another send.
"""

import logging
import os
import re
import time
from datetime import datetime
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from psycopg.types.json import Jsonb

from newsletter import publication
from newsletter.db import connect
from newsletter.monitoring_observations import heartbeat, observe
from newsletter.digest import current_content
from newsletter.images import bounded_json, image_type
from newsletter.services import ServiceError


API_URL = "https://api.buffer.com"
MAX_X_IMAGE_BYTES = 5 * 1024 * 1024
CREATE_POST = """mutation BufferXCreate($input: CreatePostInput!) {
    createPost(input: $input) { __typename
        ... on PostActionSuccess { post { id status externalLink } }
        ... on MutationError { message }
    }
}"""
GET_POST = """query BufferXPost($id: PostId!) {
    post(input: {id: $id}) { id status externalLink text channelId }
}"""
POST_STATUSES = frozenset(("draft", "error", "needs_approval", "scheduled", "sending", "sent"))


class BufferError(ServiceError):
    """Only fixed local reason codes escape the provider boundary."""


def enabled():
    return os.getenv("BUFFER_PUBLISHING_ENABLED", "false").lower() == "true"


def configuration():
    key = os.getenv("BUFFER_API_KEY", "").strip()
    channel = os.getenv("BUFFER_X_CHANNEL_ID", "").strip()
    if (not key or not key.isascii() or any(ord(c) <= 32 or ord(c) == 127 for c in key)
            or (channel and not valid_id(channel))):
        raise BufferError("configuration_invalid")
    publication.configuration()
    return key, channel


def valid_id(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9_-]{1,200}", value))


def graphql(client, query, variables=None):
    key, _ = configuration()
    try:
        result = bounded_json(client, "POST", API_URL, limit=1024 * 1024,
                              headers={"Authorization": "Bearer " + key},
                              json={"query": query, "variables": variables or {}})
        if not isinstance(result, dict) or result.get("errors") or not isinstance(result.get("data"), dict):
            raise BufferError("buffer_response_invalid")
        return result["data"]
    except ServiceError as exc:
        raise BufferError("buffer_http_error" if hasattr(exc, "status_code") else "buffer_response_invalid") from None
    except (httpx.HTTPError, ValueError, TypeError):
        raise BufferError("buffer_unavailable") from None


def get_organizations(client):
    data = graphql(client, "query { account { organizations { id } } }")
    try:
        rows = data["account"]["organizations"]
        if not isinstance(rows, list) or any(not valid_id(row["id"]) for row in rows):
            raise ValueError
        return rows
    except (KeyError, TypeError, ValueError):
        raise BufferError("organizations_invalid") from None


def get_channels(client, organization_id):
    data = graphql(client, """query BufferXChannels($id: OrganizationId!) {
        channels(input: {organizationId: $id}) {
            id service isDisconnected isLocked organizationId
        }
    }""", {"id": organization_id})
    rows = data.get("channels")
    if (not isinstance(rows, list) or any(not isinstance(row, dict) or not valid_id(row.get("id"))
            or row.get("organizationId") != organization_id or not isinstance(row.get("service"), str)
            or type(row.get("isDisconnected")) is not bool or type(row.get("isLocked")) is not bool
            for row in rows)):
        raise BufferError("channels_invalid")
    return rows


def resolve_channel(client):
    _, selected = configuration()
    channels = {row["id"]: row for org in get_organizations(client)
                for row in get_channels(client, org["id"])
                if row["service"] == "twitter" and not row["isDisconnected"] and not row["isLocked"]
                and (not selected or row["id"] == selected)}
    if len(channels) != 1:
        raise BufferError("x_channel_not_unambiguous")
    return next(iter(channels.values()))


def is_public_news(post):
    if post is None:
        return False
    if (post.get("status") not in ("draft", "scheduled", "published")
            or post.get("visibility") not in ("public", "members", "paid", "tiers")
            or post.get("type", "post") not in ("post", "page")):
        raise BufferError("ghost_status_invalid")
    return (post["status"] == "published" and post["visibility"] == "public"
            and post.get("type", "post") == "post"
            and not any(tag["slug"] == "weekly-newsletter" for tag in post["tags"]))


def published_at(post):
    try:
        value = datetime.fromisoformat(post["published_at"].replace("Z", "+00:00"))
        if value.tzinfo is None:
            raise ValueError
        return value
    except (KeyError, AttributeError, TypeError, ValueError):
        raise BufferError("ghost_publication_date_invalid") from None


def activate(db, client):
    """All-or-nothing actual-Ghost baseline; caller owns the Buffer session lock."""
    state = db.execute("SELECT * FROM newsletter_buffer_x_state WHERE id=1").fetchone()
    if state["activated_at"] is not None:
        _, selected = configuration()
        if selected and selected != state["channel_id"]:
            raise BufferError("activation_channel_changed")
        return state
    channel = resolve_channel(client)
    rows = db.execute("SELECT * FROM newsletter_publications ORDER BY story_id").fetchall()
    baseline = []
    for row in rows:
        post = publication.lookup(client, row)
        public = is_public_news(post)
        if public:
            published_at(post)  # Uncertain baseline must not activate.
        historical_missing = post is None and (row["ghost_id"] or row["delivered_at"] or row["published_revision"])
        if post is None and not historical_missing:
            continue  # Undelivered intent is not recurring Ghost-monitoring work.
        baseline.append((row["story_id"], "excluded" if public or historical_missing else "waiting",
                         "activation_baseline" if public else "historical_missing" if historical_missing else None))
    with db.transaction():
        for story_id, status, reason in baseline:
            db.execute("""INSERT INTO newsletter_buffer_x_outbox(story_id,status,reason_code)
                VALUES (%s,%s,%s) ON CONFLICT DO NOTHING""", (story_id, status, reason))
        # Ghost publication timestamps have second precision; baseline rows already exclude history.
        return db.execute("""UPDATE newsletter_buffer_x_state SET activated_at=date_trunc('second',clock_timestamp()),
            organization_id=%s,channel_id=%s,error=NULL,checked_at=clock_timestamp()
            WHERE id=1 RETURNING *""", (channel["organizationId"], channel["id"])).fetchone()


def weighted_length(text):
    """Conservative: every non-URL code point costs two, each t.co URL costs 23."""
    urls = list(re.finditer(r"https?://\S+", text))
    return 2 * (len(text) - sum(len(match[0]) for match in urls)) + 23 * len(urls)


def post_payload(post, channel_id):
    content = current_content(post)
    # Preserve Ghost's current headline, bounded to the Arabic brief contract.
    headline = " ".join(re.sub(r"(?:https?://|www\.)\S+", "", content["headline"]).split())[:90]
    if not headline:
        raise BufferError("headline_invalid")
    text = headline + "\n" + content["publication_url"]
    if weighted_length(text) > 280:
        raise BufferError("text_too_long")
    return {"channelId": channel_id, "text": text, "mode": "shareNow",
            "schedulingType": "automatic",
            "assets": [{"image": {"url": publication.validate_image_url(post.get("feature_image"))}}]}


def validate_image(client, url):
    """Check bounded current canonical media bytes; never generate or upload."""
    publication.validate_image_url(url)
    try:
        with client.stream("GET", url) as response:
            if not response.is_success:
                raise BufferError("image_unavailable")
            size, prefix = 0, bytearray()
            for chunk in response.iter_bytes(chunk_size=65536):
                size += len(chunk)
                if size > MAX_X_IMAGE_BYTES:
                    raise BufferError("image_too_large")
                if len(prefix) < 12:
                    prefix.extend(chunk[:12 - len(prefix)])
            image_type(bytes(prefix))
    except httpx.HTTPError:
        raise BufferError("image_unavailable") from None


def finish(db, row, token, status, reason=None, *, post=None, delay=60):
    """All checkpoints are fenced; a stale worker cannot clear a newer claim."""
    with db.transaction():
        saved = db.execute("""UPDATE newsletter_buffer_x_outbox SET status=%s,reason_code=%s,
            buffer_post_id=COALESCE(%s,buffer_post_id),buffer_status=COALESCE(%s,buffer_status),
            external_link=COALESCE(%s,external_link),
            submitted_at=CASE WHEN %s::text IS NOT NULL THEN COALESCE(submitted_at,clock_timestamp()) ELSE submitted_at END,
            sent_at=CASE WHEN %s='sent' THEN COALESCE(sent_at,clock_timestamp()) ELSE sent_at END,
            mutation_pending=CASE WHEN %s::text IS NOT NULL THEN false ELSE mutation_pending END,
            available_at=clock_timestamp()+(%s * interval '1 second'),checked_at=clock_timestamp(),
            claim_token=NULL,lease_until=NULL WHERE story_id=%s AND claim_token=%s
            AND status='processing' AND lease_until>clock_timestamp() RETURNING story_id""",
            (status, reason, post and post["id"], post and post["status"], post and post.get("externalLink"),
             post and post["id"], status, post and post["id"], delay, row["story_id"], token)).fetchone()
        if saved:
            outcome = {"failed": "failure", "error": "failure", "held": "attention",
                       "sent": "success", "submitted": "success"}.get(status, "expected")
            if status == "held" and row.get("mutation_pending") and not post:
                outcome = "failure" if reason == "buffer_create_rejected" else "uncertain"
            observe("buffer", "submission" if status == "submitted" else "delivery", outcome, conn=db, attempt_id=token,
                    scope={"kind": "task", "id": "buffer:" + str(row["story_id"])},
                    references={"story_id": row["story_id"], "buffer_id": post and post["id"],
                                "evidence": {"table": "newsletter_buffer_x_outbox", "key": {"story_id": str(row["story_id"])}}},
                    code="buffer_" + status, progress=status in ("submitted", "sent"))
        return saved


def validated_result(post):
    if (not isinstance(post, dict) or not valid_id(post.get("id"))
            or post.get("status") not in POST_STATUSES):
        raise BufferError("buffer_post_invalid")
    link = post.get("externalLink")
    if link is not None:
        try:
            url = urlsplit(link)
            if (not isinstance(link, str) or len(link) > 2048 or url.scheme != "https"
                    or not url.hostname or url.username or url.password or url.query or url.fragment
                    or any(ord(c) <= 32 or ord(c) == 127 for c in link)):
                raise ValueError
        except (ValueError, TypeError):
            raise BufferError("buffer_post_invalid") from None
    return post


def record_result(db, row, token, post):
    status, reason = {
        "sent": ("sent", None),
        "error": ("error", "buffer_publish_error"),
        "draft": ("held", "buffer_requires_attention"),
        "needs_approval": ("held", "buffer_requires_attention"),
    }.get(post["status"], ("submitted", None))
    finish(db, row, token, status, reason, post=post)


def process_buffer_x():
    """Discover prospective public transitions and advance at most one durable row."""
    if not enabled():
        return False
    with connect() as db:
        # ponytail: one session lock serializes scans and network calls; shard if volume warrants.
        if not db.execute("SELECT pg_try_advisory_lock(710307) AS locked").fetchone()["locked"]:
            return False
        try:
            configuration()
            with httpx.Client(timeout=30, follow_redirects=False) as client:
                state = activate(db, client)
                observe("buffer", "activation_check", "success", conn=db)
                db.execute("""UPDATE newsletter_buffer_x_state SET error=NULL,checked_at=clock_timestamp()
                    WHERE id=1""")
                db.execute("""INSERT INTO newsletter_buffer_x_outbox(story_id)
                    SELECT story_id FROM newsletter_publications
                    WHERE ghost_id IS NOT NULL OR delivered_at IS NOT NULL OR published_revision>0
                    ON CONFLICT DO NOTHING""")
                with db.transaction():
                    expired = db.execute("""WITH expired AS (
                        SELECT story_id,claim_token FROM newsletter_buffer_x_outbox
                        WHERE status='processing' AND lease_until<clock_timestamp() FOR UPDATE)
                        UPDATE newsletter_buffer_x_outbox b SET
                        status=CASE WHEN b.mutation_pending THEN 'held' WHEN b.buffer_post_id IS NOT NULL
                            THEN 'submitted' ELSE 'failed' END,
                        reason_code=CASE WHEN b.mutation_pending THEN 'create_outcome_unknown' ELSE 'claim_expired' END,
                        claim_token=NULL,lease_until=NULL FROM expired
                        WHERE b.story_id=expired.story_id
                        RETURNING b.story_id,b.mutation_pending,b.buffer_post_id,expired.claim_token""").fetchall()
                    for lost in expired:
                        scope = {"kind": "task", "id": "buffer:" + str(lost["story_id"])}
                        refs = {"story_id": lost["story_id"], "buffer_id": lost["buffer_post_id"],
                                "evidence": {"table": "newsletter_buffer_x_outbox", "key": {"story_id": str(lost["story_id"])}}}
                        observe("buffer", "delivery", "failure", code="claim_expired", conn=db,
                                scope=scope, references=refs, attempt_id=lost["claim_token"])
                        if lost["mutation_pending"]:
                            observe("buffer", "delivery", "uncertain", code="buffer_held", conn=db,
                                    scope=scope, references=refs, attempt_id=lost["claim_token"])
                token = uuid4()
                with db.transaction():
                    row = db.execute("""SELECT b.*,p.integration_id,p.ghost_id FROM newsletter_buffer_x_outbox b
                        JOIN newsletter_publications p ON p.story_id=b.story_id
                        WHERE (b.status IN ('waiting','failed','submitted')
                            OR (b.status='held' AND b.buffer_post_id IS NOT NULL))
                        AND (b.buffer_post_id IS NOT NULL OR b.mutation_pending
                            OR p.ghost_id IS NOT NULL OR p.delivered_at IS NOT NULL OR p.published_revision>0)
                        AND b.available_at<=clock_timestamp()
                        ORDER BY b.available_at,b.story_id FOR UPDATE OF b SKIP LOCKED LIMIT 1""").fetchone()
                    if row is None:
                        return False
                    db.execute("""UPDATE newsletter_buffer_x_outbox SET status='processing',claim_token=%s,
                        lease_until=clock_timestamp()+interval '5 minutes',attempts=attempts+1
                        WHERE story_id=%s""", (token, row["story_id"]))
                try:
                    if row["buffer_post_id"]:
                        post = validated_result(graphql(client, GET_POST, {"id": row["buffer_post_id"]}).get("post"))
                        if (post["id"] != row["buffer_post_id"] or post.get("channelId") != row["channel_id"]
                                or post.get("text") != row["payload"]["text"]):
                            raise BufferError("buffer_identity_mismatch")
                        record_result(db, row, token, post)
                        return True
                    if row["mutation_pending"]:
                        finish(db, row, token, "held", "create_outcome_unknown")
                        return True
                    deleted = db.execute("""SELECT 1 FROM newsletter_draft_actions
                        WHERE ghost_post_id=%s AND action='delete'""", (row["ghost_id"],)).fetchone()
                    if deleted:
                        finish(db, row, token, "excluded", "ghost_deleted")
                        return True
                    post = publication.lookup(client, row)
                    if not is_public_news(post):
                        finish(db, row, token, "waiting", "awaiting_public_news")
                        return True
                    if published_at(post) < state["activated_at"]:
                        finish(db, row, token, "excluded", "before_activation")
                        return True
                    if not post.get("feature_image"):
                        finish(db, row, token, "waiting", "awaiting_image", delay=30)
                        return True
                    payload = post_payload(post, state["channel_id"])
                    if row["payload"] is not None and payload != row["payload"]:
                        finish(db, row, token, "held", "ghost_payload_changed")
                        return True
                    validate_image(client, payload["assets"][0]["image"]["url"])
                    # Validate the frozen channel is still connected before a new create.
                    channels = get_channels(client, state["organization_id"])
                    if not any(c["id"] == state["channel_id"] and c["service"] == "twitter"
                               and not c["isDisconnected"] and not c["isLocked"] for c in channels):
                        raise BufferError("x_channel_unavailable")
                    current = publication.lookup(client, row)
                    if (not is_public_news(current) or published_at(current) < state["activated_at"]
                            or post_payload(current, state["channel_id"]) != payload):
                        finish(db, row, token, "waiting", "ghost_changed_before_create")
                        return True
                    if db.execute("""SELECT 1 FROM newsletter_draft_actions
                            WHERE ghost_post_id=%s AND action='delete'""", (current["id"],)).fetchone():
                        finish(db, row, token, "excluded", "ghost_deleted")
                        return True
                    # Commit the exact payload and uncertainty barrier BEFORE the HTTP call.
                    with db.transaction():
                        owned = db.execute("""UPDATE newsletter_buffer_x_outbox SET payload=%s,
                            channel_id=%s,ghost_post_id=%s,mutation_pending=true
                            WHERE story_id=%s AND claim_token=%s AND status='processing'
                            AND NOT mutation_pending AND lease_until>clock_timestamp() RETURNING story_id""",
                            (Jsonb(payload), state["channel_id"], current["id"], row["story_id"], token)).fetchone()
                    if not owned:
                        return True
                    row["mutation_pending"] = True
                    result = graphql(client, CREATE_POST, {"input": payload}).get("createPost")
                    if isinstance(result, dict) and result.get("__typename") == "PostActionSuccess":
                        record_result(db, row, token, validated_result(result.get("post")))
                    else:
                        # Even explicit rejection is terminal: no automatic second creation.
                        finish(db, row, token, "held", "buffer_create_rejected" if isinstance(result, dict)
                               and isinstance(result.get("message"), str) else "create_outcome_unknown")
                except ServiceError as exc:
                    reason = str(exc) if isinstance(exc, BufferError) else "ghost_or_image_unavailable"
                    finish(db, row, token, "held" if row["mutation_pending"] else "failed", reason,
                           delay=min(3600, 30 * 2 ** min(row["attempts"], 7)))
                return True
        except ServiceError as exc:
            observe("buffer", "activation_check", "failure")
            reason = str(exc) if isinstance(exc, BufferError) else "ghost_baseline_unavailable"
            db.execute("""UPDATE newsletter_buffer_x_state SET error=%s,checked_at=clock_timestamp()
                WHERE id=1""", (reason,))
            return False


def buffer_loop(interval):
    while True:
        heartbeat("buffer")
        try:
            for _ in range(10):
                if not process_buffer_x():
                    break
        except Exception:
            observe("buffer", "loop", "failure", code="loop_failed")
            # DB failure after a create leaves its persisted barrier intact.
            logging.warning("Buffer X processing unavailable; saved barriers retained")
        else:
            observe("buffer", "loop", "expected", code="loop_pass_completed")
        time.sleep(interval)
