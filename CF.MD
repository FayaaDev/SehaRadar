# Cloudflare frontend migration plan

## Physical-weekly reader update — deployed 2026-10-24

User authorized commit, push and deployment with staging skipped. Source `23d89d7`
is live on `seharadar-reader`, version `69a4d0b0-a1b0-40da-b4b2-1d0e3e18895f`,
deployment `54b352dd-8d7e-492c-af18-3db238306b2c` (20:23:15 UTC). Both weekly
views check current print availability and show a download only for a completed
approved artifact; exact public print GET endpoints proxy uncached to origin.
The existing weekly has no prepared composition/artifact: both endpoints correctly
return 404/no-store and neither reader view shows a download.

Production build/dry run, 33 live route/cache checks and 12 content/metadata
comparisons passed; all 66 sampled paragraphs and a current image were preserved.
Reader tests/typecheck remain green (50 tests). Origin, secret/bindings and
query-redacted observability are preserved. Active reader route ID is now
`5f8f5287ffff44b7b39ab8c1a40ec98a`; the unassigned Kanban exclusions are unchanged.
Re-query routes before rollback because Wrangler may recreate IDs. Previous
version `823c71ad-715c-4828-a00e-37dec6981bad` remains available for rollback.
`338a0fb` fixes only the origin template/runtime packaging/tests; the reader's
deployed application source remains identical. See `deployment/FAYAALINK.md` for
server rollout, backups, active monitoring degradation and remaining acceptance.
Earlier deployment records below are historical.

## Production update — 2026-10-22 (2026-10-21 UTC)

User explicitly approved production and skipped further staging (`SehaRadar-8siq.6`).
The existing reader is live on `seharadar.com/*`, excluding `/kanban` and
`/kanban/*`. Worker `seharadar-reader` version
`2338c7d5-5d34-4e6d-a9c6-367d49d567e5` reads `https://origin.seharadar.com`.
Reader source is merged/pushed on `main` at `1eb0c19` and redeployed from that commit.
Only its production route was added to reader source; existing origin API/logging
changes were deployed. Live route/content/media/authentication checks passed.
The prior capacity failure and deferred visual checks remain unresolved; the
historical release-blocked notes below precede this explicit production approval.
All local smoke services are stopped, worker Created. See `deployment/FAYAALINK.md`.

Final cleanup: the reader/failure-reader, smoke UI, Ghost and MySQL services
started for this work are stopped with their data retained. The pre-existing
smoke backend/PostgreSQL services were left running; the smoke worker remains
Created. The staging tunnel is stopped. Bead `SehaRadar-8siq` remains blocked
on release acceptance; the implementation and verified tooling are retained.

Status: independent reader implemented; approved isolated edge staging exercised,
2026-10-21. **Capacity gate failed; production cutover remains blocked.**

## Current evidence and handoff — 2026-10-21

The independent `public-web/` reader uses uncached dynamic vinext rendering,
request-scoped Ghost reads and a static `ASSETS` fast path. Ghost-edited content,
SEO/social metadata, images and captions are preserved. See
[reader operations](public-web/README.md) for the actual standalone smoke Compose
and Docker checks. Evidence below is retained locally in ignored
`public-web/evidence/`; it is not committed acceptance material.

- Latest approved staging: `https://seharadar-reader-staging.drfayaa.workers.dev`,
  version `8ac0fd08-8db5-4b4b-982b-1f86ab00c38a`. The temporary smoke tunnel is
  stopped intentionally; fresh edge requests return **uncached 503**. Source staging
  origin is reset to empty. `origin.seharadar.com` is the user-confirmed eventual
  production origin; no production DNS, origin configuration or routing changed.
- `lifecycle.json` and `edge-lifecycle.json`: all **16 lifecycle checks** passed
  locally and at edge, with **202 created/deleted fixtures per run**, no cleanup
  errors and unchanged existing posts. `edge-revision-final.json` adds **14** latest-
  revision metadata/caption/status checks and same-version outage/recovery checks
  for six cases per stage. Final missing HTML/RSC responses are 404 after framework
  redirects; outages remain 503. Real published Arabic-slug handling is unverified:
  Ghost transliterates Admin-created slugs and rejects tested Arabic Content API
  paths with 422; percent-encoded saved ASCII slugs work.
- `persistence-routes-logredaction.json`: recreation preserved all **99 MySQL
  tables' schemas, checksums and row counts**, settings and **104 media files**;
  **20/20 route checks** passed. Nginx counts verified one Content API call per
  page. Initial invalid-key logging failure in that report was subsequently fixed;
  latest edge probes found neither key in Ghost/UI logs, and Worker telemetry
  confirmed query-string redaction. `outage-log-privacy.json` separately verifies
  200 → 502 → 200 origin recovery with no query/key leakage; its global unchanged-
  container assertion **did not pass** because an independent non-target
  `newsroom-smoke-ui-1` start was observed.
- `capacity-final.json`: local five-minute run completed **29,935** requests,
  **99.775 RPS**, zero errors, p95 **147.479 ms**, p99 **296.634 ms**; **65 skipped
  arrival slots mean strict 100 RPS failed**. The separate 30-second media mix
  also missed the rate gate; 68-byte image fixtures do not establish media capacity.
- `edge-final.json`: original five-minute edge run had **30,170/30,265 errors
  (99.686%)**, predominantly transport timeouts, p95 **10,002 ms**; only **399**
  Worker invocations were observed. Most offered requests never reached the Worker;
  observed Worker wall times also show slow edge-to-origin/return transport.
  Exact bottleneck remains unresolved. Latest revision's bounded 1/5/20-RPS probes
  each returned **20/20 successful pages**, one origin read each, but the 20-RPS
  probe's p95 was **4,221 ms**. These are diagnostics, not sustained gate passes.
- Final production-like Docker build passed at **2026-10-21T17:21Z**: strict
  TypeScript, **39 Bun tests passed / 772 assertions**, and Vite SSR build. Docker
  config image ID:
  `sha256:39d5536ed9d23c5ca98d4c2c3e7ee8f4d22fcda3e8ff990e3a58e4a21c5f15fe`.
  This includes the full reader source with SEO, thumbnails, captions and the RSC
  path-decode fix. Existing staging version/metadata above remain unchanged;
  subsequent changes were test-only. Only affected boundaries and reader-focused
  checks ran; **the full application backend suite was not rerun**.
- Initial screenshots exposed a navigation issue subsequently fixed in source,
  without final visual verification. After the Ego session disappeared, the user
  explicitly chose **“Leave visual check pending”**. Final **1440/390px thumbnail,
  navigation and caption inspection is user-deferred**, not a browser pass.
- Workers Paid account plan confirmed by read-only inspection. Successful sustained
  workload CPU/cost and production-origin capacity remain unverified.
  Proxy unit coverage and the 20 routes do not verify live-edge native login,
  actual 50 MiB upload, Telegram, or ChangeDetection WebSocket round trips. Effective
  nginx `50m` and the edge plan's 100 MB request limit were confirmed.

Parent `SehaRadar-8siq` remains pending capacity; this is not a completion claim.
Production handoff remains conditional on the gates below and explicit approval.
Persist logging configuration and versioned mounts in the production overlay;
independently verify separate-origin Tunnel/Caddy routing and trusted host/protocol
forwarding before cutover. No production operation is authorized by this record.

## Agreed direction

Move the public Seha Radar reader to Cloudflare Workers. Keep Ghost, the Python
backend, workers, PostgreSQL, MySQL, ChangeDetection and persistent content on
Fayaalink. Use Ghost's public, read-only Content API as the publication source.

- Render public pages on demand; no per-article builds or deployments.
- No shared article/data cache, HTML edge cache, ISR, stale-content store or R2
  article mirror. Do not introduce a caching project as part of this migration.
- New requests read current published Ghost content. Publishing, editing,
  unpublishing and deletion must be reflected within two minutes under healthy
  upstream conditions; already-open tabs need not refresh automatically.
- Confirmed 2026-10-21: 100 public page requests/second for 5 minutes, with
  p95 ≤ 2 seconds, p99 ≤ 5 seconds and errors ≤ 0.1%, verified by staging load
  testing rather than assumed from Cloudflare hosting. No passing run is claimed.
- Internal Ghost tags are not private, per the user's clarification. Opening the
  public Content API is intentional; the reader may omit tags it does not display.
- Preserve the current public design, canonical domain and article URLs.

## Reference implementation

Use the existing AiNews integration in
`/Users/fayaamini/projy/ManFathTech/LandingPage` as the implementation reference:

| Reference | Relevant behavior |
| --- | --- |
| `app/ainews/page.tsx` | Dynamic archive route; `revalidate = 0` |
| `app/ainews/[slug]/page.tsx` | Dynamic article route and metadata |
| `lib/news.ts` | Server-side Ghost reads, validation, HTML sanitization, timeouts and response-size limits |
| `docs/operations/native-news.md` | Uncached published-content reader contract |
| `vite.config.ts`, `worker/wrangler.jsonc`, `scripts/prepare-runtime.ts` | vinext/Cloudflare runtime and deployment configuration generation |

Create an independently deployed Seha Radar frontend in this repository, proposed
directory `public-web/`. Do not revive the archival `frontend/` admin application
or couple releases to ManFath's landing page. Reuse the reader pattern, not its
payments, announcements, unrelated bindings or ManFath-specific visual branding.

## Architecture

```text
Readers -> seharadar.com -> Cloudflare Worker (vinext server rendering)
                                |
                                +-> public Ghost Content API -> Fayaalink Ghost
                                +-> /ghost/*, /api/*, media -> Fayaalink proxy

Editors -> seharadar.com/ghost/ -> Fayaalink Ghost Admin
Existing generation/publication/Telegram/Buffer workflows -> unchanged on Fayaalink
```

Use Next-compatible routes through vinext, following the working AiNews runtime.
Use existing dedicated UI-library primitives for interactive controls. Match
Seha Radar's actual production theme and assets rather than adopting AiNews's UI.

The Worker reads Ghost directly server-side. It does not use the operator API,
immutable generated snapshots or the Admin API as a public-content substitute.
Ghost remains the sole authority for edited text, images and current publication
state. The Content API reader key stays in Worker configuration/secrets and is
never confused with an Admin key or backend operator token.

### Origin routing

Establish a separate origin hostname through the existing Tunnel/Caddy path,
`origin.seharadar.com`, confirmed by the user on 2026-10-21, that reaches Fayaalink
without routing back into the frontend Worker. Production DNS configuration and
cutover still require explicit approval; hostname confirmation does not authorize them.

Keep Ghost's canonical public origin `https://seharadar.com`. Configure trusted
host/protocol forwarding explicitly and verify that Ghost does not redirect
origin API reads back into the public frontend. Preserve cookies, query strings,
upload bodies and required headers on proxied administrative paths. Do not follow
authenticated redirects blindly. Confirm Worker-route precedence and prevent
origin/Worker recursion before cutover.

## Route and content contract

| Public path | Planned behavior |
| --- | --- |
| `/` | Preserve 301 to `/news/` |
| `/news/`, `/news/page/N/` | Published non-weekly posts, `published_at desc` with deterministic tie-breaking; preserve existing page size |
| `/weekly-newsletter/` | Latest published `weekly-newsletter` issue; retain genuine empty/unavailable states |
| `/tag/weekly-newsletter/`, `/tag/weekly-newsletter/page/N/` | Published weekly archive with existing pagination behavior |
| `/{slug}/` | Published article or weekly issue; missing/unpublished identities return 404 |
| `/ghost/api/content/*` and supported versioned equivalents | Public read-only Ghost Content API, forwarded to Fayaalink |
| `/ghost/*` | Native Ghost Admin, Admin API and existing feedback bridge on Fayaalink |
| `/api/*`, `/health` | Existing backend routes and authentication/status semantics |
| `/changedetection/*` | Preserve deployed routing and WebSocket behavior |
| `/admin`, `/admin/*` | Preserve redirect to `/ghost/` |
| `/content/images/*`, `/content/media/*`, `/content/files/*` | Preserve existing public media URLs through the origin proxy |

Inventory existing `/assets/*` and `/public/*` dependencies before routing them:
serve the new reader's files from Cloudflare and forward retained Ghost assets
needed by Admin or existing URLs without namespace collisions. Keep media on
Fayaalink initially; do not add object-storage synchronization or custom caching.

Fetch posts rather than Pages. Use Ghost's public published-content semantics,
explicit weekly/non-weekly filters and bounded native pagination. Preserve
edited HTML, citations, Arabic/English directionality, dates, images, canonical
metadata and social previews. Sanitize editorial HTML using the proven reader
pattern, verifying actual Ghost cards before choosing the final allowlist.

Do not enable unrelated search, feeds, sitemap, members, preview-token or retired
staff-workspace routes as a side effect of opening the Content API. Existing
retired routes retain their status codes. Drafts and scheduled posts remain
unavailable to the public reader; Admin continues using native authentication.

## Implementation phases

### 1. Inventory and enable Ghost content reads

- Inspect deployed routes, theme, API version, published counts, page size, card
  formats, image sizes and active Cloudflare rules without changing production.
- Remove the Content API-specific denial from `deployment/nginx.conf` and
  `deployment/weekly-access-v1.cjs`; preserve the remaining routing behavior.
- Update tests that currently assert Content API denial and documentation that
  assumes internal tags must remain private. Record this approved policy change
  in `AGENTS.md`, `deployment/GHOST.md` and relevant operator/product records.
- Verify posts, slug lookups, weekly filters and pagination against real smoke
  Ghost, including published/draft/scheduled/unpublished/deleted cases.

### 2. Build the independent Cloudflare reader

- Implement the route table and production visual identity in `public-web/`.
- Configure separate local/staging/production Worker settings and a read-only
  Ghost integration. Keep dependencies and bindings limited to this reader.
- Use explicit uncached fetches and dynamic rendering. Emit appropriate no-store
  headers for HTML and data responses, including framework navigation responses;
  verify existing Cloudflare rules do not override them. Do not cache errors.
- Reuse request-scoped reads between metadata and page rendering where supported;
  this avoids duplicate work within one render without storing content between
  requests. Verify actual upstream call counts in the deployed runtime.
- Apply bounded upstream deadlines and response sizes, validate returned content
  and show distinct not-found, empty and recoverable unavailable states. Never
  present an upstream outage as an empty archive or serve an old article copy.
- Publication and edits require no webhook, export job, database mirror or
  frontend deployment. Only frontend code/asset changes trigger builds.

### 3. Verify in isolated staging

Use only the `epinews-smoke` Docker project for Ghost/backend fixtures and
integration testing. Keep the normal Mac stack stopped and the smoke worker held
unless a specific test requires processing. Run the frontend's production-like
Worker runtime against the isolated smoke origin, plus a separate Cloudflare
staging deployment for edge integration. Use Bun for frontend tooling.

Acceptance coverage:

- Publication, body/title/slug edits, image replacement, delayed images,
  unpublish, delete and scheduled-to-published transitions appear on new requests
  within two minutes; test direct loads and client navigation.
- News ordering, weekly exclusion, latest issue, archive pagination and genuine
  empty states match Ghost. Weekly refreshes are visible without frontend builds.
- Published content is readable; draft/scheduled URLs stay unavailable. Content
  API reads succeed while administrative mutations remain authenticated.
- Native staff login, editor, feedback, Telegram actions, uploads, backend routes
  and ChangeDetection retain their behavior. Preserve the existing 50 MiB Ghost
  upload allowance; verify the selected edge plan's request-size limits.
- Inspect desktop/mobile rendering at 1440/390px with actual editorial HTML and
  images: fonts, navigation, line wrapping, cards, citations and overflow.
- Exercise origin timeouts, invalid responses, missing configuration, genuine
  404s and recovery. Verify no credentials enter HTML, browser bundles or logs.
- Recreate affected smoke services and confirm Ghost/database/content identities
  persist. No content migration or replay should be needed.

### 4. Capacity and cost gate

Confirmed by the user on 2026-10-21: run a controlled 100 page requests/second
staging test for 5 minutes with p95 ≤ 2 seconds, p99 ≤ 5 seconds and errors
≤ 0.1%. Use no application caching and a representative mix of listing pages,
popular/repeated articles, distinct articles and weekly issues. Include a separate
media-inclusive scenario. Check whether client navigation produces additional
server requests. These are confirmed thresholds, not evidence of a passing run.

Record sustained duration, p50/p95/p99 latency, errors, Worker CPU and request
counts, Ghost/API calls, origin CPU/memory/database load and bandwidth. Use the
confirmed latency/error acceptance thresholds above. Measure rather than assume
that 100 browser visits equal 100 Worker invocations or 100 origin reads.

Uncached rendering keeps Fayaalink in the reader request path. Origin outages
make fresh content unavailable. If capacity fails, report the bottleneck and
propose origin/runtime tuning or additional capacity; do not silently add caching.

Confirm current Cloudflare plan limits and estimated operating cost. Sustained
100 requests/second is 8.64 million requests/day before assets and navigation:
the Workers Free daily dynamic-request allowance is not suitable. Hosting the
renderer on Workers does not make dynamic requests free Static Assets requests.

### 5. Approved production cutover and rollback

After staging acceptance and explicit deployment approval:

1. Inventory production again; record existing ingress, origin configuration,
   runtime hashes and rollback artifacts. Follow the established coordinated
   backup procedure for affected persistent data/configuration.
2. Deploy the origin/API access changes and independently verify native Ghost,
   backend and public Content API behavior before changing the public frontend.
3. Deploy the reader and configure the confirmed origin and Worker route. Keep
   `seharadar.com` and existing article/media URLs; avoid a Ghost public-URL change.
4. Verify public pages, Content API, staff login, APIs, images and current
   publication state. Observe origin/Worker errors, latency and resource use.
5. Record the deployed state and evidence in `deployment/FAYAALINK.md`.

Rollback routes public traffic to the existing Fayaalink reader and restores the
previous ingress/configuration as needed. No article/database restore, publication
marker reset, historical replay or queue drain belongs to a frontend rollback.
The decision to expose the Content API is separate from rolling back the reader;
do not automatically reinstate the old block without an explicit decision.

## Completion criteria

The migration is complete only when the independent Cloudflare reader preserves
the agreed public/editorial behavior, uses live uncached Ghost Content API reads,
passes the two-minute visibility and 100 requests/second checks, and has a verified
production cutover and documented rollback. This document authorizes none of those
production operations by itself. Track execution and evidence in Beads.
