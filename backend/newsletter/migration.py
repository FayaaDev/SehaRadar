"""Explicit-ID pending snapshot migration. Inventory/dry-run never writes."""

import argparse
from datetime import date, datetime
import inspect
import os
import sys
from uuid import UUID, uuid4

from newsletter.operator import OperatorError, emit, positive_id


SELECT = """SELECT s.id,s.job_id,s.revision,s.review_status,s.created_at,
    j.status AS job_status,j.captured_at,
    p.integration_id,p.status AS publication_status,p.ghost_status,p.ghost_id,
    p.delivered_at,p.published_revision,p.sent_revision,p.mutation_pending,p.available_at,p.lease_until,p.ghost_only,
    n.publication_activated_at
    FROM newsletter_stories s JOIN newsletter_jobs j ON j.id=s.job_id
    CROSS JOIN newsletter_state n LEFT JOIN newsletter_publications p ON p.story_id=s.id
    WHERE n.id=1"""


def exclusion(row, cutoff):
    if row["review_status"] != "pending":
        return "rejected" if row["review_status"] == "rejected" else "not_pending"
    if (row["delivered_at"] or row["ghost_id"] or row["published_revision"]
            or row["publication_status"] == "published"):
        return "already_handed_off"
    if row["publication_activated_at"] is None or row["created_at"] < row["publication_activated_at"]:
        return "outside_activation"
    if row["created_at"] > cutoff:
        return "after_inventory_cutoff"
    if row["job_status"] != "complete" or row["captured_at"] is None:
        return "capture_or_generation_incomplete"
    if row["integration_id"] and row["ghost_status"] != "draft":
        return "public_intent"
    if row["mutation_pending"] or row["publication_status"] == "blocked":
        return "uncertain_write_reconcile_first"
    if row["publication_status"] == "processing":
        return "processing"
    return None


def inventory(db, ids=None):
    cutoff = db.execute("SELECT clock_timestamp() AS cutoff").fetchone()["cutoff"]
    rows = db.execute(SELECT + (" AND s.id=ANY(%s)" if ids is not None else "") + " ORDER BY s.id",
                      (ids,) if ids is not None else ()).fetchall()
    items = [{**row, "exclusion": exclusion(row, cutoff)} for row in rows]
    found = {row["id"] for row in rows}
    return {"cutoff": cutoff, "eligible_ids": [row["id"] for row in items if row["exclusion"] is None],
            "missing_ids": sorted(set(ids or ()) - found), "items": items}


def json_value(value):
    import json
    return json.loads(json.dumps(value, default=lambda item: item.isoformat() if isinstance(item, (date, datetime)) else str(item)))


def prepare(db, run_id, ids):
    from psycopg.types.json import Jsonb
    ids = sorted(set(ids))
    if not ids:
        raise OperatorError("An explicit nonempty ID set is required")
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(710301)")
        db.execute("""CREATE TABLE IF NOT EXISTS newsletter_migration_runs (
            id uuid PRIMARY KEY, story_ids bigint[] NOT NULL,
            inventory jsonb NOT NULL, outcomes jsonb NOT NULL DEFAULT '{}'::jsonb,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(), updated_at timestamptz)""")
        existing = db.execute("SELECT * FROM newsletter_migration_runs WHERE id=%s FOR UPDATE", (run_id,)).fetchone()
        if existing:
            if existing["story_ids"] != ids:
                raise OperatorError("Run identity already belongs to a different ID set")
            return existing
        db.execute("SELECT id FROM newsletter_stories WHERE id=ANY(%s) ORDER BY id FOR UPDATE", (ids,))
        db.execute("SELECT story_id FROM newsletter_publications WHERE story_id=ANY(%s) ORDER BY story_id FOR UPDATE", (ids,))
        report = inventory(db, ids)
        if report["missing_ids"] or report["eligible_ids"] != ids:
            raise OperatorError("Selected IDs are not all eligible; run dry-run for exclusions")
        return db.execute("""INSERT INTO newsletter_migration_runs(id,story_ids,inventory)
            VALUES (%s,%s,%s) RETURNING *""", (run_id, ids, Jsonb(json_value(report)))).fetchone()


def run_record(db, run_id):
    if not db.execute("SELECT to_regclass('newsletter_migration_runs') AS name").fetchone()["name"]:
        raise OperatorError("No migration ledger; prepare an approved run first")
    row = db.execute("SELECT * FROM newsletter_migration_runs WHERE id=%s", (run_id,)).fetchone()
    if row is None:
        raise OperatorError("Migration run not found")
    return row


def checkpoint(db, run_id, story_id, result):
    from psycopg.types.json import Jsonb
    db.execute("""UPDATE newsletter_migration_runs SET outcomes=outcomes || %s,
        updated_at=clock_timestamp() WHERE id=%s AND %s=ANY(story_ids)""",
        (Jsonb({str(story_id): json_value(result)}), run_id, story_id))


def resume(db, run_id):
    from newsletter.db import record_event
    from newsletter.publication import configuration_error, enabled, process_publication
    # Fail before enqueuing if running an image without the exact-ID integration hook.
    if "story_id" not in inspect.signature(process_publication).parameters:
        raise OperatorError("Scoped process_publication(story_id=...) integration is required")
    if not enabled() or configuration_error():
        raise OperatorError("Publication must be enabled and configured before resuming")
    if os.getenv("NEWSROOM_GHOST_ONLY", "false").lower() != "true":
        raise OperatorError("Enable the authorized Ghost-only rollout before resuming")
    if not db.execute("SELECT pg_try_advisory_lock(710307) AS locked").fetchone()["locked"]:
        raise OperatorError("Another migration is running")
    try:
        run = run_record(db, run_id)
        frozen = {row["id"]: row for row in run["inventory"]["items"]}
        for story_id in run["story_ids"]:
            with db.transaction():
                db.execute("SELECT pg_advisory_xact_lock(710301)")
                db.execute("SELECT id FROM newsletter_stories WHERE id=%s FOR UPDATE", (story_id,))
                db.execute("SELECT story_id FROM newsletter_publications WHERE story_id=%s FOR UPDATE", (story_id,))
                row = db.execute(SELECT + " AND s.id=%s", (story_id,)).fetchone()
                reason = exclusion(row, datetime.fromisoformat(run["inventory"]["cutoff"])) if row else "missing"
                if row:
                    if row["created_at"].isoformat() != frozen[story_id]["created_at"]:
                        reason = "snapshot_changed"
                    if row["revision"] != frozen[story_id]["revision"] or row["job_id"] != frozen[story_id]["job_id"]:
                        reason = "snapshot_changed"
                    previous = run["outcomes"].get(str(story_id), {})
                    identity = previous.get("integration_id") or frozen[story_id]["integration_id"]
                    if identity and str(row["integration_id"]) != identity:
                        reason = "outbox_identity_changed"
                    # Only a prepared, identity-matched, non-ambiguous expired claim
                    # may reach the scoped publisher's existing lease recovery.
                    if reason == "processing" and identity and row["lease_until"] is not None:
                        now = db.execute("SELECT clock_timestamp() AS now").fetchone()["now"]
                        if row["lease_until"] < now:
                            reason = None
                if reason:
                    checkpoint(db, run_id, story_id, {**run["outcomes"].get(str(story_id), {}),
                               "state": "handoff_complete" if reason == "already_handed_off" and row["delivered_at"] else reason,
                               "publication_status": row["publication_status"] if row else None})
                    continue
                queued = db.execute("""INSERT INTO newsletter_publications(story_id,integration_id,ghost_status,ghost_only)
                    VALUES (%s,%s,'draft',true) ON CONFLICT(story_id) DO NOTHING RETURNING revision""",
                    (story_id, uuid4())).fetchone()
                if queued:
                    record_event(db, row["job_id"], "publication_queued", revision=queued["revision"])
                else:
                    db.execute("UPDATE newsletter_publications SET ghost_only=true WHERE story_id=%s AND NOT ghost_only",
                               (story_id,))
                identity = db.execute("SELECT integration_id FROM newsletter_publications WHERE story_id=%s",
                                      (story_id,)).fetchone()["integration_id"]
                checkpoint(db, run_id, story_id, {"state": "queued", "integration_id": identity})
            # Exactly one scoped claim per selected ID; no global drain or forced retry.
            process_publication(story_id=story_id)
            row = db.execute(SELECT + " AND s.id=%s", (story_id,)).fetchone()
            checkpoint(db, run_id, story_id, {"state": "handoff_complete" if row["delivered_at"] else row["publication_status"],
                       "integration_id": row["integration_id"], "ghost_id": row["ghost_id"],
                       "mutation_pending": row["mutation_pending"], "sent_revision": row["sent_revision"],
                       "delivered_at": row["delivered_at"], "current_ghost_public_status": "unknown; inspect Ghost"})
        return run_record(db, run_id)
    finally:
        db.execute("SELECT pg_advisory_unlock(710307)")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="command", required=True)
    commands.add_parser("inventory")
    dry = commands.add_parser("dry-run")
    dry.add_argument("--ids", nargs="+", required=True, type=positive_id)
    prepare_parser = commands.add_parser("prepare")
    prepare_parser.add_argument("--run-id", required=True, type=UUID)
    prepare_parser.add_argument("--ids", nargs="+", required=True, type=positive_id)
    for name in ("resume", "audit"):
        commands.add_parser(name).add_argument("--run-id", required=True, type=UUID)
    args = p.parse_args(argv)
    from newsletter.db import connect
    import psycopg
    try:
        with connect() as db:
            if args.command in ("inventory", "dry-run", "audit"):
                with db.transaction():
                    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                    if args.command == "audit":
                        run = run_record(db, args.run_id)
                        result = {"run": run, "current": inventory(db, run["story_ids"])}
                    else:
                        result = inventory(db, getattr(args, "ids", None))
            elif args.command == "prepare":
                result = prepare(db, args.run_id, args.ids)
            else:
                result = resume(db, args.run_id)
            emit(result)
        return 0
    except (OperatorError, psycopg.Error, KeyError) as exc:
        print(str(exc) if isinstance(exc, OperatorError) else "Migration unavailable; inspect audit before resuming", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
