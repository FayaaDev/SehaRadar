"""Export public, evidence-backed newsroom decisions from a read-only snapshot."""

import argparse
import json
import re
import sys
from html.parser import HTMLParser
from urllib.parse import urlsplit, urlunsplit

import httpx

from newsletter import publication
from newsletter.db import connect


DECISIONS = """
    SELECT p.ghost_id, j.source_url, j.captured_at, a.model, a.policy, a.completed_at,
           (a.result->'health'->>'confidence')::double precision AS health_confidence,
           s.created_at AS drafted_at, p.delivered_at
    FROM newsletter_publications p
    JOIN newsletter_stories s ON s.id = p.story_id
    JOIN newsletter_jobs j ON j.id = s.job_id
    JOIN newsletter_source_assessments a ON a.id = s.source_assessment_id AND a.job_id = j.id
    WHERE p.ghost_only AND p.ghost_status = 'draft' AND p.status = 'published'
      AND p.ghost_id IS NOT NULL AND p.delivered_at IS NOT NULL
      AND j.captured_at IS NOT NULL AND a.status = 'complete' AND a.eligible
      AND a.result->'health'->>'choice' = 'public_health'
    ORDER BY p.delivered_at DESC, p.story_id DESC
"""


def public_url(value, *, origin=None):
    try:
        url = urlsplit(value or "")
        if (url.scheme != "https" or not url.hostname or url.username or url.password
                or url.port not in (None, 443) or any(ord(c) < 33 for c in value)):
            return None
        if origin is not None and (url.hostname != origin.hostname or url.path in ("", "/")):
            return None
        return urlunsplit((url.scheme, url.netloc, url.path, "", ""))
    except ValueError:
        return None


def public_decision(row, post, origin):
    if post.get("id") != row["ghost_id"] or post.get("status") != "published":
        return None
    article = public_url(post.get("url"), origin=origin)
    source = public_url(row["source_url"])
    if not all((article, source, post.get("title"), post.get("published_at"))):
        return None
    return {
        "article": article,
        "title": post["title"],
        "source": source,
        "captured_at": row["captured_at"].isoformat(),
        "assessment": {
            "model": row["model"], "policy": row["policy"],
            "confidence": row["health_confidence"], "at": row["completed_at"].isoformat(),
        },
        "drafted_at": row["drafted_at"].isoformat(),
        "delivered_at": row["delivered_at"].isoformat(),
        "published_at": post["published_at"],
    }


class PublicLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = set()

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.links.add(public_url(dict(attrs).get("href")))


def export(client, rows, origin, limit):
    decisions = []
    for row in rows:
        ghost_id = row["ghost_id"]
        if not re.fullmatch(r"[a-f0-9]{24}", ghost_id):
            continue
        posts = publication.request(client, "GET", "",
                                    params={"filter": f"id:{ghost_id}+status:published",
                                            "fields": "id,title,url,status,published_at"})
        if len(posts) != 1:
            continue
        decision = public_decision(row, posts[0], origin)
        if not decision:
            continue
        article = client.get(decision["article"])
        if article.status_code == 200:
            links = PublicLinks()
            links.feed(article.text)
            if decision["source"] not in links.links:
                continue
            decisions.append(decision)
            if len(decisions) == limit:
                return decisions
    raise ValueError(f"Found {len(decisions)} verified public articles; need {limit}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=10, choices=range(10, 31))
    args = parser.parse_args()
    try:
        _, _, origin = publication.configuration()
        with connect() as db, db.transaction():
            db.execute("SET TRANSACTION READ ONLY")
            rows = db.execute(DECISIONS + " LIMIT %s", (args.limit * 5,)).fetchall()
        with httpx.Client(timeout=10, follow_redirects=False) as client:
            json.dump(export(client, rows, origin, args.limit), sys.stdout, ensure_ascii=False)
            print()
    except (ValueError, publication.GhostError) as error:
        parser.exit(1, f"{error}\n")
    except Exception:
        parser.exit(1, "Could not read the newsroom database or verify a public article.\n")


if __name__ == "__main__":
    main()
