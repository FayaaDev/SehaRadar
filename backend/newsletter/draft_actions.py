"""One durable human action per managed draft; uncertain writes only reconcile."""
import os
import json
from html import escape
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException
from psycopg.types.json import Jsonb

from newsletter import publication
from newsletter.db import connect
from newsletter.feedback import SEMANTICS_VERSION, current_feedback, feedback_state, write_feedback
from newsletter.services import ServiceError


def mapping_for(db, ghost_post_id):
    mapping = db.execute("""SELECT p.story_id,j.source_url FROM newsletter_publications p
        JOIN newsletter_stories s ON s.id=p.story_id JOIN newsletter_jobs j ON j.id=s.job_id
        WHERE p.ghost_id=%s""", (ghost_post_id,)).fetchone()
    if mapping is None:
        raise HTTPException(404, "Managed draft not found")
    return mapping


def accept_staff_feedback(ghost_post_id, label, *, ghost_staff_id):
    with connect() as db:
        db.execute("SELECT pg_advisory_lock(710301)")
        mapping = db.execute("SELECT story_id FROM newsletter_publications WHERE ghost_id=%s",
                             (ghost_post_id,)).fetchone()
        if mapping is None:
            raise HTTPException(404, "Record not found")
        action = {"like": "publish", "ignore": "delete", "clear": None}[label]
        previous = previous_action(db, ghost_post_id, action)
        if previous:
            event = db.execute("SELECT label,id AS event_id FROM newsletter_feedback_events WHERE id=%s",
                               (previous["event_id"],)).fetchone()
            return {**feedback_state(event), "action": perform(db, previous)}
        post = current_draft(ghost_post_id)
        with db.transaction():
            event = write_feedback(db, mapping["story_id"], label, ghost_staff_id=ghost_staff_id)
            if event is None:
                raise HTTPException(404, "Record not found")
            row = (persist_intent(db, ghost_post_id, event["event_id"], action)
                   if label != "clear" else None)
        return {**feedback_state(event), "action": perform(db, row, post) if row else None}


def accept_telegram_feedback(ghost_post_id, label, *, telegram_user_id, telegram_chat_id,
                             callback_id, message_id, statement=None, statement_message_id=None):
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
                           (callback_id,)).fetchone()
        replayed = event is not None
        if replayed:
            if (event["telegram_ghost_post_id"], event["label"], event["telegram_user_id"],
                    event["telegram_chat_id"], event["telegram_message_id"]) != (
                    ghost_post_id, label, telegram_user_id, telegram_chat_id, message_id):
                raise HTTPException(409, "Telegram callback identity already used")
            story_id, event_id = event["story_id"], event["id"]
            accepted = db.execute("SELECT * FROM newsletter_draft_actions WHERE event_id=%s", (event_id,)).fetchone()
            if ((accepted or {}).get("statement"), (accepted or {}).get("statement_message_id")) != (
                    statement, statement_message_id):
                raise HTTPException(409, "Telegram callback identity already used")
        else:
            if telegram_chat_id != chat_id:
                raise HTTPException(403, "Telegram chat not allowed")
            mapping = mapping_for(db, ghost_post_id)
            action = {"like": "publish", "ignore": "delete", "clear": None}[label]
            previous = previous_action(db, ghost_post_id, action)
            if previous:
                raise HTTPException(409, "Draft action already accepted")
            legacy_callback = db.execute("SELECT 1 FROM newsletter_telegram_publications WHERE callback_id=%s",
                                         (callback_id,)).fetchone()
            if legacy_callback:
                raise HTTPException(409, "Telegram callback identity already used")
            post = current_draft(ghost_post_id)
            if statement is not None:
                statement_document(post, statement)
            story_id = mapping["story_id"]
            with db.transaction():
                event = write_feedback(db, story_id, label, semantics_version=SEMANTICS_VERSION,
                    telegram_user_id=telegram_user_id, telegram_chat_id=telegram_chat_id,
                    telegram_message_id=message_id, telegram_callback_id=callback_id,
                    telegram_ghost_post_id=ghost_post_id)
                event_id = event["event_id"]
                if label != "clear":
                    persist_intent(db, ghost_post_id, event_id, action,
                        statement=statement, statement_message_id=statement_message_id)
        # Old callback replays never create action intent (no historical backfill).
        row = db.execute("SELECT * FROM newsletter_draft_actions WHERE event_id=%s", (event_id,)).fetchone()
        result = perform(db, row, None if replayed else post) if row else None
        return {"feedback": current_feedback(db, story_id), "event_id": event_id,
                "replayed": replayed, "action": result}


def read_posts(*, ghost_post_id=None, all_states=False):
    params = {"filter": "type:post+status:draft" if ghost_post_id is None else
              f"type:post+id:{ghost_post_id}+status:[draft,published,scheduled]",
              "limit": "all", "order": "updated_at desc", "formats": "html,lexical"}
    with httpx.Client(timeout=30, follow_redirects=False) as client:
        if all_states:
            # Ghost /posts excludes Pages regardless of its filter; check both resources.
            posts = []
            for resource, kind in (("posts", "post"), ("pages", "page")):
                params["filter"] = f"type:{kind}+id:{ghost_post_id}+status:[draft,published,scheduled,sent]"
                posts.extend(publication.request(client, "GET", "", resource=resource, params=params))
        else:
            posts = publication.request(client, "GET", "", params=params)
    if not all(isinstance(post, dict) and isinstance(post.get("id"), str)
               and isinstance(post.get("status"), str) and isinstance(post.get("type", "post"), str)
               for post in posts):
        raise ServiceError("Invalid Ghost draft response")
    return posts


def published_result(post, ghost_post_id):
    if post.get("id") != ghost_post_id or post.get("status") != "published":
        raise ServiceError("Ghost publication not confirmed")
    url = post.get("url")
    try:
        if not isinstance(url, str):
            raise ValueError
        parsed, origin = urlsplit(url), urlsplit(os.environ["GHOST_PUBLIC_URL"])
        if (not url or len(url) > 2048
                or (parsed.scheme, parsed.netloc) != (origin.scheme, origin.netloc)
                or parsed.scheme not in ("http", "https") or not parsed.hostname
                or parsed.username or parsed.password or "\\" in url
                or any(ord(c) <= 32 or ord(c) == 127 for c in url)):
            raise ValueError
    except (ValueError, TypeError, KeyError):
        raise ServiceError("Ghost publication URL unavailable") from None
    return {"ghost_post_id": ghost_post_id, "status": "published", "url": url}


def current_draft(ghost_post_id):
    posts = read_posts(ghost_post_id=ghost_post_id)
    if not posts:
        raise HTTPException(404, "Managed draft not found")
    if len(posts) != 1 or posts[0]["id"] != ghost_post_id:
        raise ServiceError("Invalid Ghost draft response")
    post = posts[0]
    if post["status"] != "draft" and post.get("type", "post") == "post":
        raise HTTPException(409, "Post is no longer a draft", headers={"X-EpiNews-Error": "post_not_draft"})
    if post["status"] != "draft" or post.get("type", "post") != "post":
        raise HTTPException(409, "Only current managed drafts accept actions")
    if not all(isinstance(post.get(key), str) for key in ("title", "html", "updated_at")) or not post["updated_at"]:
        raise ServiceError("Invalid Ghost draft response")
    return post


def previous_action(db, ghost_post_id, action, *, check_legacy=True):
    """Caller holds session lock 710301; old publication barriers remain authoritative."""
    row = db.execute("SELECT * FROM newsletter_draft_actions WHERE ghost_post_id=%s",
                     (ghost_post_id,)).fetchone()
    legacy = db.execute("SELECT * FROM newsletter_telegram_publications WHERE ghost_post_id=%s",
                        (ghost_post_id,)).fetchone()
    if check_legacy and legacy:
        raise HTTPException(409, "Publication already requested; confirm status in Ghost")
    if row and row["action"] != action:
        raise HTTPException(409, "A different draft action was already accepted")
    return row


def stored_result(db, ghost_post_id):
    """Read the durable barrier without reconciling or mutating Ghost."""
    row = db.execute("SELECT result FROM newsletter_draft_actions WHERE ghost_post_id=%s",
                     (ghost_post_id,)).fetchone()
    if row:
        return row["result"]
    legacy = db.execute("SELECT result FROM newsletter_telegram_publications WHERE ghost_post_id=%s",
                        (ghost_post_id,)).fetchone()
    if legacy:
        return legacy["result"] or {"ghost_post_id": ghost_post_id, "status": "uncertain"}
    return None


def statement_html(statement):
    return ('<aside class="epinews-expert-statement" dir="rtl"><p><strong>خبراء رادار صحة:</strong> '
            + escape(statement) + '</p></aside>')


def statement_document(post, statement):
    try:
        document = json.loads(post["lexical"])
        children = document["root"]["children"]
        if not isinstance(children, list) or not all(isinstance(node, dict) for node in children):
            raise ValueError
        if any("epinews-expert-statement" in node.get("html", "") for node in children):
            raise ValueError
    except (KeyError, TypeError, ValueError, AttributeError):
        raise HTTPException(409, "Draft Lexical body unavailable or already contains a statement") from None
    children.insert(0, {"type": "html", "version": 1, "html": statement_html(statement)})
    return json.dumps(document, ensure_ascii=False)


def statement_confirmed(post, statement):
    if statement is None:
        return True
    try:
        first = json.loads(post["lexical"])["root"]["children"][0]
        return first.get("type") == "html" and first.get("html") == statement_html(statement)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        return False


def persist_intent(db, ghost_post_id, event_id, action, *, statement=None, statement_message_id=None):
    return db.execute("""INSERT INTO newsletter_draft_actions
        (ghost_post_id,event_id,action,result,statement,statement_message_id)
        VALUES (%s,%s,%s,%s,%s,%s) RETURNING *""",
        (ghost_post_id, event_id, action, Jsonb({"ghost_post_id": ghost_post_id, "status": "uncertain"}),
         statement, statement_message_id)).fetchone()


def perform(db, row, post=None):
    """A post is supplied only immediately after committing a fresh intent."""
    result = row["result"]
    if result["status"] != "uncertain":
        return result
    ghost_post_id, action = row["ghost_post_id"], row["action"]
    try:
        if post is None:
            posts = read_posts(ghost_post_id=ghost_post_id, all_states=action == "delete")
            if action == "delete" and not posts:
                result = {"ghost_post_id": ghost_post_id, "status": "deleted"}
            elif (action == "publish" and len(posts) == 1 and posts[0]["status"] == "published"
                  and statement_confirmed(posts[0], row.get("statement"))):
                result = published_result(posts[0], ghost_post_id)
        else:
            with httpx.Client(timeout=30, follow_redirects=False) as client:
                if action == "publish":
                    changes = {"updated_at": post["updated_at"], "status": "published",
                               "published_at": datetime.now(timezone.utc).isoformat()}
                    params = {"save_revision": "true"}
                    if row.get("statement") is not None:
                        changes["lexical"] = statement_document(post, row["statement"])
                        params["formats"] = "html,lexical"
                    updated = publication.request(client, "PUT", ghost_post_id + "/",
                        params=params, json={"posts": [changes]})
                    if len(updated) != 1 or not isinstance(updated[0], dict):
                        raise ServiceError("Ghost publication not confirmed")
                    if statement_confirmed(updated[0], row.get("statement")):
                        result = published_result(updated[0], ghost_post_id)
                else:
                    # Ghost 6.67.0 DELETE accepts only id/include, not updated_at or If-Match.
                    # Even bulkDestroy selects IDs before deleting without a revision predicate.
                    # Recheck immediately, but native Ghost edits/publication can still race DELETE.
                    current_draft(ghost_post_id)
                    publication.request(client, "DELETE", ghost_post_id + "/")
                    result = {"ghost_post_id": ghost_post_id, "status": "deleted"}
    except publication.GhostError as exc:
        if post is not None and exc.definitive:
            result = {"ghost_post_id": ghost_post_id, "status": "failed"}
    except HTTPException:
        if post is not None:
            result = {"ghost_post_id": ghost_post_id, "status": "failed"}
    except ServiceError:
        pass
    db.execute("UPDATE newsletter_draft_actions SET result=%s WHERE ghost_post_id=%s",
               (Jsonb(result), ghost_post_id))
    return result
