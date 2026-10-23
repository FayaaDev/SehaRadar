"""Durable Ghost outbox. A persisted mutation barrier survives lost DB sessions.

Never repeat an uncertain creation: only a read proving the sent revision reached
Ghost clears its barrier. Confirmed handoff makes Ghost the editorial owner;
legacy updates reconcile identity without writing. An absent post cannot prove
that a timed-out POST failed.
"""

import base64
import hashlib
import hmac
import html
import json
import logging
import os
import re
import time
from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import httpx
import psycopg

from newsletter.db import connect, record_event
from newsletter.monitoring_events import _bounded
from newsletter.monitoring_observations import heartbeat, observe
from newsletter import assessment, source_assessment
from newsletter.images import ILLUSTRATION_LABEL, bounded_json, generate_image, image_type
from newsletter.services import ServiceError, SourceFreshnessError, require_fresh_source
from newsletter.screening import check_relevance, relevance_configuration, RELEVANCE_VERSION, MIN_HEALTH_CONFIDENCE

SOURCE_IMAGE_POLICIES = ("source-first-v1", "telegram-upload-v1")


def source_image_caption(row):
    if row.get("image_policy") == "telegram-upload-v1":
        return "<br>".join(html.escape(row.get(key) or "") for key in ("caption", "credit") if row.get(key))
    return "المصدر: " + html.escape(row["source_title"])


def enabled():
    return os.getenv("GHOST_PUBLISHING_ENABLED", "false").lower() == "true"


def ghost_only():
    return os.getenv("EPINEWS_GHOST_ONLY", "false").lower() == "true"


def compact_assessment_tags(current, *, enabled):
    """None defers handoff; tags describe only the original generated snapshot."""
    prefix = "jev-original-snapshot-"
    if (enabled and current and current["status"] == "complete" and current["eligible"]
            and current["fidelity_verdict"] == "draftable"
            and current["fidelity_confidence"] >= assessment.MIN_FIDELITY_CONFIDENCE):
        return [prefix + "verdict-" + current["fidelity_verdict"].replace("_", "-"),
                prefix + assessment.RUBRIC_VERSION,
                prefix + f"confidence-{current['fidelity_confidence']:.2f}".replace(".", "-")]
    return None


def withhold_coverage(db, row, token, assessment_id=None):
    """Hold the frozen preference decision until a qualifying new assessment."""
    held = db.execute("""UPDATE newsletter_publications SET status='blocked',claim_token=NULL,
        lease_until=NULL,attempts=attempts-1,error='coverage_withheld: frozen coverage preference rejected initial draft',
        assessment_hold_id=%s,assessment_hold_reason='coverage_preference'
        WHERE story_id=%s AND claim_token=%s AND status='processing'
        AND lease_until>clock_timestamp() RETURNING story_id""", (assessment_id, row["story_id"], token)).fetchone()
    if held:
        record_event(db, row["job_id"], "publication_blocked", revision=row["revision"])


def require_source_assessment(db, row, *, lock=False):
    current = source_assessment.status(db, row["job_id"], lock=lock)
    if (not source_assessment.enabled() or current["job_policy"] != source_assessment.POLICY
            or current["status"] != "complete" or not current["eligible"]
            or current["id"] is None or row["source_assessment_id"] != current["id"]):
        raise ServiceError("Source assessment held: exact qualifying generation assessment required")
    health = current["result"]["health"]
    return ["jev-original-source-" + source_assessment.POLICY,
            "jev-original-source-health-" + health["choice"].replace("_", "-"),
            f"jev-original-source-confidence-{health['confidence']:.2f}".replace(".", "-")]


def hold_legacy_delivery(db, row, token):
    if not db.execute("""SELECT 1 FROM newsletter_state WHERE id=1
            AND source_assessment_activated_at IS NOT NULL""").fetchone():
        return False
    held = db.execute("""UPDATE newsletter_publications SET status='blocked',claim_token=NULL,
        lease_until=NULL,attempts=attempts-1,error='Legacy initial delivery held: source policy transition not authorized'
        WHERE story_id=%s AND claim_token=%s AND status='processing'
        AND lease_until>clock_timestamp() RETURNING story_id""", (row["story_id"], token)).fetchone()
    if held:
        record_event(db, row["job_id"], "publication_blocked", revision=row["revision"])
    return True


def release_assessment_holds(db, story_id=None):
    """Only a newer explicit eligible decision can release its assessment-owned hold."""
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(710301)")
        if db.execute("""SELECT 1 FROM newsletter_state WHERE id=1
                AND source_assessment_activated_at IS NOT NULL""").fetchone():
            return
        held = db.execute("""SELECT story_id,assessment_hold_id,assessment_hold_reason
            FROM newsletter_publications WHERE status='blocked' AND assessment_hold_id IS NOT NULL
            AND assessment_hold_reason IN ('assessment_inconclusive','assessment_rejected','coverage_preference')
            AND ghost_id IS NULL AND published_revision=0 AND delivered_at IS NULL AND NOT mutation_pending
            AND (%s::bigint IS NULL OR story_id=%s)""", (story_id, story_id)).fetchall()
        for row in held:
            current = assessment.assessment_status(db, row["story_id"], lock=True)
            if (not assessment.enabled() or not current["eligible"]
                    or not current["coverage_ready"] or current["coverage_withheld"]
                    or current["id"] <= row["assessment_hold_id"]):
                continue
            explicit = db.execute("""SELECT 1 FROM newsletter_assessments WHERE id=%s
                AND context->>'automatic' IS DISTINCT FROM 'true'""", (current["id"],)).fetchone()
            if explicit:
                db.execute("""UPDATE newsletter_publications SET status='pending',available_at=clock_timestamp(),
                    error=NULL,assessment_hold_id=NULL,assessment_hold_reason=NULL
                    WHERE story_id=%s AND status='blocked' AND assessment_hold_id=%s
                    AND assessment_hold_reason=%s AND ghost_id IS NULL AND published_revision=0
                    AND delivered_at IS NULL AND NOT mutation_pending""",
                    (row["story_id"], row["assessment_hold_id"], row["assessment_hold_reason"]))


def configuration():
    """Internal HTTP hosts are intentional; credentials and URL queries are not."""
    base = os.getenv("GHOST_API_URL", "").strip().rstrip("/")
    key = os.getenv("GHOST_ADMIN_API_KEY", "").strip()
    try:
        url = urlsplit(base)
        if (url.scheme not in ("http", "https") or not url.hostname or url.username
                or url.password or url.query or url.fragment or url.port == 0
                or any(ord(c) <= 32 for c in base)
                or not re.fullmatch(r"[0-9a-fA-F]{24}:[0-9a-fA-F]{64}", key)):
            raise ValueError
    except ValueError:
        raise ServiceError("Configure valid GHOST_API_URL and GHOST_ADMIN_API_KEY") from None
    # Match deployment's origin-only contract; never derive forwarding from a caller.
    public = os.getenv("GHOST_PUBLIC_URL", "")
    try:
        if not re.fullmatch(r"https?://[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?(?::[0-9]{1,5})?/?", public):
            raise ValueError
        origin = urlsplit(public)
        if origin.port == 0:
            raise ValueError
    except ValueError:
        raise ServiceError("Configure GHOST_PUBLIC_URL as an HTTP(S) origin without credentials, path or query") from None
    return base, key, origin


def configuration_error():
    try:
        configuration()
    except ServiceError as exc:
        return str(exc)
    return None


def jwt(key):
    kid, secret = key.split(":")
    def encode(value):
        return base64.urlsafe_b64encode(json.dumps(value, separators=(",", ":")).encode()).rstrip(b"=")
    now = int(time.time())
    message = encode({"alg": "HS256", "typ": "JWT", "kid": kid}) + b"." + encode(
        {"iat": now, "exp": now + 300, "aud": "/admin/"})
    signature = base64.urlsafe_b64encode(hmac.digest(bytes.fromhex(secret), message, hashlib.sha256)).rstrip(b"=")
    return (message + b"." + signature).decode()


class GhostError(ServiceError):
    def __init__(self, message, definitive=False):
        super().__init__(message)
        self.definitive = definitive


def ghost_headers(key, origin):
    return {"Authorization": "Ghost " + jwt(key), "Accept-Version": "v5.0",
            "Host": origin.netloc, "X-Forwarded-Host": origin.netloc,
            "X-Forwarded-Proto": origin.scheme}


def request(client, method, path, *, resource="posts", **kwargs):
    base, key, origin = configuration()
    try:
        response = client.request(method, base + "/ghost/api/admin/" + resource + "/" + path,
                                  headers=ghost_headers(key, origin),
                                  **kwargs)
        if not response.is_success:
            # Only explicit rejection proves no mutation happened. 5xx, transport
            # failures and unexpected responses retain the durable barrier.
            raise GhostError("Ghost request rejected; check integration, permissions and service availability",
                             definitive=response.status_code in (400, 401, 403, 404, 409, 422, 429))
        if method == "DELETE":
            if response.status_code == 204:
                return []
            raise GhostError("Ghost deletion not confirmed; retry only reconciles")
        data = response.json()
        if not isinstance(data.get(resource), list):
            raise ValueError
        return data[resource]
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
        raise GhostError("Ghost connection unavailable; no request was sent, publication will retry", definitive=True) from None
    except (httpx.HTTPError, httpx.InvalidURL):
        raise GhostError("Ghost request outcome unavailable; retry reconciles before any further write") from None
    except (ValueError, TypeError, AttributeError):
        raise GhostError("Invalid Ghost response; retry reconciles before any further write") from None


def validate_image_url(value):
    _, _, origin = configuration()
    try:
        url = urlsplit(value)
        path = unquote(url.path)
        if (not isinstance(value, str) or len(value) > 2048
                or (url.scheme, url.hostname, url.port or (443 if url.scheme == "https" else 80))
                != (origin.scheme, origin.hostname, origin.port or (443 if origin.scheme == "https" else 80))
                or url.username is not None or url.password is not None or url.query or url.fragment
                or "?" in value or "#" in value or "\\" in value or "\\" in path or "%" in path
                or any(ord(c) <= 32 or ord(c) == 127 for c in value + path)
                or not path.startswith("/content/images/") or not path.removeprefix("/content/images/")
                or any(part in (".", "..", "") for part in path.split("/")[3:])):
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        raise GhostError("Ghost returned an invalid image URL; check the canonical public origin") from None
    return value


def upload_image(client, row):
    base, key, origin = configuration()
    mime = image_type(bytes(row["generated_image"]))
    if mime != row["image_mime"]:
        raise GhostError("Stored illustration format is invalid; operator repair required")
    extension = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}[mime]
    try:
        response = bounded_json(client, "POST", base + "/ghost/api/admin/images/upload/", limit=1024 * 1024,
                                headers=ghost_headers(key, origin), data={"purpose": "image"},
                                files={"file": (f"newsroom-{row['integration_id']}.{extension}",
                                                bytes(row["generated_image"]), mime)})
        if not isinstance(response["images"], list) or len(response["images"]) != 1:
            raise ValueError
        return validate_image_url(response["images"][0]["url"])
    except (httpx.HTTPError, httpx.InvalidURL, ServiceError, ValueError, KeyError, IndexError, TypeError) as exc:
        # Upload retries can leave an orphan file, but always reuse saved bytes.
        raise GhostError("Ghost image upload failed or returned an invalid image URL; publication will retry",
                         definitive=getattr(exc, "status_code", None) in (400, 415, 422)) from None


def prepare_image(db, client, row, token):
    # Renew before slow generation (~300s), leaving time for upload and creation.
    # Expired/stolen claims never renew themselves or checkpoint a result.
    with db.transaction():
        owned = db.execute("""UPDATE newsletter_publications SET lease_until=clock_timestamp()+interval '10 minutes'
            WHERE story_id=%s AND claim_token=%s AND status='processing'
            AND lease_until>clock_timestamp() RETURNING story_id""", (row["story_id"], token)).fetchone()
    if not owned:
        return False
    if row.get("source_image_rejected"):
        return True
    if row["generated_image"] is None:
        if row.get("image_policy") in SOURCE_IMAGE_POLICIES:
            if row.get("source_image") is None:
                # AI fallback waits for confirmed publication, including fast-track posts.
                return True
            data, mime = bytes(row["source_image"]), row["source_image_mime"]
        else:
            # Legacy captured articles retain their existing delivery behavior.
            try:
                data, mime = generate_image(client, row)
                observe("image", "generate", "success", references={"story_id": row["story_id"]},
                        scope={"kind": "task", "id": "image:" + str(row["story_id"])}, progress=True)
            except ServiceError:
                observe("image", "generate", "failure", references={"story_id": row["story_id"]},
                        scope={"kind": "task", "id": "image:" + str(row["story_id"])})
                logging.warning("Optional illustration unavailable; delivering article without an image")
                return True
        with db.transaction():
            saved = db.execute("""UPDATE newsletter_publications SET generated_image=%s,image_mime=%s
                WHERE story_id=%s AND claim_token=%s AND status='processing'
                AND lease_until>clock_timestamp() AND generated_image IS NULL
                RETURNING generated_image,image_mime""", (data, mime, row["story_id"], token)).fetchone()
        if not saved:
            return False
        row.update(saved)
    if row["image_url"] is None:
        with db.transaction():
            owned = db.execute("""UPDATE newsletter_publications SET lease_until=clock_timestamp()+interval '10 minutes'
                WHERE story_id=%s AND claim_token=%s AND status='processing'
                AND lease_until>clock_timestamp() RETURNING story_id""", (row["story_id"], token)).fetchone()
        if not owned:
            return False
        try:
            url = upload_image(client, row)
            observe("image", "upload", "success", references={"story_id": row["story_id"]},
                    scope={"kind": "task", "id": "image:" + str(row["story_id"])}, progress=True)
        except GhostError as exc:
            observe("image", "upload", "failure", references={"story_id": row["story_id"]},
                    scope={"kind": "task", "id": "image:" + str(row["story_id"])})
            if not (exc.definitive and row.get("image_policy") in SOURCE_IMAGE_POLICIES and row.get("source_image") is not None):
                raise
            saved = db.execute("""UPDATE newsletter_publications SET source_image_rejected=true,
                generated_image=NULL,image_mime=NULL,image_url=NULL
                WHERE story_id=%s AND claim_token=%s AND status='processing'
                AND lease_until>clock_timestamp() RETURNING story_id""", (row["story_id"], token)).fetchone()
            row.update(generated_image=None, image_mime=None, image_url=None, source_image_rejected=True)
            return bool(saved)
        with db.transaction():
            saved = db.execute("""UPDATE newsletter_publications SET image_url=%s
                WHERE story_id=%s AND claim_token=%s AND status='processing'
                AND lease_until>clock_timestamp() AND image_url IS NULL RETURNING image_url""",
                               (url, row["story_id"], token)).fetchone()
        if not saved:
            return False
        row.update(saved)
    validate_image_url(row["image_url"])
    return True


def identity_tag(row):
    return f"newsroom-{row['integration_id']}"


def revision_tag(row):
    return f"{identity_tag(row)}-r{row['sent_revision']}"


def has_tag(post, slug):
    return any(tag["slug"] == slug and tag["name"] == "#" + slug and tag["visibility"] == "internal"
               for tag in post["tags"])


def render(row):
    body = "".join("<p>" + html.escape(p).replace("\n", "<br>") + "</p>" for p in row["body"].split("\n\n"))
    source = html.escape(row["source_title"])
    url = row["source_url"]
    try:
        parsed = urlsplit(url)
        safe = parsed.scheme in ("http", "https") and parsed.hostname and not parsed.username and not parsed.password
    except ValueError:
        safe = False
    if safe:
        source = f'<a href="{html.escape(url, quote=True)}" rel="noopener noreferrer">{source}</a>'
    published = row.get("source_published_at")
    label = "تاريخ النشر في المصدر" if published is not None else "وقت الالتقاط"
    citation_date = html.escape((published if published is not None else row["captured_at"]).isoformat())
    return body + f'<p>{source} · {label}: <time datetime="{citation_date}">{citation_date}</time></p>'


def validate_post(post, row):
    if (not isinstance(post, dict)
            or not re.fullmatch(r"[0-9a-f]{24}", str(post.get("id", "")))
            or not isinstance(post.get("updated_at"), str) or not post["updated_at"]
            or not isinstance(post.get("html"), str) or not isinstance(post.get("url"), str)
            or not isinstance(post.get("tags"), list)
            or any(not isinstance(tag, dict)
                   or not re.fullmatch(r"[0-9a-f]{24}", str(tag.get("id", "")))
                   or any(not isinstance(tag.get(key), str) for key in ("slug", "name", "visibility"))
                   for tag in post["tags"])
            or not has_tag(post, identity_tag(row))):
        raise GhostError("Ghost identity response is invalid; inspect the managed post")
    try:
        url = urlsplit(post["url"])
        if (url.scheme not in ("http", "https") or not url.hostname or url.username or url.password
                or any(ord(c) <= 32 for c in post["url"])):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise GhostError("Ghost returned an invalid public URL; inspect publication settings") from None
    return post


def lookup(client, row):
    posts = request(client, "GET", "", params={"filter": "tag:" + identity_tag(row),
                                              "limit": 2, "formats": "html", "include": "tags"})
    if len(posts) > 1:
        raise GhostError("Multiple Ghost posts share the integration identity; resolve in Ghost before retry")
    if not posts:
        return None
    post = validate_post(posts[0], row)
    if row["ghost_id"] and row["ghost_id"] != post["id"]:
        raise GhostError("Ghost post identity changed; inspect the managed post")
    return post


def acknowledged(post, row):
    # A draft may already have been published or scheduled by an editor before acknowledgement.
    statuses = ("draft", "scheduled", "published") if row.get("ghost_status") == "draft" else ("published",)
    return (post and post.get("status") in statuses and has_tag(post, revision_tag(row))
            and {tag["slug"] for tag in post["tags"] if tag["slug"].startswith(identity_tag(row) + "-r")}
            == {revision_tag(row)})


def observe_write(db, row, token, outcome, code):
    """Bind readback to the original barrier event, not the current retry claim."""
    try:
        with _bounded(db):
            write = db.execute("""SELECT id FROM newsletter_events WHERE job_id=%s
                AND event='publication_write_started' AND revision=%s ORDER BY id DESC LIMIT 1""",
                (row["job_id"], row["sent_revision"])).fetchone()
            if write:
                observe("publication", "publication", outcome, code=code, conn=db,
                        operation_id="publication-write:" + str(write["id"]),
                        attempt_id=token,
                        scope={"kind": "job", "id": str(row["job_id"])},
                        references={"job_id": row["job_id"], "story_id": row["story_id"],
                                    "revision": row["sent_revision"],
                                    "evidence": {"table": "newsletter_events", "key": {"id": str(write["id"])}}})
    except Exception:
        # Observation lookup failure must not undo a fenced business transition.
        pass


def finish(db, row, token, post):
    confirmed = acknowledged(post, row)
    revision = row["sent_revision"] if confirmed else row["published_revision"]
    with db.transaction():
        finished = db.execute("""WITH previous AS MATERIALIZED (
            SELECT * FROM newsletter_publications WHERE story_id=%s FOR UPDATE
            ) UPDATE newsletter_publications p SET ghost_id=%s,publication_url=%s,
            published_revision=%s,mutation_pending=false,
            status='published',delivered_at=COALESCE(p.delivered_at,clock_timestamp()),
            attempts=0,error=NULL,available_at=now(),claim_token=NULL,lease_until=NULL
            FROM previous WHERE p.story_id=previous.story_id AND p.claim_token=%s AND p.status='processing'
            AND p.lease_until>clock_timestamp()
            RETURNING previous.delivered_at,previous.ghost_status,previous.ghost_id,previous.published_revision""",
                   (row["story_id"], post["id"], post["url"], revision, token)).fetchone()
        if finished:
            if row.get("image_policy") in SOURCE_IMAGE_POLICIES and row.get("has_source_image") and row.get("image_url"):
                db.execute("UPDATE newsletter_publications SET image_completed=true WHERE story_id=%s", (row["story_id"],))
            if (row.get("delivered_at") is None and finished["delivered_at"] is None
                    and finished["ghost_id"] is None and finished["published_revision"] == 0
                    and finished["ghost_status"] == "draft" and post.get("status") == "draft"
                    and post.get("type", "post") == "post"):
                db.execute("""INSERT INTO newsletter_telegram_announcements(ghost_post_id,story_id)
                    VALUES (%s,%s) ON CONFLICT DO NOTHING""", (post["id"], row["story_id"]))
            record_event(db, row["job_id"], "publication_published", attempt=row["attempts"] + 1,
                         revision=revision, detail="ghost_reconciled" if row["mutation_pending"] and confirmed else None)
            if confirmed:
                observe_write(db, row, token, "success", "operation_reconciled" if row["mutation_pending"]
                              else "ghost_write_acknowledged")


def process_publication(story_id=None):
    if not enabled() or configuration_error():
        return False
    with connect() as db:
        # ponytail: global publication lock; per-story locks if throughput warrants.
        # Unlike a lease, this session lock never expires during a slow HTTP call.
        if not db.execute("SELECT pg_try_advisory_lock(710304) AS locked").fetchone()["locked"]:
            return False
        with db.transaction():
            recovered = db.execute("""UPDATE newsletter_publications p
                SET status='pending',claim_token=NULL,lease_until=NULL FROM newsletter_stories s
                WHERE s.id=p.story_id AND p.status='processing' AND p.lease_until<now()
                AND (%s::bigint IS NULL OR p.story_id=%s)
                RETURNING s.job_id,p.attempts,p.revision,p.sent_revision,p.mutation_pending""",
                (story_id, story_id)).fetchall()
            for item in recovered:
                record_event(db, item["job_id"], "publication_recovered", attempt=item["attempts"],
                             revision=item["sent_revision"] if item["mutation_pending"] else item["revision"])
        token = uuid4()
        release_assessment_holds(db, story_id)
        with db.transaction():
            row = db.execute("""SELECT p.*,s.job_id,s.source_assessment_id,j.image_policy,j.source_image IS NOT NULL AS has_source_image,
                j.source_id IS NULL AND EXISTS (
                    SELECT 1 FROM newsletter_fast_track f WHERE f.job_id=j.id
                    AND f.policy='telegram-source-v1') AS fast_track FROM newsletter_publications p
                JOIN newsletter_stories s ON s.id=p.story_id
                JOIN newsletter_jobs j ON j.id=s.job_id
                WHERE p.status IN ('pending','failed') AND p.available_at<=now()
                AND NOT EXISTS (SELECT 1 FROM newsletter_draft_actions a
                    WHERE a.ghost_post_id=p.ghost_id AND a.action='delete')
                AND (%s::bigint IS NULL OR p.story_id=%s)
                ORDER BY p.available_at,p.story_id FOR UPDATE OF p SKIP LOCKED LIMIT 1""",
                (story_id, story_id)).fetchone()
            if row is None:
                return False
            db.execute("""UPDATE newsletter_publications SET status='processing',claim_token=%s,
                lease_until=now()+interval '5 minutes',attempts=attempts+1,error=NULL WHERE story_id=%s""",
                       (token, row["story_id"]))
            record_event(db, row["job_id"], "publication_started", attempt=row["attempts"] + 1,
                         revision=row["sent_revision"] if row["mutation_pending"] else row["revision"])
        mutation_attempted = False
        fast_track = row["fast_track"]
        try:
            with httpx.Client(timeout=30, follow_redirects=False) as client:
                post = lookup(client, row)
                # Delivered posts belong to Ghost, including unpublished/edited posts
                # and legacy pending updates whose sent revision never arrived.
                if row["delivered_at"] is not None or row["ghost_id"] or row["published_revision"] > 0:
                    if not post:
                        raise GhostError("Managed Ghost post is missing; restore it before retry")
                    finish(db, row, token, post)
                    return True
                if row["mutation_pending"]:
                    if acknowledged(post, row):
                        finish(db, row, token, post)
                    else:
                        with db.transaction():
                            blocked = db.execute("""UPDATE newsletter_publications SET status='blocked',
                                error='Uncertain Ghost write: sent revision not found. Inspect Ghost; retry only rechecks identity and revision.',
                                claim_token=NULL,lease_until=NULL WHERE story_id=%s AND claim_token=%s
                                AND status='processing' AND lease_until>clock_timestamp() RETURNING story_id""",
                                       (row["story_id"], token)).fetchone()
                            if blocked:
                                record_event(db, row["job_id"], "publication_blocked", attempt=row["attempts"] + 1,
                                             revision=row["sent_revision"], detail="ghost_revision_unconfirmed")
                    return True
                if post:
                    if fast_track and post.get("status") != "published":
                        raise GhostError("Fast-track managed identity is not published; inspect Ghost, existing identities are never recreated")
                    finish(db, row, token, post)
                    return True
                job = db.execute("""SELECT j.*,i.caption,i.credit FROM newsletter_jobs j
                    LEFT JOIN newsletter_fast_track_images i ON i.job_id=j.id WHERE j.id=%s""", (row["job_id"],)).fetchone()
                source_policy = job["assessment_policy"] == source_assessment.POLICY
                if not fast_track and not source_policy and hold_legacy_delivery(db, row, token):
                    return True
                if not fast_track:
                    published = require_fresh_source(job["source_published_at"])
                    if job["source_published_at"] is None:
                        db.execute("UPDATE newsletter_jobs SET source_published_at=%s WHERE id=%s AND source_published_at IS NULL",
                                   (published, job["id"]))
                        job["source_published_at"] = published
                relevance = relevance_configuration() if not fast_track and not source_policy else None
                if not fast_track and not source_policy and relevance is None:
                    raise ServiceError("Health classifier disabled; delivery held for retry")
                if not fast_track and not source_policy and (job["relevance_version"] != RELEVANCE_VERSION or job["relevance"] is None
                        or job["relevance"] < MIN_HEALTH_CONFIDENCE):
                    skip, score = check_relevance(client, job, relevance)
                    if skip:
                        raise ServiceError("Health classifier rejected initial delivery")
                    db.execute("""UPDATE newsletter_jobs SET relevance=%s,relevance_version=%s WHERE id=%s
                        AND EXISTS (SELECT 1 FROM newsletter_publications WHERE story_id=%s AND claim_token=%s
                            AND status='processing' AND lease_until>clock_timestamp())""",
                        (score, RELEVANCE_VERSION, job["id"], row["story_id"], token))
                if not fast_track and source_policy:
                    tags = require_source_assessment(db, row)
                    saved = db.execute("""UPDATE newsletter_publications SET assessment_tags=%s
                        WHERE story_id=%s AND claim_token=%s AND status='processing'
                        AND lease_until>clock_timestamp() RETURNING assessment_tags""",
                        (tags, row["story_id"], token)).fetchone()
                    if not saved:
                        return True
                    row.update(saved)
                elif not fast_track and (row["ghost_only"] or row["ghost_status"] == "draft"):
                    current = db.execute("""SELECT a.*
                        FROM newsletter_publications p JOIN newsletter_stories s ON s.id=p.story_id
                        LEFT JOIN LATERAL (SELECT *
                            FROM newsletter_assessments WHERE story_id=s.id AND story_revision=s.revision
                            AND model=%s AND rubric_version=%s
                            AND context->'preferences'->>'semantics_version'=%s
                             ORDER BY (context->>'automatic' IS DISTINCT FROM 'true') DESC,
                                 created_at DESC,id DESC LIMIT 1) a ON true
                        WHERE p.story_id=%s""",
                        (assessment.configured_model(), assessment.RUBRIC_VERSION, assessment.COVERAGE_VERSION,
                         row["story_id"])).fetchone()
                    tags = compact_assessment_tags(current, enabled=assessment.enabled())
                    with db.transaction():
                        if tags is None:
                            rejected = bool(assessment.enabled() and current and current["status"] == "complete"
                                and current["fidelity_verdict"] == "non_draftable"
                                and current["fidelity_confidence"] >= assessment.MIN_FIDELITY_CONFIDENCE)
                            inconclusive = bool(current and (current["inconclusive_attempts"] or 0) >= 2)
                            reason = ("assessment_inconclusive" if inconclusive else
                                      "assessment_rejected" if rejected else None)
                            # Release the claim and move behind other due deliveries, without consuming a retry.
                            held = db.execute("""UPDATE newsletter_publications SET status=%s,claim_token=NULL,
                                lease_until=NULL,attempts=attempts-1,
                                 error=%s,assessment_hold_id=%s,assessment_hold_reason=%s,
                                 available_at=GREATEST(clock_timestamp()+interval '30 seconds',%s)
                                WHERE story_id=%s AND claim_token=%s AND status='processing'
                                AND lease_until>clock_timestamp() RETURNING story_id""",
                                 ("blocked" if reason else "pending",
                                  "assessment_inconclusive: uncertainty budget exhausted; request explicit reassessment" if inconclusive else
                                  "Jev rejected initial draft: non_draftable" if rejected else
                                  "Jev significance gate held: positive current assessment required",
                                  current["id"] if reason else None, reason,
                                  current["available_at"] if current else None, row["story_id"], token)).fetchone()
                            if held and reason:
                                record_event(db, row["job_id"], "publication_blocked", revision=row["revision"],
                                             detail="assessment_inconclusive" if inconclusive else "jev_non_draftable")
                            return True
                        coverage = assessment.coverage_status(current)
                        if not coverage["coverage_ready"]:
                            raise ServiceError("Jev coverage assessment unavailable; delivery held for retry")
                        if coverage["coverage_withheld"]:
                            withhold_coverage(db, row, token, current["id"])
                            return True
                        assessment_id = current["id"]
                        saved = db.execute("""UPDATE newsletter_publications SET assessment_tags=%s
                            WHERE story_id=%s AND claim_token=%s AND status='processing'
                            AND lease_until>clock_timestamp() RETURNING assessment_tags""",
                            (tags, row["story_id"], token)).fetchone()
                        if not saved:
                            return True
                        row.update(saved)
                story = db.execute("""SELECT s.headline,s.body,j.source_title,j.source_url,j.captured_at,j.source_published_at,
                    c.name AS topic FROM newsletter_stories s JOIN newsletter_jobs j ON j.id=s.job_id
                    JOIN newsletter_columns c ON c.id=s.column_id WHERE s.id=%s""", (row["story_id"],)).fetchone()
                if len(story["headline"]) > 255:
                    raise GhostError("Generation snapshot headline exceeds Ghost's 255-character limit; operator repair required")
                row.update(story)
                row.update({key: job[key] for key in
                            ("image_policy", "source_image", "source_image_mime", "source_image_url")})
                row.update(caption=job.get("caption"), credit=job.get("credit"))
                if (not fast_track or row["image_policy"] in SOURCE_IMAGE_POLICIES) and not prepare_image(db, client, row, token):
                    return True
                # Persist exactly which revision is sent before crossing the HTTP boundary.
                # Lock snapshot then outbox before recording the creation barrier.
                with db.transaction():
                    db.execute("SELECT pg_advisory_xact_lock(710301)")
                    story = db.execute("""SELECT s.headline,s.body,s.source_assessment_id,j.source_title,j.source_url,j.captured_at,j.source_published_at,
                        j.relevance,j.relevance_version,c.name AS topic FROM newsletter_stories s JOIN newsletter_jobs j ON j.id=s.job_id
                        JOIN newsletter_columns c ON c.id=s.column_id WHERE s.id=%s FOR UPDATE OF s""",
                                       (row["story_id"],)).fetchone()
                    if len(story["headline"]) > 255:
                        raise GhostError("Generation snapshot headline exceeds Ghost's 255-character limit; operator repair required")
                    if not fast_track:
                        require_fresh_source(story["source_published_at"])
                    if not fast_track and source_policy:
                        require_source_assessment(db, {**row, **story}, lock=True)
                    elif not fast_track and hold_legacy_delivery(db, row, token):
                        return True
                    if not fast_track and not source_policy and (relevance_configuration() is None or story["relevance_version"] != RELEVANCE_VERSION
                            or story["relevance"] is None or story["relevance"] < MIN_HEALTH_CONFIDENCE):
                        raise ServiceError("Health classifier pass unavailable; delivery held for retry")
                    if not fast_track and not source_policy and (row["ghost_only"] or row["ghost_status"] == "draft"):
                        current = assessment.assessment_status(db, row["story_id"], lock=True)
                        if not assessment.enabled() or not current["eligible"]:
                            raise ServiceError("Jev decision changed; delivery held for retry")
                        if not current["coverage_ready"]:
                            raise ServiceError("Jev coverage assessment changed; delivery held for retry")
                        if current["coverage_withheld"]:
                            withhold_coverage(db, row, token, current["id"])
                            return True
                        if current["id"] != assessment_id:
                            raise ServiceError("Jev coverage assessment changed; delivery held for retry")
                    owned = db.execute("""UPDATE newsletter_publications SET mutation_pending=true,sent_revision=revision
                        WHERE story_id=%s AND claim_token=%s AND status='processing' AND lease_until>clock_timestamp()
                        RETURNING sent_revision""", (row["story_id"], token)).fetchone()
                    if not owned:
                        return True
                    row.update(story)
                    row.update(owned)
                    record_event(db, row["job_id"], "publication_write_started", attempt=row["attempts"] + 1,
                                 revision=row["sent_revision"])
                content = render(row)
                # Ghost regenerates UUIDs and strips HTML comments; internal tags persist.
                tags = [{"name": "#" + slug, "slug": slug} for slug in (identity_tag(row), revision_tag(row))]
                tags.extend({"name": "#" + slug, "slug": slug} for slug in row["assessment_tags"] or [])
                # Ghost's primary tag is the first public tag, so the topic follows the internal
                # identity tags; a leading '#' would make it internal.
                topic = row["topic"].lstrip("#").strip()
                if topic:
                    tags.append({"name": topic})
                payload = {"title": row["headline"], "html": "<!--kg-card-begin: html-->" + content + "<!--kg-card-end: html-->",
                           "status": row["ghost_status"], "visibility": "public", "tags": tags}
                if row["image_url"] and (not fast_track or row["image_policy"] in SOURCE_IMAGE_POLICIES):
                    source_image = row["image_policy"] in SOURCE_IMAGE_POLICIES and row["source_image"] is not None
                    payload.update(feature_image=row["image_url"],
                                   feature_image_alt=(row["headline"] if source_image else ILLUSTRATION_LABEL + ": " + row["headline"])[:191],
                                   feature_image_caption=(source_image_caption(row) if source_image
                                                          else ILLUSTRATION_LABEL))
                mutation_attempted = True
                posts = request(client, "POST", "",
                                params={"source": "html", "formats": "html", "include": "tags"}, json={"posts": [payload]})
                if len(posts) != 1:
                    raise GhostError("Invalid Ghost mutation response; retry reconciles before any further write")
                result = validate_post(posts[0], row)
                if fast_track and result.get("status") != "published":
                    raise GhostError("Fast-track immediate publication not confirmed; inspect Ghost, retry only reconciles")
                if not acknowledged(result, row):
                    raise GhostError("Ghost did not confirm the sent revision; retry reconciles before any further write")
                finish(db, row, token, result)
        except ServiceError as exc:
            delay = min(3600, 30 * 2 ** min(row["attempts"], 7))
            freshness_held = isinstance(exc, SourceFreshnessError)
            error = str(exc)
            with db.transaction():
                failed = db.execute("""UPDATE newsletter_publications SET status=%s,error=%s,
                    mutation_pending=CASE WHEN %s THEN false ELSE mutation_pending END,
                    available_at=now()+(%s * interval '1 second'),claim_token=NULL,lease_until=NULL
                    WHERE story_id=%s AND claim_token=%s AND status='processing'
                    AND lease_until>clock_timestamp() RETURNING story_id""",
                           ("blocked" if freshness_held else "failed", error,
                            mutation_attempted and isinstance(exc, GhostError) and exc.definitive,
                            delay, row["story_id"], token)).fetchone()
                if failed:
                    record_event(db, row["job_id"], "publication_blocked" if freshness_held else "publication_failed", attempt=row["attempts"] + 1,
                                 revision=row["sent_revision"] if mutation_attempted or row["mutation_pending"] else row["revision"],
                                 detail="source_freshness" if freshness_held else "ghost_error")
                    if mutation_attempted or row["mutation_pending"]:
                        rejected = mutation_attempted and isinstance(exc, GhostError) and exc.definitive
                        observe_write(db, row, token, "failure" if rejected else "uncertain",
                                      "ghost_write_rejected" if rejected else "ghost_write_unconfirmed")
        return True


def process_published_image(story_id=None):
    """Attach saved uploads or one optional AI image, preserving known image ownership.

    An all-null native removal without our image checkpoints is indistinguishable
    from never having an image. Ghost's include=post_revisions is not a complete
    history: revisions are sampled and pruned to 25 in the pinned Ghost version.
    """
    if not enabled() or configuration_error():
        return False
    from newsletter.digest import GhostText
    with connect() as db:
        if not db.execute("SELECT pg_try_advisory_lock(710306) AS locked").fetchone()["locked"]:
            return False
        # ponytail: scan delivered prospective posts each poll; batch by check time if volume grows.
        rows = db.execute("""SELECT p.*,j.id AS job_id,j.image_policy,j.source_image,j.source_image_mime,i.caption,i.credit,i.image_sha256
            FROM newsletter_publications p
            JOIN newsletter_stories s ON s.id=p.story_id JOIN newsletter_jobs j ON j.id=s.job_id
            LEFT JOIN newsletter_fast_track_images i ON i.job_id=j.id
            WHERE j.image_policy IN ('source-first-v1','telegram-upload-v1') AND p.delivered_at IS NOT NULL
            AND p.status='published' AND NOT p.image_completed
            AND NOT EXISTS (SELECT 1 FROM newsletter_draft_actions a
                WHERE a.ghost_post_id=p.ghost_id AND a.action='delete')
            AND (%s::bigint IS NULL OR p.story_id=%s) ORDER BY p.story_id""", (story_id, story_id)).fetchall()
        with httpx.Client(timeout=30, follow_redirects=False) as client:
            server_clock = {}
            client.event_hooks["response"].append(lambda response: server_clock.update(date=response.headers.get("date")))
            for row in rows:
                refs = {"story_id": row["story_id"], "ghost_id": row["ghost_id"],
                         "job_id": row.get("job_id"), "image_sha256": row.get("image_sha256")}
                scope = {"kind": "task", "id": "image:" + str(row["story_id"])}
                # This one-shot PUT's saved target survives readback and process restarts.
                operation_id = "image-write:" + str(row["ghost_id"]) + ":" + hashlib.sha256(
                    (row.get("image_url") or "").encode()).hexdigest()
                stage = "verify"
                mutation_attempted = False
                try:
                    post = lookup(client, row)
                    observe("image", "verify", "success", references=refs, scope=scope, progress=True,
                            code="ghost_image_read")
                    if post is None:
                        observe("image", "association", "expected", references=refs, scope=scope, code="post_absent")
                        db.execute("UPDATE newsletter_publications SET image_completed=true WHERE story_id=%s", (row["story_id"],))
                        continue
                    if row["image_mutation_pending"]:
                        uploaded = row.get("image_policy") == "telegram-upload-v1"
                        verified = (bool(row["image_url"]) and isinstance(post.get("title"), str)
                                    and post.get("feature_image") == row["image_url"]
                                    and post.get("feature_image_alt") ==
                                    (post["title"] if uploaded else ILLUSTRATION_LABEL + ": " + post["title"])[:191]
                                    and post.get("feature_image_caption") == (source_image_caption(row) if uploaded else ILLUSTRATION_LABEL))
                        observe("image", "association", "success" if verified else "uncertain", references=refs, scope=scope,
                                operation_id=operation_id, conn=db,
                                code="operation_reconciled" if verified else "image_write_unverified", progress=verified)
                        # An uncertain image-only PUT is never resent, even if absent on readback.
                        db.execute("UPDATE newsletter_publications SET image_completed=true WHERE story_id=%s", (row["story_id"],))
                        continue
                    if post.get("status") != "published":
                        continue
                    if post.get("feature_image"):
                        observe("image", "association", "expected", references=refs, scope=scope,
                                code="existing_image_preserved")
                        db.execute("UPDATE newsletter_publications SET image_completed=true WHERE story_id=%s", (row["story_id"],))
                        continue
                    uploaded = row.get("image_policy") == "telegram-upload-v1"
                    if uploaded and (row["source_image_rejected"] or post.get("feature_image_alt")
                                     or post.get("feature_image_caption")):
                        db.execute("UPDATE newsletter_publications SET image_completed=true WHERE story_id=%s", (row["story_id"],))
                        continue
                    if row["generated_image"] is None:
                        if uploaded:
                            if row["source_image"] is None:
                                continue
                            data, mime = bytes(row["source_image"]), row["source_image_mime"]
                        else:
                            if row["image_attempted"]:
                                # A crash/lost provider result must not buy another image.
                                db.execute("UPDATE newsletter_publications SET image_completed=true WHERE story_id=%s", (row["story_id"],))
                                continue
                            parser = GhostText()
                            parser.feed(post["html"])
                            db.execute("UPDATE newsletter_publications SET image_attempted=true WHERE story_id=%s", (row["story_id"],))
                            try:
                                data, mime = generate_image(client, {"headline": post["title"], "body": "".join(parser.parts)})
                                observe("image", "generate", "success", references=refs, scope=scope, progress=True)
                            except ServiceError:
                                observe("image", "generate", "failure", references=refs, scope=scope)
                                db.execute("UPDATE newsletter_publications SET image_completed=true WHERE story_id=%s", (row["story_id"],))
                                logging.warning("Optional published illustration unavailable; leaving article without an image")
                                return True
                        db.execute("UPDATE newsletter_publications SET generated_image=%s,image_mime=%s WHERE story_id=%s",
                                   (data, mime, row["story_id"]))
                        row.update(generated_image=data, image_mime=mime)
                    if row["image_url"] is None:
                        stage = "upload"
                        row["image_url"] = upload_image(client, row)
                        observe("image", "upload", "success", references=refs, scope=scope, progress=True)
                        db.execute("UPDATE newsletter_publications SET image_url=%s WHERE story_id=%s", (row["image_url"], row["story_id"]))
                    # Refetch after slow generation: never replace an editor's intervening image.
                    stage = "verify"
                    current = lookup(client, row)
                    if current is None or current.get("feature_image"):
                        db.execute("UPDATE newsletter_publications SET image_completed=true WHERE story_id=%s", (row["story_id"],))
                        return True
                    if uploaded and (current.get("feature_image_alt") or current.get("feature_image_caption")):
                        db.execute("UPDATE newsletter_publications SET image_completed=true WHERE story_id=%s", (row["story_id"],))
                        return True
                    if current.get("status") != "published" or current["updated_at"] != post["updated_at"]:
                        return True
                    # Ghost's revision clock has second precision. Wait for a later
                    # server second so a concurrent editor image must cause a 409.
                    try:
                        version = datetime.fromisoformat(current["updated_at"].replace("Z", "+00:00"))
                        server_time = parsedate_to_datetime(server_clock.get("date"))
                        if version.tzinfo is None or server_time.tzinfo is None or version >= server_time:
                            return True
                    except (ValueError, TypeError, AttributeError):
                        return True
                    db.execute("UPDATE newsletter_publications SET image_mutation_pending=true WHERE story_id=%s", (row["story_id"],))
                    operation_id = "image-write:" + str(row["ghost_id"]) + ":" + hashlib.sha256(
                        row["image_url"].encode()).hexdigest()
                    stage = "association"
                    mutation_attempted = True
                    request(client, "PUT", current["id"] + "/", json={"posts": [{
                        "updated_at": current["updated_at"], "feature_image": validate_image_url(row["image_url"]),
                        "feature_image_alt": (current["title"] if uploaded else ILLUSTRATION_LABEL + ": " + current["title"])[:191],
                        "feature_image_caption": source_image_caption(row) if uploaded else ILLUSTRATION_LABEL}]})
                    db.execute("UPDATE newsletter_publications SET image_completed=true WHERE story_id=%s", (row["story_id"],))
                    observe("image", "association", "expected", references=refs, scope=scope,
                            operation_id=operation_id, code="image_write_acknowledged", conn=db)
                    return True
                except ServiceError as exc:
                    rejected = mutation_attempted and isinstance(exc, GhostError) and exc.definitive
                    code = stage
                    if mutation_attempted:
                        code = "image_write_rejected" if rejected else "image_write_unconfirmed"
                    observe("image", stage, "uncertain" if mutation_attempted and not rejected else "failure",
                            references=refs, scope=scope, conn=db, operation_id=operation_id if mutation_attempted else None,
                            code=code)
                    logging.warning("Published article image unavailable; saved checkpoints retained")
        return False


def publication_loop(interval):
    while True:
        heartbeat("publication")
        task = "publication"
        try:
            for _ in range(10):
                if not process_publication():
                    break
            observe("publication", "loop", "expected", code="loop_pass_completed")
            task = "image"
            heartbeat("image")
            process_published_image()
            observe("image", "loop", "expected", code="loop_pass_completed")
        except (psycopg.Error, ServiceError):
            observe(task, "loop", "failure", code="loop_failed")
            logging.warning("Publication unavailable; will retry")
        time.sleep(interval)
