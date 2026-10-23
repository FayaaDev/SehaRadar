"""Rendered discovery and article capture. The CD endpoint owns guarded fetching."""

import base64
import binascii
import hashlib
import os
from datetime import date, datetime, timezone
from urllib.parse import unquote, urlsplit, urlunsplit

import httpx

from newsletter.services import ServiceError, cd_request
from newsletter.images import MAX_IMAGE_BYTES, image_type
from newsletter.monitoring_observations import observe


ACQUISITION_RETRYABLE = {"access_restricted": False, "browser_session": True,
                         "no_article": False, "report_not_ready": True,
                         "timeout": True, "network": True, "unsupported": False}


class AcquisitionError(ServiceError):
    def __init__(self, failure_code):
        self.failure_code = (failure_code if isinstance(failure_code, str)
                             and failure_code in ACQUISITION_RETRYABLE else "unsupported")
        self.retryable = ACQUISITION_RETRYABLE[self.failure_code]
        super().__init__("Article acquisition failed: " + self.failure_code)


def article_url(value):
    if not isinstance(value, str) or any(ord(c) <= 32 for c in value):
        raise ValueError
    parsed = urlsplit(value)
    if (parsed.scheme not in ("http", "https") or not parsed.hostname
            or parsed.username is not None or parsed.password is not None):
        raise ValueError
    # Validate ports too; the endpoint validates DNS/egress at fetch time.
    parsed.port
    return urlunsplit(parsed._replace(fragment=""))


def render_page(client, url, mode):
    base = os.getenv("CHANGEDETECTION_URL", "http://changedetection:5000").rstrip("/")
    try:
        response = client.post(base + "/api/v1/epinews/render",
                               headers={"x-api-key": os.getenv("CHANGEDETECTION_API_KEY", "")},
                               json={"url": url, "mode": mode}, timeout=90)
        if response.is_error and mode == "article":
            try:
                failure = response.json()
                code = failure.get("failure_code") if isinstance(failure, dict) else None
                if (not isinstance(code, str) or code not in ACQUISITION_RETRYABLE
                        or type(failure.get("retryable")) is not bool
                        or failure["retryable"] != ACQUISITION_RETRYABLE[code]):
                    raise ValueError
            except (ValueError, TypeError):
                raise AcquisitionError("network") from None
            raise AcquisitionError(code)
        response.raise_for_status()
        page = response.json()
        if (not isinstance(page, dict) or not isinstance(page.get("title"), str)
                or not isinstance(page.get("text"), str) or not isinstance(page.get("links"), list)):
            raise ValueError
        article_url(page["url"])
        if mode == "article":
            # Older renderers only used the browser and omitted provenance.
            page.setdefault("acquisition_method", "browser")
            if (not page["title"].strip() or len(page["title"]) > 500
                    or not 200 <= len(page["text"].strip()) <= 80000 or page["links"]
                    or not isinstance(page.get("acquisition_method"), str)
                    or page["acquisition_method"] not in {"browser", "http"}):
                raise ValueError
        published = page.get("source_published_at")
        if published is not None:
            if not isinstance(published, str):
                raise ValueError
            parsed_date = date.fromisoformat(published)
            if parsed_date.isoformat() != published:
                raise ValueError
            published = parsed_date
        page["source_published_at"] = published
        # Optional image failures never invalidate a usable text capture.
        image = mime = image_url = None
        if mode == "article":
            try:
                encoded = page.get("source_image")
                if not isinstance(encoded, str) or len(encoded) > 4 * ((MAX_IMAGE_BYTES + 2) // 3):
                    raise ValueError
                data = base64.b64decode(encoded, validate=True)
                if not data or len(data) > MAX_IMAGE_BYTES:
                    raise ValueError
                detected = image_type(data)
                if page.get("source_image_mime") != detected:
                    raise ValueError
                value = page.get("source_image_url")
                if (not isinstance(value, str) or len(value) > 4096 or "\\" in value
                        or any(ord(c) <= 32 or 127 <= ord(c) <= 159 for c in unquote(value))
                        or urlsplit(value).port == 0):
                    raise ValueError
                image_url = article_url(value)
                image, mime = data, detected
                page["image_observation"] = "decoded"
            except (ValueError, TypeError, binascii.Error, ServiceError):
                page["image_observation"] = "not_supplied" if page.get("source_image") is None else "rejected"
                image = mime = image_url = None
        page.update(source_image=image, source_image_mime=mime, source_image_url=image_url)
        return page
    except httpx.TimeoutException:
        if mode == "article":
            raise AcquisitionError("timeout") from None
        raise ServiceError("Rendered page unavailable or invalid; check ChangeDetection and retry") from None
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, TypeError) as error:
        if mode == "article":
            raise AcquisitionError("network" if isinstance(error, httpx.HTTPError) else "unsupported") from None
        raise ServiceError("Rendered page unavailable or invalid; check ChangeDetection and retry") from None


def sync_articles(db, client, watch_id, watch, cursor, discover=True, baseline=False):
    """Archive listings independently; discover once even when history is unavailable.

    A baseline discovery records the currently listed articles as already seen,
    so only articles published afterwards are queued for generation.
    """
    error = None
    scope = {"kind": "source", "id": str(watch_id)}
    refs = {"source_id": watch_id, "watch_id": watch_id}
    try:
        history = cd_request(client, "GET", f"/{watch_id}/history").json()
        if not isinstance(history, dict):
            raise ValueError
        known = {row["snapshot_id"] for row in db.execute(
            "SELECT snapshot_id FROM newsletter_captures WHERE source_id=%s", (watch_id,))}
        unseen = sorted((key for key in history if key not in known), key=int)
        if cursor is not None:
            unseen = ([key for key in unseen if int(key) > int(cursor)]
                      + [key for key in unseen if int(key) <= int(cursor)])
        observe("discovery", "listing_history", "success", scope=scope, references=refs, conn=db, progress=True)
    except (ServiceError, ValueError, KeyError, TypeError):
        observe("discovery", "listing_history", "failure", scope=scope, references=refs)
        unseen = []
        error = "Listing history unavailable; check ChangeDetection"
    for snapshot in unseen[:25]:
        db.execute("UPDATE newsletter_sources SET capture_cursor=%s WHERE id=%s", (snapshot, watch_id))
        try:
            content = cd_request(client, "GET", f"/{watch_id}/history/{int(snapshot)}").text
            captured_at = datetime.fromtimestamp(int(snapshot), timezone.utc)
        except (ServiceError, ValueError, OverflowError, OSError):
            observe("discovery", "listing_capture", "failure", scope=scope, references=refs)
            error = error or "Listing capture failed; unavailable snapshots will be retried"
            continue
        with db.transaction():
            db.execute("""INSERT INTO newsletter_captures(source_id,snapshot_id,captured_at,raw_content)
                VALUES (%s,%s,%s,%s) ON CONFLICT(source_id,snapshot_id) DO NOTHING""",
                       (watch_id, snapshot, captured_at, content.replace("\x00", "\ufffd")))
            db.execute("""UPDATE newsletter_sources SET last_capture=GREATEST(last_capture,%s)
                WHERE id=%s""", (captured_at, watch_id))
            observe("discovery", "listing_capture", "success", scope=scope, references=refs, conn=db, progress=True)
    if not discover:
        observe("discovery", "discover", "expected", scope=scope, references=refs, code="discovery_not_due", conn=db)
        # Keep reporting a failed discovery until its next scheduled or manual attempt.
        if db.execute("SELECT discovery_failed FROM newsletter_sources WHERE id=%s", (watch_id,)).fetchone()["discovery_failed"]:
            error = error or "Article discovery failed; check rendered source page and retry synchronization"
        return error
    db.execute("UPDATE newsletter_sources SET discovery_checked_at=clock_timestamp() WHERE id=%s", (watch_id,))
    try:
        if watch.get("fetch_backend") not in ("html_webdriver", "html_requests"):
            raise ServiceError("Article discovery requires an HTML requests or browser watch")
        page = render_page(client, watch["url"], "discover")
        # Validate all bounded candidates before writing any discovery result.
        urls = []
        listing_urls = {article_url(watch["url"]), article_url(page["url"])}
        for link in page["links"][:100]:
            if not isinstance(link, dict) or not isinstance(link.get("title"), str):
                raise ValueError
            url = article_url(link["url"])
            if url not in listing_urls and url not in urls:
                urls.append(url)
        known = {row["article_url"] for row in db.execute(
            """SELECT article_url FROM newsletter_jobs WHERE source_id=%s AND article_url IS NOT NULL
            UNION SELECT article_url FROM newsletter_baseline_articles WHERE source_id=%s""",
            (watch_id, watch_id))}
        with db.transaction():
            for url in (urls if baseline else []):
                db.execute("""INSERT INTO newsletter_baseline_articles(source_id,article_url)
                    VALUES (%s,%s) ON CONFLICT DO NOTHING""", (watch_id, url))
            for url in ([] if baseline else [url for url in urls if url not in known][:25]):
                db.execute("""INSERT INTO newsletter_jobs
                    (source_id,snapshot_id,source_title,source_url,raw_content,article_url,discovered_at)
                    VALUES (%s,%s,%s,%s,'',%s,clock_timestamp())
                    ON CONFLICT DO NOTHING""", (watch_id, "article:" + hashlib.sha256(url.encode()).hexdigest(),
                                               watch.get("title") or watch["url"], url, url))
            db.execute("""UPDATE newsletter_sources SET discovery_failed=false,last_discovery=clock_timestamp()
                WHERE id=%s""", (watch_id,))
            observe("discovery", "discover", "success", scope=scope, references=refs, conn=db, progress=True)
    except (ServiceError, ValueError, KeyError, TypeError):
        observe("discovery", "discover", "failure", scope=scope, references=refs)
        db.execute("UPDATE newsletter_sources SET discovery_failed=true WHERE id=%s", (watch_id,))
        error = error or "Article discovery failed; check rendered source page and retry synchronization"
    return error
