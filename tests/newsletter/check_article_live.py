"""Live renderer/provider check, with all database writes in a disposable schema.

Run from repository root (uses existing images/services; no build):
docker compose run --rm --no-deps \
  -v "$PWD/backend/newsletter:/app/newsletter:ro" \
  -v "$PWD/tests/newsletter:/checks:ro" \
  -e GHOST_PUBLISHING_ENABLED=false backend python /checks/check_article_live.py
"""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from uuid import UUID, uuid4

import httpx
import psycopg
from psycopg import sql

sys.path.insert(0, "/app")

from newsletter.articles import article_url, render_page
from newsletter.db import connect, initialize
from newsletter.services import ServiceError, cd_request, llm_configured


SOURCES = (
    ("Anthropic News", "https://www.anthropic.com/news"),
    ("Hugging Face Blog", "https://huggingface.co/blog"),
)


def report(**values):
    print(json.dumps(values, ensure_ascii=False), flush=True)


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def live_render(client, url, mode):
    # The deployed renderer has one slot shared with normal synchronization.
    statuses = []
    def observe(response):
        statuses.append(response.status_code)
    client.event_hooks["response"].append(observe)
    try:
        for attempt in range(12):
            try:
                return render_page(client, url, mode)
            except ServiceError:
                report(render_url=url, mode=mode, attempt=attempt + 1,
                       http_status=statuses[-1] if statuses else None)
                if not statuses or statuses[-1] != 503 or attempt == 11:
                    raise
                time.sleep(5)
    finally:
        client.event_hooks["response"].remove(observe)


def worker_check(job_id):
    # Fresh process, current bind-mounted worker; call the real provider unchanged.
    from newsletter import worker

    original = worker.generate_story
    evidence = {"provider_called": False}

    def generate(job, columns):
        with connect() as db:
            stored = db.execute("SELECT * FROM newsletter_jobs WHERE id=%s", (job_id,)).fetchone()
        require(job["id"] == job_id, "Worker claimed an unexpected job")
        require(stored["article_captured_at"] is not None, "Model started before persisted article capture")
        require(job["raw_content"] == stored["raw_content"], "Model source_content differs from stored article")
        require(job["source_url"] == stored["source_url"] and job["source_title"] == stored["source_title"],
                "Model attribution differs from persisted final article")
        require(len(job["raw_content"].strip()) >= 200, "Model input is too short")
        evidence.update(provider_called=True, source_content_chars=len(job["raw_content"][:40000]))
        return original(job, columns)

    worker.generate_story = generate
    require(worker.process_one(), "Worker did not process the selected job")
    report(**evidence)


def check_source(db, client, name, listing, watches):
    matches = []
    for watch_id, summary in watches.items():
        if summary.get("url", "").rstrip("/") == listing:
            watch = cd_request(client, "GET", f"/{UUID(watch_id)}").json()
            if watch.get("url", "").rstrip("/") == listing and watch.get("paused") is False:
                matches.append((str(UUID(watch_id)), watch))
    require(matches, f"No enabled watch with authoritative details for {name}")
    watch_id, watch = matches[0]
    require(watch.get("fetch_backend") in ("html_requests", "html_webdriver"), "Watch is not an HTML source")
    db.execute("""INSERT INTO newsletter_sources(id,title,url,enabled,present,article_mode)
        VALUES (%s,%s,%s,true,true,true)""", (watch_id, watch.get("title") or name, listing))
    report(source=name, listing=listing, watch_id=watch_id, enabled=True)
    page = live_render(client, listing, "discover")
    listing_urls = {article_url(listing).rstrip("/"), article_url(page["url"]).rstrip("/")}
    candidates = []
    for link in page["links"]:
        url = article_url(link["url"])
        if url.rstrip("/") not in listing_urls and url not in candidates:
            candidates.append(url)
    report(source=name, listing=listing, watch_id=watch_id, enabled=True,
           candidates=len(candidates), listing_chars=len(page["text"]), listing_title=page["title"])
    require(candidates, "Discovery returned no article candidates")
    for position, url in enumerate(candidates[:3], 1):
        try:
            article = live_render(client, url, "article")
            require(article["title"].strip(), "Article title is empty")
            require(article["url"].rstrip("/") not in listing_urls, "Article redirected to the listing")
            require(len(article["text"].strip()) >= 200, "Article is shorter than 200 characters")
        except (ServiceError, AssertionError) as exc:
            report(source=name, candidate=position, article=url, outcome="capture_failed", error=str(exc))
            continue
        report(source=name, candidate=position, article=article["url"], title=article["title"],
               preflight_capture_chars=len(article["text"]))
        job_id = db.execute("""INSERT INTO newsletter_jobs
            (source_id,snapshot_id,source_title,source_url,raw_content,article_url,discovered_at)
            VALUES (%s,%s,%s,%s,'',%s,clock_timestamp()) RETURNING id""",
            (watch_id, "article:" + hashlib.sha256(url.encode()).hexdigest(),
             watch.get("title") or name, url, url)).fetchone()["id"]
        child = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker", str(job_id)],
                               capture_output=True, text=True, timeout=240)
        require(child.returncode == 0, "Fresh worker check failed; child output suppressed for credential safety")
        evidence = json.loads(child.stdout)
        row = db.execute("""SELECT j.*,s.headline,s.body FROM newsletter_jobs j
            LEFT JOIN newsletter_stories s ON s.job_id=j.id WHERE j.id=%s""", (job_id,)).fetchone()
        events = [r["event"] for r in db.execute(
            "SELECT event FROM newsletter_events WHERE job_id=%s ORDER BY id", (job_id,))]
        report(source=name, candidate=position, article=row["source_url"], title=row["source_title"],
               capture_chars=len(row["raw_content"]), job_status=row["status"], attempts=row["attempts"],
               headline=row["headline"], summary_chars=len(row["body"] or ""),
               error=row["error"], events=events, **evidence)
        if row["status"] != "complete":
            # Failed candidates must not be reclaimed before the next selected job.
            db.execute("UPDATE newsletter_jobs SET available_at='infinity' WHERE id=%s", (job_id,))
            continue
        require(evidence["provider_called"], "No real provider call observed")
        require(row["article_captured_at"] is not None and len(row["raw_content"].strip()) >= 200,
                "Worker did not persist an article capture")
        require(row["source_title"].strip() and row["source_url"].rstrip("/") not in listing_urls,
                "Worker final attribution is not an article")
        require(re.search(r"[\u0621-\u064a]", row["headline"]) and re.search(r"[\u0621-\u064a]", row["body"]),
                "Generated headline/body do not contain Arabic")
        require(events == ["generation_started", "capture_saved", "llm_started", "generation_completed"],
                "Unexpected capture/model/completion event order")
        return True
    return False


def main():
    os.environ["GHOST_PUBLISHING_ENABLED"] = "false"
    schema = "article_live_" + uuid4().hex
    # Explicit options keep the administrative connection outside the test search_path.
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True,
                          options="-csearch_path=pg_catalog", connect_timeout=10) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            os.environ["PGOPTIONS"] = f"-csearch_path={schema}"
            with connect() as db:
                require(db.execute("SELECT current_schema() AS name").fetchone()["name"] == schema,
                        "Database search_path is not isolated")
            initialize()
            with connect() as db, httpx.Client(timeout=90, follow_redirects=False) as client:
                require(db.execute("SELECT current_schema() AS name").fetchone()["name"] == schema,
                        "Database search_path changed")
                endpoint = os.environ["CHANGEDETECTION_URL"].rstrip("/") + "/api/v1/newsroom/render"
                unauthorized = client.post(endpoint, json={"url": SOURCES[0][1], "mode": "discover"})
                private = client.post(endpoint, headers={"x-api-key": os.environ["CHANGEDETECTION_API_KEY"]},
                                      json={"url": "http://127.0.0.1", "mode": "discover"})
                report(unauthenticated_status=unauthorized.status_code, private_url_status=private.status_code)
                require(unauthorized.status_code == 403, "Unauthenticated endpoint did not return 403")
                require(private.status_code == 400, "Private URL did not return 400")
                require(llm_configured(), "Real provider configuration is missing")
                watches = cd_request(client, "GET", "").json()
                outcomes = {}
                for name, listing in SOURCES:
                    try:
                        outcomes[name] = check_source(db, client, name, listing, watches)
                    except (ServiceError, AssertionError) as exc:
                        outcomes[name] = False
                        report(source=name, outcome="failed", error=str(exc))
                require(db.execute("SELECT count(*) AS n FROM newsletter_publications").fetchone()["n"] == 0,
                        "Isolated check unexpectedly created publication intent")
                require(db.execute("SELECT publication_activated_at FROM newsletter_state WHERE id=1").fetchone()
                        ["publication_activated_at"] is None, "Isolated publishing was activated")
                report(outcomes=outcomes, isolated_stories=db.execute(
                    "SELECT count(*) AS n FROM newsletter_stories").fetchone()["n"], isolated_outbox=0)
                return 0 if all(outcomes.values()) else 1
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
            require(admin.execute("SELECT 1 FROM pg_namespace WHERE nspname=%s", (schema,)).fetchone() is None,
                    "Temporary schema cleanup failed")
            report(cleanup="temporary schema dropped")


if __name__ == "__main__":
    try:
        if len(sys.argv) == 3 and sys.argv[1] == "--worker":
            worker_check(int(sys.argv[2]))
        else:
            sys.exit(main())
    except (ServiceError, AssertionError) as exc:
        report(outcome="failed", error=str(exc))
        sys.exit(1)
    except Exception as exc:
        # HTTP/SQL exceptions can contain connection strings or response bodies.
        report(outcome="failed", error_type=type(exc).__name__)
        sys.exit(1)
