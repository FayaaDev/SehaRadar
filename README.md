# EpiNews

EpiNews is an Arabic public-health news and newsletter publication. It discovers articles from ChangeDetection.io sources (RSS/Atom feeds or landing pages), captures each article separately, and retains immutable model-generated snapshots in PostgreSQL. Ghost at `/ghost/` is the sole editor: opt-in `EPINEWS_GHOST_ONLY=true` delivers newly activation-eligible stories once as drafts through the durable outbox. Under the user-approved contract, human publication of an individual article in Ghost makes it public and approves it for newsletter inclusion under the existing eligibility rules. Readers see published news and weekly issues; drafts and scheduled posts stay private. Staff review approved articles at `/ghost/staff-weekly/`, preview them privately and edit them in native Ghost. Active application code lives in `backend/` and `deployment/`; `frontend/` is archival source and is not bundled in the UI image. Newsletter email delivery and subscriber management remain outside scope; Ghost staff-account transactional email is configured separately.

**Local public-news acceptance — 2026-10-14, before LIVE cutover:** public news is locally deployed. Built Ghost route-boundary tests, local read-only HTTP three-tab/news/staff/API privacy checks and isolated real-Ghost checks with Edition and copied active `manfath-newsroom` passed. The [acceptance record](deployment/GHOST.md#local-public-news-acceptance--2026-10-14) covers full articles, native news pagination/order, exclusions/privacy, weekly root/archive, uploads and desktop/mobile inspection; fresh general finish review returned **SHIP** scoped to this change. Local Manfath theme/content are preserved and worker remains Created/held; automatic processing and hourly refreshes require an explicitly authorized resume. The old test-server deployment was unchanged at this checkpoint. Historical newsletter-only evidence is separate; that docs follow-up did not rerun full smoke ingestion or backend tests.

**Admin retirement — SehaRadar-kbs.6:** `/admin`, `/admin/` and every admin deep/asset link redirect to `/ghost/`. Story PATCH, approve and reject endpoints are retired unconditionally with HTTP 410, in both modes. Authenticated [operator CLI controls](deployment/OPERATORS.md) remain available. Full local runtime verification and old test-server retirement remain pending; the authorized LIVE deployment below does not establish blanket retirement acceptance.

**Authorized LIVE deployment — 2026-10-14:** `https://epinews.fayaa92.sa` is deployed separately from `/opt/seharadar-test`. Source is `/srv/apps/source/EpiNews`; root/overlay Compose files and private `.env` are in `/srv/docker/epinews`; data is in `/srv/data/epinews/{postgres,mysql,changedetection,ghost-content}`. Coordinated backup `/srv/backups/epinews-migration-20261014-180727` preserved 19 sources, zero stories/jobs at cutover, Ghost's one published post and one draft Page, owner, **Newsroom publisher** integration, Manfath theme and logo. Server worker was explicitly authorized and started after checks with draft-first, approval and publishing true; generation configuration was privately reused from AiNews and assessment remains disabled like local. Local worker stays held and local app writers are currently stopped. See [LIVE evidence and operations](deployment/FAYAALINK.md#authorized-live-deployment--2026-10-14) for backend/smoke, live HTTP/privacy, provider/integration, native staff, layout/media and repeated recreation checks. Only web joins Caddy as `epinews-ui` on `caddy_default`; CD is loopback 19502; existing Cloudflare wildcard is unchanged. Final checks confirmed all 49 existing non-Caddy containers retained IDs/start times and stayed running; AiNews/EpiNews health returned 200. Initial discovery baselined 483 URLs from 18 sources; the preserved UN News — Health feed returns 404 and needs follow-up. No live generated article has been delivered. Old test-server issues remain open.


## How it works

![SehaRadar workflow: sources are checked daily, screened, written by AI, reviewed by you, illustrated and published in Ghost, then shared to social media and summarised in a weekly email](docs/workflow/seharadar-workflow.png)

The diagram is a historical workflow illustration: its separate EpiNews review, social sends and weekly email arrows are superseded by the Ghost editorial workflow below. Public individual articles now follow the approved human-publication contract; the diagram is not implementation evidence for it. Solid arrows denote built steps at the time, dashed arrows planned steps, and cyan arrows user actions. The diagram is drawn with [Diagrams](https://diagrams.mingrammer.com/); edit `docs/workflow/workflow.py` and run `python docs/workflow/workflow.py` (needs Graphviz) to redraw it. [`Planv1.md`](Planv1.md) is the sole source of truth for implementation planning.

## Current appearance

Historical screenshots of the individual-news build, using sample stories marked «مثال». They do not establish acceptance of the approved three-tab news/newsletter contract. The implementation plan is in [`Planv1.md`](Planv1.md).

### Public site «رادار صحة»

| Light | Dark |
| --- | --- |
| ![Public site, light mode, desktop](docs/screenshots/site-light-desktop.png) | ![Public site, dark mode, desktop](docs/screenshots/site-dark-desktop.png) |

| Mobile, light | Mobile, dark |
| --- | --- |
| <img src="docs/screenshots/site-light-mobile.png" alt="Public site, light mode, mobile" width="300"> | <img src="docs/screenshots/site-dark-mobile.png" alt="Public site, dark mode, mobile" width="300"> |

### Editorial dashboard (`/ghost/`)

Review and edit generated drafts in Ghost, then publish approved individual articles to release them publicly and approve them for newsletter preparation. Drafts and scheduled posts remain private. `/ghost/staff-weekly/` remains a private staff workspace grouping those articles by source-news week, with private previews and native editing. Publish weekly issues to make them public. The retained `docs/screenshots/newsroom-*.png` images show the retired EpiNews UI and are historical evidence, not current instructions.

### Brand kit

Logo files are in [`docs/brand/`](docs/brand/):

| File | Use |
| --- | --- |
| `seharadar-logo-circle.png` | Circle with transparent corners: website header, footer, documents, anywhere on a light or dark background |
| `seharadar-logo-square.png` | Original square artwork: X and Instagram profile pictures (both platforms crop it to a circle themselves) |
| `seharadar-logo-glow-transparent.png` | Navy removed, glow only: dark backgrounds only (it disappears on white) |
| `favicon-32.png`, `favicon-64.png`, `apple-touch-icon-180.png` | Browser tab and phone home-screen icons; for Ghost → Settings → Design → Publication icon, upload `seharadar-logo-circle.png` (Ghost wants a square image of at least 60 px) |

The site theme already bundles the circle version. Fonts: Noto Naskh Arabic (SIL Open Font License), bundled with the theme.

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
| `DISCOVERY_INTERVAL_HOURS` | `24` — automatic article discovery per source (0–720); operator `sync` checks immediately; failed discoveries retry hourly |
| `DISCOVERY_NEW_ONLY` | `true` — a source's first successful discovery records the articles already listed without generating them |
| `NEWSLETTER_EPI_WEEK` | `mmwr` — epidemiological week numbering: `mmwr` (US CDC, Sunday–Saturday) or `iso` (WHO/ECDC, Monday–Sunday) |
| `NEWSLETTER_WEEKDAY` | `sunday` — weekday (in `EPINEWS_TIMEZONE`) for a new draft covering the week that just ended (use `monday` with `iso`); empty disables automatic creation, not hourly owned-section refresh |
| `EPINEWS_TIMEZONE` | `Asia/Riyadh` — time zone (IANA name) for newsletter weeks, the issue date and the schedule; Saudi time is UTC+3 all year |
| `SOCIAL_WEBHOOK_URLS` | Empty — retained configuration inventory only; individual-article sends are retired and the worker never sends them |
| `IMAGE_OUTPUT_FORMAT` | Empty (provider default, PNG for OpenAI) — `jpeg` makes new illustrations JPEG, which Instagram publishing requires |
| `RELEVANCE_FILTER_URL` | `https://classifier.dev` — health-relevance filter before generation; empty switches it off ([Screening](#screening-health-relevance-and-duplicates)). `CLASSIFY_API_KEY` (optional classifier.dev workspace key; `RELEVANCE_FILTER_API_KEY` remains a legacy fallback), `RELEVANCE_SKIP_CONFIDENCE` (0.85) |
| `ASSESSMENT_ENABLED` | `false` — opt-in advisory health assessment; set `true` to enable or `false` to roll back ([Assessment](#advisory-health-assessment-typesafejev)); takes precedence over legacy `TYPESAFE_ENABLED` |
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

```sh
docker compose up -d --build --wait database ghost-db browser changedetection backend ghost ui
docker compose ps
docker compose ps -a worker
```

- Public news (locally deployed and accepted): <http://localhost:8080/news/>
- Latest published weekly issue: <http://localhost:8080/>
- Sole editorial dashboard: <http://localhost:8080/ghost/> (legacy `/admin` and all deep/asset links redirect here)
- Private approved-news workspace (after native Ghost login): <http://localhost:8080/ghost/staff-weekly/>
- ChangeDetection (CD): <http://localhost:5000>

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

After changing environment settings, recreate only affected services, for example `docker compose up -d --build --wait backend ghost ui`; a plain restart does not reload `.env` into existing containers. Keep the local worker held and verify with `docker compose ps -a worker`; resume only when explicitly requested.

## Editorial workflow

1. **Topics:** Use authenticated operator `topics`, `topic-add`, `topic-set` and `topic-delete` for names and model guidance. The model assigns immutable snapshot topics. Only empty topics can be deleted; at least one must remain. Edit delivered article tags in Ghost.
2. **Sources:** Use operator `source-add` for a public HTTP(S) RSS/Atom feed URL (preferred) or discovery landing-page URL and title. This creates a CD watch using HTML requests, checking daily. Its first discovery records listed articles; only later articles are generated (`DISCOVERY_NEW_ONLY`). See [Sources](#sources). Direct article URLs are not standalone sources. Operator `source-set` pauses/resumes sources; existing stories remain.
3. **Manage/import:** CD owns watches. Use its UI for bulk import, settings, check frequency and manual rechecks, then operator `sync`. Automatic discovery runs per source once per `DISCOVERY_INTERVAL_HOURS` (daily by default; hourly after failure); manual `sync` discovers for every active source immediately. Sync imports watches and listing snapshots. Feeds use CD's guarded HTTP client and supply item links (including sibling hosts, such as `tools.cdc.gov` to `www.cdc.gov`); other pages use the guarded browser for same-host discovery, bounded to 100 candidates and 25 unseen URLs per source per sync. No recursive archive crawl or forced CD recheck occurs. Deleted watches disappear after synchronization and stop receiving new claims; captured history and Ghost edits remain. Operator inspection reads saved data without rechecking websites.
4. **Processing:** Listing capture/discovery continue without model configuration; article fetching waits for `LLM_BASE_URL`, `LLM_API_KEY` and `LLM_MODEL`. Each article is loaded separately through the guarded browser; extracted text/capture time are persisted before generation. Retries reuse that text. Inspect source errors and pending/failed jobs through the operator CLI. Invalid/inaccessible content produces retryable errors, never landing-page text substitution; empty discovery queues nothing.
5. **Review/edit/approve in Ghost:** With `EPINEWS_GHOST_ONLY=true`, each newly activation-eligible Arabic brief receives automatic draft intent regardless of `EPINEWS_REQUIRE_APPROVAL`. Story, job completion and intent commit atomically under activation locking and claim fencing. Initial Jev assessment may defer delivery for at most five minutes from outbox creation; disabled, failed or expired assessment hands off with an unavailable marker. Jev context describes only the original snapshot, never later Ghost edits. Editors finish drafts, citations, tags and optional images in Ghost. Human publication of an individual article makes its reader URL public and approves it for newsletter inclusion under the existing eligibility rules; scheduled/draft articles remain private and do not qualify. Local `review_status='pending'` is a snapshot marker, not a live review queue or synthetic human approval. Topic is appended as a public Ghost tag. Locate an article by `ghost_post_id` at `/ghost/#/editor/post/{ghost_post_id}`, otherwise use `/ghost/#/posts/`.
6. **Initial delivery/recovery:** Activation is persisted once; no automatic historical backfill. Disabled publishing or missing credentials pause delivery without removing eligibility. Delivery retries reconcile identities and uncertainty barriers, never overwrite Ghost edits or force-create after ambiguity. Generation and delivery status/retry are independent. Confirmed handoff is not current public status; snapshots do not mirror Ghost edits.

**Legacy mode is not an editorial fallback.** `EPINEWS_GHOST_ONLY=false` preserves legacy generation policy but has no editorial UI. With `EPINEWS_REQUIRE_APPROVAL=true`, new snapshots remain pending without automatic delivery intent and cannot be approved through the retired endpoints. With approval false, newly activation-eligible stories retain legacy direct-publication intent, not draft-first behavior. The public-news change does not authorize disabling approval or changing generation mode. Do not disable approval to emulate Ghost-only drafts. Existing queued intent is preserved; historical migration requires a fresh inventory and explicitly approved IDs through the [scoped operator procedure](deployment/OPERATORS.md#scoped-pending-migration--preparation-only-until-authorized-rollout).

**Staff workspace:** sign into native Ghost, then open `/ghost/staff-weekly/` («مسودة الاسبوع»). Approved non-newsletter posts are paginated and grouped by original source date, otherwise local generation date. Delivered managed posts show confirmed inclusion revision, pending inclusion, an updating revision when present, and title differences from the confirmed issue. Unmanaged posts have a separate group and do not qualify for automatic inclusion. Inclusion is not proof of public issue publication or body equality. Private preview links use `/ghost/staff-preview/{slug}/`; edit links open native Ghost. The workspace and previews require a verified Ghost staff session, not an operator token or member login, and are `private, no-store` and `noindex, nofollow`.

**Retired mutations:** `PATCH /api/stories/{id}`, `POST /api/stories/{id}/approve`, `POST /api/stories/{id}/reject` and individual-article `POST /api/stories/{id}/social` return 410. Source/topic configuration, pipeline inspection/recovery, feedback, calibration and weekly-draft preparation retain authenticated operator access. Individual social sends/resends are retired; no worker sends occur.

### Screening: health relevance and duplicates

After an article is captured and before the model writes a story, two optional checks run. Both **fail open**: if either service is down or not configured, the article is generated as before, so no news is lost to an outage.

- **Health relevance** (`RELEVANCE_FILTER_URL`, default `https://classifier.dev`, free and without a key). The article's title and first 6,000 characters are labelled "public health, medicine or health care" or "not about health". Only a confident "not health" answer (`RELEVANCE_SKIP_CONFIDENCE`, default 0.85) skips the article. Inspect skipped jobs through operator `jobs`; `generation-retry JOB_ID` explicitly bypasses the filter for that job. Unsure answers are generated. Skipped articles cost no text or embedding generation. classifier.dev's free limit is 20,000 classifications per day per server address; the article text is sent to it, which is fine for public news.
- **Possible duplicates** are disabled by default (`EMBEDDING_MODEL=`), including when text/image credentials are configured. To opt in, set a model such as `text-embedding-3-small` at `EMBEDDING_BASE_URL`. Each article becomes a text embedding (a numeric fingerprint of its meaning) and is compared with articles that produced stories in the last `DUPLICATE_WINDOW_DAYS` (14). Similarity at or above `DUPLICATE_THRESHOLD` (0.85) records an advisory duplicate flag for operator inspection; nothing is dropped automatically. Editors compare and discard unwanted drafts in Ghost. An empty `EMBEDDING_API_KEY` reuses `LLM_API_KEY` or `IMAGE_API_KEY` only when its provider host matches. Disable through the **model**, not by clearing credentials: same-host key reuse can otherwise keep requests enabled. Stored embeddings and flags remain available; disabling does not erase them. Health screening and human Ghost publication decisions remain independent.

### Advisory health assessment (TypeSafe/Jev)

Assessment is **disabled by default**: Compose, `.env.example` and standalone startup use `ASSESSMENT_ENABLED=false`, with a blank `TYPESAFE_API_KEY` and pinned `TYPESAFE_MODEL=jev-1.13.0`. `ASSESSMENT_ENABLED` takes precedence over the legacy `TYPESAFE_ENABLED` flag; Compose maps the effective value to the legacy container variable for compatibility. These are deployment defaults, **not evidence of live configuration or model availability**: existing `.env`, shell overrides and already-created containers retain their own values. No live settings are changed by updating these files. Before an authorized opt-in rollout, explicitly set `ASSESSMENT_ENABLED=true`, configure the pinned model and a private TypeSafe key, and retain `EMBEDDING_MODEL=` in the deployment environment. Verify that the account can use the pinned model. Recreating services applies environment changes; restarting existing containers does not. Keep a held worker stopped until its restart is explicitly authorized.

The adapter uses `typesafe-sdk==0.7.2` at fixed endpoint `https://api.typesafe.ai`, with fixed rubric `health-v3` (neither is an environment setting). It assesses saved source evidence against the brief; Jev does not generate or edit articles. Evidence strength (40%), public-health significance (35%) and meaningful updates (25%) receive independent 0–4 scores, normalized to 100. Fidelity is separate: `supported`, `needs_correction` or `insufficient_evidence`. Only `supported` with confidence **at least 0.7** is provisionally eligible for recommended ranking. This is advisory, never an approval gate: no automatic rejection, approval, publication intent, publishing cap or Ghost edits. Editors retain manual review and publication control in Ghost regardless of a low score, missing result or provider failure.

**Activation and revisions:** the first enabled backend/worker database initialization persists `assessment_activated_at` once. The worker automatically queues current revisions of still-pending snapshots created at or after that boundary. Saved snapshots are immutable; Ghost edits do not increment their revision or trigger reassessment. Historical revisions and assessments remain preserved and cannot rank a different revision/model/rubric. Re-enabling retains the original activation boundary; changing the model does not authorize historical backfill. Never reset activation, rewrite saved captures or modify snapshots/Ghost posts to backfill.

**Durable retries:** a dedicated worker loop processes assessments independently of generation and Ghost delivery. The adapter has a 60-second timeout and disables SDK retries (`max_retries=0`). Missing credentials, provider failures and invalid output schedule database-backed retries with exponential backoff from 30 seconds to one hour. Expired five-minute leases are recovered with the same backoff. Retries reuse frozen source, brief and coverage context without regenerating the story or changing approval/publication state.

The authenticated `POST /api/stories/{id}/assessment/retry` has two modes:

- **Empty request body** (or JSON `null`): immediately retries only a **failed current** assessment, preserving its frozen inputs. Pending, processing, complete, missing or outdated work returns 409. An empty JSON object `{}` is not this mode; it fails validation.
- **`{"request_id":"<UUID>"}`**: explicitly queues a new assessment with freshly frozen inputs, including for a historical story still awaiting review. Reuse the UUID when replaying that same request; use a new UUID for a new reassessment. Conflicting UUID reuse returns 409. Both modes require a pending story, assessment enabled and a valid pinned model; neither approves or publishes it.

**API status and recommended order:** `GET /api/stories` defaults to `order=newest`. Each story includes an `assessment` object with status `not_assessed`, `pending`, `processing`, `complete`, `unavailable` (failed current work awaiting retry) or `outdated` (revision/model/rubric mismatch), plus eligibility, scores, preference, attempts, retry time and a credential-safe error. `GET /api/stories?order=recommended` puts eligible current completed assessments of pending stories first. Within that group, preference confidence **at least 0.7** places `favour` first and `downrank` last; neutral, uncertain or missing preferences occupy the middle. Each tier sorts by overall score, then evidence score, then significance score (all descending), then story ID ascending. Other stories remain in the response, ordered by ID; low-confidence fidelity, missing, unfinished, failed, outdated and reviewed assessments cannot gain recommended eligibility. Preference is an independent choice, never a change to fidelity or the 40/35/25 health weights. Ordering never changes review or publication state.

**Prospective editorial feedback:** operator `feedback STORY_ID like|ignore|clear` uses authenticated `POST /api/stories/{id}/feedback`. Labels are shared, not personal to a token or editor. Each event appends the saved EpiNews article snapshot, revision, attribution and dates to history; it does not edit the story or Ghost article. Relabelling replaces the active example; clearing removes it from future examples without deleting history. Neither action rewrites existing assessments or issues; publishing or discarding in Ghost never implies feedback.

Assessments freeze the latest active label per story as of their cutoff, excluding the target story. Examples use frozen event snapshots, newest within each label, bounded to **12 examples / 8,000 UTF-8 bytes**. When both labels exist, each has at most six examples; when only one exists it may fill the limit. Whole examples that exceed the budget are omitted and counted. Retry reuses this frozen context; a new explicit reassessment can capture newer feedback. Missing examples yield neutral preference, and omitted examples mean incomplete context.

**Calibration:** operator `calibration` uses authenticated `GET /api/preferences/calibration` to compare each story's first non-clear label with the prediction captured **before its first feedback event**, even if that event was a clear. Only a prediction already complete at that boundary is saved for comparison; an unfinished or absent prediction never becomes a hindsight result when it later completes. Relabel/clear events do not rewrite that comparison. Counts include labelled, predicted, confident directional, agreement, false favour, false downrank and neutral. Agreement divides matches by directional predictions with confidence **at least 0.7**; neutral and uncertain predictions are excluded from that denominator. Results include model/rubric breakdowns and Monday-start ISO weekly groups of first-label dates in `NEWSROOM_TIMEZONE` (default `Asia/Riyadh`), independent of newsletter epidemiological-week numbering.

**Rollback:** explicitly set `ASSESSMENT_ENABLED=false` and retain `EMBEDDING_MODEL=` in the deployment environment, then recreate affected backend/worker containers only during an authorized rollout (respect any worker hold). Keep assessment rows, frozen inputs, results and the activation timestamp; do not drop schema or clear delivery state. Ghost review/publication, generation and delivery continue independently; the health classifier remains configured. To restore optional duplicate detection later, explicitly set a supported embedding model and provider settings.

Each initial delivery attempts an optional editorial illustration with `IMAGE_MODEL=gpt-image-2` at `IMAGE_BASE_URL=https://api.openai.com/v1` by default. Set `IMAGE_API_KEY` for a separate image credential; an empty value reuses `LLM_API_KEY` only when both base URLs share a host, so a text key is never sent to another provider. The provider must support `POST /images/generations` with a `1536x1024` image returned as inline `b64_json`. These image settings do not change the text model. Missing or expired credentials and generation failures proceed with delivery without a picture. Upload failures still use publication retries; completed text remains saved. Image bytes and the Ghost upload URL are persisted before article creation, so ordinary delivery retries reuse them. An uncertain upload may leave an orphan image. Backups must retain these PostgreSQL checkpoints and Ghost's content volume together. Existing Ghost articles remain editorially owned and are not automatically backfilled.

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

**Selection context:** the newsletter's own OpenAI-compatible `LLM_MODEL` selects highlights from at most the first 40 qualifying stories; Jev remains advisory. Before the selection call, the issue persists all current edited Ghost titles, complete HTML-to-text bodies and canonical Ghost URLs, source/news dates, available original-snapshot `health-v3` Jev predictions as of the cutoff, issue date, week system and bounded shared feedback examples, excluding all candidate story IDs. Retries reuse frozen inputs even if Ghost changes. Examples and predictions are untrusted context, never factual sources; Jev does not validate later Ghost edits or override grounding. Without complete LLM configuration, preparation uses the deterministic intro «أخبار الصحة العامة خلال الأسبوع.» and the first five stories as highlights, while retaining all articles. It invents no facts. A configured provider failure or invalid output fails preparation instead of silently substituting content. Later feedback alone does not rewrite an issue.

The draft's sections:

- **أبرز أخبار الأسبوع**, **رصد الأوبئة**, **رقم الأسبوع** and **دراسة الأسبوع مبسّطة** come from the model, which may only select and summarize supplied stories. Unknown story IDs, duplicates, or figures that do not appear verbatim in the cited story reject the whole issue before anything reaches Ghost.
- **جميع أخبار الأسبوع** contains every qualifying edited article's complete extracted text, escaped and rendered deterministically, independently of model highlight selection.
- **معلومة طبية** and **نصيحة موسمية** are editor placeholders: add a verified fact or seasonal advice with its official source, or delete them. They are never generated.
- **تقويم التوعية الصحية** lists WHO-recognized health days in the next two weeks from a fixed calendar, followed by a medical-advice disclaimer.

The issue is saved before the Ghost call and created once as a draft tagged **النشرة الأسبوعية** (`weekly-newsletter`) with an internal identity tag. An ambiguous creation is reconciled by identity, never recreated. Edit the draft in Ghost and publish it to make it public.

**Owned-section refresh:** when the worker is running and Ghost publishing is enabled/configured, it checks managed issues hourly, including older published issues, even with `NEWSLETTER_WEEKDAY` empty. A refresh re-reads that issue's source-news week and replaces only the marked **جميع أخبار الأسبوع** section in its native HTML card. It preserves the title, URL, publication status, surrounding human content and native Ghost editor nodes outside that section. New approvals, edits and removals can update the article section; model highlights are not regenerated. Manual `digest-prepare` also refreshes/resumes the last completed week's owned issue. Preexisting delivered legacy issues without ownership markers are not automatically overwritten.

Each update freezes inputs and revision in `pending_update` before writing. The confirmed revision remains authoritative until Ghost confirms the new section. `updated_at` guards concurrent edits; a definitive 409 permits a later retry to rebase the same frozen section onto newly read human content. An uncertain PUT only reconciles the pending revision and never resends automatically. Missing/edited ownership markers or unconfirmed outcomes block recovery; do not clear barriers or recreate the issue.

**Public navigation — locally deployed and accepted contract:** three tabs in order: «اخبار» at `/news/`, «النشرة الوبائية الاسبوعية» at `/` and «النشرات السابقة» at `/tag/weekly-newsletter/`. News lists newest published Ghost posts excluding `weekly-newsletter`, ordered by `published_at desc`; individual human-published news URLs are public. Root still renders the newest published tagged issue by `published_at desc`, which need not be the current news week; it has empty/error states. The unchanged archive includes the latest issue, individual issue links and native pagination; no published issues can mean archive 404. `/weekly-newsletter/` redirects to `/` (302); no landing Page is needed. Draft/scheduled posts and staff workspace/data/previews remain private. Other tag/author/listing routes, Content API, preview tokens, short URLs, AMP, search, sitemaps and native feeds remain blocked. Shared `/assets/`, `/public/`, `/content/images/`, `/content/media/` and `/content/files/` remain public: article-page privacy is not media privacy.

**Email delivery:** native feeds, including `/rss/` and `/tag/weekly-newsletter/rss/`, return 404. External RSS campaigns are not presently supported. Newsletter email sending, subscriber management and public membership remain outside scope; staff transactional SMTP is separate.

## Retired individual social sends

Individual-article `POST /api/stories/{id}/social`, including explicit resends, is retired with HTTP 410. `SOCIAL_WEBHOOK_URLS` remains only for configuration inventory compatibility; it enables no sends. The worker social hook is a no-op and leaves historical targets and delivery rows untouched. Publication retries do not send social posts. Share public weekly issue links manually; the former webhook and RSS automation instructions no longer apply.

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

ReliefWeb notes: its feeds accept the same `search` syntax as the site (for example `theme.exact:"Health"`, or add `AND country.exact:"Yemen"`), so build the query on reliefweb.int and copy the address of its RSS link. Choose either the full health feed or the headlines feed, not both: they overlap. ReliefWeb republishes reports from WHO, OCHA and others, so the same event may also arrive from those sources (see meaningful-update comparison in [`Planv1.md`](Planv1.md)). Reports that are mostly a PDF attachment with a short summary fail as retryable jobs because article text must be at least 200 characters.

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
curl --fail http://localhost:8080/health
docker compose ps
docker compose logs --tail=100 backend worker changedetection
```

`GET /health` is unauthenticated and checks backend/database connectivity; nginx proxies it from the UI port to `backend:8000/health`. CD's container health check requests `http://localhost:5000/`. `GET /api/status` reports model configuration presence, queue counts and last synchronization/error, and requires the bearer token when configured. A healthy stack or `llm_configured: true` does not prove provider credentials or live model generation work. The worker has no HTTP health endpoint; check its logs and queue progress.

```sh
docker compose down
docker compose up -d --build --wait database ghost-db browser changedetection backend ghost ui
docker compose ps -a worker
```

Normal `down` retains named volumes. `database` stores PostgreSQL at `/var/lib/postgresql/data`; `changedetection` stores watches/snapshots at `/datastore`; `ghost_mysql` stores MySQL at `/var/lib/mysql`; `ghost_content` stores themes, images and files at `/var/lib/ghost/content`. Their default names begin `newsroom_`. Do not use `down -v` or remove these volumes when updating or restarting. Published health `/health` checks EpiNews/PostgreSQL, not Ghost; inspect both `ghost` and `ghost-db` health separately.

### Backups

For a coordinated backup, pause all writers while leaving both databases running. Use a fresh private directory; commands below do not print passwords or put them in process arguments:

```sh
umask 077
mkdir -p backups/changedetection backups/ghost-content
docker compose stop ui worker backend changedetection ghost
docker compose exec -T database pg_dump -U newsroom -d newsroom -Fc > backups/newsroom.dump
docker compose exec -T ghost-db sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" mysqldump -u "$MYSQL_USER" --single-transaction --no-tablespaces --set-gtid-purged=OFF "$MYSQL_DATABASE"' > backups/ghost.sql
docker compose cp changedetection:/datastore/. backups/changedetection/
docker compose cp ghost:/var/lib/ghost/content/. backups/ghost-content/
docker compose up -d --wait database ghost-db browser changedetection backend ghost ui
docker compose ps -a worker
```

Check each command succeeds before treating the backup as complete. Protect dumps and both copied directories: they include account/integration data and CD secrets. Retain `.env` separately in secure storage. Restore PostgreSQL with `pg_restore`, MySQL with `mysql`, CD at `/datastore`, and Ghost content at `/var/lib/ghost/content`, preserving ownership with writers stopped. Restore the same coordinated snapshot, including publication identities, revisions and activation state; restoring only PostgreSQL or only Ghost can create ambiguous publication state. First restart with publishing disabled, inspect identities and settings, then enable. Test restores in an isolated project before relying on backups. See [safe publication recovery](deployment/GHOST.md#publication-and-recovery).

## Tests

### Unit/integration checks with PostgreSQL

With the normal stack built and its database running:

```sh
docker compose run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" backend sh -c 'unset ASSESSMENT_ENABLED; TEST_DATABASE_URL="$DATABASE_URL" python -m unittest discover -s /checks -p "test_*.py" -v'
```

These checks use real PostgreSQL in a unique disposable schema, removed on teardown, with controlled HTTP responses. `TEST_DATABASE_URL` is required for the database tests; the command supplies it from the container environment.

### Public access and weekly revisions

The suite above includes `test_digest.py` and `test_staff.py`: full-text inclusion beyond 40 stories, deterministic missing-LLM preparation, managed revision/reconciliation behavior and staff inclusion provenance. Check the built Ghost access middleware with controlled models/sessions, then run the read-only anonymous routing check against the local deployment:

```sh
docker run --rm --entrypoint node -v "$PWD/tests/newsletter:/checks:ro" epinews-ghost:local /checks/check_weekly_access.cjs
python3 tests/newsletter/check_weekly_http.py
```

`EPINEWS_TEST_ORIGIN` overrides the HTTP check's default `http://localhost:8080`. Historical newsletter-only individual-article-denial/two-tab results are superseded; the [local public-news acceptance record](deployment/GHOST.md#local-public-news-acceptance--2026-10-14) covers the built route-boundary and read-only HTTP checks plus isolated real-Ghost access/layout checks. Retain news ordering and weekly-post exclusion, three-tab order, public human-published articles, private draft/scheduled URLs and staff routes, and latest weekly root/archive at desktop/mobile widths. Retain discovery/API blocks, the legacy latest-page redirect, admin redirects, shared assets and health checks. Anonymous checks alone do not prove staff login, private previews, inclusion groups or native editing. Full admin-retirement acceptance remains pending; this docs follow-up records supplied evidence without rerunning full smoke ingestion or backend tests.

For actual Ghost update acceptance, response-loss reconciliation, concurrent-edit 409 protection and persistence across recreation, run `check_digest_revision.py` only in an isolated `epinews-smoke` stack with current backend/checks mounted, healthy PostgreSQL/Ghost and its worker stopped. Using that stack's Compose files and project on every command:

```sh
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" backend python /checks/check_digest_revision.py run
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml up -d --no-deps --force-recreate --wait database ghost-db ghost
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" backend python /checks/check_digest_revision.py verify
```

The revision check creates smoke-only posts and a retained isolated schema; `verify` uses its saved checkpoint. Do not run it against the normal installation. These commands are verification procedures, not claims of results or remote rollout.

Check the ChangeDetection fetch guard in its own image:

```sh
docker compose run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" changedetection python /checks/check_fetch_guard.py
```

Check the render endpoint's HTML and RSS/Atom parsing, URL guards, authentication and error handling in the same image:

```sh
docker compose run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" changedetection python /checks/check_article_render.py
```

Check the running browser's public HTTPS access, JavaScript rendering, private subresource/navigation blocking, redirect blocking and simulated late DNS resolution to loopback:

```sh
docker compose run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" changedetection python /checks/check_browser.py
docker compose exec -T browser python3 - < tests/newsletter/check_browser_kernel.py
```

The first check needs public access to `https://example.com`. Redirect/JavaScript responses are synthetic; the DNS case maps a public-looking hostname to loopback inside Chromium, rather than operating a live rebinding DNS server. The kernel check verifies the running controller has dropped network capabilities and a real Chromium process has an unprivileged UID, no capabilities and no-new-privileges. The smoke-only `--watch` option also creates and removes a real CD browser watch and verifies its persisted snapshot.

Recorded verification and browser evidence: [docs/newsletter-verification.md](docs/newsletter-verification.md).

### Dedicated Docker smoke test

Run one smoke test at a time from the repository root, using **fresh `newsroom-smoke` volumes**. Requires Docker Compose with `!override` support and Node.js. The override fixes isolated image tags, disposable credentials and loopback ports; normal-stack services and volumes remain untouched.

The runner builds the stack, runs the full PostgreSQL-backed suite and fetch/browser/kernel boundary checks, then exercises ingestion and actual Ghost publication:

```sh
sh tests/newsletter/run_smoke.sh
```

To preserve existing smoke evidence, select a fresh volume namespace, for example `SMOKE_VOLUME_PREFIX=newsroom-smoke-ghost-editing sh tests/newsletter/run_smoke.sh`. The prefix must start with `newsroom-smoke`; use the same prefix for later inspection or cleanup. Containers and ports remain in the fixed `newsroom-smoke` project. Normal-stack volumes are unaffected.

The synthetic article fixture uses `11.203.0.2:8090` on an internal smoke-only bridge. This public-classified address is locally routed, never internet-hosted; it lets the unchanged URL/DNS/kernel guards exercise real article discovery and capture. Model/control traffic and other services retain the private default network.

`ghost_smoke.py` creates a real owner and integration through Ghost APIs, activates Arabic Edition, and retains its generated integration key only in a protected smoke volume. It edits articles through Ghost, checks that initial delivery/reconciliation never overwrites edits (including edits before acknowledgement and legacy uncertain updates), and verifies the EpiNews snapshot stays unchanged. Outage/recreation checks retain terminal handoff and retry only new initial deliveries. `smoke.py` covers listing archives, article captures, provider retry and snapshot retention. Admin-retirement acceptance requires all admin deep/asset redirects, unconditional editorial HTTP 410 responses, operator authentication and Ghost staff/edit/public/upload checks. Local verification of these retirement checks is pending; earlier smoke records do not establish it. No manual Ghost setup or exported integration key is needed. Failed assertions stop the runner and retain evidence.

While running, the smoke Ghost dashboard is at <http://localhost:19080/ghost/>, public Ghost at <http://localhost:19080/>, and CD at <http://localhost:19500>. The isolated operator API uses token `smoke-token`; legacy admin links must redirect to Ghost. Source/model responses are synthetic; this does not validate live-provider credentials or SMTP delivery. See [historical verification and fixture details](docs/newsletter-verification.md#real-ghost-verification--2026-10-04).

After inspecting results, optional destructive cleanup removes **only** the disposable project's containers and volumes:

```sh
docker compose -p newsroom-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml down -v
```
