"""Clone a CURRENT saved smoke draft; never edit its source or run providers.

Run inside the smoke backend with this checks directory mounted:
  python /checks/check_weekly_order_fixture.py prepare
  python /checks/check_weekly_order_fixture.py verify [--append-marker 'exact suffix']
Use WEEKLY_ORDER_STATE for a fresh state path if the default already exists.
Verification requires a changed article order and synchronized highlights.
"""

import argparse
from collections import Counter
from copy import deepcopy
from datetime import date, timedelta
import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4

import httpx
from psycopg.conninfo import conninfo_to_dict
from psycopg.types.json import Jsonb

from newsletter.db import connect
from newsletter.publication import request


SOURCE = "6af071e34bf993000162cdd6"
STATE = Path(os.getenv("WEEKLY_ORDER_STATE", "/home/epinews/weekly-order-regression.json"))
TITLE = "Smoke ordering regression — not production"


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def fingerprint(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def safety():
    info = conninfo_to_dict(os.environ["DATABASE_URL"])
    assert info.get("host") == "database" and info.get("user") == "epinews"
    assert info.get("dbname") == "epinews" and not info.get("options")
    assert os.environ.get("APP_TOKEN") == "smoke-token"
    assert os.environ.get("GHOST_PUBLIC_URL") == "http://localhost:19080"
    assert os.environ.get("GHOST_API_URL") == "http://ghost:2368"
    os.environ["GHOST_ADMIN_API_KEY"] = json.loads(
        Path("/home/epinews/ghost-smoke.json").read_text())["key"]


def post(post_id):
    with httpx.Client(timeout=30) as client:
        found = request(client, "GET", post_id + "/",
                        params={"formats": "html,lexical", "include": "tags"})
    assert len(found) == 1 and found[0]["id"] == post_id
    return found[0]


def row(post_id):
    with connect() as db:
        found = db.execute("SELECT * FROM public.newsletter_digests WHERE ghost_id=%s",
                           (post_id,)).fetchall()
    assert len(found) == 1
    return found[0]


def descendants(node):
    yield node
    for child in node.get("children", []):
        yield from descendants(child)


def text(node):
    return "".join(child.get("text", "") for child in descendants(node))


def heading(node, tag):
    return node.get("type") in ("heading", "extended-heading") and node.get("tag") == tag


def source_url(node):
    links = [child["url"] for child in descendants(node) if child.get("type") == "link"]
    assert links and len(set(links)) == 1 and isinstance(links[0], str) and links[0].strip()
    return links[0]


def sections(document):
    nodes = document["root"]["children"]
    starts = [i for i, node in enumerate(nodes)
              if heading(node, "h2") and text(node).strip() == "جميع أخبار الأسبوع"]
    assert len(starts) == 1
    start = starts[0]
    end = next((i for i in range(start + 1, len(nodes)) if heading(nodes[i], "h2")), len(nodes))
    heads = [i for i in range(start + 1, end) if heading(nodes[i], "h3")]
    assert len(heads) > 1
    image_first = nodes[heads[0] - 1].get("type") == "image"
    assert all((nodes[i - 1].get("type") == "image") == image_first for i in heads)
    boundaries = []
    for i in heads:
        if image_first:
            while i > start + 1 and nodes[i - 1].get("type") == "image":
                i -= 1
        boundaries.append(i)
    articles = [nodes[i:j] for i, j in zip(boundaries, boundaries[1:] + [end])]
    urls = [source_url(nodes[i]) for i in heads]
    assert len(set(urls)) == len(urls)
    highlight_heads = [i for i, node in enumerate(nodes)
                       if heading(node, "h2") and text(node).strip() == "أبرز أخبار الأسبوع"]
    assert len(highlight_heads) == 1
    highlights_start = highlight_heads[0]
    assert highlights_start < start
    highlights_end = next(i for i in range(highlights_start + 1, len(nodes)) if heading(nodes[i], "h2"))
    lists = [child for node in nodes[highlights_start + 1:highlights_end]
             for child in descendants(node) if child.get("type") == "list"]
    assert len(lists) == 1 and lists[0].get("tag") == "ol"
    highlights = lists[0]
    assert highlights["children"] and all(item.get("type") == "listitem" for item in highlights["children"])
    highlight_urls = [source_url(item) for item in highlights["children"]]
    assert len(set(highlight_urls)) == len(highlight_urls) and set(highlight_urls) <= set(urls)
    return nodes[:boundaries[0]], articles, nodes[end:], urls, highlights, highlight_urls


def protected(state):
    assert fingerprint(post(state["source_id"])) == state["source_fingerprint"], "Original Ghost post changed"
    assert canonical(row(state["source_id"])) == canonical(state["source_digest"]), "Original digest row changed"


def save(state, fresh=False):
    with STATE.open("x" if fresh else "w", encoding="utf-8") as output:
        os.chmod(STATE, 0o600)
        json.dump(state, output, ensure_ascii=False, indent=2, default=str)


def prepare():
    assert not STATE.exists(), "Retained state exists; use a fresh WEEKLY_ORDER_STATE, never overwrite"
    original, digest_row = post(SOURCE), row(SOURCE)
    assert original["status"] == "draft"
    native = json.loads(original["lexical"])
    sections(native)
    identity = uuid4()
    state = {"source_id": SOURCE, "source_post": original, "source_digest": digest_row,
             "source_fingerprint": fingerprint(original), "integration_id": str(identity)}
    # Reserve state before the only external creation, so uncertain writes are never retried.
    save(state, fresh=True)
    with connect() as db:
        week = date(2035, 1, 7)
        while db.execute("SELECT 1 FROM public.newsletter_digests WHERE week_start=%s", (week,)).fetchone():
            week += timedelta(days=7)
    payload = {"title": TITLE, "slug": "smoke-ordering-regression-" + identity.hex,
               "status": "draft", "lexical": original["lexical"],
               "tags": [{"name": "#newsroom-" + str(identity), "slug": "newsroom-" + str(identity)},
                        {"name": "weekly-newsletter", "slug": "weekly-newsletter"}]}
    for key in ("feature_image", "feature_image_alt", "feature_image_caption", "custom_excerpt"):
        payload[key] = original.get(key)
    with httpx.Client(timeout=30) as client:
        clone, = request(client, "POST", "", params={"formats": "html,lexical", "include": "tags"},
                         json={"posts": [payload]})
    state["clone_id"] = clone["id"]
    save(state)
    baseline = post(clone["id"])
    assert baseline["status"] == "draft" and json.loads(baseline["lexical"]) == native
    inputs = deepcopy(digest_row["selection_inputs"])
    inputs["weekly_editor"] = {"state": "converted", "updated_at": baseline["updated_at"],
                               "fingerprint": fingerprint(native)}
    with connect() as db:
        created = db.execute("""INSERT INTO public.newsletter_digests
            (week_start,integration_id,status,title,html,story_count,ghost_id,ghost_url,
             epi_year,epi_week,epi_system,selection_inputs,managed_html,revision)
            VALUES (%s,%s,'delivered',%s,%s,%s,%s,%s,%s,1,%s,%s,%s,1) RETURNING *""",
            (week, identity, TITLE, baseline["html"], digest_row["story_count"], baseline["id"],
             baseline["url"], week.year, digest_row["epi_system"], Jsonb(inputs),
             digest_row["managed_html"])).fetchone()
    state.update(clone_baseline=baseline, native_clone_baseline=native, clone_digest=created)
    save(state)
    protected(state)
    print("PASS: protected original unchanged; isolated native clone prepared; clone_id=" + baseline["id"])


def verify(marker):
    state = json.loads(STATE.read_text())
    protected(state)
    current = post(state["clone_id"])
    assert current["status"] == "draft" and current["id"] == state["clone_id"]
    assert canonical(row(current["id"])) == canonical(state["clone_digest"]), "Clone digest changed"
    native = json.loads(current["lexical"])
    baseline = deepcopy(state["native_clone_baseline"])
    if marker:
        matches = [node for node in descendants(native["root"])
                   if node.get("type") == "text" and node.get("text", "").endswith(marker)]
        assert len(matches) == 1, "Expected one explicitly allowed appended marker"
        matches[0]["text"] = matches[0]["text"][:-len(marker)]
    prefix, articles, suffix, urls, highlights, highlight_urls = sections(native)
    old_prefix, old_articles, old_suffix, old_urls, old_highlights, _ = sections(baseline)
    assert urls != old_urls, "Article order has not changed"
    assert set(urls) == set(old_urls)
    assert highlight_urls == [url for url in urls if url in highlight_urls], "Highlights order is stale"
    assert Counter(map(canonical, articles)) == Counter(map(canonical, old_articles)), "Article blocks/text/images changed"
    # Native ordered-list ordinals change with position; editorial fields must not.
    def highlight_content(item):
        return canonical({key: value for key, value in item.items() if key != "value"})
    assert Counter(map(highlight_content, highlights["children"])) == Counter(map(highlight_content, old_highlights["children"])), "Highlight items changed"
    assert [item["value"] for item in highlights["children"]] == list(range(
        highlights.get("start", 1), highlights.get("start", 1) + len(highlights["children"])))
    # Ignore precisely the permitted permutations; every other serialized native field stays exact.
    highlights["children"] = old_highlights["children"]
    assert prefix == old_prefix and suffix == old_suffix, "Outside sections changed"
    assert Counter(map(canonical, native["root"]["children"])) == Counter(map(canonical, baseline["root"]["children"]))
    native["root"]["children"] = baseline["root"]["children"]
    assert native == baseline, "Native root metadata changed"
    for key in ("title", "slug", "url", "tags", "feature_image", "feature_image_alt", "feature_image_caption", "custom_excerpt"):
        assert current.get(key) == state["clone_baseline"].get(key), "Clone metadata changed: " + key
    protected(state)
    print("PASS: same draft clone; synchronized article/highlight URL order; exact native block/item/text/image preservation; protected original post and digest unchanged")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prepare", "verify"))
    parser.add_argument("--append-marker", default="")
    args = parser.parse_args()
    safety()
    if args.mode == "prepare":
        assert not args.append_marker
        prepare()
    else:
        verify(args.append_marker)
