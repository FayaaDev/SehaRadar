"""One durable human action per managed draft; uncertain writes only reconcile."""
import os
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException
from psycopg.types.json import Jsonb

from newsletter import publication
from newsletter.services import ServiceError


def read_posts(*, ghost_post_id=None, all_states=False):
    params = {"filter": "type:post+status:draft" if ghost_post_id is None else
              f"type:post+id:{ghost_post_id}+status:[draft,published,scheduled]",
              "limit": "all", "order": "updated_at desc", "formats": "html"}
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


def persist_intent(db, ghost_post_id, event_id, action):
    return db.execute("""INSERT INTO newsletter_draft_actions(ghost_post_id,event_id,action,result)
        VALUES (%s,%s,%s,%s) RETURNING *""",
        (ghost_post_id, event_id, action, Jsonb({"ghost_post_id": ghost_post_id, "status": "uncertain"}))).fetchone()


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
            elif (action == "publish" and len(posts) == 1 and posts[0]["status"] == "published"):
                result = published_result(posts[0], ghost_post_id)
        else:
            with httpx.Client(timeout=30, follow_redirects=False) as client:
                if action == "publish":
                    updated = publication.request(client, "PUT", ghost_post_id + "/", params={"save_revision": "true"},
                        json={"posts": [{"updated_at": post["updated_at"], "status": "published",
                                         "published_at": datetime.now(timezone.utc).isoformat()}]})
                    if len(updated) != 1 or not isinstance(updated[0], dict):
                        raise ServiceError("Ghost publication not confirmed")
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
