# SehaRadar operators

## Managed-draft acceptance — isolated staging verification, 2026-11-07 (`SehaRadar-afpj`)

`draft_actions.accept_staff_feedback` and `accept_telegram_feedback` own the modern
acceptance protocol: connection/session lock, eligibility and statement preflight,
atomic feedback plus intent, then the initial Ghost mutation or read-only replay
reconciliation. Routes retain authentication, input validation and their existing
response contracts. Staff and Telegram replay semantics remain different; operator
feedback and legacy explicit publication retain their existing behavior. See
`CONTEXT.md` for the domain terms.

- Baseline `90d9b26`: all **60** existing focused tests passed. Refactored image:
  **65 tests passed, zero skips**, including direct acceptance checks for committed
  intent visibility, lock retention/release and transaction rollback. Three new
  route-level compatibility tests also passed against the baseline image.
- Actual Ghost **6.67.0** passed six expert-statement scenarios and the existing
  staff/Telegram/native-bridge publication/deletion checks, including edited-content
  preservation, uncertain outcomes, first-action conflicts, deletion tombstones,
  no-repeat-write replay and Page reconciliation.
- Both persistence harnesses passed after actual PostgreSQL, MySQL, Ghost, backend
  and UI recreation. Fixture-scoped SQL, posts, absent deletions, feedback and image
  bytes were preserved. Initial draft-harness comparison differed only in six
  related membership-tier timestamps updated by Ghost startup; it now normalizes
  those clocks like the existing expert harness. A fresh checkpoint and recreation
  passed the corrected comparison. All other tier and article fields remain checked.
- Application image `c9c93c79bbe62a57ef732b1ae16da34258ef7c1280926ad27b430778b9a9fa48`
  bakes all 33 source modules over the retained smoke dependency image; all eight
  direct dependency versions match `backend/requirements.txt`. No application source
  mount was used. Ghost/UI used retained images with current bridge mounts.
- Fresh volumes: `epinews-smoke-afpj-20261107-acceptance_{database,ghost_mysql,ghost_content,smoke_state}`.
  Synthetic credentials only; no private application env file or live provider calls.
  All started services stopped; worker remains Created on the matching application
  image. Fifty-six other container identities were preserved. Local health passed.
- Independent code and harness reviews found no blocking issues. Full application
  suite, browser presentation and live Telegram/provider behavior were not tested.
  Production rollout evidence belongs in `FAYAALINK.md`.

## Expert statement — isolated staging verification, 2026-10-29 (`SehaRadar-x5ya.1`)

**Staging evidence, not rollout acceptance:** the requested backend suites have
**60 passes / zero skips** after the stale-card regression test was updated to
cover the statement prompt and delayed rejection. No production access, commit or push.
The smoke worker remained Created throughout; normal local `epinews` was untouched.
Only synthetic articles, users, images, Telegram transport and provider configuration
were used. All started smoke services and auxiliary reader/TLS containers were
stopped after verification; volumes and evidence are retained.

- Built current backend/Ghost/UI successfully. Backend/held worker image
  `04af64fcb0acce6230fb7583682457b704e2212cf59367340f2b62ee38f04d4a`;
  Ghost `11d4526332b1b3d8365e0d7470a713be4c1cdfd19a513bba522b41e3f83f573c`;
  UI `9fac823f69eda2b0ac7f56fc042cf82543d58a6a8de947bdebd62f3466e58500`.
  Backend code came from the image, without an application source mount.
- Ran `test_expert_statement`, `test_telegram_feedback`, `test_staff_feedback`
  against real disposable PostgreSQL schemas: final **60 tests, zero skips, all
  passed in 17.871 seconds** on the same built backend/retained staging database,
  rerun with the current plugin mount after durable original-card acknowledgement
  and independent SQLite retry columns were added.
  The initial run had 59 passes and one outdated assertion.
  `test_card_vote_after_manual_edit_and_publish` now verifies like/ignore retain
  immediate stale-card handling; statement opens a ForceReply with no backend
  request, then the initiating user's reply reaches the real backend and receives
  **409 / `post_not_draft`**. The stale-result notice is delivered to that reply,
  the prompt closes durably, and restarting/retrying neither submits nor sends
  twice. Ghost fields remain exact, Ghost requests remain GET-only, and no SQL
  feedback/action/publication row is created. No new button is skipped.
  Initial `/checks` mounting also failed the plugin's repository-relative import;
  the final runs used `/workspace/...`. Only PostgreSQL was resumed for the final
  rerun and was stopped afterward; the worker remained Created.
- New reproducible `tests/newsletter/check_expert_statement_real.py` passed six
  real-Ghost cases: atomic statement+publish, concurrent duplicate callbacks,
  competing callback identities, lost response after a successful native PUT,
  genuine revision collision, and rejection of an existing statement card.
  Each accepted publication used exactly one PUT containing status, current
  timestamp, revision and Lexical body. Existing edited Lexical children, HTML
  suffix, title/slug/excerpt/image/tags were preserved; escaped statement text and
  originating reply ID were committed before the Ghost write. Replays never
  rewrote Ghost; changed callback text was rejected.
- Final `r3` persistence save/check passed after actual recreation of PostgreSQL,
  MySQL, Ghost, backend and UI. Six fixture-scoped SQL tables/current feedback,
  full post payloads and SHA-256 image bytes matched; settled callbacks replayed
  without Ghost HTTP and without changing the checkpoint. Only author
  `last_seen`/`updated_at` and membership-tier `updated_at` are normalized: native
  login/startup changes those related clocks, not article content. This is scoped
  fixture persistence, not a full-database fingerprint comparison.
- Native offline `check_fast_track_native.py` passed actual Hermes
  `9dd6634c5635321cf38840cc30e9b51226689128` discovery/PluginManager, profile/tool
  registration, PTB routing, source/image flows and reconnect/unload supervision
  in network-none Docker (Python 3.12.12, PTB 22.8, PDFium 5.14.0). The doctor's
  non-profile tool warning is expected; named-profile registration passed.
  Final review added durable original-card acknowledgement: terminal outcomes
  replace the original card and remove its buttons; failed Telegram edits retry
  independently across restart without repeating the publication POST. Telegram's
  already-modified response acknowledges an applied edit. All **80 plugin tests
  passed, zero skips**, including actual PTB statement routing and card-edit
  failure/restart cases. The native offline check passed again after this change.
  No live Telegram reception or production Python 3.14 runtime was tested.
- Standard `docker build public-web` remains blocked: the pre-existing weekly
  print test needs `/deployment/weekly-print-download-v1.js`, absent from that
  build context. Both the Dockerfile and failing test import are present in
  committed HEAD and unchanged by this feature (weekly-print history
  `23d89d7`/`338a0fb`). Open follow-up **`SehaRadar-u7ov`** tracks this pre-existing
  packaging defect; no unrelated fix was applied. A temporary root-context staging recipe included the deployment
  fixtures and passed typecheck, **54 reader tests / 1,585 assertions**, and Vite
  build. Actual reader image
  `668c1c281fcb92c88fb705198a4032ff9262066c84f086dd3abdb9d2483adcc4`
  served smoke Ghost Content API data locally. No Worker deployment occurred.
- Ego Browser screenshots and DOM assertions passed and were visually inspected
  for reader and origin at **1440×1000 / 390×1000**: one statement below the
  headline/before the image, literal escaped script text, preserved newline,
  decoded synthetic 1200×800 image, retained body/citation, no horizontal overflow.
  Reader rejects HTTP image URLs, so a loopback-only HTTPS image proxy on 19443
  served smoke media; certificate verification was disabled only in the test
  browser session for its self-signed certificate. Reader/origin ports were
  19300/19080. These screenshots used the retained `r2` duplicate fixture after
  an explicit image-only edit; the independent final `r3` checkpoint is unchanged.

**Concurrency limitation (`SehaRadar-zipr`):** Ghost 6.67.0 compares `updated_at` at whole-second
precision. The initial same-second edit did not conflict. The distinct-second
collision passed with editor content retained and action `failed`; this does not
prove protection against same-second Ghost editor races. Initial fixtures and
failure evidence were retained, not reset. API integration uses the built FastAPI
app through TestClient with real SQL/Ghost; it is not a live Telegram-to-HTTP test.

Fresh prefix: `epinews-smoke-expert-statement-20261029`. Earlier
`epinews-smoke-pdf-proxy-20261025` attachments/data remain preserved. The fresh
`*_smoke_state` volume retains `expert-statement-real-r3.json`, earlier runs,
`expert-browser.json`, four `expert-{reader,origin}-{1440,390}.png` screenshots,
browser script and staging/native/reader build recipes. Owner/integration caches
are private test credentials; do not print or commit them. For another new run,
use a fresh prefix; never reset existing actions to rerun `verify`.

Reproduce the check using the built backend, smoke network and state volume,
`DATABASE_URL=postgresql://epinews:smoke-postgres@database:5432/epinews`,
`APP_TOKEN=smoke-token`, `PYTHONPATH=/app:/workspace/tests/newsletter`, tests mounted
at `/workspace/tests/newsletter:ro` and deployment at `/workspace/deployment:ro`.
Run `python /workspace/tests/newsletter/check_expert_statement_real.py verify`,
then `persistence-save`, recreate only the five services above with the root and
smoke Compose files, and run `persistence-check`. For the retained final state set
`EXPERT_CHECK_STATE=expert-statement-real-r3.json` and use only persistence checks.
The staging override clears inherited private `env_file` entries and gives backend
and worker logs fresh-prefix volumes. Keep the worker held.

## Cumulative weekly surveillance — source-only, 2026-11-13 (`SehaRadar-jyqy`)

New weekly preparations build the surveillance table from every saved article in
previously issued weekly newsletters, plus every eligible article in the current
week. “Issued” means confirmed published in Ghost, not a failed preparation or an
unpublished draft. The first confirmed issue sets the coverage start; if no prior
issue exists, the current issue starts coverage. Known publication timestamps
remain evidence even after an issue is unpublished; older issues without a saved
publication timestamp are checked against Ghost. Missing historical snapshots or
failed reads stop preparation rather than silently shorten the history.

History, source dates and current input text are frozen in
`newsletter_digests.selection_inputs.surveillance` before extraction. Extracted
evidence and calculated rows are persisted before highlights and Ghost creation.
This uses the existing JSON column; no database migration is required. The
40-article highlights limit does not limit surveillance. Duplicate story identities
use their newest saved snapshot, and retries reuse the frozen history/results.
Unchanged observations, including stories without eligible figures, are reused
from the previous versioned extraction rather than re-extracted every week.

The display is **country / disease / aggregated number**, one row per country
and disease, with distinct labelled case definitions and deaths. Only compatible,
non-overlapping reporting periods are added. Repeated cumulative reports are not
added together; corrections may reduce a reported total. Unknown or incompatible
periods remain labelled as such rather than becoming a fabricated lifetime total.
The coverage dates describe the newsletter evidence window; individual source
totals may cover different dates, which must remain visible. Historical evidence
is saved weekly article text, not a fresh fetch from the original publisher.

Print preparation copies the current Ghost table and its notes, including manual
edits. It recognizes both the new country-first table and legacy disease-first
tables. Longer tables continue on labelled sheets after the Classic front/back;
country rows are not silently dropped to meet the old six-row limit. Preview and
approval still require readable, fitting copy. Frozen v1/v2 print HTML and existing
PDFs remain exact; newly composed print HTML uses v3.

This change applies to new digital preparations and newly prepared print versions.
Existing digital tables, saved retry inputs without surveillance, manual-takeover
issues and frozen print versions are not retroactively rewritten. For new automatic
drafts, hourly refresh updates the owned table with late approvals, corrected
article text or newly confirmed historical issues. Inputs and results join the
existing durable pending-update/reconciliation flow. Publication or native manual
takeover freezes both articles and table. Updating a legacy issue requires explicit
editorial work in Ghost.

User waived staging. No production rollout, provider call, commit or push was
performed. Renderer, backend/worker, native print assets and the origin/reader
branding CSS need a coordinated rollout; deploy the renderer's v3 support first.
The scoped table styles remove inherited gradients and keep all three columns
visible on mobile. The origin theme's persistent branding artifact must receive
the same CSS as `public-web/public/reader/brand/branding.css`.

Source verification on 2026-11-13:

- Final backend image `epinews-smoke-backend:jyqy` matches all three changed
  backend modules. Combined surveillance/digest/preferences/physical/native-weekly
  tests: **193 passed, one real-Ghost test skipped**, using disposable PostgreSQL,
  synthetic Ghost/provider transports and no retained application services.
- Backend and renderer Docker builds passed. Native print bridge, installer and
  DOM checks passed, including 100,000-character note bounds and legacy no-op saves.
- Renderer image `epinews-smoke-print-weekly:jyqy` matches runtime/template source.
  **38 distinct checks passed across the suite and a focused retry; one optional
  current-edition fixture skipped.** The full 39-test run had 37 passes and one
  15-second Chromium `set_content` timeout in frozen-v2 rendering; that exact test
  passed unchanged in isolation (10.258s including setup). The whole suite was
  not repeated. Actual 23-row continuation and 21k+ note PDFs preserve every row,
  word and source URL; frozen v1/v2 checks passed. Continuation screenshots were
  inspected under the local `jyqy-print-checks/` artifact directory.
- Reader: **55 tests / 1,627 assertions passed** and production build passed in a
  disposable offline Docker container. Existing configuration/bundler warnings
  remained; no Cloudflare deployment occurred.
- Actual synthetic eight-row digital render inspected at 1440px and 390px:
  table widths/scroll widths were respectively 720/720px and 350/350px,
  every column visible, no document overflow or white gradients, fonts loaded.
  Source anchors resolve; browser task finished. Preview artifacts are local
  `jyqy-digital-{1440,390}.png` in the OpenCode temporary directory.
- Disposable `epinews-smoke-jyqy-database` and its socket volume were removed.
  Retained smoke services stayed stopped and the smoke worker stayed Created.

Staging, live-provider interpretation, production historical-data coverage and
actual native Ghost end-to-end/recreation acceptance were not run. Literal quote,
quantity and date checks constrain extraction but cannot independently verify the
model's interpretation of geography, case definitions or reporting periods.

## Digital weekly manual editing — staging only, 2026-11-08 (`SehaRadar-in86`)

Not deployed. The live Week 44 issue has not been read or changed by this work.
Ghost 6.67.0 remains the only editorial dashboard.

1. Save and close the weekly draft in other windows. In Ghost's **Posts** list,
   choose **تحرير النشرة** beside the saved managed weekly draft.
2. Confirm **تفعيل التحرير اليدوي**. This is a one-way editorial handoff for this
   issue: automatic article refresh stops, while the same Ghost post, draft status,
   title, URL and source articles remain. Other issues are unaffected. Initial
   eligibility reads do not convert anything.
3. Edit paragraphs, headings and images directly in Ghost, not HTML source. Tables
   remain native HTML cards. Expand **ترتيب أخبار النشرة** to move complete articles
   up/down. The arrows also reorder the existing **أبرز أخبار الأسبوع** items to
   match the full articles, preserving their text and selected membership. Links
   identify the matching articles; ambiguous or missing associations require
   manual editing rather than a partial move. After editing, ordering **or Undo**, use Ghost's **⌘S / Ctrl+S** and
   confirm the saved state before leaving. Saving does not publish.

Conversion accepts only an unpublished saved managed issue containing one HTML
card. Mixed native documents, pending automatic writes, legacy identities and
stale versions are refused rather than flattened or overwritten. Save/close all
other editors first: the server cannot inspect unsaved work in another window.
There is no automatic switch back. The durable handoff lives in
`newsletter_digests.selection_inputs.weekly_editor` (no schema change); never
clear it casually to resume automation.

The ordering extension is pinned to Ghost 6.67.0's native Lexical editor. One H2
**جميع أخبار الأسبوع** and its top-level H3 article headings delimit movable
groups. Keep those levels for the outline; unsupported or ambiguous image
arrangements require native manual ordering. The image/title limitations are
disclosed inside the panel. Exact serialization checks reject unsupported nodes
instead of dropping content. Print preparation uses the same native section
heading after takeover and retains weekly-only text edits.

The shared weekly advisory lock and Ghost version guard cover conversion.
The per-issue freeze commits **before** the only Ghost write. Unknown or rejected
outcomes stay frozen; retries only reconcile saved state and never resend the
conversion. **تحديث الحالة** can durably confirm a proven conversion without a
second Ghost write. An unconfirmed outcome requires inspection/operator recovery.
Do not mistake the rollback of application code for a rollback of already
converted editorial data; older code does not understand the handoff.

### Isolated verification

Fresh retained prefix `epinews-smoke-weekly-editor-20261108`, project
`epinews-smoke`, normal Mac stacks unchanged; worker remains **Created**.
Use the root Compose file, `tests/newsletter/compose.smoke.yml`, then
`tests/newsletter/compose.weekly-editor.yml`, with `SMOKE_VOLUME_PREFIX` set
explicitly. Start only named services (`database ghost-db ghost backend ui`),
never a general `up`. Backend `:in86` and Ghost `:6iva` are built images without feature
source mounts. The overlay clears inherited private environment files.

Verified: 132 focused PostgreSQL-backed Python checks; Bun bridge/installer/UI
and native ordering tests; actual Ghost conversion, full content/source/image/
table preservation, real 409 and lost-response reconciliation; native browser
append/edit/reorder with exact node preservation, Undo and explicit save;
desktop 1440px/mobile 390px controls and no horizontal overflow; real digital-to-
print candidate reads; eight live smoke routing/auth boundaries. Exact rows in
all 39 public PostgreSQL tables and full issue/source-post data survived recreation
of all five services with the manually edited draft. All 373 retained volumes
and 61 unrelated container IDs/status/start times were preserved.
The final fingerprint check used a fresh quiet snapshot after testing: later HTTP
or regression traffic can append monitoring audit rows, so compare a snapshot
across recreation, not across additional test runs.

The initial public synthetic fixture was manually amended to insert leading
images before its original takeover snapshot; it is not clean `prepare` evidence.
Fresh isolated `run` fixtures used the reproducible current harness and covered
the generated layout. Browser and recreation checks cover the explicitly edited
public synthetic fixture, not production Week 44.

Reusable checks: `test_weekly_editor.py`, `test_weekly_editor_print.py`,
`check_weekly_editor_bridge.cjs`, `check_weekly_article_order.cjs`, and
`check_weekly_editor_real.py` (`prepare`, `check`, `run`, `snapshot`, `verify`).
Retained state: `/home/epinews/weekly-editor-real.json` inside the smoke backend.
Screenshots: `.uizze/review/weekly-{entry,takeover,editor}-{1440,390}.png`.
Fresh general-agent substitutes returned **ship**, scoped separately to code
correctness and this extension's visual finish gate; no named UI specialist was
available. Mobile native list metadata is denser with the extra entry link.

Full application suite, screen-reader acceptance and complete article typography
were not checked. No production operation, provider call, commit or push.

**Ordering follow-up (`SehaRadar-6iva`, staging only):** the original arrows moved
the full article section but left the earlier highlights list untouched. They now
reorder existing highlights by unique source URL in the full articles' relative
order, including when outbreak/number/study sections intervene. Highlight text
and membership stay unchanged; only their derived ordered-list numbers change
with position. This numbering is required for Ghost's exact native parser
roundtrip; the loss-prevention check was not relaxed.

Regression checks first reproduced stale highlights and native ordinal
normalization. Final Bun pure/fake-DOM and bridge/installer checks passed. An
independent code review passed the runtime fix; its fixture-boundary finding was
also corrected and checked. A separate native diagnostic clone verified visible
outline/H3/highlight agreement, exact whole-document Undo/Redo, native save and
reopen, content/image/item preservation, and unchanged original draft/digest.
Desktop/mobile controls remain 44px with no horizontal overflow. The current
user draft was never reordered or rewritten by the test. Save before reloading
Ghost to pick up the updated content-versioned asset.

The repeatable clone check is `tests/newsletter/check_weekly_order_fixture.py`;
its retained state is `/home/epinews/weekly-order-regression.json`. It refuses to
overwrite existing fixture state. Full-suite and service-recreation tests were
not rerun for this JavaScript-only follow-up; no production change was made.

## Physical Weekly — deployed 2026-10-24

**Classic Newspaper front + paired back is the selected standard for all future
new physical editions.** User authorized commit/push/deployment and skipped staging.
Source `23d89d7a2b34c3a82218b20233240417f742e779` and follow-up
`338a0fba4525b8d42b146ce14a9c69f3b570667e` are pushed and deployed, including
separate renderer, native Ghost panel and reader integration. Full behavior,
storage/service details and evidence are in the
[print runtime runbook](print-weekly/README.md#current-runtime--deployed-2026-10-24)
and [deployment record](FAYAALINK.md#physical-weekly--deployed-2026-10-24-monitoring-degraded-seharadar-0tp11).
**Monitoring is actively stale/collection-failed; print deployment does not mean
the entire system is healthy.** Earlier source-only status is historical.

### Editorial sequence

1. Open the saved managed weekly in Ghost Admin and expand the print panel.
   The Ghost 6.67.0 bridge checks the native staff session and post-edit permission;
   print controls live outside the editable document.
2. **Prepare** from the current digital weekly and its saved membership/current
   public managed articles. Opening/supporting sections and dictionaries are
   saved for print; **no article or image is automatically selected**. Manually
   choose up to three independent placements: `front-lead`, `back-main` and
   `back-support`, with unique article/slot identities. Select an offered existing
   image and edit the headline, brief, source, alt text and caption for each.
   Optional saved-text suggestions require explicit application; manual entry
   does not require a configured model. These edits never change digital articles.
3. Edit the opening/highlights/surveillance/knowledge, then **Save**. Overcapacity
   prefilled highlights and surveillance rows remain saved and editable; explicitly
   reduce them to **at most five highlights and six surveillance rows** before
   preview. Saving changed copy creates a new version, not approval. Each selected
   article needs its existing image, headline, brief and source; a study in
   knowledge needs attribution and must not also occupy an article slot.
4. **Preview both sides successfully**, then review them. The **first successful
   preview** freezes that version's exact HTML, template/CSS, images, logo and font
   bytes, with its hash and checks. Repeated previews/export reuse that HTML.
   Fit/image failures require explicit editorial correction and another save and
   preview; no truncation, shrinking or extra page is an acceptable remedy.
5. **Approve the exact saved version.** First approval queues initial export and
   waits for publication if needed. A saved correction/re-prepare before public
   publication cancels that waiting request; preview and approve the new version.
6. **Publish in Ghost with public visibility.** The worker export loop directly
   checks `published` + `public` both before rendering and before activation.
   Draft/scheduled/member-only issues cannot activate a public PDF. If the issue
   was already public, first approval queues export without a further publish.
7. Wait for **ready** and verify the individual issue and `/weekly-newsletter/`
   download, labelled **تحميل النسخة المطبوعة**. Later corrections require
   **save → successful preview → approve → explicit replacement export**.
   Approval or a source/template/dictionary edit alone never regenerates or
   replaces an existing PDF.

### Recovery, download and retention

- Export failures retry the same approved frozen input, **three failed attempts
  total, 30 seconds apart**. Waiting for public publication does not spend the
  failure budget. After exhaustion, inspect Ghost/renderer and use the panel's
  export/replacement action to retry the approved current version. Reload saved
  state after uncertain requests/version conflicts; do not clear SQL claims,
  leases or barriers. The previous downloadable artifact survives a failed or
  pending replacement while the issue remains public.
- Public availability `/api/public/weekly/{ghost_id}/print` and PDF
  `/api/public/weekly/{ghost_id}/print.pdf` directly recheck Ghost publication and
  visibility, use `private, no-store`, and serve only a completed approved artifact.
  Missing/draft/scheduled/non-public/unpublished/deleted issues return 404;
  unavailable Ghost reads do not permit serving an old PDF. Unpublishing preserves
  bytes/history. Republishing the same identity publicly restores access to the
  **same bytes**, without regeneration.
- Downloads are presentation additions in both the Cloudflare vinext public
  reader and origin theme templates/scripts, **never writes into stored Ghost
   HTML**. Production installation updated the persistent
  active theme under `/srv/docker/epinews/production-theme/edition-epinews-ea97608`;
   its installer can overwrite the weekly overlay's templates. Retain native
   `foreach tags` / `#match slug` / `../id` matching; Ghost `has` uses display names.
- Back up complete PostgreSQL: `newsletter_print_editions` holds pointers/export
  state; `newsletter_print_versions` holds immutable composition/source/dictionary
  data, frozen embedded HTML, approval, hashes/checks and PDF **`bytea`**. The prior
   prototype PDF was10,269,284 bytes; deployed renderer fixture **10,270,476 bytes
   (~10.3 MB)** is runtime proof, not a saved managed edition.
  `pg_dump` includes all print data; **no artifact volume** is needed. Retain the
  existing coherent MySQL/Ghost-content/configuration backup too. Never delete
  print-version history or clear barriers during retry/restore/rollback.
- The new internal-network `physical-renderer` is separate from the capture
  browser and needs its **own `deployment/print-weekly/Dockerfile.runtime` build**.
   It is built/deployed with UID1000/read-only root/tmpfs `/tmp` and image-baked
   `HOME=/tmp` for native Chrome. Root Compose's shared `.env.local` is source
   configuration; production has no such file. Production `print.compose.yml`
   explicitly supplies private envfiles and gives renderer only `APP_TOKEN` plus
   non-secret configuration. Only backend/worker/renderer join internal
   `epinews_physical`; no host port. Backend/worker connect via
   `PHYSICAL_RENDERER_URL`, preserving original env/mounts/commands/settings otherwise.
   Retain all five overlays: root/fayaalink/article-dictionaries/fourfixes/print,
   and the explicit print installer in production `single-theme.sh`.

### Evidence boundary and remaining acceptance

Deployed checks: **98 backend +64 worker/shared executions,99 distinct**, renderer
**20/20**, offline bridge/DOM/native Ghost installer and packaged-template checks
passed. Reader50 tests/typecheck/build/dry-run passed; tests/typecheck reran green
after the template fix. Final35 apex/origin routes passed; authenticated state at
weekly `6ad3e1feedcb3000015bd899` is version0/composition null/idle. Native panel
visuals passed1440×1000/390×844 without overflow, outside the editor with Update
disabled. Assets matched source hashes; weekly placeholders remain hidden/no href,
normal news has none, and direct availability/PDF404 no-store is expected.
The live renderer fixture produced two279×432mm pages; final backend render7.30s.
No existing-weekly prepare/save/approval/export or test post/message/vote/provider
generation occurred. Its21 saved members remain unchanged.

`.9` remains **partial**: actual prepare/save/preview/approval/export/replacement
end-to-end, populated-artifact recreation/restore and actual-size/duplex proof
remain pending. **`.11` is deployed with known monitoring degradation**;
**`.12` existing-weekly editorial/physical proof was not performed**. Staging was
waived, not passed. Coherent backup preserved40 prior PG tables/98 MySQL tables,
content/native SQLite/spool and183 sent payloads/34 missing-body identities; new
print tables were empty. Retain live print data/spool/receipts on code rollback.

Final20:48:17Z monitoring was **stale/collection_failed,313.35s lag**, after13
stale samples over146s with backlog843–1051. Admission and event-INSERT lock
timeouts predate rollout; the hold coincided with worsening backlog but its
contribution cannot be isolated. No evidence ties this to print workload (none
existed). No monitor repair/restart/config/index change was made; parent owns
priority1 `SehaRadar-oq37` diagnosis. Service health checks do not establish
monitoring freshness. Exact image identities, backup paths, diagnosis evidence
and syntax-checked rollback commands are in the deployment record above.

## Telegram acquisition — deployed 2026-10-20

`79fd4d1` is deployed on Fayaalink: prospective acquisition retries, bounded
renderer recovery, negotiated Telegram status and acquisition-only operator
recovery. Worker/bot resumed with original configuration. Historical **1021/1022
remain retired/NULL-policy**, and deployment did not recover any job. The known
terminal Telegram polling re-arm requirement remains. Backup, native multiplexed
profile controls, verification and rollback caveat:
[deployment record](FAYAALINK.md#telegram-acquisition--deployed-2026-10-20-seharadar-cus).

## Public news title hierarchy — deployed 2026-10-19

News-only titles are 24px/700 (21px on ≤575px screens), line-height 1.5;
briefs are 16px/400. Scoped important weights counter the existing branding's
global 600 rule without changing weekly/archive/global styles. Preserve both
`deployment/weekly-news.hbs` and persistent production `news.hbs`; startup copies
the latter to the installed theme. Focused template checks and the read-only
`check_news_previews_browser.mjs` now assert title/brief computed hierarchy and
unclipped wrapping at 1440/390/320, and capture all three screenshots.
Backup, exact commands, outcomes and rollback:
[deployment record](FAYAALINK.md#public-news-title-hierarchy--deployed-2026-10-19-seharadar-n55).
No worker/config/data change; full isolated smoke was unavailable and not started.

## Public news actual-body previews — deployed 2026-10-19

`weekly-news.hbs` now displays the first 200 saved-body plaintext characters plus
literal `...` beneath each news row's date. Native `get` obtains the body, and
`split`/`foreach limit="200"` truncate before normal Handlebars escaping. Never
replace this with plain `excerpt characters="200"`: custom excerpts take precedence
and entity escaping before truncation can corrupt the boundary. Short/empty bodies
still receive `...`; no invented text, custom excerpt or headline fallback.

Preserve both source and persistent production `news.hbs` as for thumbnails below.
Seven body fixtures were added to `check_news_thumbnails.cjs`;
`check_news_previews_browser.mjs <existing-evidence-dir>` checks the actual public
desktop/mobile pages, screenshots and published-only read-only MySQL body matching
on FayaaLink. No test publication or smoke stack startup. Native split counts UTF-16
units (including source whitespace), not graphemes; one internal Ghost read per row.
Backup, verification and rollback:
[deployment record](FAYAALINK.md#public-news-body-previews--deployed-2026-10-19-seharadar-6h5).

## Public news thumbnail presentation — deployed 2026-10-19

`deployment/weekly-news.hbs` owns `/news/`-only image/text rows, independent of
Ghost's persisted feed-layout setting; do not change the shared `loop.hbs` or
enable global expanded feeds to expose these thumbnails. Only saved Ghost
`feature_image` is displayed. Missing images produce text-only rows, not generated
or branded placeholder images. Weekly and archive templates/styles stay unchanged.

For production updates synchronize both the source overlay and
`/srv/docker/epinews/production-theme/edition-epinews-ea97608/news.hbs`: production
copies this persistent theme **after** running the weekly installer. Back up first;
restart only Ghost with the explicit deployed Compose/env files to reload templates.
No worker interruption or database change is needed. Verify real saved images and
no-image rows, desktop/mobile RTL/no overflow, pagination, navigation and privacy.
Pure template regression: `tests/newsletter/check_news_thumbnails.cjs` (run with
Ghost's installed dependencies as documented inside). Never generate/publish test
articles in production or create a smoke stack there. Full evidence, scoped smoke
limitation, exact commands and rollback: [FayaaLink deployment record](FAYAALINK.md#public-news-thumbnails--deployed-2026-10-19-seharadar-aqg).

## SoloeJev source policy — source-only 2026-10-19

This section supersedes the historical classifier/post-generation significance
instructions below for `source-editorial-v1`. Deployment requires separate approval.
The worker's first startup persists `newsletter_state.source_assessment_activated_at`;
API startup only installs the additive schema. Only subsequent automatic job inserts
receive the immutable policy. Existing jobs/drafts stay legacy-held after cutover;
neither retry domain migrates them or authorizes replay. Telegram `telegram-source-v1`
keeps its recorded bypass. No automatic history enrollment or retired-job reopening.

Saved source → freshness → one direct Jev request with two independent questions
(public health and editorial preference) → generation only if eligible → exact-bound
assessment required for initial Ghost delivery. Public-health confidence ≥0.70 passes;
non-health ≥0.85 excludes, preference downrank ≥0.70 withholds. Routine surveillance
can qualify; there is no significance/novelty gate. Missing preference evidence is
neutral. Uncertainty retries once after 30 seconds, then holds; technical failures
use separate capped backoff and never spend generation attempts. Jev
`source-editorial-v1` replaces the health classifier; optional embedding
configuration is retained.

**Bounded source preparation — source-only, 2026-10-23:** extraction and
missing/future-publication-date failures under `source-editorial-v1` allow one
retry after 30 seconds, then retire on the second failure. Expired preparation
claims consume the same budget. Generation attempts and Jev provider/uncertainty
budgets remain independent; waiting for model configuration or a Jev decision
does not consume preparation failures. Saved attempt-zero `generation_failed`
events count toward the limit; already-exhausted jobs retire when next claimed,
before another fetch. New failures use canonical detail `source_preparation`.
Retirement preserves source evidence, errors and history. Generic retry cannot
reset this budget or clear an unsettled source-policy processing claim. This
fix requires separate production rollout approval.

**Complete classifier configuration retirement — user-authorized:**
`RELEVANCE_FILTER_URL`, `RELEVANCE_FILTER_API_KEY`, `RELEVANCE_SKIP_CONFIDENCE`
and `CLASSIFY_API_KEY` must be absent from active Compose and production environment
files. Do not retain private classifier configuration as active inventory or restore
it to satisfy historical instructions below. Legacy compatibility code and saved
classifier evidence remain; their presence is not a configuration requirement.
This is the required configuration contract, not confirmation that production
deployment is complete; record rollout verification separately in `FAYAALINK.md`.

```sh
python -m newsletter.operator source-assessment JOB_ID
python -m newsletter.operator source-assessment-retry JOB_ID
python -m newsletter.operator source-assessment-retry JOB_ID --request-id STABLE_UUID
```

These map to authenticated `GET /api/jobs/{id}/assessment` and
`POST /api/jobs/{id}/assessment/retry`. No POST body expedites only a failed current
assessment, retaining frozen inputs and uncertainty counters. A body
`{"request_id":"UUID"}` requests fresh evidence, including for excluded/withheld or
uncertainty-held jobs, only while captured, non-retired and **without any generated
story**. Once generated, its exact assessment identity is fixed: a new assessment
could strand the bound draft and is refused (409), even before Ghost delivery.
Original UUID replay only inspects: `requested_assessment_id`/`requested_request_id`
identify the original request; top-level status always describes the latest identity.
A UUID belonging to another job conflicts. Replaying never reactivates an old row.

Inspection returns current status/result/reason, eligibility, retry/terminal-hold
state and append-only attempt history across identities (reason, timestamps, result,
HTTP/model/request-ID/duration/byte-count/truncation metadata). Response bodies and
frozen source/preference inputs are private database evidence, not API/CLI output.
Unknown diagnostic fields are not exported. `/api/jobs` includes policy, latest saved
assessment status/reason/outcome and legacy-held indication; `/api/status` includes
source counts/boundary and marks the legacy classifier inactive after cutover.
`stories?order=recommended` uses source eligibility/preference for source-policy
stories, with legacy score fields retained as null and no significance gate.

Historical `assessment`/`assessment-retry` still address **story IDs**, not job IDs;
the historical retry endpoint rejects source-policy stories. Historical evidence
cannot authorize source-policy delivery or release legacy initial deliveries after
cutover. Like → publish, ignore → delete, existing delivery reconciliation, deleted
identities, editorial edits and weekly inclusion remain unchanged.
Source-policy votes freeze the preference prediction from their exact bound
assessment, including its policy, input hash and version provenance, in
`prelabel_prediction`; `prelabel_assessment_id` remains NULL rather than confusing
job-owned and legacy story-owned IDs. Later votes retain that first prediction.

For read-only cutover inventory and writers-held migration/rollback, see
[the SoloeJev runbook](FAYAALINK.md#soloejev--rollout-handoff-only-2026-10-19).

Verification (2026-10-19): built-image suite **572 tests in 131.930 seconds,
3 skipped, 9 previously recorded date-related failure assertions across 7 methods**;
all new source, worker, delivery and operator regressions passed. The subsequently
added activation-versus-insert concurrency test passed with all **28 source tests**.
Full suite is not green. With the retained smoke database available and worker held:

```sh
export SMOKE_VOLUME_PREFIX=epinews-smoke-source-editorial-20261019-r3
smoke() { docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml "$@"; }
smoke run --rm --no-deps -v "$PWD/tests/newsletter:/workspace/tests/newsletter:ro" -v "$PWD/deployment:/workspace/deployment:ro" -v "$PWD/docker-compose.yml:/workspace/docker-compose.yml:ro" -v "$PWD/Dockerfile:/workspace/Dockerfile:ro" backend sh -c 'unset ASSESSMENT_ENABLED; PYTHONPATH=/app:/workspace/tests/newsletter TEST_DATABASE_URL="$DATABASE_URL" python -m unittest discover -s /workspace/tests/newsletter -p "test_*.py"'
```

Real acceptance: `tests/newsletter/check_source_editorial_real.py` passed ten source
cases and six worker-delivered Ghost drafts followed by staff, Telegram-route and
native-bridge publish/delete actions, first-action/replay, uncertain-Page and deleted
identity checks. Pre-vote predictions use exact source assessment provenance.
Null confidence retained its HTTP 200 response; uncertainty retried after 30 seconds
and held. Health/public news/weekly/Ghost roots and inspection/privacy checks passed.
Capture/generation HTTP and installed-SDK Jev transport were synthetic; Ghost HTTP
was real. No Telegram network or real-model accuracy claim.

Recreation of PostgreSQL, MySQL, Ghost, backend, UI and held worker preserved exact
SQL/Ghost snapshots, failure/hold/vote evidence and bindings. Both backend and worker
one-offs verified fingerprint
`7bc64d8f98303f51c605120f16fc57b8501d8ba7c3dd5b9b3c449e6e41165eb7`.
Evidence is in `epinews-smoke-source-editorial-20261019-r3_smoke_state` under
`/home/epinews/source-editorial-real/` (checkpoint, actions, results, privacy and
synthetic request records). Earlier fixture volumes are retained. The explicit
runtime override is `/var/folders/2q/1rqmfh096px8z_t_bpn660dr0000gn/T/opencode/source-editorial-smoke-r3.compose.yml`;
the checker's docstring documents the sequence. Backend and held worker use image
`sha256:aa8feaca78bf85d0697c65c891947df4df56f7196f42dd7ffb7c9683fecb2604`
without application source mounts. All smoke services are stopped; worker remains
Created. Normal stack and production were untouched. Representative live-Jev
comparison with human-labelled saved sources remains a pre-rollout requirement.

## Source-first article images — source-only 2026-10-18

Approved `SehaRadar-zyb` applies only to new captures: save main source image
bytes at capture with `image_policy='source-first-v1'`, preferring `og:image`,
then structured image metadata, then the first article image. Already-captured
jobs with NULL policy retain legacy behavior; do not backfill them.

Source images go onto Ghost drafts with source credit, without an AI label.
Missing/rejected source permits AI only in the worker after confirmed Ghost
publication via native publish, like, publish button or immediate fast-track.
Images may appear shortly after publication; fast-track's historical no-image
contract below is superseded only for new captures under this policy.

Generation is at most ONE attempt, durably marked `image_attempted` before the
request. Failure/crash/unknown outcomes cannot rebill. Upload retries reuse saved
bytes and Ghost upload URL; never resend an uncertain image-only PUT. Preserve
editor images and do not restore a delivered source image removed by an editor.
Explicit corrupt-source upload rejection (400/415/422) lets text delivery continue;
keep captured evidence. Existing title/body/status remain untouched. Weekly issues
reuse each article's same Ghost URL with safe alt/caption and image-aware revisions;
there is no separate weekly generation. Preserve PostgreSQL checkpoints and Ghost
content together; never clear attempt/write barriers to retry a paid request.

### Current verification checkpoint

The fresh real checker passed four captures/drafts through actual browser/CD,
corrupt rejection on real Ghost upload, real ignore deletion, two fixture-provider
generations after native publication, unchanged editorial content and weekly URL
reuse. Backend/CD built; Ghost uses its retained image with current smoke branding.
**81 focused checks passed.** Final built-image suite: **504 tests in 75.817s;
3 skipped, 9 pre-existing failure assertions across 7 date-related methods**,
reproduced on unmodified main. All new image regressions passed; full suite is
not green. Persistence-save/check passed after PostgreSQL/MySQL/Ghost/backend/UI
recreation, with exact SQL/Ghost snapshots, image hashes, weekly inputs and no
additional image generation. Browser DOM checks at 1440/390px passed image decoding
and no overflow for three articles plus the weekly issue. Tiny synthetic PNGs do
not verify real-image composition; screenshots timed out. Renderer and guarded-fetch
checks passed. No deployment, commit or push.

All smoke services are stopped, worker Created/held. Backend/worker share final
image `sha256:5792db7fe276a7dac2938801f7d58dec7211025044de96db64304c9abac365f7`.
Normal Mac stack remains stopped. Baseline failures concern separately tracked
missing-date behavior (`SehaRadar-vy8`); this feature changes no date logic.

### Runnable smoke checks and retained evidence

Run from this worktree root with only the isolated smoke services available and
worker held. Retain prefix `epinews-smoke-article-images-20261018` and its volumes:
`_database`, `_changedetection`, `_ghost_mysql`, `_ghost_content`, `_editorial_memory`
and `_smoke_state`. State at `/home/epinews/article-images-smoke.json` must survive
recreation, along with the Ghost setup state in that same volume. The checker
uses real browser/CD/Ghost with synthetic generation/classifier/Jev answers.

```sh
export SMOKE_VOLUME_PREFIX=epinews-smoke-article-images-20261018
smoke() { docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml "$@"; }
smoke ps -a
smoke stop worker
image_check() { smoke run --rm --no-deps --pull never -e SMOKE_VOLUME_PREFIX -e PYTHONDONTWRITEBYTECODE=1 -v "$PWD/backend/newsletter:/app/newsletter:ro" -v "$PWD/tests/newsletter:/checks:ro" -v "${SMOKE_VOLUME_PREFIX}_editorial_memory:/data/editorial-memory" -v "${SMOKE_VOLUME_PREFIX}_smoke_state:/home/epinews" backend python /checks/check_article_images_real.py "$1"; }
# Fresh state only: already passed on the retained prefix; do not rerun over evidence.
image_check run
# Optional isolated fixture publication for public browser/layout checks (already done):
image_check browser-prepare
# On the retained completed run, before coordinator-controlled service recreation:
image_check persistence-save
# After recreation with the same volumes, branding/source mounts and worker held:
image_check persistence-check
```

`run` writes fixtures and refuses existing checker state. Persistence modes compare
SQL/Ghost/image-byte/weekly snapshots; `persistence-check` also replays scoped work
and verifies no extra image requests. Keep the fixture/provider service intact
through this comparison. Preserve Ghost's read-only `deployment/smoke-branding`
and `docs/brand` mounts from the smoke override; verify volume attachments before
recreation. Backend/CD are built; do not rebuild retained Ghost for this check.

Full regression command (known baseline date failures described above):

```sh
smoke run --rm --no-deps --pull never -v "$PWD/backend/newsletter:/app/newsletter:ro" -v "$PWD/tests/newsletter:/checks:ro" -v "${SMOKE_VOLUME_PREFIX}_editorial_memory:/data/editorial-memory" -v "${SMOKE_VOLUME_PREFIX}_smoke_state:/home/epinews" -e PYTHONDONTWRITEBYTECODE=1 backend sh -c 'unset ASSESSMENT_ENABLED; TEST_DATABASE_URL="$DATABASE_URL" python -m unittest discover -s /checks -p "test_*.py" -v'
smoke run --rm --no-deps --pull never -v "$PWD/tests/newsletter:/checks:ro" changedetection python /checks/check_article_render.py
```

## Telegram acquisition recovery — source-only 2026-10-20

`telegram-acquisition-v1` is prospective: only newly created manual Telegram URL
jobs receive it. Existing URL identities retain their saved policy, attempts,
captures and delivery markers, including NULL-policy legacy jobs. Reposting a URL
does not migrate or reset its job. Historical production jobs **1021/1022 are not
eligible or migrated**; deployment does not authorize their recovery.

Acquisition has **three attempts total**, with **30 seconds then 120 seconds**
before the second/third attempts. A fresh isolated browser context may be retried
once within an acquisition attempt; bounded anonymous HTTP fallback is permitted
only for eligible failures. Access restrictions/unsupported content are terminal;
there is no paywall, authentication or report-API bypass. Acquisition failures and
expired acquisition leases spend no generation attempts. After durable article
capture, generation retains **two attempts total**, with one retry after
30 seconds, reusing saved evidence. Publication retries remain independent.

The scoped Telegram GET and POST retain their old response shape by default.
Both negotiate extended status using **`?acquisition_version=1`** (GET appends
`&bot_id=...&telegram_chat_id=...&message_id=...`). This adds:

| Field | Meaning |
| --- | --- |
| `phase` | `acquisition`, `acquisition_retry`, `acquisition_failed`, `generation`, `publishing`, `published` |
| `failure_code` | Allowlisted acquisition reason or null; never raw provider/browser diagnostics |
| `retry_at` | ISO retry timestamp during acquisition backoff, otherwise null |
| `acquisition_attempts` | Cumulative attempts, including operator-authorized cycles |

Deploy the backend/status contract before the matching native profile plugin.
The plugin requests version 1 and reports acquisition separately from generation;
legacy responses remain accepted. Only confirmed publication returns success.

### Authenticated acquisition-only recovery

Inspect the job, events and status first. Recovery requires a retired
`telegram-acquisition-v1` job with recorded terminal acquisition evidence, no
capture, no generation history, no story or delivery identity, and zero generation
attempts. Generic `generation-retry` cannot bypass acquisition delay/exhaustion.
Use the operator **`APP_TOKEN`**, never the scoped Telegram token. An unset
`APP_TOKEN` disables this recovery route even if ordinary API auth is disabled.

```text
POST /api/jobs/JOB_ID/acquisition/retry
Authorization: Bearer <APP_TOKEN>
Content-Type: application/json

{"request_id":"<UUID>"}
```

Equivalent existing operator CLI (with private `APP_TOKEN` and the intended
`EPINEWS_OPERATOR_URL` configured):

```sh
python -m newsletter.operator acquisition-retry JOB_ID --request-id UUID
```

A fresh request UUID authorizes one new bounded acquisition cycle; cumulative
attempts and prior failure evidence remain. The immutable
`newsletter_acquisition_recoveries` row records request/job/attempt/failure and
operator provenance. Replaying the same UUID for the same job returns current
state without starting another cycle; reusing it for another job conflicts.
No capture, generation, Ghost or uncertain-write barrier is cleared.

**Notification gap:** terminal plugin `source_intake` rows remain `done` after
backend-only recovery, including plugin reconnect. No automatic re-arm exists.
After confirming the saved backend identity was recovered, separately authorize
re-arming only its exact bot/chat/message/URL row to
`state='accepted', retry_at=0`, preserving `result` and every `source_replies`
barrier. Subsequent polling is GET-only. Alternatively a new human message can
observe the same job under its new message identity. Neither resets publication.
Do not describe backend recovery alone as end-to-end notification recovery.

### Diagnosis and acceptance scope

The coordinated diagnosis found SABA returning actual HTTP **200** with an
`h5` heading and bare article-body text: extraction root selection was the
reproduced defect and is fixed. Final built-image live browser rendering returned
title length **53**, text length **918**, publication date **null**. BeaconBio returned an HTTP **200 hydrated shell**,
but the exact requested public report API returned **402**. It is
`access_restricted`; no report adapter is enabled. These observations do not
correlate historical production failures: the historical browser-session root
cause remains unresolved, with no production correlation established.

`tests/newsletter/check_acquisition_real.py` provides `fixture`, `verify`,
`persistence-save` and `persistence-check` modes. Verification uses synthetic
model/Telegram transport, real guarded article rendering, native plugin SQLite,
PostgreSQL and one real smoke Ghost publication. `verify` passed, including
repeated URLs/concurrent delivery and the terminal-notification gap/scoped GET-only
re-arm. Exact `persistence-check` passed after coordinator recreation of
PostgreSQL/MySQL/Ghost/ChangeDetection/backend/UI and held-worker refresh,
preserving acquisition/recovery fields, events, Ghost and all plugin SQLite tables.

Final built-backend suite: **598 tests in 137.501s, 3 skipped**, all new checks
passed; **nine pre-existing date failure assertions across seven methods** also
reproduced on unchanged main source mounted at `/app/newsletter` in isolated
smoke. The full suite remains non-green. Renderer hard-deadline follow-up and
ChangeDetection rebuild completed; real subprocess TERM/KILL/reap,
cancellation-guard and Unicode checks passed. No new live human Telegram receipt
or actual Hermes doctor check was run.

Evidence: `epinews-smoke-acquisition-20261020`, worker **Created/held**;
coordinator will stop all smoke services at completion. Reproducible four-file
Compose commands (including checked-in `tests/newsletter/compose.acquisition.yml`
for ports 19081/19501 and inherited `env_file` resets) are in
`deployment/FAYAALINK.md`. Coordinator owns service lifecycle; no production
rollout or recovery is implied.

## Telegram source fast-track — historical source checkpoint 2026-10-17

This checkpoint preceded the separately recorded authorized production deployment.
New production actions require a separate user request; acceptance and closure status
remain in Beads. The automatic freshness/draft requirements below still govern automatic
jobs. Plugin protocol details live in `deployment/hermes-seha-voting/README.md`.

### Intake and authority

**PDF addition — source/staging verified 2026-10-25, not deployed:** `.pdf` joins
the existing Markdown/text attachment lane. Send a new selectable-text PDF with
caption `#source https://original-source-url` (exactly one URL); at most 10 MiB
and 100000 extracted characters, with readable text on every page. PDFium preserves
printed Arabic reading order. Scanned/empty/encrypted files are rejected; no OCR.
Extraction uses the existing supplied-text API and publishing policy, including
the generator's existing 40000-character input ceiling. Reply images also recognize
the original PDF message. Install the plugin's pinned `requirements.txt` into the
Hermes interpreter before rollout. Protocol, dependency command, Docker acceptance
and persistence evidence: `deployment/hermes-seha-voting/README.md`.

Send a **new** group message or media caption, for example:

```text
#source https://example.org/article-one https://example.org/article-two
```

The exact case-sensitive hashtag must stand alone: `#sources`, `#source2`,
`#source_name`, `word#source`, `##source` and hashtags inside URLs do not qualify.
Visible HTTP(S) links and hidden Telegram `text_link` entities work, including
UTF-16 offsets after emoji. Plain-text fallback trims sentence punctuation and
unmatched closing parentheses; native entities retain their target. Each URL is
independent; invalid links fail separately, and no links produces an invalid-link
reply. Edits are ignored, including edits adding the hashtag or links. Corrections
need a new message; replay cannot change the original actor or persisted URL set.

Any current human member of group `-5042654924` may submit, irrespective of Hermes
founder privileges. The native handler checks live membership; anonymous senders,
bots, other groups and failed membership checks are refused. Bot privacy must
allow ordinary messages/captions (BotFather `/setprivacy` disabled, following
Telegram's re-add instructions, or appropriate group-admin delivery). The bot also
needs permission to check other members. `/votes` working does not prove hashtag
delivery. The native PTB message handler must run before Hermes' ordinary-message
catch-all; it uses the existing connection and supervised two-second task.

Use the genuine profile's existing Telegram bot identity and a private, dedicated
`EPINEWS_TELEGRAM_FEEDBACK_TOKEN`, distinct from `APP_TOKEN` and Ghost keys.
Backend and profile must share that scoped token; profile origin is
`EPINEWS_TELEGRAM_FEEDBACK_URL=https://seharadar.com`, with matching
`EPINEWS_TELEGRAM_CHAT_ID`. Never substitute smoke tokens, invented actor IDs,
operator credentials or Ghost staff credentials for authenticated Telegram
provenance. The backend trusts the authenticated plugin's membership check; the
scoped credential therefore now carries direct-publication authority.

### Processing, dates and durable identities

The worker calls the authenticated ChangeDetection renderer directly with article
mode; ChangeDetection and its guarded browser remain required, but no watch/source
is created. Keep `CHANGEDETECTION_URL`/`CHANGEDETECTION_API_KEY`, text-model
configuration and server-only Ghost integration configuration working. No new
fast-track enable flag exists. Missing model configuration leaves jobs pending;
disabled/invalid Ghost publishing holds delivery, not intake or saved generation.

Only source-less jobs with append-only `newsletter_fast_track` provenance and
server-fixed policy `telegram-source-v1` bypass discovery/baseline, health and
duplicate screening, Jev, source freshness, draft approval and image work. They
retain guarded fetching/content rejection, saved evidence before model calls,
structured output/topic validation, claim fencing and durable Ghost outbox writes.
The existing Arabic generator must return headline ≤90 characters and body ≤700
characters in exactly two nonempty paragraphs. Citations/dates are rendered
separately; no image request or automatic managed-draft announcement is made.
This exception does not relax the automatic lane or require disabling approval.

**Source-only change — 2026-10-20; tests pending, not deployed:** initial Ghost
posts use the actual publication timestamp rather than source-date midnight.
Fast-track creation still requests `status='published'`. Human staff/Telegram
acceptance sets the current publication timestamp, including for old backdated
drafts. `/news/` sorts by Ghost `published_at desc`, so publication time controls
news ordering. Original `source_published_at` remains unchanged for citation,
freshness and weekly grouping. Replay and delivered-identity behavior remain
unchanged; no backfill of existing posts. Old, missing and future dates still do
not invoke the automatic freshness gate in the fast-track lane. A rejection or
non-published acknowledgement must surface as failure/uncertainty, never a false
publication confirmation.

Weekly inclusion still requires a delivered managed identity confirmed currently
published in Ghost. Its news date is saved source date, else **generation date in
`EPINEWS_TIMEZONE`**, not Telegram receipt time, Ghost edit date or necessarily
Ghost publication time. An old article belongs to its historical week; a future
article belongs to that future week. Neither enters today's week just because
submitted today. Existing managed historical issues can refresh hourly, even if
already published, preserving their status/title/URL and native nodes outside
owned sections. Intake does not automatically create every missing historical
issue; separately scoped weekly preparation is required. Smoke explicitly built
a 2019 draft and confirmed full content, citation and source date.

Normalization strips fragments, lowercases scheme/host and removes default ports;
path/query remain distinct. Duplicate URLs within one message collapse; later
messages in the same group reuse the same job, including failures and deleted
identities. This is manual-lane URL deduplication, not cross-lane/content deduplication.
Preserve original URLs, actor/bot/chat/message IDs and job/story/integration/Ghost
IDs with `newsletter_fast_track`, jobs, captures, stories, publications and events.
The provenance table rejects UPDATE/DELETE. Preserve the whole profile
`seha-voting/messages.sqlite3`, including `cards`, `navigation`, `outbound`,
`source_messages`, `source_intake` and `source_replies`, plus any SQLite WAL/SHM
files needed for a consistent backup. Never reset these to force a retry.

### Status and recovery

The same scoped Bearer credential protects private/no-store routes:

| Route | Contract |
| --- | --- |
| `POST /api/telegram/fast-track` | One URL with positive `bot_id`, `telegram_user_id`, `message_id`, negative `telegram_chat_id`, and `url`; returns one submission |
| `GET /api/telegram/fast-track?bot_id=...&telegram_chat_id=...&message_id=...` | All results for that message; plugin uses this for recovery |
| Same GET without `message_id` | Latest 100 submissions for bot/chat only; not a complete inventory |

Each result has `id`, `job_id`, nullable `story_id`, `url`, `normalized_url`,
`status`, nullable `error`, and `publication_url` only after confirmed handoff.
Wrong credential/chat returns 401/403, changed actor for a saved message 409,
malformed input 422. Message-scoped reads and the plugin accept more than 100
results; the latest-100 limit applies only when `message_id` is omitted.

| Status | Meaning / action |
| --- | --- |
| `pending` | Waiting for worker/configuration or retry availability |
| `processing` | Fenced generation claim; expired five-minute leases recover |
| `failed` | Generation or publication failure; inspect job and outbox independently |
| `retired` | Generation exhausted initial attempt plus one retry; no reset/resubmit bypass |
| `publishing` | Generation complete; Ghost outbox has not confirmed delivery |
| `uncertain` | Durable Ghost mutation barrier exists; reconcile by reads only |
| `blocked` | Held outbox requiring inspection; plugin stops observing this result |
| `published` | Confirmed Ghost handoff/link, not a live assertion that editors have kept it public |

Capture/model failures and expired generation claims consume the existing two
attempts; retry after 30 seconds reuses saved extracted evidence. Operator
`generation-retry JOB_ID` remains limited to eligible failed jobs within budget.
Publication retries are independent, with backoff 30 seconds to one hour. Inspect
Ghost plus stored integration/revision/barrier evidence before using
`publication-retry STORY_ID`; it never clears `mutation_pending`. Lost responses
reconcile the existing identity/revision, never force-create. A missing delivered
post stays missing; re-submission cannot recreate a deleted identity or republish
a manually unpublished post. Ghost owns all edits after delivery.

Plugin intake transport/auth/server failures defer with 30-second backoff;
400/403/409/422 are final per URL. Acceptance follows validated backend intake.
Failed/uncertain processing is reported once and remains observed; published,
retired and blocked stop observation. Per-message GET retrieves outcomes without
another publication request. Telegram reply sends persist a barrier before send:
ambiguous sends/crashes remain `uncertain` and are never automatically resent;
definite Telegram rejection retries only the reply. A missing notification is
not evidence that publication failed. Inspect status/Ghost rather than resetting
SQLite or changing URL queries to evade deduplication.

### Recorded smoke acceptance and limits

Implementation/smoke acceptance is complete: final suite **456 tests / 3 skipped**
(65 plugin tests) in 73.386 seconds, including backend message-scoped >100 and
plugin >100-result regressions. Skips: two older retained real-Ghost tests
superseded by dedicated integration, and one host Docker-CLI static Compose check.
The full suite mounted the worktree at `/repo` and current
`backend/newsletter:/app/newsletter:ro`, used `PYTHONPATH=/app:/repo/tests/newsletter`, unset
`ASSESSMENT_ENABLED` in the test process, and ran with
`TEST_DATABASE_URL=$DATABASE_URL python -m unittest discover -s /repo/tests/newsletter -p 'test_*.py' -v`.

`tests/newsletter/check_fast_track_real.py` modes `verify`, `verify-recovery`,
`persistence-save`, `persistence-check`, using `compose.fast-track.yml` after the
smoke override, passed seven-URL intake through actual backend HTTP, real renderer
and Ghost; paywall/403/model failure; old/missing/future publication; concurrency;
expired-lease evidence reuse; lost-response GET-only reconciliation; historical
weekly draft and current-week exclusions. Exact SQL/Ghost/SQLite snapshots and
completed replay survived PostgreSQL/MySQL/Ghost/CD/backend/fixture/UI recreation.
1440/390px screenshots were actually inspected: two paragraphs, citation, no
image, no horizontal overflow. Renderer/parser, fetch guard, browser egress/kernel,
weekly boundary and health checks also passed.

`tests/newsletter/check_fast_track_native.py` passed offline using actual Hermes
snapshot `9dd6634c5635321cf38840cc30e9b51226689128`, Python 3.12.12 and PTB 22.8
in a disposable UV Docker container with `--network none`. It verified native
doctor/`PluginManager`, seha-bot tool registration, actual PTB text/caption routing,
edited-message exclusion and catch-all precedence, and `ctx.spawn_task` reconnect
and unload lifecycle. Model responses and Telegram transport were synthetic.
Actual live privacy/membership/caption reception and provider quality remain
untested. Bead closure remains with the coordinator. Final backend build passed;
backend and worker are refreshed Created/held on identical image
`sha256:8b027ba6b65249d915865eb3be5a007dbdac8af9b8db0265d6a9a82cc2b7d7b4`.
All smoke services, including the database, are stopped; normal Mac remained
untouched/stopped. Preserve fresh volume prefix
`epinews-smoke-fast-track-20261017`, `/home/epinews/fast-track-smoke.json` and
integration/SQLite evidence. Do not rerun fixture-writing `verify` over retained
state. No external Telegram message, production action, commit or push occurred.

## Source freshness — deployed 2026-10-16, worker resumed

`SOURCE_MAX_AGE_DAYS=7` (positive integer) is independent of Jev. Article dates
from today minus seven days through today are accepted, inclusive, using
`EPINEWS_TIMEZONE` (default Asia/Riyadh). Captures commit before the check. Old
jobs become `skipped`; missing/future dates fail with an explicit freshness
reason, then retire after the existing two-attempt budget. Capture, discovery
and RSS timestamps do not replace an unavailable article date. Correct date
extraction before attempting operator recovery; do not reset exhausted jobs.

Initial Ghost deliveries check freshness before classifier/image work and again
at the creation barrier. Invalid dates set the outbox `blocked`; explicit retry
rechecks the same gate. Delivered identities, discovered existing posts and
uncertain writes reconcile before freshness checking, preserving Ghost edits
and deleted identities. This does not remove or change existing Ghost posts or
weekly issue selection.

Acceptance in isolated `epinews-smoke` passed 394 automated tests (three skipped)
and `tests/newsletter/check_freshness_real.py` against real Ghost: saved-capture
generation, inclusive boundary draft delivery, stale/missing/future holds,
queued outbox blocking, lost-ack reconciliation despite subsequent staleness,
editorial preservation and no deleted-identity recreation. Exact fixture
SQL/outbox/blocked statuses and native Ghost content survived PostgreSQL,
MySQL, Ghost and backend recreation. Classifier/generation/Jev results were
synthetic; no live-provider quality claim. The first regression attempt exposed
one missing-date migration fixture and two repository-mount import errors;
the fixture was dated and the final suite used a full read-only repository mount.

All new smoke volumes use `epinews-smoke-freshness-20261016`; older mixed-prefix
volumes are preserved. The real check caches state at
`/home/epinews/freshness-smoke.json` and its integration at
`/home/epinews/ghost-smoke.json`. Use `verify` only once on fresh fixtures, then
`persistence-save` / `persistence-check`; pass the same `SMOKE_VOLUME_PREFIX`
both to Compose and the check process. Smoke is stopped with its refreshed
worker held. Normal Mac `epinews` remains stopped.

Production deployment is complete; the user subsequently requested worker resumption.
The existing worker is running with `SOURCE_MAX_AGE_DAYS=7`, zero restarts and no
startup traceback after observation. The following evidence records the held checkpoint.
Backup: `/srv/backups/epinews-freshness-20261016-131353`. Runtime hashes, value `7`,
unchanged data/configuration fingerprints, health/auth/privacy and three restored
bot announcement polls passed. Read-only checks verified all 21 undelivered stale
WHO source dates fail the deployed gate and have no Ghost identity. Their rows
remain `pending` until processing runs, then block before creation. No queue was
drained or test post/message sent. Current draft cleanup required zero deletions
(99 stale WHO identities already absent, four published stale WHO posts preserved).
See `deployment/FAYAALINK.md` for deployment evidence and rollback.

## Vote actions — deployed 2026-10-16

In the updated source, Ghost's editor/list controls and Telegram share immediate
actions: **يستحق / 👍** publishes the saved managed draft without changing its
edited content; **لا يستحق / 👎** permanently deletes the Ghost draft. Ghost
staff retain the existing native session/edit checks; Telegram retains current
human membership and issued-card binding. Save editorial changes before voting.
The separate Telegram publish button and Ghost clear controls are removed.

Only new accepted votes act. The first accepted action owns that post permanently;
opposing/later actions cannot reverse it. Historical feedback and operator feedback
remain non-mutating. `newsletter_draft_actions` commits the triggering feedback and
action intent before Ghost mutation; keep this table with existing publication,
feedback and announcement history. Deletion retains source evidence, generated
snapshots and delivery identity, and excludes that identity from outbox claims.

Responses expose `action: null` or a result with `ghost_post_id`, `status` and a
public `url` for publication. Status is `published`, `deleted`, `uncertain` or
`failed`. Ghost reads display stored terminal actions; `/votes` excludes action-locked
drafts. Failed/uncertain actions retain their barrier and require inspection in
Ghost, not another automatic mutation. Exact callback replays may reconcile an
uncertain outcome by reading only. Legacy publish callbacks keep their existing
barriers. Native Ghost DELETE has no revision/status precondition in 6.67.0:
the immediate draft recheck cannot make a simultaneous native edit/publication
atomic with deletion.

Verification: 375 automated tests (two skipped), native bridge/installer checks,
real Ghost staff/Telegram/bridge publication and deletion, saved-content/history
preservation, replay/conflict/no-recreation, and PostgreSQL/MySQL/Ghost recreation
persistence passed in isolated smoke. Browser editor/list action, failure, focus,
dirty-document and 1440/390px layout checks passed; screenshots timed out. Backend
image built; a full Ghost image build remains blocked by the pre-existing excluded
brand image (SehaRadar-8z5), so smoke used the retained Ghost image with current
bridge/assets mounted read-only. Production deployment is recorded in
`deployment/FAYAALINK.md`: runtime/data/configuration checks, exact public asset
delivery, native plugin checks, eleven existing-card keyboard updates and three
successful bot polls passed before worker resumption. No production article was
published/deleted or vote cast as a test. Production Ghost was signed out, so new
authenticated controls and actual human button actions remain unverified live.

Reusable integration check: `tests/newsletter/check_draft_actions_real.py`, modes
`verify`, `persistence-save`, `persistence-check`; use only retained isolated smoke
with the worker held and its existing dedicated integration cache. Preserve its
checkpoint at `/home/epinews/draft-actions-smoke.json`; do not reset accepted actions.

## Telegram shared coverage feedback — production checkpoint 2026-10-15

The Hermes `seha-bot` profile uses `deployment/hermes-seha-voting/` in group
`-5042654924`. `/votes` shows five current managed drafts; `/votes 10` shows ten
(maximum 20). Buttons **👍** and **👎** set `like` or `ignore`; **latest saved
vote wins across Ghost and Telegram**. Any current human group member may change
it. **نشر** publishes the current managed Ghost draft immediately, preserving its
edited content. Every current human group member may publish. Clear and refresh
buttons are removed; `/votes` retrieves current cards. Old clear/refresh callbacks
are ignored, never interpreted as publication.

`EPINEWS_TELEGRAM_FEEDBACK_TOKEN` must be nonempty and distinct from `APP_TOKEN`.
Supply it privately through the backend's environment file and the Hermes profile
environment; do not pass it on a command line. `EPINEWS_TELEGRAM_CHAT_ID` defaults
to `-5042654924`; Hermes uses `EPINEWS_TELEGRAM_FEEDBACK_URL=https://seharadar.com`.
The scoped credential grants these private/no-store routes only:

| Route | Contract |
| --- | --- |
| `GET /api/telegram/drafts?limit=5` | Current managed Ghost drafts and shared feedback; limit 1–20 |
| `GET /api/telegram/posts/{ghostid}/feedback` | Current managed draft and feedback |
| `POST /api/telegram/posts/{ghostid}/feedback` | Label plus trusted Telegram actor/chat/message/callback identity |
| `POST /api/telegram/posts/{ghostid}/publish` | Trusted Telegram identity without label; status-only Ghost publication |
| `GET /api/telegram/announcements` | Up to 20 oldest pending managed-draft announcement IDs |
| `POST /api/telegram/announcements/{ghostid}/claim` | Durable nonce claim plus current managed-draft check |
| `POST /api/telegram/announcements/{ghostid}/receipt` | Idempotent sent, definite-failure or uncertain delivery receipt |

The adapter verifies live membership and binds each button to a persisted issued
card. Backend callbacks are durable and unique: a replay returns its original
event ID plus current shared state, including after publication; it cannot write
another event. Reusing the identity with changed intent returns 409. New writes
require authoritative Ghost draft status. Telegram provenance carries the same
coverage semantics without a Ghost staff ID. The legacy operator feedback command
retains its existing semantics; do not use it as a substitute for these routes.

Publication commits a durable barrier before Ghost's `updated_at`-guarded PUT.
Repeated or uncertain requests only reconcile current published state; they never
republish a manually unpublished post. An unresolved uncertain write must be checked
in Ghost; publish there if required, then retry the card to reconcile. A definitive
Ghost rejection permits a fresh attempt. Confirmation replaces the card with
`تم النشر` and its public URL, with no buttons. The read-only bot tool cannot publish.

Preserve `<profile>/seha-voting/messages.sqlite3` across restarts. Hermes registers
native handlers on its existing Telegram connection. The read-only
`seha_coverage_votes` reasoning tool is restricted to the approved profile/group;
buttons are the sole Telegram vote-write surface. Installation details and adapter
checks: `deployment/hermes-seha-voting/README.md`. Real Ghost/SQL and persistence
check: `tests/newsletter/check_telegram_feedback_real.py` (smoke only, worker held).

### Automatic draft announcements — deployed 2026-10-15

The first successful Ghost draft delivery transaction records one announcement.
There is no historical backfill or webhook; manual Ghost drafts and weekly issues
are excluded. The existing bot checks every two seconds while connected, reads the
current draft and sends the existing three-button card. Generation and Ghost
delivery do not wait for Telegram. Draft edits do not trigger another automatic
card; `/votes` still requests cards manually.

Preserve both PostgreSQL `newsletter_telegram_announcements` and the profile's
`messages.sqlite3` (including its new `outbound` table). Definite Telegram failures
retry after at least 30 seconds, respecting longer rate-limit delays. Known message
IDs recover bindings/keyboards/receipts without resending. Uncertain sends and
interrupted backend `sending` claims never automatically requeue: inspect the
group and the stored message/token evidence. Use `/votes` if another card is
explicitly needed; do not reset delivery barriers to force an automatic retry.
The bot needs native Hermes `ctx.spawn_task`; its supervised task is cancelled on
plugin unload/reload and uses the current adapter on reconnect.

Verification on 2026-10-15: 350 automated smoke tests (two existing real-Ghost
tests skipped), plus `check_telegram_announcements_real.py` verify/save/check modes.
The dedicated check covers real Ghost reads, transactional first delivery,
eligibility, unchanged native content, SQLite bindings and no duplicate after
PostgreSQL/MySQL/Ghost recreation. Telegram transport is synthetic; no live group
message or full ingestion cycle is claimed. Run from the repository root:

```sh
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml run --rm --no-deps -v "$PWD:/workspace:ro" -v "$PWD/backend/newsletter:/app/newsletter:ro" -e PYTHONPATH=/app:/workspace/tests/newsletter backend python /workspace/tests/newsletter/check_telegram_announcements_real.py persistence-check
```

`verify` creates marked fixtures once; `persistence-save` records a checkpoint
before service recreation. Keep the smoke worker held and verify the retained
volume attachments before recreation. Production backend/worker and the existing
profile-local plugin were deployed with explicit user authorization; health,
authentication, unchanged worker configuration and repeated successful bot polls
passed. The user will verify the first real card manually. Backup and rollback:
`deployment/FAYAALINK.md`, automatic managed-draft announcements section.

Ghost `/ghost/` owns daily editing, approval by
publishing individual articles, scheduling and discard. Individual news remains
staff-only; only published weekly issues reach readers. Commands below operate
saved snapshots and pipeline queues; `digest-prepare` can create or refresh the
owned issue article section, preserving human content outside it.

**2026-10-14 checkpoint:** newsletter-only backend/Ghost/UI are deployed locally,
with the worker held. Remote is unchanged; no full migration/acceptance is claimed.

`/admin`, `/admin/` and every legacy admin deep/asset link redirect to `/ghost/`;
`frontend/` is archival and not bundled. Story PATCH/approve/reject are retired
unconditionally with HTTP 410 in both modes. The authenticated commands below
remain available; the CLI has no story-edit/approve/reject command. Local retirement
runtime verification is pending for SehaRadar-kbs.6, and final remote rollout
requires explicit user authorization.

`EPINEWS_GHOST_ONLY=true` remains an opt-in generation policy: newly
activation-eligible stories receive automatic draft intent regardless of
`EPINEWS_REQUIRE_APPROVAL`. Legacy false has no editorial UI; approval-required
snapshots stay pending without automatic intent or an approval endpoint, while
approval-disabled generation retains direct-publication intent. Mode changes never
reset existing intent or authorize historical backfill; use the scoped migration
procedure only for explicitly approved IDs.

## Authenticated HTTP CLI

All new-feature automated, manual, browser and layout testing must use only the isolated `epinews-smoke` Docker project: public/Ghost/API origin `http://localhost:19080`, ChangeDetection `http://localhost:19500`. Keep the entire normal local `epinews` stack stopped; do not start, rebuild or recreate its services unless the user explicitly overrides this policy. Setup, maintenance and migration instructions are not permission to start the normal stack for tests. Historical records remain historical; LIVE is separate and deployments require a user request.

Run from repository root with Python 3.10+; this CLI uses only the standard library.
Load `APP_TOKEN` privately into the environment. Never supply tokens as command
arguments, paste them into tickets, or enable shell tracing. `--base-url` accepts
an HTTPS origin or loopback HTTP origin; redirects are refused. The CLI fails
closed without a token and does not echo HTTP error bodies. API authentication
must remain enabled on the server.

```sh
export PYTHONPATH=backend
python3 -m newsletter.operator --base-url http://localhost:19080 status
```

Set `EPINEWS_OPERATOR_URL=http://localhost:19080` to target smoke when omitting
`--base-url` in the examples below. Normal local origin is `http://localhost:8080`,
but that entire stack must remain stopped and must not be used for testing.
The separately authorized test-server tunnel uses `http://localhost:8090`;
HTTP commands can use that tunnel without SSH execution for authorized operations.

### Sources, watches and topics

```sh
python3 -m newsletter.operator sources
python3 -m newsletter.operator source-add 'Agency feed' 'https://agency.example/feed.xml'
python3 -m newsletter.operator source-set WATCH_UUID paused
python3 -m newsletter.operator source-set WATCH_UUID enabled
python3 -m newsletter.operator sync
python3 -m newsletter.operator topics
python3 -m newsletter.operator topic-add 'Topic' --description 'Model guidance'
python3 -m newsletter.operator topic-set TOPIC_ID 'Topic' --description 'Replacement guidance'
python3 -m newsletter.operator topic-delete TOPIC_ID
```

Source IDs are ChangeDetection watch UUIDs. ChangeDetection owns advanced watch
settings (selectors, cadence, fetch backend, credentials); use its own authenticated
UI for these, then `sync` to import authoritative watch details. The existing
newsroom API supports creation and enabled/paused state only. Topic-set replaces
both name and guidance; omitting description clears it. Deletion rejects referenced
topics and the final topic. Manual sync forces discovery and can enqueue new
generation work; it is not a read-only health check.

### Inspect and recover one domain

```sh
python3 -m newsletter.operator status
python3 -m newsletter.operator jobs
python3 -m newsletter.operator events JOB_ID
python3 -m newsletter.operator stories
python3 -m newsletter.operator story STORY_ID
python3 -m newsletter.operator assessment STORY_ID
python3 -m newsletter.operator generation-retry JOB_ID
python3 -m newsletter.operator assessment-retry STORY_ID
python3 -m newsletter.operator assessment-retry STORY_ID --request-id STABLE_UUID
python3 -m newsletter.operator publication-retry STORY_ID
```

- **Generation:** each job gets at most two attempts: the initial attempt and one retry after 30 seconds.
  Capture, screening and generation failures, including expired worker leases, consume this budget.
  Exhausted jobs become `retired`, retaining saved evidence, errors and events; existing over-budget
  failures retire on the next worker pass. Neither completed nor retired/exhausted jobs can be retried.
  Retrying an eligible skipped job rechecks the positive
  health gate; historical override flags cannot bypass it. Active claims reject retry until lease recovery.
- **Assessment:** inspect the compact saved-snapshot assessment returned by the
  authenticated story API/operator output. Plain retry resumes a failed current assessment with
  frozen inputs. A stable UUID requests a new assessment with newer context;
  reuse that UUID after a lost response. Request-ID replay returns the original
  assessment, including its counters/history; it does not reset the request.
  Assessments never regenerate stories or create publication intent. Inspection
  includes outcome, safe reason, uncertainty count, retry/terminal-hold state,
  rubric, latest validated result and accepted evaluation history. Full frozen
  input provenance remains in PostgreSQL.
- **Significance (JevFix smoke-accepted source; deployment pending):**
  only current `public-health-significance-v1` / `draftable` at confidence ≥0.7
  permits initial draft delivery, subject to the unchanged independent preference,
  positive-health and freshness gates. This rubric asks about meaningful consequences
  for population health, prevention or health-system capacity. Routine reporting can
  qualify; factual fidelity, novelty and substantive newsworthiness are not assessed.
  The significance score is descriptive, never a numeric eligibility cutoff.
  `fidelity`, `fidelity_verdict`, `fidelity_confidence` and the choice labels
  `draftable`/`non_draftable` remain compatibility aliases for significant/not
  significant **only under this rubric**. Historical `health-v3` and `draftability-v1`
  keep their original semantics and scores; they cannot grant a current-rubric pass.
  Confidence measures decision certainty, not quality or the winning probability.
  Existing feedback preference evidence, semantics and ≥0.7 downrank withholding
  remain unchanged. Weekly predictions carry their original rubric and remain
  advisory about the saved snapshot, never validation of edited Ghost content.
- **Publication:** retry only an existing outbox row. This requests identity/revision
  reconciliation and preserves uncertainty barriers. It cannot force-create.
  Processing rows reject retry; handed-off rows remain Ghost-owned. A blocked
  uncertain write needs Ghost identity/revision inspection. If no confirming post
  exists, retry remains blocked; never clear the barrier or delete the outbox.

#### JevFix uncertainty and recovery contract

Valid answers below 0.7, of either choice, persist as `inconclusive` with
`reason_code='uncertainty'`, validated probabilities/result and append-only evaluation
history. The first schedules one retry after 30 seconds; the second holds the request
with `terminal_hold=true`. Provider failures between evaluations neither consume nor
reset this uncertainty counter. This is **one uncertainty retry, not a provider retry
cap**. Failed provider/validation/input work uses existing service backoff; expired
claims recover without adding an inconclusive evaluation. Only accepted, unexpired
fenced evaluations enter history.

Safe reasons distinguish `provider_unavailable`, `invalid_response`,
`saved_input_unavailable` (inspect saved evidence) and `lease_expired` from
`uncertainty`. Errors expose fixed credential-safe messages, never raw SDK exceptions,
headers or unvalidated provider bodies. A failed attempt may retain an earlier valid
result; inspect status, reason and history together.

Pending uncertainty defers the outbox until assessment work is due. Exhausted
uncertainty blocks with `assessment_inconclusive` and the causing assessment ID;
a confident negative is a separate `assessment_rejected` hold. Disabled, unavailable
or stale assessment has no timeout bypass. Plain failed-row retry cannot reset an
exhausted request. To reconsider, use `assessment-retry STORY_ID --request-id STABLE_UUID`
with a **new** UUID, then inspect the decision before `publication-retry`. Release is
limited to that assessment's hold after a newer current eligible decision and the
unchanged preference gate; unrelated blocks and all initial-delivery checks remain.
Publication retry alone cannot override the hold. Delivered/deleted identities and
uncertain Ghost writes reconcile first; snapshots and Ghost edits remain preserved.

#### JevFix rollout, backlog and rollback boundary

Source implementation and isolated-smoke acceptance are complete. The
deployed `draftability-v1` contract remains in force until a separately authorized
rollout. No production calls, worker restart, configuration change or queue drain is
authorized by this documentation or smoke acceptance.

Before rollout, inventory eligible undelivered intent: new-rubric automatic discovery
can enqueue assessments for this backlog. Preserve old rows/inputs/results and do
not infer historical uncertainty from generic error text or total attempts. Do not
backfill publication intent, reassess delivered posts or recreate deleted identities.
Take a coordinated backup and align backend/worker images. Old binaries may not
understand `inconclusive`, new constraints or rubric semantics; image-only rollback
is not assumed safe. Hold writers until compatible rollback or coordinated restore
is established, retaining assessment evidence and Ghost uncertainty barriers.

#### JevFix smoke acceptance — 2026-10-17

Built-image suite: **472 tests, 3 skipped, 76.959s**, passed. Two retained real-Ghost
tests and the Docker-CLI-dependent static Compose class skipped inside the backend
container; dedicated real-Ghost acceptance passed. Safe reasons, provider failures
between uncertainty evaluations, atomic history rollback, concurrent/stale fencing,
old-rubric migrations, significance/preference separation, authenticated replay,
and unchanged fast-track/health/freshness/identity regressions are covered.

`check_jevfix_real.py verify` held two exhausted requests through repeated polling,
then released a third hold only after new eligible explicit reassessment, creating
exactly one real Ghost draft and leaving other posts unchanged. The two persistence
modes passed across PostgreSQL/backend/held-worker recreation with exact saved
history, counters, deadlines, holds, requests, events and Ghost posts. New requests
for delivered/uncertain identities are refused, including pending snapshots;
original request replay remains read-only with the normal inspection shape.

Fresh preserved evidence: `epinews-smoke-jevfix-20261017` volumes and
`/home/epinews/jevfix-smoke.json`. Backend/held worker use the same built image
`sha256:cc4229d48f1106549ca10e563d3c0343662a0a79dd2cbe7a1c3a6afb9c70496f`.
Synthetic Jev answers establish application behavior, not live model quality.
No production calls, queue drain, commit or push were performed.

Commands executed from the repository root (worker held throughout):

```sh
export SMOKE_VOLUME_PREFIX=epinews-smoke-jevfix-20261017
smoke() { docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml "$@"; }
smoke up -d --no-deps --wait database ghost-db
smoke up -d --no-deps --wait ghost
# Before the build, run mounts also supplied -v "$PWD/backend/newsletter:/app/newsletter:ro".
smoke run --rm --no-deps -v "$PWD:/workspace:ro" -v "$PWD/backend/newsletter:/app/newsletter:ro" -e PYTHONPATH=/app:/workspace/tests/newsletter backend python -B -c 'from newsletter.db import initialize; import ghost_smoke; initialize(); ghost_smoke.setup()'
smoke build backend
smoke run --rm --no-deps -v "$PWD:/workspace:ro" -e PYTHONPATH=/app:/workspace/tests/newsletter -e SMOKE_VOLUME_PREFIX backend python -B /workspace/tests/newsletter/check_jevfix_real.py verify
smoke run --rm --no-deps -v "$PWD:/workspace:ro" -e PYTHONPATH=/app:/workspace/tests/newsletter -e SMOKE_VOLUME_PREFIX backend python -B /workspace/tests/newsletter/check_jevfix_real.py persistence-save
smoke up -d --no-deps --no-build --force-recreate --wait database backend
smoke up --no-start --no-deps --no-build --force-recreate worker
smoke run --rm --no-deps -v "$PWD:/workspace:ro" -e PYTHONPATH=/app:/workspace/tests/newsletter -e SMOKE_VOLUME_PREFIX backend python -B /workspace/tests/newsletter/check_jevfix_real.py persistence-check
smoke run --rm --no-deps -v "$PWD:/workspace:ro" -e PYTHONPATH=/app:/workspace/tests/newsletter backend sh -c 'unset ASSESSMENT_ENABLED; TEST_DATABASE_URL="$DATABASE_URL" python -B -m unittest discover -s /workspace/tests/newsletter -p "test_*.py" -v'
smoke stop
```

These setup/fixture commands require fresh isolated evidence volumes, never production.

`publication_status='published'`, publication count `published`, and a Ghost post
ID mean **handoff complete**, including draft-origin delivery. They do **not** mean
currently public. `ghost_status` is original intent. `story` explicitly reports
live public state as unknown. Inspect current status in Ghost; the HTTP API does
not supply a live-state endpoint. Later Ghost edits are not reflected in snapshots.

A transport timeout leaves a mutation outcome unknown. Inspect before repeating.
Publication retries reconcile; stable assessment request UUIDs replay safely.
Feedback, source creation and sync have no general request deduplication: check
their current state before repeating a lost-response call.

### Native Ghost coverage feedback

Sign into `/ghost/` and open a delivered managed draft. «هل يستحق هذا الخبر التغطية؟»
offers «👍 يستحق», «👎 لا يستحق» and «إزالة التقييم». Votes concern coverage, not
Arabic writing quality. The latest committed vote is shared, with append-only
staff provenance. Votes never save, publish, change tags or rewrite the article.
Pages, unsaved/unmanaged posts and published/scheduled posts have no panel.
Failures retain the saved vote; retry after restoring the native login/session.

The independent bridge is `/ghost/epinews-feedback/{postid}/`. It uses verified
Ghost sessions and native post-edit authorization, not operator/member login.
Ghost needs the same `APP_TOKEN` in its private `.env.local` as the backend;
Compose loads it server-side. The browser receives no credentials.

`/ghost/staff-weekly/`, its data routes, `/ghost/staff-data/`, staff previews and
`/api/staff/weekly` are retired with 410. Use native Ghost editorial views.
Public news, latest issue and weekly archive routing remain unchanged.

### Cumulative editorial memory

```sh
python3 -m newsletter.operator editorial-memory
python3 -m newsletter.operator editorial-memory-rebuild
```

These use operator `APP_TOKEN` authentication at `GET /api/preferences/editorial-memory`
and `POST /api/preferences/editorial-memory/rebuild`. Inspection returns the current
Markdown and immutable version/run provenance (provider, model, prompt version, creation
time and processed vote cutoff), Unicode character count including headings/whitespace
(maximum 2200), pending work, batch progress and credential-safe failure status. Before
first publication, memory is null and character count is zero. Responses are private,
no-store; the Telegram scoped token does not grant operator access.

The worker advances one bounded memory batch per tick, after generation processing.
Full-history rebuild is due **7 days after the last completed full rebuild**; it uses
the same validated publication path as bootstrap and incremental updates. The rebuild
command returns HTTP 202 with `pending=true`: it queues work without calling a model
or changing votes, Ghost actions or delivery identities. A held worker or missing
`LLM_*` configuration leaves work pending. Repeated requests coalesce; a request during
an active build survives for a subsequent rebuild. Every run freezes its vote cutoff;
later events remain pending. A database advisory lock serializes publication. Provider
failure preserves the last valid version and progress, with 30-second exponential
retry backoff capped at one hour. Inspect before repeating an uncertain request.

If a pending run's provider URL, model or prompt version differs from current
configuration, the next configured tick marks it `superseded` and freezes a new
full-history rebuild under the current configuration and a fresh committed cutoff.
The superseded run, inputs and partial progress remain audit evidence; the last
published version remains authoritative until replacement completes. Missing
configuration holds work. Do not restore obsolete settings or reset SQL progress
to unblock rollover. An idle published version is not replaced merely by changing
configuration; request a rebuild for immediate refresh. Assessment/digest inputs
select a version published by their frozen cutoff with no later-dated active
evidence, rather than accidentally consuming a version published during a slow read.

Backend and worker share the Compose `editorial_memory` named volume mounted at
`/data/editorial-memory`. `EDITORIAL_MEMORY_PATH` defaults to
`/data/editorial-memory/EditorialMemory.md`; keep overrides within that mount (or
explicitly provide another persistent shared mount). PostgreSQL versions, runs, state
and immutable feedback evidence are authoritative; Markdown is an atomically replaced
cache. Back up PostgreSQL with the existing coordinated writer-stopped backup, and
include the named volume as a convenience copy. Restore PostgreSQL first; the next
worker tick repairs a missing/stale file from its current validated database version,
even without provider credentials. A file repair failure reports `artifact_error`;
fix volume permissions/path and allow another tick. Never recover by editing the file,
clearing cutoffs, deleting versions or resetting feedback. Volume loss alone does not
require an LLM rebuild; loss of authoritative history cannot be recovered from the
Markdown file alone. Preserve the volume across container recreation.

This cumulative full-history memory supersedes earlier recent-only examples and
no-memory guidance for editorial learning. Recent examples may remain supplementary;
they do not replace cumulative memory or authorize historical vote-action backfill.

#### Isolated acceptance — 2026-10-16, source only

The implementation owner reported the final baked-image regression suite:
**422 tests, OK, three skipped, 59 seconds**, including configuration-rollover and
cutoff review fixes. Final backend image is
`sha256:2763ff6f2efa468f515996d36a1b922e621f65127445ed1395e6edf3e63659fc`.
Backend recreation and held-worker refresh to that image passed stored checkpoint
verification in both backend and a one-off worker, plus backend/UI health and
operator-memory auth/provenance/count/no-store checks. Anonymous, wrong-token and
scoped Telegram-token GET/rebuild requests returned 401 without mutation.

`tests/newsletter/check_editorial_memory_real.py` acceptance evidence:

- 45 events aged 120 days, three actual HTTP batches, both labels, 16 recurring
  procurement ignores and a meaningful-change like; old evidence and frozen
  snapshots survive incremental updates and multibatch correction/clear rebuilds.
- Actual HTTP 503, invalid whitespace, bounded condensation failure, retry backoff,
  exact 2200-code-point Arabic/emoji/combining-mark/trailing-whitespace output and
  untruncated 2201-character condensation input; last valid DB/file preserved.
- Concurrent processors/votes/rebuild requests, committed-cutoff ordering and
  actual SIGKILL during an HTTP request; durable retry and lock recovery passed.
- Real HTTP staff API, native Ghost session bridge and Telegram API: six accepted
  actions (three publish, three permanent delete), saved edits and delivery mappings
  unchanged, replay/conflict/refusal/no-recreation and uncertain Page reconciliation.
  Thirteen feedback events and seven action rows (six terminal, one uncertain Page)
  supplied seven active events to the memory HTTP provider. A real Jev SDK HTTP
  request received the exact published memory; validated assessment/withholding passed.
- PostgreSQL/MySQL/Ghost/backend/UI recreation preserved native posts/deletion,
  delivery/action history, DB/file memory and frozen assessments. Comparisons exclude
  related author clocks and membership-tier `updated_at`, not post editorial fields;
  raw checkpoints remain retained. Missing/corrupt-file repair and real filesystem
  failure handling passed.
- Canonical `smoke.py` ingestion passed with actual ChangeDetection/worker captures,
  synthetic classifier/provider, failure/retry/retirement, deduplication, auth,
  admin/assets and retired-mutation checks. The worker ran only for this processing.
  This was the ingestion segment, not the build-owning full `run_smoke.sh` runner.

The full deterministic run was repeated on fresh `*_newimage_state` and
`*_newimage_memory` volumes, without root execution or manual ownership changes:
57 events, 13 versions, 30 captured HTTP requests. Fresh-volume UID10001 write checks
passed; Dockerfile creation/chown of `/data/editorial-memory` resolves the original
root-owned-volume failure for new volumes. Existing volumes with incorrect ownership
still need explicit permission repair. Final-image replay preserved both this run and
the original run; their artifact SHA256 is
`dff8c52c0a68ce0bd8dd42a7c2a27867427c0c629c982fb70c4ade4135753ccc`.
The handler artifact SHA256 is
`36796c4475060bd55940108b7c1df3db72c1d4aad97dba721bf67669cc18b372`.

All resources use project `epinews-smoke`, prefix
`epinews-smoke-editorial-memory-20261016-r3`. In its `*_smoke_state` volume,
`/home/epinews/editorial-memory-real/` retains `checkpoint.json`, `requests.jsonl`,
`handlers.json`, `handlers-requests.jsonl`, `results.log` and
`ingestion-f1749fc0030d473cbfe34def424088ab.log`. Dedicated smoke owner/integration
caches in that directory are mode0600; never print them. The ordinary and handler
artifacts are at `/data/editorial-memory/EditorialMemory.md` and
`/data/editorial-memory/handlers/EditorialMemory.md`. Fresh-run evidence uses volumes
`${SMOKE_VOLUME_PREFIX}_newimage_state` and `${SMOKE_VOLUME_PREFIX}_newimage_memory`
with the same internal checkpoint/artifact paths. Earlier failed-run volumes remain.

These deterministic rules prove transport, provenance, persistence and recovery,
not live-model semantic learning/effectiveness. Jev's hard-coded base URL alone was
redirected; SDK serialization/HTTP/validation were real. Telegram transport/group UI
was not contacted. Handler fixtures were natively created and recorded as delivered;
this does not establish a new automatic generation-to-Ghost delivery cycle. Ghost
used the retained image and current read-only bridge/assets, without a Ghost build.
No production rollout, commit or issue closure was authorized by this acceptance.

##### Reproduce retained verification

From the editorial-memory worktree, use this same explicit temporary overlay. It
avoids the absent worktree `.env.local`; `serve` reads only the protected smoke
integration cache. The baked backend code is used, with the repository mounted
read-only at `/workspace` for tests. Do not run `run`, `handlers` or `handlers-setup`
again against retained fixtures; use verification modes below.

```sh
export SMOKE_VOLUME_PREFIX=epinews-smoke-editorial-memory-20261016-r3
smoke_memory() {
  docker compose -p epinews-smoke -f docker-compose.yml \
    -f tests/newsletter/compose.smoke.yml -f /dev/stdin "$@" <<'YAML'
services:
  backend:
    env_file: !reset []
    command: [python, /checks/check_editorial_memory_real.py, serve]
    environment:
      SMOKE_VOLUME_PREFIX: epinews-smoke-editorial-memory-20261016-r3
    volumes: !override
      - editorial_memory:/data/editorial-memory
      - smoke_state:/home/epinews
      - ./tests/newsletter:/checks:ro
      - .:/workspace:ro
  worker:
    env_file: !reset []
    environment:
      SMOKE_VOLUME_PREFIX: epinews-smoke-editorial-memory-20261016-r3
      EDITORIAL_MEMORY_PATH: /data/editorial-memory/handlers/EditorialMemory.md
    volumes: !override
      - editorial_memory:/data/editorial-memory
      - smoke_state:/home/epinews
      - ./tests/newsletter:/checks:ro
      - .:/workspace:ro
  ghost:
    env_file: !reset []
    volumes:
      - ./deployment/feedback-bridge-v1.cjs:/opt/feedback-bridge-v1.cjs:ro
      - ./deployment/install-feedback-v1.cjs:/opt/install-feedback-v1.cjs:ro
      - ./deployment/epinews-feedback-v1.js:/opt/epinews-feedback-v1.js:ro
      - ./deployment/epinews-feedback-v1.css:/opt/epinews-feedback-v1.css:ro
YAML
}
smoke_memory up -d --no-deps --no-build --wait database ghost-db ghost backend ui
smoke_memory up --no-start --no-deps --no-build --force-recreate worker
smoke_memory exec -T backend python /checks/check_editorial_memory_real.py verify
smoke_memory exec -T backend python /checks/check_editorial_memory_real.py handlers-verify
smoke_memory exec -T backend python /checks/check_editorial_memory_real.py endpoints
smoke_memory run --rm --no-deps worker sh -c \
  'python /checks/check_editorial_memory_real.py verify && python /checks/check_editorial_memory_real.py handlers-verify'

# Verify the separate fresh-image checkpoint on the same retained PostgreSQL.
docker run --rm --network epinews-smoke_default \
  -e DATABASE_URL=postgresql://epinews:smoke-postgres@database:5432/epinews \
  -e SMOKE_VOLUME_PREFIX -e PYTHONPATH=/app:/checks \
  -v "$PWD/tests/newsletter:/checks:ro" \
  -v "${SMOKE_VOLUME_PREFIX}_newimage_state:/home/epinews" \
  -v "${SMOKE_VOLUME_PREFIX}_newimage_memory:/data/editorial-memory" \
  epinews-smoke-backend:local python /checks/check_editorial_memory_real.py verify

# End with all smoke services stopped, preserving containers and every volume.
smoke_memory stop
smoke_memory ps -a
```

Final acceptance ends with all smoke services stopped and the refreshed worker
Created/held. The normal Mac stack and production remain untouched.

### Explicit feedback, calibration and weekly drafts

```sh
python3 -m newsletter.operator feedback STORY_ID like
python3 -m newsletter.operator feedback STORY_ID ignore
python3 -m newsletter.operator feedback STORY_ID clear
python3 -m newsletter.operator calibration
python3 -m newsletter.operator digests
python3 -m newsletter.operator digest-prepare
```

Feedback labels the original saved snapshot, not later Ghost edits. Relabel/clear
changes future examples without rewriting history, completed assessments or
existing issues. Publishing/discarding in Ghost never implies a label. Calibration
uses first non-clear labels and predictions saved before first feedback; agreement
counts only confident directional predictions, with model/rubric and weekly cohorts.

Manual `digest-prepare` builds/resumes one initial draft for the last completed news
week, or refreshes its owned section when already delivered. Ghost publishing must
be enabled/configured. Only delivered managed identities confirmed currently
published in Ghost qualify; failed reads fail closed. Freeze current edited full
content and canonical Ghost URLs before selection, using source date (otherwise
local generation date), not Ghost publication date. Scheduled/draft/deleted/unmanaged
or unconfirmed posts cannot qualify merely because handoff completed.

Every qualifying article's complete extracted edited text is included
deterministically, without a 40-article cap. Only highlight model inputs are capped
at 40. Missing LLM configuration uses a deterministic generic intro and first five
highlights, without invented facts; configured provider errors fail preparation.
Generated article links point to original sources. Medical-fact/advice sections
remain manual; no external email is sent.

**Digital Weekly freeze — source implementation, not deployed:** the first confirmed
Ghost `published` state persists `newsletter_digests.first_published_at` (observation
time, not the editable Ghost publication date). All preparation/refresh callers stop
automatic editorial writes permanently for that issue, including late approvals and
after unpublishing, rescheduling or republication. Editors may still edit it in Ghost.
Existing published issues freeze when first observed; delivery alone does not prove
publication. Preserve this column in PostgreSQL backups/restores; never clear it to
resume refresh. Publication transitions entirely between observations are not inferred.

While running with publishing enabled/configured, the worker refreshes owned article
sections hourly until first confirmed publication, even when `NEWSLETTER_WEEKDAY`
is empty. It retains the stored week/system, title, URL, publication status, human
content outside the marked section and other native Ghost editor nodes. Highlights
are not regenerated. The fully stopped normal local stack does not run these automatic refreshes.
Preexisting delivered legacy unmarked issues are not automatically overwritten.

Updates freeze each `pending_update` revision before PUT. Confirmed inclusion stays
on the previous revision until acknowledgement. Uncertain writes only reconcile,
never resend. A definitive Ghost 409 concurrency rejection permits a later rebase
of the frozen section onto current human edits; missing/changed ownership markers
or unconfirmed outcomes block recovery. Keep human additions outside the marked
article section. Never clear mutation barriers or create replacement issues.
Scheduled issues retain their existing refresh behavior and do not establish the
publication freeze. After publication, a pending revision may still be acknowledged
read-only if its exact section is confirmed in Ghost; unconfirmed writes remain held.
Publication observed on the final version read cancels the PUT, retaining pending
inputs as evidence. Frozen issues never retry those inputs as a content update.

**Freeze smoke acceptance — 2026-10-21 (`SehaRadar-0tp.2`):** all 59 focused
digest/staff/operator tests passed. Real Ghost `check_digest_revision.py run` and
`verify` passed draft/scheduled refresh, actual HTTP 409 rejection/rebase, accepted
PUT response loss, read-only reconciliation after publication, late-edit exclusion,
manual native-document edits and permanent freeze after unpublish/republication.
PostgreSQL, MySQL, Ghost and backend were recreated before `verify`; exact HTML,
Lexical nodes, issue identity, revision, selection inputs, immutable story snapshots
and first-publication timestamp survived. These checks use real Ghost API edits,
not browser clicks; article delivery evidence is seeded, not a test of article gates.

Retained mounts were mixed: PostgreSQL `epinews-smoke_database`; backend
`epinews-smoke_{editorial_memory,smoke_state}`; Ghost/MySQL
`epinews-smoke-acquisition-20261020_{ghost_content,ghost_mysql}`. The temporary
`digest-freeze.compose.yml` override pins those exact external volumes, preserves
Ghost origin `http://localhost:19081` and its bridge/asset mounts, and mounts current
backend source/checks read-only. No image build was needed; the worker's container
and Created state were unchanged. UI was not started. Final database/backend are
healthy, Ghost/MySQL stopped, and the normal Mac stack was untouched.

Executed lifecycle (with `FREEZE_OVERRIDE` pointing to that inspected temporary file):

```sh
freeze_smoke() { docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml -f "$FREEZE_OVERRIDE" "$@"; }
freeze_smoke config --quiet
freeze_smoke up -d --no-deps --no-build --wait ghost-db ghost
freeze_check() { freeze_smoke run --rm --no-deps -v epinews-smoke-acquisition-20261020_smoke_state:/home/epinews -e GHOST_PUBLIC_URL=http://localhost:19081 -e ASSESSMENT_ENABLED=false -e DIGEST_REVISION_STATE=/home/epinews/digest-freeze-20261021.json backend python /checks/check_digest_revision.py "$@"; }
freeze_check run
freeze_smoke stop backend ghost
freeze_smoke up -d --no-deps --no-build --force-recreate --wait database ghost-db
freeze_smoke up -d --no-deps --no-build --force-recreate --wait ghost backend
freeze_check verify
freeze_smoke stop ghost ghost-db
```

Evidence: `epinews-smoke-acquisition-20261020_smoke_state:/home/epinews/digest-freeze-20261021.json`,
SHA-256 `a6bc32e6b55bd07e956d38364c46650d0395674a25e53fbb372bc8f9ccb29ede`.
PostgreSQL schema `digest_revision_d6989e34f962494082e354ca89711b6c`, Ghost issue
`6ad888e3f1c2540001f1eebf`, revision 7, first-publication observation
`2026-10-21T09:42:05.026989+00:00`. Preserve this evidence and the mixed volumes.
This acceptance does not authorize production deployment.

Native feeds, including newsletter RSS, are blocked; external RSS campaigns are
not presently supported. Shared content images/media/files remain public despite
individual-page privacy. Individual-article social sends/resends are retired with
HTTP 410. This CLI offers neither; the worker social hook sends nothing and leaves
historical targets/deliveries untouched. Publication retry does not send social posts.

Run all new-feature verification only in `epinews-smoke`. Commands for
`test_digest.py`, `test_staff.py`, smoke-image `check_weekly_access.cjs`
(`epinews-smoke-ghost:local`), read-only `check_weekly_http.py` explicitly targeting
`http://localhost:19080`, and real-Ghost `check_digest_revision.py run`/`verify`
are in [README](../README.md#tests). Use the smoke Compose project/files below.
Use a real smoke staff session at `http://localhost:19080` for manual/browser
desktop/mobile workspace, private-preview and native-edit checks. Keep the entire
normal local stack stopped; never run fixtures against normal data.

## Scoped pending migration — preparation only until authorized rollout

Migration uses the installed backend dependencies and `DATABASE_URL` inside the
backend container. It does not call initialize, change activation, approve stories,
regenerate snapshots, or alter assessment history. An additive
`newsletter_migration_runs` ledger is created under activation lock `710301` only
by `prepare`; no central schema hook is required. Back up this table with PostgreSQL.

Execution requires `EPINEWS_GHOST_ONLY=true`, configured/enabled publication, and
`process_publication(story_id=...)` whose claim **and expired-claim recovery** are
scoped to that exact ID. The global worker must be held for controlled rollout;
the migration makes one scoped attempt per selected ID, never drains the outbox.
Keep unrelated background publication writers held during inventory/execution.

Smoke testing examples, run from repository root (actual user-data migration
requires separate authorization; these commands do not authorize deployment):

```sh
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml exec -T backend python -m newsletter.migration inventory
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml exec -T backend python -m newsletter.migration dry-run --ids 12 19
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml exec -T backend python -m newsletter.migration prepare --run-id RUN_UUID --ids 12 19
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml exec -T backend python -m newsletter.migration audit --run-id RUN_UUID
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml exec -T backend python -m newsletter.migration resume --run-id RUN_UUID
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml exec -T backend python -m newsletter.migration audit --run-id RUN_UUID
```

Use a real stable UUID for `RUN_UUID` and approved IDs, not the example IDs. Remote
commands must use the `paramiko-test-server` helper and the installation's
`/opt/seharadar-test/compose.sh` wrapper; do not deploy or start services via these
examples. Keep the entire normal local stack stopped. Deployment and coherent backup are rollout
gates owned by the main integration task.

1. Immediately before authorized rollout, hold writers, take coherent
   PostgreSQL/MySQL/Ghost-content backup, and retain rollback images/configuration.
2. Run **inventory**: a repeatable-read, read-only report of exact eligible IDs,
   activation timestamps, original job/revision/capture, outbox identity/state/lease,
   and per-story exclusions. **dry-run** restricts the report to supplied IDs and
   reports missing IDs. Neither command creates a ledger or changes queues.
3. Get explicit approval of the exact ID set. Eligible means pending, undelivered,
   completed capture/generation, created at/after persisted publication activation
   and no later than inventory cutoff. Rejected, approved, handed-off, historical,
   public-intent, processing and uncertain/blocked rows are excluded. Inventory and
   preparation exclude every processing row, including an expired claim.
4. **prepare** rechecks that exact set under story/outbox locks and persists a
   fresh inventory and IDs atomically. Any missing/ineligible ID rejects the whole
   preparation. Same UUID/set replays the original ledger; a changed set is refused.
   Preparation creates no delivery intent. Audit the stored set before execution.
5. **resume** processes only persisted IDs. It rechecks eligibility and frozen
   snapshot identity/revision and frozen/checkpointed outbox identity before any
   recovery or insertion. Only an expired, identity-matched, non-ambiguous processing
   claim already in the prepared run may reach scoped publication recovery. Live
   claims, missing leases, changed snapshots/identities and write barriers remain
   untouched. Resume does not clear claims itself.
   New draft intent sets `ghost_only=true`. An eligible legacy draft gets only that
   metadata flag set under the same story/outbox locks before delivery, enabling
   initial Jev tag preparation. Content, identity, availability/backoff and uncertainty
   markers are preserved; the publisher owns subsequent claim/delivery transitions.
   Enqueue and its identity checkpoint commit before Ghost is called. A crash
   resumes from those durable records. No synthetic review/approval event is added.
6. **audit** is read-only: compare durable IDs/inventory/outcomes with current
   per-ID state. Successful delivery is handoff, not a live publication claim.
   Verify at most one Ghost identity per selected story and inspect current status
   in Ghost. Compare unrelated queues, snapshots, jobs and existing Ghost content
   with the backup/inventory; they must remain untouched by migration.

An ambiguous write blocks resumption for that story. Inspect Ghost and request
`publication-retry` only for the selected ID to reconcile; while the worker is held,
an authorized operator can invoke `process_publication(story_id=ID)` to perform
that exact reconciliation. No absent post proves non-delivery. If reconciliation
confirms handoff, audit records completion; otherwise retain the barrier and block.
Public intent is never converted to draft. Missing/changed outbox identity after a
checkpoint blocks rather than creating a replacement. Failed draft delivery retains
its backoff; resume later, or explicitly request a selected-ID publication retry.
Blocked/changed stories do not prevent processing other selected IDs. Resume makes
one attempt per ID and can return pending/failed/blocked outcomes; command success
does not mean all handoffs completed. Assessment deferral and retry backoff may
require a later resume. These commands do not authorize rollout.

## Cloudflare reader Content API policy — source-only, not deployed

**2026-10-21 staging supersession:** the reader and Content API changes are now
verified in isolated smoke/approved edge staging, with production unchanged.
Capacity remains blocked; final browser/build/test results remain pending the main
agent's report. See [`../CF.MD`](../CF.MD) and
[`../public-web/README.md`](../public-web/README.md) for evidence and standalone
Docker commands. Persist Ghost `logging__level=warn` and query-key redaction
middleware, nginx's server-scoped query-free access logger and Content-API-only
native error-log suppression, and Worker `redact_query_string: true` in any approved
rollout. Redacted access logs retain failure status diagnostics. Production overlay
mounts and separate-origin Tunnel/Caddy/trusted-host forwarding require explicit
verification; this is a handoff, not deployment instructions. Live-edge native
login, 50 MiB upload, Telegram and ChangeDetection WebSocket round trips remain
unverified. Earlier source-only checkpoint follows.

2026-10-21 (`SehaRadar-8siq`, `CF.MD`): source nginx and Ghost middleware allow
public read-only `/ghost/api/content/*` and supported versioned equivalents.
Ghost validates the Content API reader key and exposes currently published content;
drafts, scheduled, unpublished and deleted posts remain unavailable publicly.
Internal tags are no longer considered private; a reader may omit undisplayed tags.
Admin API/staff authentication, operator Bearer authentication, retired staff 410s,
and feeds/search/sitemap/member/preview restrictions remain. A Content API key is
not an Admin API key or operator credential. This source change is not a rollout;
production deployment and smoke service recreation require separate coordination.
