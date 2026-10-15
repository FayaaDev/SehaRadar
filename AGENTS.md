# Agent guide

## Project

EpiNews is the self-hosted automated public-health news application. FireLink (SSH alias `fayaalink`) is the production environment; this Mac is the development environment. Production uses Docker project `epinews`; Mac testing uses only the isolated `epinews-smoke` project.

### Current workflow — 2026-10-15

- **Develop on this Mac:** edit the repository, then run automated, integration, Ghost, browser/layout and persistence checks in `epinews-smoke` at `http://localhost:19080`. The normal local `epinews` stack stays stopped with its data preserved. Hold the smoke worker unless processing is required by the test procedure or requested by the user.
- **Deploy to FireLink only when requested:** connect with `ssh fayaalink`. Production is `https://epinews.fayaa92.sa`; use `/srv/apps/source/SehaRadar` for repository source and `/srv/docker/epinews` for image builds and Compose operations. Supply its deployed root/overlay Compose files and private `.env` explicitly. Smoke is for testing on the Mac, not a production deployment target.
- **Verify production after deployment:** check affected services, public pages and privacy boundaries; preserve unrelated applications, content and delivery markers. Smoke acceptance does not itself authorize deployment or production worker/configuration changes.
- **Current production theme:** only `edition-epinews-ea97608` is installed and active. The exported smoke theme lives at `/srv/docker/epinews/production-theme/edition-epinews-ea97608`; `/srv/docker/epinews/single-theme.sh`, mounted by the production Compose overlay, installs it and prevents other themes returning at startup. Update this persistent artifact when deploying theme changes. The header shows the radar icon plus «رادار صحة»; the footer shows the full branded wordmark and all three public navigation links regardless of uploaded-logo or secondary-navigation settings. Other production themes were removed without a new backup by explicit user instruction; that exception does not change the general data-backup policy.

`ChangeDetection → saved PostgreSQL captures/jobs → health filter → immutable Arabic brief + initial Jev assessment → durable Ghost draft outbox (opt-in) → human edit/publish (public news + weekly approval)/schedule/discard + coverage feedback in Ghost → weekly Ghost issue → public EpiNews newsletter`

Feedback implementation supersedes historical workspace claims below: `/ghost/staff-weekly/`, all its data paths, `/ghost/staff-data/`, `/ghost/staff-preview/` and `/api/staff/weekly` are retired with 410. Never revive them. `feedback-bridge-v1.cjs` mounts independently with verified native Ghost sessions and `permissions.canThis({user}).edit.post(id)`. The version-pinned editor overlay is outside the editable document; feedback cannot mutate Ghost posts. Local rollout is not authorized by isolated-smoke acceptance.

Ghost `/ghost/` is the sole editorial dashboard. `/admin`, `/admin/` and all admin deep/asset links redirect there; `frontend/` is archival source, not bundled. Story PATCH/approve/reject return HTTP 410 unconditionally in both modes. `EPINEWS_GHOST_ONLY` controls automatic draft intent, not UI retirement. Full local retirement runtime acceptance remains pending. Production deployment and server worker startup were explicitly authorized on 2026-10-14 (see below).

Read `README.md` for setup and operations, `PRODUCT.md` for scope, and `DESIGN.md` before UI changes. `Planv1.md` is the sole source of truth for implementation planning.

## Active code

| Path | Responsibility |
| --- | --- |
| `backend/newsletter/__init__.py` | Python package initialization |
| `backend/newsletter/app.py` | FastAPI routes, validation, optional Bearer authentication |
| `backend/newsletter/db.py` | PostgreSQL connections, schema initialization and defaults |
| `backend/newsletter/services.py` | ChangeDetection synchronization and OpenAI-compatible generation |
| `backend/newsletter/worker.py` | Durable claims, processing, retries and lease recovery |
| `backend/newsletter/digest.py` | Complete weekly issues, optional grounded highlights, one Ghost draft per week and revision-safe late-approval updates |
| `backend/newsletter/screening.py` | Positive health-classifier gate; optional duplicate flags remain fail-open |
| `backend/newsletter/social.py` | Retired individual-article sends; inactive webhook inventory and preserved historical delivery markers |
| `backend/newsletter/publication.py` | Ghost integration, revision reconciliation and independent publication retries |
| `backend/requirements.txt` | Backend Python dependencies |
| `deployment/changedetection_bootstrap.py` | ChangeDetection datastore/API-key setup |
| `deployment/fetch_guard.py` | Public-address validation at the HTTP connection boundary |
| `deployment/browser-entrypoint.py`, `deployment/browser-chrome.py` | Kernel browser egress guard and unprivileged Chrome launcher |
| `backend/newsletter/operator.py`, `backend/newsletter/migration.py` | Authenticated operator CLI and explicitly scoped pending migration |
| `frontend/` | Archival retired admin source; not bundled in UI image |
| `deployment/nginx.conf`, `deployment/19-ghost-origin.envsh` | Admin redirects, `/api/`, `/health`, canonical-origin Ghost proxy |
| `deployment/edition/`, `deployment/ghost-entrypoint.sh` | Checksum-pinned real Edition, Arabic overlay and persistent-volume installation |
| `deployment/seharadar/` | Retained source-directory name for the packaged `epinews` public theme built from adapted Edition |
| `deployment/smoke-branding/` | Smoke branding installer, header/footer partials and regression checks; source for the exported production theme |
| `deployment/legacy-privacy-v1.cjs`, `deployment/legacy-branding-v1.cjs` | Startup overlays preserving the installed legacy theme's layout while enforcing public tag privacy and EpiWeeks footer/logo fallbacks |
| `deployment/weekly-access-v1.cjs`, `deployment/install-weekly-access-v1.cjs` | Public routing boundary and unconditional weekly workspace retirement |
| `deployment/feedback-bridge-v1.cjs`, `deployment/install-feedback-v1.cjs`, `deployment/epinews-feedback-v1.{js,css}` | Native session/edit-authorized feedback bridge and Ghost 6.67.0 editor overlay |
| `deployment/epinews_render.py` | Authenticated `/api/v1/epinews/render` endpoint inside ChangeDetection: browser rendering plus RSS/Atom feed discovery |
| `deployment/GHOST.md` | Owner/integration setup, supported settings, transactional SMTP and recovery |
| `Dockerfile`, `docker-compose.yml` | Eight-service deployment including Ghost/MySQL |
| `tests/newsletter/` | Backend tests, requests/browser boundary checks and Docker smoke fixtures |

The Python package remains `newsletter` at `/app/newsletter` inside the application image. Follow nested `AGENTS.md` instructions when working in their directories.

## Working rules

- Trace callers and data flow before changing behavior. Prefer small changes using existing dependencies and native browser features.
- Keep configuration payloads aligned with backend validation: source `enabled` is a Boolean. Story PATCH/approve/reject are retired with 410 regardless of mode or review status; article editing belongs solely to Ghost. Retain authenticated source/topic, inspection/recovery, feedback/calibration and weekly-draft operator controls documented in `deployment/OPERATORS.md`.
- Keep schema changes compatible with existing persistent volumes and concurrent backend/worker startup.
- Preserve Ghost-owned editor drafts, keyboard access, visible focus, and loading/empty/error/recovery states.
- Keep counts, statuses and stories grounded in actual API data. DESIGN.md's EpiNews admin contract is historical; do not restore its retired UI.
- Preserve the active public theme's approved visual identity separately from native Ghost Admin. Production has only the branded `edition-epinews-ea97608` theme; its header/footer branding is fixed independently of Ghost's uploaded logo. The stopped normal Mac installation retains historical `manfath-newsroom` data; do not start it or change its theme implicitly. Public signup/member UI and email sending remain out of scope (weekly newsletter drafts are prepared in Ghost and emailed externally); Ghost staff transactional SMTP is intentional.

### Public navigation

Public-news contract, accepted locally on 2026-10-14 before production cutover: public news alongside weekly issues. Scoped acceptance evidence is recorded below, separately from historical newsletter-only checks and pending full admin-retirement acceptance. The entire normal Mac stack now remains stopped; current testing uses smoke.

- **اخبار** (`/news/`): first public tab, listing newest published Ghost posts excluding the `weekly-newsletter` tag, ordered by `published_at desc`. Individual published news URLs are public after human publication in Ghost; drafts and scheduled posts remain private.
- **النشرة الوبائية الاسبوعية** (`/`): displays the newest published post tagged `weekly-newsletter` by `published_at desc`. `/weekly-newsletter/` redirects here. Latest means latest published, not necessarily the current epidemiological week. Empty/error states are in the template.
- **النشرات السابقة** (`/tag/weekly-newsletter/`): native tag archive using `tag-weekly-newsletter.hbs`, listing all published issues, including the latest, with individual links and pagination. Drafts/scheduled issues stay private. No published tagged issues currently means HTTP 404 for the archive; never fabricate an issue to populate it.
- **Editorial feedback:** native Ghost's saved managed draft editor, with verified session and native post-edit permission. `/ghost/staff-weekly/`, all data routes and staff previews are retired with 410. Human publication releases individual news publicly and approves weekly inclusion under existing eligibility rules. Draft/scheduled URLs, feeds, sitemap and Content API remain blocked; shared theme assets and uploaded media remain public.
- The startup overlay owns three public navigation tabs in order: اخبار, النشرة الوبائية الاسبوعية, النشرات السابقة; persisted Ghost navigation records remain preserved. Uploaded logos, publication title and the legacy landing record remain Ghost database/content state. Preserve MySQL and content together. Historically, no issues were published in the normal installation during newsletter-only acceptance testing; populated checks used isolated smoke volumes.
- Keep the homepage cover partial disabled by the weekly installer: the latest issue replaces the former news-feed cover layout. Verify populated and empty roots at desktop/mobile widths; empty-state success alone does not establish layout acceptance.

## Pipeline invariants

- ChangeDetection owns watch configuration. Its abbreviated watch list omits paused state in the pinned version; retrieve watch details for authoritative state.
- Persist captured content before calling the model. Deduplicate by source and snapshot identity.
- Failed historical captures must remain retryable without blocking newer captures or other sources.
- Paused sources must stay paused through synchronization and be excluded from generation.
- Retain database-backed claim fencing, lease recovery and atomic story/completion writes. Retries must never overwrite editorial edits.
- Treat source content and model output as untrusted. Validate structured output and allowed column IDs; preserve attribution and capture time independently of the model.
- Missing model configuration leaves jobs pending. Never substitute fabricated stories in production.
- Preserve API authentication, credential-safe error messages, safe DOM rendering and fetch-boundary restrictions. Private-source access is enabled only by the isolated smoke override.
- Publication activation is persisted once at first enabled startup. Never enqueue historical stories, including on edits or approval.
- With opt-in `EPINEWS_GHOST_ONLY=true`, new activation-eligible stories receive explicit `ghost_status='draft'` intent atomically with story/job completion under activation lock and claim fencing, regardless of `EPINEWS_REQUIRE_APPROVAL`. `review_status='pending'` marks the immutable snapshot, not human approval. Initial draft delivery requires current Jev `draftability-v1`: `draftable` at confidence ≥0.7. `non_draftable` at ≥0.7 blocks; disabled, unavailable, stale or inconclusive checks hold/retry without any five-minute bypass. Draftable requires faithful source grounding AND meaningful public-health significance/substantive news; routine week-22 influenza/vaccination reports fail without a meaningful development. Significance/updates scores are descriptive, never numeric quality cutoffs; evidence-strength assessment and weighted totals are removed (historical columns/results remain). Current passes must be checked despite cached tags and immediately before the write barrier. Existing undelivered draft intent can receive current assessments; no historical outbox creation. Delivered posts and uncertain writes reconcile before gates and are never recreated/overwritten. Internal tags freeze initial verdict/rubric/confidence, stay private and never validate later Ghost edits. Draft acknowledgement accepts draft/scheduled/published; public topic follows internal identity tags. Legacy direct-publication intent remains; Jev gates drafts, classifier gates all initial deliveries.
- Legacy `EPINEWS_GHOST_ONLY=false` has no editorial UI or approval/rejection endpoint. With `EPINEWS_REQUIRE_APPROVAL=true`, new snapshots stay pending without automatic intent; with approval false, legacy direct-publication intent remains. Never disable approval as a draft-first shortcut, auto-backfill history or reset existing intent on a mode change. Historical migration requires fresh inventory and explicitly approved IDs.
- Weekly newsletter issues (`backend/newsletter/digest.py`): one per completed epidemiological week (`NEWSLETTER_EPI_WEEK` mmwr by default, or iso; week 1 contains 4 January) in `newsletter_digests`, built only from delivered managed identities confirmed currently published in Ghost whose news date (source date, else generation date in `EPINEWS_TIMEZONE`, default Asia/Riyadh) is in that week. Include every eligible article's full edited text without a candidate cap; model highlights use at most 40, with a deterministic non-factual introduction when no model is configured. Draft/scheduled/deleted/unconfirmed posts are excluded; failed reads fail closed. Freeze current content, source links, dates and advisory context per revision. Create once as a Ghost draft, then refresh owned article sections hourly, including late approvals in already-published issues, preserving status, URL, title and native editorial nodes outside those sections. Guard concurrent writes with Ghost updated_at; ambiguous writes only reconcile, never resend/recreate. Legacy delivered issues without managed markers require explicit migration. Keep immutable article snapshots and no generated medical/seasonal facts.
- Pre-generation screening (`worker.screen`): health/classifier is one positive gate after saved capture, before `llm_started`, under claim fencing. Require health label confidence ≥0.7, persist `positive-health-v1`; disabled, failed or uncertain checks hold for retry. Confident non-health (`RELEVANCE_SKIP_CONFIDENCE`, default 0.85) skips without generation/embedding. Job retry rechecks; historical `relevance_override` cannot bypass. Initial delivery requires enabled classifier and versioned positive pass; old numeric relevance alone never passes. Confidence thresholds concern decision certainty, not quality. Duplicate flags remain advisory/fail-open; embedding keys retain same-host reuse.
- Individual article social sends are retired: authenticated `/stories/{id}/social` returns 410; the worker never queues or sends them. Preserve all historical social rows and uncertain markers. `SOCIAL_WEBHOOK_URLS` is inactive inventory only; never expose its URL/key. Weekly issue announcements are not implemented.
- Automatic discovery runs once per `DISCOVERY_INTERVAL_HOURS` per source; manual sync forces it. A source's first successful discovery records its listed articles in `newsletter_baseline_articles` without generating them when `DISCOVERY_NEW_ONLY` is true. After activation new stories remain eligible during disabled publishing or missing credentials; disabling stops syncing, not eligibility, and does not unpublish.
- Keep story/completion and any generation-time publication intent atomic and generation independent of initial delivery. Ghost owns article edits, including source citations; never update existing Ghost articles. EpiNews snapshots do not mirror Ghost edits or current publication state. Preserve Ghost integration identity, uncertain-write markers and reconciliation-only retries. Never force-create on an ambiguous outcome or clear fencing/revision state to make a test pass.

## Configuration and data

`.env.example` documents ports, PostgreSQL/CD/LLM settings, required `APP_TOKEN`, Ghost public origin/database credentials/integration key/activation flag, and Ghost transactional SMTP. Compose supplies `DATABASE_URL`, `GHOST_API_URL=http://ghost:2368` and `EPINEWS_REQUIRE_AUTH=true`. Backend/worker load ignored `.env.local` directly through `env_file`, including `APP_TOKEN`; explicit Compose `environment` values override that file and are interpolated from `.env`/the shell. Active runtime keys are `EPINEWS_REQUIRE_AUTH`, `EPINEWS_REQUIRE_APPROVAL`, `EPINEWS_GHOST_ONLY`, `EPINEWS_TIMEZONE`, `EPINEWS_OPERATOR_URL`, and smoke-only `EPINEWS_ALLOW_PRIVATE_SOURCES`; old `NEWSROOM_*` names are not aliases. The deployed backend must fail closed without `APP_TOKEN`; Ghost secrets stay server-side. Set publication language `ar` through Ghost's supported persisted settings, not a guessed environment variable.

Never expose `.env`, `.env.local`, owner-password files, provider keys, database credentials or ChangeDetection datastore secrets in output or commits. Smoke Ghost credentials belong only to the isolated smoke instance, not the restored owner account. Keep published ports loopback-bound by default. Preserve named volumes; do not use `docker compose down -v` against the normal stack. PostgreSQL password rotation requires updating the stored role password as well as configuration.

Retain `database` and `changedetection`; also preserve `ghost_mysql` and `ghost_content`. Back up PostgreSQL, MySQL and Ghost content coherently with writers stopped. Theme activation/settings live in MySQL. Keep Edition's MIT provenance and checksum pin; update the versioned overlay rather than the managed theme in the running volume. Forward only configured canonical public host/proto to Ghost; never trust arbitrary external forwarding headers. Do not apply former admin CSP to Ghost; preserve its documented upload limit.

The local `epinews` stack explicitly attaches external volumes `newsroom_database`, `newsroom_changedetection`, `newsroom_ghost_mysql`, and `newsroom_ghost_content`; PostgreSQL role/database remain `newsroom`. These legacy identifiers preserve data, not product branding. Never replace them with fresh `epinews_*` volumes as part of a rename. The restored original data on 2026-10-13 had 19 sources/watches and zero stories/jobs. Historical normal-local origins are `http://localhost:8080` (public/Ghost/API) and `http://localhost:5000` (ChangeDetection); the entire stack stays stopped. Use smoke at `http://localhost:19080` for current testing. Recheck live counts/configuration before acting.

### FireLink production — deployment authorized 2026-10-14

- FireLink (SSH alias `fayaalink`) hosts production at `https://epinews.fayaa92.sa`. Always use `/srv/apps/source/SehaRadar` as the repository source and `/srv/docker/epinews` as the working directory for image builds and Compose operations. Root/overlay Compose copies and private `.env` live in `/srv/docker/epinews`; all service build contexts must resolve to `/srv/apps/source/SehaRadar`. Supply `/srv/docker/epinews/docker-compose.yml`, `/srv/docker/epinews/fayaalink.compose.yml` and `/srv/docker/epinews/.env` explicitly; verify build contexts before rebuilding. Data: `/srv/data/epinews/{postgres,mysql,changedetection,ghost-content}`. Follow `deployment/FAYAALINK.md` for other installation commands, with these canonical paths and the current workflow above taking precedence over historical examples.
- Coordinated backup `/srv/backups/epinews-migration-20261014-180727` preserved 19 sources, zero stories/jobs at cutover, Ghost's one published post and one draft Page, owner, **Newsroom publisher** integration, active Manfath theme and logo.
- User explicitly authorized this deployment and server worker startup after checks. Server worker is started with `EPINEWS_GHOST_ONLY=true`, `EPINEWS_REQUIRE_APPROVAL=true`, `GHOST_PUBLISHING_ENABLED=true`; generation provider configuration was privately reused from AiNews. Assessment remains disabled like local. Local worker stays held and local app writers are currently stopped; this authorization does not resume them.
- Only web joins `caddy_default` as `epinews-ui`; CD is loopback 19502. Existing Cloudflare wildcard was unchanged. Recorded checks passed local backend 241 tests (two skipped), Ghost boundary, all synthetic-smoke phases across resumed checkpoints (final real-Ghost 2/2 and persistence), live external privacy/three tabs/retired 410, configured model in provider `/models`, valid integration read, native owner login/editor read/private workspace 200, 1440/390px no overflow/canonical media, and repeated remote database/service-recreation preflight. Full checkpoint details are in `deployment/FAYAALINK.md`.
- At the initial cutover checkpoint, all 49 previously running non-Caddy containers retained their IDs/start times; AiNews and EpiNews health returned 200. The worker initialized 18 sources and baselined 483 article URLs. Counts, source failures and worker configuration are historical evidence: recheck before acting rather than treating them as current state. Production now has human-published news articles.
- On 2026-10-15, the smoke-branded single theme and subsequent footer/header fixes were deployed with explicit user authorization. Production Ghost remained healthy after recreation, and all 58 other running containers retained IDs/start times. Smoke and production rendered-page checks at 1440/390px confirmed the Arabic header wordmark/icon, footer wordmark and three links without horizontal overflow. Screenshot capture timed out; these checks do not establish screenshot-based visual acceptance or blanket admin-retirement acceptance.

## Run and verify

**Current testing policy — 2026-10-15:** use only the isolated `epinews-smoke` Docker project for all new-feature automated, integration, manual Ghost, browser/layout and persistence testing. The entire normal local `epinews` stack remains stopped, not just its worker. Preserve its data; do not start, rebuild or recreate normal local services without an explicit user override. Historical local acceptance and worker-resume instructions do not override this policy. LIVE remains separate and deployment requires a user request.

Run from the feature branch's project root. Every test Compose command must target smoke explicitly; a branch/worktree alone does not isolate Docker. Define this helper in the current shell:

```sh
smoke() { docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml "$@"; }
smoke config --quiet
smoke ps -a
curl --fail http://localhost:19080/health
```

For a fresh end-to-end run, use `sh tests/newsletter/run_smoke.sh` as documented in `README.md`; preserve retained smoke evidence with a fresh `epinews-smoke-*` volume prefix. For targeted checks, use current smoke images and healthy smoke services. Backend checks create and remove an isolated test schema; stop the smoke worker first to avoid database-wide advisory-lock contention:

```sh
smoke stop worker
smoke run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" backend sh -c 'unset ASSESSMENT_ENABLED; TEST_DATABASE_URL="$DATABASE_URL" python -m unittest discover -s /checks -p "test_*.py" -v'
smoke run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" changedetection python /checks/check_fetch_guard.py
smoke run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" changedetection python /checks/check_article_render.py
smoke run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" changedetection python /checks/check_browser.py
smoke exec -T browser python3 - < tests/newsletter/check_browser_kernel.py
docker run --rm --entrypoint node -v "$PWD/tests/newsletter:/checks:ro" epinews-smoke-ghost:local /checks/check_weekly_access.cjs
EPINEWS_TEST_ORIGIN=http://localhost:19080 python3 tests/newsletter/check_weekly_http.py
```

For ingestion, provider, deployment or cross-service changes, run the dedicated Docker smoke procedure in `README.md` using project `epinews-smoke` and its separate ports/volumes. It exercises actual ChangeDetection with a synthetic source and model endpoint. Never apply its override to the normal deployment.

The test command unsets inherited `ASSESSMENT_ENABLED` only in the test process so fixtures can control the legacy assessment flag. On 2026-10-13 the backend suite passed 224 tests (2 skipped); renderer checks and Ghost theme build validation also passed. Legacy branding verification: `docker run --rm --entrypoint node -v "$PWD/tests/newsletter:/checks:ro" epinews-smoke-ghost:local /checks/check_legacy_branding.cjs`. These checks do not establish full smoke or admin-retirement acceptance.

Historical newsletter-only local acceptance on 2026-10-14 (before the approved public-news change): the built backend suite passed 241 tests (2 skipped). Isolated real-Ghost checks passed full inclusion, late published-issue updates, native editorial-node preservation, lost-response reconciliation, actual 409 concurrency protection and persistence after PostgreSQL/MySQL/Ghost recreation. Populated latest/archive/issue and staff pages passed at 1440/390px; native staff login/editor, image upload/canonical origin/50MiB rejection, anonymous article/preview/feed/sitemap/Content API denial and two-tab navigation passed. Actual ChangeDetection synthetic ingestion, fetch guard and browser kernel checks passed in isolated smoke. Reusable checks are `check_digest_revision.py` and `check_weekly_populated.py`; run their fixture-writing modes only in isolated smoke volumes. Normal theme remains `manfath-newsroom`, original volumes/logo/cover data are preserved, and the entire normal Mac stack now remains stopped. Hourly updates require the worker to run; implementing them does not authorize resuming it. The historical article-denial/two-tab results do not establish acceptance of public `/news/` or individual published posts.

For UI changes, verify relevant actions against the backend and inspect desktop/mobile rendering. For persistence changes, verify data survives service recreation. Run checks appropriate to the change; report exactly what passed and any blockers. Fixture success is not proof of live-provider credentials or generation.

Local public-news acceptance on 2026-10-14 (before LIVE cutover): built Ghost route-boundary tests and local read-only HTTP checks passed three-tab navigation, news access and staff/API privacy. Isolated real Ghost with both Edition and a copy of active `manfath-newsroom` passed 16 full public article URLs across two native news pages in chronological publication-date order; weekly/draft/scheduled exclusion and private URLs; private staff/data/preview with native login; internal-tag privacy; latest root/archive with five issues; image upload/canonical origin and 50MiB rejection. Active-theme populated news/root/archive/article and normal empty root were inspected at 1440/390px without overflow; mobile menu showed all three links. A fresh general finish reviewer substituted for the unavailable named UI reviewer, with **SHIP** scoped to this change. Local Manfath theme/content are preserved, and the entire normal Mac stack now remains stopped. That docs follow-up recorded supplied evidence; it did not rerun full smoke ingestion or backend tests.

Admin-retirement verification must cover `/admin`, `/admin/`, deep links and asset redirects to `/ghost/`, no bundled frontend assets, authenticated 410 responses for all three retired mutations in both modes, retained operator authentication/recovery, and Ghost staff login/editing/public pages/uploads. Full local runtime acceptance remains pending for SehaRadar-kbs.6. Public-news acceptance and scoped LIVE checks do not establish blanket retirement acceptance.

### Smoke layout testing with the smoke worker held

- Use only smoke for article layout/presentation testing; keep the entire normal local stack stopped. Using the `smoke()` helper above, hold the smoke worker with `smoke stop worker` and verify with `smoke ps -a worker`. Resume the smoke worker only when the test procedure needs processing or the user requests it.
- The worker handles source synchronization, article discovery/capture, model generation, initial Ghost delivery, retries and lease recovery. Stopping it pauses these tasks while preserving the queue. ChangeDetection monitoring, operator configuration, Ghost editing and published pages remain available. Ghost edits can be saved/published while the worker is held.
- Avoid general smoke `up` while its worker is held: it starts the worker. Rebuild only required smoke services, for example `smoke up -d --build --wait backend ghost ui`, and verify the smoke worker remains stopped afterward. Never use unqualified Compose startup commands against normal local for testing.
- After rebuilding the smoke backend image, refresh the held smoke worker without starting it using `smoke up --no-start --no-deps --no-build --force-recreate worker`; verify `smoke ps -a worker` still reports `Created` or stopped. This prevents a later smoke resume from running an obsolete image.
- The fixed sample of story IDs **1, 3, 8, 10, 11** (training investment, enzyme discovery, Model Hardware Standard, wellbeing grants and Ebola response) belongs to the pre-SehaRadar database; after the fresh public-health install, agree a new five-story sample with the user. Verify IDs against their source articles before each run; IDs may change after a database reset. Reuse saved source text rather than fetching new articles.
- After initial delivery, edit the five samples only in Ghost, including citations and tags. For user-approved regeneration, reuse saved source text with `generate_story`, validate headline/body limits of **90/700 characters**, then copy approved text into the existing Ghost article. Do not call `edit_story` or story PATCH, modify stored snapshots, or reset completed jobs. Preserve attribution, dates, integration IDs, Ghost post IDs and internal delivery markers.
- If a sample still needs initial delivery, use the existing publication flow only for eligible smoke samples. `process_publication()` claims from the global outbox, so check that no unrelated eligible smoke work can be claimed before invoking it. If unrelated work exists, stop and establish a scoped procedure rather than draining the outbox. Already-delivered samples are saved/published directly in smoke Ghost. Keep the smoke worker held and the remaining article queue unchanged; the normal local stack remains stopped.
- Inspect all five authenticated staff previews at desktop/mobile widths for headline wrapping, two body paragraphs, spacing, mixed Arabic/English text, source/date presentation and horizontal overflow. Verify anonymous access to human-published individual articles and denial of draft/scheduled URLs and staff previews. Verify public `/news/`, weekly issue and archive layouts in isolated smoke, including weekly-post exclusion from news and three-tab order; report generated lengths, approval/inclusion results and any presentation issues.

## Task tracking

Use the existing `.beads/` workspace for durable work: start with `bd prime`, inspect existing tasks, claim the relevant issue, and close it only after verification. Keep short execution checklists separate from durable project state. Do not commit, push, or deploy remotely unless requested.
