"""One-shot, per-issue handoff from automatic HTML to Ghost's native editor."""

import json
import hashlib
from datetime import datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, StringConstraints

from newsletter import digest
from newsletter.db import connect
from newsletter.publication import GhostError, request, validate_post
from newsletter.services import ServiceError


router = APIRouter()
GhostId = Annotated[str, StringConstraints(strict=True, pattern=r"^[0-9a-f]{24}$")]


class TakeoverInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["takeover"]
    updated_at: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=64)]


class Tables(HTMLParser):
    """Keep exact table bytes in explicit importer HTML cards, including nested tables."""

    def __init__(self, source):
        super().__init__(convert_charrefs=False)
        self.source = source
        self.lines = source.splitlines(keepends=True)
        self.depth = 0
        self.spans = []
        self.feed(source)
        self.close()
        if self.depth:
            raise ValueError("Unclosed table")

    def position(self):
        line, column = self.getpos()
        return sum(map(len, self.lines[:line - 1])) + column

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            if not self.depth:
                self.start = self.position()
            self.depth += 1

    def handle_endtag(self, tag):
        if tag == "table":
            if not self.depth:
                raise ValueError("Unmatched table")
            self.depth -= 1
            if not self.depth:
                end = self.source.index(">", self.position()) + 1
                self.spans.append((self.start, end))


def conversion_html(post):
    try:
        document = json.loads(post["lexical"])
        children = document["root"]["children"]
        # Refuse mixed native documents: importing their rendered HTML would lose native data.
        if len(children) != 1 or children[0]["type"] != "html":
            raise ValueError
        source = children[0]["html"]
        if not isinstance(source, str) or not source.strip():
            raise ValueError
        if "<!--kg-card-" in source:
            raise ValueError
        tables = Tables(source)
        for start, end in reversed(tables.spans):
            source = (source[:start] + "<!--kg-card-begin: html-->" + source[start:end]
                      + "<!--kg-card-end: html-->" + source[end:])
        return source
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise HTTPException(409, "Only a saved single HTML-card newsletter can be converted; existing native nodes are preserved") from None


def read_post(client, row):
    posts = request(client, "GET", row["ghost_id"] + "/",
                    params={"formats": "html,lexical", "include": "tags"})
    if len(posts) != 1:
        raise GhostError("Saved newsletter not found")
    post = validate_post(posts[0], row)
    # Ghost 6 omits type; the /posts/ resource excludes /pages/ identities.
    if post["id"] != row["ghost_id"] or post.get("type", "post") != "post":
        raise GhostError("Saved newsletter identity or type changed")
    return post


class Semantics(HTMLParser):
    """Compare saved content after importer formatting, without adding marker cards."""

    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.text = []
        self.references = []
        self.headings = []
        self.feed(source)
        self.close()

    def handle_data(self, data):
        self.text.append(data)

    def handle_starttag(self, tag, attrs):
        if tag in ("p", "div", "figure", "figcaption", "br", "td", "th", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6"):
            self.text.append(" ")
        attrs = dict(attrs)
        if tag in ("a", "img"):
            keys = ("href",) if tag == "a" else ("src", "alt")
            self.references.append((tag, [attrs.get(key) or "" for key in keys]))
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.headings.append(tag)

    def handle_endtag(self, tag):
        if tag in ("p", "div", "figure", "figcaption", "td", "th", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6"):
            self.text.append(" ")


def fingerprint(source):
    parsed = Semantics(source)
    # Block separators can be reformatted by Ghost; table payload bytes remain explicit cards.
    tables = Tables(source)
    value = [" ".join("".join(parsed.text).split()), parsed.references, parsed.headings,
             [source[start:end] for start, end in tables.spans]]
    return hashlib.sha256(json.dumps(value, ensure_ascii=False).encode()).hexdigest()


def confirmed(post, takeover):
    try:
        children = json.loads(post["lexical"])["root"]["children"]
        for node in children:
            if node.get("type") == "html":
                source = node["html"]
                spans = Tables(source).spans
                if len(spans) != 1 or source[:spans[0][0]].strip() or source[spans[0][1]:].strip():
                    return False
        return (any(node.get("type") != "html" for node in children)
                and fingerprint(post["html"]) == takeover["fingerprint"])
    except (ValueError, TypeError, KeyError, AttributeError):
        return False


def state(row, post):
    takeover = (row["selection_inputs"] or {}).get("weekly_editor")
    mode = "automatic"
    if takeover:
        mode = "manual" if takeover["state"] == "converted" or confirmed(post, takeover) else "uncertain"
    eligible = post.get("status") == "draft" and row["first_published_at"] is None
    reason = None
    convertible = eligible and not takeover and row["pending_update"] is None and not row["mutation_pending"]
    if convertible:
        try:
            conversion_html(post)
        except HTTPException as exc:
            convertible, reason = False, exc.detail
    if not eligible:
        reason = "Only an unpublished saved draft can be taken over"
    elif row["pending_update"] is not None or row["mutation_pending"]:
        reason = "An automatic update must be reconciled before takeover"
    elif mode == "uncertain":
        reason = "Automatic updates are frozen; conversion is unconfirmed and will not be resent"
    return {"eligible": eligible, "ghost_post_id": post["id"], "title": post["title"],
            "updated_at": post["updated_at"], "mode": mode, "convertible": convertible, "reason": reason}


def save(db, row, takeover):
    inputs = {**row["selection_inputs"], "weekly_editor": takeover}
    db.execute("UPDATE newsletter_digests SET selection_inputs=%s,updated_at=now() WHERE id=%s",
               (Jsonb(inputs), row["id"]))
    row["selection_inputs"] = inputs


def read_digest(db, ghost_post_id):
    row = db.execute("SELECT * FROM newsletter_digests WHERE ghost_id=%s", (ghost_post_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Managed newsletter not found")
    if (row["selection_inputs"] or {}).get("policy_version") != digest.SELECTION_POLICY:
        raise HTTPException(409, "Legacy newsletter requires explicit recovery")
    return row


def weekly_editor(ghost_post_id, payload=None):
    with connect() as db:
        locked = False
        try:
            if payload is not None:
                locked = db.execute("SELECT pg_try_advisory_lock(710305) AS locked").fetchone()["locked"]
                if not locked:
                    raise HTTPException(409, "Newsletter preparation already running")
            row = read_digest(db, ghost_post_id)
            with httpx.Client(timeout=30, follow_redirects=False) as client:
                clock = {}
                client.event_hooks["response"].append(lambda response: clock.update(date=response.headers.get("date")))
                post = read_post(client, row)
                current = state(row, post)
                takeover = row["selection_inputs"].get("weekly_editor")
                if payload is None:
                    if takeover and takeover["state"] != "converted" and current["mode"] == "manual":
                        locked = db.execute("SELECT pg_try_advisory_lock(710305) AS locked").fetchone()["locked"]
                        if not locked:
                            raise HTTPException(409, "Newsletter preparation already running")
                        # Persist read-only Ghost reconciliation before the editor can change its fingerprint.
                        row = read_digest(db, ghost_post_id)
                        current = state(row, read_post(client, row))
                        takeover = row["selection_inputs"].get("weekly_editor")
                        if takeover and takeover["state"] != "converted" and current["mode"] == "manual":
                            save(db, row, {**takeover, "state": "converted"})
                    return current
                if takeover:
                    if current["mode"] == "manual" and takeover["state"] != "converted":
                        save(db, row, {**takeover, "state": "converted"})
                    return current
                if not current["convertible"]:
                    raise HTTPException(409, current["reason"])
                if post["updated_at"] != payload.updated_at:
                    raise HTTPException(409, "Newsletter changed; reload confirmation before takeover")
                # Ghost versions have second precision; never write in the same server second.
                try:
                    version = datetime.fromisoformat(post["updated_at"].replace("Z", "+00:00"))
                    server_time = parsedate_to_datetime(clock.get("date"))
                    if version.tzinfo is None or server_time.tzinfo is None or version >= server_time:
                        raise ValueError
                except (ValueError, TypeError, AttributeError):
                    raise HTTPException(409, "Newsletter version clock has not advanced; reload confirmation") from None
                html = conversion_html(post)
                takeover = {"state": "pending", "fingerprint": fingerprint(post["html"]), "updated_at": post["updated_at"]}
                # Autocommit makes the freeze durable BEFORE the only external mutation.
                save(db, row, takeover)
                try:
                    request(client, "PUT", post["id"] + "/", params={"source": "html", "formats": "html,lexical", "include": "tags"},
                            json={"posts": [{"html": html, "updated_at": post["updated_at"]}]})
                except GhostError as exc:
                    if exc.definitive:
                        save(db, row, {**takeover, "state": "rejected"})
                    # Even definite failures stay frozen; a replay only reads.
                try:
                    post = read_post(client, row)
                except ServiceError:
                    return {**current, "mode": "uncertain", "convertible": False,
                            "reason": "Automatic updates are frozen; Ghost conversion could not be confirmed"}
                result = state(row, post)
                if result["mode"] == "manual":
                    save(db, row, {**takeover, "state": "converted"})
                return result
        except ServiceError:
            raise HTTPException(502, "Ghost newsletter unavailable; no automatic conversion retry") from None
        finally:
            if locked:
                db.execute("SELECT pg_advisory_unlock(710305)")


@router.get("/ghost/posts/{ghost_post_id}/weekly-editor")
def get_weekly_editor(ghost_post_id: GhostId):
    return JSONResponse(weekly_editor(ghost_post_id), headers={"Cache-Control": "private, no-store"})


@router.post("/ghost/posts/{ghost_post_id}/weekly-editor")
def take_over_weekly_editor(ghost_post_id: GhostId, payload: TakeoverInput):
    return JSONResponse(weekly_editor(ghost_post_id, payload), headers={"Cache-Control": "private, no-store"})
