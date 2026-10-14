"""Historical fidelity calibration; refuses new rubrics without fresh approved labels."""
import hashlib
import json
import os
from datetime import datetime, timedelta

from newsletter import assessment as a
from newsletter.db import connect


# Approved fidelity labels; no editor scores, update labels or ordering supplied.
SAMPLES = {
    3: (3, "ART preliminary research", "supported"),
    193: (237, "Carbon-A computational validation", "supported"),
    11: (13, "Ebola vendor account, not official surveillance", "supported"),
    14: (40, "Cardiac-care attribution / unrelated telecom capture", "insufficient_evidence"),
}
GAPS = ["official outbreak updates", "strong clinical research",
        "overstated brief with adequate evidence", "verified repeated coverage",
        "material correction / meaningful-development pairs",
        "editor-labelled scores and ordering"]


def saved_inputs():
    # JSON preserves saved dates and permits absent legacy revision/review columns.
    with connect() as db, db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        rows = db.execute("""SELECT to_jsonb(s) AS story, to_jsonb(j) AS job
            FROM newsletter_stories s JOIN newsletter_jobs j ON j.id=s.job_id
            WHERE s.id=ANY(%s)""", (list(SAMPLES),)).fetchall()
    stories = {row["story"]["id"]: row for row in rows}
    if set(stories) != set(SAMPLES):
        raise ValueError("Saved calibration samples unavailable")
    frozen = {}
    for story_id, (job_id, _, _) in SAMPLES.items():
        story, job = stories[story_id]["story"], stories[story_id]["job"]
        if story["job_id"] != job_id or job["id"] != job_id:
            raise ValueError("Saved calibration sample identity changed")
        source = {"text": job["raw_content"], "title": job["source_title"],
                  "url": job["source_url"], "captured_at": job["captured_at"],
                  "published_at": job.get("source_published_at")}
        brief = {"id": story_id, "revision": story.get("revision"),
                 "headline": story["headline"], "body": story["body"],
                 "column_id": story["column_id"], "created_at": story["created_at"],
                 "editorial_state": story.get("review_status", "unknown")}
        if (not source["text"].strip() or a._bytes(source) > a.SOURCE_BYTES
                or a._bytes(brief) > a.BRIEF_BYTES):
            raise ValueError("Saved calibration input missing or exceeds adapter budget")
        cutoff = datetime.fromisoformat(story["created_at"])
        # Freeze at the saved brief's date. No verified coverage series is available.
        context = {"cutoff": cutoff.isoformat(),
                   "window_start": (cutoff - timedelta(days=14)).isoformat(),
                   "stories": [], "omitted": 0, "coverage_status": "unknown"}
        frozen[story_id] = {"source": source, "brief": brief, "context": context}
    return frozen


def run():
    if a.RUBRIC_VERSION != "health-v3":
        print("BLOCKED: historical fidelity labels do not establish draftability; approve fresh significance/newsworthiness samples before live calibration", flush=True)
        return 1
    print(json.dumps({"scope": "partial live calibration; no database writes",
                      "expected_label_status": "editor-approved",
                      "expected_updates": "unknown", "expected_order": "unknown",
                      "coverage_status": "unknown", "missing_coverage": GAPS}), flush=True)
    model = a.configured_model()
    if model != a.DEFAULT_MODEL or not os.getenv("TYPESAFE_API_KEY", "").strip():
        print("FAIL: configure the pinned Jev model and TypeSafe credential", flush=True)
        return 1
    try:
        frozen = saved_inputs()
    except Exception:
        print("FAIL: saved sample preflight unavailable; no provider calls made", flush=True)
        return 1
    failed = False
    for story_id, state in frozen.items():
        _, name, expected = SAMPLES[story_id]
        report = {"story_id": story_id, "sample": name, "expected_fidelity": expected,
                  "expected_scores": None, "expected_updates": "unknown",
                  "input_sha256": hashlib.sha256(json.dumps(
                      state, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()}
        try:
            result = a.assess({"model": model, "rubric_version": a.RUBRIC_VERSION}, state)
            match = result["fidelity"]["choice"] == expected
            report.update(actual=result, fidelity_match=match,
                          updates_interpretation="uncalibrated: coverage unknown")
            failed |= not match
        except Exception:
            # Never print provider/DB exception text, saved content or credentials.
            report.update(actual=None, fidelity_match=False,
                          error="Live assessment unavailable or invalid; rerun explicitly")
            failed = True
        print(json.dumps(report, ensure_ascii=False, allow_nan=False), flush=True)
    print("FAIL: live failure or fidelity mismatch" if failed else
          "PASS: four live fidelity labels match; broader calibration remains incomplete", flush=True)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(run())
