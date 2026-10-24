# Operations Monitoring Dashboard — Implementation Contract

## Status and scope

**2026-10-24 update:** user authorized removing Cloudflare Access and origin JWT checks,
with staging skipped. `/monitoring` and its shell/assets/API are publicly accessible
on apex and origin pending replacement login. This supersedes the owner-only
authentication requirements below. See [production record](../deployment/FAYAALINK.md).

**Implementation and revised first-release staging acceptance complete; owner accepted the release and handoff on 2026-10-23.** Use isolated `epinews-smoke`, synthetic data/transports and separate configuration; keep the normal local stack stopped and the smoke worker held except when processing is required for a test. Production rollout needs separate authorization. The final checkpoint below and [rollout handoff](dashboard-handoff.md) record the exact candidate, accepted coverage gaps and deferred screenshots.

This document is the monitoring product/contracts authority; `.beads/` owns tasks, dependencies and verification evidence. No separate planning document is required. The complete authoritative checkout document, including user edits and the appended inventory, was restored byte-for-byte in this worktree before these revisions. The dated inventory remains unchanged as source evidence; the owner decisions and Shared integration contracts below supersede its outstanding-decision notes, not its evidence or verification limits.

This document is the monitoring product/contracts authority; `.beads/` owns tasks, dependencies and verification evidence. No separate planning document is required. This revision updates the plan only.

The first release is a **read-only operations dashboard**, used by the owner alone, with one access level and an English-only interface. It records failures across the application and sends selective, immediate Telegram alerts.

Retries, source controls, reassessment requests, decision overrides, and article mutations are outside the first release. Ghost remains the editorial CMS.

## Daily questions

The dashboard must answer:

1. **What is happening now, and what changed?** Show live jobs, captures, source/article titles, capture times, source publication dates, processing changes and useful progress.
2. **Which articles need my attention?** Show failed or exhausted processing, assessment holds, uncertain writes, stalled work, and confirmed managed drafts awaiting editorial review, with a clear reason and the appropriate source/Ghost link.
3. **Which sources are broken?** Show discovery, fetching, rendering, and extraction failures, their duration, affected articles, and last successful operation.
4. Is processing progressing normally, and which components are unavailable or stalled?
5. What failed, what is retrying, what recovered, and what remains unresolved?

Owner decision: dynamic live jobs, changes and progress replace the Overnight interval. No fixed interval is required for the live view. Display `EPINEWS_TIMEZONE` (currently Asia/Riyadh) and exact timestamps. Optional Today, Last 24 hours and custom history filters do not filter out current backlog/health; label history metrics separately. There is no Overnight preset or boundary left to confirm.

## Agreed product decisions

| Decision | Requirement |
| --- | --- |
| Initial scope | Monitoring first; no operational action buttons |
| Users | Owner only; one access level |
| Language | English, including explanations and alerts; original article/source text keeps its original language |
| Error history | Record every failure, including transient and subsequently recovered failures |
| Notifications | Dashboard plus immediate Telegram alerts for selected actionable incidents |
| Presentation | Plain-language explanation first, expandable technical details |
| Retention | No age-based expiry; existing log/spool size limits remain (owner revision 2026-10-23) |
| Jev preference direction | Embedding-based retrieval replaces saved feedback examples/editorial memory |
| Duplicate detection | Embeddings for duplicate detection are abandoned |
| Private access | Cloudflare Access at `/monitoring/`, with origin JWT validation, including shell/assets/API/telemetry |
| Health / alerts | Probes every 30 seconds; outage after 2 consecutive failures; recovery after 2 corresponding successes; repeated failures at 3 in 10 minutes; overdue 5 minutes beyond recorded due/lease; first alert attempt ≤60 seconds after qualification |
| Telegram destination | Existing editorial group; synthetic transport and fake credentials only in staging |
| External observer | Deferred; host-wide loss detection and notification explicitly unavailable |

The timing values and product choices in this table are owner approvals. Storage budgets, wire formats, function signatures, timeouts and pagination below are **proposed engineering defaults for implementation**, not additional owner approvals or completed verification. The owner removed the former 30-day policy on 2026-10-23; storage-pressure behavior remains unchanged.

## Coverage

Monitoring must cover operations before a job exists, article processing, independent scheduled tasks, and the dashboard itself.

| Component | Required visibility |
| --- | --- |
| Sources / ChangeDetection | Authoritative watch-detail enabled/paused state (not the abbreviated watch list), discovery cadence, last attempted/successful check, watch/API errors, newly discovered articles, fetch/render failures; retain failures before a job exists |
| Capture and extraction | Saved capture identity, extraction outcome, empty/malformed content, source-date availability and provenance, source-image outcome |
| Source Jev health + preference | Saved capture/freshness → independent public-health and editorial-preference Choices → generation eligibility; frozen assessment identity, model/policy, confidence, reasons, provider/validation attempts, uncertainty retries and holds |
| Arabic generation | Attempts, model/prompt version where available, duration, timeouts, provider/validation failures, retries and retirement |
| Preference evidence / transition | Active memory publication/refresh and saved-example fallback, cutoff/version and frozen evidence references; embedding/index/query stages only when implemented and active |
| Ghost delivery and actions | Intended delivery versus last verified Ghost state, draft delivery, reconciliation, publish/delete action outcomes, retries and uncertain writes |
| Images | Source capture/rejection, deferred AI attempt, Telegram reply receipt, upload and verified Ghost association, editor preservation/removal, missing image and uncertain image writes; completion must not imply success |
| Weekly newsletter | Scheduled run, last successful creation/refresh, issue/week/revision, included article references, failed reads/writes and uncertain updates |
| Telegram | Bot/polling and announcement-task progress; URL acquisition, supplied UTF-8 Markdown/text intake and eligible acquisition recovery; reply-image intake; announcement/alert delivery, definite failures and uncertain sends, including rejection before a job exists |
| Buffer X | Activation/baseline exclusions, Ghost delivery/publication and image eligibility, frozen payload/channel, Buffer post identity, queued/accepted/sent/failed/held states, reconciliation and uncertain creates; no automatic resend across an uncertainty barrier |
| Backend / worker / API | Request exceptions, validation/auth failures and dependency errors with request IDs even without jobs; independent loop heartbeats/progress, restarts and monitoring collection failures |
| PostgreSQL / MySQL / storage | Separate connectivity and read health; PostgreSQL pipeline/monitoring state versus Ghost MySQL/content; persistent-volume capacity, write errors and monitoring-spool pressure/gaps |
| Browser / origin / public reader | ChangeDetection browser/render connectivity and useful completion; Ghost, UI/nginx, tunnel/origin reachability and public Cloudflare reader separately, including public page/media reads and edge-to-origin errors |
| Dashboard frontend | Unhandled exceptions, failed monitoring requests, rendering failures, stale/unavailable data and failure to report an error |

Expected non-execution must be explicit: disabled, intentionally paused, not due, or not applicable must not look like a failure. Fast-track articles must show their actual route and skipped/not-applicable stages rather than fabricated classifier/Jev passes.

Current automatic route is **saved capture → source freshness → source Jev health + preference → Arabic generation → assessment-bound Ghost delivery** (`source-editorial-v1`). There is no separate classifier or post-generation significance gate on this route. Legacy assessments remain inspectable under their saved policy, never relabeled as current behavior. Fast-track uses **Telegram URL acquisition or supplied text → generation → direct-publication intent → Ghost**, bypassing automatic discovery/freshness/Jev gates.

### Jev preference transition

The existing saved-example/editorial-memory preference mechanism is obsolete product direction and is planned for removal. Its replacement is **embedding-based retrieval for Jev preference**, not duplicate detection.

Current source inspection (`backend/newsletter/preferences.py`, `source_assessment.py`, `editorial_memory.py`) still shows `coverage-feedback-v1` / `editorial-memory-v1`: freeze the published memory version available at cutoff, fall back to bounded saved coverage examples when no usable memory exists, and use neutral preference with no evidence. Track memory refresh failures independently; they do not establish that the last published version is unusable. This is a source contract, not a fresh production-runtime verification. Re-inventory source and deployed behavior before implementation, especially if concurrent preference work lands.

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

Delivery acknowledgement (`delivered_at`, delivery events or fast-track status text) is not proof that Ghost is currently published. Show intended status, acknowledged delivery identity/time, and separately the last verified Ghost status/time; a failed verification leaves the latter stale/unknown. Human unpublish/delete and uncertain writes must remain visible without recreating posts.

`image_completed` means processing reached a terminal checkpoint, not that an image exists. Show the recorded outcome (uploaded/associated, preserved, removed, skipped, rejected, failed, uncertain or unknown) and verification time separately. For reply images, correlate native SQLite intake → append-only PostgreSQL `newsletter_fast_track_images` receipt → source submission/message → job/story/publication → actual Ghost feature-image association. An `accepted` or `preserved` receipt alone proves neither upload nor association; compare saved image identity/URL, caption and credit to a Ghost read. Reply target is the successfully accepted supplied-text document message, not an earlier failed URL submission. Preserve replay identities, prior attempts and editor-owned image checkpoints; historical all-NULL fields cannot prove an unrecorded image removal.

Supplied-text recovery is a fresh intake linked to an eligible failed/retired, uncaptured acquisition identity, not a generic retired-job retry. Show original acquisition failures, recovery request and resulting capture separately; do not erase failure history or imply generation/publication occurred. Image policies (`source-first-v1`, `telegram-upload-v1`, legacy) and Buffer exclusion reasons retain their actual identities.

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

Record every failure; notify selectively. **Immediate** means durable enqueue as soon as an incident qualifies, without a daily summary. Owner-approved healthy-path target: first Telegram delivery attempt within **60 seconds of qualification**, including PostgreSQL outages when the monitor/spool/transport remain healthy. Detection time and transport outages are measured separately.

Policy with owner-approved numeric thresholds (precise identity/timing semantics below):

| Condition | Alert behavior |
| --- | --- |
| Backend/database unavailable, unexpectedly dead worker loop, or monitoring API outage | Qualify after 2 consecutive failed 30-second probes |
| Uncertain Ghost write or Telegram send requiring reconciliation | Immediate; include the uncertainty and affected scope |
| Terminal/exhausted article processing or failed weekly issue creation/refresh | Immediate when terminal or operationally overdue |
| Repeated source, provider, retrieval/indexing or image failures | Qualify on 3 distinct failed attempts in a rolling 10-minute window in the same incident scope |
| Expected source-health/preference decision, freshness exclusion, paused source, or isolated transient failure with retry available | Record and display; no immediate alert by default |
| Recovery of an alerted incident | After 2 corresponding successes, send one recovery notification; uncertain writes additionally require identity-bound reconciliation |

Alerts contain an English summary, impact, first/last occurrence, retry/reconciliation status, and a private dashboard link. They must not contain secrets or full source/model payloads.

**Current policy — 2026-10-24:** all monitoring alerts are dashboard-only.
`MONITORING_TELEGRAM_ENABLED` defaults to false and is explicitly false in production.
It blocks new alert intents and suppresses pending/failed deliveries, preserving
existing receipts. Article announcements and voting are independent and remain enabled.
The transport rules above apply only if monitoring Telegram delivery is explicitly
re-enabled. Synthetic tests opt in with fake chat/token values and an injected
sender; never contact the live group in acceptance tests.

Deduplicate by incident and alert transition. Repeated occurrences update incident counts; notify again only on agreed escalation, recurrence after recovery, or recovery. Persist alert intent and delivery status across restarts. Handle ambiguous Telegram sends explicitly rather than blindly resending.

Alert delivery failures appear in the dashboard and independent service logs. Do not recursively send an alert about every failed alert. Telegram cannot report its own total outage through the same unavailable transport.

## Dashboard screens

### 1. Live overview

- Live jobs, changes, captures and useful progress with source, title, timestamp and current outcome.
- Articles needing attention, grouped by reason, with oldest first where appropriate.
- Broken/degraded sources and duration since last success.
- Counts for captures, completed generation, delivered drafts, active failures, recovered failures and backlog.
- Component status, last successful processing and last monitoring refresh.

All cards link to filtered records. Distinguish unique articles, attempts, failure occurrences and incidents; never mix their counts. Label current backlog at “as of” separately from optional history-range counts. Captures and subsequent failures may occur in different history intervals.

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

- Chronological actual route: automatic capture/freshness → source Jev health + preference → generation → Ghost, or distinct Telegram acquisition/supplied-text route; attach image, announcement, weekly and Buffer branches without implying a single serial pipeline.
- All attempts, decisions, failures, retries, holds and recovery events within available history.
- Model/rubric/policy versions, confidence, safe reasons and frozen evidence references.
- Intended publication state, delivery acknowledgement and last verified Ghost state, each with a timestamp; image receipt/checkpoint versus actual association; Buffer acceptance versus confirmed send.
- Links to source and existing Ghost post; no retry, override or mutation controls.

### 5. Services and scheduled tasks

- Backend, PostgreSQL, Ghost MySQL/content storage, ChangeDetection, browser, Ghost, origin/public reader, Telegram, Buffer and independent monitor availability.
- Separate progress for synchronization, generation, source assessment, publication/images, fast-track acquisition/intake, active memory refresh (retrieval/indexing only when active), announcements, Buffer, weekly processing and monitor collection/retention.
- Heartbeat, last attempted/successful pass, last useful progress, oldest queued work and overdue retries.
- Scheduled task due time and completion, not merely container uptime.
- Explicit unknown/stale state when monitoring cannot verify health.

A heartbeat proves only that a process/check ran. Useful progress is a recorded stage completion or reconciled outcome. Compare oldest eligible work and expected cadence to successful passes; an idle queue can be healthy, while a heartbeating loop with overdue eligible work can be stalled.

All screens require loading, empty, partial-data, error and recovery states, keyboard access, and usable desktop/mobile layouts. Use an existing UI library consistent with the implementation design; do not revive the retired admin UI.

## UI stack and design direction

Use a focused React/Vite frontend over the existing Python backend and PostgreSQL references. Build with Bun; serve static assets inside the existing Docker deployment at `/monitoring/` behind origin validation. No backend rewrite, streaming bus, separate analytics store or general observability platform is required.

### Core stack

| Tool | Role |
| --- | --- |
| [React](https://react.dev/) + TypeScript | Interactive interface with typed API data |
| [Vite](https://vite.dev/) | Development server and static production build |
| [Tailwind CSS](https://tailwindcss.com/) | Layout, spacing and shared visual tokens |
| [shadcn/ui](https://ui.shadcn.com/) with [Base UI](https://base-ui.com/) | Styled library components over accessible interaction primitives |
| [TanStack Query](https://tanstack.com/query) | API fetching, caching, polling and request states |
| React Router | Reuse ShadcnStore's routing for the five screens and shareable URL filters; no custom router or second routing library |
| [Recharts](https://recharts.org/) | Optional only when an agreed chart clarifies activity; tables/counts come first |

Select the Base UI variant of shadcn components consistently. Compose library components rather than build custom interaction primitives or a separate component framework. Check copied examples for incompatible primitive dependencies.

Keep shareable time ranges and filters in the URL, and include those values in query keys. Check package-version compatibility and lock dependencies during implementation.

### References and optional additions

| Tool / reference | Direction |
| --- | --- |
| [ShadcnStore free Vite components](https://github.com/shadcnstore/shadcn-dashboard-landing-template) | Approved selective reference under the reviewed [MIT license](https://github.com/shadcnstore/shadcn-dashboard-landing-template/blob/main/License.md); retain upstream copyright/license notices with copied code. Verify the selected files are in the free MIT scope; no full demo import or paid blocks. Adapt only compatible shadcn Base UI components |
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
- Mobile tables remain available: use labeled horizontal scrolling or a complete accessible row/detail presentation. Never hide operational rows, columns or whole tables solely at a mobile breakpoint.

### Monitoring-specific frontend behavior

- Start with TanStack Query polling and explicit last-refresh timestamps; show stale or failed requests promptly rather than hide outages behind repeated retries.
- Keep Telegram alert qualification and delivery on the backend, independent of open browser tabs or UI polling frequency.
- Report unhandled frontend errors and failed monitoring requests through bounded telemetry without recursive reporting.
- Add table tooling or virtualization only when actual sorting or data-volume requirements justify it.

## Data and collection design

### Reuse the existing foundation

- `newsletter_jobs` and `newsletter_events`: job lifecycle, attempts, captures and transitions.
- Source/capture records: discovery state, saved inputs and source errors.
- `newsletter_source_assessments` and their attempt history: current source-policy frozen evidence and outcomes; `newsletter_assessments` / `newsletter_assessment_evaluations` retain legacy assessment evidence.
- Feedback events, editorial-memory runs/versions/state: current preference evidence and refresh outcomes; retrieval records only once implemented.
- Publication, image, draft-action, fast-track submission/image receipt, announcement and Buffer state/outbox records: external identities, outcomes and uncertainty barriers; native Telegram SQLite intake remains separate evidence.
- Digest records: weekly issue state and revisions.

Existing mutable error fields and generic logs are not complete failure history. Accepted Jev evaluations do not represent every failed provider attempt. Add missing observations at the originating boundary rather than infer failures from current status strings.

### Minimal additional monitoring records

1. **Operational events:** append-only missing attempt outcomes, decisions, errors and recoveries, with the correlation fields above. Reference existing evidence instead of duplicating captured text or Jev payloads; do not add new classifier instrumentation for the retired flow.
2. **Incident projection:** grouped occurrences and current/recovered state. Start with a query/read model; persist additional state only where alert deduplication or recovery tracking requires it.
3. **Task health:** last heartbeat/pass/progress, expected cadence and current failure for independent loops and scheduled tasks.
4. **Alert outbox/delivery records:** durable qualification, incident transition, delivery attempt and confirmed/failed/uncertain result.

Use canonical writes and stable identities. Where possible, record pipeline events in the same transaction as the relevant transition. Monitoring collection must not change generation, assessment, publication or retry policy.

### Outages and independent observation

PostgreSQL remains the canonical consolidated event/query store, but cannot be the sole error sink. Use one independent lightweight Python monitor, separate from backend/worker lifecycle, with a **persistent SQLite spool** on its own mounted storage for observations and alert intent/delivery state during PostgreSQL outages. It performs bounded checks and consumes structured, redacted boundary logs; no in-memory-only outage queue. Existing application transactions retain their canonical records; spool only missing observations and references.

Replay to PostgreSQL using stable event IDs, preserving occurrence versus ingestion times; acknowledge spool entries only after durable ingest, and preserve alert-transition identities across replay so recovery cannot resend an alert. The monitor must attempt outage alerts through Telegram without a PostgreSQL dependency. Persist confirmed/failed/uncertain send outcomes; uncertain sends stay held for reconciliation.

Apply the proposed engineering budgets and overflow semantics under Shared integration contracts. Bound payloads and report dropped counts/coverage intervals when limits are reached; never silently claim complete history. Spool health and replay lag must be visible. Keep structured logs as independent diagnostic evidence; do not introduce a second general-purpose event platform.

Observe availability outside the process being monitored: a crashed worker cannot report its own death. The monitor must detect missing heartbeats, failed checks and an unavailable monitoring API. The UI must display stale data rather than a cached green status.

A monitor on the application host cannot detect/report total host, storage or network loss reliably. The owner **deferred the external observer**: host-wide loss detection/notification is unavailable in this release, explicitly stated in every response's coverage metadata and the UI. Its later placement, transport and acceptance require separate work. Public-reader success cannot establish origin health. The deferred observer does not block this explicitly partial same-host release.

Capture browser failures through a bounded telemetry endpoint. If that endpoint is unavailable, show a local failure state and use bounded reporting/retry; avoid recursive error-reporting loops. Logs and independent checks remain necessary when the entire dashboard is unreachable.

### Retention

- Do not expire operational events, frontend telemetry, monitoring logs, resolved incident history or alert-delivery detail because of age.
- Preserve unresolved incidents and pending/uncertain alert identities under the existing storage-pressure rules. Retain historical detail-loss flags and gaps; removing age expiry cannot restore previously deleted data.
- Apply cleanup to monitoring-owned data only. Do not delete source captures, immutable assessment evidence, publication markers, uncertain-write barriers, or other canonical application records under this policy.
- History before monitoring activation or lost to storage pressure or earlier cleanup must be labeled unavailable; do not fabricate past events from current state.
- Test that old detail remains within size limits, plus scheduled size maintenance and bounded storage, including any independent log spool.
- Apply no age cutoff to the SQLite spool or replayed copies. Pending replay does not justify unbounded spool storage. Overflow and disk exhaustion must leave durable gap counters where storage permits and independent diagnostic output. PostgreSQL detail has no automatic age cleanup; its storage grows with retained history.

## Access and backend API

Provide one private owner-authenticated, read-only interface over the existing backend, separate from Ghost editing and retired staff workspaces. Cloudflare Access is selected, with origin JWT verification. No general `APP_TOKEN`, operator token, database credentials or alert credentials may enter browser code/storage, URLs or responses. Read API credentials must not authorize workflow mutations; the browser never connects directly to PostgreSQL or the SQLite spool.

Route contract: protect `/monitoring` and `/monitoring/*`, including deep links, assets, API and telemetry. Validate before redirecting `/monitoring` to `/monitoring/`. The public reader must pass this prefix to the configured origin with `Cf-Access-Jwt-Assertion`, without Ghost rendering, public asset fallback or caching. Origin nginx uses the same backend verifier for shell/assets via an internal auth subrequest; Python API routes invoke it directly. API routes precede SPA fallback; unknown API paths return JSON 404. Every private response, including errors/assets/redirects, uses `Cache-Control: private, no-store` and CDN no-store. Do not expose operator APIs or revive retired staff routes. Edge/origin acceptance remains unverified.

Read endpoints (mount directly on the application, separate from the general APP_TOKEN router):

- `GET /monitoring/api/overview`
- `GET /monitoring/api/incidents` and `/monitoring/api/incidents/{id}`
- `GET /monitoring/api/events`
- `GET /monitoring/api/sources` and `/monitoring/api/sources/{id}`
- `GET /monitoring/api/jobs` and `/monitoring/api/jobs/{id}`
- `GET /monitoring/api/services`

A narrow `POST /monitoring/api/telemetry` is the only browser write surface; it cannot mutate workflow state. Telegram alert delivery is a background monitoring operation, not a dashboard action. Exact schemas and auth configuration follow below.

Use bounded responses, cursor pagination and consistent time filters. Return freshness/coverage metadata and explicit partial-data errors. Keep credentials, authorization headers, private provider URLs and unrestricted payloads out of responses, logs and alerts. Expandable details must remain redacted.

## Delivery phases

### Phase 0 — inventory and contract

- Map every component to its success/failure boundary and canonical evidence, including paths without jobs.
- Record confirmed live-view, alert, destination, owner-login and route decisions.
- Verify compatible UI package versions and copied-file/icon licenses during implementation; approved free MIT ShadcnStore/Base UI selective reuse needs no new owner gate. Retain notices and exclude paid blocks/full demo scaffolding.
- Define stable error categories, correlation identities, health cadences, collection/replay and retention ownership.
- Re-inventory source/runtime preference mechanisms and coordinate the retrieval transition without treating its design or rollout as implemented.
- Define edge/origin and numeric engineering contracts; distinguish owner approvals from implementation defaults and label deferred host-loss coverage unavailable.

### Phase 1 — collection and read API

- Add missing durable events, failed source-assessment/provider evidence and task health observations.
- Normalize existing records without rewriting history or duplicating canonical Jev results.
- Add the independent Python monitor/persistent SQLite spool, structured boundary logs, idempotent replay, gap detection, retention and paginated read endpoints.

### Phase 2 — dashboard

- Deliver services and incidents first against the initial read API; label incomplete coverage. Complete overview, sources and job details as their instrumentation lands. Final acceptance requires every coverage component except the explicitly accepted first-release gaps below.
- Build the five read-only screens, English explanations and expandable technical details.
- Apply the UI stack and visual priorities above, including URL-backed filters and polling freshness indicators.
- Validate actual API counts, live changes/progress, optional history boundaries, source state and article timelines.
- Verify loading/error/partial/stale states and desktop/mobile usability.

### Phase 3 — selective immediate alerts

- Reuse Phase 1 incident grouping for alert qualification, durable delivery and recovery notifications. This work can proceed alongside the UI once incident contracts are stable.
- Verify deduplication, escalation, restart recovery, Telegram outage and uncertain-send behavior.
- Exercise approved synthetic cases in isolated smoke; do not send production test alerts without authorization.

### Phase 4 — operational acceptance

- Run full failure-coverage, persistence, cleanup, browser and alert checks in `epinews-smoke` with its worker held except where a test needs processing.
- Keep the normal local stack stopped. Verify backup/restore and service-recreation behavior.
- Complete owner acceptance, then request separate production rollout authorization.

Operational controls or overrides require a later product decision and implementation plan.

## Acceptance criteria

Before rollout, demonstrate:

**Owner scope revision — 2026-10-23:** for first-release acceptance, native Telegram receive-polling/SQLite correlation and real public-reader/browser-render coverage may remain explicitly unavailable pending provisioning. Synthetic service checks do not establish these integrations. The owner also deferred screenshot-based visual acceptance; desktop/mobile DOM, keyboard and state checks remain required. After the persisted-record daily-question walkthrough, the owner selected **“Accept release and handoff.”** These decisions revise staging acceptance, not production authorization or real Access/transport provisioning.

1. The owner can answer the daily questions from real persisted records, in English, with live changes/progress, timezone/data freshness and explicitly labeled optional history intervals.
2. Every coverage-table component has a documented observation point and runnable success/failure check. Pre-job discovery failures, handled errors, optional image failures, API exceptions and frontend exceptions are included.
3. A failure remains inspectable after retry/success, with separate attempt history and recovery evidence. Missing historical coverage is labeled.
4. Expected exclusions are distinguishable from technical faults, holds and uncertain operations; intentionally skipped stages are represented accurately.
5. Kill a worker, stall a heartbeating loop with eligible work, stop PostgreSQL, stop the monitoring API and interrupt origin connectivity separately. Measure each detection time against the timing contract; verify stale/unknown UI state rather than cached green. Assert host-wide detection is unavailable; external host-loss testing is deferred and cannot be replaced by a same-host check.
6. Source, request/pre-job, job, assessment/preference, Ghost, image receipt/association, weekly, Buffer and Telegram events correlate correctly without mandatory job IDs. Verify delivery acknowledgement is not displayed as current Ghost publication, `image_completed`/accepted receipt is not image success, and Buffer acceptance is not confirmed X send.
7. Jev preference mechanisms are labeled truthfully; planned embedding retrieval is not shown as active, and no duplicate-embedding feature is introduced.
8. Measure qualification → durable enqueue → first Telegram attempt against the approved ≤60-second healthy-path target using synthetic staging transport. During a PostgreSQL outage spanning at least two check cycles, the independent monitor still persists observations and attempts the outage alert; restoration replays each stable ID exactly once. Transient non-qualifying failures remain recorded without notifications.
9. Repeated incidents do not flood Telegram; escalation/recovery and restart behavior preserve delivery identities, including uncertain sends and alert-transport failures.
10. Single-owner edge and direct-origin access tests reject anonymous/expired credentials and workflow mutations; inspect built assets/network/storage for absent general `APP_TOKEN`. Verify redaction, pagination, polling freshness, loading/empty/error/partial states and keyboard usability at desktop/mobile widths, with all table data reachable.
11. Events, active incidents, spool entries and alert identities survive backend/database/monitor recreation and backup/restore. Crash after spool persistence, after PostgreSQL ingest but before spool acknowledgement, and around Telegram send; verify no lost acknowledged events, duplicate ingests or blind uncertain-send retries. Seed old/new detail plus unresolved state; run maintenance and confirm age alone expires nothing. Force spool cap/disk-pressure and replay-backlog cases; measure bounded bytes, visible gaps and recovery without changing canonical application evidence.
12. Monitoring cannot retry jobs, change decisions, pause sources, alter Ghost content or modify delivery barriers. Tests and deployment preserve existing pipeline behavior.

## Remaining configuration and verification

- Real Access team/issuer, audience and owner identity are missing until rollout. Synthetic staging signing fixtures unblock implementation, not real Access acceptance. Privately provision the bot/group credentials and verify destination before authorized rollout.
- Implement and test the contracts below, including bounded spool/storage, crashes, cleanup, route/auth and module integration. No runtime checks were executed by this docs task.
- Resolve/pin compatible UI/JWT dependencies and inspect copied-file licenses during implementation. Inventory installed runtime/schema/plugin versions before rollout, preserving the recorded db/digest drift.
- Retrieval remains separately planned, not active evidence and not a prerequisite for monitoring the current preference mechanism.
- External observer placement/transport remain deferred; host-wide coverage is unavailable rather than an unresolved first-release approval.

## Shared integration contracts — v1

These are proposed engineering defaults, sufficiently concrete for separate implementation agents. Only the explicitly labeled owner decisions above are owner approvals. Changes to these interfaces must be coordinated in this document before dependent agents diverge. No new event bus, workflow queue or generic observability framework is required.

### 1. Event envelope and canonical evidence

Exchange plain JSON-compatible dictionaries; timestamps are UTC RFC3339 strings with timezone, IDs are strings (including numeric database IDs), and nullable references stay null/absent rather than invented. `Event` has exactly these fields:

```text
schema_version: 1
event_id: string                         # stable across log/spool/PG replay
occurred_at: timestamp                   # producer observation time
component: string                       # e.g. source_assessment, postgres
operation: string                       # e.g. assess, read_probe
operation_id: string                    # one logical invocation
attempt_id: string                      # one actual attempt within invocation
kind: attempt | outcome | heartbeat | gap
outcome: success | failure | expected | attention | uncertain | null
severity: info | warning | error
code: string                            # stable bounded category, not exception text
summary: string                         # safe English, maximum 512 characters
scope: {kind: dependency|source|job|task|request|global, id: string}
instance_id: string
version: string|null
references: object                      # allowlisted identity-only map below
retry: {state: none|scheduled|running|exhausted|held|unknown,
        attempt: integer|null, next_at: timestamp|null}
detail: object                          # bounded allowlisted technical metadata
```

Ingest adds `ingested_at` from its own clock, never replacing `occurred_at`. Entire compact UTF-8 envelope is ≤16 KiB; `detail` ≤8 KiB. Identity/category fields are ≤200 characters. Allowlisted references: `source_id`, `watch_id`, `job_id`, `story_id`, `revision`, `assessment_id`, `digest_id`, `week`, `ghost_id`, `submission_id`, `image_receipt_id`, `image_sha256`, `bot_id`, `chat_id`, `message_id`, `request_id`, `buffer_id`, `evidence`. `evidence` is `{table, key}` with table from the inventory allowlist and identity-only composite key. Never accept a table name as executable SQL. Detail permits HTTP status, classified exception type, duration milliseconds, safe module/function/line frames, due/lease/progress timestamps and numeric gap counts. Exclude headers, query strings, tokens, raw exception messages/locals, source/model bodies and private provider URLs. Unknown fields fail validation; human-readable reasons are deliberately selected safe summaries.

Canonical adapters use `event_id = "canonical:<table>:<key>:<transition>"`, where `<key>` is unambiguous percent-encoded canonical JSON (sorted keys, compact separators). For source-assessment attempts the key contains assessment ID and attempt number; reuse `newsletter_source_assessment_attempts`, including provider failures, rather than create a second assessment result. A mutable row is not a history feed: project its current state with `observed_at`; emit new failures at their boundary. Do not synthesize historical failure times or outcomes from overwritten errors. New observations use a producer-generated UUID persisted once before delivery. A retry gets a new `attempt_id`; redelivery keeps both IDs. Multiple boundary observations for the same attempt remain distinct occurrences but count once toward the repeated-failure threshold.

`newsletter_monitoring_events` owns only new monitoring envelopes and canonical reference envelopes, with unique `event_id`. No copied source/assessment payloads. On repeated ID with identical normalized payload, ingest is a no-op; differing payload returns a conflict and records a collection gap/error, never overwrites. Producer transaction adapters may insert with an existing connection under a savepoint, but monitoring failure must not roll back a business transition. On failure emit the same envelope as a structured log; a rolled-back business transaction must never emit a committed-success claim. Already-canonical attempt events need only read adapters. Delivery/Ghost verification, image receipt/association and Buffer accepted/sent remain separate fields and observations as described above.

### 2. Module ownership and callable interfaces

All three modules live under `backend/newsletter/`; these signatures are contracts, not code added by this task. Use existing database/HTTP facilities where suitable. Plain dicts and existing connection types suffice; no shared framework is required.

| Module | Public interface | Ownership / return semantics |
| --- | --- | --- |
| `monitoring_events.py` | `validate_event(event: dict) -> dict` | Normalize/redact and validate v1; returns normalized envelope, raises `ValueError` on invalid structure. Owns event constants and serialization. |
| | `record_event(event: dict, *, conn=None) -> str` | Returns `persisted`, `duplicate`, `logged`, or `dropped`. With a connection use a savepoint and never commit caller's transaction; `persisted` then means staged in that transaction. Without one use a short dedicated transaction. On unavailable DB emit one bounded structured line `{"monitoring_event": <Event>}`; `logged` is not a durable spool acknowledgement. No exception may change workflow retry policy. |
| | `ingest_events(conn, events: list[dict]) -> list[str]` | At most 100 envelopes; caller owns transaction. Returns accepted/identical-duplicate IDs only; conflicting/invalid batch raises and rolls back the batch. Monitor acknowledges IDs only after caller commit. |
| | `read_canonical(conn, *, cursor: dict|null, limit: int) -> dict` | Returns `{events, next_cursor, coverage}` for inventoried immutable evidence; per-table cursors, bounded batches. Activation starts at a recorded watermark; existing older records remain canonical detail, not new alert triggers. |
| `monitor.py` | `open_spool(path: str)` | Returns SQLite connection with schema initialized; monitor owns spool schema/migrations, incidents, alert intents and replay. One monitor process, single SQLite writer; no business-table writes. |
| | `accept_event(spool, event: dict) -> str` | Returns `stored`, `duplicate`, `conflict`, `dropped`; `stored` only after durable SQLite commit. Uses shared validator. |
| | `collect_once(spool, *, now, probes, canonical_reader) -> dict` | Run due bounded checks, consume new canonical/log observations and atomically update incidents/alert intent. Inject clock/probes/reader for synthetic tests; returns counts and safe coverage errors. |
| | `replay_once(spool, *, now, connect) -> dict` | One ≤100-event batch plus pending state projections; returns `{accepted, remaining, oldest_pending_at, errors}`. Commit PG before SQLite ack; never sends alerts. |
| | `send_alerts_once(spool, *, now, send) -> dict` | Persists send barrier before invoking injected `send(text, alert_id)`; returns counts by outcome. Sender is synchronous/bounded and returns `{outcome: sent|failed|uncertain, message_id, code, retry_after_seconds}`. |
| | `cleanup_once(spool, *, now, connect) -> dict` | Runs monitoring-owned spool size maintenance, with no age-based deletion or PostgreSQL cleanup. Returns deleted counts, bytes/gaps and errors; `connect` remains accepted for existing callers. |
| | `main() -> None` | Independent `python -m newsletter.monitor` process; schedules collection/replay/cleanup/send, persists heartbeat. Importing module starts nothing. |
| `monitoring.py` | `authorize_monitoring(request) -> dict` | Verified owner claims or HTTP 401/403/503; same verifier for API and internal nginx auth. No general token fallback. |
| | `read_monitoring(conn, resource: str, *, record_id=None, filters=None, cursor=None, limit=50, now=None) -> dict` | Read-only SQL adapters and response envelope below; allowlisted resources. No network calls, collection, cleanup or workflow operations during GET. |
| | `router` | FastAPI router at `/monitoring/api`, auth on every route; telemetry calls `record_event`. App/router mounting and nginx/reader wiring are integration-owner edits, not duplicated by module agents. |

`monitoring_events.py` owns PostgreSQL event DDL and its initializer; `monitor.py` owns SQLite DDL and PostgreSQL monitoring projection DDL. Integrator wires their initialization once through the existing startup path with concurrency-safe additive DDL. `monitoring.py` owns no DDL. Dependency direction: monitor and API import events; events imports neither. API reads PostgreSQL projections, never the live SQLite file; a PostgreSQL outage returns unavailable, while the independent monitor can still alert. Independent agents can test against these signatures without editing each other's modules or shared `app.py`/`db.py` until integration.

Projections: `newsletter_monitoring_incidents` keyed by `incident_id`, `newsletter_monitoring_health` keyed by component/task/vantage, `newsletter_monitoring_alerts` keyed by `alert_id`, and `newsletter_monitoring_state` keyed by collector name. Incident/health/alert rows carry monotonically increasing `projection_version` from SQLite; replay only replaces an older version. Preserve monitor identity/version counters across recreation. SQLite is the single alert writer in healthy and PostgreSQL-outage modes; PostgreSQL is its read projection, never a competing sender.

### 3. Observation timing, incident transitions and alerts

Owner-approved probes start every **30 seconds**. Engineering default: independent bounded probes, each ≤5 seconds; one slow dependency cannot serialize/delay the others or alert dispatch. Two consecutive failures qualify outage; opposite results reset the streak. With a continuously running scheduler, detection is ≤65 seconds from outage onset (up to 30 seconds to first start, 30 to second, up to 5 to finish). Record actual `detected_at`, `qualified_at`, `queued_at`, `attempted_at` and latency, including missed scheduling deadlines; no guarantee during host/monitor loss.

Required probe scopes follow the inventory: PG and MySQL separately; backend and monitoring API separately; CD/watch operations versus browser completion; Ghost reads versus origin versus reader page/media; storage and spool; each worker/native task independently. Provider and publishing success is observed from real operations, not active test writes. A configuration-disabled/paused/not-due/not-applicable branch is explicit non-execution, not a failed probe. No credential or missing probe configuration means `unknown` with coverage reason, not healthy.

Each loop observation records `heartbeat_at`, `last_pass_at`, `last_success_at`, `last_progress_at`, `next_due_at`, `lease_expires_at`, `eligible_count` and `execution_state`. Heartbeats every 30 seconds are proposed instrumentation defaults, separate from existing task schedules. A sample older than 65 seconds is stale; two failed observations of missing heartbeat qualify the loop outage. Useful progress requires actual canonical completion/reconciliation, not another heartbeat. A live loop is overdue when eligible unfinished work remains at `now >= deadline + 300s`: use its active recorded lease expiry, otherwise recorded due/retry time. No recorded deadline means unknown overdue coverage, never an invented age threshold. Observe overdue within the next 30-second check plus probe timeout; completion clears that work's overdue condition. Paused/disabled/idle states do not resolve earlier incidents by themselves.

Group key is the canonical JSON tuple `[component, operation, scope.kind, scope.id, code]`. Shared provider/dependency outages use dependency scope without job ID; affected jobs remain references. `incident_id` is a new persisted UUID for each episode, with `group_key`, `lifecycle: active|recovered`, first/last occurrence, unique occurrence and attempt counts, qualification time, recovery evidence and projection version. Single transient failures can create visible unalerted incidents. Count distinct failed `attempt_id` values in `(now-600s, now]`; replay duplicates never qualify again. Events older than that window remain history. Late replay cannot reopen a newer recovered episode; order by occurrence time with event-ID tie break, retaining the existing episode assignment. Activation watermarks prevent historical canonical evidence from producing new alerts.

Recovery requires 2 consecutive corresponding successful operations/checks after the last failure; first success means recovering, not recovered. A generic reachability check cannot clear a specific uncertain write: identity-bound reconciliation must first establish its outcome. No event or expiry implies recovery. After recovery a fresh qualifying failure opens a new episode. No repeated escalation reminders in v1: only qualifying-open and recovery notifications; additional escalation policy is deferred.

`alert_id = "<incident_id>:open"` or `"<incident_id>:recovered"`, unique in SQLite and PG projection. Atomically create intent with incident qualification; recovery notification only for a qualified incident with an attempted opening alert, and names any uncertain/failed opening delivery. Dispatch immediately after collection, with a proposed 5-second sender tick and ≤10-second send timeout so replay cannot consume the approved ≤60-second first-attempt budget. States: `pending → sending → sent|failed|uncertain`; persist attempt UUID and `sending` before network call. Restart with `sending` becomes `uncertain`, never pending. A confirmed transport rejection may retry after max(30 seconds, provider retry-after); uncertain response/timeouts after possible acceptance are held, not retried. There is no Telegram idempotency guarantee. Lost-response reconciliation/operator handling is later operational work, not a dashboard mutation. Alert transport errors are visible/logged without recursively alerting themselves.

### 4. SQLite spool, replay and retention

Proposed engineering defaults: **64 MiB total spool budget**, **128 MiB free-disk reserve**, **60-second size maintenance**, **30-second replay**. No age-based history expiry applies to PG, spool or diagnostic logs. Budget includes SQLite database, journal/sidecars and any monitor-owned input logs; not just JSON payload bytes. Configure SQLite rollback journal, `synchronous=FULL`, bounded transactions and page limit below the aggregate budget, reserving journal headroom. No unbounded WAL or second unbudgeted log queue. Acceptance measures actual on-disk bytes under crashes and pressure, not solely `page_count`. Keep at least 1 MiB of the 64 MiB budget for minimal alert/incident/gap metadata, an engineering reservation rather than extra storage.

Boundary JSON lines are diagnostic fallback, not a guaranteed durable sink. Collector reads configured local structured-log streams/files without a Docker socket, using persisted file identity/offset or equivalent cursor. Commit envelope and offset together in SQLite; rotation/truncation/unreadable segment records coverage gaps. Deployment must connect backend/worker/CD/native-plugin producers explicitly; an unconnected producer is uncovered. No network log collector or new broker is implied. PG-canonical paths remain authoritative even when diagnostic logs rotate.

SQLite stores pending envelopes, input cursors, episode/streak state, alert intents/attempt barriers, projection versions and gap counters. Persist events plus incident changes atomically before external effects. Replay inserts envelopes by stable ID in PG and projects state in the same PG transaction; only after confirmed commit mark the matching spool IDs acknowledged. Crash after commit/before ack repeats an idempotent insert/projection, not a send. If a batch conflicts, isolate conflicting records on subsequent bounded passes, keep the conflict/gap visible and allow other records to replay. Never silently discard a bad batch or hot-loop on it. Replay old retained detail without an age cutoff; previously removed detail remains unavailable with its recorded gap.

On each admission, verify projected aggregate bytes and free space ≥128 MiB. Under size pressure, remove acknowledged spool detail first, reclaiming/reusing pages with bounded maintenance. Then discard oldest unreplayed **detail only** if needed, recording `gap_start`, `gap_end`, `dropped_events`, `reason` and affected producer; those events are not acknowledged as ingested. Never evict a pending/uncertain alert identity or active-incident summary to claim success. If minimal state alone exhausts budget, reject new admissions (`dropped`), keep existing barriers, record aggregate gaps in reserved space where possible and emit bounded independent stderr diagnostics. Do not send an alert whose durable intent/barrier cannot be saved. If no disk writes are possible, admit durability is unavailable; neither durable counters nor total-host reporting can be guaranteed then.

Only monitoring-owned spool detail is eligible for size-pressure eviction; age alone never deletes detail or compacts incident/alert payloads. Historical `detail_expired=true` flags remain valid evidence of earlier loss, not an active age policy. Canonical captures, assessments, publication/image identities and native Telegram SQLite are never cleaned by the monitor. Maintenance failures are collection events/coverage errors. Spool health exposes used/limit/free/reserve bytes, pending count/oldest time, replay lag, last cleanup/replay and gaps. Producer logs retain their byte budgets; diagnostic stdout/stderr no longer requires age expiry and keeps its existing transport.

### 5. Read API and frontend telemetry

All reads return `{data, meta}`. Lists use `data: {items: [...], next_cursor: string|null}`; details/overview use an object. `meta` always contains:

```text
schema_version: 1
as_of: timestamp
timezone: string
range: {from: timestamp|null, to: timestamp|null}
freshness: {state: fresh|stale|unknown, observed_at: timestamp|null,
            stale_after_seconds: 65}
coverage: {activated_at: timestamp|null, detail_from: timestamp|null,
           host_loss: unavailable, missing_components: [string], gaps: [object]}
partial: boolean
errors: [{component: string, code: string, summary: string}]
```

Overview has `live_jobs`, `attention`, `source_health`, `counts`, `recent_changes`, `services`; collections within it are bounded to 50 with links/cursors for full lists. Every count specifies `unit` (article/attempt/occurrence/incident) and `basis` (current/history) plus its range. Job detail returns canonical route/stages and independent branches, identity references, retry/deadline, intended delivery, acknowledgement, last verified Ghost/image/Buffer states and timestamps. Sources expose authoritative enabled/paused and last attempt/success/due/progress. Incidents expose the episode fields above plus alert status and an event-list link. Services expose timing/probe/vantage and coverage, never a green status inferred solely from a process being up.

Query parameters: `from`, `to` (both offset-aware UTC-normalizable timestamps, inclusive lower/exclusive upper), `component`, `severity`, `source_id`, `job_id`, `code`, `retry_state`, `lifecycle`, `limit` (default 50, maximum 100), `cursor`. Reject unknown/invalid filters or reversed ranges with JSON 422. Without a range, live backlog is current and recent changes are the newest available retained events, not an implicit Overnight window. Lists default to descending `(occurred_at,event_id)` for events; `(last_occurred_at,incident_id)` for incidents; stable canonical ID order for sources/jobs/services. A history filter selects events; current state stays separately timestamped and does not pretend to be historical reconstruction.

Cursor is URL-safe base64 JSON `{v:1, resource, filters_hash, as_of, last:[sort_value,id]}`. Validate shape/length ≤2 KiB and exact normalized filters/resource; never interpolate into SQL. First page freezes `as_of`; continuation excludes events ingested after that watermark and uses keyset ordering. Mutable lists are explicitly live rather than snapshot-isolated across requests: UI deduplicates IDs and refreshes from the first page to see newly changed rows. Do not promise lossless changes via a live pagination cursor. Invalid/mismatched cursor returns 422; cursor age alone does not invalidate it. Emit bounded gap references with a link to filtered gap events rather than unbounded gap arrays. Engineering default frontend poll is 15 seconds; no streaming/SSE requirement. Preserve focus/scroll and label failed or non-JSON polls stale/session-expired immediately.

Partial canonical-table capability can return 200 with `partial=true` and explicit errors/missing coverage. If PG cannot serve the requested read, return 503 with the same metadata, `data:null`, safe `database_unavailable`, freshness unknown, and host_loss unavailable. Do not claim a successful empty result. Unknown resource/ID is 404; auth is 401/403, unavailable auth config/key material is 503. All error responses are bounded JSON for API routes.

Telemetry body: `{event_id: UUID, occurred_at: timestamp, kind: unhandled|render|request, code: string, route: string, request_id: string|null}` only; ≤4 KiB. Accept only known monitoring route templates, no URL queries/payload/stack text; server constructs component `dashboard`, safe summary, owner-validated context and v1 Event. Same-origin JSON with matching Origin; no permissive CORS. Return 202 `{event_id, durability: persisted|logged}` only for those outcomes; return 503 on dropped, 422 invalid, 413 oversized. Browser sends at most 10 reports/minute/session and retains at most 20 in memory, retries once after 30 seconds and never reports telemetry-send failures to itself. Local reporting-failed state remains visible; these browser limits are engineering defaults, not an outage durability promise.

### 6. Origin identity and staging contract

Proposed configuration names: `MONITORING_ACCESS_TEAM_DOMAIN`, `MONITORING_ACCESS_AUD`, `MONITORING_OWNER_EMAIL`. All real values remain unset until rollout. Validate `Cf-Access-Jwt-Assertion` using an established RS256 JWT/JWK library (proposed `PyJWT[crypto]`, resolve/pin using UV during implementation), never Ghost HS256 signing helpers or custom cryptography. Require trusted signature, exact configured issuer `https://<team-domain>`, configured audience, required `exp/iat/email`, valid `nbf` when supplied and matching owner email. Engineering defaults: 30-second clock skew, 5-minute JWKS cache, bounded 5-second refresh once for an unknown key ID. Use only the configured team's `/cdn-cgi/access/certs`; token-provided key URLs and asserted-email headers are not authority. Invalid/missing tokens are 401; a verified different owner is 403; missing configuration or unavailable trusted keys is 503. No `APP_TOKEN` fallback.

For isolated smoke use a disposable synthetic issuer/audience/owner and RSA signing key/JWKS fixture, injected into the same verifier via explicit smoke-only configuration. A proposed `MONITORING_ACCESS_TEST_JWKS_FILE` override must be rejected outside smoke; no real team lookup or real credentials. Synthetic tests exercise the actual signature/claims verifier, not a Boolean auth bypass. Staging acceptance covers shell/assets/deep/API/telemetry and direct-origin requests, including valid, expired, unsigned, wrong issuer/audience/owner, key rotation, absent configuration and upstream HTML login responses. Real Access edge-session/routing tests remain a rollout gate. This is an integration specification, not fresh Cloudflare documentation or account verification.

### 7. Contract checks and completion limits

Implement runnable tests in the appropriate existing smoke suites for: one canonical assessment attempt → one referenced monitoring event; duplicate replay/conflicting ID; failed attempt then success retains failure; pre-job nullable references; exact 2-fail/2-success and 3-in-10-minute boundaries; due/lease +300s and absent-deadline unknown; idle versus stalled; PG down ≥2 cycles with synthetic alert attempt ≤60s; crash on both sides of ingest acknowledgement and Telegram barrier; 64 MiB aggregate/128 MiB reserve with gap reporting; old-detail preservation and size maintenance preserving canonical/unresolved state; pagination/time boundaries/late replay; JWT and private routing cases; telemetry recursion and dropped durability. Reuse the dated inventory's canonical fixtures rather than reimplement workflow behavior.

Documentation completion means these contracts and owner decisions are recorded, not that any implementation/acceptance check passed. `.2/.3` can close on that basis; event/API/monitor/UI/alert/staging work stays in its own Beads tasks. Production auth values, credentials, runtime drift inventory, real Access acceptance and rollout authorization remain blockers to rollout, not to synthetic staging implementation. No missing external observer or planned retrieval capability may be represented as healthy/implemented.

## Isolated verification checkpoint — 2026-10-23

Evidence is scoped to the feature worktree and isolated `epinews-smoke`, with synthetic providers/Telegram and the real smoke worker held. Beads retains exact commands, per-child results and remaining acceptance. No production rollout, commit or push occurred.

- Final backend build: **255 monitoring checks, 11 environment-specific skips, no failures**, plus **131 assessment/digest/memory/Buffer workflow checks, no skips/failures**. Later test-only additions separately verified actual worker thread death/stall, ENOSPC and configured Telegram failure/recovery; they are not included in the 255 total.
- Final UI: **26 Bun tests / 190 assertions**, strict TypeScript and Docker Vite build. Actual served assets `index-BcNm0m8G.js` / `index-CFVSLZHr.css` passed 60 private-route/auth checks, 72 loading/empty/partial/unavailable/error/recovery checks, 20 populated desktop/mobile routes, six-view native keyboard scrolling/poll preservation, exact history/count drill-downs and locally intercepted telemetry checks. Synthetic browser responses remain distinct from actual API comparisons.
- Actual MySQL, monitoring-API, origin and PostgreSQL outages qualified in **39.132 / 58.247 / 57.877 / 57.785 seconds**; first synthetic attempts followed qualification in **0.195 / 0.894 / 1.541 / 2.054 seconds**. PostgreSQL's 60 pending observations survived monitor recreation and replayed exactly once. These monitor-core checks preceded later producer/API changes; the monitor module remained unchanged.
- Real worker supervisor → JSONL → independent monitor checks: actual thread exit qualified in **90.073 seconds**, first attempt **0.362 seconds** later; blocked heartbeating work qualified **15.372 seconds** after recorded lease +300 seconds, first attempt **0.223 seconds** later. Missing-heartbeat detection includes the separate 65-second staleness rule and two observations; it is not the active-service 65-second outage bound. Actual tmpfs exhaustion reached ENOSPC/zero free bytes while preserving durable barriers; admission recovered after space was freed.
- Held-writer backup `6a03cc964d654dd39d537350a481b91c` restored and matched **35 PostgreSQL tables, 98 MySQL tables and nine file volumes**. Final-image restored backend/Ghost/monitor runtime verified existing identities, weekly draft and image bytes with **30/30 backend modules matching checkout**; 4,487 event IDs and 80 alert identities survived monitor restart. An explicitly synthetic uncertain barrier in the disposable clone survived restart with zero sender calls. UI/CD/browser runtime restore was not exercised.
- Retained final restore namespace: `epinews-smoke-monitoring-restore-bbd6b2341db6`, all five containers stopped. Its `_evidence` volume contains `runtime-result.json`, `module-sha256.json`, `backup-result.json`, and the synthetic uncertainty/sender audit. Original r1 and earlier evidence volumes remain preserved. Reproduction is `check_monitoring_acceptance.py runtime-restore` with explicit `MONITORING_SMOKE_VOLUME_PREFIX`, `MONITORING_BACKUP_ID`, `MONITORING_RESTORE_REQUIRE_SOURCE_PARITY=true` and `MONITORING_RESTORE_SYNTHETIC_UNCERTAINTY=true`.

**Owner revision after this checkpoint:** the owner removed the 30-day retention requirement. Age-based monitoring/log deletion, history floors and cursor expiry are removed; existing log/spool byte limits, pressure-gap accounting and durable alert barriers remain. The diagnostic age-policy blocker is superseded without disabling emergency stderr or unrelated operational logs. Earlier age-expiry test results above are historical evidence, not the current policy. Full `.21` acceptance, owner walkthrough `.22`, real Access edge configuration/acceptance and separately authorized production rollout remain outstanding.

Removal verification: rebuilt-image monitoring suite **266 checks, 13 environment-specific skips, no failures**; dedicated CD/native suite **22 checks, one backend-only skip, no failures**; **26 Bun tests / 190 assertions**, strict TypeScript and Docker UI build passed. Regressions preserve old SQLite/PG detail, membership, projections, conflicts, pending replay and uncertain barriers across maintenance/restart; year-old API cursors/telemetry and 400-day-old producer log segments remain valid within storage limits. Pressure eviction still records gaps. Rebuilt smoke backend/monitor/CD/UI and held worker use the updated code; retained actual article/image/assessment/weekly/Buffer correlations passed without canonical-data mutation. The desktop shell shows “No age-based expiry” and “Size-limited logs and spool”; the existing compact mobile shell hides sidebar policy copy but shows no former 30-day claim. No production rollout occurred.

## Phase 0 inventory — SehaRadar-8hr.1 (2026-10-22)

**Source-only inventory, not runtime acceptance.** Existing text above is preserved. The owner has separately authorized implementation and staging-first `epinews-smoke` testing; this child only inventories evidence and proposed checks. No containers, network/production calls or runtime tests were used for this inventory. Paths below are checkout evidence, not proof of installed versions. Test names refer to `tests/newsletter/` unless prefixed otherwise; existing checks are reusable fixtures, while **new** means a monitoring assertion/scenario still to implement. Neither category was executed here.

### Boundary / evidence / check matrix

| Component and originating boundary | Canonical evidence and present gap | Correlation identity | Proposed success / failure check |
| --- | --- | --- | --- |
| Watch synchronization, including failures before a source/job exists: `services.sync_sources`, `cd_request` | CD watch detail owns `paused`; `newsletter_sources` owns synchronized state, `newsletter_state.last_sync/sync_error` the last pass. List/detail/auth/parse failures can leave only overwritten errors or warnings; no complete occurrence ledger. | Watch UUID when known; otherwise synchronization operation ID **new**, service instance and CD request reference; job nullable. | Reuse `test_articles.py`, `test_backend.py`: detail overrides abbreviated list, successful pass creates eligible work; inject list/detail 401/timeout/malformed JSON before insertion. **New:** each failed boundary retains an occurrence after the next success. |
| Discovery/listing archive: `articles.sync_articles` → `render_page(mode='discover')` | `newsletter_captures`, `newsletter_baseline_articles`, source `discovery_checked_at/last_discovery/discovery_failed/capture_cursor`; listing snapshot is not an article capture. Current errors do not preserve all failed discovery/history attempts. | Source UUID + listing snapshot/capture ID; discovery operation ID **new**; article URL/hash only when discovered. | `test_articles.py`, `check_article_render.py`: baseline creates no jobs, later new URL deduplicates; failed history plus successful discovery remain distinct; invalid links/render failure retain no partial discovery writes. **New:** failures survive recovery without a job. |
| Article acquisition/extraction and date: `deployment/epinews_render.py` fetch/browser/parse → `articles.render_page` → `worker.process_one` | Saved `newsletter_jobs.raw_content`, article/capture timestamps, source URL/title/date and `newsletter_events.capture_saved`; renderer failure codes distinguish restricted/session/no-article/report-not-ready/timeout/network/unsupported. No complete render sub-attempt/date-provenance ledger. | Source/job/snapshot/article URL, worker claim/attempt; renderer operation ID **new**, including requests without jobs. | `check_acquisition_render.py`, `check_article_render.py`, `test_acquisition.py`: browser/HTTP capture persists before generation; empty/malformed/restricted/timeout fails without fabricated capture. **New:** retain individual fallback failures even if final acquisition succeeds. |
| Automatic freshness and route selection: `worker.process_one`, `services.require_fresh_source` | Job `assessment_policy`, `source_published_at`, events and source activation timestamp. Source-policy worker explicitly holds missing dates; shared freshness helper alone substitutes today for missing dates, so observe the caller's actual policy. | Job + saved capture + policy; generation attempt and event ID. | `test_source_worker.py`, `test_freshness.py`, `check_source_editorial_real.py`: inclusive fresh date proceeds; stale excludes, missing/future hold; no `llm_started` before eligibility. Fast-track bypass must not appear as a freshness pass. |
| Current source Jev: `source_assessment._freeze/assess/finish_assessment/fail_assessment/recover_assessments` | `newsletter_source_assessments` frozen source/preferences/model/policy/hashes; **already canonical append-only** `newsletter_source_assessment_attempts` includes failed provider/validation/lease and superseded outcomes plus bounded diagnostics. Reuse, do not duplicate Jev result bodies. | Assessment ID + attempt (composite key), request UUID, job, capture/input hashes; provider request ID when returned. | `test_source_assessment.py` (including `test_process_persists_transport_failure_then_success_with_no_generation`), `test_source_publication.py`: eligible/excluded/withheld/inconclusive; null confidence, HTTP/parse/transport failure then success; independent uncertainty budget, stale-token fencing and exact assessment-bound delivery. **New:** reference each canonical attempt once in monitoring. |
| Active preference evidence: `preferences.preference_context` and `editorial_memory.process_editorial_memory/_repair_artifact` | `newsletter_feedback_events`; `newsletter_editorial_memory_runs/versions/state`; frozen assessment `preferences` cutoff/version/event IDs. Published DB memory is authoritative; artifact error is separate. Run error/attempt counters are mutable and can reset after successful batches. | Feedback event/story; memory run/version/input event IDs/cursor; assessment ID + cutoff. | `test_preferences.py`, `test_editorial_memory.py`, `check_editorial_memory_real.py`: freeze published memory, fallback examples or neutral, self-evidence exclusion; inject provider/artifact-write failure, retain last valid version. **New:** each batch/repair failure persists after recovery; retrieval/index rows stay not implemented. |
| Arabic generation/claim recovery: `services.generate_story` → fenced `worker.process_one/recover_claims` | `newsletter_jobs` attempt/lease/retry state, immutable `newsletter_stories`, job `newsletter_events` (`generation_*`, `llm_started`, publication intent). Safe coarse error details exist; prompt hash and full duration/handled-failure taxonomy are not universally recorded. | Job + generation attempt + event ID; claim token as internal fence, story/revision and configured model/prompt reference when available. | `test_backend.py`, `test_source_worker.py`, `test_fast_track.py`: one atomic story/intent, two generation attempts; invalid response/timeout/save conflict/expired lease preserve earlier evidence and never overwrite a story. **New:** failure occurrence survives cleared job error. |
| Ghost initial delivery/reconciliation: `publication.process_publication/request/lookup/finish` | `newsletter_publications` integration/Ghost identity, intended `ghost_status`, revisions, `delivered_at`, `mutation_pending`; publication events. Acknowledged delivery is not a current Ghost status observation. | Story/job + integration UUID + revision/attempt + Ghost post ID. | `test_publication.py`, `test_source_publication.py`, `check_fast_track_real.py`: deliver intended draft/public post once; lost response reconciles, absence after uncertain write never recreates. **New:** failed verification marks current Ghost state stale/unknown despite delivery acknowledgement. |
| Human publish/delete and feedback: `draft_actions.perform`, `feedback.py`, `telegram_feedback.py`, Ghost `feedback-bridge-v1.cjs` | `newsletter_draft_actions`, `newsletter_feedback_events`, legacy `newsletter_telegram_publications`; verified Ghost post/Page reads own external outcome. Observe existing actions only; dashboard cannot invoke them. | Ghost post + action/event ID; staff identity or Telegram callback/bot/chat/message provenance; story mapping if present. | `check_draft_actions_real.py`, `check_telegram_publish_real.py`, `test_coverage_feedback.py`: first accepted action wins; conflict, timeout, delete/Page reconciliation and replay preserve identity/content. **New:** later human unpublish/delete is distinct from original delivery, without mutation by monitoring. |
| Source image capture and initial upload: renderer `fetch_source_image`, `articles.render_page`, `publication.prepare_image/upload_image` | Job saved image bytes/MIME/source URL and `image_policy`; publication saved upload/rejection/checkpoints. Optional renderer/decoder failures may collapse to NULL and publication warnings: NULL cannot distinguish missing from rejected without new boundary evidence. | Job/capture + policy + image digest **derived from saved bytes**, publication/story/integration ID and upload operation ID **new**. | `test_images.py`, `test_articles.py`, `check_article_images_real.py`: valid source photo accompanies draft; corrupt/oversize/failed upload does not invalidate text or discard identity. **New:** capture rejection/missing/upload failure have distinct retained outcomes. |
| Deferred AI/reply-image association: `publication.process_published_image` | Publication `generated_image/image_mime/image_url/image_attempted/image_completed/image_mutation_pending/source_image_rejected` plus saved receipt metadata for uploads. Terminal completion is not proof of an image; optional provider failures may be log-only. | Story/job + image policy/digest/URL + Ghost ID/updated_at; receipt key for uploads; attempt/verification operation IDs **new**. | `test_images.py`, `test_fast_track_images.py`: source-first permits one deferred AI attempt only after publication; upload policy never calls AI; preserve editor image/removal/unpublish/delete. Lost image PUT never repeats. **New:** read Ghost feature image/caption/credit against saved identity and record verification time, including unknown all-NULL historical removals. |
| Native Telegram pre-job intake: `deployment/hermes-seha-voting/__init__.py` `Voting.source/source_tick/allowed` | Profile `seha-voting/messages.sqlite3`: `source_messages/source_intake/source_replies`; document file/text/title and rejection/deferred state survive restart. Membership checks and ignored edits/bots can return without a durable occurrence; no PostgreSQL job is required. | Bot/chat/message + normalized URL when available + actor; file identity; nullable submission/job. | `test_hermes_voting.py`, `check_fast_track_native.py`: new human `#source` URL or UTF-8 `.md/.txt` saves intake; edited/bot/wrong-chat/membership failure, invalid/download-failed document and backend rejection create no fabricated job. **New:** technical membership/download/API failures distinguished from intentional ignore, with bounded metadata only. |
| Telegram URL acquisition and supplied-text recovery: `fast_track.submit/items`, `worker.fast_track_loop/fail_acquisition` | Append-only `newsletter_fast_track`; job acquisition policy/phase/cumulative and cycle attempts; `newsletter_events` acquisition failures/recovery/capture. `newsletter_acquisition_recoveries` records explicit operator recovery, **not** supplied-text recovery; the latter uses fresh submission provenance + `acquisition_recovery_requested/capture_saved` events. | Submission ID + bot/chat/message/normalized URL → job; acquisition attempt; operator request UUID only for operator recovery. | `test_acquisition.py`, `test_fast_track.py` (`test_supplied_text_recovers_failed_and_retired_acquisition_preserving_history`, concurrency/fencing check): acquire then generate; supplied capture avoids fetch; safe recovery retains old failures and identity. Reject capture/generation/story/claim/conflicting text without resetting; replay is idempotent. |
| Telegram reply receipt: `Voting.image/image_tick` → `fast_track.submit_image` | SQLite `image_intake/source_replies` → append-only PG `newsletter_fast_track_images` → saved job bytes/policy → publication checkpoints. `accepted/preserved` proves receipt only; SQLite `done` is not association. | Bot/chat/image message + source document message, source submission ID, job, SHA-256/MIME, then story/Ghost ID. | `test_fast_track_images.py`, `test_hermes_voting.py`, `check_reply_image_proxy.py`: eligible document reply saves identical bytes/caption/credit and replays; reject wrong/ambiguous/terminal target, mismatched MIME/oversize/conflict. **New:** end-to-end receipt-to-Ghost read verification, not a receipt-only success assertion. |
| Telegram cards/status sends and task/poll lifecycle: plugin `Voting.announcement_tick/announcement/source_deliver`, native supervised task registration; backend announcement claim/receipt | `newsletter_telegram_announcements` + SQLite `outbound/cards/source_replies`; send tokens/message IDs/receipts/uncertainty. Successful announcement polls/logs do not prove Telegram native polling or every task branch is progressing. | Ghost post/story + bot/chat + claim token/message ID; source-reply message/URL/phase; profile/task instance **new**. | `test_telegram_announcements.py`, `test_hermes_voting.py`, `check_telegram_announcements_real.py`, `check_fast_track_native.py`: durable send/ack and reconnect/unload; definite failure/backoff, lost response held without blind resend. **New:** separate native receive, announcement, intake and reply task last-pass/useful-progress observations. |
| Buffer X: `buffer_x.activate/process_buffer_x/record_result` | `newsletter_buffer_x_state/outbox`: immutable activation/channel/payload/Buffer ID, reasons, attempts, create barrier and checked/submitted/sent times. Accepted/submitted is not confirmed `sent`; current row is not a complete failure history. | Story → publication integration/Ghost post; frozen channel + Buffer post ID; create/claim attempt. | `test_buffer_x.py`, `check_buffer_x_real.py` with synthetic Buffer: baseline/legacy exclusions preserved; newly public delivered news waits for image, submits once and reconciles sent. Disconnected channel, invalid image, changed payload, rejection/lost create remain failed/held; **new** occurrence history survives later reconciliation. |
| Weekly issue scheduling/read/model/write/refresh: `digest.scheduled_digest/build_digest/refresh_digest` | `newsletter_digests` week/system, integration/Ghost IDs, frozen `selection_inputs`, managed sections/revision/pending update/barrier. Mutable error/attempt/update fields and warnings do not retain every failed run/read. | Digest ID + week_start/epi_system + revision/integration/Ghost ID; selected story references; scheduled-run ID **new**. | `test_digest.py`, `check_digest_revision.py`: full edited published selection, late update preserves native content and one identity; failed Ghost reads, 409/lost update and model failure retain snapshots/barriers. **New:** distinguish empty eligible week from dependency failure and not-due schedule; re-inventory deployed digest before asserting checkout-only behavior. |
| API, including auth/validation/pre-job errors: `app.authorize`, exception handlers, Telegram scoped routers and nginx boundary | Existing 401/403/409/422/502/503 responses and service/proxy logs; `/health` checks PG `SELECT 1` only. No general durable request occurrence or request-ID middleware in inspected `app.py`; `newsletter_events` requires a job. | Request/operation ID **new**, route template/method/status + instance; source/job optional. Never record credentials/payloads/query keys. | Reuse route checks in `test_backend.py`, `test_fast_track.py`, `test_staff_retirement.py`: valid private reads and expected rejections. **New:** inject handled service/DB/validation/auth and unhandled exceptions before jobs; each technical occurrence stays searchable, redacted and correlated after recovery. |
| Worker independent loops and shared main pass: `worker.main`, source-assessment/fast-track/publication/legacy-assessment/Buffer threads | Job/outbox progress and warnings exist; no durable per-loop heartbeat/pass/progress contract. Main thread serializes synchronization → automatic jobs → memory → digest; publication thread also runs images. Container running does not prove these branches are alive. | Service instance/version + loop/operation ID **new**; canonical work ID when useful progress exists. | Reuse loop wiring checks in `test_source_worker.py`, `test_buffer_x.py`. **New smoke:** kill one thread, stall a live loop with eligible work, keep queue idle, and block synchronization; detect each affected loop against approved deadlines without false idle/not-due failures. |
| PostgreSQL, Ghost MySQL and mounted storage: `db.connect`, Ghost DB/content and memory mounts in Compose | PG owns pipeline evidence; MySQL/Ghost content own edited posts/settings/media. `/health` and Compose healthchecks cover only their defined probes; no persisted capacity/write/spool health history. | Dependency/volume identifier + host/service/check instance and stable observation ID **new**; no mandatory article. | **New smoke:** separate PG and MySQL read/connect probes; stop each independently, inject fixture-volume write denial/capacity pressure, then verify recovery and exact evidence persistence after recreation. Healthy PG must not imply healthy MySQL/media. Use disposable smoke data only. |
| Browser, Ghost, nginx/origin/tunnel and public reader: renderer browser boundary; `deployment/nginx.conf`; `public-web/lib/{routing,ghost}.ts` | Renderer results/errors, origin/proxy logs and reader no-store 503 behavior; content API/read/media outcome differs from static `ASSETS` success. No consolidated durable origin/edge/browser observation model. | Probe operation/time/vantage + component, safe path/status; renderer request/job if known; reader deployment/request reference when available. | `check_browser.py`, `check_browser_kernel.py`, `check_changedetection_proxy.py`, `public-web/lib/{routing,ghost}.test.ts`: useful render and published page/media; inject browser disconnect, Ghost/API error, malformed content and origin fetch rejection. **New smoke:** independently interrupt origin versus edge and show reader static success cannot establish origin health. |
| Dashboard/private access/frontend telemetry (not implemented): proposed shell/read API/telemetry boundary | No monitoring UI/API/event store, owner session, incident/alert implementation or telemetry sink found in inspected active paths. Archival `frontend/` is not a reusable deployed dashboard. | Browser session/request + read slice/filter/time range; stable telemetry occurrence ID **new**, job optional. | **New smoke/browser:** authenticated read works, anonymous/expired/direct-origin access fails; failed poll/render/unhandled exception displays stale/partial state and bounded telemetry. Sink outage must not recurse; verify no workflow mutations/general token in assets and private-route reader bypass. |
| Independent monitor, alert delivery, replay and cleanup (not implemented) | Proposed persistent SQLite spool/PG ingest/incident projection/alert outbox have no current canonical records. Existing Telegram card outboxes are workflow evidence, not a monitoring alert outbox. External host-loss observer remains unplaced/unverified. | Stable observation/event + incident transition + alert/send attempt IDs **new**; occurrence versus ingestion time, observer/vantage and gap interval. | **New smoke:** healthy checks then PG/API outage for two cycles, persist/attempt alert without PG, crash/replay before/after ingest ack and Telegram send; exactly-once ingest, held uncertain sends. Seed 30-day detail/unresolved states, force cap/disk pressure, recreate and verify bounded history/gaps. External observer must separately demonstrate host-loss detection. |

### Runnable-check handoff and limits

- Existing Python suites are runnable with the repository's documented explicit `epinews-smoke` helper: `smoke run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" backend sh -c 'unset ASSESSMENT_ENABLED; TEST_DATABASE_URL="$DATABASE_URL" python -m unittest discover -s /checks -p "test_source_assessment.py" -v'` (substitute the matrix suite). Use the documented renderer/browser/native-helper image and fixture prerequisites for their checks, not the backend image indiscriminately. Reader fixtures use `bun run test` in `public-web/` within its documented isolated Docker test setup. These are handoff commands, not commands executed in this child; verify retained volume attachments and hold the smoke worker before any later SQL fixture run. `check_*_real.py` fixtures can write smoke Ghost/application data and require their documented setup; never point them at production. New scenarios above are concrete acceptance inputs/outputs, not claims that missing monitoring tests already exist.
- Current code's independent cadences are source discovery (configuration, failed-discovery retry after an hour), worker sleep `POLL_INTERVAL_SECONDS`, fast-track thread `min(interval, 2)`, source/legacy assessment, publication/images and Buffer at the worker interval, native plugin supervised task, memory batches on main passes, and weekly day/hourly-refresh rules. These are scheduling facts, **not approved monitoring detection/stall deadlines**. Lock contention/not-due/disabled/model-unconfigured/paused/idle queues require distinct non-failure states; retain any earlier incident until confirming recovery evidence exists.
- Automatic `source-editorial-v1` has no classifier/duplicate-embedding/post-generation significance stage. Fast-track `telegram-source-v1` skips automatic watch discovery, freshness and Jev; supplied text additionally skips browser/HTTP acquisition. Native reply-image receipt and later image/weekly/Buffer/card branches are independent, not fabricated serial passes. Legacy NULL-policy jobs, `newsletter_assessments/newsletter_assessment_evaluations`, classifier/significance and old social records retain historical labels; do not reactivate retired instrumentation or abandoned duplicate embeddings.
- Runtime capability evidence is **recorded, not refreshed**: `deployment/FAYAALINK.md` sections “Telegram reply images”, “Supplied-text acquisition recovery”, “Production Telegram attachments” and Cloudflare-reader deployment records, plus `AGENTS.md`, describe deployed behavior. The reply-image record explicitly preserves old runtime `digest.py` and old `db.py` plus additive receipt DDL; checkout `first_published_at` initializer/digest logic is not proof of deployed capability. Historical human reply receipt/eventual Ghost association and reader capacity/visual/authenticated-flow limitations remain as recorded. Re-inventory installed module/plugin/schema/configuration/reader versions only in a separately authorized runtime step; no current uptime, data counts, live-provider quality or completeness of historical errors is asserted here.
- Remaining contracts belong to `.2/.3`: Overnight interval; owner auth/private route/assets; alert destination/thresholds and numeric per-component detection/stall deadlines; spool caps/reserve/overflow/replay/cleanup; external observer placement/transport; preference retrieval readiness. None blocks this source inventory's completion, but all applicable contracts and new checks block implementation/rollout acceptance. No separate planning file was created.

## Final first-release acceptance — 2026-10-23

This checkpoint supersedes earlier incomplete-acceptance handoffs, not their historical observations. The owner accepted the persisted-record daily-question walkthrough and [rollout/rollback handoff](dashboard-handoff.md), explicitly permitting the unavailable integrations and deferred screenshots recorded above. No production calls, deployment, commit or push occurred.

**Candidate:** backend/monitor/held-worker image `sha256:15733eead617ff48516addf96661e91896f18119a2ad9f844355d5ea0eea9058`; all 30 newsletter modules match the checkout. Served UI JavaScript is `index-hLRrRaSD.js`. Standalone smoke retains prefix `epinews-smoke-monitoring-8hr-20261022-r1`; the worker is Created/held and the normal Mac stack is stopped.

### Storage-pressure defect found and verified fixed

The final fault run exposed SQLite fragmentation: clearing event envelopes left approximately 14 MiB unused inside live event-table pages, so the allocation gate rejected new observations despite reclaimable space. `_room()` now losslessly repacks exact empty-envelope rows in bounded batches before any lossy eviction. A persisted sweep boundary prevents incomplete reclamation from prematurely dropping unacknowledged outage evidence. Event IDs, digests, flags, memberships, conflicts and uncertainty barriers are preserved; no age-based expiry or budget increase was introduced.

The regression reproduces the real 6,016-page cap, verifies pending replay, exact tombstone preservation, rollback and restart. Earlier failed smoke runs lost four unacknowledged envelopes under the old pressure behavior; their `blocked=2` gap records remain unchanged in original and restored state, with no fabricated PostgreSQL events. Successful final-run replay does not repair or conceal those historical losses.

### Final-image fault and persistence results

| Independent outage | Detection | Qualification → first alert attempt |
| --- | ---: | ---: |
| MySQL | 49.803 s | 0.524739 s |
| Backend / monitoring API | 58.397 s | 1.404926 s |
| UI / origin | 57.974 s | 2.042916 s |
| PostgreSQL | 56.540 s | 2.877461 s |

All four passed recovery alerts and opening deduplication. During PostgreSQL loss, **53 new pending events** survived monitor recreation and replayed exactly once; original admission-drop counters did not increase during the final run. Existing worker-death, heartbeating-stall, crash-boundary, ENOSPC and sustained-cap checks remain separately scoped evidence.

Fresh held-writer backup **`390e2f04b3d04045957f290146e10e34`** verified 35 PostgreSQL tables, 98 MySQL tables and nine file-volume snapshots. Current-image runtime restore **`epinews-smoke-monitoring-restore-f7ad9a4fe0b7`** verified authenticated API/Ghost/media reads, anonymous/expired denial, all-module parity, **22,052 event IDs / 138 alert identities**, and monitor restart. A synthetic uncertain send retained its identity across two scheduler starts with **zero resend attempts**. All 28 non-monitoring PG tables, 98 MySQL tables and 273 non-log Ghost content entries remained unchanged. UI/CD/browser clone runtime was not exercised; their included persistent file snapshots were compared exactly. Restore containers are stopped and their evidence retained.

Evidence locations:
- `epinews-smoke-monitoring-8hr-20261022-r1_smoke_state:/home/epinews/monitoring-backup/390e2f04b3d04045957f290146e10e34/`
- `epinews-smoke-monitoring-restore-f7ad9a4fe0b7_evidence:/runtime-result.json`

### Regression and browser checks

- Final built-image discovery: **267 tests, 246 passed / 21 environment skips / no failures**. The eight PostgreSQL monitor tests were then rerun with `MONITOR_TEST_DATABASE_URL` in disposable schemas: **8/8 passed**, leaving **254 passed / 13 environment skips** across the discovered tests. All 28 canonical public tables (105 rows) matched before/after that rerun; no test schemas remained.
- Dedicated tmpfs `test_monitor`: **99 tests, 90 passed / 9 skipped**, including the new pressure regression, actual ENOSPC, sustained cap and no-age checks. This overlaps the discovery run and is not an additional unique-test total.
- `check_monitoring_service_acceptance.py`: **10 fault/recovery cycles, 86 synthetic HTTP calls, 20 synthetic notifications**, verifying Ghost/CD malformed/unavailable outcomes, useful-render validation via a test adapter, and independent origin/page/media recovery. It does not establish Chromium rendering, real reader content validity or native polling.
- Browser auth/screens/interactions/filters/history/evidence/semantics/matrix/telemetry phases completed **374 assertions**; final projections/keyboard/states/episode recheck completed **71 assertions**. Actual API checks and browser-local synthetic states remain distinct. The latest recovered PG episode `f7e077e5-b434-4def-8c3b-c8c89e2d3ff4` exposes its original failures, recovery and both transport attempts/results. Earlier missing transport detail remains visible as a historical gap. Screenshot capture timed out; the owner explicitly deferred it.

Reproduction from this worktree (standalone Compose, explicit prefix, synthetic transports only):

```sh
export MONITORING_SMOKE_VOLUME_PREFIX=epinews-smoke-monitoring-8hr-20261022-r1
uv run --no-project --python 3.12 python tests/newsletter/check_monitoring_acceptance.py preflight
uv run --no-project --python 3.12 python tests/newsletter/check_monitoring_acceptance.py faults
uv run --no-project --python 3.12 python tests/newsletter/check_monitoring_acceptance.py persistence
# Use the NEW backup_id emitted above; do not overwrite retained restore evidence.
MONITORING_BACKUP_ID=REPLACE_WITH_NEW_BACKUP_ID MONITORING_RESTORE_REQUIRE_SOURCE_PARITY=true MONITORING_RESTORE_SYNTHETIC_UNCERTAINTY=true \
  uv run --no-project --python 3.12 python tests/newsletter/check_monitoring_acceptance.py runtime-restore
docker exec -e PYTHONPATH=/app:/workspace/tests/newsletter -e PYTHONDONTWRITEBYTECODE=1 epinews-smoke-backend-1 sh -c \
  'TEST_DATABASE_URL="$DATABASE_URL" MONITOR_TEST_DATABASE_URL="$DATABASE_URL" python -m unittest discover -s /workspace/tests/newsletter -p "test_monitor*.py" -v'
```

Fault/backup commands change scoped smoke service state and require an adequate outer timeout (the final run used 900,000 ms). `verify` writes monitoring observations; these are not read-only commands. Retain existing evidence and keep the real smoke worker held. Production Access, credentials, real destination/probes and actual edge/session verification remain separately authorized rollout work, detailed in the handoff.
