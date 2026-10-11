"""Outgoing social webhooks: announce stories published in Ghost to IFTTT, Make or similar.

Each target is known only by a hash of its URL: the URL carries the service key, so it is never
stored, logged or returned. Directly published stories are sent automatically once per target;
drafts are sent by an editor after publishing them in Ghost. Only failures proving nothing was
received (no connection, or a 4xx answer) retry automatically. Any other outcome, including an
interrupted send, is 'uncertain' and waits for an editor's explicit resend: a duplicate post on
X or Instagram is worse than a missing one.
"""

import hashlib
import logging
import os
import re
from urllib.parse import urlsplit

import httpx

from newsletter.db import connect
from newsletter.publication import configuration_error, enabled, lookup
from newsletter.services import ServiceError

MAX_ATTEMPTS = 3
X_URL_LENGTH = 23  # X counts every link as 23 characters.
X_LIMIT = 280
X_TAGS = "#رادار_صحة"
INSTAGRAM_TAGS = "#رادار_صحة #صحة_عامة"
INSTAGRAM_LIMIT = 2200


def targets():
    """{hash: (url, host)} from SOCIAL_WEBHOOK_URLS (HTTPS, separated by spaces or commas)."""
    found = {}
    for value in re.split(r"[\s,]+", os.getenv("SOCIAL_WEBHOOK_URLS", "").strip()):
        if not value:
            continue
        try:
            url = urlsplit(value)
            if (url.scheme != "https" or not url.hostname or url.username or url.password or url.fragment
                    or url.port == 0 or len(value) > 2048 or any(ord(c) <= 32 or ord(c) == 127 for c in value)):
                raise ValueError
        except ValueError:
            raise ServiceError("SOCIAL_WEBHOOK_URLS must list HTTPS webhook addresses separated by spaces or commas") from None
        found[hashlib.sha256(value.encode()).hexdigest()] = (value, url.hostname)
    return found


def social_error():
    try:
        targets()
    except ServiceError as exc:
        return str(exc)
    return None


def x_text(title, url):
    room = X_LIMIT - X_URL_LENGTH - len(X_TAGS) - 4
    title = title if len(title) <= room else title[:room - 1].rstrip() + "…"
    return f"{title}\n\n{url}\n{X_TAGS}"


def instagram_caption(title, body, source):
    tail = f"\n\nالمصدر: {source}\nالتفاصيل عبر الرابط في النبذة.\n{INSTAGRAM_TAGS}"
    text = f"{title}\n\n{body}"
    room = INSTAGRAM_LIMIT - len(tail)
    return (text if len(text) <= room else text[:room - 1].rstrip() + "…") + tail


def payload(row, post):
    """IFTTT reads value1-3; Make and other services can use the named fields."""
    title = post["title"] if isinstance(post.get("title"), str) and post["title"].strip() else row["headline"]
    image = post.get("feature_image") if isinstance(post.get("feature_image"), str) else None
    text = x_text(title, post["url"])
    return {"value1": text, "value2": post["url"], "value3": image or "",
            "event": "story_published", "story_id": row["story_id"], "title": title, "url": post["url"],
            "image_url": image, "x_text": text, "topic": row["topic"], "source": row["source_title"],
            "instagram_caption": instagram_caption(title, row["body"], row["source_title"])}


def enqueue(db, found):
    for target, (_, host) in found.items():
        db.execute("""INSERT INTO newsletter_social_targets(target,host) VALUES (%s,%s)
            ON CONFLICT (target) DO NOTHING""", (target, host))
    # Automatic only for posts made public on delivery, after the target was added: adding a
    # webhook never announces the back catalogue.
    db.execute("""INSERT INTO newsletter_social_deliveries(story_id,target)
        SELECT p.story_id,t.target FROM newsletter_publications p JOIN newsletter_social_targets t
        ON t.target = ANY(%s) AND p.delivered_at >= t.activated_at
        WHERE p.status='published' AND p.ghost_status='published'
        ON CONFLICT DO NOTHING""", (list(found),))


def settle(db, row, status, error=None, retry_minutes=None):
    db.execute("""UPDATE newsletter_social_deliveries SET status=%s,error=%s,updated_at=now(),
        delivered_at=CASE WHEN %s='delivered' THEN now() ELSE delivered_at END,
        available_at=CASE WHEN %s::integer IS NULL THEN available_at ELSE now()+(%s::integer * interval '1 minute') END
        WHERE story_id=%s AND target=%s""",
               (status, error, status, retry_minutes, retry_minutes, row["story_id"], row["target"]))


def send(url, body):
    """Returns (status, error). Error messages never include the URL."""
    try:
        with httpx.Client(timeout=30, follow_redirects=False) as client:
            response = client.post(url, json=body)
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
        return "failed", "Webhook unreachable; nothing was sent"
    except (httpx.HTTPError, httpx.InvalidURL):
        return "uncertain", "Webhook outcome unknown; check X and Instagram before resending"
    if response.is_success:
        return "delivered", None
    if 400 <= response.status_code < 500 and response.status_code != 408:
        return "failed", f"Webhook rejected the request (HTTP {response.status_code}); check the applet or scenario"
    return "uncertain", f"Webhook answered HTTP {response.status_code}; check X and Instagram before resending"


def process_social():
    """Worker hook: send one due delivery. Returns True when it did work."""
    if not enabled() or configuration_error() or social_error():
        return False
    found = targets()
    if not found:
        return False
    with connect() as db:
        if not db.execute("SELECT pg_try_advisory_lock(710306) AS locked").fetchone()["locked"]:
            return False
        try:
            with db.transaction():
                enqueue(db, found)
                # A send interrupted mid-flight may have reached the service: never repeat it automatically.
                db.execute("""UPDATE newsletter_social_deliveries SET status='uncertain',updated_at=now(),
                    error='Delivery was interrupted; check X and Instagram before resending'
                    WHERE status='sending' AND updated_at < now()-interval '10 minutes'""")
            row = db.execute("""SELECT d.story_id,d.target,d.attempts,p.integration_id,p.ghost_id,s.headline,s.body,
                j.source_title,c.name AS topic
                FROM newsletter_social_deliveries d JOIN newsletter_publications p ON p.story_id=d.story_id
                JOIN newsletter_stories s ON s.id=d.story_id JOIN newsletter_jobs j ON j.id=s.job_id
                JOIN newsletter_columns c ON c.id=s.column_id
                WHERE d.target = ANY(%s) AND d.status IN ('pending','failed') AND d.attempts < %s
                AND d.available_at <= now() AND p.status='published'
                ORDER BY d.available_at,d.story_id LIMIT 1""", (list(found), MAX_ATTEMPTS)).fetchone()
            if row is None:
                return False
            # Ghost owns the post after handoff: announce its current title, address and picture.
            try:
                with httpx.Client(timeout=30, follow_redirects=False) as client:
                    post = lookup(client, row)
            except ServiceError:
                settle(db, row, "failed", "Ghost unavailable; nothing was sent, will retry", retry_minutes=10)
                return True
            if not post or post.get("status") != "published":
                db.execute("""UPDATE newsletter_social_deliveries SET status='failed',attempts=%s,updated_at=now(),
                    error='Ghost post is not published; publish it in Ghost, then send again'
                    WHERE story_id=%s AND target=%s""", (MAX_ATTEMPTS, row["story_id"], row["target"]))
                return True
            body = payload(row, post)
            # The barrier: from here on an interruption is recorded as uncertain, never resent.
            db.execute("""UPDATE newsletter_social_deliveries SET status='sending',attempts=attempts+1,error=NULL,
                updated_at=now() WHERE story_id=%s AND target=%s""", (row["story_id"], row["target"]))
            status, error = send(found[row["target"]][0], body)
            settle(db, row, status, error, retry_minutes=10 * (row["attempts"] + 1) if status == "failed" else None)
            if status != "delivered":
                logging.warning("Social webhook delivery for story %s: %s", row["story_id"], status)
            return True
        finally:
            db.execute("SELECT pg_advisory_unlock(710306)")


def request_send(story_id, resend=False):
    """Editor action: queue the story for every target. Returns the number of targets queued."""
    found = targets()
    if not found:
        raise LookupError("Configure SOCIAL_WEBHOOK_URLS to send stories to social media")
    with connect() as db, db.transaction():
        publication = db.execute("SELECT status FROM newsletter_publications WHERE story_id=%s FOR UPDATE",
                                 (story_id,)).fetchone()
        if publication is None or publication["status"] != "published":
            raise ValueError("Send to social media after the story reaches Ghost")
        for target, (_, host) in found.items():
            db.execute("""INSERT INTO newsletter_social_targets(target,host) VALUES (%s,%s)
                ON CONFLICT (target) DO NOTHING""", (target, host))
        current = {row["target"]: row["status"] for row in db.execute(
            """SELECT target,status FROM newsletter_social_deliveries WHERE story_id=%s AND target = ANY(%s)
            FOR UPDATE""", (story_id, list(found)))}
        if "sending" in current.values():
            raise ValueError("Social media delivery in progress")
        queue = [t for t in found if resend or current.get(t) not in ("delivered", "uncertain")]
        if not queue:
            raise ValueError("Already sent, or the outcome is unknown; check X and Instagram, then confirm the resend")
        for target in queue:
            db.execute("""INSERT INTO newsletter_social_deliveries(story_id,target) VALUES (%s,%s)
                ON CONFLICT (story_id,target) DO UPDATE SET status='pending',attempts=0,error=NULL,
                available_at=now(),updated_at=now()""", (story_id, target))
    return len(queue)
