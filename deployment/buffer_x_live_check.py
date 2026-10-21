"""Operator-only SehaRadar-h3u one-shot; runnable through backend python stdin."""

import argparse
import json
import re
from uuid import UUID, NAMESPACE_URL, uuid5

import httpx
import psycopg

from newsletter import buffer_x as b, publication
from newsletter.db import connect
from newsletter.services import ServiceError


AUTHORIZATION = "SehaRadar-h3u"
BARRIER = "buffer_x_live_check_barrier"
RESULT = "buffer_x_live_check_result"
READBACK = "buffer_x_live_check_readback"


def append(db, job_id, event, detail):
    # record_event deliberately accepts only pipeline enums, not operator JSON.
    with db.transaction():
        db.execute("INSERT INTO newsletter_events(job_id,event,detail) VALUES (%s,%s,%s)",
                   (job_id, event, json.dumps(detail, ensure_ascii=False, allow_nan=False)))


def mapping(db, story_id, ghost_id):
    row = db.execute("""SELECT p.*,s.job_id FROM newsletter_publications p
        JOIN newsletter_stories s ON s.id=p.story_id
        JOIN newsletter_jobs j ON j.id=s.job_id WHERE p.story_id=%s""", (story_id,)).fetchone()
    if (row is None or row["ghost_id"] != ghost_id or row["delivered_at"] is None
            or row["published_revision"] < 1 or row["mutation_pending"]):
        raise b.BufferError("publication_mapping_invalid")
    return row


def eligible(db, row, state):
    outbox = db.execute("SELECT * FROM newsletter_buffer_x_outbox WHERE story_id=%s",
                        (row["story_id"],)).fetchone()
    if (outbox is None or outbox["status"] != "excluded"
            or outbox["reason_code"] != "activation_baseline"
            or any(outbox[key] is not None for key in
                   ("payload", "buffer_post_id", "ghost_post_id", "channel_id", "claim_token", "lease_until"))
            or outbox["mutation_pending"] or outbox["attempts"] != 0):
        raise b.BufferError("baseline_not_pristine")
    if db.execute("""SELECT 1 FROM newsletter_buffer_x_outbox WHERE story_id<>%s
            AND (ghost_post_id=%s OR (channel_id=%s AND payload->>'text'=%s))
            AND (payload IS NOT NULL OR mutation_pending OR buffer_post_id IS NOT NULL)""",
            (row["story_id"], row["ghost_id"], state["channel_id"], row.get("text"))).fetchone():
        raise b.BufferError("normal_buffer_identity_exists")
    if db.execute("SELECT 1 FROM newsletter_draft_actions WHERE ghost_post_id=%s AND action='delete'",
                  (row["ghost_id"],)).fetchone():
        raise b.BufferError("ghost_deleted")


def latest(db, client, row, channel):
    # Read all actual posts, not saved publication intent or the first API page.
    posts = publication.request(client, "GET", "", params={
        "limit": "all", "order": "published_at desc,id desc", "include": "tags", "formats": "html"})
    managed = db.execute("SELECT * FROM newsletter_publications").fetchall()
    candidates = []
    for owner in managed:
        matches = [post for post in posts if publication.has_tag(post, publication.identity_tag(owner))]
        if len(matches) > 1:
            raise b.BufferError("ghost_identity_ambiguous")
        for post in matches:
            publication.validate_post(post, owner)
            if owner["ghost_id"] and owner["ghost_id"] != post["id"]:
                raise b.BufferError("ghost_identity_mismatch")
            if b.is_public_news(post):
                candidates.append((b.published_at(post), UUID(str(owner["integration_id"])).int, post))
    if not candidates:
        raise b.BufferError("public_news_missing")
    post = max(candidates, key=lambda item: item[:2])[2]
    if post["id"] != row["ghost_id"]:
        raise b.BufferError("selected_article_not_latest")
    selected = publication.lookup(client, row)
    if (not b.is_public_news(selected) or selected["id"] != post["id"]
            or b.published_at(selected) != b.published_at(post)
            or b.post_payload(selected, channel) != b.post_payload(post, channel)):
        raise b.BufferError("ghost_changed_before_create")
    return b.post_payload(selected, channel)


def reconcile(db, client, barrier, events, submit):
    ids = {event["buffer_post_id"] for _, event in events if event.get("buffer_post_id")}
    base = {**barrier, "status": "held", "reason": "create_outcome_unknown"}
    if not ids:
        return base
    if len(ids) != 1 or not b.valid_id(next(iter(ids))):
        raise b.BufferError("ledger_identity_invalid")
    post_id = next(iter(ids))
    try:
        post = b.validated_result(b.graphql(client, b.GET_POST, {"id": post_id}).get("post"))
        if (post["id"] != post_id or post.get("channelId") != barrier["channel_id"]
                or post.get("text") != barrier["payload"]["text"]):
            raise b.BufferError("buffer_identity_mismatch")
        outcome = {"buffer_post_id": post_id, "status": post["status"], "externalLink": post.get("externalLink")}
    except ServiceError as exc:
        outcome = {"buffer_post_id": post_id, "status": "held",
                   "reason": str(exc) if isinstance(exc, b.BufferError) else "readback_unavailable"}
    if submit:
        append(db, barrier["job_id"], READBACK, {"request_id": barrier["request_id"], **outcome})
    return {**barrier, **outcome}


def run(story_id, ghost_id, submit=False):
    if type(story_id) is not int or story_id < 1 or not re.fullmatch(r"[0-9a-f]{24}", ghost_id):
        raise b.BufferError("selection_invalid")
    with connect() as db:
        if not db.autocommit:
            raise b.BufferError("autocommit_required")
        # Session lock spans every read, committed barrier, create and readback.
        db.execute("SELECT pg_advisory_lock(710307)")
        try:
            if not submit:
                db.execute("SET default_transaction_read_only=on")
            b.configuration()
            events = []
            for event in db.execute("""SELECT job_id,event,detail FROM newsletter_events
                    WHERE starts_with(event,'buffer_x_live_check_') ORDER BY id""").fetchall():
                try:
                    detail = json.loads(event["detail"])
                    if not isinstance(detail, dict):
                        raise ValueError
                except (ValueError, TypeError):
                    raise b.BufferError("ledger_invalid") from None
                events.append((event, detail))
            barriers = [detail for event, detail in events if event["event"] == BARRIER]
            with httpx.Client(timeout=30, follow_redirects=False) as client:
                if events:
                    if len(barriers) != 1:
                        raise b.BufferError("ledger_barrier_invalid")
                    barrier = barriers[0]
                    if (barrier.get("story_id") != story_id or barrier.get("ghost_post_id") != ghost_id
                            or barrier.get("authorization") != AUTHORIZATION):
                        raise b.BufferError("one_shot_already_consumed")
                    if (not isinstance(barrier.get("payload"), dict)
                            or not isinstance(barrier["payload"].get("text"), str)
                            or not b.valid_id(barrier.get("channel_id"))
                            or not b.valid_id(barrier.get("organization_id"))
                            or str(UUID(barrier["request_id"])) != barrier["request_id"]
                            or any(event["job_id"] != barrier.get("job_id")
                                   or detail.get("request_id") != barrier["request_id"]
                                   or event["event"] not in (BARRIER, RESULT, READBACK)
                                   for event, detail in events)):
                        raise b.BufferError("ledger_identity_invalid")
                    return reconcile(db, client, barrier, events, submit)
                state = db.execute("SELECT * FROM newsletter_buffer_x_state WHERE id=1").fetchone()
                _, configured = b.configuration()
                if (not b.enabled() or state is None or state["activated_at"] is None
                        or not b.valid_id(state["channel_id"]) or not b.valid_id(state["organization_id"])
                        or (configured and configured != state["channel_id"])):
                    raise b.BufferError("activation_unavailable")
                row = mapping(db, story_id, ghost_id)
                eligible(db, row, state)
                channels = b.get_channels(client, state["organization_id"])
                if not any(c["id"] == state["channel_id"] and c["service"] == "twitter"
                           and not c["isDisconnected"] and not c["isLocked"] for c in channels):
                    raise b.BufferError("x_channel_unavailable")
                payload = latest(db, client, row, state["channel_id"])
                b.validate_image(client, payload["assets"][0]["image"]["url"])
                if latest(db, client, row, state["channel_id"]) != payload:
                    raise b.BufferError("ghost_changed_before_create")
                row = mapping(db, story_id, ghost_id)
                row["text"] = payload["text"]
                eligible(db, row, state)
                barrier = {"authorization": AUTHORIZATION, "job_id": row["job_id"], "story_id": story_id,
                           "ghost_post_id": ghost_id, "organization_id": state["organization_id"],
                           "channel_id": state["channel_id"], "payload": payload}
                barrier["request_id"] = str(uuid5(NAMESPACE_URL, json.dumps(
                    {key: value for key, value in barrier.items() if key != "payload"}, sort_keys=True)))
                if not submit:
                    return {**barrier, "status": "preview"}
                append(db, row["job_id"], BARRIER, barrier)
                try:
                    result = b.graphql(client, b.CREATE_POST, {"input": payload}).get("createPost")
                    post = result.get("post") if isinstance(result, dict) else None
                    # Save a usable ID immediately, even if status/link are malformed.
                    if (isinstance(result, dict) and result.get("__typename") == "PostActionSuccess"
                            and isinstance(post, dict) and b.valid_id(post.get("id"))):
                        saved = {"request_id": barrier["request_id"], "buffer_post_id": post["id"], "status": "held"}
                        append(db, row["job_id"], RESULT, saved)
                        valid = b.validated_result(post)
                        append(db, row["job_id"], RESULT, {**saved, "status": valid["status"],
                                                          "externalLink": valid.get("externalLink")})
                        return {**barrier, "buffer_post_id": valid["id"], "status": valid["status"],
                                "externalLink": valid.get("externalLink")}
                    raise b.BufferError("create_outcome_unknown")
                except ServiceError as exc:
                    outcome = {"request_id": barrier["request_id"], "status": "held",
                               "reason": str(exc) if isinstance(exc, b.BufferError) else "create_outcome_unknown"}
                    append(db, row["job_id"], RESULT, outcome)
                    return {**barrier, **outcome}
        finally:
            db.execute("SELECT pg_advisory_unlock(710307)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--story-id", type=int, required=True)
    parser.add_argument("--ghost-id", required=True)
    parser.add_argument("--submit", action="store_true")
    args = parser.parse_args()
    try:
        result = run(args.story_id, args.ghost_id, args.submit)
    except (ServiceError, psycopg.Error, httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError) as exc:
        # Never expose provider bodies, connection strings or credentials.
        print(json.dumps({"status": "held", "reason": str(exc) if isinstance(exc, b.BufferError)
                          else "live_check_unavailable"}))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] not in ("held", "error") else 1


if __name__ == "__main__":
    raise SystemExit(main())
