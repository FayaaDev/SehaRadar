# Public reader

**Production updated 2026-10-24:** `seharadar-reader` version
`69a4d0b0-a1b0-40da-b4b2-1d0e3e18895f` (source `23d89d7`) serves `seharadar.com/*` using
`https://origin.seharadar.com`. Keep the unassigned `/kanban` and `/kanban/*`
Worker route exclusions. User approved production and skipped further staging;
the historical capacity failure and deferred checks below remain unresolved.
Physical-weekly availability/download integration is deployed; 33 live edge checks
and 12 content comparisons passed. Existing issue print endpoints return 404/no-store
because no composition or artifact was created. See `../deployment/FAYAALINK.md`
for verification, prior Worker version and rollback; look up the current route ID first.

Final test cleanup: reader/failure-reader, smoke UI, Ghost and Ghost MySQL are
stopped; their data is retained. Existing backend/PostgreSQL services were left
running and the smoke worker remains Created. The temporary edge tunnel is stopped.

Independent Bun/vinext reader for live Ghost **Content API** posts. Ghost remains
the editorial authority; the reader does not use the Admin API or stored backend
snapshots. See this worktree's root `CF.MD` for the migration contract.
Dynamic vinext rendering and Ghost reads are uncached; static files use the
Cloudflare `ASSETS` fast path. Edited Ghost HTML, metadata, feature images and
captions remain authoritative. This directory does not authorize production rollout.

## Public weekly print download — source integration

Both individual weekly issues and `/weekly-newsletter/` show the native link
**تحميل النسخة المطبوعة** below the week-numbering paragraph only after the backend
confirms availability. If the paragraph is absent, the link follows the issue. The reader
checks weekly-tagged posts server-side through the configured origin, without
credentials, redirects or caching, using the existing bounded JSON transport and a
1.5-second optional-check deadline. A 404, 503, timeout or malformed/mismatched
response omits the link while retaining the digital issue. Ordinary news and
empty weekly views do not make this check.

Only exact GET `/api/public/weekly/{24-character-lowercase-hex-Ghost-id}/print`
and its `.pdf` variant forward within this namespace. Both use the existing
uncached streaming proxy, preserving backend statuses and download headers. The
backend owns current-publication and approved-artifact eligibility on **every**
PDF request; link visibility is not authorization or a saved artifact cache.

The origin theme templates use a hidden, issue-ID-bound native link outside
`{{content}}`. `deployment/weekly-print-download-v1.js` checks the same-origin
public endpoint with no credentials and reveals only its exact matching download
path, moving it below the week-numbering paragraph when present. The weekly installer copies a content-hashed asset and rewrites both
template references idempotently; it does not alter Ghost post HTML.

Parent integration required in the root Dockerfile's **ghost** target:

```dockerfile
COPY deployment/weekly-print-download-v1.js /opt/weekly-print-download-v1.js
```

Keep packaging the updated `weekly-index.hbs`, `weekly-post.hbs` and
`install-weekly-access-v1.cjs` through the existing weekly COPY instruction.
The existing startup invocation of `install-weekly-access-v1.cjs` installs the
asset; no additional entrypoint command is needed. Persistent deployments must
also apply this installer to their exported active theme when rolled out.

Verification: `bun run test` includes exact API routing, both reader views,
404/503/error omission, exact returned-path validation, origin-template and
progressive-enhancement checks, and installer asset/reference idempotency.
`bun run typecheck` checks the reader types. For this source-only integration,
the user **skipped staging and end-to-end testing**: real Ghost/browser layout,
live API/PDF withdrawal and persistence checks were not run. No Docker or
service operations are part of this change.

## Runtime and Docker interface

`public-web/compose.smoke.yml` is a standalone Compose file, not an overlay to
append to root Compose. It reuses the external `epinews-smoke_default` network,
retained Ghost volumes and existing smoke Ghost/UI images. Use only project
`epinews-smoke`; keep the normal Mac stack stopped and the smoke worker held.
The `public-web` service exposes the reader at `http://127.0.0.1:19300`; inside
the smoke network its Ghost proxy origin is `http://ui:8080`. Ports inside the
container are owned by the service configuration, not the test scripts.

Runtime variables:

| Variable | Purpose |
| --- | --- |
| `GHOST_CONTENT_API_ORIGIN` | Ghost origin without path, query or fragment; local smoke uses `http://ui:8080` |
| `GHOST_CONTENT_API_KEY` | Read-only Content API key; server configuration only |
| `GHOST_ALLOW_LOCAL_ORIGIN` | `true` only for local smoke HTTP; remote origins require HTTPS |

Never pass an Admin API key to the reader runtime. Supply credentials privately
through private environment/secret injection; do not print them or put
them into CLI arguments, route files, evidence or commits. Tests need the Admin
key only in their own process environment.

From repository root, inspect current attachments **before** setting the prefix.
Evidence and current mount inspection on 2026-10-21 both identify
`epinews-smoke-acquisition-20261020`; never guess a prefix or substitute fresh
volumes for retained data. The external network and images must already exist.
Privately export `GHOST_CONTENT_API_KEY` before Compose validation.

```sh
docker inspect epinews-smoke-ghost-db-1 epinews-smoke-ghost-1 --format '{{.Name}} {{json .Mounts}}'
# Set only after verifying the two named Ghost volume attachments above.
export SMOKE_VOLUME_PREFIX=epinews-smoke-acquisition-20261020
reader_smoke() { docker compose -p epinews-smoke -f public-web/compose.smoke.yml "$@"; }
reader_smoke config --quiet
reader_smoke ps -a
docker inspect epinews-smoke-worker-1 --format '{{.State.Status}}'
# Scoped startup, only when smoke testing is intended; never a general project up.
reader_smoke up -d --no-deps ghost-db ghost ui
reader_smoke up -d --no-deps --build public-web public-web-failure
```

The runtime image intentionally omits source/tests/scripts. Build the `build`
target for checks rather than invoking tests in the runtime service:

```sh
docker build --target build -t epinews-smoke-public-web-checks:local public-web
# The target runs typecheck, focused tests and the local production build.
docker run --rm epinews-smoke-public-web-checks:local bun scripts/check-lifecycle.ts --self-test
docker run --rm epinews-smoke-public-web-checks:local bun scripts/load-test.ts --self-test
# tsconfig's include list excludes scripts; check these explicitly too:
docker run --rm epinews-smoke-public-web-checks:local bunx tsc --noEmit --strict --skipLibCheck --target ES2022 --module ESNext --moduleResolution bundler --types bun scripts/check-lifecycle.ts scripts/load-test.ts
docker run --rm epinews-smoke-public-web-checks:local bun run dry-run
```

`bun run build:staging` and `build:production` select
their Wrangler environments; `bun run start` serves the built Worker locally.
`bun run dry-run` packages without deployment. There is no automatic deployment
step here. The scripts never start, stop, rebuild or reconfigure services.

## Real-Ghost lifecycle check

**Verify isolated smoke services and credentials before executing.** This
test creates and deletes content in the supplied isolated smoke Ghost. Configure
the test process, separately from the reader:

| Environment | Required value |
| --- | --- |
| `GHOST_ADMIN_API_KEY` | Smoke integration Admin key (`id:hexsecret`); signed with stdlib HMAC-SHA256 JWT, never logged |
| `GHOST_CONTENT_API_KEY` | Smoke integration Content key |
| `LIFECYCLE_GHOST_ORIGIN` | `http://ui:8080` inside Docker; `http://127.0.0.1:19080` from Mac |
| `LIFECYCLE_READER_ORIGIN` | `http://public-web:3000` inside the smoke network |
| `LIFECYCLE_FAILURE_ORIGIN` | `http://public-web-failure:3000` inside the smoke network |
| `LIFECYCLE_IMAGE_A`, `LIFECYCLE_IMAGE_B` | Two distinct existing smoke Ghost image URLs, HTTPS and `/content/images/*`; reused without uploading or changing media |
| `LIFECYCLE_EVIDENCE` | Optional writable JSON evidence path |
| `LIFECYCLE_VISIBILITY_MS` | Optional per-transition polling deadline, default/max 120000 ms |
| `LIFECYCLE_DELAY_MS` | Optional delay before attaching delayed image, default 2000 ms |

The images' canonical HTTPS URLs are stored on fixture posts. Their paths are also
fetched through the smoke reader proxy to verify successful nonempty image
responses. No production image fetch or upload is needed. This is HTTP media
availability verification, not browser image decoding or visual acceptance.

With those variables privately injected into the **test process**:

```sh
docker run --rm --network epinews-smoke_default \
  -e GHOST_ADMIN_API_KEY -e GHOST_CONTENT_API_KEY \
  -e LIFECYCLE_GHOST_ORIGIN=http://ui:8080 \
  -e LIFECYCLE_READER_ORIGIN=http://public-web:3000 \
  -e LIFECYCLE_FAILURE_ORIGIN=http://public-web-failure:3000 \
  -e LIFECYCLE_IMAGE_A -e LIFECYCLE_IMAGE_B \
  epinews-smoke-public-web-checks:local bun scripts/check-lifecycle.ts
```

Coverage:

- Draft privacy, publish, title/body/slug edit, old-slug 404, initial/replaced/
  removed/delayed feature image, unpublish, republish, delete, scheduled privacy
  and explicit Admin scheduled-to-published transition (not Ghost scheduler timing).
- Both Content API and fresh reader HTTP loads must reflect each transition within
  two minutes; direct HTML responses require `Cache-Control: no-store` and must not
  expose either key. No Next router/prefetch/navigation cache is used.
- 100 uniquely scoped published news posts and 100 weekly posts guarantee a full page 10.
  Pages 1, 2 and 10 are compared to Ghost's ten-item, deterministic
  `published_at desc,id desc` order, including tied timestamps. Plain anchor hrefs
  are inspected; the test follows their route contract with new HTTP requests.
  Weekly exclusion, archive inclusion and latest weekly issue are checked against
  current Ghost, so existing smoke content need not be deleted to make assertions.
- Genuine missing content must be 404. A separate failure reader must give 5xx
  for missing/article and listing/weekly routes rather than a false 404 or empty
  200. The healthy reader is read again. The coordinator must separately exercise
  outage restoration on the same runtime for a full recovery acceptance check.

Fixtures use a timestamp/UUID slug prefix, never managed integration identity
tags. Finally, only recorded created IDs (and exact attempted slugs reconciled
after ambiguous creates) are deleted. A weekly tag is removed only if this run
created it. Existing posts are inventoried before/after and compared unchanged.
Existing tags/media/settings are not edited. No broad content wipe or baseline
reset occurs. A killed process, upstream outage or lost tag-create response can
leave fixtures; inspect the run prefix and evidence, and reconcile manually before
rerunning. Cleanup failures produce nonzero exit and are included in evidence.

JSON contains run scope, completed check timings, created/deleted IDs and cleanup
errors, with no keys or raw upstream responses. A failed run is not acceptance.
These checks do not cover browser layout, authenticated editorial flows, Telegram,
service-recreation persistence, or edge integration; the main task owns those.

## Controlled load test

Confirmed by the user on **2026-10-21**: **100 page requests/second for 5 minutes**,
**p95 ≤ 2000 ms**, **p99 ≤ 5000 ms**, and **errors ≤ 0.1%** (fraction `0.001`).
These are staging acceptance criteria, not a passed-test claim. Timeout and minimum
achieved rate remain required tool inputs; supply them explicitly (or matching
`LOAD_` environment variables). `--help` lists the existing interface.
Non-loopback targets require `--confirm-target` equal to their exact origin.
This explicit confirmation is not approval to stress production.

Supply a representative JSON route file from the actual staging inventory:

```json
[
  { "path": "/news/", "weight": 3, "status": 200, "kind": "page" },
  { "path": "/news/page/2/", "weight": 1, "status": 200, "kind": "page" },
  { "path": "/replace-with-popular-article/", "weight": 4, "status": 200, "kind": "page" },
  { "path": "/replace-with-distinct-article/", "weight": 2, "status": 200, "kind": "page" },
  { "path": "/weekly-newsletter/", "weight": 2, "status": 200, "kind": "page" },
  { "path": "/tag/weekly-newsletter/", "weight": 1, "status": 200, "kind": "page" }
]
```

Replace placeholders and include multiple distinct articles, repeated/popular
articles, listing pages, weekly issues/archive and pagination. Positive integer
weights define deterministic weighted round-robin arrivals. Status is explicitly
expected; transport errors and unexpected statuses count as errors. Redirects are
not followed. Routes cannot contain queries, credentials or cross-origin URLs.

After staging readiness, with timeout and minimum achieved rate explicitly supplied:

```sh
docker run --rm --network epinews-smoke_default \
  -v "$PWD/public-web/evidence:/evidence" \
  epinews-smoke-public-web-checks:local bun scripts/load-test.ts \
  --target http://public-web:3000 --confirm-target http://public-web:3000 \
  --routes /evidence/capacity-routes.json --rps 100 \
  --duration-seconds 300 --timeout-ms "$LOAD_TIMEOUT_MS" \
  --max-p95-ms 2000 --max-p99-ms 5000 \
  --max-error-rate 0.001 --min-achieved-rps 100 \
  --evidence /evidence/capacity-rerun.json
```

Inspect and refresh the route inventory before rerunning; retained evidence is
ignored local state, not a bundled fixture. Use a new evidence filename to preserve
earlier runs. Fixture-writing scripts run only in Docker against isolated smoke.

For an approved edge staging target, use the same arguments with
`--target "$STAGING_ORIGIN" --confirm-target "$STAGING_ORIGIN"` instead of the
loopback target. A reduced minimum-rate input does not waive the confirmed
100-page-requests/second gate; inspect offered/completed rates and skipped slots.

For a **separate media-inclusive scenario**, provide another file containing the
same representative page mix plus real `/content/images/*` paths with
`"kind":"media"`. At 100 RPS these media requests consume part of the 100-request
budget; this does not mean 100 page visits/sec plus all browser subresources.
The tool does not execute JS, fetch assets automatically, or simulate a browser.

The open-loop scheduler offers the requested rate independently of response
completion. Missed arrival slots are skipped and reported rather than released
as a burst. It drains outstanding requests with the supplied timeout and reports:

- Planned/offered/completed requests, skipped slots, achieved offered RPS over
  the requested window and completed RPS including final drain, maximum scheduling
  lag/in-flight requests; generator overload cannot silently count as 100 RPS.
- Full-body latency p50/p95/p99 (including transport failures), HTTP status counts,
  transport failures, error count/fraction, received body bytes and per-route
  request/error/byte counts. Bytes are fetch body bytes, not wire/billing bytes.
- Exact input mix, duration, timeout and thresholds; nonzero exit if measured
  latency/error/rates violate supplied thresholds. No samples means failure.

Collect **external monitoring** concurrently: Cloudflare invocation/request and CPU
metrics (including navigation/assets/subrequests), Ghost/API call counts, origin
CPU/memory, MySQL/database load, network bandwidth and generator resource use.
HTTP timings alone cannot locate the bottleneck or establish origin capacity.
Do not add a cache to make a failing capacity check pass.

## Edge staging, costs and release boundary

**Recorded staging state — 2026-10-21:** approved deployment
`https://seharadar-reader-staging.drfayaa.workers.dev`, version
`8ac0fd08-8db5-4b4b-982b-1f86ab00c38a`. Its temporary origin tunnel is intentionally
stopped, so fresh requests return uncached 503. The local reader remains available.
See [`../CF.MD`](../CF.MD#current-evidence-and-handoff--2026-10-21) for exact lifecycle,
metadata, persistence, log-privacy and failed capacity results. The original edge
gate failed with 99.686% errors; bounded lower-rate success does not replace it.
Local 99.775 RPS/zero errors/p95 147.479 ms/p99 296.634 ms also missed strict 100 RPS.

Final production-like Docker build passed at **2026-10-21T17:21Z**: strict
TypeScript, **39 Bun tests passed / 772 assertions**, and Vite SSR build. Docker
config image ID:
`sha256:39d5536ed9d23c5ca98d4c2c3e7ee8f4d22fcda3e8ff990e3a58e4a21c5f15fe`.
The build includes the full reader source with SEO, thumbnails, captions and the
RSC path-decode fix. Existing staging version/metadata above remain unchanged;
subsequent changes were test-only. Verification covered affected boundaries and
reader-focused checks; **the full application backend suite was not rerun**.

Initial screenshots exposed a navigation issue fixed in source, without final
visual verification. After the Ego session disappeared, the user explicitly chose
**“Leave visual check pending”**: final **1440/390px thumbnail/navigation/caption
inspection is user-deferred**. Native login, actual 50 MiB upload, Telegram and
ChangeDetection WebSocket round trips have not been verified live at edge.
Full evidence files remain ignored local state under `public-web/evidence/`.
Parent `SehaRadar-8siq` remains pending capacity; no migration completion is claimed.

For an approved staging rerun, first establish a temporary HTTPS tunnel to isolated
smoke `ui`, then use `apply_patch` to set only staging
`GHOST_CONTENT_API_ORIGIN` in `public-web/wrangler.jsonc` to that verified origin.
Do not use the eventual production hostname as the smoke origin. Privately provision
the staging Content API secret separately; the reader must never receive an Admin key.
With approved staging credentials available to Docker:

```sh
docker run --rm epinews-smoke-public-web-checks:local bun run build:staging
```

That disposable build alone does not deploy or retain its output. For packaging
and an explicitly approved staging deployment in the same container, after rebuilding
the checks image with the temporary configuration:

```sh
docker build --target build -t epinews-smoke-public-web-checks:local public-web
docker run --rm -e CLOUDFLARE_API_TOKEN -e CLOUDFLARE_ACCOUNT_ID \
  epinews-smoke-public-web-checks:local sh -c \
  'bun run build:staging && bun run dry-run && bunx wrangler deploy --config dist/server/wrangler.json'
```

Record the actual deployed version and verify lifecycle/recovery before load tests.
Pause/unpause the temporary tunnel for same-origin recovery tests: stopping and
restarting a quick tunnel can allocate another hostname. At the end stop the tunnel,
restore staging origin to empty with `apply_patch`, and record the resulting
uncached 503. These steps do not authorize production operations.

Local smoke checks do not establish Cloudflare edge acceptance. The user confirmed
**`origin.seharadar.com` on 2026-10-21** as the eventual origin hostname. This
confirms the name only; production DNS configuration and cutover still require
explicit approval. Further edge staging needs independent origin
reachability, forwarding/cookie/upload
checks, route-precedence/recursion verification and measured live Worker costs.
No test script deploys, configures DNS or changes production. Production cutover still
requires explicit approval and the main plan's verification/rollback procedure.

[Cloudflare Workers Standard pricing](https://developers.cloudflare.com/workers/platform/pricing/)
was checked against official docs on 2026-10-21; read-only account inspection
confirmed **Workers Paid**. It starts at **$5/month**,
including **10 million requests** and **30 million CPU milliseconds/month**;
additional usage is **$0.30/million requests** and **$0.02/million CPU ms**.
At sustained 100 requests/sec for 30 days, requests alone total **259.2 million**:

```text
$5 + (259.2 - 10) × $0.30 = $79.76/month before CPU
CPU increment = max(0, measured monthly CPU ms - 30,000,000) / 1,000,000 × $0.02
```

Included quotas are account-wide allocations, not guaranteed dedicated reader
capacity. Estimate from actual billable Worker invocations and CPU, not page
visits: navigation and media may add requests. Static asset pricing differs;
Ghost hosting, bandwidth and other products are additional. Reconfirm current
pricing and account usage before approval. Neither this estimate nor a tool's
threshold result is a capacity, cost, staging or production acceptance claim.
