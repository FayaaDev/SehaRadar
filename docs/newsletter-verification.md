# Newsletter verification — 2026-10-03

## Admin-retirement verification status — SehaRadar-kbs.6

Local API/routing and isolated integration verification passed on **2026-10-13**.
Ghost staff/editor and public-article browser checks passed; the homepage overflow
was corrected and verified locally under `SehaRadar-kgx` below. Final remote rollout requires
explicit user authorization. Records below preserve historical evidence; earlier
admin UI, asset, editing and HTTP 409 checks do not establish retirement acceptance.

Acceptance must verify `/admin`, `/admin/` and all admin deep/asset redirects to
`/ghost/`, no bundled frontend assets, authenticated HTTP 410 for story
PATCH/approve/reject in both modes, retained operator authentication/recovery, and
Ghost staff login/editing/public pages/uploads at desktop/mobile widths. Draft-mode
opt-in remains separate from unconditional UI/API retirement.

- PostgreSQL-backed suite: 224 tests run, 222 passed and two opt-in real-Ghost tests
  skipped. Both real-Ghost tests subsequently passed in the isolated smoke stack.
- Isolated project `newsroom-smoke`, volume prefix
  `newsroom-smoke-retirement-20261013`: direct 308 admin/deep/asset redirects,
  absent bundled admin directory, Ghost HTML/JS/CSS, no inherited admin CSP,
  operator authentication, retired mutation 410s, ingestion/retry/dedup,
  fetch/article/browser/kernel boundaries, assessment, real Ghost image uploads,
  editor ownership, outage/reconciliation and full store/service recreation passed.
- Browser continuation: `/admin/` reached Ghost sign-in, the isolated smoke owner
  signed in successfully, and a disposable draft accepted mixed Arabic/English
  title/body edits and a feature-image upload. Reload preserved content and image;
  a subsequent mobile title edit also persisted. Native editor controls remained
  visible with no horizontal overflow at 1440×1000 and 390×844.
- Existing synthetic published article title/date/body/citation-area rendering
  inspected at both widths with no horizontal overflow. Its synthetic fixture
  feature image did not decode in the browser; the separately uploaded real PNG
  decoded and persisted in the native Ghost editor.
- Edition smoke homepage rendered blank at both widths: Tiny Slider's hidden live
  region uses `left:-160000px`, expanding RTL document width to 161312/160355px.
  Temporarily removing that node from layout in browser memory restored the
  visible mobile homepage and reduced width to 375px. No theme files changed;
  accessible persistent correction and acceptance tracked as `SehaRadar-kgx`.
- Browser screenshots: `retirement-editor-{desktop,mobile}.png`,
  `retirement-article-{desktop,mobile}.png`, `retirement-public-{desktop,mobile}.png`
  and `retirement-home-diagnostic-mobile.png` in the approved session temp directory.
  Disposable browser draft ID: `6ace0cfad9823200011ba619`, retained only in smoke
  Ghost as an unpublished verification artifact.
- Normal backend recreation failed closed because local `APP_TOKEN` is empty;
  normal-stack health acceptance remains blocked on private operator configuration.
  Both normal and smoke workers are stopped. No remote rollout or commits.

## Weekly newsletter navigation — 2026-10-13

- `SehaRadar-a6d`: added native Ghost latest-issue page `/weekly-newsletter/` and dedicated tag archive `/tag/weekly-newsletter/`, with primary labels «النشرة الوبائية الاسبوعية» and «Prevoius NewsLetter». Archive links retain each issue's epidemiological week/year and use native pagination. Both themes inherit the templates; future published tagged issues update the views automatically.
- User explicitly authorized publishing the existing synthetic week-41 issue (`6ace17d7d9823200011ba622`) only on `localhost:19080`. Its test notice now describes local publication; no email was sent. The sample week remains incomplete and the content synthetic.
- Real Ghost/MySQL theme fixture passed latest/empty views, 11-week archive pagination, individual issues, draft/scheduled exclusion in both themes, and page persistence after recreation. Both themes compiled and passed all 160 GScan rules.
- `SehaRadar-kgx`: the versioned RTL overlay now clips Tiny Slider's live region within a 1px box instead of placing it 160000px offscreen. `aria-live="polite"` remains. Desktop/mobile home, latest and archive have no horizontal overflow; mobile menu and latest/archive/individual links work.
- Six screenshots inspected at 1440px/390px: `.uizze/review/newsletter-{home,latest,archive}-{1440,390}.png`. Independent read-only finish review: **SHIP** for the authorized local navigation scope. Detector returned no findings. Existing public theme identity remains unchanged.
- Smoke Ghost recreation retained page, navigation and published test issue. Both normal and smoke workers remained stopped. No remote rollout or commit.

## Generated illustrations and Manfath lead — 2026-10-06

- Backend/ghost images built; Edition and Manfath templates compiled and passed 160 GScan rules each. Compose configuration and whitespace checks passed.
- PostgreSQL-backed suite: 127 tests run, 125 passed, two opt-in real-Ghost tests skipped. The full isolated runner (`SMOKE_VOLUME_PREFIX=newsroom-smoke-images-20261006 sh tests/newsletter/run_smoke.sh`) also passed both real-Ghost tests, upload byte/URL checks, generation counts, crash/outage retries and service recreation. After removing the unsupported GPT-image `response_format` request parameter, all 127 suite tests were rerun successfully; the full runner was not repeated for that payload-only change.
- Real Manfath fixture passed newest-featured selection, latest-post fallback, no duplicate first-page lead, complete pagination, empty/legacy/image-bearing states, theme ZIP upload, Arabic settings and persistence after Ghost recreation.
- Normal homepage and story IDs 1, 3, 8, 10, 11 were inspected at 1440px/390px after verifying IDs against saved source URLs. All five retained two body paragraphs plus citation; no horizontal overflow or broken eager images. Header/menu, mixed-script headings and image layout checked; mobile menu opened and closed. Existing citation/date wrapping remains tracked as `SehaRadar-8h7`.
- Local backend and Ghost were recreated; the worker was recreated without starting, preserving the layout hold. No text was regenerated, normal outbox drained, Ghost articles edited, remote deployment or commit performed.
- Live `gpt-image-2.5` generation at `https://cli.fayaa92.sa/v1` passed through the application helper after removing unsupported `response_format`: valid PNG, 2,124,470 bytes. The earlier credential-probe block was a tool restriction, not a provider rejection.
- On 2026-10-06, generated and attached a 1536×1024 PNG (1,889,516 bytes) only to the Ebola-response feature, story ID 11 / Ghost ID `6ac4d83e0ca5fc0001ff72a5`. Saved bytes and upload URL preceded the fenced Ghost image-only update; immediate readback preserved editorial content, tags, authors, dates and featured state. Desktop/mobile homepage and article checks passed at 1440px/390px, with the image loaded, AI caption visible and no horizontal overflow. `SehaRadar-sk8` and `SehaRadar-mw3` are closed. Other articles retained fallback images at this checkpoint; broader backfill is separately authorized and tracked as `SehaRadar-3r1`.
- Browser screenshots: temporary `manfath-images-{1440,390}-{0..7}.png` and `feature11-{home,article}-{1440,390}.png` captures under the approved session temp directory. The approved semi-realistic painterly style is now explicit in the shared image prompt; all seven image helper tests passed. The worker remains stopped.

### Published-article image backfill — 2026-10-06

- `SehaRadar-3r1`: inventoried all 11 published Ghost articles and generated images for the 10 without one, preserving the existing Ebola illustration. Used current saved Ghost editorial text without fetching new sources or modifying EpiNews snapshots/jobs/outbox. Saved image bytes and upload URLs before fenced image-only updates; every upload was retrieved and matched byte-for-byte. Editorial fingerprints (title, body, status, dates, featured flag, metadata and tag/author identities) matched before/after.
- User accepted lettering and brand marks, then requested distinct replacement compositions only for Accenture independent evaluation and the 10,000 researcher seats article. Visually inspected both replacements before attachment: elevated radial evaluation table around an AI core (2,496,792 bytes), and panoramic research-access gateway/network across disciplines (2,628,965 bytes). Other nine images remained unchanged. The shared prompt now allows relevant lettering/branding and explicitly varies viewpoint, focal subject and layout while retaining the approved painterly palette.
- All 11 public articles and homepage passed browser DOM checks at 1440px/390px: generated images decoded, article AI captions present and no horizontal overflow. The two revised articles passed a further check at both widths against their new image filenames. All ten initial generated files and both replacements were visually inspected directly. New browser screenshot capture timed out, so this run does not claim a fresh screenshot-based crop review. Results and retry-safe operational checkpoints are saved under the approved session temp directory (`published-illustrations.json`, `published-browser-checks.json`, `published-revised-browser-checks.json`).
- Seven image helper tests passed after the prompt revision; backend rebuilt and healthy, whitespace check passed. Worker was recreated with the new image using `--no-start` and remains stopped (`Created`). No global outbox processing or automatic source/generation work was resumed.

## Ghost-only editing verification — 2026-10-06

**Passed:** complete isolated Docker smoke, including service/store recreation. Earlier sections below describe historical implementations and checks.

```sh
SMOKE_VOLUME_PREFIX=newsroom-smoke-ghost-editing-20261006-v3 sh tests/newsletter/run_smoke.sh
```

- PostgreSQL-backed suite: 110 passed, two opt-in tests skipped initially; both real-Ghost tests subsequently passed inside the runner (112 distinct tests passed).
- Fetch guard, actual browser/CD watch and kernel egress checks passed with production guard code unchanged.
- Real listing archives and two independent article captures, synthetic provider failure/retry, URL deduplication and deleted-watch history passed. Story PATCH returned 409 and retained the generation snapshot.
- Ghost-only edits before initial acknowledgement survived crash/reconciliation. Legacy uncertain updates reconciled with GET only; existing Ghost content stayed unchanged. The story API supplied `ghost_post_id` and recorded handoff independently of Ghost's live draft/published state.
- Automatic worker startup/crash/restart, 255-character Ghost edit, generation during Ghost downtime and unattended initial-delivery recovery passed. Previously delivered posts remained terminal throughout the outage.
- Recreating PostgreSQL, MySQL, Ghost, CD, backend, worker and nginx retained activation, the private historical archive, Ghost IDs, Ghost-owned edits, generation attempts and event history. Final `/health` returned `{"status":"ok"}`.
- Frontend syntax and read-only snapshot/Ghost-link/state checks passed. Browser inspection at 1440px/390px found five read-only cards, three direct Ghost editor links, two historical dashboard fallbacks and no horizontal overflow. Clicking a direct link opened Ghost's separate staff sign-in. Normal worker stayed stopped; no normal-stack deployment, commit or volume deletion occurred. Old smoke evidence was retained in its previous volume namespaces.

The original smoke 502 came from using a private single-label fixture URL with the public-only article renderer (direct response: 400 `Invalid public URL`). The fixture also assumed listing snapshots were model input. A smoke-only internal bridge now routes synthetic public-classified `11.203.0.2` to per-revision fixture articles. The body includes its synthetic marker because article extraction excludes the headline. Capture phases rely on the actual worker, avoiding a manual-sync/article-render race; concurrent renderer probes returned 200/503 `Renderer busy; retry later` as designed. No production guards or ingestion behavior were weakened.

Source/model data remain synthetic; these checks do not verify live-provider credentials or SMTP delivery.

## Result

Approved scope implemented and verified locally on Docker Desktop (ARM64).

| Check | Result |
| --- | --- |
| Compose validation, builds, startup | Passed for PostgreSQL, ChangeDetection, backend, worker and nginx UI |
| PostgreSQL-backed backend tests | 17 passed; isolated schemas, including worker leases, concurrency, malformed model output, retries and preserved edits |
| Actual ChangeDetection integration | Two distinct source revisions captured, imported and persisted |
| Model integration | Controlled OpenAI-compatible HTTP fixture generated stories and selected columns; intentional provider failure recovered through retry |
| Deduplication | Repeated sync retained exactly one job/story per snapshot |
| Persistence | Entire smoke Compose project stopped/removed without deleting volumes and recreated; captured stories and browser-edited column/headline survived |
| Access controls | Missing/wrong application tokens rejected through backend and nginx; wrong ChangeDetection token rejected |
| Source fetching | Connection-boundary guard rejects private addresses and pins public DNS results; actual guarded public HTTPS request returned 200 |
| Live browser workflow | Sign-in, story edit/move/save, topic creation, source creation/pause/sync, processing view and Markdown download passed against Docker APIs |
| Draft protection | Second editor blocked while first draft stayed intact; canceled refresh preserved draft; saving succeeded |
| Responsive UI | Desktop 1440px and mobile 390px full-page captures inspected; mobile scroll width exactly 390px |
| Independent UI review | Initial draft-loss finding corrected; follow-up verdict SHIP for that finding |

## Evidence and reproduction

- Backend tests: `tests/newsletter/test_backend.py`.
- Actual-stack smoke: `tests/newsletter/compose.smoke.yml`, `tests/newsletter/fixture.py`, `tests/newsletter/smoke.py`.
- Fetch guard check: `docker compose run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" changedetection python /checks/check_fetch_guard.py`.
- Desktop/mobile evidence: `.uizze/review/desktop.png`, `.uizze/review/mobile.png`.
- Browser-exported synthetic newsletter: `.uizze/review/newsletter-export.md`.
- Startup, configuration, test and backup commands: `README.md`.

The smoke source and model responses are explicitly synthetic. No paid/live model credentials were supplied or tested. Normal operation requires the operator's `LLM_API_KEY`; without it, ingestion continues and captures remain pending.

The UI detector ran in degraded regex mode because its optional parsers were unavailable. Palette/type advisories were corrected to the supplied DESIGN.md tokens; browser inspection and an independent reviewer supplied the finish check. The existing DESIGN.md remains the visual authority.

## Reorganized path mapping

The results above record verification before the repository reorganization. This mapping updates file locations only; it does not claim a rerun against the reorganized tree.

| Previously verified path | Reorganized path |
| --- | --- |
| `newsletter/{__init__,app,db,services,worker}.py` | `backend/newsletter/{__init__,app,db,services,worker}.py` |
| `newsletter/requirements.txt` | `backend/requirements.txt` |
| `newsletter/web/{index.html,app.js,styles.css}` | `frontend/{index.html,app.js,styles.css}` |
| `newsletter/{nginx.conf,changedetection_bootstrap.py,fetch_guard.py}` | `deployment/{nginx.conf,changedetection_bootstrap.py,fetch_guard.py}` |

Root `Dockerfile`, `docker-compose.yml` and `tests/newsletter/` retain their locations. The Python package remains `newsletter` at `/app/newsletter` inside the application image.

## Reorganization verification — 2026-10-03

After moving code into `backend/`, `frontend/` and `deployment/` and removing the previous application:

- `docker compose config --quiet` and `node --check frontend/app.js` passed.
- All application images rebuilt and the five-service stack started with `--wait`; `/health` returned `{"status":"ok"}`.
- All 17 PostgreSQL-backed backend tests passed against the rebuilt image, including subprocess startup/restart persistence.
- The ChangeDetection fetch guard check passed in the rebuilt image.
- The dedicated `newsroom-smoke` deployment passed real two-revision capture, model-fixture generation/classification, authentication, UI asset/proxy requests, raw persistence, provider failure/retry, deduplication and editorial edit/move checks.
- Existing normal-stack volumes and captured records were retained. Environment variable names and Python entrypoints remain compatible with the previous newsletter layout.

Browser screenshots above document the unchanged UI from its earlier verification; they were not recaptured for this path-only reorganization. Model smoke coverage remains synthetic, not a live-provider check.

## Browser service verification — 2026-10-04

Verified locally on Docker Desktop with the digest-pinned SockpuppetBrowser service:

- Compose validation, local build/start with `--wait`, `/health`, and frontend JavaScript syntax passed. All six services are running; all healthchecked services are healthy.
- All 17 PostgreSQL-backed backend tests and the existing requests fetch-guard check passed.
- `check_browser.py` passed public HTTPS navigation, JavaScript rendering, private subresource blocking, internal-service/loopback/LAN/metadata/shared-address blocking, a synthetic HTTP redirect to an internal service, and a hostname mapped to loopback inside Chromium.
- The dedicated `newsroom-smoke` pipeline passed authentication, UI assets, two real CD captures, raw persistence, synthetic generation/classification, provider failure/retry, deduplication and editorial edit/move checks.
- `check_browser.py --watch` passed in the smoke project: a real `html_webdriver` watch captured and persisted the public example page through CD's Playwright integration. The temporary browser watch was removed.
- Force-recreating the entire smoke stack retained the original test watch, both snapshots and both stories, including the edited headline and moved column. The configured CD API key still authenticated after recreation.
- `check_browser_kernel.py` verified private sockets are rejected independently of Chrome flags, the running controller cannot regain `NET_ADMIN`/`NET_RAW`, and a real Chromium process has an unprivileged UID, zero capabilities and no-new-privileges.
- Starting the browser image without either `NET_ADMIN` or `SETPCAP` failed before the controller started, as required; it did not fall back to unrestricted browsing. The explicit `SETPCAP` requirement prevents `setpriv` from silently skipping capability removal.

The first fresh smoke deployment exposed a pre-existing bootstrap writer race that replaced the configured CD API key. The bootstrap store now suppresses its background writer; a fresh-volume smoke run and subsequent service recreation passed.

Browser IPv6 egress is intentionally blocked. The rebinding check simulates a late private DNS result using Chromium's resolver, not a live rebinding DNS server. Browser tests require access to the public example site. Live model credentials and individual OpenAI/Microsoft source captures were not validated by these checks. Existing normal-stack volumes were preserved.

After verification, only the dedicated `newsroom-smoke` containers and volumes were removed. The normal six-service stack remains running and healthy (worker running without an HTTP healthcheck).

# Real Ghost verification — 2026-10-04

**Final status: passed.** A fresh-volume, uninterrupted `sh tests/newsletter/run_smoke.sh` completed with exit code 0 after the Ghost identity and nginx DNS fixes. All **58 distinct backend/publication tests** and every runner acceptance phase passed. Earlier checkpoints below preserve the discovered failures; the final results section supersedes their blockers.

## Isolated runner

From the repository root, with **fresh `newsroom-smoke` volumes**:

```sh
sh tests/newsletter/run_smoke.sh
```

Requires Docker Compose with `!override` support and local Node.js. The runner fixes the project to `newsroom-smoke`; its override fixes loopback ports `19080`/`19500`, disposable database/CD credentials, synthetic model configuration, and separate image tags. It builds the actual backend, worker, ChangeDetection, browser, nginx, Ghost and MySQL stack. It never recreates normal-project services or deletes volumes.

The runner stops only the smoke worker during unit/boundary checks: PostgreSQL advisory locks are database-wide, including the tests' isolated schemas. It then runs ingestion, real Ghost acceptance, outage recovery and service recreation sequentially. A failed assertion stops the runner and leaves evidence intact.

For a deliberate clean rerun, remove **only** the disposable project:

```sh
docker compose -p newsroom-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml down -v
sh tests/newsletter/run_smoke.sh
```

### Fixtures and credentials

- `ghost_fixture.py` extends the existing synthetic provider with explicitly labelled Arabic content. Real ChangeDetection captures this source; the running worker performs generation.
- `smoke.py` checks API/CD authentication, `/admin/` assets, captures, durable generation, provider failure/retry, deduplication, editing/moving and watch deletion.
- `ghost_smoke.py` creates an actual owner with a random password through Ghost's setup API, authenticates through its session API, configures `locale=ar`, disables signup, activates installed Edition, and creates a real Admin integration. No direct MySQL account/integration seeding is used.
- Ghost's integration API returns the complete `id:secret` in the Admin key's `secret` field. The fixture retains that key only in mode-0600 `/home/newsroom/ghost-smoke.json`, on `newsroom-smoke_smoke_state`. Responses containing credentials are never printed. The random owner password is discarded.
- Worker publishing starts disabled. The deterministic phase invokes the actual publisher in a separate process. The automatic phase writes the protected fixture configuration, restarts the Compose worker, and observes its actual startup, synchronization, generation and publication loops. `smoke_worker.py` loads the integration key privately, then executes `newsletter.worker`; no replacement polling loop is used.
- Crash injection replaces only the final PostgreSQL acknowledgement with `os._exit(73)`, after the actual Ghost mutation and validation. Lease recovery advances only the lease expiry; it never clears identities, sent revisions or uncertain-write barriers. Concurrent-edit injection calls the real editorial API immediately before acknowledgement.
- The automatic phase also injects this crash into the actual Compose worker. A consumed one-shot marker prevents repeated crashes. Docker's restart policy restarts the process; the test observes automatic reconciliation without calling the publisher or retry API. Later it queues an edit with the worker stopped and verifies automatic publication after complete service/store recreation.
- Exact remote post-ID sets, unique internal identity/revision tags, generation attempts and an actual model-request counter detect duplicate posts, stale acknowledgement or unexpected regeneration. Automatic outage recovery uses the real backoff timer, not a manual retry or altered retry time. Both creation and editing are exercised while Ghost is stopped. The 255-character headline boundary is accepted by real Ghost; 256 characters are rejected by the editorial API.

The success path checks missing configuration, historical privacy, public Arabic HTML and source/capture attribution, exactly one managed identity, latest editorial revision, stopped-Ghost recovery, unchanged generation attempts, and persistence after PostgreSQL/MySQL/Ghost/CD/backend/worker/nginx recreation. Synthetic-provider success does not establish live-model credentials or SMTP delivery.

## Initial executed results — 2026-10-04

Durable work: `SehaRadar-6ve.4`, parent `SehaRadar-6ve`.

| Check | Result |
| --- | --- |
| Isolated Compose configuration | Passed |
| All isolated images built; nine services started | Passed |
| `node --check frontend/app.js` | Passed |
| Full `test_*.py` discovery against real PostgreSQL | **47 tests passed**, 5.461 seconds on the final full run |
| `check_fetch_guard.py` | Passed: private destinations rejected; DNS pinned at connection boundary |
| `check_browser.py --watch` | Passed: real public HTTPS, JavaScript rendering, private subresource/redirect/late-DNS rejection, actual CD browser snapshot |
| `check_browser_kernel.py` | Passed: private sockets blocked; controller network capabilities dropped; Chromium unprivileged, capability-free, no-new-privileges |
| Existing ingestion `smoke.py` | Passed, including API/CD authentication, admin assets, two actual snapshots, raw persistence, synthetic classification, provider failure/retry, deduplication, editorial move/edit and deleted-watch history |
| Actual Ghost owner/session/integration and Edition/Arabic setup | Passed |
| Historical stories after activation, edits and initialization | Passed: no outbox enrollment |
| Eligible real capture → running-worker generation | Passed |
| Missing Ghost configuration | Passed: eligible work remains pending; status reports unconfigured |
| Public generated Arabic article | Passed in independent inspection: Arabic/RTL HTML and exact stored source title, URL and capture time |
| PostgreSQL/MySQL/Ghost/CD/backend/worker/nginx forced recreation | Passed independent snapshot comparison: post IDs/content, stories, jobs/attempts, activation and uncertain outbox unchanged; historical stories private |
| Actual stopped-Ghost requests | Passed: credential-safe failure, uncertain-write barrier and completed generation retained |
| Two retries after Ghost restart | Passed safe blocking: no additional post IDs and no generation changes |
| Full Ghost acceptance success path | **Blocked**, see below |

Initial test-environment failures were corrected: backend tests now explicitly disable inherited `NEWSROOM_REQUIRE_AUTH` for their anonymous fixture, and the runner serializes tests before ingestion to avoid a competing sync advisory lock. The two obsolete exact-shape assertions now include the actual status/story publication fields. Fail-closed deployed authentication remains covered by the publication tests and real smoke requests.

## Initial backend blocker: UUID/comment protocol (subsequently fixed)

Tracked as **`SehaRadar-6ve.5`**.

The actual Ghost 6.22.0 Admin API accepts creation and publishes the generated article, but:

1. Its returned/stored `uuid` differs from the supplied `integration_id`.
2. Its HTML import strips `<!-- newsroom:UUID:revision -->`, including inside the submitted `kg-card` HTML wrapper. Article body and source/time attribution survive.

Consequently `validate_post()` raises `Ghost identity response is invalid; inspect the managed post`. PostgreSQL retains `mutation_pending=true`, the sent revision, and no acknowledged Ghost ID. Lookup by the submitted UUID cannot locate the accepted article. The injected crash hook is never reached because validation fails first. Subsequent retries safely remain blocked, but cannot reconcile the already-public post.

Mocked protocol tests pass because their responses preserve both UUID and comment. They are not proof of compatibility with the pinned server. Backend changes were outside this task's ownership; no barrier, identity, revision, or failed assertion was cleared to make acceptance pass.

At this initial checkpoint, successful crash reconciliation, same-ID edits, concurrent-edit convergence and recovery to `published` were blocked. The follow-up below verifies them against the corrected internal-tag protocol. Neither run repeats desktop/mobile visual interaction, Markdown export or SMTP checks; prior Edition visual checks are recorded separately in `deployment/GHOST.md`.

## Automatic-worker follow-up — 2026-10-04

Backend fixes now use exact internal identity/revision tags, preserve uncertain outcomes while allowing known-unsent connection failures to retry, and enforce Ghost's 255-character headline limit. The initial disposable volumes were replaced for a fresh run; no prior ambiguous row was repaired or adopted.

| Check | Result |
| --- | --- |
| Full backend discovery | 58 discovered: **56 passed, 2 opt-in real-Ghost tests skipped** before integration setup, 8.269 seconds |
| `test_publication.RealGhostTests` after actual integration setup | **Both passed**, 0.934 seconds; genuine process crash and internal-tag protocol against Ghost 6.22 |
| Ingestion and fetch/browser/kernel boundaries | Passed again |
| Deterministic create/crash/reconciliation and concurrent edit | Passed: one identity, exact latest revision, escaped HTML, Arabic source/time attribution |
| Actual automatic worker startup | Passed: previously pending real capture published by worker loop |
| Actual Compose worker crash after accepted create | Passed: worker process exited, Docker restarted it, expired claim reconciled to the same remote ID without direct publisher calls |
| Automatic 255-character edit | Passed; 256-character API input rejected |
| Generation and publication while Ghost stopped | Passed: new generation completes; new create and existing-post edit record connection failure with no false uncertain-write barrier |
| Worker restart and automatic backoff recovery | Publication recovered with no manual retry, no extra posts and no extra model calls; public proxy hit the separate blocker below |
| Queued edit while worker stopped, then full service/store recreation | Passed after isolated nginx restart: pending edit published automatically to the same ID; archive, activation, posts and generation attempts persisted |

### Deployment blocker discovered during follow-up — `SehaRadar-6ve.7` (subsequently fixed)

After the automatic outage, Ghost restarted healthy at container IP `172.18.0.9`, while nginx still attempted its previous upstream `172.18.0.8:2368`. The worker recovered publication, but the public article returned **502**. The UI `/health` still returned 200 because it checks only the backend.

Restarting only the isolated UI service refreshed nginx's upstream resolution and confirmed the diagnosis. Subsequent automatic recovery, queued-edit recreation and final verification passed. The runner intentionally does not include that workaround or weaken the public-article assertion. At this checkpoint a clean uninterrupted pass remained blocked; request-time Docker DNS resolution subsequently fixed it, as verified below. No deployment or backend files were edited by the test task.

One fixture assertion was corrected during this run: Edition's home HTML does not contain the literal word `edition`; the check now asserts actual Arabic/RTL document attributes and the versioned overlay's `newsroom-pagination` markup.

The isolated stack and volumes remain available. Normal `newsroom-*` services were not recreated, stopped or given smoke overrides. No commits were made.

## Final uninterrupted acceptance — 2026-10-04

Ran these commands with exclusive ownership of the isolated stack:

```sh
docker compose -p newsroom-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml down -v
sh tests/newsletter/run_smoke.sh
```

The runner completed **exit code 0**, without resuming stages, modifying assertions, manually retrying automatic publication, or restarting/reloading nginx to recover from the outage. Its later planned full-stack recreation is the separate persistence test.

| Check | Final result |
| --- | --- |
| Compose validation, image builds, nine-service startup, JavaScript syntax | Passed |
| Initial full test discovery | 58 discovered: **56 passed**, 2 real-Ghost tests deferred until integration setup; 7.622 seconds |
| Opt-in `test_publication.RealGhostTests` after setup | **2 passed**, 1.261 seconds; all **58 distinct tests** now exercised successfully |
| Requests fetch guard | Passed |
| Browser boundary checks with real CD browser watch | Passed |
| Kernel/browser privilege and private-socket checks | Passed |
| Ingestion smoke | Passed: authentication, admin assets, real captures, provider failure/retry, deduplication, editorial edit/move and watch deletion |
| Actual Ghost owner/session/integration, Arabic locale, Edition activation | Passed |
| Missing configuration and historical privacy | Passed: eligible work pending without configuration; archive private through edits, activation and recreation |
| Direct crash-after-accept and concurrent editorial revision | Passed: same post ID, latest revision, no duplicate or premature acknowledgement |
| Actual Compose worker startup and crash-after-accept | Passed: actual process exit, unattended Docker restart, automatic reconciliation to the same post |
| Headline boundaries | Passed: real 255-character title published; API rejects 256 characters |
| Actual Ghost outage with simultaneous generation and editorial edit | Passed: generation completes; create/edit recover automatically through real backoff after worker/Ghost restart |
| Public proxy outage recovery | Passed without nginx restart/reload workaround; recovered Arabic articles accessible through UI proxy |
| Worker-stopped edit followed by PostgreSQL/MySQL/Ghost/CD/backend/worker/nginx recreation | Passed: queued edit automatically published to same ID; activation/archive/history preserved |
| Duplicate/regeneration checks | Passed: exact remote post-ID set, unique internal identity/latest-revision tags, unchanged completed-job attempts and actual model-request counter |
| Final health | `{"status":"ok"}` |

Final database totals: **5 completed generation jobs, 5 stories, 3 published outbox records**. The other two stories remain historical/private. All nine smoke services remain running; all healthchecked smoke services are healthy. The normal six-service stack remains running and was not mutated.

The earlier backend identity/revision blocker (`SehaRadar-6ve.5`) and DNS outage blocker (`SehaRadar-6ve.7`) are demonstrated resolved. Phase-7 verification (`SehaRadar-6ve.4`) is complete. No remaining runner blockers. Live-provider credentials, SMTP delivery and a new desktop/mobile visual review remain outside this synthetic acceptance run.
