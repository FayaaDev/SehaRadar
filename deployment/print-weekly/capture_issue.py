"""Capture public week 41 copy/assets; default verifies saved inputs without network.

Run in an isolated epinews-smoke Docker job using the existing print-weekly image.
--capture performs anonymous public GETs only; no application credentials required.
Paths in issue.json are relative to this directory. HTML snapshots are unmodified
response bodies, not executable print inputs. Re-running capture requires an empty
output directory so the original evidence cannot be silently replaced.
"""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

from PIL import Image
from playwright.sync_api import sync_playwright

URL = "https://seharadar.com/weekly-newsletter/"
SEED = "physicalv2:2026:MMWR:41"
ROOT = Path(__file__).resolve().parent

# Preserve paragraph/list/table boundaries and link labels, without interpreting
# remote scripts or allowing the parsing browser to make network requests.
BLOCKS = """root => {
  const text = e => {
    const copy = e.cloneNode(true);
    copy.querySelectorAll('br').forEach(br => br.replaceWith(' '));
    copy.querySelectorAll('td,th,p').forEach(n => n.append(' '));
    return copy.textContent.replace(/\\s+/g, ' ').trim();
  };
  const links = e => Array.from(e.querySelectorAll('a[href]')).map(a =>
    ({text: text(a), url: a.getAttribute('href')}));
  const block = e => ({tag: e.tagName.toLowerCase(), text: text(e), html: e.outerHTML,
    links: links(e),
    ...(e.matches('ol,ul') ? {items: Array.from(e.children).map(li => ({
      text: text(li), title: text(li.querySelector('strong') || li),
      paragraphs: (() => {
        if (li.querySelector('p')) return Array.from(li.querySelectorAll('p')).map(text);
        const body = li.cloneNode(true);
        body.querySelector('strong')?.remove();
        return [text(body)].filter(Boolean);
      })(), links: links(li),
      html: li.outerHTML}))} : {}),
    ...(e.matches('table') ? {rows: Array.from(e.rows).map(r =>
      Array.from(r.cells).map(c => ({text: text(c), links: links(c)})))} : {})});
  return Array.from(root.children).map(block);
}"""


def digest(data):
    return sha256(data).hexdigest()


def rank(article):
    return digest((SEED + "\n" + article["source_url"]).encode())


def lengths(paragraphs):
    text = "\n".join(paragraphs)
    return {"characters": len(text), "whitespace_words": len(text.split()),
            "paragraphs": len(paragraphs)}


def parse_issue(page, html):
    page.set_content(html, wait_until="domcontentloaded")
    title = page.locator("article.single h1").inner_text().strip()
    assert title == "نشرة رادار صحة | الأسبوع الوبائي 41 لعام 2026", title
    blocks = page.locator("article.single .gh-content").evaluate(BLOCKS)
    assert "11 – 17 أكتوبر 2026" in blocks[0]["text"]
    sections, opening, articles = [], [], []
    section = None
    article = None
    for block in blocks:
        if block["tag"] == "h2":
            section = {"title": block["text"], "blocks": []}
            sections.append(section)
            article = None
        elif block["tag"] == "h3":
            assert section["title"] == "جميع أخبار الأسبوع"
            article = {"id": f"article-{len(articles) + 1:02d}",
                       "issue_order": len(articles) + 1, "title": block["text"],
                       "source_url": block["links"][0]["url"], "blocks": []}
            articles.append(article)
        elif article is not None:
            article["blocks"].append(block)
        elif section is not None:
            section["blocks"].append(block)
        else:
            opening.append(block)
    assert len(articles) == 21
    for article in articles:
        credit = article["blocks"][-1]["text"]
        assert " · " in credit and ("وقت الالتقاط:" in credit or "تاريخ النشر في المصدر:" in credit)
        article["source_title"] = credit.split(" · ")[0]
        article["source_credit_line"] = credit
        article["source_domain"] = urlsplit(article["source_url"]).hostname
        article["source_credit"] = {"www.theguardian.com": "The Guardian", "www.bbc.com": "BBC News",
                                    "www.emro.who.int": "منظمة الصحة العالمية — إقليم شرق المتوسط",
                                    "www.ecdc.europa.eu": "ECDC",
                                    "www.cidrap.umn.edu": "CIDRAP", "www.statnews.com": "STAT",
                                    "ua.news": "UA.News"}[article["source_domain"]]
        article["body_paragraphs"] = [b["text"] for b in article["blocks"][:-1]]
        assert len(article["body_paragraphs"]) == 2
        article["fit"] = lengths(article["body_paragraphs"])
        article["fit"]["title_characters"] = len(article["title"])
        article["selection_rank_sha256"] = rank(article)
    highlights = next(s for s in sections if s["title"] == "أبرز أخبار الأسبوع")
    assert len(highlights["blocks"][0]["items"]) == 5
    assert all(h["paragraphs"] for h in highlights["blocks"][0]["items"])
    supporting = [s for s in sections if s["title"] not in
                  ("أبرز أخبار الأسبوع", "جميع أخبار الأسبوع")]
    # The last disclaimer is a separate paragraph, not part of the history item.
    disclaimer = supporting[-1]["blocks"].pop()
    assert disclaimer["text"].startswith("هذه النشرة للتوعية العامة")
    for section in supporting:
        section["paragraphs"] = [b["text"] for b in section["blocks"] if b["tag"] == "p"]
    return {"schema_version": 1, "title": title, "date_label": "11 – 17 أكتوبر 2026",
            "week": {"number": 41, "year": 2026, "system": "MMWR",
                     "start": "2026-10-11", "end": "2026-10-17"},
            "opening": {"date_block": opening[0],
                        "paragraphs": [b["text"] for b in opening[1:]],
                        "blocks": opening[1:], "highlights_title": highlights["title"],
                        "highlights": highlights["blocks"][0]["items"]},
            "supporting_sections": supporting, "disclaimer": disclaimer,
            "section_order": [s["title"] for s in sections],
            "absent_sections": [], "article_inventory": articles}


def fetch(url, relative, resources):
    assert urlsplit(url).scheme == "https" and urlsplit(url).hostname == "seharadar.com", url
    request = Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Encoding": "identity"})
    with urlopen(request, timeout=60) as response:
        assert urlsplit(response.url).hostname == "seharadar.com"
        data = response.read()
        record = {"url": url, "resolved_url": response.url, "path": relative,
                  "retrieved_at": datetime.now(timezone.utc).isoformat(),
                  "status": response.status, "sha256": digest(data), "bytes": len(data),
                  "headers": {k: v for k, v in response.headers.items() if k.lower() in
                              ("content-type", "etag", "last-modified", "date", "content-length")}}
    path = ROOT / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as output:
        output.write(data)
    resources.append(record)
    return data


def capture(page):
    assert not (ROOT / "issue.json").exists() and not any((ROOT / "assets").glob("*")), \
        "Preserve original evidence; use an empty output directory for a new capture"
    resources = []
    raw = fetch(URL, "assets/source-issue.html", resources)
    issue = parse_issue(page, raw.decode())
    needed = {a["title"]: a for a in issue["article_inventory"]}
    # Read public listing pages until every issue title is matched.
    for number in range(1, 31):
        url = "https://seharadar.com/news/" if number == 1 else f"https://seharadar.com/news/page/{number}/"
        raw = fetch(url, f"assets/source-news-{number:02d}.html", resources)
        page.set_content(raw.decode(), wait_until="domcontentloaded")
        rows = page.locator("article.feed").evaluate_all("""es => es.map(e => ({
          title: e.querySelector('h2').textContent.trim(),
          url: e.querySelector('a[href]').getAttribute('href'),
          image: e.querySelector('img') ? {url:e.querySelector('img').getAttribute('src'),
            alt:e.querySelector('img').getAttribute('alt')} : null}))""")
        assert rows, f"No public listing rows at {url}"
        for row in rows:
            row["title"] = " ".join(row["title"].split())
            if row["title"] in needed:
                article = needed.pop(row["title"])
                article["public_url"] = urljoin(url, row["url"])
                article["listing_snapshot"] = f"assets/source-news-{number:02d}.html"
                article["listing_image"] = row["image"]
        if not needed:
            break
    assert not needed, f"No exact public title match: {list(needed)}"
    eligible = [a for a in issue["article_inventory"] if a["listing_image"]]
    assert len(eligible) >= 4, "Fewer than four image-bearing candidates; editorial choice needed"
    selected = sorted(eligible, key=rank)[:4]
    issue["selection"] = {"status": "proposed; content-fit review pending",
                          "seed": SEED, "count": 4, "population": 21,
                          "eligible_ids": [a["id"] for a in eligible],
                          "unfiltered_draw_ids": [a["id"] for a in sorted(issue["article_inventory"], key=rank)[:4]],
                          "eligibility": "Existing image on exact-title-matched public news listing; checked against source-citation-matched individual page for each selected article. Initial unfiltered four-article draw had no images; image eligibility declared before the final draw. No length/subject filtering or seed changes.",
                          "algorithm": "Filter issue-order inventory by existing public article image. Sort eligible articles by lowercase hex SHA-256 of UTF-8(seed + LF + exact source_url); take first 4, ascending hash order.",
                          "selected_ids": [a["id"] for a in selected]}
    for article in selected:
        name = article["id"]
        snapshot = f"assets/{name}.html"
        raw = fetch(article["public_url"], snapshot, resources)
        page.set_content(raw.decode(), wait_until="domcontentloaded")
        assert page.locator("article.single h1").inner_text().strip() == article["title"]
        evidence = page.locator("article.single").evaluate("""e => ({
          images: Array.from(e.querySelectorAll('figure img')).map(i => ({
            url: i.getAttribute('src'), srcset: i.getAttribute('srcset'),
            alt: i.getAttribute('alt'),
            caption: i.closest('figure').querySelector('figcaption')?.textContent.trim() || null,
            figure_html: i.closest('figure').outerHTML})),
          links: Array.from(e.querySelectorAll('.gh-content a[href]')).map(a => a.getAttribute('href')),
          body_html: e.querySelector('.gh-content').innerHTML})""")
        # Identity is supported both by the exact headline and source citation.
        def source_key(url):
            return (urlsplit(url).hostname, urlsplit(url).path.rstrip("/"))
        assert source_key(article["source_url"]) in [source_key(u) for u in evidence["links"]]
        article["public_snapshot"] = snapshot
        article["public_image_inventory"] = evidence["images"]
        assert len(evidence["images"]) == 1, f"Review image choice for {name}"
        image = evidence["images"][0]
        # Ghost's unresized public upload preserves original available pixels.
        image_url = re.sub(r"/content/images/size/[^/]+/", "/content/images/",
                           urljoin(article["public_url"], image["url"]))
        extension = Path(urlsplit(image_url).path).suffix
        image_path = f"assets/{name}{extension}"
        data = fetch(image_url, image_path, resources)
        with Image.open(BytesIO(data)) as decoded:
            decoded.load()
            width, height = decoded.size
            image_format = decoded.format
        generated = any("مولّد" in (image.get(k) or "") or "مولد" in (image.get(k) or "")
                        for k in ("alt", "caption"))
        article["caption"] = image["caption"]
        article["image_path"] = image_path
        article["image"] = {"path": image_path, "url": image_url, "sha256": digest(data),
                            "width": width, "height": height, "format": image_format,
                            "aspect_ratio": round(width / height, 4), "alt": image["alt"],
                            "caption": image["caption"], "credit": None,
                            "ownership": "Not stated in captured public image caption; article source is not a photo ownership claim.",
                            "kind": "generated illustration (explicit public label)" if generated else "not established by public caption",
                            "max_width_mm_at_150dpi": round(width * 25.4 / 150, 1),
                            "max_width_mm_at_300dpi": round(width * 25.4 / 300, 1),
                            "transforms": "none; original public upload bytes, no crop or upsampling"}
    issue["selected_articles"] = selected
    issue["capture"] = {"public_url": URL, "route": "agent-reach web / direct anonymous public HTTP GET",
                        "issue_snapshot": "assets/source-issue.html", "resources": resources,
                        "copy_policy": "Full source issue text; no condensation, correction, generation or editorial rewrite. Whitespace collapsed within blocks only; original markup retained.",
                        "images_note": "Issue has no embedded article images. Existing selected images come from exact-title/source-matched public individual articles; no third-party image acquisition.",
                        "reproduce": "Default script mode verifies saved HTML/assets offline. --capture in an empty output directory takes a new timestamped public capture; latest route may change, expected week/title checks reject a different issue."}
    write_issue(issue)


def write_issue(issue):
    issue["capture"]["source_credit_note"] = "Plain-text publication names derived from cited URL hostnames; exact original source title and dated credit line also retained. These are article credits, never image ownership claims."
    issue["fit"] = {"opening": lengths(issue["opening"]["paragraphs"]),
                    "highlights": lengths([h["text"] for h in issue["opening"]["highlights"]]),
                    "supporting_sections": lengths([b["text"] for s in issue["supporting_sections"] for b in s["blocks"]]),
                    "selected_bodies": lengths([p for a in issue["selected_articles"] for p in a["body_paragraphs"]]),
                    "note": "Counts are copy measurements, not proof of two-page layout fit. Four articles proposed without shortening; renderer/editor must review all opening/supporting copy."}
    (ROOT / "issue.json").write_text(json.dumps(issue, ensure_ascii=False, indent=2) + "\n")


def verify(page):
    issue = json.loads((ROOT / "issue.json").read_text())
    for resource in issue["capture"]["resources"]:
        data = (ROOT / resource["path"]).read_bytes()
        assert digest(data) == resource["sha256"], resource["path"]
        assert len(data) == resource["bytes"]
    parsed = parse_issue(page, (ROOT / issue["capture"]["issue_snapshot"]).read_text())
    for key in parsed:
        if key != "article_inventory":
            assert parsed[key] == issue[key], key
    for original, saved in zip(parsed["article_inventory"], issue["article_inventory"], strict=True):
        assert all(saved[k] == v for k, v in original.items()), original["id"]
    for article in issue["article_inventory"]:
        page.set_content((ROOT / article["listing_snapshot"]).read_text(), wait_until="domcontentloaded")
        rows = page.locator("article.feed").evaluate_all("""es => es.map(e => ({
          title:e.querySelector('h2').textContent.trim(), image:!!e.querySelector('img')}))""")
        assert any(" ".join(r["title"].split()) == article["title"] and r["image"] == bool(article["listing_image"]) for r in rows)
    eligible = [a for a in parsed["article_inventory"] if next(s for s in issue["article_inventory"] if s["id"] == a["id"])["listing_image"]]
    assert [a["id"] for a in eligible] == issue["selection"]["eligible_ids"]
    expected = sorted(eligible, key=rank)[:4]
    assert [a["id"] for a in expected] == issue["selection"]["selected_ids"]
    assert [a["id"] for a in issue["selected_articles"]] == issue["selection"]["selected_ids"]
    for original, selected in zip(expected, issue["selected_articles"], strict=True):
        assert selected == next(a for a in issue["article_inventory"] if a["id"] == selected["id"])
        assert selected["body_paragraphs"] == original["body_paragraphs"]
        with Image.open(ROOT / selected["image_path"]) as image:
            image.load()
            assert list(image.size) == [selected["image"]["width"], selected["image"]["height"]]
        assert digest((ROOT / selected["image_path"]).read_bytes()) == selected["image"]["sha256"]
        page.set_content((ROOT / selected["public_snapshot"]).read_text(), wait_until="domcontentloaded")
        assert page.locator("article.single h1").inner_text().strip() == selected["title"]
        assert page.locator("article.single figure").count() == 1
        assert page.locator("article.single figure").inner_text().strip() == (selected["caption"] or "")
        assert page.locator("article.single figure img").get_attribute("alt") == selected["image"]["alt"]
    print(json.dumps({"verified": True, "resources": len(issue["capture"]["resources"]),
                      "inventory": len(parsed["article_inventory"]), "selection": issue["selection"],
                      "fit": issue["fit"], "images": [{"id": a["id"], "title": a["title"],
                        "fit": a["fit"], "image": a["image"]} for a in issue["selected_articles"]]},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", action="store_true")
    parser.add_argument("--extract", action="store_true", help="Re-extract copy from saved snapshots without HTTP")
    args = parser.parse_args()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path="/opt/google/chrome/chrome",
                                             args=["--no-sandbox"])
        context = browser.new_context(java_script_enabled=False, service_workers="block")
        context.route("**/*", lambda route: route.abort())
        page = context.new_page()
        if args.capture:
            capture(page)
        elif args.extract:
            issue = json.loads((ROOT / "issue.json").read_text())
            parsed = parse_issue(page, (ROOT / issue["capture"]["issue_snapshot"]).read_text())
            for article, saved in zip(parsed.pop("article_inventory"), issue["article_inventory"], strict=True):
                saved.update(article)
            issue.update(parsed)
            issue["selected_articles"] = [next(a for a in issue["article_inventory"] if a["id"] == identity)
                                          for identity in issue["selection"]["selected_ids"]]
            write_issue(issue)
        verify(page)
        browser.close()
