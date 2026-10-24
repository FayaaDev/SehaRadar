"""Run only against a fresh disposable PostgreSQL database; see sehastats.md."""

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from uuid import uuid4

from newsletter.db import connect, initialize


ROOT = Path(__file__).resolve().parents[2]
PAYLOAD = (ROOT / "deployment/sehastats.sh").read_text().split("fi <<'PY'\n", 1)[1].rsplit("\nPY", 1)[0]
PAYLOAD = PAYLOAD.replace("clock_timestamp() AS asof", "'2026-10-24 12:00:00+00'::timestamptz AS asof")
assert 'SET TRANSACTION READ ONLY' in PAYLOAD
PAYLOAD = PAYLOAD.replace('result = db.execute(sql).fetchone()',
    'assert db.execute("SHOW transaction_read_only").fetchone()["transaction_read_only"] == "on"\n'
    '    result = db.execute(sql).fetchone()')


def report():
    output = StringIO()
    with redirect_stdout(output):
        exec(compile(PAYLOAD, "sehastats.sh", "exec"), {})
    return output.getvalue()


initialize()
assert "Eligible ChangeDetection articles captured: 0" in report()
with connect() as db:
    source = uuid4()
    db.execute("INSERT INTO newsletter_sources(id,title,url,article_mode) VALUES (%s,'fixture','https://example.test',true)", (source,))

    def job(discovered, captured=None, status="pending", enabled_source=source):
        return db.execute("""INSERT INTO newsletter_jobs(source_id,snapshot_id,source_title,source_url,
            raw_content,article_url,discovered_at,article_captured_at,captured_at,status)
            VALUES (%s,%s,'fixture','https://example.test','',%s,%s,%s,%s,%s) RETURNING id""",
            (enabled_source, str(uuid4()), 'https://example.test/' + str(uuid4()), discovered, captured, captured, status)).fetchone()["id"]

    # Retired without capture: the production symptom. Retrying and later recovered failures too.
    retired = job("2026-10-24 11:00Z", status="retired")
    retry = job("2026-10-24 05:00Z", status="failed")
    captured = job("2026-10-24 05:00Z", "2026-10-24 11:00Z")
    old = job("2026-10-24 04:00Z", "2026-10-24 05:00Z")
    job("2026-10-24 13:00Z", "2026-10-24 13:00Z")
    job("2026-10-24 06:00Z", "2026-10-24 06:00Z")  # Inclusive lower bound.
    for identity, event, detail, stamp in (
        (retired, "generation_failed", "source_preparation", "11:00"),
        (retired, "generation_retired", "source_preparation", "11:01"),
        (retry, "acquisition_failed", "network", "10:00"),
        (captured, "generation_failed", "source_preparation", "10:00"),
        (captured, "generation_failed", "source_preparation", "11:30"),  # Post-capture freshness, not acquisition.
        (old, "generation_failed", "source_preparation", "04:30"),
        (retry, "acquisition_failed", "network", "13:00"),
    ):
        db.execute("INSERT INTO newsletter_events(job_id,event,detail,created_at) VALUES (%s,%s,%s,%s)",
                   (identity, event, detail, "2026-10-24 " + stamp + "Z"))

    def assessment(identity, created, claimed, outcome):
        row = db.execute("""INSERT INTO newsletter_source_assessments(job_id,request_id,automatic,
            policy,model,source,preferences,preference_version,preference_input_version,capture_hash,input_hash,
            created_at,claimed_at,attempts) VALUES (%s,%s,true,'source-editorial-v1','jev-1.13.0',
            '{}','{}','fixture','fixture',%s,%s,%s,%s,1) RETURNING id""",
            (identity, uuid4(), 'a' * 64, 'b' * 64, created, claimed)).fetchone()["id"]
        db.execute("""INSERT INTO newsletter_source_assessment_attempts
            (assessment_id,attempt,claimed_at,completed_at,outcome,diagnostics)
            VALUES (%s,1,%s,%s,%s,'{}')""", (row, claimed, claimed, outcome))
        return row

    # An uncaptured retired job must be visible even when Jev activity is zero.
    text = report()
    assert "Acquisition failure events: 4 across 3 jobs; 1 retirement events" in text
    assert "Jev attempts started: 0 across 0 requests" in text
    assessment(captured, "2026-10-24 11:00Z", "2026-10-24 11:01Z", "eligible")
    # Old captures/requests with new activity must count; no stories exist at all.
    a = assessment(old, "2026-10-24 05:00Z", "2026-10-24 11:02Z", "failed")
    db.execute("UPDATE newsletter_source_assessments SET attempts=2,claimed_at='2026-10-24 11:03Z' WHERE id=%s", (a,))
    db.execute("""INSERT INTO newsletter_source_assessment_attempts VALUES
        (%s,2,'2026-10-24 11:03Z','2026-10-24 11:04Z','excluded',NULL,NULL,'{}')""", (a,))
    for outcome in ("withheld", "inconclusive"):
        assessment(old, "2026-10-24 11:00Z", "2026-10-24 11:05Z", outcome)
    assessment(old, "2026-10-24 04:00Z", "2026-10-24 05:00Z", "eligible")
    assessment(old, "2026-10-24 13:00Z", "2026-10-24 13:00Z", "eligible")
    # Started before the window, settled within it: completion counts, start does not.
    a = assessment(old, "2026-10-24 04:00Z", "2026-10-24 05:30Z", "eligible")
    # Attempt receipts are append-only; use a second attempt to represent the crossing.
    db.execute("""INSERT INTO newsletter_source_assessment_attempts VALUES
        (%s,2,'2026-10-24 05:59Z','2026-10-24 06:01Z','eligible',NULL,NULL,'{}')""", (a,))
    # A new pending request has not reached Jev.
    db.execute("""INSERT INTO newsletter_source_assessments(job_id,request_id,automatic,policy,model,
        source,preferences,preference_version,preference_input_version,capture_hash,input_hash,created_at)
        VALUES (%s,%s,true,'source-editorial-v1','jev-1.13.0','{}','{}','fixture','fixture',%s,%s,'2026-10-24 11:00Z')""",
        (old, uuid4(), 'c' * 64, 'd' * 64))
    # A live claim has no settled attempt receipt yet.
    db.execute("""INSERT INTO newsletter_source_assessments(job_id,request_id,automatic,policy,model,
        source,preferences,preference_version,preference_input_version,capture_hash,input_hash,created_at,
        status,attempts,claimed_at) VALUES (%s,%s,true,'source-editorial-v1','jev-1.13.0',
        '{}','{}','fixture','fixture',%s,%s,'2026-10-24 11:00Z','processing',1,'2026-10-24 11:01Z')""",
        (old, uuid4(), 'e' * 64, 'f' * 64))
    disabled = uuid4()
    db.execute("INSERT INTO newsletter_sources(id,title,url,article_mode,enabled) VALUES (%s,'disabled','https://example.test',true,false)", (disabled,))
    job("2026-10-24 11:00Z", "2026-10-24 11:00Z", enabled_source=disabled)
    before = db.execute("SELECT count(*) AS n FROM newsletter_events").fetchone()["n"]

text = report()
for expected in (
    "Discovered article jobs: 2 (by discovered_at)",
    "Acquisition failure events: 4 across 3 jobs; 1 retirement events",
    "Discovered cohort currently uncaptured: 1; failed: 0; retired: 1",
    "Eligible ChangeDetection articles captured: 2",
    "Jev source-editorial-v1 requests created: 5",
    "Jev attempts started: 6 across 5 requests",
    "Jev attempts settled: 6; eligible: 2; excluded: 1; withheld: 1; inconclusive: 1; failed: 1",
):
    assert expected in text, (expected, text)
assert "classifier" not in text and "draftable" not in text
assert len(text) < 3500
with connect() as db:
    assert db.execute("SELECT count(*) AS n FROM newsletter_events").fetchone()["n"] == before
print(text)
print("PASS: empty report, uncaptured retirement, retry/recovery, independent Jev windows, boundaries, scope, read-only report")
