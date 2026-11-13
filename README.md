# EpiNews

## Managed-draft acceptance — 2026-11-07

Ghost and Telegram retain their existing publish/delete and replay behavior.
The `draft_actions` module now owns acceptance, connection/session-lock lifetime,
atomic feedback plus action intent, and post-commit Ghost mutation or reconciliation.
The two adapters validate requests and return their existing responses. This reduces
duplicated protocol knowledge; it is not a new editorial feature or a measured
performance improvement.

Source `da15ec5` passed **65 focused tests**, real-Ghost action checks and persistence
after container recreation in isolated staging. Production rollout is tracked
separately in [Fayaalink deployment status](deployment/FAYAALINK.md).
See [domain language and module ownership](CONTEXT.md) and
[operator verification](deployment/OPERATORS.md). Historical checkpoints below do
not supersede the current deployment record.

**Cloudflare public reader — isolated staging, capacity blocked (2026-10-21):**
the independent uncached Ghost reader is in [`public-web/`](public-web/README.md).
See [`CF.MD`](CF.MD) for verified evidence, unresolved capacity/browser gates and
the conditional production cutover/rollback handoff. Production routing is unchanged.

**SoloeJev — source-only, 2026-10-19:** new automatic jobs use prospective
`source-editorial-v1`: saved source/freshness → one direct Jev request asking about
public health and editorial preferences → Arabic generation only when eligible →
Ghost delivery bound to that exact qualifying assessment. No significance/novelty
gate or classifier.dev call applies on this lane. The worker's first startup persists
the cutover boundary; existing jobs/drafts remain legacy-held with no automatic
history replay. API startup does not activate it. Telegram fast-track and human
like/publish or ignore/delete actions retain their contracts. Use `source-assessment
JOB_ID` and `source-assessment-retry JOB_ID [--request-id UUID]`; new reassessment is
refused once a story exists. Diagnostic bodies stay private in PostgreSQL.
See [current operator contract](deployment/OPERATORS.md#soloejev-source-policy--source-only-2026-10-19)
and [conditional cutover/rollback](deployment/FAYAALINK.md#soloejev--rollout-handoff-only-2026-10-19).
Historical classifier/post-generation assessment instructions below do not authorize
legacy release after cutover. No production rollout is authorized by this implementation.

Source/smoke acceptance is complete: the built-image suite ran **572 tests**
(3 skipped; 9 previously recorded date-related failure assertions), with all new
regressions passing. The additional cutover concurrency check passed in the
28-test source suite. Real Ghost draft/actions, privacy and recreation persistence
passed under `epinews-smoke-source-editorial-20261019-r3`; providers were synthetic.
Smoke is stopped with its worker held. Representative real-Jev/human-label
comparison and deployed-state inventory remain required before rollout.

**Homepage routing update — deployed 2026-10-15:** `/` permanently redirects (301) to `/news/`. The latest weekly issue and its empty/error states are at `/weekly-newsletter/`; navigation links there. Previous issues remain at `/tag/weekly-newsletter/`. Production routing/privacy and desktop/mobile checks passed; older root-as-newsletter references below describe prior checkpoints. See [deployment and rollback](deployment/FAYAALINK.md#homepage-routing--2026-10-15).

**Production — 2026-10-15:** [seharadar.com](https://seharadar.com) is the canonical address; `epinews.fayaa92.sa` permanently redirects there with paths and queries preserved. Staff use [seharadar.com/ghost/](https://seharadar.com/ghost/). Source/build context is `/srv/apps/source/SehaRadar`. See [domain cutover and rollback](deployment/FAYAALINK.md#production-domain--2026-10-15); deployment records below are historical checkpoints.

EpiNews is an Arabic public-health news and newsletter publication. It discovers articles from ChangeDetection.io sources (RSS/Atom feeds or landing pages), captures each article separately, and retains immutable model-generated snapshots in PostgreSQL. Ghost at `/ghost/` is the sole editor: opt-in `EPINEWS_GHOST_ONLY=true` delivers newly activation-eligible stories once as drafts through the durable outbox. Under the user-approved contract, human publication of an individual article in Ghost makes it public and approves it for newsletter inclusion under the existing eligibility rules. Readers see published news and weekly issues; drafts and scheduled posts stay private. Staff edit and provide coverage feedback in native Ghost; the former weekly workspace is retired with 410. Active application code lives in `backend/` and `deployment/`; `frontend/` is archival source and is not bundled in the UI image. Newsletter email delivery and subscriber management remain outside scope; Ghost staff-account transactional email is configured separately.

**Local public-news acceptance — 2026-10-14, before LIVE cutover:** public news is locally deployed. Built Ghost route-boundary tests, local read-only HTTP three-tab/news/staff/API privacy checks and isolated real-Ghost checks with Edition and copied active `manfath-newsroom` passed. The [acceptance record](deployment/GHOST.md#local-public-news-acceptance--2026-10-14) covers full articles, native news pagination/order, exclusions/privacy, weekly root/archive, uploads and desktop/mobile inspection; fresh general finish review returned **SHIP** scoped to this change. Local Manfath theme/content are preserved and worker remains Created/held; automatic processing and hourly refreshes require an explicitly authorized resume. The old test-server deployment was unchanged at this checkpoint. Historical newsletter-only evidence is separate; that docs follow-up did not rerun full smoke ingestion or backend tests.

**Admin retirement — SehaRadar-kbs.6:** `/admin`, `/admin/` and every admin deep/asset link redirect to `/ghost/`. Story PATCH, approve and reject endpoints are retired unconditionally with HTTP 410, in both modes. Authenticated [operator CLI controls](deployment/OPERATORS.md) remain available. Full local runtime verification and old test-server retirement remain pending; the authorized LIVE deployment below does not establish blanket retirement acceptance.

**Authorized LIVE deployment — 2026-10-14:** `https://epinews.fayaa92.sa` is deployed separately from `/opt/seharadar-test`. Source is `/srv/apps/source/EpiNews`; root/overlay Compose files and private `.env` are in `/srv/docker/epinews`; data is in `/srv/data/epinews/{postgres,mysql,changedetection,ghost-content}`. Coordinated backup `/srv/backups/epinews-migration-20261014-180727` preserved 19 sources, zero stories/jobs at cutover, Ghost's one published post and one draft Page, owner, **Newsroom publisher** integration, Manfath theme and logo. Server worker was explicitly authorized and started after checks with draft-first, approval and publishing true; generation configuration was privately reused from AiNews and assessment remains disabled like local. Local worker stays held and local app writers are currently stopped. See [LIVE evidence and operations](deployment/FAYAALINK.md#authorized-live-deployment--2026-10-14) for backend/smoke, live HTTP/privacy, provider/integration, native staff, layout/media and repeated recreation checks. Only web joins Caddy as `epinews-ui` on `caddy_default`; CD is loopback 19502; existing Cloudflare wildcard is unchanged. Final checks confirmed all 49 existing non-Caddy containers retained IDs/start times and stayed running; AiNews/EpiNews health returned 200. Initial discovery baselined 483 URLs from 18 sources; the preserved UN News — Health feed returns 404 and needs follow-up. No live generated article has been delivered. Old test-server issues remain open.


## Feature testing — smoke only

**Telegram `#source` fast-track — source-only, 2026-10-17:** a current human
group member can submit a new message/caption such as
`#source https://example.org/article-one https://example.org/article-two`.
Each URL independently uses the existing renderer and Arabic brief generator,
then publishes directly in Ghost without images. Only recorded manual submissions
bypass automatic discovery, screening, Jev, freshness and draft approval; ordinary
automatic jobs retain their gates. Edits are ignored and repeated URLs reuse their
durable job, never recreate deleted posts. Source dates control news ordering and
weekly eligibility, including historical/future weeks. See [operations and date
caveats](deployment/OPERATORS.md#telegram-source-fast-track--source-only-2026-10-17)
and [conditional rollout/rollback](deployment/FAYAALINK.md#telegram-fast-track--rollout-handoff-only-2026-10-17).
Implementation/smoke acceptance is complete: **456 tests / 3 skipped** in
73.386 seconds (65 plugin tests), including backend/plugin >100-result regressions;
real renderer/Ghost, recreation
persistence and inspected 1440/390px screenshots. Model/Telegram transport was
synthetic. Offline actual Hermes/PTB validation passed; see the operator evidence
for the pinned snapshot and native routing/task checks. Live privacy/membership,
caption reception and provider quality remain untested. Final backend build passed;
backend/worker are refreshed Created/held on the identical image recorded in the
operator evidence. All smoke services, including the database, are stopped;
normal Mac is untouched. Bead closure remains with the coordinator.
No production rollout is authorized by this checkpoint.

**Vote actions — deployed to production 2026-10-16:** new
**يستحق / 👍** votes publish the saved managed Ghost draft; **لا يستحق / 👎**
permanently deletes it. This applies to both Ghost editor/list controls and
Telegram. The first accepted action wins; existing feedback triggers nothing.
Captures, snapshots, feedback and delivery identities remain stored, and deleted
drafts cannot be recreated by the outbox. See [operator details](deployment/OPERATORS.md#vote-actions--deployed-2026-10-16)
and the [deployment record](deployment/FAYAALINK.md#vote-actions--deployed-2026-10-16).

Use the isolated **`epinews-smoke` Docker project for all new-feature testing**: automated checks, manual Ghost testing, browser/layout checks and persistence checks. Build it from the feature branch, verify the change, then merge the PR and deploy the tested commit only when requested.

**The entire normal local `epinews` stack remains stopped**, including its databases, Ghost, ChangeDetection, backend, UI and worker. Preserve its containers and volumes. Do not start, rebuild or recreate normal local services for testing without an explicit user override. Older local acceptance records below are historical, not startup instructions.

| Environment | Public site / Ghost | ChangeDetection |
| --- | --- | --- |
| Smoke — feature testing | `http://localhost:19080/` / `http://localhost:19080/ghost/` | `http://localhost:19500` |
| Normal local — stopped | `http://localhost:8080/` / `http://localhost:8080/ghost/` | `http://localhost:5000` |

Every test Compose command must supply `-p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml`. A branch or worktree alone does not isolate Docker resources. See [Tests](#tests) for commands. LIVE is separate; passing smoke or merging a PR does not deploy it.

## Small-host efficiency — deployed, 2026-10-31

`SehaRadar-41wr` reduces monitoring work without changing probe freshness or
editorial behavior. The sender stops scanning an empty queue after one read per
five-second batch (previously 64), while retaining concurrent sends and suppression
of dashboard-only alerts. Source verification reuses one HTTP client for the
monitor process lifetime. Capture Chrome concurrency defaults to one; set
`MAX_CONCURRENT_CHROME_PROCESSES=2` in the Compose interpolation environment only
when the host has sufficient headroom. ChangeDetection already uses one fetch worker.

The monitoring schema adds an `(ingested_at,event_id)` cursor index. Read-only
production inspection found 2,462,487 monitoring events, no matching index, and a
493 ms parallel full-table scan for the newest event. This is a measured query
bottleneck, not proof that indexing resolves the existing collection/spool faults.

**Existing databases:** before deploying the new initialization code, inspect the
named index's definition and `pg_index.indisvalid/indisready`, then apply
[`deployment/monitoring_events_ingested_index.sql`](deployment/monitoring_events_ingested_index.sql)
using `psql -X -v ON_ERROR_STOP=1 -f ...` outside a transaction. It builds the index
concurrently. Large live index builds cannot fit initialization's existing 500 ms
statement budget; complete this step first and verify both cursor query plans.
New empty databases receive the index during normal initialization. Production
deployment `SehaRadar-pt2x` built this index before restarting the application;
the live newest-event query improved from the earlier 493 ms scan to 0.090 ms.
See [deployment evidence and rollback](deployment/FAYAALINK.md#small-host-efficiency--deployed-2026-10-31-seharadar-pt2x).

Follow-up `SehaRadar-oq37` deployed bounded, faster canonical/replay passes while
monitoring is over 65 seconds behind, with fair transaction mutual exclusion and
automatic return to normal cadence. The monitor-only rollout preserves all nine
production overlays. Historical collection caught up at `21:41:47Z`; final normal
observations and API checks reported fresh/zero lag. Source-verification coverage
remains partial and the 34 historic missing-body identities are preserved. Its
72,000-event capacity check and 56 focused final-image checks passed. Offline overlapping capture/PDF
jobs peaked at about 1.04 GiB combined; this is not full-stack 2-vCPU/4-GB
acceptance. Prefer 8 GB RAM for EpiNews plus Sultan. See the
[catch-up, inventory and sizing record](deployment/FAYAALINK.md#monitoring-catch-up-repair--deployedrecovered-2026-10-31-seharadar-oq37).

Focused Docker checks passed 161 tests with 14 optional skips across the monitoring
engine, real PostgreSQL event/verification/recovery checks and real-clock source
freshness/failure checks. The 72,000-event capacity stress case was excluded; the
full application suite and simultaneous capture/PDF resource acceptance were not run.
The built backend image passed eight additional focused checks. The concurrent SQL
script ran twice against 20,000 synthetic rows with data preserved and a valid/ready
index. Compose configuration and `git diff --check` passed. Compose staging was waived.

These changes do not establish that the complete production workload fits 2 vCPU /
4 GB. Earlier container RAM measurements exclude the host-side shared Hermes bot
runtime and other non-container dependencies. Retain the separate VPS migration
inventory and capacity acceptance before cutover.

## How it works

![SehaRadar workflow: sources are checked daily, screened, written by AI, reviewed by you, illustrated and published in Ghost, then shared to social media and summarised in a weekly email](docs/workflow/seharadar-workflow.png)

The diagram is a historical workflow illustration: its separate EpiNews review, social sends and weekly email arrows are superseded by the Ghost editorial workflow below. Public individual articles now follow the approved human-publication contract; the diagram is not implementation evidence for it. Solid arrows denote built steps at the time, dashed arrows planned steps, and cyan arrows user actions. The diagram is drawn with [Diagrams](https://diagrams.mingrammer.com/); edit `docs/workflow/workflow.py` and run `python docs/workflow/workflow.py` (needs Graphviz) to redraw it.

## Current appearance

Historical screenshots of the individual-news build, using sample stories marked «مثال». They do not establish acceptance of the approved three-tab news/newsletter contract.

### Public site «رادار صحة»

| Light | Dark |
| --- | --- |
| ![Public site, light mode, desktop](docs/screenshots/site-light-desktop.png) | ![Public site, dark mode, desktop](docs/screenshots/site-dark-desktop.png) |

| Mobile, light | Mobile, dark |
| --- | --- |
| <img src="docs/screenshots/site-light-mobile.png" alt="Public site, light mode, mobile" width="300"> | <img src="docs/screenshots/site-dark-mobile.png" alt="Public site, dark mode, mobile" width="300"> |

### Editorial dashboard (`/ghost/`)

Review and edit generated drafts in Ghost, then publish approved individual articles to release them publicly and approve them for newsletter preparation. Drafts and scheduled posts remain private. Coverage feedback lives in the managed draft editor; `/ghost/staff-weekly/` and its data/previews are retired with 410. Publish weekly issues to make them public. The retained `docs/screenshots/newsroom-*.png` images show the retired EpiNews UI and are historical evidence, not current instructions.

### Brand kit

Logo files are in [`docs/brand/`](docs/brand/):

| File | Use |
| --- | --- |
| `seharadar-logo-square.png` | Original square artwork: X and Instagram profile pictures (both platforms crop it to a circle themselves) |
| `seharadar-logo-glow-transparent.png` | Navy removed, glow only: dark backgrounds only (it disappears on white) |
| `favicon-32.png`, `favicon-64.png`, `apple-touch-icon-180.png` | Browser tab and phone home-screen icons |

Fonts: Noto Naskh Arabic (SIL Open Font License), bundled with the theme.

## Repository layout

```text
backend/
  newsletter/{__init__,app,articles,db,digest,images,publication,screening,services,social,staff,worker}.py
  requirements.txt
frontend/{index.html,app.js,styles.css}  # archival admin source; not bundled
deployment/{nginx.conf,changedetection_bootstrap.py,epinews_render.py,fetch_guard.py,browser-entrypoint.py,browser-chrome.py}
deployment/{ghost-entrypoint.sh,19-ghost-origin.envsh,edition/,seharadar/}
tests/newsletter/
  {test_backend,check_fetch_guard,check_browser,check_browser_kernel,fixture,smoke}.py
  compose.smoke.yml
Dockerfile
docker-compose.yml
```

The Python package remains `newsletter`; the application image installs it at `/app/newsletter`.

EpiNews uses `EPINEWS_*` environment settings, an `epinews` Compose project and EpiNews image names. The existing PostgreSQL role/database and four external storage volumes retain their `newsroom` identifiers to preserve data. The active Ghost theme remains the persisted editorial choice. Legacy admin routes redirect and editorial mutation routes return 410.

## Getting started

Requires Docker Engine/Desktop with Docker Compose v2 supporting `--wait`. Run commands from the repository root.

For feature testing, follow [Tests](#tests) using smoke only. The configuration defaults below describe the normal installation for reference; they do not authorize starting it. Normal local setup or maintenance requires an explicit user override of the stopped-stack policy.

```sh
cp .env.example .env
cp .env.example .env.local
```

Edit `.env` before starting and set `APP_TOKEN` privately in `.env.local`, which backend/worker load directly. Explicit Compose environment settings take precedence over `.env.local`; configure those through `.env`. EpiNews uses these settings:

> **Existing data:** Compose explicitly attaches `newsroom_database`, `newsroom_changedetection`, `newsroom_ghost_mysql`, and `newsroom_ghost_content` as external volumes. Containers retain the EpiNews name. These volumes must exist before startup; do not remove them. The worker is held after restoration; resume it only when explicitly requested.

| Setting | Default / purpose |
| --- | --- |
| `UI_PORT` | `8080` — public Ghost site, Ghost dashboard and proxied API |
| `CHANGEDETECTION_PORT` | `5000` — ChangeDetection UI |
| `POSTGRES_PASSWORD` | `newsroom-local` — existing local database password |
| `CHANGEDETECTION_API_KEY` | `epinews-local-cd-key` — shared by ChangeDetection, backend and worker |
| `APP_TOKEN` | Required before Compose startup; Compose sets `EPINEWS_REQUIRE_AUTH=true`, and backend fails closed when empty |
| `LLM_BASE_URL` | `https://api.openai.com/v1` |
| `LLM_API_KEY` | Empty — supply your model provider's key |
| `LLM_MODEL` | `gpt-4o-mini` — use a model available to your account |
| `POLL_INTERVAL_SECONDS` | `30` — worker synchronization/processing loop interval in seconds |
| `DISCOVERY_INTERVAL_HOURS` | `24` — automatic article discovery per source (0–720); production `fayaalink` overrides this to `1` (hourly, verified 2026-10-15); operator `sync` checks immediately; failed discoveries retry hourly |
| `DISCOVERY_NEW_ONLY` | `true` — a source's first successful discovery records the articles already listed without generating them |
| `SOURCE_MAX_AGE_DAYS` | `7` — positive integer; article publication age in calendar days, inclusive cutoff, using `EPINEWS_TIMEZONE` |
| `NEWSLETTER_EPI_WEEK` | `mmwr` — epidemiological week numbering: `mmwr` (US CDC, Sunday–Saturday) or `iso` (WHO/ECDC, Monday–Sunday) |
| `NEWSLETTER_WEEKDAY` | `sunday` — weekday (in `EPINEWS_TIMEZONE`) for a new draft covering the week that just ended (use `monday` with `iso`); empty disables automatic creation, not hourly owned-section refresh |
| `EPINEWS_TIMEZONE` | `Asia/Riyadh` — time zone (IANA name) for source freshness, newsletter weeks, the issue date and the schedule; Saudi time is UTC+3 all year |
| `SOCIAL_WEBHOOK_URLS` | Empty — retained configuration inventory only; individual-article sends are retired and the worker never sends them |
| `IMAGE_OUTPUT_FORMAT` | Empty (provider default, PNG for OpenAI) — `jpeg` makes new illustrations JPEG, which Instagram publishing requires |
| `ASSESSMENT_ENABLED` | `false` — holds new source-policy work until enabled with valid Jev configuration; takes precedence over legacy `TYPESAFE_ENABLED`. Classifier settings are retired after prospective cutover. |
| `TYPESAFE_API_KEY` | Empty — dedicated server-side TypeSafe credential; never reused from text/image providers |
| `TYPESAFE_MODEL` | `jev-1.13.0` — pinned model; confirm account access before rollout. An explicit empty or unpinned value is invalid, not a fallback |
| `EMBEDDING_MODEL` | Empty — possible-duplicate embedding requests disabled for the initial release. Optional `EMBEDDING_BASE_URL` (`https://api.openai.com/v1`), `EMBEDDING_API_KEY`, `DUPLICATE_THRESHOLD` (0.85), `DUPLICATE_WINDOW_DAYS` (14) |
| `EPINEWS_GHOST_ONLY` | `false` — explicit opt-in to automatic Ghost draft intent for newly activation-eligible stories; overrides the legacy approval flag for these stories |
| `EPINEWS_REQUIRE_APPROVAL` | `true` — legacy generation policy when Ghost-only mode is false; pending snapshots have no editorial UI or approval endpoint (see below) |
| `GHOST_PUBLIC_URL` | `http://localhost:8080` — canonical public origin; align port with `UI_PORT`; no path/query/credentials |
| `GHOST_DB_PASSWORD` | `ghost-local` — replace before deployment |
| `GHOST_DB_ROOT_PASSWORD` | `ghost-root-local` — separate MySQL root password; replace before deployment |
| `GHOST_ADMIN_API_KEY` | Empty — dedicated integration's `id:secret`, backend/worker only |
| `GHOST_PUBLISHING_ENABLED` | `false` — first enabled startup persists activation in PostgreSQL |
| `GHOST_MAIL_FROM` | `epinews@localhost` — configure a verified transactional sender |
| `GHOST_SMTP_HOST`, `GHOST_SMTP_PORT` | `127.0.0.1`, `587` — deliberately non-working local default; supply SMTP provider |
| `GHOST_SMTP_SECURE` | `false` — STARTTLS on 587; use `true` for implicit TLS on 465 |
| `GHOST_SMTP_USER`, `GHOST_SMTP_PASSWORD` | Empty — transactional SMTP credentials, Ghost only |

Use an OpenAI-compatible endpoint including its API prefix, not the full chat-completions URL. The backend appends `/chat/completions` and requests JSON-object output. For OpenRouter, set:

```dotenv
LLM_BASE_URL=https://openrouter.ai/api/v1
LLM_API_KEY=your-provider-key
LLM_MODEL=openai/gpt-4o-mini
```

For Google Gemini, use its OpenAI-compatible endpoint with a Gemini API key (verify JSON-object output with a test article before relying on it):

```dotenv
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
LLM_API_KEY=your-gemini-key
LLM_MODEL=gemini-2.5-flash  # or a newer Gemini model your key can use
```

Keep OpenAI for illustrations unless your image provider offers `POST /images/generations` with inline `b64_json` at `1536x1024`; set `IMAGE_API_KEY` explicitly when text and images use different providers.

`.env.example` contains only the settings listed above. Keep `.env` private and uncommitted.

Start the isolated test stack with the [dedicated smoke runner](#dedicated-docker-smoke-test). Its browser entry points are:

- Public news: <http://localhost:19080/news/>
- Latest published weekly issue: <http://localhost:19080/>
- Sole editorial dashboard: <http://localhost:19080/ghost/> (legacy `/admin` and all deep/asset links redirect here)
- Native editorial dashboard and managed-draft feedback: <http://localhost:19080/ghost/>
- ChangeDetection (CD): <http://localhost:19500>

Both published ports bind to loopback. PostgreSQL (`database:5432`) and MySQL (`ghost-db:3306`) have no host ports. Ghost listens internally at `ghost:2368`. Compose supplies `DATABASE_URL`, `CHANGEDETECTION_URL`, and `GHOST_API_URL=http://ghost:2368`; backend/worker also receive the trusted `GHOST_PUBLIC_URL` for canonical headers on internal Ghost requests. Backend and worker initialize PostgreSQL on startup; Ghost initializes MySQL after its authenticated readiness check passes. The eight-service stack retains the original PostgreSQL/CD volumes and adds `ghost_mysql` and `ghost_content`.

Complete [Ghost owner, theme and publishing setup](deployment/GHOST.md) before enabling publication. Image pins: Ghost `6.67.0-alpine`, MySQL `8.4.8`. Edition is checksum-pinned upstream source with its compiled assets and MIT license; see [provenance](deployment/edition/PROVENANCE.md).

The CD image's bootstrap sets and enables its API key from the configured `CHANGEDETECTION_API_KEY` on every start, including with an existing datastore. No manual API-key copy from the CD UI is needed. This key protects the CD API, not its web UI.

### Shared deployments and secrets

Replace the local database password and CD API key, and set a strong `APP_TOKEN` before sharing access. Generate a separate value for each with:

```sh
openssl rand -hex 32
```

Load `APP_TOKEN` privately for the operator CLI; API clients send `Authorization: Bearer <token>`. Compose requires it even on loopback. Ghost staff authentication is separate; the operator token does not sign staff into Ghost. Place shared access behind a TLS reverse proxy/access-control layer and protect the CD UI separately; retain loopback bindings.

Set `GHOST_PUBLIC_URL=https://your-public-domain` behind TLS ingress and only allow that host at the outer proxy. Nginx forwards this configured canonical host (including port) and protocol, replacing incoming `Host`, `X-Forwarded-Host`, `X-Forwarded-Proto` and client-chain headers. It never trusts an arbitrary external forwarded protocol. HTTP-to-HTTPS redirects belong at the TLS ingress; do not publish the inner HTTP listener directly with an HTTPS origin. Do not apply the former admin CSP to Ghost; Ghost retains its own headers and script requirements. Ghost uploads allow 50 MiB; the EpiNews API retains its 128 KiB request limit.

Compose interpolates `POSTGRES_PASSWORD` directly into `DATABASE_URL`. Special characters in URL credentials require percent-encoding, which the current interpolation does not perform; a generated hexadecimal password avoids this mismatch.

Changing `POSTGRES_PASSWORD` after the database volume exists does **not** change the stored PostgreSQL role password. Update the `newsroom` role password in PostgreSQL as well (for example, interactively using `docker compose exec database psql -U newsroom -d newsroom`, then `\password newsroom`), align `.env`, and recreate the services. Do not delete the data volume to rotate a password.

After changing smoke environment settings, recreate only affected smoke services, for example `docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml up -d --build --wait backend ghost ui`; a plain restart does not reload environment settings into existing containers. The normal local stack remains fully stopped.

## Editorial workflow

1. **Topics:** Use authenticated operator `topics`, `topic-add`, `topic-set` and `topic-delete` for names and model guidance. The model assigns immutable snapshot topics. Only empty topics can be deleted; at least one must remain. Edit delivered article tags in Ghost.
2. **Sources:** Use operator `source-add` for a public HTTP(S) RSS/Atom feed URL (preferred) or discovery landing-page URL and title. This creates a CD watch using HTML requests, checking daily. Its first discovery records listed articles; only later articles are generated (`DISCOVERY_NEW_ONLY`). See [Sources](#sources). Direct article URLs are not standalone sources. Operator `source-set` pauses/resumes sources; existing stories remain.
3. **Manage/import:** CD owns watches. Use its UI for bulk import, settings, check frequency and manual rechecks, then operator `sync`. Automatic discovery runs per source once per `DISCOVERY_INTERVAL_HOURS` (daily by default; hourly after failure); manual `sync` discovers for every active source immediately. Sync imports watches and listing snapshots. Feeds use CD's guarded HTTP client and supply item links (including sibling hosts, such as `tools.cdc.gov` to `www.cdc.gov`); other pages use the guarded browser for same-host discovery, bounded to 100 candidates and 25 unseen URLs per source per sync. No recursive archive crawl or forced CD recheck occurs. Deleted watches disappear after synchronization and stop receiving new claims; captured history and Ghost edits remain. Operator inspection reads saved data without rechecking websites.
4. **Processing:** Each article is captured through the guarded browser and saved before assessment/generation. After prospective SoloeJev cutover, source-policy jobs assess freshness and the two source questions before Arabic generation; provider failures and uncertainty have independent durable retries, without spending generation attempts. Generation requires `LLM_BASE_URL`, `LLM_API_KEY` and `LLM_MODEL` and allows an initial attempt plus one retry after 30 seconds using saved text. Exhausted generation jobs retire with evidence intact. Legacy automatic jobs remain held. Inspect source errors, job policy and assessments through the operator CLI. Invalid/inaccessible content never substitutes landing-page text; empty discovery queues nothing.
5. **Review/edit/approve in Ghost:** With `EPINEWS_GHOST_ONLY=true`, newly activation-eligible briefs receive atomic draft intent under claim fencing, regardless of `EPINEWS_REQUIRE_APPROVAL`. Source-policy initial delivery requires the exact qualifying source assessment bound at generation, plus fresh source dates; no timeout bypass or post-generation significance gate. Editors finish delivered drafts, citations, tags and images in Ghost. Human publication releases the article and approves weekly inclusion; scheduled/draft posts remain private. Snapshot `review_status='pending'` is not human approval. Topic is appended as a public tag; internal Jev tags describe only the original evidence. Locate delivered posts by `ghost_post_id` at `/ghost/#/editor/post/{ghost_post_id}`.
6. **Initial delivery/recovery:** Activation is persisted once; no automatic historical backfill. Disabled publishing or missing credentials pause delivery without removing eligibility. Delivery retries reconcile identities and uncertainty barriers, never overwrite Ghost edits or force-create after ambiguity. Generation and delivery status/retry are independent. Confirmed handoff is not current public status; snapshots do not mirror Ghost edits.

**Legacy mode is not an editorial fallback.** `EPINEWS_GHOST_ONLY=false` preserves legacy generation policy but has no editorial UI. With `EPINEWS_REQUIRE_APPROVAL=true`, new snapshots remain pending without automatic delivery intent and cannot be approved through the retired endpoints. With approval false, newly activation-eligible stories retain legacy direct-publication intent, not draft-first behavior. The public-news change does not authorize disabling approval or changing generation mode. Do not disable approval to emulate Ghost-only drafts. Existing queued intent is preserved; historical migration requires a fresh inventory and explicitly approved IDs through the [scoped operator procedure](deployment/OPERATORS.md#scoped-pending-migration--preparation-only-until-authorized-rollout).

**Coverage feedback in Ghost:** saved managed drafts show «هل يستحق هذا الخبر التغطية؟» with like/ignore/clear controls outside the article. Native staff session and post-edit authorization are required. Votes guide future coverage assessments without changing this draft. The independent `/ghost/epinews-feedback/{postid}/` bridge forwards `APP_TOKEN` internally; Ghost and backend read the same private `.env.local` token. The versioned installer requires Ghost 6.67.0 and verified insertion anchors. The former `/ghost/staff-weekly/` workspace, data and staff-preview routes, and `/api/staff/weekly` are retired with 410; do not use them.

**Retired mutations:** `PATCH /api/stories/{id}`, `POST /api/stories/{id}/approve`, `POST /api/stories/{id}/reject` and individual-article `POST /api/stories/{id}/social` return 410. Source/topic configuration, pipeline inspection/recovery, feedback, calibration and weekly-draft preparation retain authenticated operator access. Legacy social sends/resends remain retired; the optional Buffer integration below is separate.

### Historical screening: health relevance and duplicates (superseded)

Historical pre-SoloeJev contract below, not current configuration instructions.
Jev `source-editorial-v1` replaces the health classifier; see the current
[source-policy operator contract](deployment/OPERATORS.md#soloejev-source-policy--source-only-2026-10-19).
The user-authorized complete classifier configuration retirement requires
`RELEVANCE_FILTER_URL`, `RELEVANCE_FILTER_API_KEY`, `RELEVANCE_SKIP_CONFIDENCE`
and `CLASSIFY_API_KEY` to be absent from active Compose and production environment
files. Do not preserve private classifier configuration as active inventory.
Legacy compatibility code and saved evidence remain. This documents the required
configuration, not completion of the production rollout.

**Source freshness (deployed 2026-10-16; production worker held):** after article capture commits, generation requires an actual article publication date between today minus `SOURCE_MAX_AGE_DAYS` (default 7) and today, inclusive, in `EPINEWS_TIMEZONE` (default Asia/Riyadh). For example, on 16 October the default accepts 9–16 October. Older jobs become `skipped`; missing/future dates hold with informative errors, consume the existing initial-plus-one-retry budget and then remain `retired`. Saved captures and identities remain intact; capture/discovery/feed dates never substitute for the article date. Initial Ghost creation rechecks queued stories before classifier/image work and immediately before its durable write barrier; stale/missing/future outbox rows become `blocked`, and explicit publication retry rechecks the gate. Delivered identities, discovered existing posts and uncertain-write reconciliation run first, preserving Ghost-owned edits. Existing Ghost posts and weekly issue selection are unaffected.

After capture, the health classifier is a mandatory positive gate before generation. Disabled, unavailable, malformed or uncertain checks hold the saved job for retry; duplicate detection remains optional and fail-open.

- **Health relevance** (`RELEVANCE_FILTER_URL`, default `https://classifier.dev`). The title and first 6,000 characters must receive the health label at confidence **≥0.7**. This is confidence in health classification, not a quality score. A confident non-health answer still skips generation (`RELEVANCE_SKIP_CONFIDENCE`, default 0.85); all other answers retry. `generation-retry JOB_ID` rechecks rather than bypasses, including historical override flags. Positive passes carry `positive-health-v1`; old scores alone cannot authorize delivery. Initial delivery requires the classifier enabled and a versioned positive pass, rechecking saved content when that pass is missing. Captures remain saved through outages. No embedding or generation is purchased for a failed gate.
- **Possible duplicates** are disabled by default (`EMBEDDING_MODEL=`), including when text/image credentials are configured. To opt in, set a model such as `text-embedding-3-small` at `EMBEDDING_BASE_URL`. Each article becomes a text embedding (a numeric fingerprint of its meaning) and is compared with articles that produced stories in the last `DUPLICATE_WINDOW_DAYS` (14). Similarity at or above `DUPLICATE_THRESHOLD` (0.85) records an advisory duplicate flag for operator inspection; nothing is dropped automatically. Editors compare and discard unwanted drafts in Ghost. An empty `EMBEDDING_API_KEY` reuses `LLM_API_KEY` or `IMAGE_API_KEY` only when its provider host matches. Disable through the **model**, not by clearing credentials: same-host key reuse can otherwise keep requests enabled. Stored embeddings and flags remain available; disabling does not erase them. Health screening and human Ghost publication decisions remain independent.

### Historical draftability gate (TypeSafe/Jev, superseded)

Historical story-owned gate below. It cannot release legacy initial deliveries
after cutover, and its retry endpoint rejects source-policy stories.

Assessment is **disabled by default**: Compose, `.env.example` and standalone startup use `ASSESSMENT_ENABLED=false`, with a blank `TYPESAFE_API_KEY` and pinned `TYPESAFE_MODEL=jev-1.13.0`. `ASSESSMENT_ENABLED` takes precedence over the legacy `TYPESAFE_ENABLED` flag; Compose maps the effective value to the legacy container variable for compatibility. These are deployment defaults, **not evidence of live configuration or model availability**: existing `.env`, shell overrides and already-created containers retain their own values. No live settings are changed by updating these files. Before an authorized opt-in rollout, explicitly set `ASSESSMENT_ENABLED=true`, configure the pinned model and a private TypeSafe key, and retain `EMBEDDING_MODEL=` in the deployment environment. Verify that the account can use the pinned model. Recreating services applies environment changes; restarting existing containers does not. Keep a held worker stopped until its restart is explicitly authorized.

The adapter uses `typesafe-sdk==0.7.2`, fixed endpoint `https://api.typesafe.ai` and versioned rubric **`draftability-v1`**. The fidelity decision has stable machine labels **`draftable` / `non_draftable`** (display: Draftable / Non-draftable). Draftable means the attributed source supports all material claims and qualifications **and** reports a substantive, meaningful public-health development. Routine periodic reports, including a week-22 influenza/vaccination report, fail unless they identify a meaningful development such as outbreak escalation, a material trend change, changed guidance or a consequential service/policy change. Missing comparison coverage is unknown, not proof of novelty. Public-health significance and updates retain descriptive 0–4 scores; **no numeric score threshold or weighted quality total controls the gate**. Evidence-strength assessment is removed. Historical evidence/overall columns remain intact; new rows leave them null.

Only a current-model/current-rubric/current-snapshot `draftable` decision at confidence **≥0.7** permits initial Ghost draft creation. Confidence concerns the complete draftability decision, not quality. A confident `non_draftable` blocks the outbox; uncertain decisions retry. Disabled, missing, failed, invalid, stale or inconclusive assessment holds delivery indefinitely: **no five-minute bypass**. Deferral releases the publication claim so other work progresses. The gate also applies to historical undelivered draft intent, including legacy approved snapshots; cached old tags never grant a pass. Existing delivered posts and uncertain-write reconciliation remain protected and run before gate checks. Legacy direct-publication intent is retained; Jev gates drafts, while the health classifier gates all initial deliveries. Deployment configuration and worker startup require separate authorization.

**Activation and revisions:** activation remains persisted once. Automatic assessments cover pending post-activation snapshots and existing undelivered draft intent needing the current gate, even if created before assessment activation. No historical outbox is created. Delivered or uncertain-write outboxes are excluded from automatic reassessment. Saved snapshots, prior results and frozen inputs remain intact; Ghost edits do not trigger reassessment. `health-v3` decisions never satisfy the new gate.

**Durable retries:** a dedicated worker loop processes assessments independently of generation and Ghost delivery. The adapter has a 60-second timeout and disables SDK retries (`max_retries=0`). Missing credentials, provider failures and invalid output schedule database-backed retries with exponential backoff from 30 seconds to one hour. Expired five-minute leases are recovered with the same backoff. Retries reuse frozen source, brief and coverage context without regenerating the story or changing approval/publication state.

The authenticated `POST /api/stories/{id}/assessment/retry` has two modes:

- **Empty request body** (or JSON `null`): immediately retries only a **failed current** assessment, preserving its frozen inputs. Pending, processing, complete, missing or outdated work returns 409. An empty JSON object `{}` is not this mode; it fails validation.
- **`{"request_id":"<UUID>"}`**: explicitly queues a new assessment with freshly frozen inputs. Reuse the UUID for replay; use a new UUID to reconsider a rejection. Both modes require a pending snapshot or undelivered legacy draft intent, enabled assessment and a pinned model. After a rejected draft passes reassessment, use `publication-retry STORY_ID`; retries never bypass either gate or clear uncertain-write barriers.

**API status and recommended order:** authenticated story inspection exposes assessment status, verdict, confidence, descriptive scores, preference, attempts and retry errors. Current draftable pending snapshots rank first, then independent preference tier, significance descending and ID ascending. Preference never determines draftability. Historical evidence/overall values remain inspectable but are not computed or used for new ranking. Publication status/error distinguishes deferred gate checks from blocked `non_draftable` decisions. Internal Ghost tags describe only the initial snapshot decision, confidence and rubric, never subsequent Ghost edits.

**Prospective editorial feedback:** operator `feedback STORY_ID like|ignore|clear` uses authenticated `POST /api/stories/{id}/feedback`. Labels are shared, not personal to a token or editor. Each event appends the saved EpiNews article snapshot, revision, attribution and dates to history; it does not edit the story or Ghost article. Relabelling replaces the active example; clearing removes it from future examples without deleting history. Neither action rewrites existing assessments or issues; publishing or discarding in Ghost never implies feedback.

Assessments freeze the latest active label per story as of their cutoff, excluding the target story. Examples use frozen event snapshots, newest within each label, bounded to **12 examples / 8,000 UTF-8 bytes**. When both labels exist, each has at most six examples; when only one exists it may fill the limit. Whole examples that exceed the budget are omitted and counted. Retry reuses this frozen context; a new explicit reassessment can capture newer feedback. Missing examples yield neutral preference, and omitted examples mean incomplete context.

**Calibration:** operator `calibration` uses authenticated `GET /api/preferences/calibration` to compare each story's first non-clear label with the prediction captured **before its first feedback event**, even if that event was a clear. Only a prediction already complete at that boundary is saved for comparison; an unfinished or absent prediction never becomes a hindsight result when it later completes. Relabel/clear events do not rewrite that comparison. Counts include labelled, predicted, confident directional, agreement, false favour, false downrank and neutral. Agreement divides matches by directional predictions with confidence **at least 0.7**; neutral and uncertain predictions are excluded from that denominator. Results include model/rubric breakdowns and Monday-start ISO weekly groups of first-label dates in `NEWSROOM_TIMEZONE` (default `Asia/Riyadh`), independent of newsletter epidemiological-week numbering.

**Disable/hold:** `ASSESSMENT_ENABLED=false` now holds new drafts; it is not a delivery bypass. Generation can continue only with a positive health-classifier pass. Existing Ghost editing/publication and reconciliation remain available. Preserve assessment rows, activation, snapshots and delivery barriers. Recreate services only during an authorized rollout and keep held workers stopped.

**Article images — approved source-only `SehaRadar-zyb`, 2026-10-18:** new captures save main source image bytes with `image_policy='source-first-v1'`, selecting `og:image`, then structured image metadata, then the first article image. Already-captured jobs with NULL policy keep legacy behavior; no backfill. Source images accompany Ghost drafts with source credit and no AI label. Explicit corrupt-source upload rejection (400/415/422) lets text delivery continue with captured evidence preserved.

For missing/rejected source images, only the worker may generate an AI illustration **after confirmed Ghost publication** via native publish, like, publish button or fast-track (which publishes immediately). The image may appear shortly after publication. Generation has at most **ONE** attempt, durably recorded by `image_attempted`; failure, crash or unknown outcome is not rebilled. Saved bytes and the Ghost upload URL are reused for upload retries; an uncertain image-only PUT is never resent. Preserve editor images and do not restore a delivered source image removed by an editor. Existing title/body/status remain untouched. Weekly issues reuse each article's same Ghost image URL with safe alt/caption, track images in revisions and never generate separately.

AI fallback defaults to `IMAGE_MODEL=gpt-image-2` at `IMAGE_BASE_URL=https://api.openai.com/v1`. Set `IMAGE_API_KEY` for a separate credential; an empty value reuses `LLM_API_KEY` only when both base URLs share a host. The provider must support `POST /images/generations` with a `1536x1024` image returned as inline `b64_json`. These settings do not change the text model. Missing/expired credentials or generation failure leave the published article without a picture. An uncertain upload may leave an orphan image. Backups must retain PostgreSQL image checkpoints and Ghost's content volume together.

Current smoke checkpoint (`epinews-smoke-article-images-20261018`): four real browser/ChangeDetection captures/drafts, real corrupt-upload rejection and ignore deletion, two fixture-provider generations after native publication, unchanged editorial content and weekly URL reuse passed. Backend/ChangeDetection built; Ghost retained its image with current smoke branding. **Final full-suite count, browser/layout and persistence are PENDING** for the coordinator. Baseline date-related failures reproduced on unmodified main. See [runnable checks and retained mounts](deployment/OPERATORS.md#source-first-article-images--source-only-2026-10-18). No deployment, commit or push.

The approved image direction is **soft paper-cut collage** in the SehaRadar palette: layered cut-paper shapes with gentle drop shadows and subtle paper texture, one clear focal subject and generous empty space, in deep navy `#0B1A27`, radar cyan `#22BADE`/`#45D2E7`, soft blue-grey `#E9EFF4`, off-white and one small coral accent `#E86F5C`. People are simple faceless figures. Health imagery stays calm and dignified: no blood, wounds, graphic illness, patients in distress, needles piercing skin, frightening germs or identifiable people. Images contain no text, letters, numbers, logos or flags, because image models render Arabic lettering unreliably; any headline is added separately. Not photorealistic, no 3D rendering or neon. This direction is applied centrally in `backend/newsletter/images.py` to every future generation.

Failed article jobs retry automatically with exponential backoff from 30 seconds up to one hour; operator `generation-retry JOB_ID` queues an immediate retry. Synchronization preserves CD's paused state; paused sources skip listing capture/discovery and receive no new processing claims. Expired worker claims are recovered. Article URLs are deduplicated per source and queued once; completed stories cannot be regenerated through retry, preserving editorial edits. On transition to article discovery, old completed stories remain, while unfinished legacy listing jobs are marked failed with “Listing job superseded by article discovery; excluded from generation” and excluded from worker processing.

Use operator `events JOB_ID` to follow saved captures, model attempts, story completion, publication revisions, retries and Ghost acknowledgments chronologically. Events persist in PostgreSQL and are available through authenticated `GET /api/jobs/{job_id}/events`. Logging starts when this update is installed; earlier stages are not reconstructed. The trail stores fixed event/error codes, attempt numbers and revision numbers, never captured text, prompts, model responses or credentials. For article jobs, a saved-capture event means extracted article text was persisted before model processing.

### Source fetching boundaries

EpiNews validates newly submitted source URLs as public HTTP(S) addresses without embedded credentials. CD also installs a private-network fetch guard at the **actual HTTP connection boundary**: it validates DNS answers and connects to the validated numeric IP. This blocks private-network destinations reached through redirects or DNS rebinding, including watches added through the CD UI.

New sources default to `html_requests`. For JavaScript-rendered CD snapshots, select **Playwright / Chrome** in the watch's CD fetch settings (`html_webdriver`). EpiNews's discovery and separate article loads use the authenticated `/api/v1/newsroom/render` endpoint and guarded browser for either HTML watch type; other watch types report a discovery error. Compose connects CD to the internal `browser:3000` service using `PLAYWRIGHT_DRIVER_URL`; existing browser watches automatically use it. The browser has no published ports and allows two concurrent Chrome processes, with 1 GiB shared memory.

The browser image extends upstream [SockpuppetBrowser](https://github.com/dgtlmoon/sockpuppetbrowser), pinned by multi-architecture digest in `Dockerfile`. Chromium runs as the unprivileged `chrome` user with no Linux capabilities. Startup installs UID-scoped kernel egress rules before launching the CDP controller, then drops `NET_ADMIN`. These rules reject non-public IPv4 destinations at packet delivery, including loopback, LAN, metadata, shared-address space, redirects, subresources and DNS rebinding. IPv6 browser egress is blocked entirely; IPv6-only sites are unsupported. Docker's DNS resolver is the sole private outbound exception. Established replies to controller-initiated CDP connections are allowed.

The internal controller runs as root with limited capabilities to prepare Chrome profiles and reap processes; it cannot alter the installed firewall. Startup fails if Docker cannot install the IPv4/IPv6 rules or drop network capabilities. This requires Linux-container support for `NET_ADMIN`, `SETPCAP` and iptables (including Docker Desktop); do not remove those checks or run the browser privileged. When updating the upstream digest, rebuild and rerun the browser checks below because the launcher relies on upstream's temporary-profile layout.

Only the isolated smoke-test override disables CD's **requests** guard (`NEWSROOM_ALLOW_PRIVATE_SOURCES=true`) so it can reach its internal fixture. Browser restrictions remain enabled even in smoke tests. Do not use that override for a shared deployment.


## Weekly newsletter

EpiNews prepares one newsletter draft per **epidemiological week** in Ghost, automatically on `NEWSLETTER_WEEKDAY` or through operator `digest-prepare`. Ghost publishing must be enabled and configured. Each issue covers the last *completed* epidemiological week and opens with its number and dates, for example «الأسبوع الوبائي 39 لعام 2026 · 27 سبتمبر 2026 – 3 أكتوبر 2026», followed by the numbering standard.

- **Numbering:** `NEWSLETTER_EPI_WEEK=mmwr` (default) follows US CDC MMWR weeks: Sunday–Saturday, so a Sunday issue reports the week that ended on Saturday. `iso` follows ISO 8601 as used by WHO and ECDC: Monday–Sunday. In both, week 1 is the week containing 4 January, so each week belongs to the year that holds most of its days; some years have week 53 (for example 1 January 2026 is ISO week 1 of 2026 but MMWR week 53 of 2025). The calculation is standard-library only and was checked against the `epiweeks` reference implementation for every day from 1990 to 2059.
- **Which stories:** delivered managed identities confirmed currently **published** in Ghost whose news date falls inside the week — the source's publication date, or, when absent, the generation date in `EPINEWS_TIMEZONE`. Draft, scheduled, deleted/unpublished, unmanaged and unconfirmed posts are excluded; a failed Ghost read fails preparation closed. Publish the week's articles in Ghost to approve them before preparing its issue. Ghost publication date does not move the news week. All qualifying current edited full article text is deterministically included; there is no 40-article inclusion cap. Links in generated sections continue to point to the original source rather than individual Ghost reader URLs.

**Selection context:** the newsletter's own OpenAI-compatible `LLM_MODEL` selects highlights from at most the first 40 qualifying stories; original Jev context is advisory for weekly selection, never validation of later Ghost edits. Before the selection call, the issue persists current edited Ghost titles, full bodies, URLs, source/news dates, available original-snapshot `draftability-v1` or historical `health-v3` predictions, cutoff, week system and bounded shared feedback examples excluding candidate IDs. Retries reuse frozen inputs. Examples and predictions are untrusted context, never factual sources or an inclusion veto. Without complete LLM configuration, preparation uses the deterministic intro «أخبار الصحة العامة خلال الأسبوع.» and first five highlights while retaining all articles; it invents no facts. A configured provider failure fails preparation. Later feedback alone does not rewrite an issue.

The draft's sections:

- **أبرز أخبار الأسبوع**, **رصد الأوبئة**, **رقم الأسبوع** and **دراسة الأسبوع مبسّطة** come from the model, which may only select and summarize supplied stories. Unknown story IDs, duplicates, or figures that do not appear verbatim in the cited story reject the whole issue before anything reaches Ghost.
- **جميع أخبار الأسبوع** contains every qualifying edited article's complete extracted text, escaped and rendered deterministically, independently of model highlight selection.
- Medical knowledge, seasonal advice and public-health history use the curated [weekly content dictionary](docs/weekly-content-dictionary.md) for newly prepared issues. One date-eligible entry per category is selected randomly, rotating through eligible entries before reuse. Complete text and citations are saved with the issue before generation or Ghost calls; retries and catalog edits do not reroll them. Print preparation inherits current digital copy, including editorial changes. Existing saved issues are not backfilled; a category without eligible content retains its editor placeholder. Supporting copy requires no model or runtime source fetching. This is source functionality, not a production rollout.
- **تقويم التوعية الصحية** lists WHO-recognized health days in the next two weeks from a fixed calendar, followed by a medical-advice disclaimer.

The issue is saved before the Ghost call and created once as a draft tagged **النشرة الأسبوعية** (`weekly-newsletter`) with an internal identity tag. An ambiguous creation is reconciled by identity, never recreated. Edit the draft in Ghost and publish it to make it public.

**Owned-section refresh:** when the worker is running and Ghost publishing is enabled/configured, it checks managed issues hourly, including older published issues, even with `NEWSLETTER_WEEKDAY` empty. A refresh re-reads that issue's source-news week and replaces only the marked **جميع أخبار الأسبوع** section in its native HTML card. It preserves the title, URL, publication status, surrounding human content and native Ghost editor nodes outside that section. New approvals, edits and removals can update the article section; model highlights are not regenerated. Manual `digest-prepare` also refreshes/resumes the last completed week's owned issue. Preexisting delivered legacy issues without ownership markers are not automatically overwritten.

Each update freezes inputs and revision in `pending_update` before writing. The confirmed revision remains authoritative until Ghost confirms the new section. `updated_at` guards concurrent edits; a definitive 409 permits a later retry to rebase the same frozen section onto newly read human content. An uncertain PUT only reconciles the pending revision and never resends automatically. Missing/edited ownership markers or unconfirmed outcomes block recovery; do not clear barriers or recreate the issue.

**Public navigation — locally deployed and accepted contract:** three tabs in order: «اخبار» at `/news/`, «النشرة الوبائية الاسبوعية» at `/` and «النشرات السابقة» at `/tag/weekly-newsletter/`. News lists newest published Ghost posts excluding `weekly-newsletter`, ordered by publication date then most recent Ghost update for posts on that date; individual human-published news URLs are public. Root still renders the newest published tagged issue by `published_at desc`, which need not be the current news week; it has empty/error states. The unchanged archive includes the latest issue, individual issue links and native pagination; no published issues can mean archive 404. `/weekly-newsletter/` redirects to `/` (302); no landing Page is needed. Draft/scheduled posts and staff workspace/data/previews remain private. Other tag/author/listing routes, Content API, preview tokens, short URLs, AMP, search, sitemaps and native feeds remain blocked. Shared `/assets/`, `/public/`, `/content/images/`, `/content/media/` and `/content/files/` remain public: article-page privacy is not media privacy.

**Email delivery:** native feeds, including `/rss/` and `/tag/weekly-newsletter/rss/`, return 404. External RSS campaigns are not presently supported. Newsletter email sending, subscriber management and public membership remain outside scope; staff transactional SMTP is separate.

## Retired individual social sends

Individual-article `POST /api/stories/{id}/social`, including explicit resends, is retired with HTTP 410. `SOCIAL_WEBHOOK_URLS` remains only for configuration inventory compatibility; it enables no sends. The worker social hook is a no-op and leaves historical targets and delivery rows untouched. Publication retries do not send social posts. Share public weekly issue links manually; the former webhook and RSS automation instructions no longer apply.

## Buffer publishing to X

Optional `BUFFER_PUBLISHING_ENABLED=true` shares newly public managed news through
Buffer only after the article's existing feature image is ready. X receives the
image, current headline and article link; Instagram is excluded. First activation
excludes existing public news, and saved delivery identities prevent duplicate
submissions. See [Buffer configuration, status and recovery](deployment/BUFFER.md).
Smoke always overrides private Buffer credentials/activation with disabled defaults.

## Sources

Sources are ChangeDetection (CD) watches; there is no source list in this repository. Manage them through:

- **Authenticated operator CLI:** `source-add` creates a CD watch with `html_requests`; `source-set` pauses/resumes it. The worker discovers new articles daily.
- **ChangeDetection UI** (`http://localhost:5000`): bulk import (one URL per line), delete watches, change frequency or switch a JavaScript-heavy page to **Playwright / Chrome**. Then run operator `sync`.

RSS/Atom feeds are preferred. A URL whose path or query contains `rss`, `atom`, `feed` or `.xml` is fetched through CD's private-network guard (2 MiB, 30 s, five redirects); RSS 2.0, RSS 1.0 and Atom items supply up to 100 article links. Documents with DTDs are rejected. If the URL turns out not to be a feed, the browser renders it as a landing page instead. Feed items linking to PDFs or images are skipped, and article pages behind logins, bot challenges or cross-host redirects (for example Google News redirect links) fail as retryable jobs.

Starter public-health sources (verify each URL opens before adding; this list was compiled without live access). **[docs/sources.md](docs/sources.md) has the same list with clickable Open and feed-validator links and test steps.**

| Source | URL | Type |
| --- | --- | --- |
| WHO news | `https://www.who.int/rss-feeds/news-english.xml` | RSS |
| CDC Newsroom | `https://tools.cdc.gov/api/v2/resources/media/132608.rss` | RSS |
| CDC MMWR | `https://tools.cdc.gov/api/v2/resources/media/342778.rss` | RSS |
| ECDC (news, epidemiological updates, threats report) | choose feeds at `https://www.ecdc.europa.eu/en/rss-feeds` | RSS |
| UN News — Health | `https://news.un.org/feed/subscribe/en/news/topic/health/feed/rss.xml` | RSS |
| ReliefWeb (UN OCHA) — health updates | `https://reliefweb.int/updates/rss.xml?search=theme.exact%3A%22Health%22` | RSS |
| ReliefWeb — health headlines (editor-curated, fewer items) | `https://reliefweb.int/updates/rss.xml?view=headlines&search=theme.exact%3A%22Health%22` | RSS |
| WHO Africa (AFRO) | choose feeds at `https://www.afro.who.int/rss-feeds` | RSS |
| CIDRAP | topic feeds such as `https://www.cidrap.umn.edu/news/45/rss` | RSS |
| UKHSA blog | `https://ukhsa.blog.gov.uk/feed/` | RSS |
| Africa CDC | `https://africacdc.org/feed/` | RSS (WordPress) |
| WHO Disease Outbreak News | `https://www.who.int/emergencies/disease-outbreak-news` | Landing page |
| WHO EMRO news | `https://www.emro.who.int/media/news/` | Landing page |
| Saudi Ministry of Health news | `https://www.moh.gov.sa/en/Ministry/MediaCenter/News/Pages/default.aspx` | Landing page |

ReliefWeb notes: its feeds accept the same `search` syntax as the site (for example `theme.exact:"Health"`, or add `AND country.exact:"Yemen"`), so build the query on reliefweb.int and copy the address of its RSS link. Choose either the full health feed or the headlines feed, not both: they overlap. ReliefWeb republishes reports from WHO, OCHA and others, so the same event may also arrive from those sources. Reports that are mostly a PDF attachment with a short summary fail as retryable jobs because article text must be at least 200 characters.

Each discovery can queue up to 25 unseen articles per source; a source's first discovery queues none with `DISCOVERY_NEW_ONLY=true`. Every generated article costs one text generation; initial delivery attempts one optional image generation when configured.

News agencies (health sections only; check each feed and the publisher's terms first). Agency articles are summarized with attribution and a source link; agencies license their full text and photos, so never copy either:

| Source | URL / note |
| --- | --- |
| BBC News — Health | `https://feeds.bbci.co.uk/news/health/rss.xml` (RSS) |
| The Guardian — Health | `https://www.theguardian.com/society/health/rss` (RSS) |
| NPR — Health | `https://feeds.npr.org/1128/rss.xml` (RSS) |
| CNN — Health | `http://rss.cnn.com/rss/cnn_health.rss` (RSS; may be stale — verify recent items) |
| STAT News | `https://www.statnews.com/feed/` (RSS; some articles are paywalled and will fail) |
| Reuters — Health | No public RSS since 2020; Google News redirect links are unsupported, and the site blocks automated browsers |
| AP — Health | No public RSS; landing page `https://apnews.com/hub/health` may block automated browsers |


## Health and operations

```sh
curl --fail http://localhost:19080/health
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml ps
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml logs --tail=100 backend worker changedetection
```

`GET /health` is unauthenticated and checks backend/database connectivity; nginx proxies it from the UI port to `backend:8000/health`. CD's container health check requests `http://localhost:5000/`. `GET /api/status` reports model configuration presence, queue counts and last synchronization/error, and requires the bearer token when configured. A healthy stack or `llm_configured: true` does not prove provider credentials or live model generation work. The worker has no HTTP health endpoint; check its logs and queue progress.

```sh
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml stop
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml up -d --build --wait database ghost-db browser changedetection backend ghost ui
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml ps -a worker
```

Normal `down` retains named volumes. `database` stores PostgreSQL at `/var/lib/postgresql/data`; `changedetection` stores watches/snapshots at `/datastore`; `ghost_mysql` stores MySQL at `/var/lib/mysql`; `ghost_content` stores themes, images and files at `/var/lib/ghost/content`. Their default names begin `newsroom_`. Do not use `down -v` or remove these volumes when updating or restarting. Published health `/health` checks EpiNews/PostgreSQL, not Ghost; inspect both `ghost` and `ghost-db` health separately.

### Backups

The following is normal-installation maintenance, not a feature-testing procedure. Since the normal local stack is stopped, do not start its databases or services to run it without an explicit user override. For an authorized coordinated backup, pause all writers while leaving both databases running. Use a fresh private directory; commands below do not print passwords or put them in process arguments:

```sh
umask 077
mkdir -p backups/changedetection backups/ghost-content
docker compose stop ui worker backend changedetection ghost
docker compose exec -T database pg_dump -U newsroom -d newsroom -Fc > backups/newsroom.dump
docker compose exec -T ghost-db sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" mysqldump -u "$MYSQL_USER" --single-transaction --no-tablespaces --set-gtid-purged=OFF "$MYSQL_DATABASE"' > backups/ghost.sql
docker compose cp changedetection:/datastore/. backups/changedetection/
docker compose cp ghost:/var/lib/ghost/content/. backups/ghost-content/
docker compose stop
```

Leave the normal local stack stopped after maintenance; restarting it requires an explicit user override.

Check each command succeeds before treating the backup as complete. Protect dumps and both copied directories: they include account/integration data and CD secrets. Retain `.env` separately in secure storage. Restore PostgreSQL with `pg_restore`, MySQL with `mysql`, CD at `/datastore`, and Ghost content at `/var/lib/ghost/content`, preserving ownership with writers stopped. Restore the same coordinated snapshot, including publication identities, revisions and activation state; restoring only PostgreSQL or only Ghost can create ambiguous publication state. First restart with publishing disabled, inspect identities and settings, then enable. Test restores in an isolated project before relying on backups. See [safe publication recovery](deployment/GHOST.md#publication-and-recovery).

## Tests

All checks below run against isolated smoke images, services and data. Keep the normal local stack stopped. Use the [dedicated runner](#dedicated-docker-smoke-test) for a fresh end-to-end run; use targeted checks against an existing smoke stack for iteration.

### Unit/integration checks with PostgreSQL

With the smoke backend image built and smoke PostgreSQL healthy, stop the smoke worker to avoid database-wide advisory-lock contention, then run:

```sh
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml stop worker
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" backend sh -c 'unset ASSESSMENT_ENABLED; TEST_DATABASE_URL="$DATABASE_URL" python -m unittest discover -s /checks -p "test_*.py" -v'
```

These checks use real PostgreSQL in a unique disposable schema, removed on teardown, with controlled HTTP responses. `TEST_DATABASE_URL` is required for the database tests; the command supplies it from the container environment.

### Public access and weekly revisions

The suite above includes `test_digest.py` and `test_staff.py`: full-text inclusion beyond 40 stories, deterministic missing-LLM preparation, managed revision/reconciliation behavior and staff inclusion provenance. Check the smoke Ghost access middleware with controlled models/sessions, then run the read-only anonymous routing check against smoke:

```sh
docker run --rm --entrypoint node -v "$PWD/tests/newsletter:/checks:ro" epinews-smoke-ghost:local /checks/check_weekly_access.cjs
EPINEWS_TEST_ORIGIN=http://localhost:19080 python3 tests/newsletter/check_weekly_http.py
```

Always set `EPINEWS_TEST_ORIGIN=http://localhost:19080`; do not use the HTTP check's normal-local default `http://localhost:8080`. Historical newsletter-only individual-article-denial/two-tab results are superseded; the [local public-news acceptance record](deployment/GHOST.md#local-public-news-acceptance--2026-10-14) covers the built route-boundary and read-only HTTP checks plus isolated real-Ghost access/layout checks. Retain news ordering and weekly-post exclusion, three-tab order, public human-published articles, private draft/scheduled URLs and staff routes, and latest weekly root/archive at desktop/mobile widths. Retain discovery/API blocks, the legacy latest-page redirect, admin redirects, shared assets and health checks. Anonymous checks alone do not prove staff login, private previews, inclusion groups or native editing. Full admin-retirement acceptance remains pending; this docs follow-up records supplied evidence without rerunning full smoke ingestion or backend tests.

For actual Ghost update acceptance, response-loss reconciliation, concurrent-edit 409 protection and persistence across recreation, run `check_digest_revision.py` only in an isolated `epinews-smoke` stack with current backend/checks mounted, healthy PostgreSQL/Ghost and its worker stopped. Using that stack's Compose files and project on every command:

```sh
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" backend python /checks/check_digest_revision.py run
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml up -d --no-deps --force-recreate --wait database ghost-db ghost
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" backend python /checks/check_digest_revision.py verify
```

The revision check creates smoke-only posts and a retained isolated schema; `verify` uses its saved checkpoint. Do not run it against the normal installation. These commands are verification procedures, not claims of results or remote rollout.

Check the ChangeDetection fetch guard in its own image:

```sh
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" changedetection python /checks/check_fetch_guard.py
```

Check the render endpoint's HTML and RSS/Atom parsing, URL guards, authentication and error handling in the same image:

```sh
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" changedetection python /checks/check_article_render.py
```

Check the running browser's public HTTPS access, JavaScript rendering, private subresource/navigation blocking, redirect blocking and simulated late DNS resolution to loopback:

```sh
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" changedetection python /checks/check_browser.py
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml exec -T browser python3 - < tests/newsletter/check_browser_kernel.py
```

The first check needs public access to `https://example.com`. Redirect/JavaScript responses are synthetic; the DNS case maps a public-looking hostname to loopback inside Chromium, rather than operating a live rebinding DNS server. The kernel check verifies the running controller has dropped network capabilities and a real Chromium process has an unprivileged UID, no capabilities and no-new-privileges. The smoke-only `--watch` option also creates and removes a real CD browser watch and verifies its persisted snapshot.

Recorded verification and browser evidence: [docs/newsletter-verification.md](docs/newsletter-verification.md).

### Dedicated Docker smoke test

Run one smoke test at a time from the repository root, using **fresh `epinews-smoke` volumes**. Requires Docker Compose with `!override` support and Node.js. The override fixes isolated image tags, disposable credentials and loopback ports; normal-stack services stay stopped and its volumes remain untouched.

The runner builds the stack, runs the full PostgreSQL-backed suite and fetch/browser/kernel boundary checks, then exercises ingestion and actual Ghost publication:

```sh
sh tests/newsletter/run_smoke.sh
```

To preserve existing smoke evidence, select a fresh volume namespace, for example `SMOKE_VOLUME_PREFIX=epinews-smoke-ghost-editing sh tests/newsletter/run_smoke.sh`. The prefix must start with `epinews-smoke`; use the same prefix for later inspection or cleanup. Containers and ports remain in the fixed `epinews-smoke` project. Normal-stack volumes are unaffected.

The synthetic article fixture uses `11.203.0.2:8090` on an internal smoke-only bridge. This public-classified address is locally routed, never internet-hosted; it lets the unchanged URL/DNS/kernel guards exercise real article discovery and capture. Model/control traffic and other services retain the private default network.

`ghost_smoke.py` creates a real owner and integration through Ghost APIs, activates Arabic Edition, and retains its generated integration key only in a protected smoke volume. It edits articles through Ghost, checks that initial delivery/reconciliation never overwrites edits (including edits before acknowledgement and legacy uncertain updates), and verifies the EpiNews snapshot stays unchanged. Outage/recreation checks retain terminal handoff and retry only new initial deliveries. `smoke.py` covers listing archives, article captures, provider retry and snapshot retention. Admin-retirement acceptance requires all admin deep/asset redirects, unconditional editorial HTTP 410 responses, operator authentication and Ghost staff/edit/public/upload checks. Local verification of these retirement checks is pending; earlier smoke records do not establish it. No manual Ghost setup or exported integration key is needed. Failed assertions stop the runner and retain evidence.

While running, the smoke Ghost dashboard is at <http://localhost:19080/ghost/>, public Ghost at <http://localhost:19080/>, and CD at <http://localhost:19500>. The isolated operator API uses token `smoke-token`; legacy admin links must redirect to Ghost. Source/model responses are synthetic; this does not validate live-provider credentials or SMTP delivery. See [historical verification and fixture details](docs/newsletter-verification.md#real-ghost-verification--2026-10-04).

After inspecting results, optional destructive cleanup removes **only** the disposable project's containers and volumes:

```sh
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml down -v
```
