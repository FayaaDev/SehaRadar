#!/bin/sh
set -eu

if [ "$(hostname -s | tr '[:upper:]' '[:lower:]')" = "fayaalink" ]; then
    docker exec -i epinews-backend-1 python -
else
    ssh fayaalink 'docker exec -i epinews-backend-1 python -'
fi <<'PY'
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from newsletter.db import connect

sql = """
WITH bounds AS (SELECT clock_timestamp() AS asof),
articles AS (
    SELECT j.*
    FROM newsletter_jobs j
    JOIN newsletter_sources s ON s.id = j.source_id
    WHERE j.article_url IS NOT NULL
      AND s.enabled AND s.present AND s.article_mode
),
discovered AS (
    SELECT j.* FROM articles j CROSS JOIN bounds b
    WHERE j.discovered_at BETWEEN b.asof - interval '6 hours' AND b.asof
),
acquisition_failures AS (
    SELECT e.* FROM newsletter_events e JOIN articles j ON j.id=e.job_id CROSS JOIN bounds b
    WHERE e.created_at BETWEEN b.asof - interval '6 hours' AND b.asof
      AND (e.event IN ('acquisition_failed','acquisition_retired')
           OR (e.event IN ('generation_failed','generation_retired')
               AND (e.detail='source_preparation' OR e.attempt=0)
               AND (j.article_captured_at IS NULL OR e.created_at<j.article_captured_at)))
),
assessments AS (
    SELECT a.* FROM newsletter_source_assessments a JOIN articles j ON j.id=a.job_id
    WHERE a.policy='source-editorial-v1'
),
attempt_starts AS (
    SELECT h.assessment_id,h.attempt,h.claimed_at
    FROM newsletter_source_assessment_attempts h JOIN assessments a ON a.id=h.assessment_id
    UNION
    SELECT id,attempts,claimed_at FROM assessments WHERE attempts>0 AND claimed_at IS NOT NULL
),
started AS (
    SELECT h.* FROM attempt_starts h CROSS JOIN bounds b
    WHERE h.claimed_at BETWEEN b.asof - interval '6 hours' AND b.asof
),
settled AS (
    SELECT h.* FROM newsletter_source_assessment_attempts h
    JOIN assessments a ON a.id=h.assessment_id CROSS JOIN bounds b
    WHERE h.completed_at BETWEEN b.asof - interval '6 hours' AND b.asof
)
SELECT b.asof,
    (SELECT count(*) FROM discovered) AS discovered,
    (SELECT count(*) FROM discovered WHERE article_captured_at IS NULL) AS uncaptured,
    (SELECT count(*) FROM discovered WHERE article_captured_at IS NULL AND status='failed') AS failed,
    (SELECT count(*) FROM discovered WHERE article_captured_at IS NULL AND status='retired') AS retired,
    (SELECT count(*) FROM articles WHERE article_captured_at BETWEEN b.asof - interval '6 hours' AND b.asof) AS captured,
    (SELECT count(*) FROM acquisition_failures) AS acquisition_failures,
    (SELECT count(DISTINCT job_id) FROM acquisition_failures) AS acquisition_jobs,
    (SELECT count(*) FROM acquisition_failures WHERE event IN ('acquisition_retired','generation_retired')) AS acquisition_retirements,
    (SELECT count(*) FROM assessments WHERE created_at BETWEEN b.asof - interval '6 hours' AND b.asof) AS requests,
    (SELECT count(*) FROM started) AS started,
    (SELECT count(DISTINCT assessment_id) FROM started) AS started_requests,
    (SELECT count(*) FROM settled) AS settled,
    (SELECT count(*) FROM settled WHERE outcome='eligible') AS eligible,
    (SELECT count(*) FROM settled WHERE outcome='excluded') AS excluded,
    (SELECT count(*) FROM settled WHERE outcome='withheld') AS withheld,
    (SELECT count(*) FROM settled WHERE outcome='inconclusive') AS inconclusive,
    (SELECT count(*) FROM settled WHERE outcome='failed') AS jev_failed
FROM bounds b
"""

with connect() as db, db.transaction():
    db.execute("SET TRANSACTION READ ONLY")
    result = db.execute(sql).fetchone()

asof = result["asof"]
start = asof.timestamp() - 6 * 60 * 60
riyadh = ZoneInfo("Asia/Riyadh")
window_start = datetime.fromtimestamp(start, timezone.utc).astimezone(riyadh)
window_end = asof.astimezone(riyadh)

print("Seha stats — past 6 hours")
print(f"Window: {window_start:%-d %b %Y %H:%M}–{window_end:%-d %b %Y %H:%M} Riyadh time")
print("Scope: currently enabled, present, article-mode ChangeDetection sources.")
print(f"- Discovered article jobs: {result['discovered']} (by discovered_at).")
print(f"- Discovered cohort currently uncaptured: {result['uncaptured']}; failed: {result['failed']}; retired: {result['retired']}.")
print(f"- Acquisition failure events: {result['acquisition_failures']} across {result['acquisition_jobs']} jobs; {result['acquisition_retirements']} retirement events (by event created_at).")
print(f"- Eligible ChangeDetection articles captured: {result['captured']} (by article_captured_at).")
print(f"- Jev source-editorial-v1 requests created: {result['requests']} (by assessment created_at).")
print(f"- Jev attempts started: {result['started']} across {result['started_requests']} requests (by claimed_at).")
print(f"- Jev attempts settled: {result['settled']}; eligible: {result['eligible']}; excluded: {result['excluded']}; withheld: {result['withheld']}; inconclusive: {result['inconclusive']}; failed: {result['jev_failed']} (by attempt completed_at).")
print("Activity counts use independent windows, including older jobs; cohort statuses are current, not failure times.")
print("These counts come from a read-only query of Fayaalink’s production database.")
PY
