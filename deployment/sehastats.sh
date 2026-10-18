#!/bin/sh
set -eu

if [ "$(hostname -s | tr '[:upper:]' '[:lower:]')" = "fayaalink" ]; then
    docker exec -i epinews-backend-1 python -
else
    ssh fayaalink 'docker exec -i epinews-backend-1 python -'
fi <<'PY'
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import json

from newsletter.db import connect

sql = """
WITH bounds AS (SELECT clock_timestamp() AS asof),
cohort AS (
    SELECT j.*, s.enabled, s.present, s.article_mode
    FROM newsletter_jobs j
    JOIN newsletter_sources s ON s.id = j.source_id
    CROSS JOIN bounds b
    WHERE j.article_captured_at >= b.asof - interval '6 hours'
      AND j.article_captured_at <= b.asof
      AND j.article_url IS NOT NULL
      AND s.enabled AND s.present AND s.article_mode
),
cohort_rows AS (
    SELECT c.id, c.status, c.attempts, c.error, c.relevance_version,
           EXISTS (SELECT 1 FROM newsletter_events e
                   WHERE e.job_id = c.id AND e.event = 'relevance_skipped') AS non_health,
           coalesce((SELECT json_agg(json_build_object(
               'status', a.status, 'attempts', a.attempts,
               'verdict', a.fidelity_verdict, 'confidence', a.fidelity_confidence
           ) ORDER BY a.id)
           FROM newsletter_stories s
           JOIN newsletter_assessments a ON a.story_id = s.id
           WHERE s.job_id = c.id AND a.attempts > 0), '[]'::json) AS assessments
    FROM cohort c
)
SELECT (SELECT asof FROM bounds) AS asof,
       coalesce(json_agg(to_jsonb(cohort_rows) ORDER BY id), '[]'::json) AS jobs
FROM cohort_rows
"""

with connect() as db, db.transaction():
    db.execute("SET TRANSACTION READ ONLY")
    result = db.execute(sql).fetchone()

asof = result["asof"]
start = asof.timestamp() - 6 * 60 * 60
riyadh = ZoneInfo("Asia/Riyadh")
window_start = datetime.fromtimestamp(start, timezone.utc).astimezone(riyadh)
window_end = asof.astimezone(riyadh)
jobs = result["jobs"]
if isinstance(jobs, str):
    jobs = json.loads(jobs)

screened = [j for j in jobs if j["relevance_version"] == "positive-health-v1"
            or j["non_health"]
            or j["error"] in ("Health classifier unavailable; retry scheduled",
                              "Health classifier inconclusive; retry scheduled")]
passed = sum(j["relevance_version"] == "positive-health-v1" for j in screened)
non_health = sum(j["non_health"] for j in screened)
unavailable = sum(j["error"] == "Health classifier unavailable; retry scheduled" for j in screened)
inconclusive = sum(j["error"] == "Health classifier inconclusive; retry scheduled" for j in screened)
assessments = [a for j in jobs for a in j["assessments"]]
attempted = [a for a in assessments if a["attempts"] > 0]
completed = [a for a in attempted if a["status"] == "complete"]
undraftable = sum(a["verdict"] == "non_draftable" and (a["confidence"] or 0) >= 0.70
                  for a in completed)
draftable = sum(a["verdict"] == "draftable" and (a["confidence"] or 0) >= 0.70
                for a in completed)
missing_date = sum(j["status"] == "retired" and
                   j["error"] == "Source freshness held: missing article publication date"
                   for j in jobs)

print("Seha stats — past 6 hours")
print(f"Window: {window_start:%-d %b %Y %H:%M}–{window_end:%-d %b %Y %H:%M} Riyadh time")
print(f"- Eligible ChangeDetection articles captured: {len(jobs)}")
print(f"- Reached health screening: {len(screened)}")
if passed or unavailable or inconclusive or non_health:
    details = []
    if passed:
        details.append(f"{passed} passed")
    if unavailable:
        retired = sum(j["error"] == "Health classifier unavailable; retry scheduled"
                      and j["status"] == "retired" for j in screened)
        details.append(f"{unavailable} classifier check{' was' if unavailable == 1 else 's were'} unavailable and retried" +
                       (f" until the job{' retired' if retired == 1 else 's retired'}" if retired else ""))
    if inconclusive:
        details.append(f"{inconclusive} classifier check(s) inconclusive")
    if non_health:
        details.append(f"{non_health} confidently non-health")
    print("- " + "; ".join(details) + ".")
print(f"- Reached Jev: {len(attempted)}; {len(completed)} assessment{' was' if len(completed) == 1 else 's were'} completed.")
print(f"- Marked undraftable: {undraftable}.", end=" ")
if completed and undraftable == 0 and draftable == len(completed):
    print("The completed assessment" + ("s were" if len(completed) > 1 else " was") + " draftable.")
elif completed:
    print(f"{draftable} completed assessment(s) were draftable.")
else:
    print("No completed assessment in this window.")
if missing_date:
    noun = "article" if missing_date == 1 else "articles"
    print(f"The remaining captured {noun} retired because the publication date was missing, before health screening.")
print("These counts come from a read-only query of Fayaalink’s production database.")
PY
