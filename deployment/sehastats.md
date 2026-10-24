# Six-hour production statistics

Run `sh deployment/sehastats.sh` from the repository. It uses the existing
Fayaalink backend locally on that host, or SSH from the Mac. The database
transaction is explicitly read-only; no schema initialization runs in the report.

All sections share one database timestamp and the inclusive interval
`[asof - 6 hours, asof]`, displayed in Riyadh time. The scope is article jobs
belonging to **currently enabled, present, article-mode ChangeDetection sources**.
Telegram fast-track jobs, baselined URLs without jobs, and disabled/absent sources
are outside this scope.

| Section | Meaning / timestamp |
| --- | --- |
| Discovery | Newly discovered job identities, by `discovered_at`; not discovery runs or every link seen. |
| Uncaptured discovered cohort | Current state of those discovered jobs, including failed and retired jobs with no article capture. These are not failure-time counts. |
| Acquisition failures | Events in the window by `newsletter_events.created_at`, with distinct affected jobs and retirement events. Includes explicit acquisition failures/retirements and automatic `generation_failed`/`generation_retired` preparation failures before article capture (including historical attempt-zero events). Repeated failures count separately; later capture does not erase a prior failure. Post-capture preparation/freshness failures are excluded. |
| Captures | Jobs whose `article_captured_at` is in the window, regardless of discovery time. This preserves the captured-article cohort used for title listing. |
| Jev requests created | `source-editorial-v1` rows in `newsletter_source_assessments`, directly linked by `job_id`, by assessment `created_at`. A pending request is not a provider attempt. |
| Jev attempts started | Distinct `(assessment_id, attempt)` claims by `claimed_at`, using attempt receipts plus the latest claim (including in-flight attempts), without double counting. |
| Jev attempts settled | Append-only `newsletter_source_assessment_attempts` by `completed_at`, split into eligible, excluded, withheld, inconclusive and failed. These are attempt outcomes, not current authorization or unique articles. |

The activity sections include older jobs/requests when their relevant activity
falls within the window. Starts and settlements can therefore differ, and repeated
requests/attempts can exceed article counts. Legacy classifier and story-linked
draftability assessments do not describe this pipeline and are not reported.

## Disposable Docker verification

Use a fresh PostgreSQL container, without shared Compose services or persistent
volumes. The check initializes the real schema and inserts synthetic fixtures;
**its database must be disposable**, not production or retained smoke data.
The application image supplies dependencies; current source is mounted read-only.
From the repository root:

```sh
docker run -d --rm --name epinews-smoke-sehastats-p3zh \
  -e POSTGRES_HOST_AUTH_METHOD=trust postgres:16-alpine
docker exec epinews-smoke-sehastats-p3zh pg_isready
# Wait until pg_isready succeeds, then:
docker run --rm --network container:epinews-smoke-sehastats-p3zh \
  --entrypoint python \
  -e DATABASE_URL=postgresql://postgres@127.0.0.1/postgres \
  -e PYTHONPATH=/workspace/backend \
  -v "$PWD:/workspace:ro" epinews-smoke-backend:local \
  /workspace/tests/newsletter/check_sehastats.py
docker stop epinews-smoke-sehastats-p3zh
```

The check covers an empty report, uncaptured retirement with zero Jev activity,
retry/recovery, old captures with new Jev activity and no story, pending and
in-flight requests, duplicate claim receipts, independent start/settlement times,
window bounds, disabled-source exclusion, and PostgreSQL's actual read-only
transaction setting. The report retains the native `/stats` prefix/footer contract.
