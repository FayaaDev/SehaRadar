# Cloudflare frontend migration plan

Status: production deployed 2026-10-22 (2026-10-21 UTC), `SehaRadar-8siq.6`.
The user explicitly approved production and skipped further staging. Existing
`public-web/` implementation was reused from `.worktrees/cloudflare-reader`;
the only new reader-source change was its production Worker route.
Worker `seharadar-reader` version `0a6fbd91-e81e-4d38-aaeb-bcd3c8067ddd` serves
`seharadar.com/*`, with `/kanban` and `/kanban/*` excluded to preserve Hermes.
Origin is `https://origin.seharadar.com`; Ghost's canonical URL is unchanged.
Live route/content/media/authentication checks passed. The original capacity
failure and deferred visual checks remain recorded, not passing acceptance.
See `deployment/FAYAALINK.md` for the deployed state and route-only rollback.
The sections below retain the original migration plan.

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
- Target 100 public page requests/second, verified by load testing rather than
  assumed from Cloudflare hosting.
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
proposed `origin.seharadar.com`, that reaches Fayaalink without routing back into
the frontend Worker. Confirm the final hostname before configuring DNS.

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

Run a controlled 100 page requests/second staging test with no application
caching, using a representative mix of listing pages, popular/repeated articles,
distinct articles and weekly issues. Include a separate media-inclusive scenario.
Check whether client navigation produces additional server requests.

Record sustained duration, p50/p95/p99 latency, errors, Worker CPU and request
counts, Ghost/API calls, origin CPU/memory/database load and bandwidth. Agree
latency/error acceptance thresholds before the run. Measure rather than assume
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
