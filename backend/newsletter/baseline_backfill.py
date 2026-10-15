"""Explicit one-time processing of frozen baseline URLs. Never drains normal work."""

import argparse
import hashlib
import inspect
import json
import sys
from uuid import UUID, uuid4

from newsletter.operator import OperatorError, emit


def rows(db):
    return db.execute("""SELECT b.source_id,b.article_url,s.title,s.enabled,s.present
        FROM newsletter_baseline_articles b JOIN newsletter_sources s ON s.id=b.source_id
        ORDER BY b.source_id,b.article_url""").fetchall()


def prepare(db, run_id):
    from psycopg.types.json import Jsonb
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(710308)")
        db.execute("""CREATE TABLE IF NOT EXISTS newsletter_baseline_backfill_runs (
            id uuid PRIMARY KEY, articles jsonb NOT NULL, outcomes jsonb NOT NULL DEFAULT '{}'::jsonb,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(), updated_at timestamptz)""")
        existing = db.execute("SELECT * FROM newsletter_baseline_backfill_runs WHERE id=%s FOR UPDATE", (run_id,)).fetchone()
        if existing:
            return existing
        articles = [{"source_id": str(row["source_id"]), "article_url": row["article_url"]} for row in rows(db)]
        if not articles:
            raise OperatorError("No baseline URLs are available")
        active = db.execute("""SELECT count(*) AS count FROM newsletter_jobs
            WHERE status IN ('pending','processing','failed')""").fetchone()["count"]
        if active:
            raise OperatorError("Normal queued work exists; establish a separate scope first")
        return db.execute("""INSERT INTO newsletter_baseline_backfill_runs(id,articles)
            VALUES (%s,%s) RETURNING *""", (run_id, Jsonb(articles))).fetchone()


def record(db, run_id, article_url, result):
    from psycopg.types.json import Jsonb
    db.execute("""UPDATE newsletter_baseline_backfill_runs SET outcomes=outcomes || %s,
        updated_at=clock_timestamp() WHERE id=%s""", (Jsonb({article_url: result}), run_id))


def resume(db, run_id):
    from newsletter.publication import configuration_error, enabled, ghost_only, process_publication
    from newsletter.worker import process_one
    if "job_id" not in inspect.signature(process_one).parameters:
        raise OperatorError("Scoped process_one(job_id=...) integration is required")
    if not enabled() or configuration_error() or not ghost_only():
        raise OperatorError("Draft-first publication must be enabled and configured")
    if not db.execute("SELECT pg_try_advisory_lock(710308) AS locked").fetchone()["locked"]:
        raise OperatorError("Another baseline backfill is running")
    try:
        run = db.execute("SELECT * FROM newsletter_baseline_backfill_runs WHERE id=%s", (run_id,)).fetchone()
        if run is None:
            raise OperatorError("Backfill run not found; prepare it first")
        for article in run["articles"]:
            url = article["article_url"]
            previous = run["outcomes"].get(url, {})
            if previous.get("state") in ("complete", "skipped", "failed", "retired"):
                continue
            with db.transaction():
                source = db.execute("SELECT id,title,enabled,present FROM newsletter_sources WHERE id=%s FOR UPDATE", (article["source_id"],)).fetchone()
                if not source or not source["enabled"] or not source["present"]:
                    record(db, run_id, url, {"state": "source_unavailable"})
                    continue
                job = db.execute("SELECT id,status FROM newsletter_jobs WHERE source_id=%s AND article_url=%s FOR UPDATE", (source["id"], url)).fetchone()
                if job is None:
                    snapshot = "backfill:" + hashlib.sha256(url.encode()).hexdigest()
                    job = db.execute("""INSERT INTO newsletter_jobs
                        (source_id,snapshot_id,source_title,source_url,raw_content,article_url,discovered_at)
                        VALUES (%s,%s,%s,%s,'',%s,clock_timestamp()) RETURNING id,status""",
                        (source["id"], snapshot, source["title"], url, url)).fetchone()
                job_id = job["id"]
                record(db, run_id, url, {"state": "queued", "job_id": job_id})
            process_one(job_id=job_id)
            job = db.execute("SELECT status,error FROM newsletter_jobs WHERE id=%s", (job_id,)).fetchone()
            story = db.execute("SELECT id FROM newsletter_stories WHERE job_id=%s", (job_id,)).fetchone()
            if story:
                process_publication(story_id=story["id"])
            state = "complete" if job["status"] == "complete" else job["status"]
            record(db, run_id, url, {"state": state, "job_id": job_id, "story_id": story and story["id"], "error": job["error"]})
        return db.execute("SELECT * FROM newsletter_baseline_backfill_runs WHERE id=%s", (run_id,)).fetchone()
    finally:
        db.execute("SELECT pg_advisory_unlock(710308)")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("prepare", "resume", "audit"):
        commands.add_parser(command).add_argument("--run-id", required=True, type=UUID)
    args = parser.parse_args(argv)
    from newsletter.db import connect
    import psycopg
    try:
        with connect() as db:
            if args.command == "prepare":
                result = prepare(db, args.run_id)
            elif args.command == "resume":
                result = resume(db, args.run_id)
            else:
                result = db.execute("SELECT * FROM newsletter_baseline_backfill_runs WHERE id=%s", (args.run_id,)).fetchone()
                if result is None:
                    raise OperatorError("Backfill run not found")
            emit(result)
        return 0
    except (OperatorError, psycopg.Error, KeyError) as error:
        print(str(error) if isinstance(error, OperatorError) else "Baseline backfill unavailable; inspect audit before retrying", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
