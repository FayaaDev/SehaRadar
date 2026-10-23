# Monitoring frontend

Read-only React/Vite UI mounted at `/monitoring/`, using same-origin
`/monitoring/api`. React Router owns navigation; URL parameters own filters and
cursor pages; TanStack Query polls every 15 seconds without automatic retries.
There are no browser tokens, storage credentials, workflow controls or mock API
fallbacks. Origin authentication and private static/API routing belong to the
coordinator. The dev server is not an authentication boundary.

## Dashboard foundation

Uses https://github.com/shadcndashboard/shadcndashboard pinned to
`386235c3199168fa743db593d7acf014a40f1ca1`: inset sidebar/header composition,
responsive mobile sheet, Lyra theme tokens and component styles, and vendored
shadcn/Base UI primitives in `src/components/ui/`. `components.json` records the
upstream `base-nova` component configuration; `index.html` activates Lyra, as in
the upstream application. Source paths, local adaptations and MIT notices are
retained in `LICENSES.md` and emitted with the build.

The application keeps its system fonts, light monitoring workspace, original
routes and API data. Dashboard demo applications/data are not imported. The
sidebar collapses on desktop, opens as a modal sheet below 768px, and closes
after mobile navigation. Native details retain their polling state; table
scrolling remains in the named keyboard-accessible outer region.

Migration verification (2026-10-23): user explicitly skipped staging. Local Bun
1.4.0 checks passed **27 tests / 205 assertions**, strict TypeScript and the Vite
production build. The build emits a size advisory for the 564.11 kB main JS
chunk (178.03 kB gzip). Docker was unavailable, so no Docker checks ran.

Ego checked the built bundle against a disposable loopback-only Bun fixture
server, with synthetic records and no backend credentials or persistent data:
all five main routes plus incident/source/job detail at 1440×1000 and 390×844;
no document overflow, failed rendering or lost named table scroll regions.
Desktop collapse/navigation, five 44px mobile navigation targets, mobile
selection/dismissal/Escape, keyboard table scrolling, filter apply/clear and
read-error recovery passed. Overview screenshots at both widths and the mobile
drawer were visually inspected. This is local synthetic UI verification, not
staging integration or production acceptance. The temporary server and browser
task were stopped afterward. Existing broader acceptance items below remain.

## Isolated build and tests

Run from this directory. The mount contains only frontend source and generated
dependencies/build output; no application data or environment files are mounted.

```sh
docker run --rm \
  --label com.docker.compose.project=epinews-smoke \
  --label com.docker.compose.service=monitoring-web-check \
  -v "$PWD:/app" -w /app oven/bun:1.4.0 \
  sh -c 'bun install --frozen-lockfile && bun test && bun run build'
```

Serve `dist/` through the authenticated staging origin. Static assets use the
`/monitoring/` base; all deep links require the authenticated SPA fallback. API
routes must precede that fallback and never return the SPA. `LICENSES.md` is
retained in source and emitted into `dist/`. Bun's lockfile pins the tested
dependency graph. Normal local services and the smoke worker are not required
for this frontend check.

## Normal-browser local entry

The standalone smoke Compose has an optional `local-entry` profile. It publishes
only `127.0.0.1:19082` and supplies a freshly signed synthetic owner assertion to
the existing protected origin. Open `http://localhost:19082/monitoring/` in a
normal browser; no browser header injection is needed. Only monitoring reads and
same-origin telemetry are forwarded. This is a local smoke entry, not a deployment
authentication mechanism; the origin still validates every assertion.

With the standalone monitoring stack running, start and check it from the root:

```sh
MONITORING_SMOKE_VOLUME_PREFIX=<existing-monitoring-prefix> \
  docker compose --env-file /dev/null -p epinews-smoke \
  -f tests/newsletter/compose.monitoring.yml --profile local-entry \
  up -d --no-deps --no-build local-entry
docker exec epinews-smoke-local-entry-1 python /checks/monitoring_local_entry.py --check
```

Reuse the running stack's actual prefix so the signing-key volume matches.
`MONITORING_LOCAL_UPSTREAM` defaults to `http://ui:8080`; override it when using a
separate smoke UI preview. The local-entry `MONITORING_PUBLIC_ORIGIN` must match
the backend's configured origin for telemetry forwarding.

## Screens and implementation contract

- Overview: bounded live jobs, attention, counts with explicit units/history
  versus current basis, source discovery, changes and service observations.
- Incidents: URL-backed filters, active/recovered episodes, individual detail,
  exact episode occurrences (`events?incident_id`), paginated alert transitions
  (`alerts?incident_id`) and their transport attempts (`events?alert_id`).
  `?view=events` and `?view=alerts` expose full collections.
- Sources: saved watch detail, separate discovery state, exact last attempt,
  success/capture times, source details and linked jobs/history.
- Jobs: URL-backed list and detail with actual route/stages, original Arabic in
  bidi isolation, canonical timeline, frozen assessment/preference evidence,
  publication acknowledgement, image receipts and independent branches. Canonical
  history, assessments, source-assessment attempts, legacy assessments and source
  submissions have paginated views under `/jobs?view=<resource>&job_id=<id>`.
- Services: dependency/task/vantage, heartbeat, pass/success/progress, eligibility,
  due/lease, explicit unknown/stale observations. `/services?view=weekly` exposes
  all weekly issue records without claiming job-to-issue association.

Collection links translate the backend's `href` to the appropriate screen,
preserving its filters when adding/replacing a cursor. This includes overview
`live_only=true`, exact incident/alert scopes, and every canonical job branch.
Pagination retains the page limit; first-page refresh removes only the cursor.
Canonical history follows the API's ascending ID order, not a fabricated
newest-first ordering.

UI is English, light, compact and table-led. The pinned Shadcn Dashboard's
button/input, badge, card and table compositions supply controls/semantics. Native details retain
expanded state during polling. Tables have named, keyboard-focusable horizontal
scroll regions; no operational columns disappear on mobile. System fonts support
mixed text without fetching fonts. Color always accompanies a text/icon state.
Only the upstream sheet/tooltip transition utilities are included; no charts,
theme customizer or demo application is imported.

Failed reads retain existing data as stale immediately. Observed timestamps age
client-side after 65 seconds even between polls. A fresh response with partial
coverage remains explicitly partial. HTML/session failures offer reload; JSON
errors offer refresh. Empty and unavailable collections are separate states.

Telemetry uses only the exact six-field API envelope and route templates; no
messages, stacks, query strings, IDs in routes, payloads or credentials. Memory
queue <=20, sends <=10/minute including retries, one retry after >=30 seconds,
5-second send timeout, and no recursive send-failure reporting. Dropped or merely
logged evidence keeps the local reporting-failure indication visible.

## API gaps for integration owner

These are actual `backend/newsletter/monitoring.py` limitations inspected during
implementation, not invented client data. The frontend labels the gaps:

1. Source projections supply `observed_at`, `next_due_at`, `cadence_seconds` as
   null and `watch_freshness_unavailable`. Last synchronized enabled/paused is
   shown, never claimed as a fresh watch probe. Recent per-source counts and
   direct current-incident identity are absent; linked jobs/incidents/history
   provide the available evidence.
2. Job Ghost/image verification is always `unknown`; publication checkpoint,
   receipt acceptance and Buffer submission are never promoted to verified
   publication/image association/X send. No weekly branch or native SQLite
   intake correlation is supplied. Image receipts, Buffer and announcements remain
   bounded embedded branches. Canonical history, source/legacy assessments,
   source-assessment attempts and submissions now have continuation endpoints.
   Full frozen evidence IDs and generation model/prompt version are not supplied.
3. Incidents have codes rather than plain-language impact summaries. The UI
   derives only literal component/operation/code explanations. Exact incident
   membership and alert-transport attempt filtering are implemented by the API
   and consumed directly; no broad component/code fallback remains.
4. Count drill-downs are incomplete: no outcome filter for failure occurrences,
   capture/generated/draft activity filters, or status filter for current backlog.
   Broader count links are labeled honestly. The overview live-job collection now
   supplies `live_only=true` and continuation preserves it. History metric links
   cannot establish an exact count match until activity filters exist.
5. Confirmed currently reviewable managed drafts are not projected in attention.
   Services omit oldest queued-work timestamps and spool size/replay/cleanup
   fields. Coverage metadata is shown instead of invented widgets.
6. Incident/source/job/service `from`/`to` filters do not select historical
   snapshots. Operational/canonical event history and history counts support
   interval filtering; source/job/service forms omit unsupported filters.
7. API `meta.partial` is always true because host-loss coverage is deferred. This
   is intentional and remains visible even when observed services are fresh.

## Verification and pending acceptance

18 Bun tests / 128 assertions passed in `oven/bun:1.4.0` under the isolated labels:
API filter/wire handling, HTML/auth failure, freshness clock, safe links, telemetry
limits/retry/nonrecursion/durability, semantic mobile table access, escaping,
Arabic isolation, stale-service state, paused-source state, timestamps and
checkpoint semantics. Added checks cover filtered href/cursor round-trips,
record 51+ canonical and four assessment/submission collections, exact incident
membership, alert-attempt links, weekly barriers and endpoint-specific telemetry.
Strict TypeScript and Vite production build passed.

### Actual staging browser evidence

Ego's JWT-protected check opened the existing origin at `localhost:19080` with a
synthetic owner token captured directly from the existing smoke backend fixture.
The JWT remained in memory, was never printed or written, and was injected only
as the browser network header. The origin still served the previous UI bundle
(`index-CqFR28hh.js`), so the new build (`index-3wvgcaMw.js`) was checked through
the disposable `epinews-smoke-monitoring-web-preview` container at
`127.0.0.1:19081`. Its `smoke-preview.ts` verifies Access through the existing
origin and proxies reads/telemetry; it mounts only this frontend read-only and
does not alter existing services, mounts, credentials or configuration.

`browser-check.mjs` passed 27 route/state checks at 1440×1000 and 390×844:
overview/incidents/sources/jobs/services, all five new job-history views, weekly
issues and populated exact incident detail. No document horizontal overflow or
request/render failures; all table regions are named and keyboard-focusable.
Actual incident pagination (`lifecycle=active&limit=2`) retained both filters on
Next and removed only the cursor on first-page refresh. Mobile keyboard
ArrowRight scrolled the table. A real recovered episode supplied nine exact
member events and opening/recovery alert links; following the opening alert
loaded the exact `alert_id` transport-attempt filter at both viewport widths.

Opened and visually inspected viewport and full-page screenshots of overview
and populated incident at both widths: readable hierarchy, wrapped identifiers,
no overlap, mobile table overflow confined to its named scroll region. Evidence:
`/var/folders/2q/1rqmfh096px8z_t_bpn660dr0000gn/T/opencode/monitoring-{overview,incident}-{1440,390}.png`.
Full-page overview is very tall; viewport images were inspected first at readable
scale. Existing staging has no jobs/sources/assessments/weekly records, so their
browser checks establish authenticated empty-state wiring only. Populated >50
history is covered by unit/server-render fixtures, not real staging records.

To reproduce the disposable browser preview from this directory after building:

```sh
docker run --rm -d --name epinews-smoke-monitoring-web-preview \
  --label com.docker.compose.project=epinews-smoke \
  --label com.docker.compose.service=monitoring-web-preview \
  -e MONITORING_ENVIRONMENT=epinews-smoke \
  -p 127.0.0.1:19081:8080 -v "$PWD:/app:ro" -w /app \
  oven/bun:1.4.0 bun smoke-preview.ts
ego-browser nodejs -e 'const {default:check}=await import("file:///Users/fayaamini/projy/SehaRadar/.worktrees/monitoring-dashboard/monitoring-web/browser-check.mjs"); await check({taskSpace});'
docker stop epinews-smoke-monitoring-web-preview
```

Finish the Ego task space after inspecting its screenshots. The preview was
stopped after this run; no persistent staging-stack changes were made.

Coordinator still owns full acceptance, including populated job/source history
and >50 branch rows in staging, keyboard/focus/scroll persistence across polling,
loading/error/recovery states, filter/cursor back/forward, Access/session failure handling, and injected
render/unhandled/telemetry failures in a browser. Beads `.13`–`.18` remain open
in progress until that acceptance. The UI detector ran in degraded regex mode
(parser modules unavailable), with no findings; it is not visual acceptance.
No independent subagent dispatch tool was available in this frontend session.
