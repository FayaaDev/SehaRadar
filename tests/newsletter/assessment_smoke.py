"""Persistent real-stack advisory assessment checks, with smoke worker held."""
import json
import os
import sys
from pathlib import Path
from threading import Thread
from unittest.mock import patch
from uuid import uuid4

from newsletter import assessment as a, worker
from newsletter.db import connect
from assessment_fixture import FixtureClient, classifier_request
from smoke import FIXTURE, api, request, wait

STATE = Path("/home/epinews/assessment-smoke.json")


def snapshot(ids):
    with connect() as db:
        return db.execute("""SELECT id,story_id,story_revision,model,rubric_version,
            source,brief,context,input_hash FROM newsletter_assessments
            WHERE story_id=ANY(%s) ORDER BY id""", (ids,)).fetchall()


def saved_job(db, source, saved):
    return db.execute("""INSERT INTO newsletter_jobs
        (source_id,snapshot_id,source_title,source_url,captured_at,raw_content,source_published_at)
        VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        (source, str(uuid4()), saved["source_title"], saved["source_url"],
         saved["captured_at"], saved["raw_content"], saved["source_published_at"])).fetchone()["id"]


def verify(state, *, recreated=False):
    assert snapshot(state["ids"]) == state["inputs"]
    with connect() as db:
        activation = db.execute("SELECT assessment_activated_at FROM newsletter_state WHERE id=1").fetchone()
        assert str(activation["assessment_activated_at"]) == state["activation"]
        assert db.execute("SELECT count(*) AS n FROM newsletter_jobs WHERE embedding IS NOT NULL").fetchone()["n"] == 0
        assert db.execute("SELECT count(*) AS n FROM newsletter_publications WHERE story_id=ANY(%s)",
                          (state["ids"],)).fetchone()["n"] == 0
        jobs = db.execute("SELECT id,status,attempts,raw_content FROM newsletter_jobs WHERE id=ANY(%s) ORDER BY id",
                          (state["jobs"],)).fetchall()
        assert jobs == state["job_snapshot"]
    stories = {s["id"]: s for s in api("stories?order=recommended")}
    for story_id in state["ids"]:
        assert stories[story_id]["review_status"] == "pending"
    current = stories[state["ids"][0]]["assessment"]
    assert current["eligible"] and current["status"] == "complete"
    assert all(not stories[story_id]["assessment"]["eligible"] for story_id in state["ids"][1:])
    health = request(FIXTURE + "/health")
    assert health["embedding_requests"] == 0
    if recreated:
        assert health["assessment_requests"] > state["assessment_requests"], "Worker must retry Jev during Ghost outage/recreation smoke"
    stage = "after service recreation" if recreated else "before recreation"
    print(f"PASS: frozen assessment inputs/jobs {stage}; stale exclusion, pending review, no publication intent, zero embeddings", flush=True)


def run():
    assert os.environ["APP_TOKEN"] == "smoke-token"
    if STATE.exists():
        verify(json.loads(STATE.read_text()))
        print("PASS: resumed completed assessment smoke checkpoint; no duplicate jobs or assessment inputs", flush=True)
        return
    request(FIXTURE + "/assessment/control", "POST", {"mode": "fail"})
    # Reuse real saved article evidence; no new source fetch or fabricated model result.
    jobs = []
    with connect() as db:
        saved = db.execute("SELECT * FROM newsletter_jobs WHERE status='complete' ORDER BY id LIMIT 1").fetchone()
        source = uuid4()
        db.execute("INSERT INTO newsletter_sources(id,title,url) VALUES (%s,'Assessment fixture',%s)",
                   (source, saved["source_url"]))
        for _ in range(2):
            jobs.append(saved_job(db, source, saved))
    with patch.dict(os.environ, {"EPINEWS_REQUIRE_APPROVAL": "true"}), \
            patch("newsletter.screening.bounded_json", classifier_request), \
            patch("typesafe_sdk.TypeSafeClient", FixtureClient):
        ids = []
        for job in jobs:
            assert worker.process_one()
            with connect() as db:
                ids.append(db.execute("SELECT id FROM newsletter_stories WHERE job_id=%s", (job,)).fetchone()["id"])
                a.freeze_assessment(db, ids[-1])
        assert a.process_assessment()
        first = next(s for s in api("stories") if s["id"] == ids[0])
        assert first["assessment"]["status"] == "unavailable"
        assert first["assessment"]["error"] == "TypeSafe assessment unavailable; retry scheduled"
        api(f"stories/{ids[0]}/assessment/retry", "POST")
        request(FIXTURE + "/assessment/control", "POST", {"mode": "malformed"})
        # The second queued story is older than the explicitly retried first.
        assert a.process_assessment()
        assert a.process_assessment()
        assert all(not s["assessment"]["eligible"] for s in api("stories") if s["id"] in ids)
        request(FIXTURE + "/assessment/control", "POST", {"mode": "supported"})
        api(f"stories/{ids[0]}/assessment/retry", "POST")
        assert a.process_assessment()
        api(f"stories/{ids[1]}/assessment/retry", "POST")
        count = request(FIXTURE + "/health")["assessment_requests"]
        request(FIXTURE + "/assessment/control", "POST", {"mode": "supported", "delay": 10})
        thread = Thread(target=a.process_assessment)
        thread.start()
        try:
            wait("assessment SDK request in flight", lambda:
                 request(FIXTURE + "/health")["assessment_requests"] > count)
            story = next(s for s in api("stories") if s["id"] == ids[1])
            api(f"stories/{ids[1]}", "PATCH", {"headline": story["headline"],
                "column_id": story["column_id"], "body": "SYNTHETIC editorial correction"}, expected=410)
            # Saved pre-retirement revision fixture exercises stale assessment fencing.
            with connect() as db:
                db.execute("UPDATE newsletter_stories SET body='SYNTHETIC historical correction',revision=revision+1 WHERE id=%s",
                           (ids[1],))
                a.freeze_assessment(db, ids[1])
            assert thread.is_alive()
            with connect() as db:
                jobs.append(saved_job(db, source, saved))
            assert worker.process_one()
            assert thread.is_alive(), "Generation must complete while the assessment SDK request is blocked"
            with connect() as db:
                ids.append(db.execute("SELECT id FROM newsletter_stories WHERE job_id=%s", (jobs[-1],)).fetchone()["id"])
                a.freeze_assessment(db, ids[-1])
        finally:
            thread.join(timeout=15)
        assert not thread.is_alive()
        with connect() as db:
            old = db.execute("SELECT * FROM newsletter_assessments WHERE story_id=%s AND story_revision=1", (ids[1],)).fetchone()
            assert old["status"] == "complete" and not old["eligible"]
        request(FIXTURE + "/assessment/control", "POST", {"mode": "fail"})
        assert a.process_assessment()
        assert a.process_assessment()
    with connect() as db:
        job_snapshot = db.execute("SELECT id,status,attempts,raw_content FROM newsletter_jobs WHERE id=ANY(%s) ORDER BY id", (jobs,)).fetchall()
        activation = str(db.execute("SELECT assessment_activated_at FROM newsletter_state WHERE id=1").fetchone()["assessment_activated_at"])
    state = {"ids": ids, "jobs": jobs, "inputs": snapshot(ids), "job_snapshot": job_snapshot,
             "activation": activation, "assessment_requests": request(FIXTURE + "/health")["assessment_requests"]}
    STATE.write_text(json.dumps(state))
    verify(state)
    print("PASS: actual generation with Jev down; SDK malformed/error recovery; API retry/retired edit in flight; historical stale-revision fencing; Jev remains down during Ghost smoke", flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "run":
        run()
    else:
        verify(json.loads(STATE.read_text()), recreated=True)
