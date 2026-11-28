# EpiNews production — Contabo and Fayaalink history

## Monitoring 503 resolved — user-confirmed, 2026-11-13

After the weekly rollout, the user confirmed that the monitoring **503 is fixed**.
The 503 observations below describe deployment-time behavior, not the current
reported status. This documentation update did not independently recheck the
endpoint or monitoring freshness; repair details and verification evidence were
not supplied. No additional whole-system recovery claim is made.

## Weekly surveillance and curated supporting content — deployed on Contabo, 2026-11-13 (`SehaRadar-tqwo`)

User authorized pulling PR #9 and deploying all merged application changes, with
the earlier staging waiver carried forward. Application target is **`bd13538d315a0e2b6f81b0ddefdcfbe9b18a937d`**
(PR #9 merged onto surveillance source `a88812f`). Verification completed at
**2026-11-13T20:21:00Z**.

### Current production target and exact scope

**Production migrated earlier today:** use **`ssh contabo`**, hostname
`vmi3751234`, source `/srv/apps/source/SehaRadar`, working directory
`/srv/docker/epinews`, project `epinews`. Its current deployment is a **single,
migration-flattened `docker-compose.yml`**, not the historical nine overlays.
Public origin responses identify `x-migration-origin: contabo-vmi3751234`.
Fayaalink is the held former origin; its migrated application writers and old
Seha poller must not be restarted. Migration/cutover authority was verified from
the retained `news-cutover-20261113` evidence and the actual running Contabo
containers before proceeding.

All current Contabo configuration outside four service image/build definitions
is preserved: raw environment files, authentication, commands/users/health checks,
named bind-backed database/content volumes, monitoring/editorial-memory binds,
the internal physical network, and UI-only ingress membership. AiNews, Caddy,
cloudflared and native Kanban were not recreated or reconfigured.

Separate surgical candidates retain each actual live base:

| Service | Exact retained base | Deployed image ID (`sha256:`) |
| --- | --- | --- |
| backend | `0f7400bcc27e32c4a4e33daabe9a28f95e9f07318d7b445664c9a249e58deebd` | `859037453884455db8c3c6c42416eee13ca2f6bad1a93196acbde5d6ce23f080` |
| worker | `b4da4f9b7fb55088114b0935b22ec055cdb5f1e7d2b8b58d251f6acdef056a5b` | `39cd6a684a6c31cf0dff0a19f4e35c25e9930a39fba95ebffc4d12f49f3b5624` |
| Ghost | `b5f5de9db06445100869fe97fb0a0bdc7d1dbc241cb0e8c39d0a2f7df8d8214c` | `a17ee3947bbc7671cfd32968233d31945f9a109e9755ce28e06637906bb6e9ba` |
| physical renderer | `ca0b0345132f88ecf49b9e0a7ef3e08e176b1c1812807643f0b6a7015d6ce09b` | `b06bc617b9561ef4c1c0be75c064eaa66654dceee0db9acacccb710bf51b4d99` |

Tags are `epinews-<service>:weekly-bd13538-tqwo`; retained bases use
`:before-tqwo-bd13538`. Current Compose persists all four build recipes under
the backup directory's `payload/`. Verify base tags against `bases.json` before
rebuilding; archived IDs can be loaded and explicitly retagged if required.

- Both application packages change **only** `digest.py`, `physical.py`,
  `weekly_knowledge.py`, new `surveillance.py` and **`weekly-content.json`**.
  Full before/candidate/running package manifests match these exact boundaries.
  Both final images load the validated **28-entry catalog**; missing catalog data
  is an error, not an empty-content fallback. Timeout/manual-handoff guards remain.
- Backend acceptance/editor modules already matched the merged source and were
  retained. Worker-specific HTTP/acceptance/monitoring differences remain intact;
  the entire source package was not blindly copied over its older independent base.
- Renderer replaces only `runtime.py` and `runtime-template.html` with v3 support.
  Ghost replaces only `/opt/epinews-print-v1.js` and `/opt/print-bridge-v1.cjs`.
  All four final image configurations exactly match their respective bases.
- The actual persistent `single-theme.sh` still invokes print and weekly-editor
  installers. Installed middleware, Admin references and served assets were checked.
  Native print asset version is **`2be8e2a2eeaa`**. Persistent origin theme CSS changes
  by exactly the five scoped surveillance-table rules; approved branding is retained.
- Canonical source advanced by verified Git bundle/fast-forward from `da15ec5` to
  `bd13538`, after archiving the exact dirty state and retaining a named Git stash.
  The dirty timeout implementation is incorporated in the target. Contabo's
  migration-specific **`deployment/sehastats.sh`** was restored byte-for-byte and
  remains the sole intentional source modification: native statistics read the
  fixed report file, not Docker/SSH/database credentials. **Do not blindly pop the
  retained stash**, which also contains the old digest source.

### Checks, coordinated backup and persistence

Private backup/recipes/evidence:
**`/srv/backups/epinews-weekly-bd13538-tqwo-20261113/`**.

- Before the hold, a `READ ONLY` transaction plus Ghost GETs confirmed all **four
  issued newsletters /128 saved article snapshots** contain the required
  `id/headline/body/news_date/source_url` evidence. No missing history was discarded.
  The diagnostic did not call `surveillance_inputs` or persist publication markers.
- Final server candidates passed **216 backend tests: 215 passed/one optional
  real-Ghost skip**, **166 applicable worker tests passed**, and **39 renderer
  tests: 38 passed/one optional current-edition fixture skip**. Application checks
  used a disposable isolated PostgreSQL instance; renderer checks were network-none.
  Native print bridge, weekly installer/ordering and actual Ghost installer checks
  passed. Four simulated rollback-refusal cases passed without production writes.
  An initial renderer harness omitted a logo fixture; the complete corrected run
  passed in 366.651s. A 120-second SSH test transport expired while server tests
  continued; completion was checked without submitting duplicate application tests.
- Parent exact merged-image verification separately passed **277 tests: 276 passed/
  one optional real-Ghost skip**, including staff/Telegram acceptance. Parent's full
  renderer repeat passed **39 tests: 38 passed/one optional skip** in 124.725s after
  its first 120-second harness limit. These are scoped checks, not the full app suite.
- Only Contabo's **dedicated** `seha-gateway.service` was stopped, not a shared
  Fayaalink gateway. Its PID and process group were confirmed empty before snapshot.
  It exited 1 on stop; no process survived. Worker/monitor exhausted their
  120-second stop allowance (exit137); backend/Ghost/CD stopped cleanly. No claims,
  outbound receipts, attempts or uncertain-write markers were reset.
- All application writers were quiesced by **20:05:32Z**. PostgreSQL/MySQL/content,
  native profile/voting SQLite and monitoring-spool backups were taken while held.
  PostgreSQL custom dump **1,624,415,116 bytes** passed full decoding; MySQL dump
  **6,018,146 bytes** completed. Ghost-content archive **409,559,315 bytes**,
  native-profile archive **71,362,453 bytes**, spool archive **4,532,155 bytes**,
  source archive **1,462,282,759 bytes** and rollback-image archive **934,813,173 bytes**
  are retained with archive/integrity checks and `SHA256SUMS`. Kanban's separate
  live SQLite snapshot is individually consistent; this is not a whole-server backup.
- With backend, worker and native print/intake consumers held, **renderer v3 deployed
  first**, then backend/Ghost. Before resuming worker/native intake, all **42 public
  PostgreSQL tables**, all **99 MySQL checksums**, and **874 non-log Ghost files**
  were exact except the one intentionally changed branding CSS file. The later
  read checks added no Ghost files and preserved every other original file.
- Both print editions/all **eight versions** remained exact, including **three
  frozen v1/v2 HTML versions**. There were **zero saved print PDF artifacts**;
  positive live PDF preservation/download was therefore not established. Actual
  v1/v2 rendering and fresh v3 continuation/long-note PDFs passed offline.
- Held and post-resume checks each passed **20 origin/apex routes**, exact Admin JS
  and origin branding hashes (including the CSS URL actually referenced by the
  page), native installation checks, renderer health and a **synthetic v3 `/html`**
  app-to-renderer request without database writes. No live edition was prepared,
  preview-frozen, approved, exported, taken over or published.
- Worker/CD/monitor and the dedicated bot resumed at **20:20:24Z**. Final state:
  **10 app services running /eight health checks healthy /zero restarts**;
  native Seha gateway PID **520832**, connected, **six fresh successful announcement
  GETs**; native Kanban retains PID **1138**. **Ten unrelated containers** retain
  exact IDs/images/configuration/start times. Only the four scoped app services were
  recreated; unchanged CD/monitor resumed with their original IDs/configuration.

**Deployment-time monitoring finding:** the direct backend overview returned **503 both
before and after** rollout; public monitoring reads remain authenticated (anonymous
401). No monitoring implementation/index/authentication repair was attempted.
Neither freshness nor whole-system recovery was claimed by this rollout. The
subsequent user-confirmed 503 resolution is recorded above.

### Reader rollout and rollback boundaries

The parent reader deployment independently put source `bd13538` at **100%** on
version **`ee4acb92-6dcb-473d-9bd5-20c9b7e9fded`**; **49 live checks/25 exact assets**
passed. Origin/secret/settings and Kanban exclusions were retained. Current apex
route is **`d14ce8552fd541f8b3e3214b2652ec6d`**. Prior reader version:
`a3ed2d34-0bca-41f4-8ce0-94abf679befe`. Reader rollback is separate from server/data
rollback; inspect current deployments/routes first and preserve both exclusions.
Parent reader evidence: local OpenCode temporary directory `reader-pr9-20261113/`.

Server code-only rollback, **after current-state review**:

```sh
ssh contabo 'python3 -B /srv/backups/epinews-weekly-bd13538-tqwo-20261113/rollout.py rollback'
```

It retains current data, verifies the deployed Compose has not changed, and
**refuses** old code if any manual-handoff marker, prepared surveillance input,
pending/uncertain update, v3 frozen print version, or composition containing the
new surveillance note/format exists. Checks repeat after stopping writers; a race
leaves writers held. Keep compatible images and pursue forward repair/reviewed
recovery—**never clear fields or markers to permit rollback**. No database restore
or actual rollback was executed. Canonical source remains the merged source even
after code-only runtime rollback.

No live provider/extraction-quality test, test Telegram message, staff/browser
end-to-end interaction, new production PDF export or new browser/layout inspection
was performed. Existing published issues were not rewritten. Prior feature visual
evidence remains separate; staging was waived. Historical sections below describe
the former Fayaalink deployment, not current Contabo operating commands.

## Native weekly editing and synchronized ordering — deployed, 2026-11-08 (`SehaRadar-7wox`)

User explicitly approved production rollout after the isolated `in86`/`6iva`
staging acceptance in `OPERATORS.md`. No commit or push was authorized or made.
No live issue was converted, reordered, edited, published or exported as a test.

### Exact runtime scope

Read-only inventory found today's separately deployed timeout images, not the
older AGENTS/source-HEAD checkpoint. Separate surgical images retain each live
base and its configuration:

| Service | Retained live base | Deployed `epinews-<service>:weekly-editor-7wox` image |
| --- | --- | --- |
| backend | `f40019450bdf917a9c02c88a51af5eb9e6bd8c29144183724da39c07c2290ea0` | `0f7400bcc27e32c4a4e33daabe9a28f95e9f07318d7b445664c9a249e58deebd` |
| worker | `4992c8c1afef884a11177607a5716cdb23187071a27efe523e5eff8b30a0047d` | `b4da4f9b7fb55088114b0935b22ec055cdb5f1e7d2b8b58d251f6acdef056a5b` |
| Ghost | `28c11168085570908b27be85544a8b4879d78e2d98a47ab1fb268b5afdb1114b` | `b5f5de9db06445100869fe97fb0a0bdc7d1dbc241cb0e8c39d0a2f7df8d8214c` |

Backend package changes are only `app.py`, new `weekly_editor.py`, `digest.py`
and `physical.py`. Worker changes are only `digest.py` and `physical.py`; its
distinct, older HTTP application and country handling remain intact. Both digest
files were derived from the actual live bytes by adding exactly the two manual-
freeze guards, four lines total. The existing timeout/logging implementation was
neither copied from local dirty work nor reverted. Both deployed digest hashes are
`123da5db6aecff9409bbaa72fd94bad079de128fe5181c28f0d4d24f2cd69ee5`.
No dependency, database schema, provider configuration or delivery policy changed.

Ghost inherits its exact base and adds the weekly bridge, installer, list/confirmation
script, ordering script and CSS, plus the image entrypoint's installer invocation.
**Production bypasses that entrypoint:** its existing persistent
`/srv/docker/epinews/single-theme.sh` now also invokes
`node /opt/install-weekly-editor-v1.cjs`. Live inspection verified this actual startup
path, the inserted native middleware and versioned Admin references. Existing
source mounts, plugins, brand assets, environment, commands, users and health checks
are preserved. A pre-rollout image check caught this server ignoring `COPY --chmod`;
final recipes use explicit `RUN chmod` and restore the original image user.

**All nine existing overlays remain required.** The ninth `efficiency.compose.yml`
persists separate backend/worker/Ghost image recipes under the backup directory
below, while retaining the monitor/browser/renderer definitions. No tenth overlay
or Cloudflare deployment was introduced. Retain the unique `before-weekly-editor-7wox`
base tags and their archived images; verify them against `bases.json` before rebuilding.
Canonical server source, including its pre-existing dirty timeout digest, was
archived and left byte-for-byte unchanged. Production feature payloads are retained
artifacts, not evidence of a source commit or source/runtime equivalence.

### Backup, recreation and read-only evidence

Backup/recipes/evidence: `/srv/backups/epinews-weekly-editor-7wox-20261108/`.
Worker, backend, Ghost, ChangeDetection and monitor were held for a coordinated
PostgreSQL/MySQL/Ghost-content editorial snapshot and monitor-spool copy. Worker
and monitor exhausted their stop allowance and exited 137; no claim, attempt,
receipt or uncertainty marker was manually reset. PostgreSQL/MySQL services and
all unrelated applications remained running. This is not a full-server or native
Telegram SQLite restore point.

The command transport closed during this held backup phase. Fresh inspection
confirmed the remote rollout process had exited, **all original images/configuration
were still installed**, and all five scoped services remained stopped. Backups and
all held fingerprints were revalidated before resuming only the post-backup phase
with `resume_deploy.py`. Server-side redirected/nohup logging prevents a further
transport closure from breaking the deployment's output stream. The hold lasted
longer than the normal recreation; UI health temporarily failed while its upstreams
were stopped. No uncertain mutation was blindly replayed.

- PostgreSQL custom dump: **1,157,657,321 bytes**, full archive decoding and TOC
  validation. MySQL dump: **5,262,448 bytes**, completed normally. Ghost-content
  archive: **355,325,984 bytes**. Separate rollback images: **345,162,058 bytes**;
  source archive: **1,358,845,543 bytes**. Archive structure/integrity checks passed.
- Across backend/Ghost recreation, all **42 public PostgreSQL tables**, all
  **99 MySQL table checksums** and **774 non-log Ghost files** were exact. This
  includes all four digests, two print editions and eight print versions. Backend
  and Ghost became healthy before worker/CD/monitor resumption. CD and monitor
  resumed with the same IDs/configuration; only backend/worker/Ghost were recreated.
- Final-image disposable-PostgreSQL checks: backend **150 run, 149 passed, one
  optional real-smoke-Ghost skip**; worker **102 passed**. Native bridge/installer/
  list and pure/fake-DOM ordering checks passed, as did installation against the
  actual Ghost 6.67.0 filesystem. The earlier real-Ghost/browser/persistence staging
  evidence remains separate; the optional live-Ghost test was not run in production.
- **32 core origin/apex route/asset checks passed**, including anonymous 401 on both
  new Ghost entry/state routes and the backend route, native Admin 403, retired
  workspace 410 and unchanged public navigation. An authenticated nonexistent-ID
  backend GET returned 404. Actual latest-issue eligibility was read in a separate
  process with PostgreSQL `default_transaction_read_only=on`, explicitly checked;
  internal CD and renderer reads both returned 200. No takeover POST was sent.
- Actual week-44 Ghost draft **`6af0552f90eb4400016c46dc`** remained **automatic,
  eligible and convertible**; the digest-table fingerprint was exact across the
  read-only inspection. Its existing per-issue handoff has not been activated.
- **10 app services running / eight health-checked services healthy / zero final
  restart counters**; **48 other containers** retained exact IDs, configuration and
  start times. Shared native gateway **PID 2056712**, executable and process-start
  identity remained exact. No native plugin, gateway, Caddy, tunnel or Cloudflare
  operation was performed.
- Monitoring overview still returns **503 on both origin and apex**, consistent
  with the separately recorded `SehaRadar-qx52` timeout. Monitoring implementation
  is unchanged; freshness and whole-system recovery are **not** claimed.

Admin asset version is **`b34ebccbcae9`**. Installed `/opt`, installed Admin and
origin/apex response hashes all match:

| Asset | SHA-256 |
| --- | --- |
| `epinews-weekly-v1.js` | `2bb2b8f396d7fc7e62bc40f8662990ac76f844e22182c2e8408cd127f5fc6a2b` |
| `epinews-weekly-v1.css` | `8418eb8f68ca69843d02be77274b9a76890d6f293b5d84db3e00f4c3aa77fe40` |
| `weekly-article-order-v1.js` | `e0e2416f89b04001d4ae3d867cb1615cf60ac9ee661e49cca98ba1841ae681e5` |

### Data-retaining rollback and limits

After inspecting current state, the scoped code rollback is:
`sudo python3 /srv/backups/epinews-weekly-editor-7wox-20261108/rollout.py rollback`.
It restores only the three prior service definitions and prior persistent startup
script, preserves unrelated later overlay sections and retains all current data.
Changed service definitions/startup scripts cause refusal pending manual review.

**Never restore old automatic writers after manual takeover.** This rollback
refuses if *any* `selection_inputs.weekly_editor` marker exists, checks again after
stopping writers, and leaves them held if a handoff raced the first check. It then
requires a reviewed rollback retaining both freeze guards or explicit operator
recovery; do not clear the marker. Both refusal paths were exercised with simulated
DB/Compose calls, without real writes. Actual code rollback and database restore
were not executed.

Evidence includes `deploy.resumed.log`, `verification.json`, `routes.after.json`,
`assets.after.json`, held table/content fingerprints, source state/diff/archive,
private container/Compose snapshots and `SHA256SUMS`. Save and close native Ghost
edits before reloading Admin to pick up the content-versioned controls. Full-suite,
production browser/staff-session interaction, conversion, publication, print export,
Telegram and provider tests were not run; existing staging limits remain applicable.

## Weekly model timeout — deployed/recovered, 2026-11-08 (`SehaRadar-jyt8`)

User authorized deployment after the `qdg3` staging checks below. Independent live
backend `221451d7298d…` (managed-draft acceptance) and worker `8fd277036041…`
(country handling) both had exact pre-fix digest `95c308319773…`. Separate surgical
images change only `/app/newsletter/digest.py`; inherited image configuration and
all other package files are exact. Backend `f40019450bdf…` and worker `4992c8c1afef…`
each passed 21 offline checks and all 76 focused checks with disposable PostgreSQL.
An initial COPY-mode permission problem was caught before rollout; final recipes
explicitly set file mode 0644 and restore the original image user.

Backup, retained separate base-image archive, persistent recipes and data-retaining
rollback: `/srv/backups/epinews-weekly-timeout-jyt8-20261108/`. Rollback changes only
backend/worker definitions, preserves later unrelated overlay changes, and retains
current databases, Ghost content, selections, print versions and receipts. It must
not be used as an editorial data restore. All nine deployed overlays remain required.

The first rollout command exceeded its 120-second SSH command budget while waiting
for worker shutdown. Fresh inspection confirmed the remote process had exited,
backend stopped cleanly, worker exited 137 after its stop allowance, and no new
snapshot/dump/configuration evidence existed yet. The still-old-image, pre-mutation
rollout resumed only after this state check, without a command timeout. No job claim,
attempt, uncertainty marker or queue entry was manually reset.

Only backend/worker were recreated. All nine overlays remain required; the ninth
persists the separate `:weekly-timeout-jyt8` images and recipes. Environment values,
commands, users, health checks and mounts are unchanged. Initial verification was
over-strict about environment/mount list ordering; fresh comparison confirmed
semantic equality and read-only finalization recorded **51 other running containers**
with exact IDs/configuration/start times. No service recreation was replayed for
that verification correction. Ten app services run, eight health-checked services
are healthy, and all ten report zero restarts.

Before worker resumption, all rows in `newsletter_digests` (4),
`newsletter_print_editions` (2) and `newsletter_print_versions` (8) had exact
fingerprints across backend recreation. The PostgreSQL custom dump is
1,140,222,327 bytes, with TOC validation and full archive decoding; separate rollback
images total 123,205,411 compressed bytes. `SHA256SUMS` records 17 backup/payload
checksums. This is an independent online PostgreSQL snapshot, **not a coherent
PostgreSQL/MySQL/Ghost-content editorial restore point**. No database restore was run.

**20 core origin/apex route checks and four internal CD/renderer reads passed**;
both running services have digest SHA-256 `48e81e511153daea82fbfb474f664e9de0718d3ad1eb958aa0bef54695f3b3bd`.
Anonymous Ghost Admin denial is 403, not the initial harness's assumed 401.
Monitoring overview returns 503 on origin/apex: direct diagnosis found a 5-second
`QueryCanceled` (`57014`) in `_coverage`'s latest-gap query (`monitoring.py:211`).
The unchanged retained backend reproduces the same failure against the current DB;
the actual onset and any cold-cache/backup contribution are unisolated. This is
tracked separately as `SehaRadar-qx52`; no monitoring query/index/timeout was changed.
Do not claim whole-system health.

The first scoped recovery of existing digest 206 kept its frozen 32-article selection
but received model output rejected by existing newsletter validation, before any
Ghost draft creation (gateway HTTP 200, 85 seconds). One additional controlled
diagnostic attempt received HTTP 200 after **115.0 seconds**, one completed choice
and 4,104 content characters, passed the unchanged validator and created exactly
one Ghost **draft** `6af0552f90eb4400016c46dc`. Saved attempts progressed 14 → 15 → 16;
no automatic retry behavior, validation rule, attempt count or selection was reset.
The diagnostic wrapper was process-local, not installed application code, and logged
only response shape/timing plus sanitized validation locations/types, never raw
model output, prompt or credentials.

At **13:55:43 Riyadh**, week 44/digest 206 is delivered to Ghost as a draft with all
32 articles. Its original selection hash remains
`bbbefd11749c092f98a5a8666975c286c27ac6447695d360be5bc29f6c39b987`;
integration identity, all three prior issue rows and both print tables are unchanged.
Final reads confirmed one matching Ghost identity, draft status and anonymous 404
on both origin/apex article URLs. All 51 unaffected container identities/configuration/
start times remained exact after recovery. `recovery.final.json`,
`recovery.diagnostic.log`, `deployed.json`, `routes.after.json` and
`services.after.json` retain the evidence under the private backup directory.

Data-retaining rollback, after checking current state:
`sudo python3 /srv/backups/epinews-weekly-timeout-jyt8-20261108/rollback.py`.
It restores only the prior backend/worker code and recipes, retaining the recovered
draft and current data. The full suite and browser layout were not rerun; the
previous staging publication/date failures remain separate. No commit, push,
publication, print preparation/export, Telegram test or Cloudflare change was made.

## Weekly model timeout — source/staging, not deployed, 2026-11-08 (`SehaRadar-qdg3`)

Read-only production inspection found week 44/digest 206 with 32 frozen selected
articles and 12 generation failures before any Ghost draft creation. Ten failures
matched gateway HTTP 499 responses after roughly 89 seconds, consistent with the
worker's 90-second read timeout. Two matched gateway HTTP 200 responses but still
failed client-side; their underlying transport errors were not retained.

`digest.generate_digest` now uses a 300-second read-inactivity timeout and 30-second
connect/write/pool timeouts. It logs exception category, HTTP status when available
and elapsed milliseconds, and retains category/status in the saved error. No raw
exception, endpoint, credential, prompt or response body is added to diagnostics.
Article-generation settings, frozen selection, attempt accounting and Ghost
identity/reconciliation behavior are unchanged; no provider retry was added.

The built backend image passed 76 focused digest/editorial/preference checks with
disposable PostgreSQL. The timeout regression also fails against the unchanged
baseline image. A real HTTP 503 was retained, then a 95.1-second synthetic provider
response completed using the same frozen selection and created exactly one real
Ghost draft; replay did not regenerate or duplicate it. After recreating PostgreSQL,
MySQL and Ghost, read-only verification confirmed exact fingerprints for all rows
in the harness schema, unchanged issue content and the same unique draft identity.
The new harness is `tests/newsletter/check_weekly_timeout_real.py` (`run`/`verify`).
Retained evidence uses fresh `epinews-smoke-qdg3-20261108_*` volumes; its dedicated
Compose recipe is in the local approved temporary directory as `qdg3.compose.yml`.
Built backend config digest: `e562ff0564edca97617fe577f5412e551f23a2aee9147360b26cb516382cbe5f`.

An additional 93-test publication run had three failure assertions across two
existing date/freshness methods and two skips. Both failing methods reproduced
the same three assertions on the unchanged `epinews-smoke-backend:afpj` image;
they were not changed as part of this fix. The full suite, browser checks and live
provider recovery were not run. Staging services were stopped with volumes retained;
the normal Mac stack and existing smoke worker remain stopped/Created. No production
write, live-model call, commit, push or rollout has been performed for this fix.

## Managed-draft acceptance — rollout in progress, 2026-11-07 (`SehaRadar-xmfz`)

User authorized commit, push and deployment of source **`da15ec5`**, following the
isolated staging verification recorded in `OPERATORS.md` (`SehaRadar-afpj`).
The modern staff and Telegram acceptance entrypoints now own connection/session
lock lifetime, atomic feedback/intent and post-commit mutation/reconciliation.
Existing editorial behavior and the separate legacy explicit-publish path remain.

Read-only preflight found the live backend's three affected modules byte-identical
to their pre-refactor source. The worker and monitor entrypoints do not transitively
import those modules; their distinct images remain outside this code rollout.
The planned exact-base backend update changes only `app.py`, `draft_actions.py`
and `telegram_feedback.py`, with its persistent recipe in the ninth
`efficiency.compose.yml` overlay. All nine active Compose files remain required.

Deployment completion, final image, backup/rollback and live evidence are pending.

## Expert assessment prominence — deployed 2026-11-02 (SehaRadar-f2m4)

User authorized direct live styling and skipped staging. Public-reader CSS now
gives expert statements the existing surface background, sweep outline, radar-cyan
right-hand accent and heading, with 20px padding. Exact supplied Arabic assessment
and its label «تقييم خبراء رادار صحة:» remain unchanged on the Shamonda article.
This uses the shared statement selector; other reader expert statements inherit it.
User approved this appearance as the default for all future expert opinions.

- Reader version **`a3ed2d34-0bca-41f4-8ce0-94abf679befe`** deployed at 100%,
  replacing `dfb47db8-404b-43ef-a91f-3625c8f540b2`. Uploaded the production build
  with `--keep-vars`, then deployed that version without deploying triggers.
  Independent API reads confirm all three route IDs/assignments, bindings including
  the Content API secret, compatibility and observability settings retained.
- Native Bun typecheck, **55 tests / 1,627 assertions**, production build and
  Wrangler dry-run passed. Existing sourcemap/secret-inheritance warnings remained;
  the live secret binding was verified. Docker daemon was unavailable; no Docker
  staging or normal Mac stack was started.
- Live article screenshots inspected at **1440×1100 and 390×1000**: colored card
  below headline/before image, full exact text, one statement and no horizontal
  overflow. Health/news/weekly/archive/Ghost returned 200; both Kanban checks 302.
- Only `public-web/app/reader.css` changed for presentation. No Ghost content,
  origin services, databases or production containers were modified by this rollout.
  Source changes are uncommitted. Rollback after checking current deployments:
  `bunx --no-install wrangler rollback dfb47db8-404b-43ef-a91f-3625c8f540b2 --name seharadar-reader --message "Rollback expert assessment prominence"`
  from `public-web/`; retains current content and connected data.

## Weekly PDF link placement — deployed 2026-11-01 (SehaRadar-085s)

User authorized production rollout. Prior isolated
staging covered both reader views, synthetic available/missing PDFs and Chrome
desktop/mobile. This session's Bun typecheck, 55 tests (1,627 assertions), production
build and Wrangler dry run passed; the build emitted sourcemap warnings.

- `seharadar-reader` version `dfb47db8-404b-43ef-a91f-3625c8f540b2` serves 100%;
  prior version `f40a2d4e-db82-4a8b-ab7f-3bb0f9633ad4`. Version upload and deployment
  did not deploy triggers. Reader route `37e3e861dca04d7f8cc64608a64931c7` and the
  unassigned `/kanban` and `/kanban/*` exclusions retained their IDs and assignments.
  Origin variable, local-origin flag and Content API secret binding remained present.
- Live GET: health, news, weekly latest, archive and individual weeks 43 and 42
  returned 200; both Kanban paths returned their login redirects. Latest and individual
  week 43 omitted the PDF link; the previously recorded week 43 Ghost ID
  `6ae66a6788a6a700017f908c` returned 404/no-store for both availability and PDF.
  A synthetic nonexistent ID likewise returned 404/no-store. No available live PDF
  was established, so positive placement/download in production remains unverified.
- Roll back only if needed with `bunx wrangler rollback f40a2d4e-db82-4a8b-ab7f-3bb0f9633ad4 --name seharadar-reader --message "Rollback weekly PDF link placement"` from `public-web/`;
  inspect current deployments and routes first. Rollback changes Worker traffic, not
  connected data.
- Origin Ghost image `28c11168085570908b27be85544a8b4879d78e2d98a47ab1fb268b5afdb1114b`
  replaces only the download script over retained image `28ee4b82a823…`; persistent
  theme index/post references and the content-hashed asset were updated to survive
  startup's theme copy. Installed and served script SHA-256 is
  `f0cf0fc2634c0067ef5d35e3a8df121801e769fe4f04ac6581360e01979ab342`.
  Local origin proxy health, news, weekly and asset checks returned 200; ten services
  were running and eight health checks healthy. Of 52 running containers, only Ghost's
  ID changed; the worker retained its ID, image and start time. Monitoring freshness
  was not reassessed; positive live PDF placement remains unverified.
- Scoped origin backup and recipe: `/srv/backups/epinews-weekly-link-placement-20261101/`;
  retained prior image `epinews-ghost:before-weekly-link-placement-20261101`.
  For rollback, first compare current overlay and theme templates with saved copies,
  then restore `print.compose.yml.before`, `production-index.hbs.before` and
  `production-post.hbs.before` to their original locations and recreate only Ghost
  with all nine overlays, `--no-deps --no-build`, using the retained image. The added
  hashed asset may remain unreferenced. No editorial mutation or commit was made.

## Print citation deduplication and supporting placeholders — deployed 2026-11-01 (SehaRadar-s01t)

User explicitly authorized commit, push and production deployment after the `vglf`
and `aplb` source checks; staging waiver carried forward. Source **`a302f4c`** also
commits the already-deployed `3pm4` digest change and its regression/deployment record.

- New print compositions omit an image caption only when its complete
  `المصدر: …` text repeats that block's bottom article citation, comparing with the
  saved editorial dictionaries and whitespace normalization. Reports, briefs and
  study share the path; distinct image captions/photographer credits remain. The
  composition passed to the renderer is a deep copy; stored editorial copy is intact.
- Empty medical/seasonal/history print sections show
  **`[يُضاف المحتوى ومصدره لاحقًا]`**. Supplied supporting content and sources remain;
  number/study receive no fabricated filler. Automatic supporting-content acquisition
  remains disabled. Existing frozen HTML/PDFs retain their exact saved content.
- Exact-base surgical backend
  `64450b9a6e892188a3437562c66e4e9a373d806b78472c2959dd25688ba35617`
  and worker `93bf1cd36365e8aaee330ffd0200ad685bfc445ae38a5befd3c27218fd46e246`
  replace only `physical.py` over their separate `9d6a276d…` / `566156dc…` bases.
  Renderer `ca0b0345132f88ecf49b9e0a7ef3e08e176b1c1812807643f0b6a7015d6ce09b`
  replaces only `runtime.py` over exact live `c3e9a5e…`. Output tags are
  `epinews-{backend,worker,physical-renderer}:print-citations-s01t`.
  **Use all nine overlays:** the ninth `efficiency.compose.yml` persists these three
  recipes while preserving monitor/browser definitions. Merged runtime configuration
  differs only in these image/build definitions; inherited commands, environment,
  users, working directories and mounts are preserved.
- Final backend: **126 passed**, including disposable-PostgreSQL print lifecycle,
  immutable previews/artifacts, failure/retry, citation and weekly regressions. Worker:
  **91 applicable checks passed**. Its unchanged older `app.py` never registered print
  HTTP routers; the initial combined suite's 35 API 404s were traced to that existing
  worker-only difference, not changed. Backend covers those HTTP/SQL lifecycle paths;
  worker checks cover installed digest/print composition/preparation/transport code.
  Final renderer: **33 tests, 32 passed /1 optional current-edition fixture skip**,
  including actual PDF, frozen retry, overflow, images, fonts, HTTP and timeout checks.
  All checks used disposable synthetic data; no retained staging stack was started.
- Before rollout, known dirty production source files matched exact `9d81cbe` or
  `a302f4c` contents. A private source archive/patch and retained Git stash preserve
  that prior state; canonical source fast-forwarded cleanly from `8ea6625` to
  `a302f4c`. No unrelated source edits were discarded. Backend/worker held for the
  short renderer → backend → worker recreation; **all three PostgreSQL digest/print
  tables and Ghost posts checksums were exact before worker resumed**, and the first
  post-resume comparison remained exact. Forty-nine other running containers retain
  IDs/images/configuration/start times. Ten app services running, eight healthy where
  checked, zero affected restarts. No schema migration, print approval or export.
- **25 live checks passed:** 22 origin/apex routes (including anonymous digital-draft
  and print-download 404s, retired workspace 410), authenticated native print-state
  200, unauthenticated 401 and internal renderer health 200. Digital week 43 remains
  a Ghost **draft**, ID `6ae66a6788a6a700017f908c`, with 27 articles.
- Current week-43 print **version 1 is unapproved and unfrozen**, export idle. A direct
  diagnostic using its saved composition and the deployed renderer produced a real
  **two-page, fitting PDF with zero layout errors**, removed all **five** duplicate
  image-source captions and displayed all **three** placeholders. Both page PNGs were
  visually inspected. The diagnostic did not call the versioned preview/save/approve/
  export endpoints or change its stored rows. Editors can click **Preview both sides**
  again to see the changes; unlike an already-frozen version, this version needs no
  editorial edit/new version merely to pick up the new renderer. Earlier frozen print
  versions remain unchanged. Monitoring freshness/coverage was not reassessed.
- A later observation found the normal hourly digital refresh at **02:23:42 Riyadh**
  had advanced digest 192 from 27 to **31 articles**, still a Ghost draft. Both print
  tables and current-version/export state remained fingerprint-exact. Consequently,
  the later whole-digest/Ghost-post checksums differ from the held-rollout snapshots;
  the earlier exact comparisons above describe recreation and immediate resumption,
  not a claim that active editorial data stays static indefinitely. No manual digest
  preparation, saved print edit, preview freeze, approval or export was performed.
- Private snapshots, exact retained bases, build/test logs, diagnostic PDF/HTML/JSON/
  PNGs, recipes, source stash reference and SHA-256 manifest:
  **`/srv/backups/epinews-print-citations-s01t-20261101/`**. Online PostgreSQL custom dump
  passed TOC validation; online MySQL dump and source archive also retained. These
  independent snapshots are **not a coherent cross-database editorial restore point**.
  Data-retaining rollback: `sudo python3 <backup>/deploy.py rollback`; verifies the
  ninth overlay has not changed, builds FROM-only recipes from the exact retained
  per-service bases, then recreates only renderer/backend/worker with all nine overlays.
  It retains current data, editorial versions, previews and artifacts. Review later
  overlay changes before running; do not use the older `3pm4` whole-overlay rollback
  blindly after this newer renderer override.

## Automatic weekly supporting content disabled — deployed 2026-11-01 (SehaRadar-3pm4)

User authorized implementation/deployment and explicitly skipped staging. No commit
or push requested. Automatic medical/seasonal/history source discovery, capture and
generation no longer run for new digital issues or saved preparation retries.
Previously saved evidence and already-rendered/editor-edited issues are retained;
manual supporting-section placeholders remain. A future curated list is not implemented.

- Only `digest.py` changes over each independent live base. Final backend
  `9d6a276d9cd276d1ef4cad7bd06c733baea3c905fd456bb05d825c5a45d05fa2`, worker
  `566156dc1f229f0dd12d32e442213991ce943783b3cb3478a58ba76ca8ff9e4e`, tagged
  `epinews-{backend,worker}:weekly-no-support-3pm4`. Exact package manifests confirm
  only that module differs from `3340b7ba…` / `bc93a3cf…`. **Use all nine overlays**;
  the existing ninth `efficiency.compose.yml` persists these images/recipes while
  preserving monitor catch-up, browser image and browser concurrency definitions.
- Source-focused Docker/PostgreSQL checks: **67 passed**. Both final production
  images independently passed the same **67 checks each**, including saved incomplete
  and complete knowledge, no acquisition, preserved prepared HTML, frozen selection,
  failure/reconciliation, published-issue freeze and schedule behavior. Fixtures used
  disposable PostgreSQL, never production data. An initial final-image test mount was
  unreadable to the inherited unprivileged user; test-directory permissions corrected.
- Week 43 (25–31 October), digest **192**, initially failed twice acquiring supporting
  sources. After disabling that step, two normal preparations exposed the existing
  model/prompt mismatch: outbreak figures exceeded the validated 40-character bound.
  Prompt now explicitly states the existing figure/disease/place limits, with omission
  if qualifications cannot fit; validation remains unchanged. Next normal preparation
  succeeded at **2026-11-01 01:23:36 Riyadh** (22:23:36Z October 31).
- Ghost **`6ae66a6788a6a700017f908c`** is confirmed **draft**, containing all **27** saved
  articles; acquisition calls zero, frozen inputs byte-equivalent as JSON, no publication
  timestamp. Earlier digest rows are exact. Backend/worker running with zero restarts,
  eight health-checked app services healthy, **50 other running containers** retain
  IDs/images/configuration/start times. Environment/command/user/mounts preserved.
  **18 origin/apex checks** passed, including anonymous draft 404 and retired workspace
  410. Monitoring freshness/coverage was not reassessed; no whole-system recovery claim.
- Private backup, exact bases, build/test logs, fingerprints, deployment script and
  SHA-256 manifest: `/srv/backups/epinews-weekly-no-support-3pm4-20261101/`.
  PostgreSQL custom dump passed TOC validation; online MySQL dump/Ghost content archive
  also retained. Writers continued during these independent snapshots: **not a coherent
  cross-database editorial restore point**. No schema/data migration or manual job reset.
  Data-retaining code rollback: `sudo python3 <backup>/deploy.py rollback`; checks the
  ninth overlay is still this deployment, restores its saved definitions and separate
  bases, recreates only backend/worker and retains current data/new Ghost draft. Review
  against later deployments before use. Normal Mac/smoke stacks remain stopped; only
  disposable focused-check containers were started and removed.

## Monitoring catch-up repair — deployed/recovered 2026-10-31 (SehaRadar-oq37)

User authorized pending-job inventory, targeted repair, monitoring catch-up and VPS
sizing, and explicitly skipped staging. No commit, push or host migration requested.
Only monitor was stopped/recreated; editorial services and the native bot continued.

- Monitor `96117a20a89e95b37e6b3289c57470a8f39c80a37d6983cabdd17ec0f3ecbd8b`
  (`epinews-monitor:catchup-oq37`) inherits exact live `da81c294…`, replacing only
  `monitor.py`. Backend, worker, browser and other images/configuration stay as in
  the efficiency record below. **Continue using all nine overlays.** The existing
  ninth `efficiency.compose.yml` now points only its monitor image/build definition
  at `/srv/backups/epinews-monitor-catchup-oq37-20261031/`.
- About **2.03 million operational events** remained beyond the cursor; 3,448 new
  arrivals in ten minutes competed with the fixed 100-row/five-second collection
  and completion passes. Scheduler now starts bounded canonical/replay passes
  faster while reported lag exceeds 65 seconds. Fair mutual exclusion includes
  timed-out but still-live transports, removing the monitor-local reader/replay
  SHARE-lock race. Normal five-second cadence resumes automatically. Batch limits,
  SQL budgets, cursor admission, durable completion and send semantics are retained.
- Four new deterministic regressions failed before the repair and passed afterward.
  Offline monitor suite: **111 passed /13 optional SQL skips**, including the
  72,000-event actual-cap test. Final surgical image: **56 focused checks passed**,
  including disposable-PostgreSQL replay/completion, legacy evidence, index/lock
  boundaries and scheduler tests. Full application suite/Compose staging not run.
- With monitor stopped, its SQLite snapshot passed integrity checking; full
  PostgreSQL custom dump passed TOC validation. Private SHA-256 manifest covers
  the 23.5-MB spool, 400.5-MB database dump and 62-MB retained base-image archive.
  Producers continued writing PostgreSQL; this is a monitor/spool recovery point,
  not a coordinated PostgreSQL/MySQL/Ghost editorial restore point.
- **51 other running containers** retained IDs/images/configurations/start times.
  Ten application services running, eight healthy where checked, monitor restart
  count zero; **22 origin/apex routes** passed. Shared gateway PID **1401616** and
  connected idirs/seha-bot profiles preserved. All **183 sent-alert payloads** and
  **34 missing-body identities/digests** matched exactly after deployment.
- Read-only job inventory recorded **40 pending jobs: 23 declined assessments,
  17 terminal uncertainty holds**, all with saved captures, no generation attempts
  and no generated story. Counts change with normal processing. No article retry,
  reassessment, approval, retirement or deletion was forced. These are not failed
  Ghost deliveries. Private identity-level inventory is `job-gap-inventory.json`.
- The 34 legacy bodies remain absent from PostgreSQL and nine retained producer-log
  files (8,226,266 bytes scanned). Their existing historical gap is explicit;
  identities/hashes remain protected. No invented completion or evidence deletion.
- **Historical collection caught up.** From `18:23:04Z` to `21:41:47Z`, reported
  lag decreased **490,852.97 seconds →zero**. Ten final normal-cadence observations
  (`21:41:31–21:44:07Z`) reported 8.93 seconds, then nine zero-lag samples, all
  collection errors empty. API at `21:46Z` reported **fresh/zero lag** and normal
  five-second collection cadence was confirmed. This replaces the intermediate
  `20:04:29Z` still-catching-up checkpoint. Ordinary short-lived input work and
  protected missing-body records remain distinct from historical collection lag.
- **Coverage remains partial:** API still reports `watch_freshness_unavailable`
  and missing coverage for monitoring API/native bot/Telegram/worker; follow-up
  `SehaRadar-ukqk` tracks current watch evidence. Existing `SehaRadar-u9vm` concerns
  synchronization failures despite historically fresh watch verification, a distinct
  diagnosis. The 34 historic evidence
  gaps remain preserved. Fresh collection does not establish whole-system health.
  Native polling separately passed **31 successful announcement GETs /90 seconds**
  (actual backend access-log protocol HTTP/1.0). See `observation.json`,
  `normal-fresh-verification.json` and `native-polls.json`. The initial poll-count
  harness incorrectly required HTTP/1.1; corrected without runtime changes.

### VPS sizing evidence

Offline fixture-only jobs on exact retained production renderer/browser images,
each limited to **one CPU/1 GiB** and no network, overlapped six headless captures
with three actual two-page diagnostic PDFs (~10.3 MB each). Both exited zero,
without OOM. Measured cgroup peaks: renderer **873.91 MiB**, browser **334.91 MiB**;
maximum sampled simultaneous combined allocation **1,067.96 MiB**. PDFs took
**8.53–9.22 seconds** on the one-CPU renderer. Fixtures exercised saved photos and
layout, not live acquisition, providers or a production editorial export.
The two temporary benchmark containers were removed afterward.

Catch-up Docker memory reached about **3 GiB** across EpiNews containers, including
PostgreSQL's substantial reclaimable file cache: a 2.196-GiB Docker working metric
included ~2.12 GB active file cache; shared buffers remained 128 MB. Do not treat
that metric as irreducible application RAM. Conversely, do not omit native runtime:
the shared gateway measured **~842 MiB PSS**, serving multiple profiles, so its
Seha-only cost is not isolated. Billocr measured 579 MiB host used, 1,388 MiB
available, 137 MiB swap used; Sultan ~73 MiB and healthy, testing stopped.

**Recommend 8 GB RAM, preferably four vCPUs, and 80 GB disk for EpiNews plus Sultan.**
Two vCPUs/4 GB remains conditional: normal application usage plus overlapping
capture/PDF, native runtime, Sultan/OS and database-cache needs leaves limited
headroom. This overlap check did not constrain the entire application/native/OS
stack to a shared 2-vCPU/4-GB budget. Monthly 400-GB transfer acceptance is unmeasured.
No migration or production resource-limit change was performed. Evidence:
`sizing-overlap.json`; preserve the private backup directory and retained base tag.
Normal post-catch-up container working metrics totaled about 2.35 GiB, including
PostgreSQL 1.463 GiB with file cache; these remain host/workload-dependent figures.

Monitor-only rollback (keeps all current PostgreSQL/spool/send receipts):

```sh
ssh fayaalink 'sudo -n python3 -B /srv/backups/epinews-monitor-catchup-oq37-20261031/monitor-catchup-deploy.py rollback'
```

Restores the previous ninth-overlay definition and prior monitor source/test files;
the previous efficiency image/recipe remains retained. No old database/spool restore.
The final snapshot helper used the already-tested curl path after a default Python
urllib request received HTTP 403; no edge/application routing policy was changed.

## Small-host efficiency — deployed 2026-10-31 (SehaRadar-pt2x)

User explicitly authorized production deployment after `SehaRadar-41wr` source
checks and waived Compose staging. No commit, push or host migration was requested.
The server checkout retains HEAD `8ea6625` with the intentional source changes.

### Runtime and persistent configuration

| Service | Deployed image ID | Exact retained prior image ID |
| --- | --- | --- |
| Backend | `3340b7ba814f87ce06ab88e0421e31747017806ea5cf5ef454783f9293d0aed4` | `b5ac69c5b803161953230a065ebd76694afa1617ec62d4ca8cfb18ce901d1b64` |
| Worker | `bc93a3cf4bf72b59e388378b024d98dca3f808982855b569bab8d7caa4a69dac` | `8280cc06685c50fc1ab6b1d1c5bf3748ed1165b7938db51239fd11855be7e720` |
| Monitor | `da81c294e463f50ebde18b03a75926ae862e76feaeacbfcda11cbe913c0768e8` | `bc10e20ceba61f64d059b9058e0e5b1e03408574930c3c13f0c70fd02d82fe90` |

Tags are `epinews-{backend,worker,monitor}:efficiency-pt2x`. Each image inherits its
own exact live base. Backend/worker change only `monitoring_events.py`; monitor
changes only that file and `monitor.py`. Whole-package comparisons preserve all
other runtime files and existing backend/worker differences. Module hashes:
`monitoring_events.py=04ab56191b35fdcfc462c7bd4a0aa0cda1ce1cd6e3ed9719e10cc48f9a135cb8`,
`monitor.py=1d41d8c5c2d1a27a8740cf50e2dd0cd0db77dde92d3ff8ceaf40761120ee67be`.

**Use all nine Compose files**, adding `/srv/docker/epinews/efficiency.compose.yml`
after the eight files listed in the expert-statement record below. Keep explicit
project `epinews`, deployed `.env`, processing/monitoring profiles, and working
directory `/srv/docker/epinews`. The ninth overlay persists the three surgical
image/build definitions and browser concurrency **1**. Browser is pinned to
`epinews-browser:before-efficiency-pt2x`, exact original image
`a465a3fde1f670571a3b60bcd236c72605caf6670ea884daa36b653d74da873d`, with its own
FROM-only retained-base recipe. Other environment values, commands, mounts,
resource/restart settings and networks match their original runtime values.

### Index, backup and verification

- Built `newsletter_monitoring_events_ingested(ingested_at,event_id)` concurrently
  before application initialization; valid/ready confirmed on **2,469,254 rows**.
  Live newest-event query: index-only backward scan, **0.090 ms**, versus the
  earlier **493.063 ms** parallel full scan. Forward cursor query: index scan,
  **0.364 ms**. These are individual query measurements, not whole-system speedups.
- Private coherent backup/recipes/evidence:
  `/srv/backups/epinews-efficiency-pt2x-20261031/`. Parked only seha-bot and held
  worker/monitor/backend/Ghost/CD for PostgreSQL custom dump, MySQL dump, Ghost
  content, native SQLite/profile, original source/configuration and image archives.
  PostgreSQL TOC, SQLite integrity, streaming tar reads and SHA-256 manifests passed.
- **All 42 PostgreSQL table fingerprints matched** after index build and backend
  initialization while other writers remained held. All **99 MySQL checksums** and
  **621 non-log Ghost-content hashes** matched. Current data/spool/receipts were
  retained throughout the rollout.
- Final surgical images: **23 backend +23 worker +142 monitor checks**,
  **175 passed /13 optional skips**; no production network/data or external sends
  in those checks. Source acceptance additionally covered the real-clock source
  freshness/failure checks. The 72k stress case and full application suite were not run.
- **22 origin/apex read-only routes** passed before and after. Both live backend
  and worker passed authenticated CD watch-list reads and renderer health reads.
  Ten services running, eight healthy where checked, zero final restart counts.
  **48 unaffected container IDs/images/configurations** preserved; Ghost/CD resumed
  on their original IDs. Shared gateway PID **1401616**, served profiles and idirs
  connected state preserved. All five installed plugin file hashes matched;
  **31 successful announcement GETs /90 seconds** confirmed resumed native polling.
- Five normal samples from `12:54:56–12:56:06Z` showed about **1.02 GiB** container
  RAM at that lighter workload. Browser/worker/CD had recently restarted, so this
  is not a demonstrated steady-state or peak RAM saving and does not establish
  full-stack acceptance on a 2-vCPU/4-GB VPS.

Verification found an existing browser tag drift: the initial recreation selected
`b139e4dc…` behind `epinews-browser:fayaalink`; the exact original `a465a3fd…` was
restored and persistently pinned before final acceptance. A correction stop reached
the worker's 90-second stop budget (exit137); its current container resumed with
zero restart count, without resetting claims or delivery markers. The interrupted
SSH check was resumed from the recorded phase. Environment/bind ordering and an
over-specific poll-log regex were corrected in the verification harness; runtime
values were unchanged. No plugin reload/shared gateway restart was needed.

**Monitoring remains degraded.** The final observation was `stale` with
**560,895.537579 seconds reported lag**. Four of five sampled canonical collections
succeeded; one reported `collection_unavailable`. Recent successful collections
and a faster query do not establish recovery of the older spool/backlog faults
tracked in `SehaRadar-oq37`. No live test article/message/provider/PDF operation or
Cloudflare deployment occurred; Sultan and the Mac application stacks were untouched.

### Scoped rollback

```sh
ssh fayaalink 'sudo -n python3 -B /srv/backups/epinews-efficiency-pt2x-20261031/deploy.py rollback'
```

Restores the three original images and browser concurrency2/exact original image,
plus the original eight changed source paths. Retains the ninth overlay with
explicit rollback images and matching FROM-only recipes, so subsequent nine-file
Compose builds do not fall back to the drifted browser tag or overwrite retained
base tags. Preserve this backup directory/base images. **Keep all current
databases, monitoring spool/send receipts and the additive index**; no data restore
or blind index removal is part of code rollback. Recheck later deployments before
using this scoped rollback.

## Statement button label — deployed 2026-10-29 (SehaRadar-1vda)

User authorized commit/deployment and skipped staging. Source `ccdc82d` changes
the Telegram button to **«يستحق مع تقييم مخاطر»**, preserving its callback/action.
Both keyboard assertions were updated; all **80 plugin tests passed** in the
existing native Python runtime with synthetic Telegram transport. The server
checkout fast-forwarded through a local Git bundle; no remote push was requested.
Only the installed plugin file changed. Profile-only reload/reconnect preserved
the shared gateway PID/served-profile roster and every running container's
ID/start time/restart count. Four fresh announcement polls returned 200 during
12 seconds after deployment; public `/health` and `/news/` returned 200.
Existing Telegram cards were not manually rewritten; newly rendered keyboards
use the new label. No live message/action was sent as a test.

Backup/evidence: `/srv/backups/epinews-statement-label-1vda-20261029/`.
Scoped plugin rollback (retains all current database/configuration state):

```sh
ssh fayaalink 'sudo -n python3 -B /srv/backups/epinews-statement-label-1vda-20261029/deploy.py rollback'
```

## Expert statements — deployed/pushed 2026-10-29 (SehaRadar-5jgz)

User explicitly authorized **commit, push, deploy** after isolated staging
acceptance in `deployment/OPERATORS.md`. The parent committed/pushed source
`b11e12a6d994e28ed069a54e38f3cde706cf0e7b`; server source fast-forwarded cleanly
from `09bf68d` to that commit and remained clean. Server deployment completed
**2026-10-29T07:46:27Z**; the public reader was also deployed as recorded below.

### Public reader and edge acceptance

Cloudflare account FayaaDev deploys `seharadar-reader` at **100%** on
`seharadar.com/*`, using source `b11e12a`:

| Identity | Before | Deployed |
| --- | --- | --- |
| Worker version | `2a778086-b5fb-4458-a324-1457acbccda1` | `f40a2d4e-db82-4a8b-ab7f-3bb0f9633ad4` |
| Deployment | `594b9a0f-713a-4270-8368-4f790afeecff` | `91b03243-bed8-4a3d-8516-35a3957a57d1` |
| Apex route | `feec1c4e20824bd2893b479144a473e7` | `37e3e861dca04d7f8cc64608a64931c7` |

Deployment time **2026-10-29T07:33:19.312832Z**, message
`b11e12a expert statements`. Project-local Wrangler **4.151.3** used the
production build, with `CLOUDFLARE_ENV=production`. Smoke-labelled Docker
typecheck, **54 tests / 1,585 assertions**, Vite build and deployment dry-run
passed. A temporary root-context recipe supplied the existing weekly-print test
fixture; the standard reader Docker build-context defect remains `SehaRadar-u7ov`.

**16 live routes, 25 exact asset hashes and an existing article image passed**.
The existing no-statement article markup remained hash-identical, with no
statement slot added. Origin variables, secret binding, ASSETS behavior,
compatibility, query redaction, logs/traces and disabled workers.dev/preview URLs
were preserved. Both unassigned Kanban exclusions retain their original IDs
`ade48ad81e8548db82432191419e6429` and `3daf888c8cf94725867daccc73b77c48`.
An independent parent MCP read confirmed the final 100% deployment and all three
routes. No production article was created or edited for feature verification;
populated statement rendering remains verified in isolated staging.

Local edge evidence: `expert-reader-live-before.json` and
`expert-reader-live-after.json` in the approved OpenCode temporary directory.
Reader rollback, separate from the server rollback below:

```sh
bunx --no-install wrangler rollback 2a778086-b5fb-4458-a324-1457acbccda1 \
  --name seharadar-reader --env production \
  --message "Rollback expert-statement reader"
```

Use the existing authorized account/credentials from `public-web`; inspect later
deployments first and re-query the apex route identity after rollback. Preserve
both Kanban exclusions and all live content.

### Surgical images, schema and persistent configuration

| Service | New image | Exact retained prior image |
| --- | --- | --- |
| Backend | `epinews-backend:expert-b11e12a-5jgz`, `sha256:b5ac69c5b803161953230a065ebd76694afa1617ec62d4ca8cfb18ce901d1b64` | `sha256:8f25f509b8f3f53a0aa3f6fa833436e999470f5911d08e052f7fb081f602fb95` |
| Worker | `epinews-worker:expert-b11e12a-5jgz`, `sha256:8280cc06685c50fc1ab6b1d1c5bf3748ed1165b7938db51239fd11855be7e720` | `sha256:c2e70f736a387a63cf64e8a1fb5c2084741b1780c9f67b1a1204cf5d6459990b` |

Each image changes only `db.py`, `draft_actions.py`, `telegram_feedback.py` over
its **independent** live base. Full package comparisons preserve separate
`app.py`/monitoring versions and every unrelated file. Both live `db.py` files
were byte-identical to the source parent; the new file adds exactly the approved
**20 DDL lines**, with no deletions or unrelated initialization changes. The
live schema now has nullable `statement`/`statement_message_id`, the
publish-only **1–500 character** and positive-reply-ID constraints, and the
`newsletter_draft_statement_frozen` immutability trigger. Existing foreign keys,
uniqueness and feedback triggers remain.

| Runtime module (both services) | SHA-256 |
| --- | --- |
| `db.py` | `32b09bfc77b22d3919d38ea2b35b27d3bf50de5a91658744119138c19c118cef` |
| `draft_actions.py` | `23275d77c5a0ce14a801ae7a47d15be39d6964cf0f735212541f5e78ad56dd13` |
| `telegram_feedback.py` | `42aee171c6855ff0aaebfc057a21816be4b698a83c9381039531e3ec4df37f79` |

Use project `epinews`, `/srv/docker/epinews` as working directory, explicit
`/srv/docker/epinews/.env`, processing/monitoring profiles and **all eight files**
in this order:

1. `docker-compose.yml`
2. `fayaalink.compose.yml`
3. `article-dictionaries.compose.yml`
4. `fourfixes.compose.yml`
5. `print.compose.yml`
6. `logov2.compose.yml`
7. `weekly-continuity.compose.yml`
8. **`expert-statement.compose.yml`**

The eighth overlay overrides only backend/worker image/build definitions.
Rendered Compose comparison passed; runtime environment, commands, entrypoints,
user, healthchecks, binds/resource/restart settings and default/physical network
membership were preserved. UI, renderer, monitor, Ghost and ChangeDetection images
are unchanged. Keep the earlier seven overlays and their retained recipes as well
as this deployment's backup directory and `before-expert-5jgz` base tags.

### Native plugin and origin theme

- Only installed `seha-voting/__init__.py` changed; all other installed plugin
  files match their backups. Its SHA-256 is
  `e84df2334dc22b81962d305de05ae3fb6831f080eb9354cc6e8ca3a522e1937b`.
  Existing card keyboards were **not rewritten**. New keyboards retain their
  two existing labels and append exactly **`Approved, Statement`**.
- Current native runtime is **Python 3.14.9 / PTB 22.8**, Hermes
  `bf0203a794a07aac3ff764972ab9087baa4e4f4e`, venv
  `/home/fayaalink/.hermes/installs/612c9c97c5fde1ee/environments/a841eab3f8bc4c4d89288504b71414ee/venv`.
  All **133 installed distributions/versions** match before/after. The pre-existing
  missing `pypdfium2` was **not installed** or otherwise changed as part of this
  scoped rollout; follow-up **`SehaRadar-7ksg`** tracks it. PDF intake was not tested.
- Native `gateway.sock` controls parked/served only seha-bot. Profile-scoped
  reload acknowledged `reloaded=true`, `adapters_rewired=2`, followed by scoped
  reconnect. Shared gateway PID **1401616**, default/idirs roster and idirs Telegram
  connected state were preserved. The profile's stale PID in its state file was
  not used as authority. Fresh successful announcement GET polls advanced
  **36→39→41** over14 seconds after reconnect; no test message was sent.
- Persistent origin theme `edition-epinews-ea97608` changes only `default.hbs`,
  appended expert CSS and new `expert-statement.7b0e760fd8f6.js`. The existing
  footer mark remains **96px** on desktop/mobile. Both persistent export and
  installed content match the approved payload; **558 unrelated non-log Ghost
  content files** are unchanged.

| Origin payload | SHA-256 |
| --- | --- |
| `default.hbs` | `eb3042159b1b5efabc0623e385f9a319f1d2d56937839df38d6f206e0f90dae7` |
| `assets/smoke-branding/branding.css` | `f704aa710db4d298e3dc0c75c327001fc4539b51ffb0e1ecdbc5ce10aed7e398` |
| `assets/smoke-branding/expert-statement.7b0e760fd8f6.js` | `7b0e760fd8f6073676037f7c2401f4b21ec91f5598166bff439a75f59f670af4` |

### Backup, checks and preservation

Private backup/evidence/recipes:
`/srv/backups/epinews-expert-b11e12a-5jgz-20261029/`.
Worker, monitor, backend, Ghost and ChangeDetection were held with seha-bot parked
for PostgreSQL custom dump, MySQL dump, Ghost-content tar, plugin SQLite backup,
complete profile archive and config snapshots. PostgreSQL TOC/SQLite integrity,
streaming reads of all four tar archives and **917 manifest file hashes** passed.
Prior images are archived and retained under separate exact base tags.

- **60 backend +60 worker final-image tests passed, zero skips**, using the three
  focused expert-statement/Telegram/staff suites against disposable PostgreSQL
  with no production network/data. Each final image's full package comparison
  changes exactly the three approved files.
- Actual **installed** plugin passed **80 tests / zero skips** on the current
  native runtime, plus real Hermes PluginManager/doctor, named-profile tool and
  real PTB first-match routing/reconnect/unload checks. The network-blocked native
  check constructs the exact three-button PTB keyboard and dispatches real
  statement replies: **501 characters rejected; 500 accepted durably**. All
  backend/Telegram transport in these native checks is synthetic; PDF paths are
  excluded. The doctor's expected non-profile tool warning is followed by a
  successful named-profile registration check.
- All **41 unaffected PostgreSQL tables** fingerprint-identical while held across
  backend schema initialization; all **206 original draft-action rows/old columns**
  matched exactly, with only the nullable additions changing whole-row hashes.
  After writers resumed, **32/42 whole-table fingerprints** remained exact; the
  action table still matches its post-DDL fingerprint, while nine source/job/state/
  monitoring tables changed under normal writers. Digests and print editions/
  versions remain exact. All **99 MySQL table checksums** remained exact.
- All **seven original plugin SQLite tables/rows** remained exact, including254
  cards and212 completed outbound identities. Only empty `statement_prompts`
  with its thirteen columns was added; integrity remains `ok`.
- **22 origin/apex read-only routes passed** before and after, plus exact origin
  served CSS/JS hashes and two anonymous Telegram API401 checks. Both live
  backend/worker reach authenticated ChangeDetection watch reads and renderer
  health200. Live DDL, constraints, trigger and all three module hashes match.
- Candidate `default.hbs` compiled using Ghost's actual Handlebars. Ego Browser
  live origin article screenshots were inspected at **1440×1000 /390×1000**:
  one versioned script, preserved article/image, no horizontal overflow and a
  decoded96px footer logo. This existing article has **no statement**; populated
  statement layout acceptance remains the isolated-staging evidence, not a new
  live publication. No test editorial mutation, publication, preview/export,
  provider call, Telegram send or manual card rewrite occurred.
- Only backend/worker were recreated; **50 other container IDs/images/configs**
  matched. Ghost/CD/monitor resumed on their original IDs; all47 other start
  markers were preserved. **Ten EpiNews services running, eight healthy where
  checked, zero restarts**; no Mac application services were started.

Initial check harness permissions prevented the non-root image from importing
the committed test mount; only that mount's public-source permissions were fixed.
An additional native keyboard assertion initially assumed emoji-only old labels;
it was corrected to the actual approved labels without changing plugin source.
During the held rollout, the Docker-local Ghost bind-volume mountpoint disappeared
when Ghost stopped; the helper switched to its stable backing directory
`/srv/data/epinews/ghost-content`. The approved export was already patched, the
installed theme was still intact, and completion resumed without a data restore
or extra container recreation. Initial check logs are retained.

**Monitoring remains degraded, not whole-system healthy.** The final sample
reports `stale`, `collection_unavailable`/`collection_failed`, **373,614.055304s
reported lag**, last successful collection `2026-10-29T07:43:12.171256Z`.
Collection briefly advanced after normal monitor resumption but recovery was not
established. The documented Ghost whole-second revision race (`SehaRadar-zipr`)
also remains. No live Telegram-to-publication feature test was performed.

Evidence includes `deploy.py`, self-contained `previous-helper.py`, source/image
archives, `db-additive.diff`, payload/recipes, private config/container snapshots,
held/after fingerprints, `internal-schema-hashes.json`, final-image/native test
logs, `sqlite-{held,after}.json`, `fresh-polls.json`, `reload.json`, native dependency
snapshots, origin screenshots/geometry, route/asset results and `manifest.json`.

### Scoped server rollback

Inspect later deployments and any newly accepted statement requests before using
this rollback. Retain all live PostgreSQL/MySQL/SQLite data, statement associations,
additive schema, publication evidence and theme content outside the three approved
files. The helper parks only seha-bot, holds worker/Ghost, restores the saved backend
then worker images, prior plugin code and two theme files, removes only this
deployment's new JS asset/eighth overlay, resumes writers and performs profile-only
reload/reconnect. It does **not** restore old databases, reset Git, alter native
dependencies or roll back Cloudflare.

```sh
ssh fayaalink 'sudo -n python3 -B /srv/backups/epinews-expert-b11e12a-5jgz-20261029/deploy.py rollback'
```

Retained bases are `epinews-backend:before-expert-5jgz` and
`epinews-worker:before-expert-5jgz`; rollback keeps the previous seven overlays.
Recheck affected health, origin assets/routes, fresh native polls, idirs and shared
gateway identity after rollback. Coordinate reader rollback separately with the
parent if the Cloudflare version has changed.

## Future weekly editorial continuity — deployed 2026-10-29 (SehaRadar-gtti)

User explicitly requested **commit, push, deploy**; the staging waiver from
`SehaRadar-4qeq` carried forward. Source commit `002a916b9ce89f86baff67ea12b0c960356aacc4`
is pushed to `main`. Canonical Fayaalink source fast-forwarded cleanly from
`1302baa` to that commit. Prior branding commits were already deployed; their
source synchronization did not rebuild or replace their runtime images.

### Scope and durable recipes

Digital issues still include **every eligible article**. The three-report/five-brief
limit applies only to manually curated physical editions. New configured digital
preparations acquire supporting sources for medical knowledge, Saudi seasonal
advice and a historical public-health anniversary. Candidate URLs, extracted
evidence and final copy persist with selection inputs; retries reuse usable
captures and replace rejected sources. Existing frozen inputs are not backfilled.
Print preparation preserves uniquely source-linked weekly report edits and
separates source paragraphs from body text. Plain-text print credits retain
their original reference URLs in saved weekly HTML.

Only three Python modules changed in each runtime: `digest.py`, `physical.py`,
`weekly_knowledge.py`. Both services retain all other files from their individual
running bases, including separate `app.py` versions. No schema, dependency,
renderer, Ghost, UI, reader, plugin, provider-setting or classifier change.

| Service | Deployed image | Prior image |
| --- | --- | --- |
| Backend | `epinews-backend:weekly-002a916-gtti`, `8f25f509b8f3f53a0aa3f6fa833436e999470f5911d08e052f7fb081f602fb95` | `bb2738454daba8a1d068d66353b132b059a1268368dc5f7cdb4a33530547337d` |
| Worker | `epinews-worker:weekly-002a916-gtti`, `c2e70f736a387a63cf64e8a1fb5c2084741b1780c9f67b1a1204cf5d6459990b` | `51075299f5081d853f28109a0edb227ef43fbac5bf88217af9d9339b7b0cb673` |

Use explicit project `epinews`, production `.env`, processing/monitoring profiles
and all **seven** files from `/srv/docker/epinews`, in this order:

1. `docker-compose.yml`
2. `fayaalink.compose.yml`
3. `article-dictionaries.compose.yml`
4. `fourfixes.compose.yml`
5. `print.compose.yml`
6. `logov2.compose.yml`
7. `weekly-continuity.compose.yml`

The seventh changes only backend/worker image/build definitions. Context,
Dockerfiles, exact payload, original image archive and verified `before-gtti`
base tags are retained in
`/srv/backups/epinews-weekly-continuity-002a916-gtti-20261029/`.
Its `.dockerignore` excludes private backups/configuration from build contexts.
Retain that directory and both base tags for rebuild and rollback.

### Verification and preservation

- Final-image disposable Docker/PostgreSQL checks: **129 backend tests passed**;
  **93 worker-applicable tests passed**. The worker's inherited API lacks print
  routes because it does not serve HTTP; an initial broad worker test run had
  35 route-only failures. That unchanged difference was confirmed before running
  the applicable suite; no worker API code was added to make tests pass.
- All files in each final Python package were compared with its original runtime;
  exactly the three approved module hashes changed. Running backend and worker
  hashes match the committed payload. Both reach authenticated ChangeDetection
  watch reads and renderer `/health` with **200** using existing configuration.
- **22 origin/apex route checks passed** before and after deployment: public
  health/news/latest/archive/Admin/monitoring, retired workspace410, anonymous
  print-state401 and unavailable print/PDF404. Authenticated native print GET
  returned200 with unchanged week42 version5, three reports/five briefs,
  38 candidates, no approval and idle/no-artifact export.
- Coherent PostgreSQL custom dump, MySQL dump and Ghost-content tar were taken
  with worker, monitor, backend, Ghost and ChangeDetection held. Dump commands
  succeeded; PostgreSQL TOC, file sizes and SHA-256s were recorded. The first
  fingerprint query exceeded PostgreSQL's 1GiB string limit on monitoring events;
  row-level hashes replaced whole-row aggregation before the completed snapshot.
  No schema/data mutation resulted from that failed read.
- All **42 PostgreSQL public tables** matched while held across backend startup.
  After normal writers resumed, **37/42** remained exact; jobs, state, Buffer
  state and the two monitoring event/state tables changed. Digital digests,
  print editions/versions and existing artifacts remained exact.
- All **99 MySQL table checksums** and **560 non-log Ghost content files** matched
  after resumption; no added/changed Ghost files at that sample. No digital or
  print issue was prepared, saved, approved, published or exported as a test.
- Only backend and worker were recreated. **50 other container IDs/images/configs**
  remained exact. Ghost, ChangeDetection and monitor resumed on the same IDs after
  the backup hold; other start markers were preserved. Backend/worker environment,
  commands, entrypoints, user, healthchecks, mounts, resource/restart settings and
  default/physical network memberships were checked against their prior values.
- **Ten app services running, eight healthy where checked, zero restarts**.
  **Monitoring remains degraded:** both samples report stale,
  `collection_unavailable`/`collection_failed`, **357,780.162832s reported lag**,
  with last successful collection `2026-10-29T03:16:39.761288Z`. This is not an
  entire-system-health claim.

Model/source quality, official-source authority, semantic entailment and Saudi
seasonal applicability remain live-quality checks: code enforces fetched citation
provenance, verbatim excerpt membership, numeric-value compatibility and a complete
historical date/anniversary; semantic fidelity is instructed to the model rather
than independently proven. No live model, external-source capture, Telegram message,
Cloudflare deployment or Mac application-stack startup was used for rollout.
Full staging, new-edition layout and physical duplex acceptance were not run.

Evidence includes `deploy.py`, `bases.json`, `images-after.json`, final-image test
logs (including the initial worker run), runtime hashes, private container/Compose
snapshots, route results, monitoring samples, held/after table/file fingerprints,
backups and image recipes in the scoped backup directory above.

### Scoped rollback

Retain current databases, Ghost content, evidence, versions and PDFs. Roll back
only backend/worker images, using the saved original tags and six earlier overlays:

```sh
ssh fayaalink 'sudo -n python3 /srv/backups/epinews-weekly-continuity-002a916-gtti-20261029/deploy.py rollback'
```

The script stops the worker, restores backend then worker, resumes unchanged
writers and removes the seventh overlay from the active configuration. It does
not restore databases or reset Git. Inspect later changes before using this
rollback after another deployment; old frozen inputs without knowledge continue
to use the compatible legacy path.

## Print renderer connectivity — runtime correction 2026-10-25 (SehaRadar-y15j.1)

User authorized the smallest reversible runtime repair; completed **20:39:55 UTC**.
Print-v4 preview for Ghost `6add1c884b1af1000177ced4` returned503 at20:36:29Z:
backend DNS resolution of `physical-renderer` failed before rendering. Backend's
18:52:42Z recreation used only root/fayaalink Compose files and omitted the
physical network; renderer remained healthy on `epinews_physical`.

Immediately reverified exact backend identity/image, renderer/Ghost images,
network membership and the unchanged deployed `print.compose.yml` SHA-256
`42bda1a74b3f950aa3ea8a8f80319facd98a945a5b84631b5120793317208842`,
which specifies backend networks `[default, physical]`. Ran only:

```sh
docker network connect epinews_physical 973530a4fc5752e9f06183001119a3413334720e7068b9d41e491db9e042d260
```

Backend gained `192.168.48.3`; its existing default endpoint was preserved.
From that container, `physical-renderer` resolves to `192.168.48.2`, renderer
`/health` returns200 / `classic-newspaper-v1`, and backend `/health` returns200.
Eight origin/apex GETs (`/health`, `/news/`, `/weekly-newsletter/`, `/ghost/`)
returned200. All53 running-container IDs/images/start times/PIDs/restart counts,
Config and HostConfig matched before/after; other network endpoints matched.
Ten EpiNews services running, eight health-checked healthy, zero restarts.
Preserved newer backend image `sha256:3c52ca89811365938c05ae8a609d15bf1e36ab57a3cb23bb3f0683a2aa47966b`
and Ghost image `sha256:14f1856630fa31998c5adf0fb81d21132cf0f02c2a5e654a5ae4e7d0de5d493d`.

No recreate/restart, image/env/source/server-config change or editorial operation;
parent owns actual preview. Layout fit remains unverified. Monitoring freshness
was not reassessed. **Runtime-only:** a later recreation can lose this connection;
reconcile the complete overlay chain with newer images before durable deployment,
rather than blindly restoring the older print image pins. Exact rollback is
`docker network disconnect epinews_physical 973530a4fc5752e9f06183001119a3413334720e7068b9d41e491db9e042d260`.

## Embedded diagnostic PDF preview — deployed 2026-10-25 (SehaRadar-rm9o)

User explicitly authorized surgical production deployment and waived staging.
Direct `ssh fayaalink`; no commit/push. Renderer was recreated **before backend**,
then Ghost, using project `epinews` and all five deployed Compose files in order:
`docker-compose.yml`, `fayaalink.compose.yml`, `article-dictionaries.compose.yml`,
`fourfixes.compose.yml`, `print.compose.yml`, with the explicit production `.env`
and processing/monitoring profiles from `/srv/docker/epinews`.

### Scope, images and persistent recipes

Only these five runtime files were transferred to the canonical server source and
the isolated build payload: `backend/newsletter/physical.py`,
`deployment/print-weekly/runtime.py`, `deployment/print-bridge-v1.cjs`,
`deployment/epinews-print-v1.js`, `deployment/epinews-print-v1.css`. Other dirty
local files were not deployed. Each image derives from its **actual running image**,
replacing only its approved file(s); dependencies, templates and other app modules
remain inherited. The three surgical Dockerfiles and payload are retained under
`/srv/backups/epinews-print-preview-rm9o-20261025/`. The last print overlay persists
these build contexts/targets and new image tags; the other four overlays are exact.

| Service | New tag | New image SHA-256 | Retained pre-rollout image SHA-256 |
| --- | --- | --- | --- |
| physical-renderer | `epinews-physical-renderer:rm9o` | `18658ff4bf68eb273b8d2ad16b531e93cd896fe5c265f260b0b4da7f521fc7e0` | `58bcbe1c989c3c5de48d9eefc18f6cf9c3bdd73a7ae44b241dd4d8dcb98ecb78` |
| backend | `epinews-backend:rm9o` | `4f425578a3b6e501de3fc7c9660cb85365b54a9826d6198a7ee68ed2556bd509` | `c326b11419a881dd006f8e1c8bc61333bfbc1809d02a37fbcde8c907fdc64ce4` |
| Ghost | `epinews-ghost:rm9o` | `b6d34ab99b76d696e5d4216e3b223b62b0f1886534f7c93c9ff7e9f7e1b1383b` | `f602a80a6467d2bf39596dfde1a561756a9bae1976fa5505e0f0208e12efaa88` |

Pre-rollout images also have verified `epinews-{service}:before-rm9o` tags.
**Worker remains unchanged**, image
`sha256:51075299f5081d853f28109a0edb227ef43fbac5bf88217af9d9339b7b0cb673`:
AST comparison confirms only `renderer` and `preview` functions changed in the
backend module. Export processing/loop is unchanged; the worker's default strict
render request remains compatible with the new renderer. No worker replacement
with the backend's different live base was necessary.

UI remains `epinews-ui:pdf-8wly`,
`sha256:e6f9b096938a501cc48e09cf424357c56d51dc44d6f9af694e4e675c6c87b71e`.
Its complete Compose image/build definition, nginx/native plugin and the prior
PDF proxy recipe/base tag are preserved. Ghost's existing installer copies the
new baked JS/CSS into native Admin and emits asset version **`c8132000539a`**.

Installed runtime SHA-256 values, also checked against the approved payload:

| File | SHA-256 |
| --- | --- |
| `backend/newsletter/physical.py` | `355318071ee3026a4afcb698a55b30a5a3c38fb04d7969ca7d7f8b93e881d429` |
| `deployment/print-weekly/runtime.py` | `4cfa8c2eff4f3b3b1671f3ef3077e33e554906a1f9a9eaa036a74809b820b121` |
| `deployment/print-bridge-v1.cjs` | `d1665c68fca51d24699aa6e464ab6a82525400ddd2713920d669bc94a3af5b52` |
| `deployment/epinews-print-v1.js` | `e9baedc042228258b762588cc1df11c23e01a8aff7fb02796ed87a28d4395255` |
| `deployment/epinews-print-v1.css` | `50dfa2c684ef292faba149163362378d386f4e9c585208361c2bbd3acfb1dcbc` |

### Checks and preserved state

- Final-image disposable, **network-none** renderer checks: **23/23 passed**,
  including real Chrome/PDF diagnostic overflow and strict final rendering.
  Final backend: **9 passed, 36 SQL integration skips**; mocked diagnostic-preview
  checks cover nonfreeze and concurrent-version rejection. This rollout did not
  run SQL integration or the full application suite.
- Bun bridge/auth/header forwarding, injected native-DOM PDF/approval/error-state
  and installer fixtures passed against files extracted from the final Ghost
  image. Its real Ghost6.67.0 installer also passed offline in a disposable native
  container, exact content hashes/version and idempotence included. Initial test
  mounts were unreadable to unprivileged container users; only non-secret check
  fixture permissions were corrected before the final passing runs.
- **24 read-only origin/apex GET checks passed**: health/news/latest weekly/Admin,
  retired workspace410, anonymous native/backend print-state401, unavailable
  print/PDF404, monitoring200, versioned JS/CSS200. Both Admin pages reference
  `c8132000539a`; served assets match the installed/source SHA-256 values above.
- **Ten production services running, eight health-checked healthy, zero restarts**.
  Only renderer/backend/Ghost were recreated. Their environment values, commands,
  user, healthchecks, mounts and HostConfig are preserved (comparison normalizes
  Docker's unordered environment/bind/mount lists and image/Compose identity labels).
  All **50 other running-container IDs/images/start/restart markers and configs**
  match, including worker/UI/monitor and unrelated applications. Shared Hermes
  gateway **PID789541**, started22October18:37:03 server time, is unchanged.
- The complete **one print-edition row/two version rows** have identical before/
  after fingerprints; **all484 non-log Ghost content files** match. No schema or
  data migration. Backup is scoped source/config/runtime/recipe/evidence, **not a
  coherent PG/MySQL/content data snapshot**; normal writers continued running.
- **Monitoring remains actively degraded**: final public overview at
  **2026-10-25T17:23:10.456256Z** is `stale`, partial, `collection_failed` /
  `collection_unavailable`, with reported lag **59,282.392951s** and last successful
  collection **15:36:39.275629Z**. Source watch freshness is unavailable. The
  pre-rollout17:19:41Z sample already had the same canonical failure/lag. This is
  service/route verification, not an entire-system healthy verdict.
- No live editorial save/prepare/approve/export, article/message/provider operation
   was performed. After rollout, the authorized Ego browser preview POST for draft
   `6add1c884b1af1000177ced4`, saved print version2, returned **200 in3.34s** instead
   of the previous422. The embedded native PDF viewer displayed **two pages**;
   screenshots of front/back were inspected. The existing overflow warning is
   visible and approval stays disabled. At390px the PDF remains visible with
   document scrollWidth390px/frame width311px; desktop was restored and the viewer
   left on page1. No content/version was saved or approved by this diagnostic
   preview. Actual-print/duplex and other prior deferred physical acceptance remain
   pending. No Mac stack started.

Evidence: `deploy.py`, `offline.py`, `ghost-check.py`, `routes.py`, build/deploy/test
logs, `bases.json`, `images.json`, `payload-hashes.json`, private before/after
Compose/container snapshots, source/runtime/config/recipe backups,
`verification.json`, `routes-summary.json`, `routes.json`, print fingerprints,
`ghost-content-{before,delta}.json`, and monitoring samples in the backup directory.
Final `manifest.json` verified all **86 entries**, including the exact deployed
print overlay and syntax-checked rollback script.

### Scoped rollback

The retained `rollback.py` restores only the five pre-rollout source files and
the prior print overlay with affected image references pinned to the verified
`before-rm9o` tags. It checks for newer source/overlay changes before proceeding.
Do **not** blindly restore old mutable image tag names: earlier broad builds may
have moved them away from the images that were actually running.

```sh
ssh fayaalink
# Working directory for production Compose operations:
cd /srv/docker/epinews
python3 /srv/backups/epinews-print-preview-rm9o-20261025/rollback.py
```

The script uses all five explicit overlays/private env and recreates only
**backend → Ghost → renderer**, with `--no-deps --no-build --pull never
--force-recreate --wait`; old backend must precede old renderer. UI/PDF nginx and
worker remain intact. Retain all live PG/MySQL/content/plugin/spool/receipts and
print versions/artifacts; do not restore old databases for this code rollback.
Recheck affected health, asset hashes/routes, monitoring caveat and unrelated
markers afterward. Rollback was syntax-checked and retained, not executed.

## Native Telegram PDF intake and source proxy capacity — deployed 2026-10-25 (SehaRadar-8wly)

User authorized production plugin installation/reload, the surgical proxy fix and
cancellation of all existing pending PDF requests after staging acceptance. No
commit/push. Operations used native `ssh fayaalink`; backend/worker/Ghost and the
shared Hermes gateway were not restarted. This supersedes the PDF source-only
status in the image-picker checkpoint below.

### Backup, queue inventory and installed artifacts

- Private backup/evidence directory:
  `/srv/backups/epinews-telegram-pdf-8wly-20261025/`.
  `profile-complete.tar.gz` contains the parked complete seha-bot profile,
  including SQLite/WAL files; `messages-before.sqlite3` is an integrity-checked
  online backup. All seven plugin SQLite tables were snapshotted with complete
  old-column values and fingerprints. `runtime-venv.tar.gz` preserves the actual
  Hermes environment; package inventories, original installed plugin, exact UI
  image reference/template, all five deployed Compose files/private environment,
  and every running container's configuration/start markers are saved privately.
  This is a scoped plugin/runtime/proxy backup, not a PostgreSQL/MySQL/Ghost
  coordinated data snapshot; application writers continued normally.
- The old plugin had no `file_type` column. While seha-bot was parked, its entire
  source queue contained **14 done, one rejected, zero pending/downloading/accepted**
  rows; all **47 notices were sent**. Thus **zero PDF requests cancelled, zero
  unsent notices suppressed**, and no active accepted native request requiring a
  backend job hold. No rows were deleted, old requests replayed, or unrelated jobs
  changed. `cancelled-identities-private.json` is empty; the aggregate inventory
  is in `cancellation.json`. Existing request identities remain terminal; new
  message identities are required for new intake.
- Installed all five approved plugin files, including `requirements.txt`, into
  `/home/fayaalink/.hermes/profiles/seha-bot/plugins/seha-voting/`.
  Exact installed `__init__.py` SHA-256:
  `9e6a3f109194398501fddb2900eef780c275761d63aae9f79ee28ffe0a9c9c59`.
  `installed-hashes.json` records and verifies every installed file against the
  approved payload. `uv pip install --python` targeted the actual native runtime:
  `/home/fayaalink/.hermes/installs/612c9c97c5fde1ee/environments/a4e55861714246afbec1239482a9b5f5/venv/bin/python`.
  It added only **pypdfium2 5.14.0**; all **134 pre-existing distributions retained
  their versions**, using Python **3.14.7** and PTB **22.8**.

### Surgical proxy and native acceptance

- Before rollout, isolated Compose staging used fresh
  `epinews-smoke-pdf-proxy-20261025` volumes. The real plugin serializer sent an
  actual PDF's 150,152-byte request through nginx into the backend; 100,000-character
  Arabic/non-BMP requests (600,182/1,200,182 bytes) also preserved exact saved text.
  Publication, rejection, replay and image checks passed. Recreation preserved
  all 39 PostgreSQL/99 MySQL tables, four Ghost posts, one media file and seven
  plugin SQLite tables. The two boundary-only jobs remained pending in isolated
  staging; all services were stopped afterward and its worker remains Created.
  The focused offline plugin/PDF suite passed 111 tests, including terminal HTTP
  413/no retry after restart; 16 offline proxy boundary cases passed.
- UI image `epinews-ui:pdf-8wly`:
  `sha256:e6f9b096938a501cc48e09cf424357c56d51dc44d6f9af694e4e675c6c87b71e`.
  Built FROM retained `epinews-ui:before-pdf-8wly`, exactly
  `sha256:d99754fbd004c4c83db94ae0134b618ea1c4024e51c2ee141a37b353f4bf126c`.
  The only payload is the nginx template: exact source endpoint **2 MiB**, exact
  image endpoint **14 MiB**, default API **128 KiB**. Source/runtime comparison
  proved only the five-line source location changed; redacted logging and other
  routes remain intact. Installed template SHA-256:
  `b8b8db0b40a48d4af3a10ef5c7c21182c233734b88a226b4781f76e5ae1a2ae4`.
- Persistent last overlay `/srv/docker/epinews/print.compose.yml` now adds only
  the UI image and surgical build recipe, with context at the backup directory
  and `Dockerfile.ui`, target `ui`. Keep that directory and retained base tag.
  All **five overlays**, in this order, remain required:
  `docker-compose.yml`, `fayaalink.compose.yml`,
  `article-dictionaries.compose.yml`, `fourfixes.compose.yml`, `print.compose.yml`.
  Use project `epinews`, processing profile, explicit private
  `/srv/docker/epinews/.env`, and `/srv/docker/epinews` as working directory.
  Rendered configuration matched before exactly except the UI image/build;
  final UI environment, commands, user, healthcheck, mounts and HostConfig match.
- Initial UI rollout hit an unreadable root-owned copied template; the original
  UI configuration/image was restored and health verified immediately. A second
  candidate showed mode `0640` despite COPY mode `0644`; assigning the copied
  template to nginx UID/GID **101:101** resolved native read access. Final recipe
  uses `COPY --chown=101:101 --chmod=644`. The **unmounted baked template** passed
  real entrypoint/envsubst/`nginx -t` with network disabled before successful
  final recreation. Failed container diagnostics are private evidence.
- Actual-runtime offline tests: **70 voting +31 source/image tests passed**.
  Installed-plugin real Hermes doctor/PluginManager/scoped-tool/native PTB
  dispatch/download/reconnect/unload checks passed. A temporary PDF variant
  additionally dispatched a synthetic PDF through real PTB, bounded native
  download, **actual PDFium extraction**, and the supplied-text backend payload;
  socket connections were blocked. No test dependency was added beyond PDFium.
- Final-image disposable, network-none nginx check passed syntax and **16 body
  cases**, including 100,000-character ASCII/Arabic/non-BMP serialized JSON,
  exactly 2 MiB/2 MiB+1 source bodies, image 14 MiB/14 MiB+1, default
  128 KiB/128 KiB+1, and suffixed/trailing-slash default boundaries. Fixture was
  removed. **Ten live unauthenticated body checks** passed at origin and apex:
  200 KiB and exactly 2 MiB source requests returned **401**, 2 MiB+1 **413**;
  200 KiB image requests returned401; unrelated API128 KiB+1 returned413.
  Requests contained only invalid empty JSON/whitespace and no credentials.
  Python's default user agent initially received Cloudflare1010/403 (one502);
  reruns with the explicit deployment user agent reached the intended boundaries.

### Final operational result and limitations

- Native control socket parked only seha-bot, then served it, acknowledged
  profile-only plugin reload (`reloaded=true`, `adapters_rewired=2`), and performed
  scoped unserve/serve reconnect to bind the current task. Gateway PID **789541**
  remained unchanged; default/idirs remained served and idirs Telegram connected.
  Fresh successful announcement polls advanced **2→4→6** over18 seconds after
  reconnect, repeated in the final verification window.
- All **seven existing plugin SQLite tables/old-column values** matched before
  and after reload, integrity `ok`; only nullable `source_intake.file_type` was
  added. Terminal intake rows and sent notices remained exact. No active PDF
  request remained to process at cutover. All installed-file and served-template
  hashes matched. No live Telegram message, model call, article or PDF submission
  was used as a test; actual human PDF receipt/publication remains unverified.
- **Ten production EpiNews services running, eight health-checked services healthy,
  zero final restarts.** Only UI was recreated. All **52 other running-container
  ID/start/restart markers and configurations** matched before. Backend
  `c326b11419a8…`, worker `51075299f508…`, Ghost `f602a80a6467…` remain unchanged.
  **14 final origin/apex route checks passed**, in addition to the ten body checks.
   Production operations did not start any Mac services; the normal Mac stack
   remained stopped throughout, with isolated staging stopped after acceptance.
- **Monitoring remains degraded**, not whole-system healthy: at
  **2026-10-25T16:57:11.577463Z**, public overview was `stale`, partial,
  `collection_failed`/`collection_unavailable`, reported canonical lag
  **59,282.392951 seconds**; last successful collection
  `2026-10-25T15:36:39.275629Z`. Source watch freshness was also unavailable.
  Monitoring code/services were untouched; this rollout does not repair it.
- Server source checkout was left untouched; final read-only inspection found
  clean `dbb9c7f` (`docs: record image picker production rollout`, over `fc444d1`).
  Runtime uses the approved payload saved under this backup. Git HEAD does not
  describe this surgical deployment.
   Local source, regression checks and deployment documentation remain uncommitted.

Evidence includes `deployment-helper.py`, `pdf-checks.py`, `pdf-verify.py`,
`installed-hashes.json`, `dependency.json`, `cancellation.json`,
`native-installed.log`, `native-pdf-installed.log`, `pdfium-installed.log`,
`proxy-final.log`, `live-proxy.json`, `reload.json`, `polls.json`, `routes.json`,
`monitoring-{origin,public}.json`, `verification.json`, full private snapshots,
payload, build recipe and `manifest.json`.
All **72 manifest entries** matched on final verification; complete streaming reads
also verified both profile and runtime gzip/tar archives.

### Scoped repeat/rollback runbook

For a repeat, inspect current served profile/control API and active queue first;
park only seha-bot with native `request_unserve_profile`, retaining its
`gateway.parked` marker. Take new complete profile/SQLite/runtime/proxy backups;
identify pending PDFs by recorded type, and stop for exact identification if an
old schema has active untyped attachments. Never infer PDFs from every document.
Reject only known pending PDF identities and suppress their pending/sending
notices without deleting history. A saved backend receipt requires a precise
job hold procedure before resuming; do not treat SQLite rejection as stopping
backend publication. This rollout found no such identities.

Rollback code without restoring live databases: park seha-bot; copy `plugin-before/`
back to its installed plugin directory, remove stale bytecode, and restore
`deployed-print.compose.yml`. Resolve its UI image reference from
`compose-before-private.json` and ensure it resolves to the retained exact
`epinews-ui:before-pdf-8wly` image before recreating **only ui**, using all five
explicit overlays/private env and `--no-deps --no-build --force-recreate --wait`.
If reversing the dependency addition, use `uv pip uninstall --python` against
the exact runtime above for **only pypdfium2**, which was absent before; do not
restore a shared live venv wholesale. Serve only seha-bot, request profile-scoped
`reload_gateway_plugins(..., profile_home=PROFILE)`, then scoped reconnect and
require fresh polls/route/marker checks. Preserve all current SQLite/PG/MySQL
data, additive columns and terminal identities. Never restart the shared gateway
or restore the old profile database merely to roll back code. The saved helper
contains the scoped code/UI rollback phases; inspect current image resolution
before invoking them.

## Weekly print image picker — deployed 2026-10-25 (SehaRadar-cnxh)

User authorized commit/push, production reconciliation/build and affected-only
recreation, then waived stop-on-Git-failure. `7f90f26` (`imagepicker`) adds
«تحديد جميع الصور»: select the first safe available image for each included
article without replacing existing choices; uncheck clears included images.
Empty/mixed states and individual selection changes update the native checkbox.

Remaining local Telegram PDF changes were separately committed/pushed as
`6b66bca`. They remain **source/staging only**: the native Hermes plugin and its
PDF dependency were not installed or reloaded. Review identified an unresolved
128-KiB proxy request boundary for large supplied-text payloads; this build is not
PDF production acceptance. The focused offline Docker plugin/PDF suite passed
110 tests; the image-picker bridge/DOM/installer checks passed with Bun 1.3.14.

The server's existing `prodchanges` commit was already mid-rebase onto `6b66bca`.
Conflict review retained upstream feature/dictionary/monitoring implementations
over stale server copies, preserving the genuine incident report `502.md` in
rebased/pushed `fc444d1493c1db2335e3847db46bf296af566211`. Both checkouts aligned
with `origin/main`, clean. This supersedes the historical dirty `ed1f25d` Git
metadata statements below, not the earlier runtime/deployment evidence.

Production Compose build passed with **all five deployed files** below; backend,
browser, ChangeDetection, Ghost, physical-renderer and UI images were built.
Worker/monitor profiles were not built or recreated. The surgical Ghost recipe
`/srv/docker/epinews/print-fix-338a0fb/Dockerfile.ghost` initially copied only the
weekly-post template; it now also copies `deployment/epinews-print-v1.js` to
`/opt/epinews-print-v1.js`. Ghost-only rebuild and `up -d --no-deps --no-build
--force-recreate --wait ghost` passed using the same five Compose files.

Only **Ghost** was recreated: image
`sha256:f602a80a6467d2bf39596dfde1a561756a9bae1976fa5505e0f0208e12efaa88`,
healthy/zero restarts. Environment values, command, entrypoint, healthcheck and
mounts matched; 52 other running container IDs/images/start/restart markers were
preserved. Ten origin/apex HTTP checks passed: health, news, latest weekly, Ghost
Admin and the versioned asset. Both Admin pages reference `5dc339112f84`; both
served assets and the installed asset match SHA-256
`30cfb8a65cc21d51933849a8f853ca42c23a23841e92e7e0d7bf299d076d3c09`.
No live editorial selection/save, PDF export, plugin reload or model/Telegram
submission was performed. Monitoring freshness was not reassessed; these checks
do not establish entire-system health.

Protected evidence/rollback: `/srv/backups/epinews-reconcile-20261025T124448Z/`
contains the pre-rebase repository bundle/conflict state, original Ghost build
recipe/Compose files, build logs/results and final route/runtime verification.
Prior Ghost image is retained as `epinews-build-backup:ghost-20261025-124448`.
Rollback restores `Dockerfile.ghost.before` to the surgical recipe, retags that
saved image to `epinews-ghost:print-fix-338a0fb`, then recreates **only Ghost** with
all five overlays. Retain live databases, content, monitoring spool and receipts.

## Physical Weekly — deployed 2026-10-24, monitoring degraded (SehaRadar-0tp.11)

User authorized commit, push and production deployment, explicitly skipping
staging. Source `23d89d7a2b34c3a82218b20233240417f742e779` and production follow-up
`338a0fba4525b8d42b146ce14a9c69f3b570667e` are pushed. Classic front + paired back,
native Ghost print controls, immutable PostgreSQL print storage, the separate
renderer and public-reader download integration are deployed. **Print deployment
is complete; monitoring is actively stale/collection-failed. This is not an
entire-system healthy verdict.** No existing weekly was prepared, saved, approved
or exported; acceptance `.9` remains partial and `.12` remains pending.

### Exact deployed runtime and configuration

| Service | Image tag | Image SHA-256 |
| --- | --- | --- |
| backend | `epinews-backend:print-23d89d7` | `c326b11419a881dd006f8e1c8bc61333bfbc1809d02a37fbcde8c907fdc64ce4` |
| worker | `epinews-worker:print-23d89d7` | `51075299f5081d853f28109a0edb227ef43fbac5bf88217af9d9339b7b0cb673` |
| Ghost | `epinews-ghost:print-fix-338a0fb` | `9302c964bd4d8b873d922375d14bffc13689674ab5df7a4827b3f998aeb6b5ce` |
| physical-renderer | `epinews-physical-renderer:print-fix-338a0fb` | `58bcbe1c989c3c5de48d9eefc18f6cf9c3bdd73a7ae44b241dd4d8dcb98ecb78` |

Backend derives from its own `e5887f…` fourfixes base, replacing only `app.py`,
`db.py` and new physical code; worker derives from its own `70557e…` base,
replacing only `worker.py`, `db.py` and new physical code. Monitor retains its
original `bc10e20c…` image, container and configuration. UI, capture browser,
ChangeDetection and databases are unchanged. Server Git HEAD remains historical
`ed1f25d`; dirty work was preserved, with no pull/reset. Canonical files were
transferred from the committed artifact; Git HEAD is not runtime provenance.

**Retain all five deployed Compose files**, in this order, under
`/srv/docker/epinews/`: `docker-compose.yml`, `fayaalink.compose.yml`,
`article-dictionaries.compose.yml`, `fourfixes.compose.yml`, `print.compose.yml`.
Supply the private production `.env` explicitly. Production has no `.env.local`;
the print overlay explicitly supplies private envfiles. Backend/worker original
environment, mounts, commands and settings are preserved except the added renderer
URL/network. The renderer receives a protected token envfile containing `APP_TOKEN`
and non-secret configuration, not all application secrets. Only backend, worker
and renderer join private internal `epinews_physical`; no renderer host port.
Renderer runs UID1000, read-only root, tmpfs `/tmp`, with **`HOME=/tmp` baked into
the image** to fix native Chrome crash-handler startup under that runtime.

Production `single-theme.sh` bypasses the image entrypoint, so the print installer
was added explicitly. The persistent exported active
`production-theme/edition-epinews-ea97608` index/post templates and content-hashed
download JS were updated before startup copied them; the follow-up changed only
the post template there. All original branding assets remain. Native Ghost `has`
matches tag display names, not slugs: the final template uses `foreach tags` with
`#match slug` and `../id`. Do not restore the incorrect slug-as-display-name test.

### Backups, preservation and checks

- Coherent backup `/srv/backups/epinews-print-23d89d7-20261024T200043Z/` held
  worker/backend/monitor/Ghost and the seha-bot profile. PostgreSQL **all40 prior
  public tables, including31 business tables**, MySQL **98 tables**, Ghost-content
  archive, native SQLite and spool fingerprints matched. The two new print tables
  were empty. All **183 sent-alert payloads and34 missing-body identity rows**
  matched exactly. Scoped follow-up backup
  `/srv/backups/epinews-print-fix-338a0fb-20261024T204520Z/` contains configuration,
  theme and source files; no new database backup or schema change.
- Deployed-image checks: **98 backend +64 worker/shared executions,99 distinct
  checks** passed. Final renderer suite **20/20 passed**. Initial19/20 failed
  because a negative fixture overflowed before reaching its fallback diagnostic;
  a shorter fixture, supplemental native check and full final suite passed.
  Offline bridge/DOM/native actual-Ghost installer checks passed, as did committed
  `check_weekly_print_template.cjs` against the packaged native Ghost template.
- **35 final apex/origin routes passed**. Native authenticated print-state GET
  returned200 for weekly `6ad3e1feedcb3000015bd899`: version0, composition null,
  idle. Panel inspection at1440×1000 and390×844 showed no overflow, outside the
  editor with Ghost Update disabled. JS/CSS returned200 with exact source hashes.
  Both origin weekly pages have the correct post placeholder and one hashed
  script; normal news has neither. Browser placeholders are hidden with no href;
  direct availability/PDF return404 with no-store, as no artifact exists.
- Live validated renderer fixture: **10,270,476-byte PDF, exactly two279×432mm
  pages**. Initial render8.6s; backend6.90s and worker6.68s; final backend through
  the new renderer7.30s. This is renderer/runtime proof, not an exported edition.
- Final **10 services running, eight health-checked healthy, zero restarts**.
  Follow-up recreated only Ghost/renderer; worker briefly held and resumed with
  the same ID/configuration. Other-container markers:48 preserved initially,
  50 at follow-up; all43 unrelated markers preserved. Shared gateway PID789541
  unchanged; scoped bot resumed with23 final polls. No test post/message/vote,
  provider generation or existing-weekly editorial mutation.

### Public-reader deployment reported by parent

Worker version `69a4d0b0-a1b0-40da-b4b2-1d0e3e18895f`, source `23d89d7`, deployed
at2026-10-24T20:23:15Z; deployment `54b352dd-8d7e-492c-af18-3db238306b2c`, prior
version `823c71ad-715c-4828-a00e-37dec6981bad`. Current reader route
`5f8f5287ffff44b7b39ab8c1a40ec98a`; look up the current `seharadar.com/*` route
before rollback because Wrangler may recreate IDs. Unassigned Kanban exclusions
`ade48ad81e8548db82432191419e6429` and `3daf888c8cf94725867daccc73b77c48` are
unchanged. Origin remains `https://origin.seharadar.com`, local=false; secrets
and ASSETS preserved. Production build/dry-run passed;50 tests/typecheck reran
green after the template fix. Deployment checks:33 live checks,12 metadata/body
comparisons covering66 paragraphs, and sample image200. Existing weekly path
`/nshr-rdr-sh-lsbw-lwbyy-41-l-m-2026/` retains21 saved members.

### Active monitoring degradation — unresolved

An initial fresh/zero-lag post-resume observation did **not** persist. All13
samples over146s,20:28:15–20:30:41Z, were stale: actual cursor lag191.6–236.6s,
canonical backlog843–1051. Final20:48:17Z: **stale, `collection_failed`, lag313.35s**;
cumulative admission drops40,919, collection-unavailable8,545 and replay1,267.
Admission failures and PostgreSQL event-INSERT lock timeouts already existed at
20:00:17Z, before rollout. Spool headroom requires strictly greater than1,114,112
bytes: baseline1,122,304 had only8KiB spare; later exactly1,114,112 failed.
Safely reclaimable identities fell300→0. The unchanged monitor's reader held a
ShareLock blocking event INSERT at its100ms lock timeout; its own IP was confirmed.
An absent `ingested_at` index is **not an established root cause**.

The rollout hold coincided with worsening backlog; its contribution cannot be
isolated. No evidence implicates the new print tables: there were no compositions
or artifact workload. All183/34 preserved records remain exact. No monitor repair,
restart, configuration or index changes were made. Parent owns priority1 diagnosis
under existing `SehaRadar-oq37`; partial coverage alone does not describe this state.
Evidence in the initial backup: `monitor-diagnosis-summary.json`,
`monitor-diagnosis-2min.json`, `monitor-spool-baseline-comparison.json`,
`monitor-capacity-baseline-comparison.json`, `monitor-lock-holder-diagnosis.json`.

### Evidence, remaining acceptance and rollback

Initial backup retains rollout-status, held-verification, final-runtime-markers,
final-server-verification, route-checks, monitoring-observation, browser-verification,
COMMANDS and checksums. Follow-up evidence includes `final-verification.json`,
`routes.json`, `browser-verification.json`, `held-preservation.json`,
`renderer-image-proof.json`, test logs, PDF and PNGs.

`.9` remains **partial**: actual prepare/save/preview/approval/export/replacement
end-to-end, populated-artifact recreation/restore,100% Actual size and real
long-edge duplex proof remain pending. `.12` existing-weekly editorial proof was
not performed. `.11` is deployed with the known monitoring issue above; staging
was waived, not passed. Earlier source-only/no-build records are historical.

Full deployment rollback:
`python3 /srv/backups/epinews-print-23d89d7-20261024T200043Z/rollback.py rollback`.
Scoped follow-up rollback:
`python3 /srv/backups/epinews-print-fix-338a0fb-20261024T204520Z/rollback.py`.
Both scripts passed syntax checks. They retain live PostgreSQL print data, spool
and receipts; do not cold-restore the backup as a code rollback. Reader rollback
is separate and requires the current route lookup described above.

## Four monitoring/statistics fixes — deployed 2026-10-24 (SehaRadar-3ikv)

User selected **Deploy with existing checks**, explicitly skipping Compose staging.
Parent committed/pushed `cadaf66349194a5adbde9bb5179dae6509bac7cf` (`cadaf66`):
`sj9s` watch-verification scheduling, `p3zh` read-only statistics, `2fmx` test-only
cursor assertion and `kanp` identity-matched write recovery. Deployment evidence
is recorded in a separate documentation commit.

### Exact runtime and scope

Rechecked live bases before building: backend and worker had already received the
dictionary rollout on separate `article-dictionaries-39d6806` images. Monitor was
still `xbe8`; UI remains `wutr`. Server Git HEAD remains historical
`ed1f25da9937f92a804a75289560dd9009625fab`, with its dirty work preserved. No
pull/reset or standard application build was used. Each surgical image derives
from its own inspected live image; packaged-file hashes prove only these changes:

| Service | Image tag | Image SHA-256 | Replaced files |
| --- | --- | --- | --- |
| backend | `epinews-backend:fourfixes-cadaf66` | `e5887f697794be23209cca2e8bff7c462d6bf2779865d3e6aba77cb569e76e86` | `digest.py` |
| worker | `epinews-worker:fourfixes-cadaf66` | `70557eba7fd051edc184c1e93ebbd7b32ec4b5d66d577c5113e066cdc66a47ee` | `digest.py` |
| monitor | `epinews-monitor:fourfixes-cadaf66` | `bc10e20ceba61f64d059b9058e0e5b1e03408574930c3c13f0c70fd02d82fe90` | `monitor.py`, `monitoring_verification.py` |

Backend started **16:46:54Z**, worker/monitor **16:47:16Z**. Runtime user remains
`epinews`. Exact environment values, mount definitions and commands match each
service's previous configuration (Docker list ordering was normalized). This
preserves dictionary/runtime drift, the fixed presentation cutoff
`2026-10-24T11:08:47.695906Z`, monitor Telegram explicitly `false`, public
monitoring without Access checks, and worker discovery2h/freshness7d/Jev/draft-first
settings. Unchanged monitor `digest.managed_section` helper compatibility was
checked against the committed producer module.

Canonical source copies of the three Python files and
`deployment/sehastats.{sh,md}` were installed. The installed native plugin
`/home/fayaalink/.hermes/profiles/seha-bot/plugins/seha-voting/__init__.py`
already executes `/bin/sh /srv/apps/source/SehaRadar/deployment/sehastats.sh`
on every `/stats` request. No second script copy, plugin reload or gateway restart
was needed. The script SHA-256 is
`4e728a34b449d787e2ccad8cc6b9d880c851e7181126bd7f8f92c4c75fc0de50`.

### Checks and persistence

- Final images: imports/non-root/readability and exact changed-file checks passed.
  Network-none monitor/scheduler run: **119 checks,106 passed/13 optional skips**,
  including real-clock healthy/slow-source scheduling and the72,000-admission
  capacity check. Runtime peak allocation42,829,744 bytes, below64MiB.
- Disposable PostgreSQL with no external network: **36 coupled recovery/publication
  executions passed**, synthetic Ghost/Telegram. The monitor image used the exact
  final producer `digest.py` as a read-only test mount for coupled weekly tests;
  production monitor retains its unchanged helper module. Both final application
  images passed six focused SQL digest checks each. Each also passed11 offline
  digest checks with39 SQL checks skipped; those optional skips are not full-suite
  acceptance. The statistics SQL matrix passed with read-only transaction checks.
- Scoped coherent backup:
  `/srv/backups/epinews-fourfixes-cadaf66-20261024T164616Z/`.
  Only backend/worker/monitor were stopped. PostgreSQL custom dump/catalog and
  cold spool archive decoding/SQLite `quick_check`/SHA-256 passed. After
  backend-first startup, **all31 business tables** (out of40 public tables) and
  **the complete spool's table fingerprints, cursors and alert payloads matched**
  while worker/monitor remained held. Nine monitoring tables are live telemetry,
  not part of the business-table equality claim.
- After resume, **all183 prior sent payloads remained byte-identical** in both
  SQLite and PostgreSQL (final check16:58:08Z); zero new monitoring alerts or send
  attempts. All34 prior missing-body identities/digests
  remain explicitly unacknowledged. No reset, cursor skip or receipt deletion.
- **13 production samples over213 seconds** (16:49:18–16:52:51Z): all21 sources
  verified/fresh throughout; maximum sampled verification age20.13–21.01s against
  unchanged65s TTL. Sampled real watch-read durations50.6–201.4ms. Canonical
  collection error-free/zero reported lag and overview fresh in every sample.
  Final supplemental sample16:54:55Z had successful collection and replay.
- **28 apex/origin route checks passed**: public health/news/weekly/Ghost,
  monitoring redirect/shell/asset/overview/sources/incidents, operator and Telegram
  GET authentication401, retired staff-weekly410. Installed plugin's actual
  `production_stats` function, extracted without loading/restarting Hermes,
  accepted the real read-only878-character output. No Telegram command was sent.
- Nine application services running/healthy where checked, zero affected restarts;
  **49 other running-container IDs/start times/configurations preserved**. Shared
  Hermes gateway remains PID789541 with original October22 start time. Only this
  deployment's disposable PostgreSQL container/anonymous volume was removed;
  pre-existing smoke services were preserved.

### Remaining limitations

Source freshness **does not establish synchronization success**: two source errors
persisted throughout observation. Canonical evidence shows57 synchronization
`loop_failed` before backup (16:16–16:45Z) and12 after by16:55Z. The exact upstream
exception remains unproven; follow-up **SehaRadar-u9vm**. Intermittent
`replay_unavailable` also predates rollout (64 before backup,17 after startup by
16:55Z); four of13 replay samples reported it, with successful passes between.
Follow-up **SehaRadar-oq37**; no root-cause claim or extra repair. API remains
partial with `monitoring_api/native_bot/telegram/worker` coverage gaps. The34-body
legacy gap remains. No eligible real publication/image/weekly write incident was
available to verify the new recovery path live; that acceptance is synthetic.
Full application suite/Compose staging and human Telegram interactions were not
run. No live test post/message/provider write.

### Operations and rollback

**Use all four Compose files for every subsequent production operation.** The new
last overlay changes only the three image values; retain the dictionary overlay.
From `/srv/docker/epinews`:

```sh
docker compose -p epinews --env-file /srv/docker/epinews/.env \
  -f /srv/docker/epinews/docker-compose.yml \
  -f /srv/docker/epinews/fayaalink.compose.yml \
  -f /srv/docker/epinews/article-dictionaries.compose.yml \
  -f /srv/docker/epinews/fourfixes.compose.yml \
  --profile processing --profile monitoring ps -a
```

Artifact/build scripts remain under protected
`/srv/docker/epinews/fourfixes-cadaf66/`. Backup contains executable scripts,
`COMMANDS.md`, image/check reports, held fingerprints, observations, pre/post
failure counts, route/runtime verification and rollback. `sh -n` checked:

```sh
sudo -n sh /srv/backups/epinews-fourfixes-cadaf66-20261024T164616Z/rollback.sh
```

Rollback restores affected source files, recreates only backend/worker/monitor on
the original three overlays/dictionary images/capacity-compatible `xbe8`, and
disables the fourth overlay. It **retains live PostgreSQL/spool/receipts**; do not
restore cold state over post-cutover evidence or restart pre-capacity monitor code.

## All monitoring Telegram alerts disabled — deployed 2026-10-24 (SehaRadar-xbe8)

User explicitly requested all monitoring alerts disabled in Telegram and skipped
staging for direct production deployment. Monitoring remains dashboard-only;
article announcements, voting and bot/plugin runtime are unchanged. This supersedes
the technical-failure exceptions in the earlier Telegram noise-filter rollout.

- Shared intent and final-send eligibility now check `MONITORING_TELEGRAM_ENABLED`,
  default false. Root Compose defaults false and the production monitor overlay
  explicitly persists `"false"`. Pending/failed alerts are suppressed before the
  send barrier; prior sent/uncertain receipts remain intact.
- Only monitor recreated, from the exact deployed capacity-repair image with only
  `monitor.py` replaced: `epinews-monitor:xbe8`, image
  `sha256:cfecafefa9ae76eb8f3b2fc9021f3c786a7c068d9c9ae0b69966133dd1e87242`.
  The initial image encountered a source-file permission restart loop; explicit
  runtime ownership corrected it. Final container started **13:37:17Z** and has
  zero restarts. Backend, worker, bot and other services retained their runtime.
- Full network-none Docker engine checks: **117 tests, 104 passed, 13 optional
  skips**. Eight final-image offline checks passed. The regression covers disabled
  technical alerts/recovery, pending/failed suppression across spool reopen,
  unchanged sent receipts and continued event replay. Synthetic transport fixtures
  explicitly opt in; no live Telegram test message was sent.
- **70-second production observation:** zero new send attempts, all **183 sent
  receipts unchanged**, zero pending/failed/sending/uncertain alerts. Collection and
  probe state advanced; final collection/replay error-free with zero canonical lag.
  Nine EpiNews services running, healthy where checked, zero final-container
  restarts; **51 other running-container markers/configurations preserved**.
- Health, news, monitoring and `/monitoring/api/overview` passed; overview reports
  fresh data. Article/voting GET routes retain authentication responses.
  `/api/monitoring/status` is not an endpoint (404). Existing source/watch coverage
  gaps remain visible on the dashboard.
- Protected cold spool/config/source backup and exact commands/evidence:
  `/srv/backups/epinews-monitor-telegram-xbe8-20261024/`, including `COMMANDS.md`
  and `final-evidence.json`. Rollback restores the capacity-compatible original
  image/config/source **while retaining the current spool and receipts**:
  `sudo -n sh /srv/backups/epinews-monitor-telegram-xbe8-20261024/rollback.sh`.
  No commit or push.

## Monitoring capacity repair — deployed 2026-10-24 (SehaRadar-obcl)

User explicitly authorized commit, push and production rollout after isolated
staging. Source commit `cc8abac` is pushed to `main`. Backend and monitor now use
`epinews-backend:obcl`, image
`sha256:fcff3759fed8f2031fa653d4977149ccf998679331d3b33007f5935456aee3a5`.
The surgical image derives from deployed `y7nj`; all other backend Python module
hashes match. Only `monitor.py` and `monitoring.py` changed. Worker retains its
existing `51f36397…` image, container identity, mounts and complete environment.
Backend/monitor environments and mounts are unchanged, including the presentation
cutoff. Canonical server Git metadata remains historical; the affected source
files were transferred from the committed artifact, without replacing other
server work.

- Coordinated backup: `/srv/backups/epinews-monitor-capacity-obcl-20261024/`.
  Backend, worker and monitor were held for PostgreSQL/spool backup. SQLite
  `quick_check`, dump catalog and full archive decoding passed; SHA-256 receipts,
  original Compose/environment, container inventory, source files, cursors and
  complete alert payloads are retained. After backend-first schema initialization,
  all **31 pre-existing canonical PostgreSQL tables** fingerprint-matched.
  The two additive receipt tables were present before the monitor started.
- **14 final-image offline checks passed**, with synthetic state, no network and
  the normal non-root image user. The earlier staging acceptance is recorded below.
- The resumed collector initially faced **121,227 operational events** after its
  cursor. With the regular monitor stopped, one bounded recovery container ran
  the existing collection/replay functions against the same spool and cursor;
  no cursor reset, skip or second monitor writer. It completed **1,757 passes in
  766 seconds**, caught up at **12:59:31Z / 15:59:31 Riyadh**, and the regular
  five-second scheduler resumed automatically. Recovery logs/scripts and normal
  observation samples are retained in the backup.
- Eight normal samples showed zero reported operational cursor lag and no
  canonical collection errors. The last five samples had **2–22** newly arrived
  operational events beyond the cursor and **zero canonical-event backlog**.
  Public monitoring reports **fresh**, while continuing to expose separate source
  synchronization/watch-verification problems. Source collection health must not
  be interpreted as every application task succeeding.
- All **71,705 recoverable baseline event identities** have exact PostgreSQL
  completion/digest receipts. All **161 prior sent-alert payloads** remain
  byte-identical. The recovery/normal-resume window produced **21 technical or
  recovery notices**: 18 heartbeat-gap/recovery transitions, two synchronization
  transitions and one legacy-body gap notice. No routine editorial alert or live
  test message was sent. No receipt reset or Telegram history deletion.
- The **34 pre-existing missing bodies remain explicit**: absent from PostgreSQL
  and all checked retained backend/worker/renderer producer logs. Their original
  identities, digests and timestamps remain unacknowledged locally; no fabricated
  body, false completion or silent deletion. The other **107** formerly
  unacknowledged identities reconciled against matching PostgreSQL envelopes.
  `legacy-body-reconciliation.json` records the exact gap and inspected evidence.
- All **nine application services** running/healthy where checked, zero restarts;
  **49 other recorded container ID/start markers** preserved. The worker was
  stopped/resumed on its original container for backup. Ten live public/API/
  operator/retired-route checks passed. The normal Mac stack and stopped smoke
  evidence were untouched during production rollout; no plugin, shared gateway,
  UI, Cloudflare or other application configuration change.
- Backend-only rollback may retain the new receipt tables and current spool.
  **Never restart the old monitor on the reclaimed spool:** it ignores durable
  completion receipts. Monitor rollback requires a coordinated PostgreSQL/spool/
  receipt recovery plan that also preserves post-cutover delivery evidence.

## Monitoring capacity repair — source/staging complete 2026-10-24 (SehaRadar-od4z)

User approved implementation and isolated Docker staging. **Not deployed.**

- Read-only production investigation found canonical collection stopped at
  `2026-10-24T03:59:26.761833Z`: 71,739 empty-envelope event identities and their
  indexes exhausted SQLite admission headroom. Lifetime identity retention, not
  the host disk or PostgreSQL query timing, prevented further reclamation.
  At 11:27Z there were 103,695 operational events beyond the collector cursor.
  Of 141 unacknowledged local tombstones, 107 had PostgreSQL envelopes and 34 did
  not. Recovery of those 34 bodies remains a production follow-up.
- PostgreSQL now records projection-completion/digest receipts separately from
  producer ingestion, plus archived attempt identities. SQLite can reclaim only
  completed event identities whose exact memberships and projection effects are
  durable. Re-entering canonical/log events require durable deduplication before
  projection. Pending bodies, uncertain sends, incident state and Telegram
  receipts remain intact; unavailable legacy evidence stays explicit and pending.
- The API requires recent, error-free canonical collection as well as a recent
  monitor heartbeat. Operational cursor lag over 65 seconds also marks it stale;
  fresh independent probes cannot mask collection failure.
- Built-backend Docker verification covered **248 distinct checks: 243 passed,
  five optional integrations skipped**, across the focused run and corrected
  reruns. The first run exposed a test mount-path error, a retired `api.httpx`
  patch target, and a fixture DROP requiring CASCADE for the new attempt FK;
  the corrected 79-check rerun passed. The full application suite was not run.
  The 72,000-admission real-capacity check stayed below the unchanged 64 MiB
  shared allocation (peak 42,809,408 bytes including producer/journal allowance).
  Real-PostgreSQL checks passed saturated legacy upgrade/reclamation, completion
  commit-loss recovery, exact membership, attempt restoration and replay-yield
  interleaving without duplicate alerts.
- Isolated Compose services used only fresh
  `epinews-smoke-monitor-capacity-20261024_*` volumes. A running backend/monitor
  with synthetic Telegram transport processed three failures into one sent alert
  and three completion receipts. Stopping the collector made the API stale;
  recreating PostgreSQL/backend/monitor preserved exact fingerprints of the test
  events, completions, memberships, incident and alert. Replaying those events
  retained counts 3/3 and one alert, and collection became fresh again.
- Production rollout must back up the existing spool and PostgreSQL coherently,
  retain the cursor and receipts, and verify backlog drain and the 34-body gap.
  The additive completion/attempt tables can remain on code rollback, but old
  monitor code does not consult completion receipts: **do not roll back code onto
  a pruned spool without a coordinated recovery plan**. No production mutation,
  live Telegram send, commit or push was performed by this implementation task.

## Monitoring fresh-start view — deployed 2026-10-24 (SehaRadar-y7nj)

User requested clearing historical dashboard bookkeeping and showing newer events,
and explicitly skipped staging. Backend-only image `epinews-backend:y7nj`
(`sha256:f3cc666c7c71690d30ec5f8da41042bf4fa11a6d066851213b4a92342ecb9c4a`)
changes only packaged `monitoring.py` from `epinews-backend:wutr`.

- Deployed overlay sets backend environment `MONITORING_HISTORY_FROM` to
  `2026-10-24T11:08:47.695906Z` (**14:08:47 Asia/Riyadh**). This is a fixed,
  persistent presentation cutoff, not a rolling window or a collector reset.
  Default occurrence history, incident lists, source incident panels and incident
  counts honor it. An explicit earlier `from` timestamp opens preserved history;
  direct record details and their timeline pagination retain the full evidence.
- Incident selection uses exact membership of failure/uncertain/attention events
  after the cutoff. A fresh failure on an old episode reappears; success-only
  updates and late ingestion of old events do not resurrect historical incidents.
  Incident occurrence/attempt totals remain whole-episode totals.
- Article-attention rows require canonical job activity since the cutoff, including
  historical assessment holds and uncertain image writes. Underlying holds, write
  barriers, delivery identities and reconciliation behavior are unchanged. Current
  backlog, source state and service health remain current and are not cleared.
- Final-image focused checks passed **11/11**, including real PostgreSQL tests in a
  disposable network-isolated container with synthetic credentials/data. No retained
  test services or production databases were used for fixtures. Final browser check
  showed zero incident rows and zero article-attention rows; all **124** historical
  active incidents remained accessible with an earlier history bound. New operational
  events continued arriving after the cutoff.
- **15 origin-UI route/API checks** and **five public browser HTTP checks** passed,
  including history/detail access, no-store API responses, public news and health.
  All nine application services running/healthy where checked, zero restarts; **51**
  other running container ID/start markers preserved. Only backend was recreated;
  worker/monitor/UI, spool, Telegram receipts and Cloudflare configuration unchanged.
- Root-only backup `/srv/backups/epinews-monitor-baseline-y7nj-20261024/` holds prior
  overlay/source/configuration, container inventories, final tests, cutoff and
  `verification.json`. Rollback: restore `overlay-before.yml` and
  `monitoring-before.py` to their canonical paths and recreate backend only with
  explicit deployed Compose/env/profiles, `--no-deps --no-build --wait`. Prior image
  `epinews-backend:before-y7nj` retained. Do not restore databases or spool.
  No commit/push. Stale pipeline-health evidence remains a separate issue.

## Monitoring Access removal — deployed 2026-10-24 (SehaRadar-wutr)

User approved public monitoring pending a replacement login and explicitly skipped
staging. Removed Access application `66ac46a6-9caa-4510-9585-9789641b79e7`, covering
`/monitoring` and `/monitoring/*` on apex and origin. Removed backend JWT/JWKS
verification and nginx auth subrequests. Monitoring keeps no-store headers,
read-only workflow routes, existing redaction and telemetry validation.

- Only backend/UI recreated, using `epinews-backend:wutr`
  (`sha256:4f746cdb3ee9bf69d7602dc7f8a03048749171feaeebd8d758148acc432c9d39`)
  and `epinews-ui:wutr`
  (`sha256:d99754fbd004c4c83db94ae0134b618ea1c4024e51c2ee141a37b353f4bf126c`).
  Surgical images change only `monitoring.py` and nginx template respectively;
  deployed overlay changes only those service image values. Other running container
  IDs/start markers preserved; worker and monitor retain prior images/state.
- Offline network-isolated Docker checks:16 passed,22 SQL checks skipped. Final
  non-root runtime checks passed after correcting build-input ACL permissions.
  Nginx validation passed.36 live anonymous route checks passed across apex/origin:
  shell/assets/deep links/API, malformed-JWT compatibility, unknown API404, public
  pages/health/Ghost and retained operator401. Access list confirms app absent.
- Backup `/srv/backups/epinews-monitor-access-wutr-20261024/` saves prior deployed
  overlay, Access configuration, source, running-container inventory and route
  evidence. Rollback images: `epinews-backend:before-wutr`, `epinews-ui:before-wutr`.
  Restore the saved overlay and affected source files, recreate backend/UI only
  using explicit production Compose/env/profiles, then recreate the Access app
  from saved configuration with its existing reusable owner policy. A recreated
  app may receive a new audience; align private origin identity configuration.
  No database or monitoring-state restore is needed. No commit/push.

## Monitoring ingestion backlog — recovered 2026-10-24 (SehaRadar-h1bv)

User authorized production recovery and explicitly skipped staging. This resolves
the canonical collection degradation recorded in the z20t rollout below.

- Root cause: spool pressure rejected a batch after its admitted prefix, rolling
  back both admission and compaction progress. Repeated tombstone sweeps and
  UPDATE-only envelope eviction also prevented effective page reclamation. The
  monitor now commits admitted prefixes/maintenance progress, with the canonical
  cursor unchanged until the entire batch is accounted for; retries deduplicate
  saved event IDs. Completed sweeps persist a zero boundary, and newly evicted
  tombstones are packed atomically. Capacity, deduplication, acknowledgement and
  send barriers, existing pressure-retention rules and Telegram filtering remain.
- Only monitor was recreated: `epinews-monitor:h1bv-r2`, image
  `sha256:8fea39019893985f1aaa394b6f82e1ce7c0386dd9b0c82fc62df284379bf2bd1`.
  Only packaged `newsletter/monitor.py` changed; backend/worker remain on
  `51f36397…`. Overlay changes only monitor image, preserving environment/mounts.
- Root-only backup `/srv/backups/epinews-monitor-h1bv-20261024T012500Z/`
  contains cold spool/log archives, original source/config, captured batch,
  preservation manifests, tests, live recovery evidence and `ROLLBACK.txt`.
  Archive hash rechecks passed; prior z20t backup was untouched. For rollback,
  hold monitor, restore `monitor-before.py` and `epinews-monitor:before-h1bv`
  in the deployed overlay, then recreate only monitor with explicit production
  Compose/env/profiles. Retain current spool/cursors/receipts; do not overwrite
  resumed state with an old spool. Reverting code can reintroduce the admission bug.
- Initial backup checkpoint:8,248 canonical operational events behind,1,809.33s
  lag; backlog subsequently reached10,159. Bounded single-writer replay drained
  canonical and local work to zero. Nine normal-scheduler samples across
  `01:52:17–01:57:06Z` covered57 successful cycles,0–7 fresh arriving events,
  1.19–5.95s lag and zero collection/replay errors. PostgreSQL high-water matches
  were observed. Final `01:59:24Z` checkpoint:2.406s lag, two fresh operational
  events awaiting the next cycle, zero job-event/assessment backlog. This verifies
  actual canonical freshness rather than relying only on local pending count.
- Preserved all21,855 prior event identities/digests/barriers,147 original sent
  receipts,138 incidents and prior memberships/attempts. Existing pressure retention
  compacted19,567 already-acknowledged/processed detail envelopes; no unacknowledged
  detail or canonical PostgreSQL history was deleted. Normal processing sent14
  technical/recovery notifications, zero routine-retirement replay notifications;
  pending/failed/uncertain alert queues were zero. No test sends or forced source
  sync/generation/publication/votes.
- Original image remained stuck after30 cold-copy cycles. Final image admitted the
  captured batch in one cycle, then30×50-event batches without retries. Full monitor
  suite105 tests:95 passed/10 environment skips; final-image focused9/9, live
  routes12/12. Tests ran in network-isolated disposable Docker containers without
  production credentials/network/transports. All nine services running, healthy
  where checked, zero restarts; all eight other app markers and53 unrelated
  container markers retained, shared gateway PID789541 unchanged.
- An evidence-reader transaction briefly delayed writes during validation; it was
  corrected to close SQLite reads before external checks, and subsequent monitoring
  cycles/logs were clean. Existing discovery/synchronization failures remain separate
  from this recovered monitoring-ingestion issue. Historical incidents remain as
  evidence; no manual incident recovery/deletion, plugin reload, commit or push.
- Local evidence: `deployment/monitor_backlog_h1bv.evidence.json`; cold-copy check
  `tests/newsletter/check_monitor_backlog_cold.py`; operational recovery/verification
  scripts `deployment/monitor_backlog_h1bv{,_recover,_verify}.py`.

## Telegram monitoring noise filter — deployed 2026-10-24 (SehaRadar-z20t)

User requested removing routine monitoring messages from Telegram and explicitly
skipped staging. A shared delivery check in `monitor.py` now excludes routine
retirements/blocked/skipped/editorial rejections and nonactionable source uncertainty
at both open/recovered intent creation and final send. Dashboard event/incident
classification remains unchanged. Technical failures retain existing qualification
thresholds; uncertain publication/image/weekly writes remain Telegram-eligible.
Legacy ineligible pending/failed alerts become `suppressed/dashboard_only`; existing
attempt metadata and sent/uncertain receipts remain intact.

- Only `monitor` was recreated, on image
  `sha256:03712c5729ec1267d6c1c5e6c5e4ce65ec7c84b4dddaabd7b335fa0ca15846fd`.
  Only packaged `monitor.py` differs from prior image `51f36397…`; source/runtime
  hashes match. Backend/worker retain `51f36397…`. Deployed overlay changes only
  `services.monitor.image` to `epinews-monitor:z20t`, preserving its environment,
  command and mounts. Five-second collection/replay and thirty-second probes remain.
- Backup `/srv/backups/epinews-monitor-z20t-20261024/` includes cold monitoring
  spool/logs, original source/config and rollback image `epinews-backend:before-z20t`.
  Rollback holds monitor only, restores original monitor source/image and recreates
  only that service with explicit production Compose/env/profiles. Preserve current
  spool and send receipts; do not restore an older spool over resumed state.
- Offline network-isolated suite:103 tests,93 passed/10 skipped; final-image focused
  checks7/7. Regression fails on the prior image's unwanted retirement notification.
  Synthetic transports covered dashboard preservation, routine open/recovered
  filtering, legacy queue suppression, provider/Ghost/worker failures, uncertain
  writes and existing Telegram retry/reconciliation. No staging or live test sends.
- All147 previous sent receipts byte-identical and all138 prior incidents retained.
  No pending/noisy alerts before or after. All nine services running, healthy where
  checked, zero restarts;61 other container markers preserved, shared gateway
  PID789541 unchanged.12 live apex/origin checks passed. No historical Telegram
  message deletion, database cleanup, plugin changes, commit or push.
- **Known degradation discovered, not caused by this filter:** cold backup already
  contained canonical collection errors starting00:50Z, last success00:49:56Z.
  Both old/new images fail identical cold-spool admission at batch item39 due to
  page headroom; the batch rolls back without advancing its cursor. Lag at01:12Z
  was1,326.5s. A low local pending count does not establish canonical freshness.
  Admission/compaction recovery is tracked separately as `SehaRadar-h1bv`; no
  capacity/retention/cursor/barrier changes were made in this scoped rollout.
- Detailed evidence: `deployment/monitor_alert_filter_z20t.evidence.json` and
  the protected production backup's test, admission-diagnosis and route logs.

## Unfinished-job cleanup — completed 2026-10-24 (SehaRadar-202l)

User authorized the one-time pending/failed cleanup and explicitly skipped staging.
Frozen cutoff `2026-10-24T00:36:54Z`; committed `00:37:10Z`. All18 formerly failed
jobs had already retired under the deployed preparation limit before the cutoff;
the selected cohort therefore contained36 pending jobs and zero failed jobs.

- Deleted36 jobs,37 associated events,36 source assessments and47 assessment
  attempts. Added36 `(source_id,article_url)` identities to the existing discovery
  baseline (503→539), preserving deduplication without retaining captured content.
- Root-only backup `/srv/backups/epinews-job-cleanup-20261024T003542Z-202l/`
  holds the69,176,530-byte custom PostgreSQL dump, exact ID/row manifests,
  fingerprints, service state and `ROLLBACK.txt`. Archive listing and SHA-256
  recheck passed. Local procedure/evidence:
  `deployment/job_cleanup_202l.py`, `deployment/job_cleanup_202l.evidence.json`.
- Full transaction rollback rehearsal passed before commit. Fingerprints across38
  public tables verified protected tables and noncandidate rows unchanged, including
  865 other jobs (625 complete,204 retired,36 skipped),63,127 other events, all
  stories/delivery/feedback/editorial memory and61 blocked Ghost publications.
  Only the two exact assessment immutability triggers were temporarily disabled;
  original enabled states were restored before commit, all public trigger states
  matched afterward, and foreign-key enforcement remained active.
- Worker/backend/monitor were held and restored on the same containers/images/config.
  All nine services running, healthy where checked, zero restarts;59 other container
  start markers preserved.14 apex/origin route checks passed. Through `00:41:03Z`,
  all36 baseline identities remained present and zero deleted URLs were re-enqueued.
  No forced discovery/provider/article/message test, staging startup, code-behavior
  change, commit or push. First attempt aborted before DML on a monitoring-reference
  type mismatch, restored services, then a fresh backup preceded the successful run.
- Rollback: hold worker/backend/monitor and selectively restore exact frozen rows
  from the dump in FK order, accounting for job insertion-policy triggers and
  preserving sequence high-water marks. Remove only newly inserted baseline keys
  after checking subsequent dependencies. Do not restore the entire dump over
  resumed production; that would overwrite later legitimate writes. Audit JSON
  bytea strings are not a direct restore format; follow backup `ROLLBACK.txt`.
- Future terminal Jev decisions can still appear as pending; queue-state handling
  and any ongoing deletion/retention policy remain separate follow-up work.

## Full main retry/monitoring rollout — deployed 2026-10-24 (SehaRadar-i1ri.1)

User authorized full `eefda77c729118c32b4832bd7c487f2fa76d1093`, including
previously undeployed weekly publication freeze and editorial dictionaries, and
explicitly skipped staging. No commit/push. Parent owns Cloudflare Access/reader;
this server deployment made no Cloudflare changes.

### Backup, source and final runtime

- Initial coherent backup: `/srv/backups/epinews-eefda77-20261024-i1ri/`.
  Access audience was initially unavailable; original containers/images/effective
  Compose and writers were restored, with fresh native polls and 20 live GET/auth
  checks. After the parent supplied Access configuration, a **fresh coherent backup**
  preceded cutover: `/srv/backups/epinews-eefda77-resume-20261023T232848Z/`.
  Both preserve source/dirty/untracked state, private configuration, logical PG/MySQL,
  Ghost content, CD datastore, native profile/SQLite, manifests and rollback tags.
- All 517 tracked source blobs matched the main artifact before deployment notes
  and the cadence fix below. Existing Git metadata remains `ed1f25d`; source was
  installed as a tracked-file artifact, not a reset/pull. Unrelated `502.md` and
  original dirty source survive in place/backups. Do not infer deployed code from
  production `git rev-parse HEAD` alone.
- Final backend/worker/monitor image:
  `sha256:51f36397c04535f853cfc90b0e704c6ff326fc4d3a742099024699e1e31e4d76`.
  All packaged Python/JSON assets match canonical source; relative to `eefda77`,
  only runtime `monitor.py` has the two-line cadence fix below.
- UI: `sha256:d1db40211328f291d4445b4df3cf418e1066556524d35724e3874cc1ff682cd3`.
  CD: `sha256:ab28b53cf0995a896cf8eb23f0391971610d9d5168e44dbd584d6d2e9c0bfa05`.
  Backend dependencies and `editorial.py`/both dictionary assets are packaged and
  verified. The previous surgical db/digest runtime drift is superseded.
- The established `/srv/docker/epinews/fayaalink.compose.yml` permanently carries
  monitoring additions; continue using explicit deployed root/overlay/`.env`,
  profiles `processing` and `monitoring`. Original `.env` bytes and existing
  environment values/storage mappings are preserved. No contained seha-bot cutover.
  Private `monitoring-identity.env` configures the parent-supplied Access audience,
  team `fayaalink.cloudflareaccess.com`, owner `drfayaa@gmail.com`, public origin
  `https://seharadar.com`. `monitoring.env` holds SELECT-only MySQL probe credentials,
  existing editorial bot/chat send-only credentials and bounded probes.
- Persistent state: `/srv/data/epinews/editorial-memory/` and
  `/srv/data/epinews/monitoring/{backend,worker,renderer,spool}/`. Monitor sees
  producer logs read-only; backend/worker/spool use UID10001, CD logs GID10001.
  Dedicated CD Dockerfile installs its logging helper. Memory version17 repaired
  its durable Markdown artifact with no artifact error.

### Live-discovered cadence fix (SehaRadar-i1ri.1.1)

Main's 100-event internal collection/replay batches ran every30 seconds. Live
workers emitted **122 observations/30 seconds**; the cursor fell minutes behind
and generated stale-heartbeat notices despite live threads. Preserve those notices
and delivery identities; they are deployment evidence, not test messages.

Changed only internal canonical collection and spool replay to **5-second** cadence;
external probes remain30 seconds and alert qualification/backoff code is unchanged.
The new offline regression failed at3 dispatches instead of at least13 in66 seconds,
then passed. Complete monitor suite: **100 checks,90 passed/10 environment skips**.
The existing transport test now correlates its target incident independently of
additional collector-outage alerts. Scoped PG dump and cold spool archive were
captured before the image replacement; all31 canonical PG tables matched while
held, and only `monitor.py` differed between the two full-main images.

Live cursor lag fell to **1.1 seconds**, pending events to4, with all nine trusted
worker heartbeats fresh; all nine backlog-driven heartbeat episodes subsequently
recovered through normal evidence. No barriers, incidents or messages were cleared.
Subsequent verification remained current at2.8 seconds of cursor lag,71 fresh pending
events between batches and trusted heartbeat ages around7 seconds, with no collector
errors or missed observations.
Pre-cadence full-main image remains `epinews-backend:eefda77-i1ri`
(`sha256:fad2bb32753eb0a157c43dcb181f401e8447a986dbc35c56a1ffc0db9c746b72`).

### Verification and remaining coverage

- Initial offline441 checks: net322 passed/119 skips after launcher fixture
  `PYTHONPATH` correction. Disposable **network-none, tmpfs PostgreSQL**, with no
  production network/env/data mounts:222 checks, net221 passed/one skip after a
  synthetic key was supplied to one mocked-provider fixture. CD/native22 checks:
  21 passed/one backend-only skip. Real native Python3.14.7/PTB22.8 registration,
  routing and task checks passed. No production SQL test schemas or workflow fixtures.
- Before first writer resume: **all31 canonical PG table fingerprints**, Ghost posts,
  **449 non-log Ghost files**, prior native SQLite rows and private profile config
  matched. Normal processing/monitoring writes advance after resume; this is a
  held-boundary preservation result, not a post-resume frozen-data claim.
- **36 grouped live GET/auth checks** passed: public/origin/internal routes and
  private monitoring shell/assets/API denied anonymous/operator-token/malformed JWT
  requests with no-store. Six public apex/origin monitoring checks redirect to Access.
  Valid-owner browser/session and reader deployment belong to the parent; this
  server agent did not establish an authenticated owner-session acceptance result.
- Nine services running, healthy where checked, zero restarts; worker/native/dashboard
  resumed, shared gateway PID**789541** retained, **46 unrelated running markers**
  preserved. Profile-only reload/reconnect advanced fresh polls1→3→4. Runtime logs
  have no traceback or producer-setup failure. SQLite spool integrity `ok`; PG ingest
  and replay advance. Real incident alerts are enabled; no deliberate live test send.
- Native plugin/helper are installed at current main, but structured native logging
  remains **accepted missing coverage**: import-time `os.environ` does not consume
  Hermes named-profile secret scope. Shared process environment was not changed.
  Top-level monitoring API/worker/native/Telegram/Buffer probes remain unknown where
  unconfigured; worker loop observations are separate. Browser HTTP `/stats` is not
  a render-completion test. Same-host loss detection remains unavailable.

Evidence in the fresh backup: `held-preservation.json`, `live-get-routes.json`,
`verification.json`, `live-followup.json`, `cadence-{diagnosis,applied,images}.json`,
`cadence-{red,green,build}.log`, `cadence-postgres.dump`,
`cadence-monitor-spool.tar`, `cadence-live-followup.json`,
`cadence-drain-verification.json`, module hashes, private runtime logs and manifests.

### Scoped rollback

Hold worker/backend/monitor and only seha-bot/profile dashboard; preserve monitor
spool/logs and every external-send barrier. Restore original installed plugin and
deployed configuration from the backup; retag
`epinews-{backend,ui,changedetection}:before-eefda77-i1ri` to their `:fayaalink` tags,
then recreate only affected app services with explicit Compose/env. Restore previous
canonical files from the initial source snapshot if reverting source too; retain
unrelated work. Serve/reload/reconnect only seha-bot, require fresh successful polls,
then resume previous writers. No shared-gateway restart or database restore is
needed for code rollback; retain additive schema, monitoring state and receipts.
Cloudflare/reader rollback is recorded below.

### Cloudflare reader and Access completion (SehaRadar-i1ri)

- Dedicated Access application `66ac46a6-9caa-4510-9585-9789641b79e7` protects
  `/monitoring` and `/monitoring/*` on both `seharadar.com` and
  `origin.seharadar.com`. Reusable policy `3943bd99-18f9-4e23-8ad5-083108b2bf01`
  allows only `drfayaa@gmail.com`, using the existing GitHub identity provider.
  Origin verification uses the matching audience and Cloudflare signing keys.
- Reader `seharadar-reader` version `823c71ad-715c-4828-a00e-37dec6981bad`
  is deployed at100%, message `eefda77 monitoring passthrough`; deployment ID
  `ddd0b69f-7ca6-4731-84b2-2433fd5d7dcc`. Current `seharadar.com/*` route ID is
  `5bc991c31de349ad907322ee2788d402`. Unassigned Kanban exclusions retain IDs
  `ade48ad81e8548db82432191419e6429` and `3daf888c8cf94725867daccc73b77c48`.
- Reader typecheck,42 tests/1,066 assertions, production build, deployment dry-run,
  lifecycle/load-script self-checks and strict script typecheck passed.30 live checks
  passed public news/weekly/archive/article/media/static/health/auth/private routes.
  Monitoring shell/deep links/assets/API on both hostnames redirect to Access with
  no-store. Docker verification was unavailable because the Mac daemon was stopped;
  equivalent Bun checks passed. Historical reader capacity/visual deferrals remain.
- Browser navigation reached the configured GitHub login. No signed-in owner session
  was available; the user explicitly chose **Leave check pending**. Valid-owner
  end-to-end dashboard acceptance remains unverified, rather than a passed check.
- Prior reader version `297c13df-d924-42e8-bb55-fd0f29fba169` and deployment
  `cd29115e-46e0-4f42-96a3-df7eaf72606d` are the reader-only rollback target.
  Private local evidence and `ROLLBACK.md` are under
  `/var/folders/2q/1rqmfh096px8z_t_bpn660dr0000gn/T/opencode/reader-eefda77/`.
  Restore only that Worker version when required, preserving current route lookup,
  Kanban exclusions, Access protection and the authoritative origin verifier.

## Telegram reply images — deployed 2026-10-22 (SehaRadar-5fe7)

User authorized implementation and deployment, explicitly continuing the staging
skip; no commit/push. A current human group member can reply with a JPEG, PNG or
WebP photo/original image file (maximum 10 MiB decoded) to the successfully accepted
`#source` `.md`/`.txt` document. The image reply needs no `#source`. Native Telegram
membership and same-bot/chat durable document identity are verified by the plugin.
Caption/credit come from saved single-line `Image caption:` / `Image credit:`
document fields. Receipt acceptance does not prove eventual Ghost attachment.

**Target readiness:** read-only production inspection found story **813**, job
**1148**, complete and delivered, with no source image, image attempt, completed
image checkpoint or uncertain image write. Successful supplied-document intake is
**Telegram message 826** (`done`, file identity recorded); earlier message813 is
the URL-only intake and is not the image-reply target. Both provenance rows and
all job/story/publication/event fingerprints remained identical during deployment.
Read-only Ghost Admin GET confirmed the existing target is published with no
feature image, alt or caption.
These current facts supersede the retired/uncaptured checkpoint below. No job was
manually recovered and no existing article was manually edited.

### Backup and exact runtime scope

- Coordinated backup: `/srv/backups/epinews-reply-image-20261022-5fe7/` (private).
  Held worker, backend, seha-bot/profile dashboard, Ghost and ChangeDetection.
  Verified PostgreSQL custom dump/listing, MySQL dump, Ghost content archive,
  profile archive, integrity-checked SQLite backup, affected canonical source,
  installed plugin, deployed private config, runtime hashes and container/gateway
  inventory; immutable backup manifest verified. Ghost/CD resumed with original
  container IDs. Restore databases only as a separately scoped data-recovery task.
- Backend/worker share image
  `sha256:b2176621f5cc5a1765d0d4651cab125e4b8cfc70ae5012382ed38ac32853f1da`.
  Retained rollback tag `epinews-backend:before-reply-image-5fe7` is
  `sha256:786a39a7660b779645ddc65beb4deba556712094fc3768aec82f808be58209c5`.
  Compared all24 Python module hashes: only `fast_track.py`, `publication.py`,
  and `db.py` changed. Prior canonical fast_track/publication matched old runtime.
  Runtime db is **old runtime plus exactly19 additive receipt-DDL lines**; hash
  `4e54dfa8cc895fe7fd8c0d23ee6597fcde512dd41d75d3b781da5a5482bc3e4d`.
  Old `digest.py` remains byte-identical. Full intended canonical db source was
  synced, but its extra `newsletter_digests.first_published_at` initializer was
  not released; the already-existing nullable column remains all NULL.
  Use backup `surgical-build.yml` with explicit production Compose/env, not a full
  canonical build. Its additional build context contains only patched runtime db.
- UI image
  `sha256:b769afd082b77200f4401d98bdbbcb61718ef53b4943101da536399f708a214e`.
  Retained `epinews-ui:before-reply-image-5fe7` is
  `sha256:2137d63d34c2bd7f59337897c06516144ce5c9850d237baf35457f14a3c819e6`.
  Surgical image changes only nginx template: exact
  `/api/telegram/fast-track/image` location accepts14 MiB HTTP bodies; unrelated
  API requests retain128 KiB. Source/runtime comparison proved the only template
  difference is that five-line route; public Content API and query-key access/error
  log redaction remain intact. No public-reader Worker deployment.
- Installed/canonical plugin SHA-256:
  `3908fa4ef77d34512482e89565b950143c29c14424d5589e6e7eb1bcf3c0bd50`.
  PostgreSQL `newsletter_fast_track_images` is append-only; SQLite adds
  `image_intake` and `source_replies`. All prior SQLite table/column values match
  the held backup; integrity `ok`. No rows were replayed or removed.

### Verification and operational result

- Final-image network-none regression: **34 passed**,85 SQL/real-integration checks
  skipped (119 discovered). Then **33 passed**, no skips, with disposable SQL
  schemas against live PostgreSQL while worker/bot were held:17 reply-image checks
  (including four SQL lifecycle/concurrency/replay/initial-and-late-image checks)
  plus16 legacy/source-first image regressions. Ghost/model transports were mocked;
  no live providers, image writes or publication occurred. Original30 public-table
  fingerprints matched after tests and recreation (digest fingerprint omits the
  separately-verified NULL column); new31st receipt table remained empty. No
  `assessment_schema_*` or `publication_test_*` schemas remain. The outer SSH call
  timed out during the combined deployment command; remote tests completed green
  and the post-test preservation snapshot was saved. No duplicate fixture run.
- Native runtime Python3.14.7/PTB22.8: **70 voting +31 source/image plugin tests
  passed**. Offline Hermes discovery/doctor/named-profile tools, real PTB
  first-match source/photo/original-file routing, bounded downloads, replay and
  supervised task reconnect/unload passed. Native import reran with isolated
  `HERMES_HOME`; expected non-profile doctor tool warning and Python SQLite
  ResourceWarnings remain. Named-profile registration separately passed.
- Final UI image network-none nginx fixture: syntax passed;200 KiB,10 MiB decoded
  base64 JSON and exactly14 MiB requests passed;14 MiB+1 returned413. Unrelated API
  128 KiB passed and128 KiB+1 failed413; trailing-slash/suffixed image paths retained
  the default limit. Fixture/container cleaned up. No staging Compose startup.
- **21 live route/auth/validation checks passed**:16 existing public/health/status/
  operator/bot boundaries plus image anonymous401 at public/origin/internal nginx,
  operator credential401, and scoped-bot200 KiB dummy JSON422 through nginx. The
  latter contains no image and is invalid before DB access. This validates the
  larger route without creating a receipt or changing an article.
- Shared Hermes gateway PID **789541** remained intact; idirs stayed connected.
  An attempted reload while seha-bot was held returned `home is not served` without
  side effects. Served only seha-bot, then profile-scoped live reload acknowledged
  `adapters_rewired=2`, then profile-only reconnect bound the updated factory/task.
  Fresh successful announcement polls advanced **0→2→3**, later **36→38→40**.
  Dashboard restored; worker resumed only after polling and preservation checks,
  with identical environment, mounts and persistent Compose configuration.
- All **eight production services** running, healthy where checked, zero restarts;
  no backend/worker traceback. All **44 other running-container markers** retained
  ID/start/restart values (includes existing server smoke containers; none started
  by this task). Only backend/worker/UI recreated; Ghost/CD deliberately stopped
  and started for backup. Ghost posts INSERT data matched held MySQL dump; **413
  non-log Ghost content files** matched archive bytes. Logs naturally advanced.
  Both PostgreSQL and SQLite image receipt queues remain empty. Normal Mac stack
  and smoke Compose untouched. No `shom.md`, real image/article/message submission
  or manual existing-post edit; no commit/push.

`source-first-v1` source/AI behavior is unchanged. `telegram-upload-v1` uses only
the supplied bytes, without AI fallback, and preserves existing feature images,
remnant alt/caption metadata and recorded completed/rejected/uncertain checkpoints.
**Known limit:** a historical native image removal with all image fields NULL and
no recorded backend evidence cannot be distinguished from never having an image;
Ghost's sampled/pruned revision history is not a complete removal ledger. Do not
claim all historical removals are detectable. Human receipt and actual eventual
Ghost association remain unverified until the user sends the reply image.

Evidence in the backup: `surgical-build.yml`, `runtime-{before,after}.json`,
`runtime-db{,-before}.py`, `nginx-before.conf`, `offline-regression.log`,
`isolated-sql.log`, `proxy-check.log`, `plugin-*.log`, `native-registration.log`,
`postgres-{before,after-held}.json`, `protected-{before,after}.json`,
`ghost-preservation.json`, `target-readiness.json`, `image-routes.json`,
`routes-schema.json`, `reload-live.json`, `reconnect-*.json`, `polling.json`,
`verification.json`, manifests and `deployment-helper.py`.

### Code rollback

Hold worker/backend and only seha-bot/profile dashboard. Restore affected canonical
source and installed plugin from backup, retag both retained before-reply-image
images to `epinews-backend:fayaalink` / `epinews-ui:fayaalink`, then recreate only
backend/UI and refresh held worker using the explicit deployed root/overlay/env
files from `/srv/docker/epinews`. Serve seha-bot, profile-only reload/reconnect,
require fresh successful polls, then resume worker with unchanged configuration.
Preserve current PostgreSQL/SQLite state, additive tables and image-write barriers;
do not clear receipts or recreate existing posts. No shared-gateway restart.

## Supplied-text acquisition recovery — deployed 2026-10-22 (SehaRadar-uqnz)

User authorized only this fix/deployment, carrying forward the staging skip.
New Telegram Markdown/text submissions can recover an existing recorded failed or
retired `telegram-acquisition-v1` URL job only without saved capture, generation
attempt/history, story/publication or claim/lease. Intake retains its identity lock
and locks the job row against worker claims; stale workers remain token-fenced.
Recovery saves supplied text/title/capture timestamps, switches to pending
generation and clears the current error, preserving provenance, acquisition
counters/failure code and append-only history. Identical-text replay is idempotent;
captured/generated/delivered/uncertain identities cannot be overwritten.

- Backup: `/srv/backups/epinews-supplied-recovery-20261022-uqnz/`. Retained image
  `epinews-backend:before-recovery-uqnz` is
  `sha256:9d397d3b1e62ae4fad8846b36f577ac762ca5e749777a388a39770051d156e28`.
  Includes original canonical source/docs/tests, runtime hashes, deployed private
  config, verified PostgreSQL custom dump/listing, online SQLite backup with
  integrity `ok`, plugin copy, container/gateway inventory and verified manifest.
  Worker was held; backend/bot stayed active. This is a scoped backup, not a
  coordinated Ghost/MySQL/content snapshot.
- Surgical build from that retained image copies **only `fast_track.py`**.
  Backend/worker now share
  `sha256:786a39a7660b779645ddc65beb4deba556712094fc3768aec82f808be58209c5`;
  all 24 runtime hashes compared, only this module changed, matching canonical
  SHA-256 `822ec3a1474b87b2104deb0168a122335d17cd27f0ab95133b972d3812090e65`.
  Prior runtime `db.py`/`digest.py` are preserved; the additive digest column
  remains all NULL. Use the backup's `surgical-build.yml`, not a full build.
- Tests first reproduced 409 on safe recovery. Final **12 focused checks passed**
  against the candidate and deployed image: eight disposable-schema SQL checks
  plus four validation/mocked-worker checks. Coverage includes failed/retired
  recovery through mocked generation without fetching, preserved history,
  unsafe states/no changes, concurrent claim/intake, stale-token fencing,
  idempotent replay, auth and existing supplied-capture/publication behavior.
  All **30 public-table fingerprints matched** across isolated checks and service
  recreation before worker resume; no test schemas remain. No staging started,
  full application suite or live provider/publication test was run.
- Job **1148 remains retired, uncaptured and unchanged**, including its two events
  and intake identity; no story/publication exists. PostgreSQL and SQLite protected
  before/after fingerprints match. The **one rejected `source_intake` row remains
  rejected and unchanged**; plugin polling selects only downloading/pending/accepted
  rows. New Telegram message identity is required; old attachment rows were not
  replayed. No `shom.md`, manual job recovery, test article or test message submitted.
- Only backend/worker recreated; worker resumed with identical environment and
  persistent Compose configuration. Plugin bytes and shared gateway PID **789541**
  are unchanged; no bot reload/reconnect. Fresh successful announcement polls
  advanced **19 → 21 → 23**. Sixteen live public/health/status/auth checks passed;
  eight production services running, healthy where checked, zero restarts and no
  backend/worker traceback.
- **Inventory exception:** 45 of 48 unrelated running-container markers were
  preserved. Caddy and original cloudflared retained IDs but started again at
  `16:42:06Z` / `16:42:07Z`; original `jabocr-jabocr-1` was no longer running at
  final inspection. These changes occurred during the task; no deployment command
  targeted them. Do not claim blanket unrelated-marker preservation. Public route
  checks passed after those changes. See `verification.json` for exact markers.

Evidence: backup `red.log`, `candidate.log`, `green.log`, `public-before-tests.json`,
`protected-{before,after}.json`, `runtime-{before,after}.json`, `routes.json`,
`polling.json`, `verification.json` and `deployment-helper.py`. Canonical source and
focused tests synced only for this fix; docs prepended preserving existing text.
No commit/push. User can now resend the `.md`/`.txt` as a **fresh message with
`#source`**; human receipt/generation/publication is not live-verified here.

Rollback: hold worker, restore the backed-up canonical `fast_track.py`, retag
`epinews-backend:before-recovery-uqnz` to `epinews-backend:fayaalink`, recreate only
backend/worker using explicit deployed Compose/env and resume worker. Preserve
current database/SQLite state; do not replay rejected rows or restore databases
to roll back code. No plugin change or reload is needed.

## Telegram attachment intake — deployed 2026-10-22 (SehaRadar-nt6z)

User authorized production deployment of source-complete `SehaRadar-ffok` and
explicitly skipped staging. New human `#source` document captions accept bounded
UTF-8 `.md`/`.txt` source text through the existing fast-track identity. Supplied
text is saved verbatim without remote acquisition; conflicting existing captures
return 409. Image metadata remains text. No live test article or message was sent.

- Verified held-writer backup: `/srv/backups/epinews-attachments-20261022-nt6z/`.
  Includes affected canonical files, installed plugin, full held bot profile,
  integrity-checked SQLite, PostgreSQL custom dump/archive listing, deployed
  configuration and checksummed manifest. Only backend/worker, seha-bot and its
  dashboard were held; Ghost, ChangeDetection and other services stayed running.
  This is a scoped PostgreSQL/plugin backup, not a Ghost/MySQL/content snapshot.
- Backend/worker share image
  `sha256:9d397d3b1e62ae4fad8846b36f577ac762ca5e749777a388a39770051d156e28`.
  All 24 runtime module hashes were compared: **only `fast_track.py` differs**
  from the retained production image. Its SHA-256 is
  `e71a7169869f79c8855f628372a004f2e9c00e32d44248b7ebbf56ded63b117d`.
  Canonical/installed plugin SHA-256 is
  `fc9fb14f0a87244b631f6fcf2a3f820d598cf9b1d3fc787ba9ffe30b06061d96`.
- **Build-scope finding:** the standard canonical build contained previously
  undeployed `db.py`/`digest.py` changes. Backend startup added nullable
  `newsletter_digests.first_published_at`; preservation checks caught this before
  any worker/bot resume. All original digest fields match the dump and the new
  column remains NULL. Retained the harmless additive column; deployed a surgical
  image FROM `epinews-backend:before-attachments-nt6z` copying only canonical
  `fast_track.py`. Build used `/srv/docker/epinews`, explicit deployed Compose/env,
  processing profile and the canonical source context; exact additional build
  override is `surgical-build.yml` in the backup. Future full builds must inventory
  canonical/runtime drift rather than implicitly releasing those other modules.
- Nine focused built-image tests passed, including five disposable-schema SQL
  checks and all four validation checks. All 30 production table fingerprints
  matched while held (accounting explicitly for the new NULL digest column);
  no test schemas remain. Native Python 3.14.7/PTB 22.8: 70 voting plus 18 attachment
  tests passed, and real offline doctor/PluginManager/dispatch/download/task
  lifecycle checks passed. The fixture now explicitly creates its temporary named
  profile for current Hermes. Python SQLite ResourceWarnings were observed;
  doctor's non-profile tool warning is expected and named-profile registration
  was separately asserted. Full application suite/staging was not run.
- Native profile-only reload was acknowledged (`adapters_rewired=2`), followed by
  seha-only reconnect to bind the refreshed factory/task. Shared gateway PID
  **789541** and idirs remained intact. Fresh successful announcement-poll counts
  increased **17 → 18 → 20** across observations. SQLite's three additive attachment
  columns exist, integrity is `ok`, and every prior table/column value is preserved.
- Worker resumed with environment identical to its prior container. All eight app
  services run, healthy where checked, zero restarts. All **48** other running
  container IDs/start times/restart counters were preserved. Sixteen live HTTP/
  credential checks passed, including public news/weekly/archive/Ghost, health,
  old/v1 status, operator/bot separation and wrong-chat denial. No backend/worker
  traceback. Actual human attachment receipt, live generation/publication and
  notification delivery remain untested. No commit/push; `shom.md` was not deployed.

Rollback: hold affected writers/profile, restore backed-up `fast_track.py` and
installed plugin, retag `epinews-backend:before-attachments-nt6z` as the deployed
backend image and recreate only backend/worker with explicit Compose/env. Use
profile-scoped reload/reconnect; preserve current PostgreSQL/SQLite identities,
additive columns and send barriers. Do not restore old databases merely to roll
back code. Evidence: `verification.json`, `routes-schema.json`, `bot-polling.json`,
`*-hashes.json`, `postgres-*.json` and focused/native logs in the backup.

## Cloudflare tunnel outage recovered — 2026-10-22 (SehaRadar-ziej)

User authorized checking Fayaalink and restoring the tunnel. Cloudflare reported
`fayaa92-tunnel` (`b7e1266e-5289-4ccd-8687-0bad03ed37c1`) disconnected since
10:40:35 UTC; origin returned 1033 and the public reader returned 503. Application
services were healthy. The original `cloudflared` container repeatedly timed out
over QUIC; restarting it did not recover connectivity. Host IPv4 TCP probes to
the global and US tunnel endpoints returned `No route to host`, while host IPv6
TCP probes to both global endpoint ranges succeeded. The Docker bridge had no
IPv6 route. The cause of the IPv4 network-path failure remains unresolved.

At 15:07:59 UTC, supplemental container `cloudflared-ipv6-recovery` connected on
the same tunnel using the original image ID, host networking, `--edge-ip-version
6 --protocol http2`, read-only `/srv/data/cloudflared` credentials/config mount,
and `--restart unless-stopped`. Metrics listen only on `127.0.0.1:20242`.
Existing ingress is preserved through extra hosts `caddy:127.0.0.1` and
`postgres17:172.18.0.30`; **refresh the latter if PostgreSQL's container IP changes**.
The original connector remains running with its existing Compose configuration.
No DNS, Worker, ingress, application or database changes were needed.

Cloudflare and local readiness reported four healthy connections. Public news,
weekly/latest/archive, Ghost, origin/app health and shared AiNews returned 200;
root returned 301, unauthenticated sources 401, retired workspace 410 and Kanban
its expected login redirect. Eight EpiNews services remained running, healthy
where checked. Follow-up `SehaRadar-pgpj` tracks IPv4 repair and recovery removal.
After the original connector is healthy, remove the workaround with
`docker stop cloudflared-ipv6-recovery && docker rm cloudflared-ipv6-recovery`.
Removing it before another connector is healthy restores the outage.

## Article duplicate excerpt — deployed 2026-10-22 (SehaRadar-vigu)

User authorized commit/push/deployment and skipped staging. Commit `a2309a3`
on `main` removes the public article header excerpt, preserving home/news brief
previews, headline, image captions and body. Reader tests passed: 40 tests / 777
assertions; TypeScript, production build and Wrangler dry-run passed.
Worker `seharadar-reader` version `297c13df-d924-42e8-bb55-fd0f29fba169`
is active at 100%, deployment message `a2309a3`.

Live HTML checks passed for five current news articles: no header excerpt,
one body container, headline before image (when present), body after image.
Home redirect, news previews, a saved image, weekly and health returned expected
responses. Backend anonymous access remains 401, Ghost Admin API 403, RSS 404,
retired workspace 410. Initial Admin API check expected 401; corrected to native
Ghost's observed 403 denial. No desktop/mobile visual inspection was performed.

Both unassigned Kanban exclusions remain unchanged. Current reader route is
`1a81ed0a9f1c4482b8f40bc8883b05db`; look up the route again before rollback.
Previous Worker version is `2338c7d5-5d34-4e6d-a9c6-367d49d567e5`.
Only the Cloudflare reader was deployed; origin services and data were not changed.

## Cloudflare reader merged and redeployed — 2026-10-22 (SehaRadar-8siq.7)

Committed reader as `649f1ff`, merged/pushed `main` at `1eb0c19`, preserving
`PhysicalChangesv2`. Production canonical checkout fast-forwarded to `1eb0c19`;
its prior manually deployed files were retained in a named Git stash.
Docker typecheck, 39 Bun tests/772 assertions, Ghost route-boundary check and
production build passed. Redeployed Worker version
`2338c7d5-5d34-4e6d-a9c6-367d49d567e5` with deployment message `1eb0c19`.
Live public/article/media/API/auth/CD/Kanban/status/log-privacy checks passed;
eight EpiNews services remain running, healthy where checked. No origin service
recreation was needed. Capacity and deferred acceptance checks remain unresolved.
Evidence: worktree `public-web/evidence/release-main-1eb0c19-verify.json`.

Wrangler recreated the reader route as `3944951aeb934781824e0d4adf2ce0cb`.
For rollback, always look up the current route matching **`seharadar.com/*` and
script `seharadar-reader`**, then delete only that route. Keep both unassigned
Kanban exclusions. Route IDs from earlier deployments below are historical.

## Cloudflare public reader — deployed 2026-10-22 (SehaRadar-8siq.6)

User explicitly authorized production and skipping further staging. Reused the
existing `public-web/` reader; the only new reader-source edit adds its production
route. Worker `seharadar-reader`, version `0a6fbd91-e81e-4d38-aaeb-bcd3c8067ddd`,
serves `seharadar.com/*` (route `870d59f29ac94f75af556ed9ce86a3fb`). Unassigned
`seharadar.com/kanban` and `seharadar.com/kanban/*` routes preserve the existing
Hermes dashboard; retain these exclusions on future deployments.

`origin.seharadar.com` uses the existing tunnel/Caddy/UI path. Added its proxied
CNAME, exact tunnel ingress and Caddy host matcher. Deployed existing nginx and
weekly-access Content API/log-redaction changes, persisted Ghost
`logging__level=warn`; Ghost canonical URL remains `https://seharadar.com`.
Only UI was rebuilt; Ghost reused its existing image. Backend/worker/CD were
held for backup and resumed on their existing containers. Shared Caddy/tunnel
were restarted; all 42 unrelated running container IDs/start times were preserved.
Eight EpiNews services running, healthy where checked, zero restarts.

Coordinated held-writer PostgreSQL/MySQL/Ghost-content/CD/config backup:
`/srv/backups/epinews-cloudflare-reader-20261022/`; PostgreSQL archive listing and
MySQL dump completion verified. Prior UI image layers were missing: retained its
running filesystem as `epinews-ui:before-cloudflare-20261022`; Ghost rollback tag
is `epinews-ghost:before-cloudflare-20261022`. Numbered config copies map through
`files.json`. Canonical reader source is retained under
`/srv/apps/source/SehaRadar/public-web` and the Mac Cloudflare worktree.

Docker typecheck, 39 Bun tests/772 assertions and production build passed.
Live checks passed: root redirect, news/pagination, weekly/latest/archive,
published article/title/image, Content API (54 published posts at verification),
Ghost entry/Admin API denial, backend health/auth, CD login redirect, Kanban
login redirect, retired 410, RSS/missing 404 and no-store dynamic responses.
UI/Ghost checked logs contain zero literal Content keys/query-key access lines.
Evidence: worktree `public-web/evidence/release-verify-20261022.json` and remote
backup `verification.json`. Capacity failure, final visual inspection and actual
authenticated login/upload/Telegram/WebSocket round trips remain unverified.

**Reader rollback:** delete only Worker route
`870d59f29ac94f75af556ed9ce86a3fb` in zone
`d7b401e26a9a4dd05c2d0bffa8d5eb67`; apex DNS still points to the existing tunnel,
restoring the prior Ghost reader. Keep the Kanban exclusions and approved Content
API access. No database restore, publication replay or queue changes are needed.

## Classifier configuration retirement — deployed 2026-10-21 (SehaRadar-0du)

User authorized removing the retired classifier configuration and separately
approved including Ghost recreation because it inherited the shared environment.
`RELEVANCE_FILTER_URL`, `RELEVANCE_FILTER_API_KEY`, `RELEVANCE_SKIP_CONFIDENCE`
and `CLASSIFY_API_KEY` are absent from active production environment/Compose
configuration and every EpiNews container. The root Compose classifier defaults
were removed from both deployed and repository-source copies. Jev
`source-editorial-v1` remains the active gate; legacy compatibility code and saved
evidence are retained, not active classifier configuration.

- Configuration rollback copies and private pre-change container/configuration
  evidence: `/srv/backups/epinews-classifier-retirement-20261021-083310/`.
  An earlier preflight copy is retained at the same prefix ending `083211`.
  These are configuration-only backups, not coordinated database/content backups.
- Backend/worker/Ghost recreated with explicit deployed root/overlay Compose and
  private `.env`, without build/pull. Each retained its image, mounts and exact
  environment except removed classifier keys. Backend/worker image remains
  `sha256:2547436e7e13a3f11a6a07e2e23e6759685dc60e44a3bbb53b63eaa860a2f8ed`.
- Backend/Ghost healthy, worker running, zero affected restarts; all 46 unrelated
  running container IDs/start times preserved. Jev enabled on `jev-1.13.0`,
  source-policy activation unchanged at `2026-10-19T19:32:55.478912Z`.
- Isolated smoke Compose validation and 69 built-image source-policy tests passed.
  Full suite not rerun. Ten production checks passed: root 301, health/news/weekly/
  Ghost 200, anonymous stories 401, retired workspace 410, RSS/Content API 404,
  and admin 308 to `/ghost/`. The initial admin assertion expected 301; the
  subsequent check confirmed the correct permanent redirect target.
- Rollback: use private `files.json` to map numbered backup copies to original
  paths, validate the restored explicit Compose configuration, then recreate only
  backend/worker/Ghost on retained images. This would restore retired settings;
  do so only if a diagnosed regression requires it. No job retirement, live test
  publication/message, commit or push. Normal Mac untouched; smoke worker Created.

## Buffer queue eligibility — deployed 2026-10-21 (SehaRadar-5jm)

User authorized preserving and permanently excluding the fixed 61 blocked,
never-delivered historical identities, and preventing recurring checks of new
undelivered publication intents. Only their Buffer status/reason changed to
`excluded/legacy_undelivered`; captures, jobs, generated snapshots, publication
blocks and assessment history remain. The exact-ID helper and fingerprints are
documented in `BUFFER.md`; no schema/configuration/policy reset or backfill.

- Verified coordinated backup:
  `/srv/backups/epinews-buffer-eligibility-20261021-0358/`, including PostgreSQL,
  MySQL, Ghost content, ChangeDetection, original changed source/configuration,
  private environment and checksummed manifest. `cohort-exclusion.json` records
  all 61 updates and equal before/after fingerprints; `verification.json` records
  service markers and ten successful public/auth/privacy route checks.
- Built-image 73 focused regressions and actual smoke Ghost publication/image/
  recovery flows passed with synthetic Buffer. Full suite not rerun. Production
  backend/worker recreated on shared image
  `sha256:2547436e7e13a3f11a6a07e2e23e6759685dc60e44a3bbb53b63eaa860a2f8ed`;
  runtime module SHA-256 `4d35c39da2f13e29c78f2f8faf1a3e3913a7210ec08f40fe29d744e76b7388a7`
  matches tested source. Ghost/ChangeDetection were held for backup and resumed
  with their original IDs; shared Hermes gateway/plugin remained untouched.
- Eight services running/healthy where checked, zero restarts; 54 successful
  native announcement polls observed and no backend/worker traceback. All 46
  unrelated running container markers preserved. The 61 exclusions survived
  service recreation and a subsequent worker cycle with unchanged attempts/check
  timestamps; zero active undelivered records. Activation remains
  `2026-10-21T02:21:02Z`, 49 public/474 missing exclusions and story794 sent remain.
- Rollback: restore the backed-up module and retained
  `epinews-backend:before-buffer-5jm` image using the explicit deployed Compose
  files; keep all cohort exclusions and delivery identities. No commit/push or
  live test post/message. Normal Mac untouched; smoke worker held.

## News image row fill — deployed 2026-10-21 (SehaRadar-gox)

User authorized merge, commit, push and deployment of the verified
`fix/news-image-fill` worktree. Fix commit `a71c436`, merged/pushed as `0594bc7`.
Scoped news thumbnails use `height: auto; align-self: stretch` to fill their row's
content height; `object-fit: cover` preserves image proportions through cropping.

- Artifact-only rollback backup:
  `/srv/backups/epinews-news-image-fill-20261021-034445/` contains original source
  and installed templates, complete persistent-theme tar, container/config/theme
  fingerprints and `verification.json`. This is not a database snapshot.
- Production source fast-forwarded, persistent exported `news.hbs` synchronized,
  and only Ghost restarted using explicit deployed Compose/environment files.
  Only `news.hbs` changed among 114 persistent-theme files. Source, persistent and
  installed template SHA-256:
  `9567ae717579640ae36840c0ef0300de4705e4454ae0055111a4e38fff8b4f4c`.
- Live browser checks passed news pages 1/2, weekly and archive at 1440/390/320px:
  12 route/viewport checks, 60 decoded news-image observations filling the exact
  content height, retained 160/96px widths, RTL/navigation and no overflow.
  These are DOM measurements; screenshot capture remained unavailable in smoke.
- Native Ghost template regression checks passed; persistent-theme gscan passed
  all 160 rules. Twelve HTTP checks passed public health/pages/Ghost, denied
  feeds/sitemap/Content API, retired staff routes and anonymous stories access.
- All eight production services running/healthy where checked, zero restart
  counters; 49 other running containers retained IDs/start times. Configuration
  fingerprints unchanged; worker remained running.

Rollback: extract only `edition-epinews-ea97608/news.hbs` from the backup's
`persistent-theme.tar` into `/srv/docker/epinews/production-theme`, restore its
`weekly-news.hbs` to source, and restart only Ghost with the explicit deployed
Compose files. Preserve the current databases and delivery markers.

## Buffer X — production verified and live share confirmed, 2026-10-21 (SehaRadar-h3u)

User authorized completing Buffer plus pending implemented changes, selected the
latest published article for a real X check, and waived a new backup. Production
was already on `aef6a19`; all 24 backend modules matched source. Backend/worker
image `sha256:de7d1660b64886e0cb9e6b17bd918c7e3d41c3fcfd6f7b821513ca1383d1cc26`
was running with Buffer, publication-timestamp fixes and SoloeJev present. No
rebuild/recreation or worker/bot restart was needed or performed in this session.
SoloeJev's existing boundary is `2026-10-19T19:32:55.478912Z`; its historical
live-model/human-comparison prerequisite was not independently established here.

Buffer activation `2026-10-21T02:21:02Z` froze connected X channel
`6ad7d384778b240e2f6f7a9a`. Preserved baseline: 49 public exclusions, 474 missing
historical exclusions, 61 awaiting public news. Explicit one-shot live check shared
latest public managed story **792** (job 1088/Ghost `6ad80c614b695100011bd608`),
using its current headline, PNG and canonical link. Existing event ledger records
the committed payload/barrier and Buffer ID **`6ad83132db7d8198214272d9`**, confirmed
**sent** on create and readback. A repeated invocation reconciled without resend;
channel listing contains exactly one post. Public browser verification confirmed
headline/link/image at <https://x.com/SehaRadar/status/2112747676693406202>.
Normal outbox, activation, Ghost article and timestamps were not modified.

All **67** focused smoke tests passed. Ten production route checks passed;
all eight app services run, healthy where checked, zero restarts. All **50** prior
running container markers are unchanged. Runtime evidence:
`/srv/docker/epinews/buffer-x-live-check-20261021-services-{before,after}.json`;
append-only `newsletter_events` IDs **59691–59694**. No new backup/commit/push.
See [Buffer operations and full evidence](BUFFER.md).

## Telegram acquisition — deployed 2026-10-20 (SehaRadar-cus)

User authorized merge, commit, push and deployment of `SehaRadar-ten`.
`79fd4d1` was fast-forwarded into `main`, pushed and pulled on canonical production
source. Only backend, worker and ChangeDetection were rebuilt/recreated; Ghost
was stopped/started with its original container for the coordinated backup.
The installed native `seha-voting` plugin matches source. Worker and bot resumed
with their original configuration. No production job recovery or test publication
was performed; **1021/1022 remain retired with NULL acquisition policy**.

- Verified coordinated backup: `/srv/backups/epinews-acquisition-20261020-0952`.
  It contains PostgreSQL custom dump, MySQL SQL, Ghost/CD content, source and
  deployed configuration, complete held bot profile/SQLite, checksums and runtime
  evidence. All **27 existing PostgreSQL tables**, Ghost content/settings, voting
  SQLite tables and configuration fingerprints matched before writers resumed.
  New acquisition policy/recovery inventory started empty; no legacy relabeling.
- Backend/worker image: `sha256:ec4ce3b9df4d59f6fb28e825dec80803f26ca5ff429a619a62362fd827e75a2b`.
  ChangeDetection image: `sha256:b48a1283d391f4aec6e4ccb5ed7ddd2b255e2114a5bcf77ceb2a545335f74901`.
  Canonical/runtime module and installed plugin hashes match. Affected services
  have zero restarts; all eight production services are running, healthy where
  health checks exist. Worker startup has no traceback.
- Native Hermes currently multiplexes **default/idirs/seha-bot** in gateway PID
  **1694995**. Used parked marker plus native `unserve-profile`/`serve-profile`
  control-socket operations for seha-bot, then acknowledged profile-scoped plugin
  reload (`adapters_rewired=2`). That acknowledgement alone did not restore the
  poll task; a further seha-only stop/start bound the refreshed cached plugin and
  restored continuous polling. Require fresh backend polling evidence after reload,
  not just the adapter count. Shared gateway PID and all **46 unrelated running
  container IDs/start times** stayed unchanged. The seha-only dashboard was held
  for full-profile backup and restored. Do not use a shared-gateway restart for
  future seha-only operations. The CLI lifecycle helper incorrectly classified
  the shared PID as a standalone profile PID; direct native socket control avoided
  that fallback. Serving was confirmed from gateway state after a pending reply.
- Offline native validation passed using recorded Python **3.14.7**, PTB **22.8**:
  doctor, profile inference, scoped tool, real PluginManager/factory, `/stats` and
  source text/caption routing, SQLite intake, supervised reconnect and unload.
  The historical fixture was adapted in memory for the existing `/stats` handler
  and synthetic credential; network was blocked and storage temporary. Evidence:
  `native-validation.{json,log}`. No Hermes wrapper preparation/update was invoked.
- Read-only live checks passed old/v1 negotiated status for five existing items,
  operator/bot credential separation, wrong-group denial and additive schema.
  **Nine fresh** announcement polls returned 200 after the final scoped reconnect
  (10:13:10–10:13:38 UTC); earlier six polls alone did not prove continued polling.
  Public health/news/weekly/Ghost returned 200; anonymous jobs 401, RSS/sitemap/
  Content API 404, retired staff workspace 410. Live human receipt/provider quality
  remains untested. The terminal-notification re-arm limitation below still applies.

Backup preparation encountered missing old CD image-layer metadata and restricted
datastore file permissions. No incomplete archive was accepted: completed backup
uses privileged read-only tar streams and archive/dump validation. Prior backend
image is tagged `epinews-backend:before-acquisition-20261020`; the old CD image
could not be tagged or committed, so rollback must rebuild it from backed-up source
and Dockerfile. `renderer-before.py` separately preserves its actual runtime module.
Partial preflight directories `...-0939`, `...-0944`, `...-0948` are not completed
backups. Preserve current delivery/recovery barriers on rollback; leave additive
schema intact. Detailed held/final evidence is in `verification-{held,final}.json`.
Mac smoke and normal local stacks remain stopped.

## Telegram acquisition — source/smoke acceptance, 2026-10-20 (SehaRadar-ten.7)

This is not a deployment or production recovery authorization. Shared source:
`.worktrees/telegram-acquisition`. New manual jobs freeze
`telegram-acquisition-v1`; legacy identities/policies/captures/delivery markers
remain intact. Historical production **1021/1022 are ineligible and have not been
migrated or recovered**. Production correlation has not been established.

Rollout, when separately requested:

1. Inventory actual deployed policies, acquisition state and delivery barriers;
   record runtime/configuration and unrelated-container markers. Hold the intended
   writers and coherently preserve PostgreSQL, MySQL/Ghost content and the native
   profile's entire SQLite database/WAL state according to the existing backup
   procedure. Do not reset historical jobs.
2. Build from `/srv/apps/source/SehaRadar`, operate from `/srv/docker/epinews`
   with explicit deployed root/overlay Compose files and private `.env`.
   Update ChangeDetection renderer and matching backend/held-worker image first;
   verify additive schema, frozen prospective policy and negotiated status.
3. Update the real native Hermes profile plugin after backend availability.
   Both intake and status negotiate `?acquisition_version=1`; old clients keep
   their original response shape. Preserve tokens, bot/chat bindings and all
   SQLite intake/reply/uncertain-send barriers. Validate native plugin loading,
   public health/privacy and held-worker image parity before authorized resume.
4. Inspect affected jobs independently. Deployment alone does not authorize a
   recovery request. The operator route requires `APP_TOKEN`, not the bot token:
   **POST `/api/jobs/{id}/acquisition/retry`**, JSON `{"request_id":"<UUID>"}`;
   CLI: `python -m newsletter.operator acquisition-retry JOB_ID --request-id UUID`.
   Only eligible terminal acquisition-only failures can receive a fresh cycle.
   Same-request replay is idempotent; no legacy migration or capture/generation/
   publication reset is performed. See `OPERATORS.md` for eligibility.

Each acquisition cycle permits **three attempts**, retry delays **30/120 seconds**;
acquisition never spends generation attempts. Once captured, **two generation
attempts** retain their separate 30-second retry and reuse saved evidence.
Terminal restrictions may stop acquisition before its third attempt.

**Known notification gap:** backend recovery does not re-arm terminal native plugin
rows. Manual, separately authorized exact-identity `source_intake` re-arm preserves
saved result/reply barriers and polls with GET only; automatic post-recovery
notification is not implemented. A new human submission observes the existing
backend identity rather than recreating it.

Diagnosis: SABA actual HTTP 200 with `h5`/bare-body markup exposed the fixed
extraction-root defect. Final built-image live rendering used the browser and
returned title length **53**, text length **918**, publication date **null**.
BeaconBio HTTP 200 is a hydrated shell; the exact report API responds **402**,
confirmed as `access_restricted`, with no report adapter. Historical production
browser-session errors remain **unresolved**; no production correlation exists.

### Isolated acceptance procedure / execution evidence

Coordinator owns Compose startup/recreation/shutdown. Retained evidence is
`epinews-smoke-acquisition-20261020`; worker is **Created/held**. Coordinator will
stop all smoke services at completion. Normal local `epinews` remains stopped.
The checked-in `compose.acquisition.yml` replaces the temporary
`ten-smoke.compose.yml`, resets inherited backend/worker/Ghost `env_file` entries,
and uses ports **19081/19501**, avoiding unrelated AiNews smoke.

Reproduce against prepared isolated services, from this worktree root:

```sh
export SMOKE_VOLUME_PREFIX=epinews-smoke-acquisition-20261020
acquisition_smoke() {
  docker compose -p epinews-smoke \
    -f docker-compose.yml -f tests/newsletter/compose.smoke.yml \
    -f tests/newsletter/compose.fast-track.yml -f tests/newsletter/compose.acquisition.yml "$@"
}
acquisition_smoke run --rm --no-deps -v "$PWD:/workspace:ro" \
  --entrypoint sh backend -c 'unset ASSESSMENT_ENABLED; export PYTHONPATH=/workspace/tests/newsletter:/app; TEST_DATABASE_URL="$DATABASE_URL" python -m unittest discover -s /workspace/tests/newsletter -p "test_*.py" -v'
acquisition_smoke run --rm --no-deps -v "$PWD:/workspace:ro" \
  -v "$PWD/deployment:/deployment:ro" --entrypoint sh backend \
  -c 'PYTHONPATH=/workspace/tests/newsletter:/app python /workspace/tests/newsletter/check_acquisition_real.py verify'
```

The `/workspace` root mount and exported `PYTHONPATH` are essential for subprocess
test imports. E2E also needs `/deployment`. `verify` requires fresh acceptance
state; retained evidence uses `persistence-save`/`persistence-check` instead.
For a fresh run, replace `verify` with `persistence-save`, have the coordinator
recreate the retained services, then run `persistence-check` using the same command.
Public/UI: `http://localhost:19081`; ChangeDetection: `http://localhost:19501`.

Recorded execution (including coordinator-supplied final evidence):

- Final built-backend suite: **598 tests in 137.501s, 3 skipped**. All new checks
  passed. **Nine pre-existing date failure assertions across seven methods** were
  reproduced on unchanged main source mounted at `/app/newsletter` in isolated
  smoke; the full suite remains non-green.
- Renderer hard-deadline follow-up completed; ChangeDetection rebuilt. Real
  subprocess TERM/KILL/reap, cancellation-guard and Unicode checks passed.
- E2E `verify` passed: three acquisition failures with 30/120-second scheduling
  and no generation spend; authenticated idempotent recovery; real saved capture
  before generation; two generation attempts reusing it; concurrent workers and
  delivery; repeated URLs; **exactly one real public Ghost post**. PostgreSQL,
  renderer and the native plugin class/SQLite were real; model and Telegram
  transport were synthetic. Terminal notification gap and scoped GET-only
  manual re-arm were explicitly verified.
- Exact `persistence-check` **passed after force recreation of PostgreSQL, MySQL,
  Ghost, ChangeDetection, backend and UI, plus held-worker refresh**. Acquisition/
  recovery fields, events, Ghost identity/content and all plugin SQLite table
  snapshots were preserved; completed/recovery replay did not mutate state.
- No new live human Telegram receipt or actual Hermes doctor validation was run.
  No production deployment/recovery or historical browser-session correlation.

## Public news title hierarchy — deployed 2026-10-19 (SehaRadar-n55)

User-authorized focused typography follow-up, limited to `/news/` and its
pagination. Titles now use **24px / 700 / 36px line-height**, or **21px / 700 /
31.5px** at ≤575px. Briefs remain **16px / 400 / 1.65**. Existing font family,
colours, full wrapping, RTL, thumbnails, date, body-200-plus-`...` and labelled
article links are preserved. No shared loop, global CSS, archive or weekly change.
Only scoped weights use `!important`: the existing branding `body, body *` rule
forces 600 with `!important`. The first live computed-style assertion caught that
override; scoped correction passed the complete rerun. An immediate post-restart
browser run encountered startup/not-ready rendering; checks were rerun after
public health returned 200 and Ghost reported healthy, without changing security.

Artifact backup/evidence: `/srv/backups/epinews-news-titles-20261019/` contains
pre-change source/tests/docs, complete persistent-theme tar, installed `news.hbs`,
container markers, `browser-results.json`, `verification.json`, and visually
inspected `news-preview-{1440,390,320}.png`. This is not a database snapshot:
no editorial/data writes were performed. Existing uncommitted preview/thumbnail
work was preserved; no commit/push, provider call, test publication or smoke startup.

Execution from repository root (restart uses canonical explicit deployed files):

```sh
docker exec -i -w /var/lib/ghost/current epinews-ghost-1 node < tests/newsletter/check_news_thumbnails.cjs
cp deployment/weekly-news.hbs /srv/docker/epinews/production-theme/edition-epinews-ea97608/news.hbs
docker compose --env-file /srv/docker/epinews/.env -f /srv/docker/epinews/docker-compose.yml -f /srv/docker/epinews/fayaalink.compose.yml restart ghost
curl -fsS https://seharadar.com/health
docker inspect epinews-ghost-1 --format '{{.State.Health.Status}}'
node tests/newsletter/check_news_previews_browser.mjs /srv/backups/epinews-news-titles-20261019
python3 /tmp/opencode/verify-news-titles.py
docker exec -w /var/lib/ghost/current epinews-ghost-1 node -e "require('gscan').check('/opt/production-theme/edition-epinews-ea97608',{checkVersion:'v6'}).then(r=>{console.log(JSON.stringify({passed:r.results.pass.length,fail:r.results.fail}));if(Object.keys(r.results.fail).length)process.exitCode=1})"
git diff --check
```

Final outcomes:
- Template regressions passed: four feed settings, saved/missing image, escaping,
  empty state, pagination, seven native body fixtures, scoped typography/semantics.
- Actual Chrome: **12 route/viewport checks** (news pages 1/2, weekly, archive ×
  1440/390/320). All 60 news-row observations have the expected computed title and
  brief sizes/weights; no clipped/clamped titles, no horizontal overflow, RTL,
  labelled H2/article links, decoded 160/96px images and navigation preserved.
  Twenty public previews matched saved published-only MySQL plaintext exactly,
  and public article body prefixes matched independently. SQL was read-only.
- All three screenshots inspected: visibly distinct headline hierarchy and fully
  wrapping mobile titles. At 320px image rows are naturally taller/narrower;
  no truncation or overflow was introduced.
- Gscan **160 passed, zero failures**; `git diff --check` passed.
- Health/news/page-2/weekly/archive/Ghost **200**, root **301**, RSS/sitemap/Content
  API **404**, retired staff routes/API **410**, anonymous stories **401**.
- Only Ghost restarted (twice while resolving the weight override). All eight
  EpiNews services healthy where checked; worker stayed running. **58 other
  running containers** retained exact IDs/start times. Configuration unchanged.
- Tar comparison proves only `news.hbs` changed in the persistent theme. Source,
  persistent and installed template SHA-256 all match:
  `de2d03812281a15c79b2b9fa71e50c5ef9c3db9928622eba85984f2624498fec`.
- Full isolated smoke unavailable on production, explicitly not started/created.

Rollback only the affected templates, then clear Ghost's template cache:

```sh
cp /srv/backups/epinews-news-titles-20261019/weekly-news.hbs /srv/apps/source/SehaRadar/deployment/weekly-news.hbs
tar -xpf /srv/backups/epinews-news-titles-20261019/persistent-theme.tar -C /srv/docker/epinews/production-theme edition-epinews-ea97608/news.hbs
docker compose --env-file /srv/docker/epinews/.env -f /srv/docker/epinews/docker-compose.yml -f /srv/docker/epinews/fayaalink.compose.yml restart ghost
curl -fsS https://seharadar.com/health
curl -fsS https://seharadar.com/news/ -o /dev/null
```

## Public news body previews — deployed 2026-10-19 (SehaRadar-6h5)

User-authorized presentation follow-up to the thumbnails below. Each `/news/`
row now shows the first 200 characters of its **actual saved Ghost body plaintext**
plus literal `...`, below the date/reading metadata. Short bodies also receive
`...`; empty bodies display `...`. No custom excerpt or headline fallback.
Only `deployment/weekly-news.hbs` and persistent
`/srv/docker/epinews/production-theme/edition-epinews-ea97608/news.hbs` changed
at runtime. Existing startup installation flow and all configuration were retained;
only Ghost restarted. No publication, provider call, content edit, queue processing
command, commit or push was performed.

Native-helper investigation against installed Ghost 6.67.0:
- `excerpt` prefers `custom_excerpt`; serialized `excerpt` can also already contain
  custom text. It escapes **before** truncation and can cut `&amp;` to `&a` at the
  character boundary. Focused tests caught this; it was not deployed.
- Instead use native member-aware `get "posts" id=id formats="plaintext"`, then
  `split plaintext separator=""` and `foreach this limit="200"` with escaped
  `{{this}}`. This truncates before escaping, never renders raw body HTML, ignores
  custom excerpts, and changes no stored state. There is one additional internal
  Ghost read per displayed row; failed reads omit the preview rather than invent it.
- Native `split` uses JavaScript UTF-16 units, not Unicode grapheme clusters;
  whitespace counts toward 200 and an emoji at the boundary can split. Normal CSS
  collapses source whitespace. Ghost's saved plaintext is the body conversion,
  not a newly invented summary; it may include body links/citations.

Backup/evidence: `/srv/backups/epinews-news-previews-20261019/` holds original
source/test/docs, complete pre-change persistent-theme tar, original installed
template, container markers, focused browser script/results, desktop/mobile PNGs
and `verification.json`. Artifact-only backup: no editorial database writes.

Executed (repository root except Compose uses `/srv/docker/epinews`):

```sh
docker exec -i -w /var/lib/ghost/current epinews-ghost-1 node < tests/newsletter/check_news_thumbnails.cjs
cp deployment/weekly-news.hbs /srv/docker/epinews/production-theme/edition-epinews-ea97608/news.hbs
docker exec -w /var/lib/ghost/current epinews-ghost-1 node -e "require('gscan').check('/opt/production-theme/edition-epinews-ea97608',{checkVersion:'v6'}).then(r=>{console.log(JSON.stringify({passed:r.results.pass.length,fail:r.results.fail}));if(Object.keys(r.results.fail).length)process.exitCode=1})"
docker compose --env-file /srv/docker/epinews/.env -f /srv/docker/epinews/docker-compose.yml -f /srv/docker/epinews/fayaalink.compose.yml restart ghost
node tests/newsletter/check_news_previews_browser.mjs /srv/backups/epinews-news-previews-20261019
python3 /tmp/opencode/verify-news-previews.py
```

Results:
- Focused template checks passed before and after restart: four layout settings,
  saved/missing images, empty listing, escaping, pagination, plus **seven** real
  native-helper body fixtures (long Arabic, short, empty, HTML/literal markup,
  exactly 200, long unbroken text, entities at the boundary). Placement, unchanged
  source context and custom-excerpt bypass passed. A fixture also caught Handlebars
  standalone-partial indentation; the final implementation has no partial.
- Persistent theme **gscan 160 passed, zero failed rules**; `git diff --check` passed.
- Live Chrome: news pages 1/2, latest weekly and archive at **1440/390/320px**
  (12 route/viewport checks), RTL, no overflow, decoded thumbnails at 160/96px,
  labelled article links and three navigation destinations preserved. Both news
  pages have 10 rows; every preview is plain text and below its date. Desktop/mobile
  PNGs captured and visually inspected. Exact previews for **20 articles** matched
  MySQL's published-only saved `plaintext.slice(0,200) + '...'`; public article body
  prefixes independently matched after whitespace normalization. Read-only SQL,
  no credentials emitted. Rendered HTML alone normalizes some leading whitespace,
  so saved body plaintext was used for the exact comparison.
- HTTP: health/news/page-2/latest-weekly/archive/Ghost **200**; RSS/sitemap/Content
  API **404**; retired staff workspace/data/preview/API **410**; anonymous stories
  **401**. All eight production EpiNews services healthy where healthchecks exist;
  worker stayed running. **58 other running containers** kept exact IDs/start times.
- Tar comparison: **only `news.hbs`** changed; weekly/archive/shared partials/styles
  are byte-identical. Source/persistent/installed SHA-256:
  `492b4302ba76594f347ee918451c83cac77cbbbb659ae764dacef1de3d816e3a`.
- Full isolated smoke unavailable on this production host; no smoke stack was
  created, started or modified. Template fixtures are read-only, not test posts.

Rollback (only affected runtime templates, then clear Ghost's template cache):

```sh
cp /srv/backups/epinews-news-previews-20261019/weekly-news.hbs /srv/apps/source/SehaRadar/deployment/weekly-news.hbs
tar -xpf /srv/backups/epinews-news-previews-20261019/persistent-theme.tar -C /srv/docker/epinews/production-theme edition-epinews-ea97608/news.hbs
docker compose --env-file /srv/docker/epinews/.env -f /srv/docker/epinews/docker-compose.yml -f /srv/docker/epinews/fayaalink.compose.yml restart ghost
curl -fsS https://seharadar.com/health
curl -fsS https://seharadar.com/news/ -o /dev/null
```

## Public news thumbnails — deployed 2026-10-19 (SehaRadar-aqg)

User explicitly authorized implementation and the active persistent production
theme update. Read-mode refinement only: preserve navy branding/fonts/navigation,
chronological flat rows and native pagination. `/news/` alone uses saved Ghost
`feature_image`; no new images, posts, publication, database writes or generation.
Image rows reserve 160×120px (96×72px at ≤575px), lazy/async images with responsive
Ghost URLs, wrapping RTL titles and dates. Missing images remain full-width text
rows without placeholders. Image alt uses saved alt text, otherwise decorative
empty alt alongside the labelled story link.

Implementation: `deployment/weekly-news.hbs` now owns news-only row markup and
`.post-feed.news-feed` scoped styles rather than the settings-gated shared `loop`.
No shared partial or global stylesheet changed. `install-weekly-access-v1.cjs`
continues copying `/opt/weekly-news.hbs` to `news.hbs` for image-based installs.
Production `single-theme.sh` removes old installed themes, runs installers, then
copies `/opt/production-theme/edition-epinews-ea97608`; therefore its persistent
`news.hbs` was also synchronized. Existing mounts and entrypoint were unchanged.
Only Ghost was restarted to clear template cache; worker stayed running.

Backup/evidence: `/srv/backups/epinews-news-thumbnails-20261019/` contains the complete
pre-change persistent theme tar, original source and installed news templates,
container markers, pre-change public news/weekly HTML, browser script/results,
1440/390px screenshots and `verification.json`. This is a scoped artifact backup,
not a database snapshot: no editorial/database change required one.

Executed from `/srv/apps/source/SehaRadar` (Compose command from `/srv/docker/epinews`):

```sh
cp deployment/weekly-news.hbs /srv/docker/epinews/production-theme/edition-epinews-ea97608/news.hbs
docker exec -i -w /var/lib/ghost/current epinews-ghost-1 node < tests/newsletter/check_news_thumbnails.cjs
docker exec -w /var/lib/ghost/current epinews-ghost-1 node -e "require('gscan').check('/opt/production-theme/edition-epinews-ea97608',{checkVersion:'v6'}).then(r=>{console.log(JSON.stringify({passed:r.results.pass.length,fail:r.results.fail}));if(Object.keys(r.results.fail).length)process.exitCode=1})"
docker compose --env-file /srv/docker/epinews/.env -f /srv/docker/epinews/docker-compose.yml -f /srv/docker/epinews/fayaalink.compose.yml restart ghost
node /tmp/opencode/check-news-browser.mjs
python3 /tmp/opencode/verify-news-deploy.py
```

Verification outcomes:
- Pure Handlebars regression passed four settings (Text-only, Minimal, left/right
  thumbnail), saved/no-image rows, escaping, reserved dimensions, lazy/responsive
  attributes, empty news and native pagination. Run before and after restart.
- Full persistent-theme gscan: **160 passed, zero failed rules**. Mechanical UI
  detector returned `[]`; `git diff --check` passed.
- Actual public Chrome rendering at **1440, 390 and 320px**: RTL, no horizontal
  overflow on news/latest weekly/archive; news contains 10 rows (five real images
  decoded at the expected dimensions, five text-only rows). Three navigation
  destinations preserved. Desktop/mobile screenshots captured and visually
  inspected: compact side-by-side mobile images, wrapped titles, unchanged brand.
- HTTP: health/news/page-2/latest-weekly/archive/Ghost 200; RSS/sitemap/Content API
  404; retired staff workspace/data/preview and staff-weekly API 410; unauthenticated
  `/api/stories` 401. Python urllib was edge-denied (403); checks used curl and real
  Chrome successfully, not a relaxed security rule.
- Source/persistent/installed template SHA-256:
  `04513ed265a16ad109486098bbc0412067cdb62a96395a782f4917b438200333`.
  Tar comparison proves **only `news.hbs`** changed in the persistent theme; shared
  loop, weekly/archive templates, brand assets and all stylesheets stayed byte-identical.
  All eight EpiNews containers healthy where healthchecks exist; worker running.
  **58 other running containers** retained exact IDs/start times, including worker.
- Full isolated smoke suite not run: production host has only pre-existing smoke
  Ghost/MySQL, not a complete isolated application test stack. No smoke stack was
  created/started or modified; no normal Mac services were touched. Static/template
  checks used read-only Ghost dependencies; browser/HTTP checks used existing public
  content. Empty state/settings permutations are fixtures, not production writes.

Rollback (restore only affected files, do not replace the whole theme or data):

```sh
cp /srv/backups/epinews-news-thumbnails-20261019/weekly-news.hbs /srv/apps/source/SehaRadar/deployment/weekly-news.hbs
tar -xpf /srv/backups/epinews-news-thumbnails-20261019/persistent-theme.tar -C /srv/docker/epinews/production-theme edition-epinews-ea97608/news.hbs
docker compose --env-file /srv/docker/epinews/.env -f /srv/docker/epinews/docker-compose.yml -f /srv/docker/epinews/fayaalink.compose.yml restart ghost
curl -fsS https://seharadar.com/health
curl -fsS https://seharadar.com/news/ -o /dev/null
```

No commit or push. This record is scoped to public thumbnails, not acceptance of
other rollout work documented below.

## SoloeJev — rollout handoff only 2026-10-19

Source-only; no production changes are authorized or recorded here. See
[operator contract](OPERATORS.md#soloejev-source-policy--source-only-2026-10-19)
and `SoloeJev.md`. Older classifier/significance rollout records below are historical.

Before seeking rollout approval, inventory actual deployed module hashes/image IDs,
private configuration presence (never values), worker/bot state and queue policies.
Do not infer deployed Jev versions from this checkout. On a pre-migration database,
first inspect column presence; run policy queries only if those columns exist:

```sql
BEGIN READ ONLY;
SELECT table_name,column_name FROM information_schema.columns
 WHERE table_schema=current_schema() AND column_name IN
 ('assessment_policy','source_assessment_activated_at','source_assessment_id');
SELECT status,count(*) FROM newsletter_jobs GROUP BY status;
SELECT j.id,j.status,j.attempts,p.story_id,p.status AS delivery_status,p.ghost_id,
       p.delivered_at,p.published_revision,p.mutation_pending
 FROM newsletter_jobs j LEFT JOIN newsletter_stories s ON s.job_id=j.id
 LEFT JOIN newsletter_publications p ON p.story_id=s.id
 WHERE j.source_id IS NOT NULL AND
       (p.story_id IS NULL OR (p.delivered_at IS NULL AND p.published_revision=0))
 ORDER BY j.id;
COMMIT;
```

After additive schema installation, read-only policy inventory:

```sql
BEGIN READ ONLY;
SELECT source_assessment_activated_at FROM newsletter_state WHERE id=1;
SELECT assessment_policy,status,count(*) FROM newsletter_jobs GROUP BY 1,2;
SELECT a.policy,a.status,a.reason_code,count(*) FROM newsletter_source_assessments a
 WHERE a.id=(SELECT max(id) FROM newsletter_source_assessments WHERE job_id=a.job_id)
 GROUP BY 1,2,3;
COMMIT;
```

With explicit deployment approval:

1. Hold **all EpiNews writers**, including worker, backend mutation traffic, native
   bot and Ghost editorial writes; finish or inventory in-flight claims/uncertain
   writes. Take coordinated PostgreSQL/MySQL/Ghost-content/ChangeDetection and private
   runtime/plugin/SQLite backups. Preserve unrelated applications and data.
2. Use source `/srv/apps/source/SehaRadar`, build directory `/srv/docker/epinews`,
   and explicit `--env-file /srv/docker/epinews/.env`,
   `-f /srv/docker/epinews/docker-compose.yml`,
   `-f /srv/docker/epinews/fayaalink.compose.yml`, project `epinews`. Verify contexts,
   build aligned backend/worker images and install additive schema with worker held.
   API initialization does not activate cutover. Keep secrets private; direct Jev
   requires `ASSESSMENT_ENABLED=true`, pinned `TYPESAFE_MODEL` and `TYPESAFE_API_KEY`.
3. Review explicit pre-cutover undelivered IDs and approve their disposition separately.
   This implementation provides **no migration/replay permission**: do not change
   immutable policies, replay captures, reset attempts or clear delivery barriers.
   Starting the new worker persists the prospective boundary once. Only later
   automatic inserts enroll; legacy ungenerated jobs and initial deliveries stay held.
   No classifier failure history is automatically reopened. Existing delivered or
   uncertain identities reconcile first, and recorded fast-track remains exempt.
4. After the separately approved resume, verify persisted boundary, source counts,
   inactive legacy classifier, image/module alignment, service health, auth/privacy,
   and public pages. Preserve deleted Ghost identities and existing human actions.
   Controlled smoke transport does not establish real Jev accuracy; representative
   saved-source, read-only human comparison remains a rollout acceptance requirement.

**Rollback:** hold writers and preserve new source evidence and identities. Never
start an old worker against new-policy jobs: it does not understand the boundary
and may claim them under legacy rules. A matching code/configuration rollback needs
a separately approved writers-held queue-policy handoff; restoring an old image
alone or deleting evidence/clearing the boundary is not a rollback procedure.

## Source-first article images — deployed 2026-10-18

User authorized push and production rollout of `83d8c9b` plus the environment
example documentation commit `8c6babe`. Production source fast-forwarded from
`fcf4509` to `8c6babe`; its private `.env` already had non-empty `IMAGE_MODEL`,
`IMAGE_BASE_URL` and `IMAGE_API_KEY` values. No secret was copied or displayed.

- Coordinated backup: `/srv/backups/epinews-article-images-20261018-200052`.
  It contains PostgreSQL and Ghost MySQL dumps, Ghost content and
  ChangeDetection archives, canonical source/configuration/private environment
  copies and pre-rollout container inspection. Writers were held for the backup.
- Rebuilt/recreated only backend, worker and ChangeDetection; Ghost was stopped
  only for the coherent backup and restored unchanged. UI, databases, browser,
  bot and unrelated applications were not recreated. Backend and worker run
  `sha256:14b89e48327fa5beb77c333cc7cbf9779002856347bda19c253e9bb0622ad280`;
  ChangeDetection runs
  `sha256:c29dfc649e75735aba6ec4e1f9b883fbc3a60a0e8b47d5eb9a17645e1cb47c35`.
- Runtime hashes match all changed backend modules and `epinews_render.py`.
  The four additive `newsletter_jobs` image columns exist. Image provider values
  are non-empty in the backend without printing them. Public `/health`, `/news/`,
  `/weekly-newsletter/` and `/ghost/` returned 200 from the canonical origin.
  Worker was recreated held, then resumed; backend, worker, ChangeDetection and
  Ghost each remained running with zero restarts after observation.
- The worker logged its existing credential-safe `Synchronization failed; will
  retry` condition. Current database state has 20 sources, seven source-level
  errors and a generic persisted ChangeDetection synchronization error. No
  specific cause was emitted and no source/job/article was modified to diagnose
  it. This rollout did not execute a test publication or image generation.

## Telegram `/stats` — deployed 2026-10-18

User authorized the rebase, push and production rollout of the group-member-only
read-only Telegram `/stats` command. Production source is `8ccb6cd`; the
profile-local `seha-voting` plugin matches the reviewed source and Hermes gateway
was restarted. The command runs the fixed `sehastats.sh` summary locally on
FayaaLink, using a PostgreSQL transaction explicitly marked read-only.

- Backup: `/srv/backups/epinews-telegram-stats-20261018-130425`, containing the
  prior canonical source and full plugin/SQLite state.
- Initial gateway reload exposed an existing multiplexed-profile credential issue:
  the plugin read `os.environ` rather than the seha-bot profile's scoped secrets.
  `8ccb6cd` resolves all three Telegram settings through Hermes' profile-secret
  scope, with an isolated fallback for the dependency-free adapter tests. The
  70-test plugin suite passed after the fix; source and installed plugin hashes
  match and the gateway is active with no subsequent plugin credential error.
- Direct read-only output validation passed (394 characters); public health,
  news and weekly routes succeeded. Backend and worker remain running with zero
  restarts. No Telegram command/message or publication was sent as verification.

## Ghost unused theme setting — deployed 2026-10-18

User authorized the production fix for Ghost's
`GS100-NO-UNUSED-CUSTOM-THEME-SETTING` error on `show_author`. The persisted
exported `edition-epinews-ea97608` artifact still declared that setting after
the adapted template had removed its only reference. Removed only
`config.custom.show_author` from the exported theme manifest, then recreated
Ghost with the explicit production Compose files. Startup installed the corrected
artifact; its runtime manifest checksum matches the exported artifact and neither
the manifest nor templates contain `show_author`.

- Backup: `/srv/backups/epinews-theme-show-author-20261018-020849`, containing
  the prior exported theme, startup/configuration files and Ghost/worker
  container inspection.
- Held only the worker during the Ghost recreation, then resumed it after
  verification. Ghost is healthy; `/health`, `/news/`, and
  `/weekly-newsletter/` each returned `200` with a browser User-Agent. No image
  build, database migration, content update or publication was performed.

Rollback: hold the worker, restore the backed-up `production-theme` directory,
recreate only Ghost with the explicit production Compose/private environment
files, verify public pages, then resume the worker.

## Telegram fast-track — deployed 2026-10-17

User authorized pushing and deploying existing merged commit
`af5d656d5ba2b705c4522281c22db10892dd4e2a`. Canonical production source pulled
with `git pull --ff-only`; the full build using explicit deployed Compose/env
files succeeded. Only backend and worker were recreated, on matching image
`sha256:8027547e0d2bac4c6200965a06e81bc01273baa3b4f76ecba532d77e1549cdcf`.
The profile-local plugin was updated and `seha-bot` and worker resumed.

Coordinated backup: `/srv/backups/epinews-fast-track-20261017-021105`.
It contains source/configuration, PostgreSQL, MySQL, Ghost/CD content and held
bot profile/SQLite state. Ghost and ChangeDetection were stopped/restarted for
backup, retaining container IDs. All 65 other container markers were preserved;
unrelated `idirs` retained its PID/start time. Held verification preserved 23
existing PostgreSQL tables, Ghost editorial identities/content, theme, SQLite
cards/outbound and runtime environment. New provenance started empty.

Source hashes, nullable source migration, append-only trigger, scoped credential
isolation, wrong-group rejection and both status GET forms passed. Existing
discovery interval is **2 hours**, not the historical hourly value; freshness
7 days, approval, Ghost-only and Jev remain enabled. Backend/worker run with zero
restarts; all health-checked app services are healthy. Public news/weekly/Ghost/
health return 200, retired workspace 410, RSS and Content API 404. Worker has no
Docker healthcheck; running state and startup logs were checked.

Native doctor/profile/tool/factory registration and offline PTB routing/task
lifecycle checks passed in the deployed recorded Hermes runtime (Python 3.14.7,
PTB 22.8). Bot is active with zero restarts and successful announcement polls.
Read-only Telegram checks confirm ordinary-message visibility and bot membership;
actual human text/caption reception, membership checks for other users and provider
quality remain untested. No test publication/group message was sent.

During validation, the Hermes CLI wrapper unexpectedly performed pending Python/
Node dependency preparation, model-catalog refresh, bundled-skills sync and
configuration checks, then attempted CUA-driver preparation. Subsequent validation
used direct recorded-runtime Python; no further updates/rollback were attempted.
The log does not establish exact package/file changes. Native startup checks
passed and `idirs` stayed unchanged. See `native-validation-final.json`,
`verification-held.json` and `verification-final.json` in the backup for evidence.
Local smoke/normal Mac stay stopped. The handoff below is historical.

## Telegram fast-track — rollout handoff only, 2026-10-17

**Not deployed; no deployment or service restart authorized.** Acceptance and
closure status remain in Beads. The operational contract and recorded .5 evidence
are in [OPERATORS.md](OPERATORS.md#telegram-source-fast-track--source-only-2026-10-17).
Implementation/smoke acceptance is complete: final suite passed **456 tests / 3
skipped** in 73.386 seconds (65 plugin tests), including backend/plugin >100-result
regressions. The recorded suite command used current
`backend/newsletter:/app/newsletter:ro`. Real renderer/backend/Ghost, recovery and
recreation persistence, and inspected 1440/390px screenshots passed. Model/Telegram were
synthetic. `check_fast_track_native.py` passed actual offline Hermes
doctor/PluginManager/seha-bot tool registration, PTB 22.8 text/caption/edit/catch-all
routing and `ctx.spawn_task` reconnect/unload on snapshot
`9dd6634c5635321cf38840cc30e9b51226689128`, Python 3.12.12, in disposable UV Docker
with `--network none`. Live privacy/membership/caption reception and provider
quality remain untested. Final backend build passed; backend/worker refreshed
Created/held on identical image
`sha256:8b027ba6b65249d915865eb3be5a007dbdac8af9b8db0265d6a9a82cc2b7d7b4`.
All smoke services, including the database, are stopped; normal Mac is untouched.
Bead closure remains with the coordinator.

### Conditional rollout sequence

Only after a separate explicit user request, re-inventory live state rather than
assuming historical counts or worker status:

1. Record affected service/container/image IDs, runtime hashes, resolved private
   environment fingerprints, PostgreSQL/Ghost identities and content, installed
   plugin/profile state, theme/routing mounts and unrelated container/`idirs`
   markers. Preserve production hourly discovery, Jev, draft-first approval,
   freshness, weekly schedule and provider configuration. No global bypass flag
   is required. Verify real text-model/CD renderer/Ghost configuration privately;
   never copy smoke credentials or `.env.local` from this worktree.
2. Hold production worker and the **seha-bot profile** writer, then coordinate all
   remaining database/content writers for a consistent backup. Back up PostgreSQL,
   MySQL, Ghost content, ChangeDetection datastore, canonical source, deployed
   Compose/private environment, prior backend image and complete bot profile.
   Include `seha-voting/messages.sqlite3` with all existing and new tables; stop
   its writer or use SQLite's consistent backup mechanism, never copy only a live
   main file while ignoring WAL. Save exact artifacts/image tags and fingerprints
   in a new timestamped private backup; no fast-track production backup exists yet.
3. Transfer reviewed `backend/newsletter/{app,db,fast_track,worker,publication}.py`
   and the reviewed native plugin artifacts from `deployment/hermes-seha-voting/`
   to canonical source `/srv/apps/source/SehaRadar`. The installed copy is
   `/home/fayaalink/.hermes/profiles/seha-bot/plugins/seha-voting/`; updating the
   repository alone does not update Hermes. Preserve profile enablement, private
   environment, Telegram identity and `/home/fayaalink/.hermes/profiles/seha-bot/seha-voting/`
   state. Use the existing profile-native plugin flow; do not touch another
   Hermes profile or introduce a second Telegram polling consumer.
4. Build/recreate **backend and worker only** from `/srv/docker/epinews`, explicitly
   supplying `--project-name epinews`,
   `--env-file /srv/docker/epinews/.env`,
   `-f /srv/docker/epinews/docker-compose.yml` and
   `-f /srv/docker/epinews/fayaalink.compose.yml`. Confirm build contexts resolve
   to `/srv/apps/source/SehaRadar`, not the deployment directory or Mac worktree.
   Keep worker Created/held while checking. Existing startup migration allows
   nullable `newsletter_jobs.source_id` and adds append-only provenance, indexes
   and trigger; backend/worker must match. No destructive migration, schema reset,
   historical backfill, Ghost/theme build or ingress restart is required.
5. Verify hashes in both app containers and installed plugin. Check database
   compatibility with retained rows, ordinary source jobs/gates and untouched
   identities/configuration; confirm the new provenance table starts empty.
   Scoped Telegram auth must reject missing/wrong/operator credentials and wrong
   group. Confirm message-scoped GET has all results and no-message GET is latest
   100. Check health/news/weekly/Ghost, anonymous privacy boundaries and ordinary
   voting/announcement behavior without creating test articles or messages unless
   separately authorized.
6. Run native plugin validation/doctor in the deployed Hermes environment and
   confirm registration, `ctx.spawn_task` lifecycle,
   PTB message/caption handler before Hermes catch-all, and one existing Telegram
   connection. Check profile token/origin/group isolation without printing secrets.
   Verify BotFather privacy/admin reception and live member lookup capability;
   `/votes` alone is insufficient. A real human `#source` smoke in the production
   group immediately publishes and therefore requires explicit authorization for
   that content/action. Native validation alone is not evidence of real receipt.
7. Restore only previously authorized writers/services and resume worker only
   under the rollout's explicit authority. The manual generation thread starts
   with that worker; publication is asynchronous through its normal outbox loop,
   so two-second bot polling is not a publication latency guarantee. Observe
   credential-safe polling/recovery and compare preservation fingerprints and
   unrelated service markers. Record actual evidence, backup path and unresolved
   live checks; do not relabel this handoff as a deployment record.

### Rollback and preservation caveats

Hold bot/worker first and inventory **new fast-track source-less jobs**, saved
captures, generated stories, outboxes, Ghost posts and pending/uncertain Telegram
replies before restoring backed-up source/image/plugin artifacts. Preserve all
current PostgreSQL rows (especially provenance/policy, integration/revision and
mutation barriers), Ghost MySQL/content together, source/watch data, native edits,
published/deleted identities, draft actions, announcements and entire bot SQLite.
Leave compatible added schema in place; do not reapply NOT NULL to `source_id`,
drop provenance, relabel source-less jobs or delete replay state.

**An old worker/publication path does not understand the manual policy.** It can
strand source-less jobs or apply ordinary gates to their outbox, so code rollback
alone is not a verified queue recovery. Keep the old worker held until outstanding
manual work has been explicitly reconciled under compatible code or a separately
approved recovery procedure. Restoring an old plugin stops new hashtag intake but
cannot cancel already accepted backend jobs. `GHOST_PUBLISHING_ENABLED=false`
holds all deliveries, not only this lane; do not silently change it as a rollback
shortcut. Backend rollback must be coordinated with plugin rollback.

Published fast-track posts remain public after code rollback, and historical
weekly issues may already contain their full content. Code rollback neither
unpublishes/deletes posts nor reverses issue revisions. Those are separate
editorial actions requiring explicit scope. Never restore pre-rollout dumps over
later editorial work as routine rollback: a point-in-time data restore loses
subsequent content and can erase delivery/replay evidence, causing duplicate
mutations or messages. Any disaster restore needs coordinated PostgreSQL/MySQL/
content/profile state and reconciliation of external Telegram effects. Replays
must never recreate deleted identities or republish manually unpublished posts.

**Current worker state — 2026-10-16:** resumed after explicit user request following
freshness deployment. Existing worker started with the deployed Compose/environment
files; confirmed running, `SOURCE_MAX_AGE_DAYS=7`, zero restarts and no startup
traceback after observation. Worker-held statements below record earlier checkpoints.

## Source freshness gate — deployed 2026-10-16, worker held

User authorized deployment after the source/smoke checkpoint below. Deployed only
`backend/newsletter/{services,worker,publication,db}.py`, the canonical root
Compose addition and `.env.example`. Patched the deployed root Compose shared
app environment to persist `SOURCE_MAX_AGE_DAYS=${SOURCE_MAX_AGE_DAYS:-7}`.
Backend and refreshed worker both run the tested new image with the value `7`.
The existing private `.env`, overlay, processing profile, hourly discovery,
Jev, approval-required draft-first configuration and other runtime settings
remain unchanged. The worker remains **stopped** (Created); this deployment did
not resume processing.

- Coordinated backup: `/srv/backups/epinews-freshness-20261016-131353` (0700),
  with validated PostgreSQL/MySQL dumps, Ghost/ChangeDetection content,
  source/configuration/bot profile, rollback artifacts and private evidence.
  Worker, bot, backend, Ghost and ChangeDetection writers were held for backup.
  Rollback backend tag: `epinews-backend:before-freshness-20261016-131353`.
- Rebuilt backend using `/srv/apps/source/SehaRadar` from `/srv/docker/epinews`
  with explicit production root/overlay/private environment files. Recreated
  backend and worker only; existing Ghost/ChangeDetection containers were
  restarted. Runtime hashes match all four tested modules in both containers.
  The refreshed worker also catches up to the already-deployed canonical
  Telegram-feedback module; it had lagged behind the backend before this rollout.
- PostgreSQL table, Ghost posts/tags, persistent-theme and SQLite cards/outbound
  fingerprints were unchanged while held. All 55 unrelated running containers
  retained IDs/start times; `idirs` retained its active state/PID/start marker.
- Read-only deployed-code verification accepted today and the inclusive cutoff,
  rejected stale/missing/future dates, and checked all **21** saved undelivered
  WHO identities: actual source dates 2002-08-23 through 2024-04-05, all rejected
  as stale, all still absent from Ghost. No queue claims, model calls, Ghost
  writes, test articles or messages. These rows remain `pending` until processing
  runs; the gate will make them `blocked` before initial creation.
- Internal and external health/news/auth/privacy checks passed, including native
  Ghost access, latest weekly page, retired staff 410 and blocked feeds/sitemap/
  Content API. Bot was restored and produced three successful announcement polls.
  All seven non-worker EpiNews services are healthy. Smoke/normal Mac stay stopped.
- An initial configuration comparison caught shared-extension and Ghost env-file
  inheritance differences before image activation. Private `.env` was restored
  byte-for-byte, and the gate setting was confined to the shared app environment.
  Final resolved configuration differs only by that freshness setting.

Rollback: keep worker held; restore the four modules/canonical Compose/example
from `source-before`, deployed root from `root-before.yml`, and the saved backend
image tag. Recreate backend and held worker with explicit production files;
preserve current databases, delivery identities, delete barriers and bot SQLite.
The old worker has no freshness gate: do not start it against this queue. Code
rollback does not require restoring dumps over later editorial work.

## WHO freshness incident — worker held, 2026-10-16

User requested stopping the production worker, deleting stale WHO articles, and
implementing a freshness gate. Only the production worker was stopped, using the
explicit deployed Compose files and private environment. It remains stopped; all
seven other EpiNews services were running and healthy at that checkpoint. No
freshness code was deployed then; the subsequent authorized rollout is above.

The earlier inventory showed newly delivered WHO archive drafts from 2020 and
earlier. The action-time authoritative Ghost Admin API and direct MySQL inventory
instead showed 31 posts (5 drafts, 26 published) and one draft Page: **zero**
remaining stale managed WHO drafts. Across WHO sources, 99 stale delivered
identities were already absent. Their cause of deletion was not established and
no deletion was attributed to this operation. Four stale WHO posts were currently
published (story IDs 559, 569, 698, 699), so the announced draft-only cleanup
preserved them. No production deletion or data write was needed; no cleanup
backup was created. Preserve all existing delivery IDs and histories.

Twenty-one undelivered stale WHO stories remain in PostgreSQL. Do not resume the
old worker: it has no freshness gate. Source/smoke acceptance is documented in
`deployment/OPERATORS.md`; the subsequent rollout above retains the worker hold.

## Vote actions — deployed 2026-10-16

User authorized production deployment after the 375-test smoke checkpoint (two
skipped), real Ghost staff/Telegram/native bridge checks, browser editor/list
checks and PostgreSQL/MySQL/Ghost recreation persistence. New **يستحق / 👍** votes
publish the saved managed draft; **لا يستحق / 👎** permanently deletes it. The
first accepted action wins across Ghost and Telegram. No historical backfill.

- Coordinated backup: `/srv/backups/epinews-vote-actions-20261016-0530` (0700),
  containing validated PostgreSQL/MySQL dumps, Ghost/ChangeDetection content,
  source/configuration/full bot profile, before/after fingerprints and deployment
  scripts/evidence. Worker, bot, backend, Ghost and ChangeDetection writers were
  held. Rollback image: `epinews-backend:before-vote-actions-20261016-0530`.
- Transferred only `backend/newsletter/{app,db,publication,telegram_feedback,draft_actions}.py`,
  `deployment/{feedback-bridge-v1.cjs,epinews-feedback-v1.js}` and the profile plugin
  `__init__.py`. Rebuilt only backend from the canonical SehaRadar source with
  explicit deployed Compose/private environment files. Backend and worker share
  the new image; the worker was recreated held until verification. No commit/push.
- Recreated Ghost on its retained image and persisted a new read-only source mount
  for `/opt/feedback-bridge-v1.cjs` alongside the existing feedback JS/CSS/installer,
  theme and routing mounts. Full Ghost rebuild remains blocked separately by
  SehaRadar-8z5. Source, installed and publicly served versioned feedback JS match.
  Private staging modes initially caused runtime read errors; source/installed
  runtime files were corrected to 0644 and backend rebuilt before acceptance.
  A backup archive-read permission failure was also corrected; writers were
  restored during that failed backup attempt and held again for the final backup.
- Held checks confirmed all prior PostgreSQL table fingerprints, Ghost editorial
  posts/tags, persistent theme, SQLite cards/outbound and runtime environment values
  were preserved. New `newsletter_draft_actions` was empty. Runtime hashes matched
  all five backend modules, Ghost bridge/JS and installed profile plugin. Scoped
  credentials, missing-identity refusal and required native Ghost sessions passed.
- Telegram confirmed the new two-button keyboards on existing current-draft
  messages **102, 104, 109, 110, 128, 129, 134, 135, 138, 174, 175**. Existing
  nonce/card bindings and SQLite bytes were preserved. Stale non-draft cards were
  left unchanged. No test message, vote, publication or deletion was performed.
- Native plugin validation/doctor passed runtime import/registration checks; the
  isolated probe warned that its empty profile context did not register the
  profile-scoped tool. The live seha-bot then produced three successful announcement
  polls before worker resumption. Bot and worker are running; backend, Ghost,
  ChangeDetection and UI are healthy. Existing hourly discovery/Jev/draft-first
  configuration is unchanged. All **56** other running Docker containers retained
  IDs/start times. `idirs` stayed active but independently auto-restarted at
  05:35 +03 after a successful exit (systemd restart counter 1); no deployment
  command targeted it. Evidence distinguishes this from unchanged containers.
- External checks passed root/news/weekly/Ghost/health, admin redirects, retired
  staff 410, blocked feeds/sitemap/Content API, anonymous Telegram denial, and exact
  versioned JS delivery. Browser verified the deployed script and public news at
  1440/390px without overflow. Production Ghost was signed out; authenticated new
  button rendering and actual human vote clicks remain unverified live.

Rollback: hold bot/worker; restore the backed-up eight source/plugin artifacts,
`overlay-before.yml` and rollback backend image; recreate backend/worker and Ghost
using explicit production Compose/environment files. Preserve current databases,
`newsletter_draft_actions`, legacy publication barriers and bot SQLite. If any
delete action has been accepted, keep the old worker held until its no-recreation
behavior is reviewed; do not clear tombstones or blindly restore dumps over later
editorial work. Reverting code cannot undo a permanent deletion/publication.

## Footer attribution and pagination arrows — 2026-10-15

User authorized production deployment. Removed the Ghost attribution block and
replaced pagination text with RTL arrows (newer →, older ←), retaining Arabic
accessible names. Updated the persistent `production-theme/edition-epinews-ea97608`
artifact and the three corresponding source files; restarted only Ghost with
the worker briefly held and then resumed.

- Backup: `/srv/backups/epinews-footer-arrows-20261015-211300`, containing the
  original theme, source files, staged theme and container inventory.
- Staged templates compiled; four pagination states and 160 gscan rules passed.
  Running templates matched the persistent artifact after restart. Live browser
  checks confirmed arrows, absent attribution and no overflow at 1440/390px;
  older/newer navigation worked at desktop width.
- Ghost healthy, worker running, all 58 other containers retained IDs/start times.
  External news/second page/weekly/Ghost/health returned 200; retired workspace
  remained 410 and RSS/Content API remained 404. Server-side Python HTTP probes
  received 403; independent external checks passed.
- Full local image build remains blocked by existing missing source font/logo
  assets. Deployment validated the existing production theme instead.

Rollback: restore `theme-before/{default.hbs,partials/pagination.hbs}` from the
backup to the persistent theme and restore the three `source-before` files;
hold the worker, restart Ghost, verify health, then restore the worker's prior
running state. No database/content rollback is needed for these template changes.

## Automatic managed-draft Telegram announcements — 2026-10-15

User authorized production deployment after isolated-smoke acceptance: 350 tests
(two existing opt-in tests skipped), dedicated real-Ghost first-delivery/API/plugin
checks with synthetic Telegram transport, and PG/MySQL/Ghost recreation persistence.

- Deployed `backend/newsletter/{db,publication,telegram_feedback}.py` and the
  existing profile-local seha-voting plugin. First confirmed managed draft delivery
  atomically records one announcement; no webhook or historical backfill. The
  native supervised task checks every two seconds and retains durable send barriers.
- Coherent backup: `/srv/backups/epinews-telegram-announcements-20261015-203959`
  (0700), with validated PostgreSQL/MySQL dumps, Ghost/ChangeDetection content,
  source/configuration and full bot profile. Writers and bot held during backup.
  Rollback image: `epinews-backend:before-telegram-announcements-20261015-203959`.
- Rebuilt backend from the canonical source using explicit deployed Compose and
  private environment files; recreated backend/worker only. Existing Ghost and
  ChangeDetection containers resumed. Database, UI and browser containers retained
  IDs/start times. Runtime hashes matched all three backend modules; installed bot
  plugin matched the staged artifact. Existing card rows, native posts/tags/theme,
  feedback/publication records and backend/worker environments were preserved.
- While worker remained held, announcement table was empty (no backfill), scoped
  authentication/token isolation and missing/invalid claim/receipt checks passed.
  Production had zero current eligible drafts, which is a valid empty result.
  Native plugin validation/doctor passed. Bot started first; three successful
  announcement GETs through production UI verified the running task. New SQLite
  `outbound` table was empty and all existing card bindings matched before resume.
- Worker and bot resumed with original configuration. Backend/Ghost/ChangeDetection
  healthy; 52 unrelated containers and `idirs` preserved. Public health/news/Ghost
  returned 200, retired workspace 410, RSS/Content API 404. No production fixture,
  article publication, vote, historical announcement or test group message was sent.
  User will verify the first real automatic card manually when a draft arrives.
- Earlier rollout attempts were reverted after an invalid nonempty-draft check,
  its script indentation error, concurrent AiNews deployment inventory drift, and
  an overly short fixed bot-startup polling wait. Original states were restored;
  the final rollout used a bounded wait for actual successful polls. Private logs
  and verification records remain in each timestamped backup directory.

Rollback: hold worker/bot; restore the backed-up four source/plugin files and
rollback image, recreate backend/worker using explicit production Compose and
environment files, verify health, then restore prior running states. Preserve
current databases, `newsletter_telegram_announcements`, and the profile's
`messages.sqlite3` including `outbound`; never clear uncertain-send barriers.
Do not restore data dumps over newer editorial or processing changes implicitly.

## Telegram publication buttons — 2026-10-15

User explicitly authorized deployment after isolated-smoke acceptance (327 tests,
two skipped, real Ghost status-only publication/content preservation, public access,
replay/manual-unpublish barriers and recreation persistence). Current human group
members can publish managed drafts with **نشر**; votes show only **👍/👎**.
Clear/refresh callbacks are ignored, never mapped to publication.

- Coherent backup: `/srv/backups/epinews-telegram-publish-20261015-195130`
  (0700), including PostgreSQL/MySQL dumps, Ghost/ChangeDetection content and
  source/configuration/full bot profile. Writers and bot were held during backup.
  Rollback image: `epinews-backend:before-telegram-publish-20261015-195130`.
- Transferred only `db.py`, `telegram_feedback.py` and the plugin `__init__.py`.
  Backend target built from canonical source using explicit production Compose
  files/private environment; backend/worker recreated. Ghost/ChangeDetection
  retained original containers. Preserved profile `seha-voting/messages.sqlite3`
  byte-for-byte. No commit/push; concurrent local announcement changes were excluded.
- Additive `newsletter_telegram_publications` has unique post/callback identities;
  zero rows at deployment verification. Current-draft publication uses a durable
  pre-write barrier and native `updated_at`, changing status only. Uncertain
  requests reconcile without another PUT, including after manual unpublication.
- Telegram returned exact **👍 👎 / نشر** keyboards for existing group messages
  **53, 60, 61, 62, 63, 64**, each checked against current managed-draft eligibility.
  No new messages, votes or article publications were sent as tests.
- Before resuming worker/bot, fingerprints matched 425 stories, 442 jobs, 18
  feedback events, 425 publication records, native Ghost posts/tags and persistent
  theme. Backend/worker environments matched exactly. All 52 unrelated containers
  and the `idirs` gateway retained identity/start state.
- Backend/Ghost/ChangeDetection healthy, worker running, bot active and polling;
  native plugin validation passed. Runtime hashes matched deployed source.
  Scoped authentication/token isolation and nonexistent/unmanaged publish denial
  passed. Independent external checks: health/news/Ghost 200, anonymous drafts
  401, retired workspace 410, Content API/RSS 404. Live human publish-click
  acceptance remains unverified; no production draft was published by the agent.
- Evidence: `verification-final.json`, `verification-held.json`, `card-refresh.json`
  under the backup. Deployed SHA-256:

  | File | SHA-256 |
  | --- | --- |
  | `db.py` | `7113d804115ef8f3ff86052dc4127aea07822c71ef353e7803d45690b26d5085` |
  | `telegram_feedback.py` | `4a1f4bc1d32885086100512f6b19721b02cc2265b4fce18238deabe39dcd9de4` |
  | plugin `__init__.py` | `771178eb67e2c6a94ad565cceec69fe1414bfe3bcf8688d2b98cc04bb65dbf83` |

Rollback: hold worker/bot, restore backed-up source/plugin and rollback backend
image, recreate only backend/worker using explicit production Compose/environment
files, verify health and restore prior running states. Preserve current data,
publication barriers and card bindings. Replace keyboards with the old plugin's
layout or issue fresh `/votes` cards; never reinterpret publication callbacks.

## Telegram shared coverage voting — 2026-10-15

User authorized implementation and production rollout after the agreed plan:
existing Hermes `seha-bot`, group `-5042654924`, every current human group member,
current managed Ghost drafts only, one shared latest-wins vote.

- Backend mounts scoped `/api/telegram` reads/writes with a separate private
  `EPINEWS_TELEGRAM_FEEDBACK_TOKEN`, distinct from the operator token. The deployed
  `.env` and profile `.env` contain the matching credential; never print it.
  `EPINEWS_TELEGRAM_CHAT_ID=-5042654924`; the profile uses
  `EPINEWS_TELEGRAM_FEEDBACK_URL=https://seharadar.com`.
- Coverage semantics are explicit independently of Ghost staff provenance.
  Nullable Telegram actor/chat/message/callback/post fields and a unique callback
  index preserve old history. Replays return their original event ID plus current
  shared state, without another vote or Ghost read; changed callback intent is 409.
  Fresh writes use authoritative native Ghost draft checks. Native Ghost 6.67
  serialization omits `type`; the read filter explicitly requires `type:post`.
- Canonical plugin source is
  `/srv/apps/source/SehaRadar/deployment/hermes-seha-voting`; installed profile copy
  is `/home/fayaalink/.hermes/profiles/seha-bot/plugins/seha-voting`.
  Native Hermes handlers use its existing polling connection; no second consumer
  or core patch. `/votes [1–20]` defaults to five drafts. Like/ignore/clear and
  refresh callbacks verify live membership and persisted issued-card identity.
  The `seha_voting` Telegram toolset exposes only read-only `seha_coverage_votes`
  reasoning in the approved profile/group. Existing founder-only Ghost publishing
  access remains configured separately.
- Preserve `<profile>/seha-voting/messages.sqlite3`. Telegram actors are not Ghost
  staff. Message-edit failures never resend votes; transport retries reuse the
  exact callback. HTTP calls suppress credential-bearing errors, refuse redirects
  and use a non-default User-Agent for the canonical Cloudflare boundary.
- Coordinated backup: `/srv/backups/epinews-telegram-20261015-190910` (0700).
  Held `seha-bot`, worker, backend, Ghost and ChangeDetection writers; saved
  `postgres.dump`, `ghost.sql`, `content.tar.gz` (ChangeDetection/Ghost content),
  and `source-config-profile.tar.gz` (source, deployment config/theme and full bot
  profile). PostgreSQL/MySQL remained running for logical dumps. Restored unchanged
  Ghost/ChangeDetection containers after backup; rebuilt only the backend target
  using explicit production Compose/private env files and canonical build context.
  Backend/worker now run the updated image; worker and `seha-bot` resumed.
- Before worker/bot resumption, story snapshots, feedback history and publication
  markers matched the saved fingerprint; all native Ghost post/tag fields and the
  persistent exported theme matched. Existing worker environment matched apart
  from the two new Telegram keys. All 52 unrelated running Docker containers and
  the `idirs` gateway retained identity/start state. Services are healthy.
- Acceptance: 310 isolated-smoke tests passed (two opt-in checks skipped), including
  23 adapter/tool checks; real native Ghost shared votes/clear, actor provenance,
  live draft/Page/published/scheduled boundaries, callback replay/conflicts and
  no post mutation passed. PostgreSQL/backend recreation retained event history,
  votes and replay protection. Persistence comparison excludes only author login
  clocks; post `updated_at` and content remain checked. Smoke worker stays Created.
  The stale broader-suite prompt fixture was aligned with the already-approved
  Arabic prompt; generation behavior was unchanged.
- Live canonical API read five managed drafts and individual state; anonymous,
  operator-token-to-bot and bot-token-to-operator isolation checks passed, alongside
  health/retired-workspace/feed/Content API privacy. Native Hermes validation/doctor
  passed; enabled plugin, toolset and Telegram polling confirmed. A native SDK card
  was posted and bound in group message **53**. Actual human like/ignore/clear
  callbacks persisted; current group membership, issued-card binding, unique
  callback IDs, separate provenance and identical bot/staff-backend shared state
  were verified. Evidence is `human-click-verification.json` in the backup.
  No production votes were cast by the agent.

Rollback image: `epinews-backend:before-telegram-20261015-190910`.
Hold worker and `seha-bot`; restore the backed-up backend source and deployment/
profile configuration, disable/remove this new plugin, retag the rollback image
as `epinews-backend:fayaalink`, and recreate only backend/worker using explicit
production Compose files. Verify API/public health, then restore original running
states. Keep current data and nullable Telegram columns/history; do not restore
dumps unless accounting for all editorial/processing changes since the backup.
Preserve card state if re-enabling; otherwise old buttons become inactive and
members can issue fresh cards with `/votes`.

## Arabic editorial generation prompt — 2026-10-15

User authorized commit, push and production deployment of `1fd0125`.
The story-generation prompt now includes the approved skill-derived MSA editorial
guidance, factual-fidelity priorities and two-paragraph structure. Model, request
inputs, validation, retries and delivery gates are unchanged.

- Rebuilt only the backend target from `/srv/apps/source/SehaRadar`; recreated
  backend/worker using the deployed root/overlay Compose files and private `.env`.
- Coherent backup: `/srv/backups/epinews-arabic-prompt-20261015-175757` (0700),
  containing source/configuration, all four data stores, container inventory,
  SHA-256 manifest and deployment evidence. Writers and both databases were stopped
  for the data archive. Rollback image:
  `epinews-backend:before-arabic-prompt-20261015-175757`.
- Verified backend/worker runtime source hashes against the committed prompt,
  matching images, healthy backend/Ghost, running worker, zero restarts and unchanged
  runtime environment values. All 52 unrelated running containers retained IDs and
  start times. Existing production theme/feedback mounts remain intact.
- Public health, news/weekly navigation, Ghost, shared CSS, root/admin redirects,
  retired staff routes, blocked feeds/Content API/previews and operator authentication
  checks passed. Local isolated smoke passed all 12 protocol tests, including
  prompt JSON-example escaping, character boundaries and invalid-output retries.
  No live-model Arabic-quality comparison was performed.

For prompt-only rollback, hold the worker, retag the rollback image as
`epinews-backend:fayaalink`, restore the previous `services.py` from the source
archive and recreate backend/worker without building. Verify health before resuming
processing. Preserve current databases/content; full data restoration requires
accounting for all editorial/delivery changes since the backup.

## Draft-list coverage voting — 2026-10-15

User authorized production deployment and explicitly waived a new backup.
Deployed `f20bbcb`'s feedback JS/CSS plus the tested content-versioning installer.
Managed EpiNews drafts expose thumbs beside the native edit icon; selected-click
clears the shared vote. Unmanaged drafts remain excluded, with no eligibility flicker.

- Production's deployed Compose overlay mounts
  `/srv/apps/source/SehaRadar/deployment/{epinews-feedback-v1.js,epinews-feedback-v1.css,install-feedback-v1.cjs}`
  read-only at their matching `/opt/` paths. Preserve these mounts until the
  production image packages the updated assets and installer.
- Ghost assets use one-year immutable caching. The installer now adds a combined
  JS/CSS content-hash query to both URLs; deployed version is `d953eadba712`.
  Legacy references migrate, changed assets change the version, and repeated
  installation is idempotent. Smoke bridge/installer regression checks passed.
- Held worker, recreated only Ghost with explicit deployed Compose/private
  environment files, then restored the existing worker container. Image unchanged;
  Ghost healthy. All post fields checked and the persistent theme artifact matched
  before/after; all 58 other running containers retained IDs/start times.
- Live HTML references and public asset hashes matched the deployed source.
  Health/news/weekly/Ghost, root redirect, anonymous feedback/operator protection,
  retired workspace and blocked RSS/Content API checks passed. Browser was signed
  out of production; authenticated live voting was not verified. Full draft-list
  voting and desktop/mobile checks previously passed in isolated smoke.
- Initial read-only post-fingerprint check hit a MySQL client encoding error;
  original overlay and worker state were restored before retrying with UTF-8.
  No new backup or database/content migration was performed.

Rollback without restoring data: hold worker, remove these three added mounts
from the deployed overlay, recreate only Ghost with the unchanged image and
explicit production Compose/environment files, verify health/public pages, then
restore worker state. The image retains its original editor-only feedback assets.

## Article citation dates — 2026-10-15

User authorized date-only citations on existing and future published articles.
`weekly-citation-date-v1.hbs` formats recognized capture/source citations as
`DD-MM-YYYY` and removes their labels in the public browser view. Original Ghost
content, source links and machine-readable `datetime` values remain intact;
raw HTML and native Ghost editing retain the saved citation. Calendar dates are
formatted without timezone conversion. The shared content selector also covers
article citations included in weekly issues.

- Weekly installer adds the partial idempotently; Dockerfile packages it.
  Production persists it in the exported theme alongside its `default.hbs`
  reference. The deployed overlay additionally mounts the new source partial
  read-only at `/opt/weekly-citation-date-v1.hbs`; preserve this mount until an
  image containing the partial replaces the current image.
- Backup: `/srv/backups/epinews-citation-date-20261015-165355`, preserving original
  installer, overlay, exported layout and container inventory. Held worker,
  recreated only Ghost with explicit production Compose/environment files,
  verified public pages, then resumed worker. All 59 other container IDs stayed
  unchanged; no post or database updates.
- Smoke: runnable `check_citation_date.mjs` browser checks passed capture/source
  dates, leap day, attribution/timestamp preservation, unrelated content and
  idempotency. Theme installer repeat-install and Ghost 6 gscan passed. Refreshed
  the older smoke runtime routing/navigation scripts to current repository
  versions; public HTTP routing/privacy checks passed. Smoke worker stayed held.
- Production: all ten articles on the first news page displayed date-only
  citations. The reported capture timestamp displays `15-10-2026` at 1440/390px
  without horizontal overflow. Public pages, staff/API/feed/preview privacy,
  health and installed Ghost 6 gscan passed.

Rollback: hold worker; restore backed-up overlay, installer and exported layout,
remove the exported citation partial, recreate only Ghost using explicit
production Compose/environment files, verify public pages, then resume worker.
Keep Ghost content/database state intact.

## Unused theme settings — 2026-10-15

User authorized fixing the active theme's `GS100-NO-UNUSED-CUSTOM-THEME-SETTING`
error. Removed unused `feed_title` and `publication_cover_style` declarations and
the unreferenced `partials/cover.hbs` from the persistent production theme artifact.
Updated `deployment/install-weekly-access-v1.cjs` to apply the same cleanup to
`edition-epinews-ea97608` during normal theme installation; legacy Manfath cleanup
remains scoped to `feed_title`.

- Backup: `/srv/backups/epinews-theme-settings-20261015-164112`, containing the
  prior installer, exported theme, installed theme and container inventory.
- Held worker, restarted only Ghost using the explicit production Compose files
  and private environment, then resumed worker after validation. No image rebuild
  or database/content migration. Only the manifest and unused cover partial
  changed in the exported theme; all other manifest values were preserved.
- Isolated smoke: installer regression, repeat-install idempotency, installed
  Ghost 6 gscan and anonymous public routing/privacy checks passed; worker held.
- Production: reproduced exactly the two reported failures before deployment;
  installed Ghost 6 gscan now has zero errors. Public routing/privacy checks passed
  with a browser User-Agent; Ghost healthy and worker running. All 58 other
  running containers retained their IDs/start times.

Rollback: hold worker, restore the backed-up installer to its source path and
`exported-theme` to `/srv/docker/epinews/production-theme/edition-epinews-ea97608`,
restart Ghost with the explicit production Compose/private environment files,
verify public pages and resume worker. Startup installs the restored artifact;
preserve current databases and content.

## Generation retry retirement — 2026-10-15

User authorized deployment of the two-attempt generation-job limit: initial
attempt plus one retry after 30 seconds, then terminal `retired`. Capture,
screening and expired claims consume the same budget. Publication, assessment
and discovery retries remain independent.

- Deployed only `backend/newsletter/{app,db,worker,services,baseline_backfill}.py`;
  rebuilt the backend target from `/srv/apps/source/SehaRadar` and recreated
  backend/worker with the explicit production Compose files and private `.env`.
- Coherent backup: `/srv/backups/epinews-retry-20261015-161738` (0700), containing
  `source-config.tar.gz`, `data.tar.gz`, the predeployment container inventory and
  data-verification records. All EpiNews writers and both databases were stopped
  for the four-store backup. Rollback image: `epinews-backend:before-retry-20261015-161738`.
- Worker retired jobs 522, 738, 739, 746, 753, 759, 765 and 766 on its first pass,
  without another attempt. Historical counts (8 for 522, 7 for the others), saved
  evidence and errors remain intact; each received one `generation_retired` event.
  A subsequent synchronization left these states unchanged; retry returned 409.
- Before worker resumption, all 418 completed jobs, all story rows and existing
  delivered Ghost identity markers matched the saved baseline. Hourly discovery,
  Jev, approval-required draft-first mode and Sunday newsletter schedule remain
  enabled. Backend/worker have zero restarts; affected services are healthy.
- Public health/news/weekly/Ghost pages, root/admin redirects, operator
  authentication and retired staff/feed/Content API boundaries passed. All 52
  unrelated running containers retained IDs/start times. Local evidence: 276
  backend tests (2 skipped), actual ingestion/retirement smoke and job persistence
  across database/backend recreation. Full smoke runner's Ghost rebuild remains
  blocked by the separately missing `docs/brand/seharadar-logo-circle.png` asset.

Rollback requires holding writers, restoring the matching four-store backup
coherently, restoring source/configuration and the rollback image, then verifying
non-processing services before resuming the worker. Do not run the old worker
against retired rows: its source synchronization can requeue them. Restore only
before accounting for any content or delivery changes made after this checkpoint.

## Homepage routing — 2026-10-15

User authorized deployment of `/` → HTTP 301 `/news/`. Latest weekly issue now
renders at `/weekly-newsletter/`, with header/footer navigation updated. Native
news pagination, article URLs and weekly archive remain unchanged.

- Updated only `deployment/{weekly-access-v1.cjs,install-weekly-access-v1.cjs,weekly-navigation-v1.hbs}`
  in `/srv/apps/source/SehaRadar`. Production's Compose overlay mounts both CJS
  files read-only at their matching `/opt/` paths, retaining the existing image.
  Preserve these mounts when replacing the overlay. The navigation partial is
  persisted in `/srv/docker/epinews/production-theme/edition-epinews-ea97608/partials/`.
- Held worker, recreated Ghost with the explicit production root/overlay/private
  environment files, then resumed worker after public routing/privacy passed.
  Ghost is healthy; all 58 other running containers retained IDs/start times.
- Public HTTP checks passed root 301, news/weekly navigation and pages, retired
  staff 410, blocked feeds/Content APIs, admin redirects, shared assets and health.
  Cloudflare blocks urllib's default user agent (1010); checks passed with a
  browser user agent and real browser navigation, without changing Cloudflare.
  Rendered news and genuine empty weekly page passed at 1440/390px with no
  horizontal overflow. Populated weekly content was verified in isolated smoke.
- Configuration backup: `/srv/backups/epinews-home-20261015-155811` (0700), preserving
  the prior overlay/startup script, source files, native `routes.yaml`, exported
  and installed navigation partials, and container inventory. No database/content
  migration or full image build was performed.

Rollback: hold the worker; restore the backed-up overlay, three source files,
`routes.yaml` and both navigation partials to their original absolute paths
(backup retains the path tree). Recreate only Ghost using the explicit production
Compose files and private environment file; verify `/` renders weekly and
`/weekly-newsletter/` redirects there, then resume worker. Preserve all volumes
and current article/content state.

## Production domain — 2026-10-15

User authorized `https://seharadar.com` as the canonical production origin, with
`https://epinews.fayaa92.sa` returning HTTP 308 to the same path and query on the
new domain, including the shared Caddy and Cloudflare Tunnel restarts.

- Cloudflare zone `seharadar.com` has active Universal SSL. Its proxied apex CNAME
  points to `b7e1266e-5289-4ccd-8687-0bad03ed37c1.cfargotunnel.com`; DNS record ID
  is `8d53fe9c7e94293f084fc2a68dbc64c5`. The existing old-domain DNS is preserved.
  Cloudflare Always Use HTTPS was changed from `off` to `on` for the new zone.
- `/srv/data/cloudflared/config.yml` adds exact hostname `seharadar.com` through
  `http://caddy:80`. `/srv/docker/caddy/Caddyfile` routes that host to
  `epinews-ui:8080` and redirects the old hostname using
  `redir https://seharadar.com{uri} 308`. No `www` record was added.
- `/srv/docker/epinews/.env` persists `GHOST_PUBLIC_URL=https://seharadar.com`.
  The deployed overlay persists `BASE_URL=https://seharadar.com/changedetection`.
  Backend, Ghost, UI, ChangeDetection and worker were recreated without builds;
  the worker was stopped during canonical-origin mismatch, then resumed after
  an authenticated Ghost integration read returned new-origin post URLs.
  Hourly discovery, Jev and draft-first settings were preserved.
- Source/build context remains `/srv/apps/source/SehaRadar`; use the deployed
  root/overlay/private environment explicitly from `/srv/docker/epinews`.
  Historical source paths and old public URLs below describe earlier checkpoints.

### Domain cutover checks

- Caddy, tunnel ingress and production Compose validation passed before activation.
- HTTPS root/health and path/query-preserving old-domain redirects passed.
  Backend, Ghost, UI and ChangeDetection report healthy; worker is running with
  the new origin. All 53 other running containers retained their IDs/start times;
  AiNews health returned 200.
- Read-only `check_weekly_http.py` passed against the new public origin: three
  tabs, news/root, retired staff 410s, Content API/feed/sitemap privacy, admin
  redirects and shared assets. Cloudflare rejects the default Python-urllib
  User-Agent with 403; this run used `curl/8.7.1` as its User-Agent without
  changing Cloudflare security settings or the test file.
- Authenticated integration read and five published article URLs passed; no draft
  posts were returned by the scoped draft inventory. Anonymous operator access
  returned 401; ChangeDetection redirected to login and its anonymous API was
  denied. Browser news/root/article rendering at 1440/390px had canonical new-domain links,
  no horizontal overflow or broken images. Native Ghost's new-origin sign-in
  form and assets loaded; an owner login/edit/upload cycle was not performed.
  The weekly archive returned the expected 404 with no published weekly issue.

### Domain rollback

Private configuration copies are in
`/srv/backups/epinews-domain-20261015-120525` (`0700` directory): `Caddyfile`,
`tunnel.yml`, `epinews.env`, root/overlay Compose copies, `files.json` with source
paths, and the pre-cutover container inventory. This is a configuration backup,
not a database/content backup; no content migration was performed.

If rollback is needed, stop the production worker; restore those configuration
files to their recorded paths, preserving permissions; validate Compose, Caddy
and tunnel ingress; recreate backend/Ghost/UI/ChangeDetection using the explicit
production Compose files and private environment; restart Caddy and cloudflared;
verify the old origin and authenticated integration before resuming the worker.
Remove only the apex DNS record identified above if withdrawing the new domain.
Restore the new zone's Always Use HTTPS setting to `off` if fully reverting it.
Shared routing restarts require user authorization. Keep all data volumes,
integration IDs, publication markers and the persistent production theme intact.

## Production runtime update — 2026-10-15

- On `fayaalink`, new-article discovery now runs every hour per source:
  `DISCOVERY_INTERVAL_HOURS=1` is persisted in `/srv/docker/epinews/.env`.
  Only the worker was recreated for this cadence change; its running process
  confirmed `discovery_interval_hours=1.0` and assessment enabled, with zero restarts.
- `POLL_INTERVAL_SECONDS=30` remains active. Each synchronization pass imports
  unseen ChangeDetection snapshots, but new-article discovery runs only when due.
  Passes include synchronization and up to ten sequential generation jobs before
  the 30-second sleep; this is not an exact 30-second synchronization timer.
  ChangeDetection's website-check schedules remain separately configured there.
- `DISCOVERY_NEW_ONLY=true` and `EPINEWS_GHOST_ONLY=true` were verified in the
  running worker. First discovery baselines existing URLs; eligible new stories
  are delivered as Ghost drafts, not automatically published.
- The user recreated the backend and then the worker after enabling assessment.
  Both confirmed Jev enabled with model `jev-1.13.0`; rubric is `draftability-v1`.
  A direct provider check using saved story 600 returned a valid response but
  confidence `0.02`, below the `0.7` draftability gate. Nothing from that check was
  saved or delivered. It verifies connectivity, not a complete automatic
  generation → Jev → Ghost cycle.
- Worker startup checks confirmed synchronization activity and a processing job.
  Renderer 502 and synchronization-retry warnings were also observed; successful
  requests followed. No full automatic delivery-cycle acceptance was recorded.

## Authorized LIVE deployment — 2026-10-14

Deployed to `https://epinews.fayaa92.sa` with explicit user authorization for this
deployment and server worker startup after checks. This installation is separate
from the old `/opt/seharadar-test` deployment; its issues remain open.

- Coordinated migration backup: `/srv/backups/epinews-migration-20261014-180727`.
  Cutover preserved 19 sources and zero stories/jobs, Ghost's existing one published
  post and one draft Page, the owner, existing **Newsroom publisher** integration,
  active Manfath (`manfath-newsroom`) theme and uploaded logo.
- Server worker is started with `EPINEWS_GHOST_ONLY=true`,
  `EPINEWS_REQUIRE_APPROVAL=true` and `GHOST_PUBLISHING_ENABLED=true`. Generation
  provider configuration was privately reused from AiNews; assessment was
  disabled at cutover, matching local (superseded by the update above). Local
  worker stays held and local app writers are currently stopped.
- Only the web UI joins `caddy_default` as `epinews-ui`; ChangeDetection stays on
  loopback port 19502. Its password-protected dashboard is proxied by UI at
  `https://epinews.fayaa92.sa/changedetection/`. Existing Cloudflare wildcard
  configuration was unchanged.

### Recorded checks and remaining scope

- Local backend suite: 241 tests, two skipped; Ghost route-boundary checks passed.
- Dedicated synthetic smoke passed all phases across resumed checkpoints: initial
  inherited-assessment test-environment drift was fixed, Docker EOF was resumed,
  and the stale old-root pagination assertion moved to `/news/`. Final
  `RealGhostTests` passed 2/2 and persistence passed.
- Live external HTTP checks passed privacy boundaries, three public tabs and
  retired mutation HTTP 410. Provider `/models` contained the configured model;
  authenticated integration read was valid. Native owner login, editor read and
  private workspace returned 200. Live 1440/390px inspection found no horizontal
  overflow and confirmed canonical media. Remote database/service-recreation
  preflight was repeated and passed.

- Final preservation checks passed: all 49 previously running non-Caddy
  containers retained their IDs/start times and remained running; AiNews and
  EpiNews health returned 200.
- Initial worker discovery initialized 18 sources and baselined 483 existing
  article URLs without creating historical jobs. UN News — Health's preserved
  RSS URL returns 404; repair that source separately. No live generated article
  has been delivered yet.

These scoped checks do not establish blanket
admin-retirement acceptance or close old test-server issues. This documentation
follow-up records supplied evidence, without rerunning deployment or tests.

## Paths and configuration

- Source/build context: `/srv/apps/source/SehaRadar`. Deploy the user-approved,
  tested source revision; exclude local secrets, backups and data. Preserve the
  deployed overlay's persistent production-theme mounts when updating Compose.
- Configuration: `/srv/docker/epinews/docker-compose.yml` (root Compose copy),
  `/srv/docker/epinews/fayaalink.compose.yml` (overlay copy), and
  `/srv/docker/epinews/.env` (private, mode `0600`).
- Data: `/srv/data/epinews/{postgres,changedetection,mysql,ghost-content}`.
  Create all four directories before startup. Named local-driver volumes are
  `epinews_database`, `epinews_changedetection`, `epinews_ghost_mysql`, and
  `epinews_ghost_content`; root `newsroom_*` external volumes are overridden.

Use Compose 2.24.4+ for `!override`/`!reset`. Always supply both files and the
private interpolation file explicitly:

```sh
docker compose --project-directory /srv/docker/epinews -p epinews \
  --env-file /srv/docker/epinews/.env \
  -f /srv/docker/epinews/docker-compose.yml \
  -f /srv/docker/epinews/fayaalink.compose.yml config --quiet
```

Start from `.env.example`, set real credentials privately, and run
`chmod 0600 /srv/docker/epinews/.env`. Set:

```dotenv
GHOST_PUBLIC_URL=https://seharadar.com
EPINEWS_GHOST_ONLY=true
EPINEWS_REQUIRE_APPROVAL=true
GHOST_PUBLISHING_ENABLED=true
```

Configure `APP_TOKEN`, PostgreSQL/MySQL passwords, ChangeDetection API key,
generation provider, and the existing Ghost integration's **Admin API Key**.
Configure staff SMTP per `deployment/GHOST.md`. Root environment interpolation
remains intact; explicit root `environment` values take precedence over service
env files. Backend and worker replace `.env.local` with the private deployment
`.env`. Avoid printing resolved configuration containing secrets.

The deployed overlay must also set ChangeDetection's
`BASE_URL=https://seharadar.com/changedetection`; it is independent of
`GHOST_PUBLIC_URL`. Keep the internal Ghost and ChangeDetection service URLs
unchanged. Staff use `https://seharadar.com/ghost/`; sign in again on the new
domain because old-domain browser sessions do not transfer.

Native Ghost `/ghost/` is the sole editor. Draft-first delivery plus human
publication governs public news and weekly inclusion; newsletter email sending
is external. Preserve the active theme and public-news navigation.

## Initial start and verification

Build/start only non-processing services:

```sh
docker compose --project-directory /srv/docker/epinews -p epinews \
  --env-file /srv/docker/epinews/.env \
  -f /srv/docker/epinews/docker-compose.yml \
  -f /srv/docker/epinews/fayaalink.compose.yml \
  up -d --build --wait database ghost-db browser changedetection backend ghost ui
```

Only `ui` joins external `caddy_default`, with alias `epinews-ui`; it retains
the private project network and publishes no host port. All source-built images
use `epinews-{backend,changedetection,browser,ghost,ui}:fayaalink`; worker shares
backend. ChangeDetection retains `127.0.0.1:19502`; UI proxies `/changedetection/`
with `USE_X_SETTINGS=1` and canonical `BASE_URL`. Native password login protects
the dashboard. The private `/srv/docker/epinews/changedetection-auth.env` contains
`SALTED_PASS` in ChangeDetection's native salted-hash format; the generated login
password is in `/srv/docker/epinews/changedetection-password` (both mode `0600`).
Retrieve the password over SSH; never commit or log either file. Provision these
files before starting with the overlay. API key authentication remains enabled.

Verified on 2026-10-14 after the user-authorized dashboard exposure: HTTPS
`/changedetection` redirects to native login, CSS/JavaScript load under the prefix,
settings/backups require login, anonymous API access returns 403, and generated
password login opens the preserved watch list. All 19 watches survived container
recreation; ChangeDetection/UI are healthy and `nginx -t` passed. Read-only check:

```sh
python3 tests/newsletter/check_changedetection_proxy.py --url https://seharadar.com
```

On the server, add `--password-file /srv/docker/epinews/changedetection-password`
to verify native login without printing the password. Configuration rollback
copies have suffix `.before-changedetection-20261014-193449`; restore the UI template
and overlay copies, then rebuild UI and recreate only UI/ChangeDetection.

Before processing, verify service health, database/content persistence,
authenticated backend access and Ghost integration reads. Verify native Ghost
login/editor/uploads, `/admin` redirects, retired mutations returning 410,
three-tab public news/latest/archive behavior, and draft/scheduled/staff privacy.
Inspect populated and empty layouts at desktop/mobile widths. Do not publish
fabricated articles or drain the outbox to test credentials.

After verification and explicit processing approval:

```sh
docker compose --project-directory /srv/docker/epinews -p epinews \
  --env-file /srv/docker/epinews/.env \
  -f /srv/docker/epinews/docker-compose.yml \
  -f /srv/docker/epinews/fayaalink.compose.yml \
  --profile processing up -d --build worker
```

Profile gating controls creation, not an already-running worker. Keep the local
development worker held; these instructions do not authorize resuming it.

## Caddy route and rollback

In `/srv/docker/caddy/Caddyfile`, preserve `auto_https off`, `admin off`, the
existing `proxy_headers` snippet and unrelated routes. Inside the existing `:80`
block, the production handlers are:

```caddyfile
@epinews_legacy host epinews.fayaa92.sa
handle @epinews_legacy {
    redir https://seharadar.com{uri} 308
}

@epinews host seharadar.com
handle @epinews {
    reverse_proxy epinews-ui:8080 {
        import proxy_headers
    }
}
```

Cloudflare terminates public TLS; the existing tunnel forwards the canonical
hostname to Caddy over HTTP. Retain the tunnel's old wildcard ingress and DNS
for the legacy redirect. See [domain rollback](#domain-rollback) for the actual
cutover backup and Cloudflare changes.

Back up the current Caddy configuration. Validate the candidate using the
installed Caddy binary/container (`caddy validate --config <candidate-path>
--adapter caddyfile`), with its actual mounts and environment. With the admin API
off, apply through an explicitly approved restart of the existing Caddy service,
not an API reload. Verify HTTPS, canonical redirects, health and Ghost uploads.
On failure, restore the saved configuration, validate it, and perform the
approved restart again; verify existing sites recover. Shared Caddy restart
affects other sites and requires its own approval.

## Coherent backup and recovery

Use the same two Compose files and private `--env-file` for every operation.
Stop worker, backend, ChangeDetection and Ghost writers, then stop PostgreSQL
and MySQL cleanly. Back up all four data directories together, retaining owners,
modes and a shared recovery point; also protect the deployment `.env` and record
the source/configuration revision and image identities. Ghost settings/theme
activation live in MySQL and must stay paired with Ghost content.

Restore all four stores coherently into stopped services, then start and verify
non-processing services before any authorized worker restart. Preserve named
volumes; never use `down -v`. Rolling back images/configuration after a schema
change may require restoring the matching coherent backup. Keep processing
held during recovery.
