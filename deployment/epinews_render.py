"""Authenticated, bounded rendering through EpiNews's kernel-guarded browser."""
import asyncio
import base64
from contextlib import suppress
from datetime import date, datetime, timezone
import hashlib
import logging
import ipaddress
import json
import os
import re
import socket
import sys
import threading
import time
from uuid import uuid4
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from xml.etree import ElementTree

from bs4 import BeautifulSoup, UnicodeDammit
from flask import request
from flask_restful import Resource
from changedetectionio.api import auth


MAX_DOCUMENT = 2 * 1024 * 1024
MAX_IMAGE_BYTES = 16 * 1024 * 1024
IMAGE_TIMEOUT = 8
ARTICLE_READY_SECONDS = 6
BROWSER_STAGE_SECONDS = 24
BROWSER_ATTEMPT_SECONDS = 16
# Browser budget + child/browser cleanup (5) + HTTP/image children (9 each)
# totals 47 seconds, leaving three seconds inside the 50-second ceiling.
RENDER_SLOT = threading.BoundedSemaphore(1)
INDEX_PARTS = {"category", "categories", "tag", "tags", "author", "authors", "search", "page", "feed"}
UTILITY_PARTS = {"about", "contact", "login", "signin", "signup", "privacy", "terms", "subscribe"}
LANDING_PARTS = {"news", "blog", "blogs", "en", "zh", "ja", "ko", "fr", "de", "es"}
BLOCKED_HEADING = re.compile(
    r"^(?:sign[ -]?in|log[ -]?in|subscribe to (?:read|continue)|access denied|"
    r"just a moment|verify you are human|page not found|404|403)(?:\b|$)|"
    r"^(?:error|news|blog|latest news|all articles|categories|tags)$", re.I
)
BOILERPLATE = re.compile(
    r"^(?:(?:please )?(?:sign[ -]?in|log[ -]?in) to (?:read|continue)|"
    r"subscribe to (?:read|continue|unlock)|you (?:have|'ve) reached (?:your|the)|"
    r"share this article|sign up for (?:our|the) newsletter|accept (?:all )?cookies|enable javascript)", re.I
)
ACCESS_HEADING = re.compile(
    r"^(?:sign[ -]?in|log[ -]?in|subscribe to|access denied|just a moment|verify you are human)\b", re.I
)


# Feed URLs are recognized by their path or query; other content keeps browser rendering.
FEED_HINT = re.compile(r"rss|atom|feed|\.xml\b", re.I)
FEED_ROOT = re.compile(rb"(?:\xef\xbb\xbf)?\s*(?:<\?xml[^>]*\?>\s*)?(?:(?:<!--.*?-->|<\?xml-stylesheet[^>]*\?>)\s*)*"
                       rb"<(?:rss|feed|rdf:RDF)[\s>]", re.S)
FEED_TIMEOUT = 30


class InvalidURL(ValueError):
    pass


FAILURE_RETRYABLE = {"access_restricted": False, "browser_session": True,
                     "no_article": False, "report_not_ready": True,
                     "timeout": True, "network": True, "unsupported": False}

MONITOR_INSTANCE = str(uuid4())
log = logging.getLogger(__name__)


def observe(operation, outcome, url, reason=None):
    """Log identity-only envelopes locally; CD has no backend package dependency."""
    try:
        if operation not in {"browser", "http_fallback", "source_image", "render", "slot"}:
            return
        if outcome not in {"success", "failure", "expected", "attention"}:
            return
        scope = hashlib.sha256(url.encode()).hexdigest()
        identity, now = str(uuid4()), datetime.now(timezone.utc).isoformat()
        event = {"schema_version": 1, "event_id": identity, "occurred_at": now,
                 "component": "renderer", "operation": operation,
                 "operation_id": "renderer:" + operation + ":" + scope, "attempt_id": identity,
                 "kind": "outcome", "outcome": outcome,
                 "severity": "error" if outcome == "failure" else "warning" if outcome == "attention" else "info",
                  "code": operation + ("_" + reason if reason in FAILURE_RETRYABLE else ""),
                  "summary": operation.replace("_", " ") + " " + outcome + (" " + reason if reason in FAILURE_RETRYABLE else ""),
                 "scope": {"kind": "request", "id": scope}, "instance_id": MONITOR_INSTANCE,
                 "version": None, "references": {},
                 "retry": {"state": "unknown", "attempt": None, "next_at": None}, "detail": {}}
        log.warning(json.dumps({"monitoring_event": event}, separators=(",", ":")))
    except Exception:
        pass


class AcquisitionFailure(ValueError):
    def __init__(self, code):
        self.failure_code = code if code in FAILURE_RETRYABLE else "unsupported"
        super().__init__(self.failure_code)


def report_id(url):
    parsed = urlsplit(url)
    if parsed.hostname == "beaconbio.org" and parsed.path.rstrip("/") == "/en/report":
        values = [v for k, v in parse_qsl(parsed.query) if k == "reportid"]
        if len(values) == 1 and re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", values[0]):
            return values[0]
        raise AcquisitionFailure("unsupported")
    return None


def checked_redirect(original, final):
    final = public_url(final)
    hosts = tuple(urlsplit(value).hostname.rstrip(".").lower() for value in (original, final))
    if hosts[0] != hosts[1] and hosts not in {
            ("www.bbc.co.uk", "www.bbc.com"), ("tools.cdc.gov", "www.cdc.gov")}:
        raise AcquisitionFailure("unsupported")
    if report_id(original) and report_id(original) != report_id(final):
        raise AcquisitionFailure("unsupported")
    return final


def public_url(value):
    """Syntactic checks only; DNS is checked before navigation, sockets by Chrome."""
    if (not isinstance(value, str) or not value or len(value) > 4096
            or "\\" in value or any(ord(c) <= 32 or 127 <= ord(c) <= 159 for c in value)
            or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in unquote(value))):
        raise InvalidURL
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        if (parsed.scheme not in {"http", "https"} or not host
                or parsed.username is not None or parsed.password is not None):
            raise InvalidURL
        if parsed.port == 0:
            raise InvalidURL
        host = host.rstrip(".").lower()
        if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
            raise InvalidURL
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            # inet_aton recognizes Chrome's legacy IPv4 forms (127.1, hex, integer).
            try:
                address = ipaddress.ip_address(socket.inet_aton(host))
            except OSError:
                if "." not in host or "%" in host:
                    raise InvalidURL
                address = None
        if address is not None and (not address.is_global or address.is_multicast):
            raise InvalidURL
    except (ValueError, UnicodeError):
        raise InvalidURL from None
    return urlunsplit(parsed._replace(fragment=""))


def validate_dns(url):
    parsed = urlsplit(public_url(url))
    answers = socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80),
                                 type=socket.SOCK_STREAM)
    if not answers or any(not ipaddress.ip_address(answer[4][0]).is_global
                          or ipaddress.ip_address(answer[4][0]).is_multicast for answer in answers):
        raise InvalidURL


def clean_link(href, page_url, same_host=True):
    # Validate raw href before urljoin can strip controls.
    if not isinstance(href, str) or "\\" in href or any(ord(c) <= 32 or 127 <= ord(c) <= 159 for c in href):
        raise InvalidURL
    url = public_url(urljoin(page_url, href))
    parsed = urlsplit(url)
    if same_host and parsed.hostname.rstrip(".").lower() != urlsplit(page_url).hostname.rstrip(".").lower():
        raise InvalidURL
    query = [(key, value) for key, value in parse_qsl(parsed.query, keep_blank_values=True)
             if not key.lower().startswith("utm_") and key.lower() not in {"gclid", "fbclid"}]
    return urlunsplit(parsed._replace(query=urlencode(query)))


def discovery_links(soup, page_url):
    landing = urlsplit(page_url).path.rstrip("/")
    # Category listings link to sibling posts, notably NVIDIA's /blog/category/… .
    prefix = landing.split("/category/", 1)[0] if "/category/" in landing else landing
    candidates = {}
    for anchor in soup.find_all("a", href=True):
        try:
            url = clean_link(anchor["href"], page_url)
        except InvalidURL:
            continue
        parsed = urlsplit(url)
        parts = [p.lower() for p in unquote(parsed.path).strip("/").split("/") if p]
        title = " ".join(anchor.stripped_strings) or anchor.get("aria-label", "")
        title = title.strip()[:500]
        if (not title or parsed.path.rstrip("/") == landing or not parts
                or set(parts) & (INDEX_PARTS | UTILITY_PARTS)
                or parts[-1] in LANDING_PARTS
                or re.search(r"\.(?:pdf|png|jpg|jpeg|svg|zip|xml)$", parsed.path, re.I)
                or any(k.lower() in {"page", "paged", "offset", "search", "s"} for k, _ in parse_qsl(parsed.query))):
            continue
        descendant = parsed.path.startswith(prefix + "/") if prefix else False
        heading = bool(anchor.find(["h1", "h2", "h3", "h4"]) or anchor.find_parent(["h1", "h2", "h3", "h4", "article"]))
        if not descendant and not heading:
            continue
        score = int(descendant) + int(heading)
        if url not in candidates or score > candidates[url][0]:
            candidates[url] = (score, title)
    return [{"url": url, "title": title} for url, (_, title) in
            sorted(candidates.items(), key=lambda item: -item[1][0])[:100]]


def structured_article(soup):
    def walk(value):
        if isinstance(value, list):
            for entry in value:
                yield from walk(entry)
        elif isinstance(value, dict):
            types = value.get("@type", [])
            if isinstance(types, str):
                types = [types]
            if any(t in {"Article", "NewsArticle", "BlogPosting"} for t in types):
                yield value
            yield from walk(value.get("@graph", []))

    fallback = {}
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            for entry in walk(json.loads(script.string or script.get_text())):
                if not fallback:
                    fallback = entry
                if isinstance(entry.get("articleBody"), str):
                    return entry
        except (ValueError, TypeError, RecursionError):
            continue
    return fallback


def publication_date(soup, structured, host):
    candidates = [structured.get("datePublished")]
    for node in soup.select('meta[property="article:published_time"],meta[name="datePublished"],'
                            'meta[itemprop="datePublished"],time[itemprop="datePublished"][datetime]'):
        candidates.append(node.get("content") if node.name == "meta" else node.get("datetime"))
    # Publisher-specific bylines must exclude dates on related-story cards.
    if host == "www.cidrap.umn.edu":
        values = {node["datetime"] for node in soup.select(
            '.node--view-mode-full > .group-left > .date-wrapper time.cidrap-publish-time[datetime]')}
        if len(values) == 1:
            candidates.extend(values)
    if host == "www.emro.who.int":
        body = soup.select_one('.com-content-article [itemprop="articleBody"]')
        lead = next((p for p in body.find_all("p") if not p.find("img") and p.get_text(strip=True)), None) if body else None
        match = re.match(r"(\d{1,2} [A-Za-z]+ \d{4}), [^–—\n]{1,120}\s[–—]\s",
                         lead.get_text(" ", strip=True)) if lead else None
        if match:
            try:
                candidates.append(datetime.strptime(match[1], "%d %B %Y").date().isoformat())
            except ValueError:
                pass
    for value in candidates:
        if not isinstance(value, str):
            continue
        value = value.strip()
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:[T ].+)?", value):
            continue
        try:
            if len(value) > 10:
                published = datetime.fromisoformat(value.replace("Z", "+00:00"))
                # Guardian's UTC metadata can precede its UK publication day.
                if host == "www.theguardian.com" and published.tzinfo is not None:
                    return published.astimezone(ZoneInfo("Europe/London")).date().isoformat()
            return date.fromisoformat(value[:10]).isoformat()
        except ValueError:
            continue
    # Some publishers expose only a visible publication byline, without metadata.
    dates = set()
    heading = soup.find("h1")
    for node in soup.find_all(["span", "p", "time"]):
        if node.find_parent(["nav", "aside", "footer", "script", "template"]):
            continue
        value = " ".join(node.stripped_strings)
        match = re.fullmatch(r"Published(?: on)?\s+(.+)", value, re.I)
        byline = heading is not None and any(
            parent is not None and parent.name in {"div", "header", "section"} and parent.find("h1") is heading
            for parent in (node.parent, node.parent.parent))
        if not match and not byline:
            continue
        for format in ("%Y-%m-%d", "%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y"):
            try:
                dates.add(datetime.strptime(match[1] if match else value, format).date().isoformat())
                break
            except ValueError:
                continue
    return dates.pop() if len(dates) == 1 else None


def parse_document(html, url, mode):
    if len(html.encode("utf-8")) > MAX_DOCUMENT:
        raise ValueError("Document too large")
    soup = BeautifulSoup(html, "html.parser")
    host = urlsplit(url).hostname
    if mode == "article" and host == "www.statnews.com" and soup.select_one(
            "body.restricted,.restricted-content-breaker,.restricted-message-breaker"):
        raise AcquisitionFailure("access_restricted")
    structured = structured_article(soup) if mode == "article" else {}
    published = publication_date(soup, structured, host) if mode == "article" else None
    page_title = " ".join(soup.title.stripped_strings)[:500] if soup.title else ""
    if mode == "article" and ACCESS_HEADING.search(page_title):
        raise AcquisitionFailure("access_restricted")
    if mode == "article" and report_id(url):
        # A report shell can contain substantial unrelated promotional articles.
        # No public report schema/identity-bearing DOM has yet been verified.
        raise AcquisitionFailure("report_not_ready")
    for node in soup.select("script,style,noscript,nav,footer,aside,form,button,svg,template,"
                            "[hidden],[aria-hidden=true],[role=navigation],[role=dialog],"
                            ".cookie-banner,.newsletter,.paywall,.subscription-prompt"):
        node.decompose()
    content_roots = soup.select('article,main,[role="main"],.post-content,.article-content,#content')
    for node in soup.find_all("header"):
        if not any(root in node.parents for root in content_roots):
            node.decompose()
    if mode == "discover":
        root = soup.find("main") or soup.body or soup
        return {"url": url, "title": page_title, "text": root.get_text(" ", strip=True)[:80000],
                "links": discovery_links(soup, url)}
    main = soup.find("main") or soup.select_one('[role="main"]')
    root = ((soup.select_one('.the-content') if host == "www.statnews.com" else None)
            or soup.find("article") or main or soup.select_one('.post-content,.article-content,#content'))
    heading = (main.find("h1") if main else None) or (root.find(["h1", "h2"]) if root else None) or soup.find("h1")
    if host == "www.sabanew.net" and re.fullmatch(r"/story/ar/\d+", urlsplit(url).path):
        heading = soup.select_one('.col-md-9 > .newsheader > h5')
        # The verified story body is the second plain col-md-12 sibling after
        # the heading (the first is the date); never include related stories.
        siblings = heading.parent.find_next_siblings("div", class_="col-md-12") if heading else []
        root = siblings[1] if len(siblings) >= 2 else None
    title = " ".join(heading.stripped_strings) if heading else structured.get("headline", "")
    if isinstance(title, str) and ACCESS_HEADING.search(title.strip()):
        raise AcquisitionFailure("access_restricted")
    if not isinstance(title, str) or not title.strip() or BLOCKED_HEADING.search(title.strip()):
        raise ValueError("Article heading unavailable")
    path = unquote(urlsplit(url).path).strip("/").lower()
    parts = path.split("/")
    # ECDC full, dated updates contain media and related-story article cards.
    if (host == "www.ecdc.europa.eu" and root is not None
            and "full" in root.get("class", []) and root.find("h1") and published is not None):
        for node in root.select('.paragraph--type--pt-system-component,.paragraph--type--pt-static-list,article'):
            node.decompose()
    if (set(parts) & INDEX_PARTS or parts[-1] in LANDING_PARTS
            or path == "blogs/machine-learning" or (root and len(root.find_all("article")) > 1)
            or (root is not None and root.name == "article" and main is not None
                and sum(node.find_parent("article") is None for node in main.find_all("article")) > 1)):
        raise ValueError("Listing is not an article")
    if structured.get("isAccessibleForFree") in (False, "false"):
        raise AcquisitionFailure("access_restricted")
    if isinstance(structured.get("articleBody"), str):
        text = BeautifulSoup(structured["articleBody"], "html.parser").get_text(" ", strip=True)
    elif root:
        paragraphs = root.find_all(["p", "li", "pre", "blockquote"])
        blocks = [node.get_text(" ", strip=True) for node in paragraphs
                  if not node.find_parent(["p", "li", "pre", "blockquote"])]
        if any(re.match(r"^(?:(?:please )?(?:sign[ -]?in|log[ -]?in) to|subscribe to)", block, re.I)
               for block in blocks):
            raise AcquisitionFailure("access_restricted")
        text = "\n\n".join(block for block in blocks if not BOILERPLATE.search(block))
        if not paragraphs:
            text = root.get_text(" ", strip=True).removeprefix(title).strip()
    else:
        raise ValueError("Article content unavailable")
    if re.match(r"^(?:(?:please )?(?:sign[ -]?in|log[ -]?in) to|subscribe to)", text, re.I):
        raise AcquisitionFailure("access_restricted")
    if BOILERPLATE.search(text) or len(re.sub(r"\s+", " ", text).strip()) < 200:
        raise ValueError("Article content too short")
    image_url = None
    og = soup.select_one('meta[property="og:image"],meta[name="og:image"]')
    structured_image = structured.get("image")
    if isinstance(structured_image, list):
        structured_image = structured_image[0] if structured_image else None
    if isinstance(structured_image, dict):
        structured_image = structured_image.get("url") or structured_image.get("contentUrl")
    body_root = (root.select_one('[itemprop="articleBody"],.article-body,.post-content,.article-content')
                 or root) if root else None
    body_image = body_root.find("img", src=True) if body_root else None
    for candidate in (og.get("content") if og else None, structured_image,
                      body_image.get("src") if body_image else None):
        if candidate:
            try:
                image_url = clean_link(candidate, url, same_host=False)
                break
            except InvalidURL:
                observe("source_image", "expected", url, "unsupported")
                continue
    return {"url": url, "title": title.strip()[:500], "text": text.strip()[:80000], "links": [],
            "source_published_at": published, "source_image_url": image_url}


def fetch_source_image(url):
    """Use CD's installed requests connection guard, with no caller credentials."""
    import requests

    deadline = time.monotonic() + IMAGE_TIMEOUT
    with requests.Session() as session:
        session.trust_env = False
        for redirect in range(4):
            url = public_url(url)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ValueError("Image too slow")
            session.cookies.clear()
            with session.get(url, stream=True, allow_redirects=False,
                             timeout=(min(3, remaining), min(3, remaining)), headers={
                                 "Accept": "image/png,image/jpeg,image/webp",
                                 "User-Agent": "EpiNews source image reader"}) as response:
                if response.status_code in {301, 302, 303, 307, 308}:
                    if redirect == 3:
                        raise ValueError("Too many image redirects")
                    url = clean_link(response.headers.get("Location"), url, same_host=False)
                    continue
                if response.status_code != 200:
                    raise ValueError("Image unavailable")
                if int(response.headers.get("Content-Length", "0")) > MAX_IMAGE_BYTES:
                    raise ValueError("Image too large")
                data = bytearray()
                for chunk in response.iter_content(65536):
                    if len(data) + len(chunk) > MAX_IMAGE_BYTES or time.monotonic() > deadline:
                        raise ValueError("Image too large or slow")
                    data.extend(chunk)
                if data.startswith(b"\x89PNG\r\n\x1a\n"):
                    mime = "image/png"
                elif data.startswith(b"\xff\xd8\xff"):
                    mime = "image/jpeg"
                elif len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
                    mime = "image/webp"
                else:
                    raise ValueError("Unsupported image")
                return {"source_image": base64.b64encode(data).decode("ascii"),
                        "source_image_mime": mime, "source_image_url": url}


def parse_feed(data, url):
    """Return discovery links for an RSS/Atom document, or None when it is not a feed.

    Publishers commonly host feed items on sibling hosts (tools.cdc.gov -> www.cdc.gov),
    so feed links need not share the feed's host; article loads still pass every guard.
    """
    if len(data) > MAX_DOCUMENT:
        raise ValueError("Document too large")
    if not FEED_ROOT.match(data[:8192]):
        return None
    # No DTDs: entity declarations are the XML expansion attack surface.
    if re.search(rb"<!(?:DOCTYPE|ENTITY)", data, re.I):
        raise ValueError("Feed declares a DTD")
    root = ElementTree.fromstring(data)

    def name(node):
        return node.tag.rsplit("}", 1)[-1] if isinstance(node.tag, str) else ""

    def child_text(node, wanted):
        for child in node:
            if name(child) == wanted:
                return " ".join("".join(child.itertext()).split())
        return ""

    channel = next((node for node in root.iter() if name(node) in {"channel", "feed"}), root)
    links = {}
    for item in root.iter():
        if name(item) not in {"item", "entry"}:
            continue
        hrefs = [child.get("href") for child in item if name(child) == "link"
                 and child.get("href") and child.get("rel", "alternate") == "alternate"]
        hrefs += [child_text(item, "link")]
        guid = next((child for child in item if name(child) in {"guid", "id"}), None)
        if (guid is not None and guid.get("isPermaLink", "true") != "false"
                and re.match(r"https?://", (guid.text or "").strip(), re.I)):
            hrefs.append(guid.text.strip())
        for href in hrefs:
            if not href:
                continue
            try:
                link = clean_link(href, url, same_host=False)
            except InvalidURL:
                continue
            if re.search(r"\.(?:pdf|png|jpg|jpeg|svg|zip|xml)$", urlsplit(link).path, re.I):
                break
            links.setdefault(link, (child_text(item, "title") or link)[:500])
            break
        if len(links) >= 100:
            break
    return {"url": url, "title": child_text(channel, "title")[:500], "text": "",
            "links": [{"url": link, "title": title} for link, title in links.items()]}


def fetch_feed(url):
    """Fetch through CD's process-wide fetch guard, which pins each connection to public DNS answers."""
    import requests

    deadline = time.monotonic() + FEED_TIMEOUT
    with requests.Session() as session:
        session.max_redirects = 5
        session.trust_env = False  # An environment proxy would bypass the connection-level guard.
        with session.get(url, stream=True, timeout=(10, 20), headers={
                "Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, text/xml;q=0.8, */*;q=0.5",
                "User-Agent": "Mozilla/5.0 (compatible; EpiNews feed reader)"}) as response:
            if response.status_code >= 400:
                raise ValueError("Feed unavailable")
            final_url = public_url(response.url)
            data = bytearray()
            for chunk in response.iter_content(65536):
                data.extend(chunk)
                if len(data) > MAX_DOCUMENT or time.monotonic() > deadline:
                    raise ValueError("Feed too large or slow")
    return final_url, bytes(data)


def discover_feed(url):
    """Feed-looking URLs return their items; other documents fall back to the browser."""
    if not FEED_HINT.search(urlsplit(url).path + "?" + urlsplit(url).query):
        return None
    final_url, data = fetch_feed(url)
    return parse_feed(data, final_url)


def failure_code(error):
    if isinstance(error, AcquisitionFailure):
        return error.failure_code
    if isinstance(error, InvalidURL):
        return "unsupported"
    if (isinstance(error, (TimeoutError, asyncio.TimeoutError))
            or type(error).__name__ in {"TimeoutError", "ConnectTimeout", "ReadTimeout", "Timeout"}):
        return "timeout"
    if str(error) == "Document too large":
        return "unsupported"
    if any(value in str(error).lower() for value in (
            "target closed", "targetclosed", "session closed", "browser has been closed",
            "context has been closed", "connection closed", "target page, context or browser",
            "failed to find browser context", "session with given id not found",
            "execution context was destroyed")):
        return "browser_session"
    return "no_article" if isinstance(error, ValueError) else "network"


def fetch_article(url):
    """Static fallback uses CD's installed connection guard, without cookies/proxies."""
    import requests

    deadline = time.monotonic() + 8
    with requests.Session() as session:
        session.trust_env = False
        for redirect in range(4):
            url = public_url(url)
            validate_dns(url)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AcquisitionFailure("timeout")
            session.cookies.clear()
            with session.get(url, stream=True, allow_redirects=False,
                             timeout=(min(3, remaining), min(3, remaining)), headers={
                                 "Accept": "text/html,application/xhtml+xml",
                                 "User-Agent": "Mozilla/5.0 (compatible; EpiNews article reader)"}) as response:
                if response.status_code in {401, 402, 403, 429, 451}:
                    raise AcquisitionFailure("access_restricted")
                if response.status_code in {301, 302, 303, 307, 308}:
                    if redirect == 3:
                        raise AcquisitionFailure("unsupported")
                    url = checked_redirect(url, clean_link(response.headers.get("Location"), url, same_host=False))
                    continue
                if response.status_code != 200:
                    raise AcquisitionFailure("no_article" if response.status_code == 404 else "network")
                if response.headers.get("Content-Type", "").split(";", 1)[0].lower() not in {
                        "text/html", "application/xhtml+xml"}:
                    raise AcquisitionFailure("unsupported")
                if int(response.headers.get("Content-Length", "0")) > MAX_DOCUMENT:
                    raise AcquisitionFailure("unsupported")
                data = bytearray()
                for chunk in response.iter_content(65536):
                    data.extend(chunk)
                    if len(data) > MAX_DOCUMENT:
                        raise AcquisitionFailure("unsupported")
                    if time.monotonic() > deadline:
                        raise AcquisitionFailure("timeout")
                # Requests defaults bare text/html to Latin-1, even for UTF-8
                # documents. Only prioritize an explicitly declared HTTP charset.
                charset = re.search(r"charset\s*=\s*[\"']?([^\s;\"']+)",
                                    response.headers.get("Content-Type", ""), re.I)
                html = UnicodeDammit(bytes(data), known_definite_encodings=[charset[1]] if charset else [],
                                     is_html=True).unicode_markup
                if html is None:
                    raise AcquisitionFailure("unsupported")
                result = parse_document(html, url, "article")
                result["acquisition_method"] = "http"
                return result


HTTP_CHILD = """
import contextlib, json, sys
with contextlib.redirect_stdout(sys.stderr):
    import fetch_guard
    fetch_guard.install()
    import epinews_render as renderer
    try:
        url = sys.stdin.read(8192)
        if sys.argv[1] == 'dns':
            renderer.validate_dns(renderer.public_url(url))
            result = {}
        else:
            fetch = renderer.fetch_source_image if sys.argv[1] == 'image' else renderer.fetch_article
            result = fetch(url)
    except Exception as error:
        result = {'failure_code': renderer.failure_code(error)}
sys.stdout.write(json.dumps(result, ensure_ascii=False))
"""


async def guarded_http(url, operation="article", timeout=8):
    """Kill blocked DNS/stream reads; cancellation must not leave executor work."""
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-c", HTTP_CHILD, operation,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        env={**os.environ, "PYTHONPATH": os.path.dirname(__file__) + os.pathsep + os.getenv("PYTHONPATH", "")})
    try:
        output, _ = await asyncio.wait_for(process.communicate(url.encode("utf-8")), timeout=timeout)
        if process.returncode:
            raise AcquisitionFailure("network")
        result = json.loads(output)
        if not isinstance(result, dict):
            raise AcquisitionFailure("unsupported")
        if "failure_code" in result:
            code = result["failure_code"]
            raise AcquisitionFailure(code if isinstance(code, str) and code in FAILURE_RETRYABLE else "unsupported")
        if operation == "dns":
            if result:
                raise AcquisitionFailure("unsupported")
            return None
        return result
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.terminate()
            try:
                await asyncio.wait_for(process.communicate(), timeout=0.5)
            except asyncio.TimeoutError:
                with suppress(ProcessLookupError):
                    process.kill()
                with suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(process.communicate(), timeout=0.5)


async def browser_render(url, mode, deadline=None):
    from playwright.async_api import async_playwright

    image_deadline = time.monotonic() + 45  # Leave time for cleanup inside the endpoint's 50-second limit.
    if deadline is not None:
        image_deadline = min(image_deadline, deadline - 5)  # Child cleanup plus both close attempts.
    await guarded_http(url, "dns", timeout=3)
    async with async_playwright() as playwright:
        browser = context = None
        try:
            browser = await playwright.chromium.connect_over_cdp(os.environ["PLAYWRIGHT_DRIVER_URL"], timeout=10000)
            context = await browser.new_context(service_workers="block", accept_downloads=False)
            page = await context.new_page()
            report = report_id(url) if mode == "article" else None
            report_status = []
            if report:
                def observed(response):
                    parsed = urlsplit(response.url)
                    if (parsed.scheme == "https" and parsed.hostname == "api.beaconbio.org"
                            and parsed.port in (None, 443)
                            and parsed.path == "/public/report/" + report):
                        report_status.append(response.status)
                page.on("response", observed)
            response = await page.goto(url, wait_until="domcontentloaded", timeout=12000 if mode == "article" else 30000)
            if response is not None and response.status in {401, 402, 403, 429, 451}:
                raise AcquisitionFailure("access_restricted")
            if response is None or response.status >= 400:
                raise AcquisitionFailure("no_article" if response is not None and response.status == 404 else "network")
            content_type = getattr(response, "headers", {}).get("content-type", "").split(";", 1)[0].lower()
            if mode == "article" and content_type and content_type not in {"text/html", "application/xhtml+xml"}:
                raise AcquisitionFailure("unsupported")
            # Hydrated article lists may arrive after the initial DOM. Advertising
            # can keep connections open, so idle waiting has a finite ceiling.
            if mode == "discover":
                with suppress(Exception):
                    await page.wait_for_load_state("networkidle", timeout=5000)
            try:
                final_url = checked_redirect(url, page.url)
                await guarded_http(final_url, "dns", timeout=3)
            except InvalidURL:
                raise ValueError("Invalid redirect") from None
            ready_deadline = time.monotonic() + ARTICLE_READY_SECONDS
            while True:
                if report_status and report_status[-1] in {401, 402, 403, 429, 451}:
                    raise AcquisitionFailure("access_restricted")
                html = await page.evaluate("""() => {
                    const html = document.documentElement.outerHTML;
                    if (new TextEncoder().encode(html).length > 2097152) throw new Error('Document too large');
                    return html;
                }""")
                try:
                    final_url = checked_redirect(url, page.url)
                    result = parse_document(html, final_url, mode)
                    break
                except ValueError as error:
                    if (mode != "article" or failure_code(error) in {"access_restricted", "unsupported"}
                            or time.monotonic() >= ready_deadline):
                        raise
                    await asyncio.sleep(0.5)
            if mode == "article":
                result["acquisition_method"] = "browser"
            image_url = result.pop("source_image_url", None)
            image_budget = min(IMAGE_TIMEOUT, image_deadline - time.monotonic())
            if image_url and image_budget > 0:
                # Only validated article text can trigger this optional fetch.
                try:
                    result.update(await guarded_http(image_url, "image", timeout=image_budget))
                except Exception as error:
                    observe("source_image", "failure", url, failure_code(error))
                else:
                    observe("source_image", "success", url)
            elif image_url:
                observe("source_image", "attention", url, "timeout")
            elif mode == "article":
                observe("source_image", "expected", url)
            return result
        finally:
            # Both close attempts run even after cancellation or a failed context close.
            try:
                if context is not None:
                    with suppress(Exception):
                        await asyncio.wait_for(context.close(), timeout=2)
            finally:
                if browser is not None:
                    with suppress(Exception):
                        await asyncio.wait_for(browser.close(), timeout=2)


async def render(url, mode):
    if mode != "article":
        try:
            result = await browser_render(url, mode)
        except Exception as error:
            observe("browser", "failure", url, failure_code(error))
            raise
        observe("browser", "success", url)
        return result
    last = "network"
    browser_deadline = time.monotonic() + BROWSER_STAGE_SECONDS
    for attempt in range(2):
        budget = min(BROWSER_ATTEMPT_SECONDS, browser_deadline - time.monotonic())
        if budget <= 0:
            break
        try:
            result = await asyncio.wait_for(
                browser_render(url, mode, deadline=time.monotonic() + budget), timeout=budget)
            observe("browser", "success", url)
            return result
        except Exception as error:
            last = failure_code(error)
            observe("browser", "failure", url, last)
            if last in {"access_restricted", "unsupported"}:
                raise AcquisitionFailure(last) from None
            if last != "browser_session" or attempt == 1:
                break
    # Report shells must never become promotional-content HTTP captures.
    if report_id(url):
        raise AcquisitionFailure(last) from None
    try:
        result = await guarded_http(url)
        observe("http_fallback", "success", url)
        image_url = result.pop("source_image_url", None)
        if image_url:
            try:
                result.update(await guarded_http(image_url, "image"))
            except Exception as error:
                observe("source_image", "failure", url, failure_code(error))
            else:
                observe("source_image", "success", url)
        else:
            observe("source_image", "expected", url)
        return result
    except Exception as error:
        code = failure_code(error)
        observe("http_fallback", "failure", url, code)
        # A direct-HTTP rejection does not prove that Chromium was restricted.
        if code in {"no_article", "access_restricted"} and last in {"browser_session", "timeout", "network"}:
            code = last
        raise AcquisitionFailure(code) from None


class EpiNewsRender(Resource):
    def __init__(self, datastore):
        self.datastore = datastore

    @auth.check_token
    def post(self):
        # Fail closed even if CD's UI toggles token enforcement off.
        token = self.datastore.data["settings"]["application"].get("api_access_token")
        if not token or request.headers.get("x-api-key") != token:
            return {"error": "Invalid API key"}, 403
        if request.content_length is None or request.content_length > 8192:
            return {"error": "Invalid render request"}, 400
        payload = request.get_json(silent=True)
        if (not isinstance(payload, dict) or set(payload) != {"url", "mode"}
                or not isinstance(payload["mode"], str) or payload["mode"] not in {"discover", "article"}):
            return {"error": "Invalid render request"}, 400
        try:
            url = public_url(payload["url"])
        except InvalidURL:
            return {"error": "Invalid public URL", "failure_code": "unsupported", "retryable": False}, 400
        if not RENDER_SLOT.acquire(blocking=False):
            observe("slot", "failure", url)
            return {"error": "Renderer busy; retry later", "failure_code": "browser_session", "retryable": True}, 503, {"Retry-After": "5"}
        try:
            observe("slot", "success", url)
            if payload["mode"] == "discover":
                feed = discover_feed(url)
                if feed is not None:
                    observe("render", "success", url)
                    return feed
            async def bounded_render():
                return await asyncio.wait_for(render(url, payload["mode"]), timeout=50)
            result = asyncio.run(bounded_render())
            observe("render", "success", url)
            return result
        except InvalidURL:
            observe("render", "failure", url, "unsupported")
            return {"error": "Invalid public URL", "failure_code": "unsupported", "retryable": False}, 400
        except Exception as error:
            code = failure_code(error)
            observe("render", "failure", url, code)
            return {"error": "Rendered page unavailable", "failure_code": code,
                    "retryable": FAILURE_RETRYABLE[code]}, 502
        finally:
            RENDER_SLOT.release()
