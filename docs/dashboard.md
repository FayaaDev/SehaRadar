# Operations Monitoring Dashboard — Proposal

## Status and scope

**Proposal only.** This document records the agreed product direction. It does not authorize implementation, schema migrations, deployment, production calls, worker changes, or publication actions.

This document is the monitoring product/contracts authority; `.beads/` owns tasks, dependencies and verification evidence. No separate planning document is required. This revision updates the plan only.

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

Record every failure; notify selectively. **Immediate** means enqueue the alert as soon as an incident meets the alert policy, without waiting for a daily summary. Proposed healthy-path acceptance target: a Telegram delivery attempt within 60 seconds of qualification. Detection time and transport outages must be shown separately.

Initial proposed policy, with repeat counts/time thresholds finalized before implementation:

| Condition | Alert behavior |
| --- | --- |
| Backend/database unavailable, unexpectedly dead worker loop, or monitoring outage | Immediate once detected |
| Uncertain Ghost write or Telegram send requiring reconciliation | Immediate; include the uncertainty and affected scope |
| Terminal/exhausted article processing or failed weekly issue creation/refresh | Immediate when terminal or operationally overdue |
| Repeated source, provider, retrieval/indexing or image failures | Alert immediately when the agreed repetition/duration threshold is met |
| Expected source-health/preference decision, freshness exclusion, paused source, or isolated transient failure with retry available | Record and display; no immediate alert by default |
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

Use a focused React/Vite frontend over the existing Python backend and PostgreSQL references. Build with Bun; proposed static hosting is within the existing Docker deployment, subject to the private route decision. No backend rewrite, streaming bus, separate analytics store or general observability platform is required.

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

Before implementation choose and document spool byte/age caps, cleanup cadence, disk reserve and overflow behavior. Bound payloads and report dropped counts/coverage intervals when limits are reached; never silently claim complete history. Spool health and replay lag must be visible. Keep structured logs as independent diagnostic evidence; do not introduce a second general-purpose event platform.

Observe availability outside the process being monitored: a crashed worker cannot report its own death. The monitor must detect missing heartbeats, failed checks and an unavailable monitoring API. The UI must display stale data rather than a cached green status.

A monitor on the application host cannot detect/report total host, storage or network loss reliably. An **external observer** must check the host/public reader/private monitoring reachability as appropriate and notify independently. Its location, credentials, transport and deployment require a separate decision/authorization; no such observer is assumed deployed. Show host-wide detection as uncovered until verified, including public-reader success masking an origin outage.

Capture browser failures through a bounded telemetry endpoint. If that endpoint is unavailable, show a local failure state and use bounded reporting/retry; avoid recursive error-reporting loops. Logs and independent checks remain necessary when the entire dashboard is unreachable.

### Retention

- Keep detailed operational events, frontend telemetry, monitoring logs, resolved incident history and alert-delivery detail for **30 days**.
- Retain minimal state/references for unresolved incidents and pending/uncertain alerts until resolved, even when the first occurrence is older than 30 days. Clearly indicate expired occurrence detail.
- Apply cleanup to monitoring-owned data only. Do not delete source captures, immutable assessment evidence, publication markers, uncertain-write barriers, or other canonical application records under this policy.
- History before monitoring activation or after detail expiry must be labeled unavailable; do not fabricate past events from current state.
- Test scheduled cleanup and bounded storage, including any independent log spool.
- Apply the same 30-day detail policy to the SQLite spool and replayed copies; retain only minimal unresolved/uncertain state beyond it. Pending replay does not justify unbounded storage. Overflow and disk exhaustion must leave durable gap counters where storage permits and independent diagnostic output.

## Access and backend API

Provide one private owner-authenticated, read-only interface over the existing backend, separate from Ghost editing and retired staff workspaces. Use a dedicated owner session or identity-validated edge access, with backend verification; select the concrete mechanism before implementation. No general `APP_TOKEN`, operator token, database credentials or alert credentials may enter browser code/storage, URLs or responses. Read API credentials must not authorize workflow mutations; the browser never connects directly to PostgreSQL or the SQLite spool.

Route contract (private prefix/hostname still a decision): serve only the owner shell/assets and monitoring read API behind that boundary, forwarding only these routes to the origin. The public reader Worker must explicitly exclude/pass through the private prefix, including deep links, API and telemetry; never render it as public Ghost content. Apply owner authorization at the origin too, prevent public/cache reuse of private responses, and verify anonymous, expired-session, direct-origin and edge access. Do not revive retired `/admin` or staff-workspace routes or expose other operator APIs through this boundary. Until route/auth tests pass, private hosting is unapproved and unverified.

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
- Re-inventory source/runtime preference mechanisms and coordinate the retrieval transition without treating its design or rollout as implemented.
- Resolve private edge/origin routing and independent observer placement; approve numeric health/polling, outage and spool limits before implementation.

### Phase 1 — collection and read API

- Add missing durable events, failed source-assessment/provider evidence and task health observations.
- Normalize existing records without rewriting history or duplicating canonical Jev results.
- Add the independent Python monitor/persistent SQLite spool, structured boundary logs, idempotent replay, gap detection, retention and paginated read endpoints.

### Phase 2 — dashboard

- Deliver services and incidents first against the initial read API; label incomplete coverage. Complete overview, sources and job details as their instrumentation lands. Final acceptance still requires every coverage component.
- Build the five read-only screens, English explanations and expandable technical details.
- Apply the UI stack and visual priorities above, including URL-backed filters and polling freshness indicators.
- Validate actual API counts, overnight boundaries, source state and article timelines.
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

1. The owner can answer the three daily questions from real persisted records, in English, with explicit interval/timezone and data freshness.
2. Every coverage-table component has a documented observation point and runnable success/failure check. Pre-job discovery failures, handled errors, optional image failures, API exceptions and frontend exceptions are included.
3. A failure remains inspectable after retry/success, with separate attempt history and recovery evidence. Missing historical coverage is labeled.
4. Expected exclusions are distinguishable from technical faults, holds and uncertain operations; intentionally skipped stages are represented accurately.
5. Kill a worker, stall a heartbeating loop with eligible work, stop PostgreSQL, stop the monitoring API and interrupt origin connectivity separately. Measure each detection time against its agreed cadence/tolerance; verify stale/unknown UI state rather than cached green. Exercise total-host loss from the external observer before claiming host-wide coverage.
6. Source, request/pre-job, job, assessment/preference, Ghost, image receipt/association, weekly, Buffer and Telegram events correlate correctly without mandatory job IDs. Verify delivery acknowledgement is not displayed as current Ghost publication, `image_completed`/accepted receipt is not image success, and Buffer acceptance is not confirmed X send.
7. Jev preference mechanisms are labeled truthfully; planned embedding retrieval is not shown as active, and no duplicate-embedding feature is introduced.
8. Measure qualification → durable enqueue → first Telegram attempt, meeting the proposed ≤60-second healthy-path target once approved. During a PostgreSQL outage spanning at least two check cycles, the independent monitor still persists observations and attempts the outage alert; restoration replays each stable ID exactly once. Transient non-qualifying failures remain recorded without notifications.
9. Repeated incidents do not flood Telegram; escalation/recovery and restart behavior preserve delivery identities, including uncertain sends and alert-transport failures.
10. Single-owner edge and direct-origin access tests reject anonymous/expired credentials and workflow mutations; inspect built assets/network/storage for absent general `APP_TOKEN`. Verify redaction, pagination, polling freshness, loading/empty/error/partial states and keyboard usability at desktop/mobile widths, with all table data reachable.
11. Events, active incidents, spool entries and alert identities survive backend/database/monitor recreation and backup/restore. Crash after spool persistence, after PostgreSQL ingest but before spool acknowledgement, and around Telegram send; verify no lost acknowledged events, duplicate ingests or blind uncertain-send retries. Seed detail older/newer than 30 days plus unresolved state; run cleanup and confirm only monitoring detail expires. Force spool cap/disk-pressure and replay-backlog cases; measure bounded bytes, visible gaps and recovery without changing canonical application evidence.
12. Monitoring cannot retry jobs, change decisions, pause sources, alter Ghost content or modify delivery barriers. Tests and deployment preserve existing pipeline behavior.

## Remaining implementation decisions

- Exact Overnight interval; proposed timezone is the configured app timezone.
- Repetition/duration thresholds and overdue-task tolerances for each alert category.
- Private Telegram destination and credentials; use a destination explicitly approved by the owner rather than assuming an existing group is appropriate.
- Owner authentication, private URL and static-asset hosting within the existing deployment; compatible package versions, visual preset and icon choice within the selected UI stack.
- Numeric polling/check cadence, stale/stall tolerances and maximum detection delay per component; SQLite spool byte/age caps, disk reserve, overflow policy and cleanup/replay cadence.
- External observer location, independent alert path and authorization for host-wide monitoring; same-host SQLite cannot supply this coverage.
- Integration contract and readiness of the separately planned Jev preference retrieval system.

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
