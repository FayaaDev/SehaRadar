# Operations Monitoring Dashboard — Proposal

## Status and scope

**Proposal only.** This document records the agreed product direction. It does not authorize implementation, schema migrations, deployment, production calls, worker changes, or publication actions. `Planv1.md` remains the source of truth for implementation planning.

The first release is a **read-only operations dashboard**, used by the owner alone, with one access level and an English-only interface. It records failures across the application and sends selective, immediate Telegram alerts.

Retries, source controls, reassessment requests, decision overrides, and article mutations are outside the first release. Ghost remains the editorial CMS.

## Daily questions

The dashboard must answer:

1. **What was captured overnight?** Show captures, source/article titles, capture times, source publication dates, and subsequent processing outcomes.
2. **Which articles need my attention?** Show failed or exhausted processing, assessment holds, uncertain writes, stalled work, and confirmed managed drafts awaiting editorial review, with a clear reason and the appropriate source/Ghost link.
3. **Which sources are broken?** Show discovery, fetching, rendering, and extraction failures, their duration, affected articles, and last successful operation.
4. Is processing progressing normally, and which components are unavailable or stalled?
5. What failed, what is retrying, what recovered, and what remains unresolved?

Proposed default: use `EPINEWS_TIMEZONE` (currently Asia/Riyadh), display the timezone and exact selected interval, and provide Today, Last 24 hours, Overnight, and custom-range filters. The Overnight boundary needs confirmation before implementation; it must not silently mean a rolling 24 hours.

## Agreed product decisions

| Decision | Requirement |
| --- | --- |
| Initial scope | Monitoring first; no operational action buttons |
| Users | Owner only; one access level |
| Language | English, including explanations and alerts; original article/source text keeps its original language |
| Error history | Record every failure, including transient and subsequently recovered failures |
| Notifications | Dashboard plus immediate Telegram alerts for selected actionable incidents |
| Presentation | Plain-language explanation first, expandable technical details |
| Retention | 30 days of detailed monitoring history |
| Jev preference direction | Embedding-based retrieval replaces saved feedback examples/editorial memory |
| Duplicate detection | Embeddings for duplicate detection are abandoned |

## Coverage

Monitoring must cover operations before a job exists, article processing, independent scheduled tasks, and the dashboard itself.

| Component | Required visibility |
| --- | --- |
| Sources / ChangeDetection | Enabled/paused state, discovery cadence, last attempted/successful check, watch/API errors, newly discovered articles, fetch/render failures |
| Capture and extraction | Saved capture identity, extraction outcome, empty/malformed content, source-date availability and provenance, source-image outcome |
| Health classifier | Every pass, reject, inconclusive result and failed attempt; confidence, model/policy version, reason, duration |
| Arabic generation | Attempts, model/prompt version where available, duration, timeouts, provider/validation failures, retries and retirement |
| Jev significance | Frozen input reference, assessment/model/rubric identity, result, confidence, provider/validation failures and reassessment history |
| Jev preference retrieval | Embedding and retrieval status, retrieved evidence provenance, retrieval version, latency and failures, followed by the independent preference assessment outcome |
| Ghost delivery and actions | Intended delivery versus last verified Ghost state, draft delivery, reconciliation, publish/delete action outcomes, retries and uncertain writes |
| Images | Source capture/rejection, deferred AI attempt, generation/upload outcome, missing image and uncertain image writes; completion must not imply success |
| Weekly newsletter | Scheduled run, last successful creation/refresh, issue/week/revision, included article references, failed reads/writes and uncertain updates |
| Telegram | Bot/polling and announcement-task progress, incoming source processing, announcement/alert delivery, definite failures and uncertain sends |
| Backend / worker / infrastructure | Request errors, database connectivity, loop heartbeats/progress, service availability, restarts and monitoring collection failures |
| Dashboard frontend | Unhandled exceptions, failed monitoring requests, rendering failures, stale/unavailable data and failure to report an error |

Expected non-execution must be explicit: disabled, intentionally paused, not due, or not applicable must not look like a failure. Fast-track articles must show their actual route and skipped/not-applicable stages rather than fabricated classifier/Jev passes.

### Jev preference transition

The existing saved-example/editorial-memory preference mechanism is obsolete product direction and is planned for removal. Its replacement is **embedding-based retrieval for Jev preference**, not duplicate detection.

- The dashboard must identify which preference mechanism actually produced each assessment; historical records retain their original labels and evidence.
- Planned retrieval stages must be marked not implemented/not active until connected. Do not present planned behavior as current runtime behavior.
- Once implemented, expose embedding model/version, indexed corpus version, index/ingestion freshness, query/input reference, retrieved evidence IDs, retrieval parameters/scores, duration, and errors. Show index-ingestion failures independently of article queries.
- Distinguish an empty retrieval result from a failed retrieval request. Similarity scores are retrieval evidence, not Jev confidence or a new editorial gate.
- Preserve the exact retrieved evidence references used by each assessment, not a fresh search that might return different results later.
- Do not add duplicate-embedding widgets or new instrumentation for the abandoned duplicate-detection direction. Existing historical evidence may remain inspectable.

The retrieval corpus, indexing lifecycle, fallback behavior and rollout belong to a separate implementation plan. This dashboard proposal does not implement or remove either preference mechanism.

## Error and incident semantics

### Distinguish outcomes

- **Expected decision:** non-health rejection, stale-source exclusion, or another valid policy outcome. Inspectable, but not a technical incident.
- **Needs attention:** assessment hold, exhausted work, or another state requiring review; show why and whether automatic progress is expected.
- **Technical failure:** timeout, provider error, invalid response, database failure, failed extraction, or equivalent operational fault.
- **Uncertain operation:** an external write/send may have succeeded. Preserve uncertainty until reconciliation confirms the result.
- **Recovered failure:** a failed operation subsequently succeeded or was explicitly confirmed healthy; the original occurrence remains visible.

Severity, pipeline outcome, incident lifecycle, and retry state are separate fields. A rejected article is not automatically an error; an informational recovery is not a new failure.

### Record every failure

Every failure at an instrumented boundary must produce a searchable occurrence, including handled exceptions, unsuccessful provider responses, validation failures, lease expiry, optional image failures, and failures before job creation. Retries and success must never erase earlier occurrences within retention.

Each occurrence should contain:

- Stable event ID, occurrence time and ingestion time.
- Component, operation/stage, severity, safe error code and plain-language summary.
- Bounded, redacted technical detail, including exception type/status and stack trace where available.
- Correlation/operation ID, attempt identity, and service instance/version where available.
- Nullable source, job, story/revision, assessment, digest/week, Ghost, Telegram or request references as applicable. No mandatory job ID.
- Retryability, attempt number, next retry time, and actual downstream impact.

Record attempts and recovery as new events; derive current state without rewriting failure history. Use stable event identities to avoid duplicate ingestion, while preserving genuinely separate failures.

### Group incidents without losing occurrences

Group repeated occurrences by component, affected scope and error category. Show first/last occurrence, count, severity, impact, alert status and recovery evidence. A shared provider outage should appear as one incident with affected articles, rather than an alert per article.

A retry starting, an error field clearing, or a container restarting is not proof of recovery. Recovery requires a successful corresponding operation or a confirming health check. Inactivity or source pausing must not silently resolve an incident.

## Telegram alert policy

Record every failure; notify selectively. **Immediate** means enqueue the alert as soon as an incident meets the alert policy, without waiting for a daily summary. Proposed healthy-path acceptance target: a Telegram delivery attempt within 60 seconds of qualification. Detection time and transport outages must be shown separately.

Initial proposed policy, with repeat counts/time thresholds finalized before implementation:

| Condition | Alert behavior |
| --- | --- |
| Backend/database unavailable, unexpectedly dead worker loop, or monitoring outage | Immediate once detected |
| Uncertain Ghost write or Telegram send requiring reconciliation | Immediate; include the uncertainty and affected scope |
| Terminal/exhausted article processing or failed weekly issue creation/refresh | Immediate when terminal or operationally overdue |
| Repeated source, provider, retrieval/indexing or image failures | Alert immediately when the agreed repetition/duration threshold is met |
| Expected classifier/Jev rejection, paused source, or isolated transient failure with retry available | Record and display; no immediate alert by default |
| Recovery of an alerted incident | Send one recovery notification with duration and outcome |

Alerts contain an English summary, impact, first/last occurrence, retry/reconciliation status, and a private dashboard link. They must not contain secrets or full source/model payloads.

Deduplicate by incident and alert transition. Repeated occurrences update incident counts; notify again only on agreed escalation, recurrence after recovery, or recovery. Persist alert intent and delivery status across restarts. Handle ambiguous Telegram sends explicitly rather than blindly resending.

Alert delivery failures appear in the dashboard and independent service logs. Do not recursively send an alert about every failed alert. Telegram cannot report its own total outage through the same unavailable transport.

## Dashboard screens

### 1. Daily overview

- Overnight captures with source, title, timestamp and current outcome.
- Articles needing attention, grouped by reason, with oldest first where appropriate.
- Broken/degraded sources and duration since last success.
- Counts for captures, completed generation, delivered drafts, active failures, recovered failures and backlog.
- Component status, last successful processing and last monitoring refresh.

All cards link to filtered records. Distinguish unique articles, attempts, failure occurrences and incidents; never mix their counts. Explain whether each metric counts activity within the selected interval or current backlog at the displayed “as of” time. A capture can occur overnight while its failure occurs later.

### 2. Errors and incidents

- Active and recovered incidents, with expandable individual occurrences.
- Filters for time, component, severity, source, error code, retry state and lifecycle.
- Plain-language “What happened?”, “What is affected?” and “What happens next?”
- Expandable technical details and correlated logs/events.
- Alert qualification, queued/sent/failed/uncertain status, and recovery evidence.

### 3. Sources

- One row per source with authoritative enabled/paused state and effective discovery cadence.
- Last check, last success, last capture, next expected check and current incident.
- Recent discovery/capture counts, failure history and affected articles.
- Separate source-wide discovery health from individual article extraction failures.
- Paused and not-yet-due sources must not be labeled broken solely for lack of recent activity.

### 4. Article / job detail

- Chronological actual route: discovery/capture → classifier → generation → Jev significance/preference → Ghost → associated image/Telegram outcomes.
- All attempts, decisions, failures, retries, holds and recovery events within available history.
- Model/rubric/policy versions, confidence, safe reasons and frozen evidence references.
- Intended publication state and last verified Ghost state, each with a timestamp.
- Links to source and existing Ghost post; no retry, override or mutation controls.

### 5. Services and scheduled tasks

- Backend, database, ChangeDetection, browser, Ghost and Telegram availability.
- Separate progress for synchronization, generation, assessment, publication, fast-track intake, preference retrieval/indexing when active, and weekly processing.
- Heartbeat, last attempted/successful pass, last useful progress, oldest queued work and overdue retries.
- Scheduled task due time and completion, not merely container uptime.
- Explicit unknown/stale state when monitoring cannot verify health.

All screens require loading, empty, partial-data, error and recovery states, keyboard access, and usable desktop/mobile layouts. Use an existing UI library consistent with the implementation design; do not revive the retired admin UI.

## UI stack and design direction

Use a focused React frontend over the existing Python backend. Build with Bun and deploy the static assets within the Docker deployment; the dashboard does not require a backend rewrite.

### Core stack

| Tool | Role |
| --- | --- |
| [React](https://react.dev/) + TypeScript | Interactive interface with typed API data |
| [Vite](https://vite.dev/) | Development server and static production build |
| [Tailwind CSS](https://tailwindcss.com/) | Layout, spacing and shared visual tokens |
| [shadcn/ui](https://ui.shadcn.com/) with [Base UI](https://base-ui.com/) | Styled library components over accessible interaction primitives |
| [TanStack Router](https://tanstack.com/router) | Screen routes, deep links and typed URL search parameters |
| [TanStack Query](https://tanstack.com/query) | API fetching, caching, polling and request states |
| [Recharts](https://recharts.org/) | Operational charts where they clarify activity or reliability |

Select the Base UI variant of shadcn components consistently. Compose library components rather than build custom interaction primitives or a separate component framework. Check copied examples for incompatible primitive dependencies.

Router and Query have distinct responsibilities: keep shareable time ranges and filters in the URL, and include those values in query keys. Check package-version compatibility and lock dependencies during implementation.

### References and optional additions

| Tool / reference | Direction |
| --- | --- |
| [Classifier.dev](https://classifier.dev/) and its [repository](https://github.com/mrmps/classifier-dev) | Visual and implementation reference, not a dashboard starter or required runtime dependency; inspect actual screens before adopting specific patterns |
| [EvilCharts](https://evilcharts.com/) | Optional chart examples; prefer Recharts-based components and inspect their dependencies rather than add Apache ECharts solely for one example |
| [Motion](https://motion.dev/) | Defer until a specific interaction needs more than CSS transitions; respect reduced-motion preferences |
| [Nucleo Icons](https://nucleoapp.com/) | Optional coherent icon set if the selected license covers the project; otherwise use Lucide consistently |

### Visual priorities

- Prioritize readable tables, article timelines and plain-language incident explanations over animated charts.
- Use a restrained shell, compact data tables, clear typography and consistent status badges.
- Label states with text and icons as well as color. Distinguish healthy, stale, partial, unavailable and uncertain states.
- Preserve readable Arabic article/source text within the English interface, including mixed-direction titles and URLs.
- Start with captures by hour and failures by component where useful. Provide exact values and links to underlying records alongside charts.
- Keep focus, expanded detail and scroll position stable during background refreshes. Verify keyboard navigation and mobile table/detail layouts.

### Monitoring-specific frontend behavior

- Start with TanStack Query polling and explicit last-refresh timestamps; show stale or failed requests promptly rather than hide outages behind repeated retries.
- Keep Telegram alert qualification and delivery on the backend, independent of open browser tabs or UI polling frequency.
- Report unhandled frontend errors and failed monitoring requests through bounded telemetry without recursive reporting.
- Add table tooling or virtualization only when actual sorting or data-volume requirements justify it.

## Data and collection design

### Reuse the existing foundation

- `newsletter_jobs` and `newsletter_events`: job lifecycle, attempts, captures and transitions.
- Source/capture records: discovery state, saved inputs and source errors.
- `newsletter_assessments` and `newsletter_assessment_evaluations`: canonical frozen Jev evidence and accepted evaluation history.
- Publication, image, draft-action and announcement records: external identities, outcomes and uncertainty barriers.
- Digest records: weekly issue state and revisions.

Existing mutable error fields and generic logs are not complete failure history. Accepted Jev evaluations do not represent every failed provider attempt. Add missing observations at the originating boundary rather than infer failures from current status strings.

### Minimal additional monitoring records

1. **Operational events:** append-only attempt outcomes, decisions, errors and recoveries, with the correlation fields above. Reference existing evidence instead of duplicating captured text or Jev payloads. Add classifier evidence where the existing history is insufficient.
2. **Incident projection:** grouped occurrences and current/recovered state. Start with a query/read model; persist additional state only where alert deduplication or recovery tracking requires it.
3. **Task health:** last heartbeat/pass/progress, expected cadence and current failure for independent loops and scheduled tasks.
4. **Alert outbox/delivery records:** durable qualification, incident transition, delivery attempt and confirmed/failed/uncertain result.

Use canonical writes and stable identities. Where possible, record pipeline events in the same transaction as the relevant transition. Monitoring collection must not change generation, assessment, publication or retry policy.

### Outages and independent observation

PostgreSQL is the source of truth for persisted monitoring and pipeline state, but cannot be the sole error sink. Emit structured, redacted service logs even when PostgreSQL is unavailable. Define a bounded durable collection/replay path, stable event IDs and visible ingestion gaps before implementation.

Observe availability outside the process being monitored: a crashed worker cannot report its own death. The monitor must detect missing heartbeats, failed checks and an unavailable monitoring API. The UI must display stale data rather than a cached green status.

Capture browser failures through a bounded telemetry endpoint. If that endpoint is unavailable, show a local failure state and use bounded reporting/retry; avoid recursive error-reporting loops. Logs and independent checks remain necessary when the entire dashboard is unreachable.

### Retention

- Keep detailed operational events, frontend telemetry, monitoring logs, resolved incident history and alert-delivery detail for **30 days**.
- Retain minimal state/references for unresolved incidents and pending/uncertain alerts until resolved, even when the first occurrence is older than 30 days. Clearly indicate expired occurrence detail.
- Apply cleanup to monitoring-owned data only. Do not delete source captures, immutable assessment evidence, publication markers, uncertain-write barriers, or other canonical application records under this policy.
- History before monitoring activation or after detail expiry must be labeled unavailable; do not fabricate past events from current state.
- Test scheduled cleanup and bounded storage, including any independent log spool.

## Access and backend API

Provide one private owner-authenticated interface over the existing backend, separate from Ghost editing and retired staff workspaces. The browser must not connect directly to PostgreSQL. Choose the concrete login/session and private route during implementation planning; no multi-role or two-founder approval model is needed.

Suggested read endpoints:

- `GET /api/monitoring/overview`
- `GET /api/monitoring/incidents` and `/incidents/{id}`
- `GET /api/monitoring/events`
- `GET /api/monitoring/sources` and `/sources/{id}`
- `GET /api/monitoring/jobs` and `/jobs/{id}`
- `GET /api/monitoring/services`

A narrow frontend telemetry ingestion endpoint is the only proposed browser write surface; it cannot mutate workflow state. Telegram alert delivery is a background monitoring operation, not a dashboard action.

Use bounded responses, cursor pagination and consistent time filters. Return freshness/coverage metadata and explicit partial-data errors. Keep credentials, authorization headers, private provider URLs and unrestricted payloads out of responses, logs and alerts. Expandable details must remain redacted.

## Delivery phases

### Phase 0 — inventory and contract

- Map every component to its success/failure boundary and canonical evidence, including paths without jobs.
- Confirm Overnight hours, alert thresholds, private Telegram destination, owner login and route.
- Confirm compatible UI package versions, the shadcn Base UI preset, icon licensing and the static-asset hosting route.
- Define stable error categories, correlation identities, health cadences, collection/replay and retention ownership.
- Align with the separate preference-retrieval plan and distinguish legacy, planned and active mechanisms.

### Phase 1 — collection and read API

- Add missing durable events, classifier/failed-assessment evidence and task health observations.
- Normalize existing records without rewriting history or duplicating canonical Jev results.
- Add structured fallback logs, collection gap detection, retention and paginated read endpoints.

### Phase 2 — dashboard

- Build the five read-only screens, English explanations and expandable technical details.
- Apply the UI stack and visual priorities above, including URL-backed filters and polling freshness indicators.
- Validate actual API counts, overnight boundaries, source state and article timelines.
- Verify loading/error/partial/stale states and desktop/mobile usability.

### Phase 3 — selective immediate alerts

- Add incident grouping, alert qualification, durable delivery and recovery notifications.
- Verify deduplication, escalation, restart recovery, Telegram outage and uncertain-send behavior.
- Exercise approved synthetic cases in isolated smoke; do not send production test alerts without authorization.

### Phase 4 — operational acceptance

- Run full failure-coverage, persistence, cleanup, browser and alert checks in `epinews-smoke` with its worker held except where a test needs processing.
- Keep the normal local stack stopped. Verify backup/restore and service-recreation behavior.
- Complete owner acceptance, then request separate production rollout authorization.

Operational controls or overrides require a later product decision and implementation plan.

## Acceptance criteria

Before rollout, demonstrate:

1. The owner can answer the three daily questions from real persisted records, in English, with explicit interval/timezone and data freshness.
2. Every coverage-table component has a documented observation point and runnable success/failure check. Pre-job discovery failures, handled errors, optional image failures, API exceptions and frontend exceptions are included.
3. A failure remains inspectable after retry/success, with separate attempt history and recovery evidence. Missing historical coverage is labeled.
4. Expected exclusions are distinguishable from technical faults, holds and uncertain operations; intentionally skipped stages are represented accurately.
5. Service death, stalled loops, database outage, unavailable monitoring and stale data are detected without depending solely on the failed process/database.
6. Source, job, assessment, retrieval, Ghost, weekly and Telegram events correlate correctly without requiring every event to have a job ID.
7. Jev preference mechanisms are labeled truthfully; planned embedding retrieval is not shown as active, and no duplicate-embedding feature is introduced.
8. Alert-worthy incidents cause an immediate enqueue and meet the agreed healthy-path delivery-attempt target. Transient non-qualifying failures remain recorded without notifications.
9. Repeated incidents do not flood Telegram; escalation/recovery and restart behavior preserve delivery identities, including uncertain sends and alert-transport failures.
10. Single-owner access, redacted details, cursor pagination, loading/empty/error/partial states and desktop/mobile keyboard usability work end to end.
11. Events, active incidents and alert state survive backend/database recreation and backup/restore. Thirty-day cleanup preserves unresolved state and canonical application evidence.
12. Monitoring cannot retry jobs, change decisions, pause sources, alter Ghost content or modify delivery barriers. Tests and deployment preserve existing pipeline behavior.

## Remaining implementation decisions

- Exact Overnight interval; proposed timezone is the configured app timezone.
- Repetition/duration thresholds and overdue-task tolerances for each alert category.
- Private Telegram destination and credentials; use a destination explicitly approved by the owner rather than assuming an existing group is appropriate.
- Owner authentication, private URL and static-asset hosting within the existing deployment; compatible package versions, visual preset and icon choice within the selected UI stack.
- Independent health-check/log collection and bounded replay mechanism during database/app outages.
- Integration contract and readiness of the separately planned Jev preference retrieval system.
