"""Authenticated operator commands: python -m newsletter.operator --help."""

import argparse
import ipaddress
import json
import os
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID


class OperatorError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request(base, method, path, payload=None):
    token = os.getenv("APP_TOKEN", "").strip()
    if not token or not token.isascii() or any(ord(c) <= 32 or ord(c) == 127 for c in token):
        raise OperatorError("Set APP_TOKEN in the environment")
    try:
        origin = urlsplit(base)
        loopback = origin.hostname == "localhost"
        if not loopback:
            try:
                loopback = ipaddress.ip_address(origin.hostname).is_loopback
            except ValueError:
                pass
        if (origin.scheme not in ("http", "https") or not origin.hostname
                or (origin.scheme == "http" and not loopback)
                or origin.username is not None or origin.password is not None
                or origin.path not in ("", "/") or origin.query or origin.fragment
                or "?" in base or "#" in base or origin.port == 0
                or any(ord(c) <= 32 or ord(c) == 127 for c in base)):
            raise ValueError
    except (ValueError, TypeError):
        raise OperatorError("Use an HTTPS origin or loopback HTTP origin without credentials, path or query") from None
    body = None if payload is None else json.dumps(payload).encode()
    req = Request(base.rstrip("/") + "/api/" + path, data=body, method=method,
                  headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    try:
        with build_opener(NoRedirect()).open(req, timeout=600) as response:
            return json.load(response)
    except HTTPError as exc:
        code = exc.code
        exc.close()
        raise OperatorError(f"API returned HTTP {code}; inspect state before retrying") from None
    except (URLError, OSError, ValueError):
        raise OperatorError("API response unavailable; inspect state before retrying a mutation") from None


def positive_id(value):
    try:
        number = int(value)
        if not 0 < number <= 9223372036854775807:
            raise ValueError
        return number
    except ValueError:
        raise argparse.ArgumentTypeError("Expected a positive database ID") from None


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--base-url", default=os.getenv("EPINEWS_OPERATOR_URL", "http://localhost:8080"))
    commands = p.add_subparsers(dest="command", required=True)
    for name in ("status", "sources", "topics", "stories", "jobs", "calibration", "digests", "sync", "digest-prepare",
                 "editorial-memory", "editorial-memory-rebuild"):
        commands.add_parser(name)
    for name in ("story", "assessment", "source-assessment", "events", "generation-retry", "publication-retry", "topic-delete"):
        commands.add_parser(name).add_argument("id", type=positive_id)
    for name in ("assessment-retry", "source-assessment-retry"):
        assessment = commands.add_parser(name)
        assessment.add_argument("id", type=positive_id)
        assessment.add_argument("--request-id", type=UUID, help="Stable UUID for an explicit new assessment; reuse on retry")
    acquisition = commands.add_parser("acquisition-retry")
    acquisition.add_argument("id", type=positive_id)
    acquisition.add_argument("--request-id", type=UUID, required=True,
                             help="Stable UUID for an explicit acquisition recovery; reuse on retry")
    feedback = commands.add_parser("feedback")
    feedback.add_argument("id", type=positive_id)
    feedback.add_argument("label", choices=("like", "ignore", "clear"))
    source = commands.add_parser("source-add")
    source.add_argument("title")
    source.add_argument("url")
    source = commands.add_parser("source-set")
    source.add_argument("id", type=UUID, help="ChangeDetection watch UUID")
    source.add_argument("state", choices=("enabled", "paused"))
    for name in ("topic-add", "topic-set"):
        topic = commands.add_parser(name)
        if name == "topic-set":
            topic.add_argument("id", type=positive_id)
        topic.add_argument("name")
        topic.add_argument("--description", default="", help="Model guidance; topic-set replaces both fields")
    return p


def execute(args):
    name = args.command
    payload = None
    method = "GET"
    path = {"topics": "columns", "calibration": "preferences/calibration",
            "editorial-memory": "preferences/editorial-memory"}.get(name, name)
    if name in ("story", "assessment"):
        rows = request(args.base_url, "GET", "stories")
        row = next((row for row in rows if row["id"] == args.id), None)
        if row is None:
            raise OperatorError("Story not found")
        if name == "assessment":
            return {"story_id": args.id, "snapshot_revision": row["revision"], "assessment": row["assessment"]}
        row["handoff_complete"] = row.get("publication_status") == "published"
        row["current_ghost_public_status"] = "unknown; inspect Ghost"
        return row
    if name == "source-assessment":
        path = f"jobs/{args.id}/assessment"
    elif name == "source-assessment-retry":
        method, path = "POST", f"jobs/{args.id}/assessment/retry"
        if args.request_id:
            payload = {"request_id": str(args.request_id)}
    elif name == "events":
        path = f"jobs/{args.id}/events"
    elif name == "editorial-memory-rebuild":
        method, path = "POST", "preferences/editorial-memory/rebuild"
    elif name in ("sync", "digest-prepare"):
        method, path = "POST", "sync" if name == "sync" else "digests"
    elif name == "source-add":
        method, path, payload = "POST", "sources", {"title": args.title, "url": args.url}
    elif name == "source-set":
        method, path, payload = "PATCH", f"sources/{args.id}", {"enabled": args.state == "enabled"}
    elif name in ("topic-add", "topic-set", "topic-delete"):
        method = {"topic-add": "POST", "topic-set": "PATCH", "topic-delete": "DELETE"}[name]
        path = "columns" if name == "topic-add" else f"columns/{args.id}"
        if name != "topic-delete":
            payload = {"name": args.name, "description": args.description}
    elif name == "generation-retry":
        method, path = "POST", f"jobs/{args.id}/retry"
    elif name == "acquisition-retry":
        method, path, payload = "POST", f"jobs/{args.id}/acquisition/retry", {"request_id": str(args.request_id)}
    elif name in ("assessment-retry", "publication-retry", "feedback"):
        method = "POST"
        suffix = {"assessment-retry": "assessment/retry", "publication-retry": "publication/retry", "feedback": "feedback"}[name]
        path = f"stories/{args.id}/{suffix}"
        if name == "feedback":
            payload = {"label": args.label}
        elif name == "assessment-retry" and args.request_id:
            payload = {"request_id": str(args.request_id)}
    return request(args.base_url, method, path, payload)


def emit(value):
    text = json.dumps(value, ensure_ascii=False, indent=2, default=str)
    token = os.getenv("APP_TOKEN", "").strip()
    if token:
        text = text.replace(token, "[redacted]").replace(json.dumps(token)[1:-1], "[redacted]")
    print(text)


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        emit(execute(args))
        return 0
    except OperatorError as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
