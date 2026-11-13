# Physical Weekly — runtime operations and historical prototype

## Cumulative surveillance — source-only, 2026-11-13

New weekly tables cover saved evidence from the first confirmed issued week
through the current issue. Digital preparation performs the aggregation once;
print copies the current Ghost table and its coverage/source notes. Columns are
country, disease and aggregated number, with incompatible counts labelled
separately. Legacy disease-first tables remain readable.

Classic v3 retains the front/back design and adds labelled continuation sheets
when the surveillance table needs more room. All country/disease rows remain in
the composition; the old six-row limit does not apply to new compositions.
Preview still checks every page for fit and preserves all editorial text.
Frozen v1/v2 HTML and previously exported PDFs are not recomposed.

This revision is not deployed. Staging was waived; see
[`OPERATORS.md`](../OPERATORS.md#cumulative-weekly-surveillance--source-only-2026-11-13-seharadar-jyqy)
for historical evidence, retry and rollout boundaries.

## Current runtime — deployed, 2026-10-24

The user selected **Classic Newspaper front + paired back** as the standard for
all future new physical editions and authorized source integration. The runtime
is implemented in `backend/newsletter/physical.py`, the additive print schema in
`backend/newsletter/db.py`, and this directory's `runtime.py`,
`runtime-template.html` and `Dockerfile.runtime`. The selected references are the
[Classic front, back and PDF](../../docs/physical-weekly/layouts/README.md), with
geometry in the [Classic design contract](../../docs/physical-weekly/layouts/DESIGN.md).
The [approved scope](../../PhysicalNewsletter.md) and
[operator workflow](../OPERATORS.md#physical-weekly--deployed-2026-10-24)
provide the editorial context.

**Production deployed with user-authorized commit/push and staging waiver.**
Source `23d89d7a2b34c3a82218b20233240417f742e779` and follow-up
`338a0fba4525b8d42b146ce14a9c69f3b570667e` are pushed. Runtime images and the
public reader are deployed; exact identities, preservation evidence and rollback
are in the [deployment record](../FAYAALINK.md#physical-weekly--deployed-2026-10-24-monitoring-degraded-seharadar-0tp11).
`SehaRadar-0tp.11` is deployed with **active stale/collection-failed monitoring**,
not entire-system health. `.9` remains partial; `.12` existing-weekly editorial/
physical proof remains pending. No existing weekly was prepared, saved, approved
or exported. Earlier source-only/no-build evidence below is a historical checkpoint.

The week-41 six-column prototype below is **historical baseline evidence**, not
the current runtime template or a command for exporting managed weekly issues.
Classic retains a six-column base but changes its composition: front rows are
`44 / 9 / 19 / 96 / 213 / 8 mm`, with 3 mm gaps, a ruled two-column lead copy
block and a three-column back knowledge desk. Use the Classic references above
for current layout decisions; do not restore the baseline's 108 mm lead or
201 mm highlights allocation.

### Prepare → edit → save → preview → approve → publish → export

**Future-issue editorial continuity — deployed, 2026-10-29 (`SehaRadar-4qeq`, rollout `SehaRadar-gtti`):**
Digital issues continue to include every eligible article. Only physical editions
use the manually selected three-report/five-brief limit. New configured digital
preparations automatically acquire evidence for medical, seasonal and historical
sections through the existing guarded article renderer. Candidate URLs, captures
and generated copy persist in the digest's selection inputs; retries retain usable
evidence and replace exhausted/unsuitable sources. History requires an explicit
event date whose anniversary falls in the reporting week. A failed acquisition or
ungrounded response fails preparation rather than inventing supporting content.
Legacy frozen inputs and unconfigured preparation keep their editor placeholders.

Print preparation retains uniquely linked editorial report changes in the digital
weekly, separates explicit source paragraphs from body text, and accepts external
knowledge citations. Printed references remain plain-text credits; original URLs
and markup are retained in the saved weekly HTML. Main article selection stays
manual, and preparation never truncates overfull copy. Published digital issues,
saved print versions and frozen PDFs are not migrated.

Staging was explicitly skipped. Final-image disposable Docker checks passed 129
backend tests and 93 worker-applicable tests, covering acquisition, numeric/excerpt
grounding, source recovery, evidence persistence, full digital inclusion and print
copy preservation. Backend/worker were surgically recreated over their individual
live bases; other service images remain unchanged. Use all seven production overlays,
adding `weekly-continuity.compose.yml` after `logov2.compose.yml`. Live-provider/source
quality and full staging acceptance remain unverified. See `../FAYAALINK.md` for
backup, preservation evidence and rollback.

**Illustrated Classic v2 — source-only (`SehaRadar-7386`, includes `SehaRadar-wd0w`):**
the three reports, five briefs and study can each use one existing image (nine
editorial photos plus the logo). Brief/study images are explicitly associated with
a saved candidate; changing that association never replaces editorial text or its
source. New preparation uses unique exact source links to initialize associations;
legacy saved copy is not guessed or backfilled on reload. An editor can associate
an existing custom study with any saved candidate, independently of the original
digital-study selection. The selected study cannot also appear as a report/brief.

V2 uses content-sized sections and larger back-report photographs instead of the
fixed empty lead/report allocations. Images remain proportional and uncropped;
the two tabloid sides, 14 mm safe margins and minimum 13 pt body stay unchanged.
The exact saved week-42 copy with all nine offered images fits two pages with no
layout errors; both PDF pages were visually inspected. Focused Docker checks:
32 renderer tests, 17 backend tests, bridge/installer/DOM checks and real Chromium
controls at 1440/390 px passed; 36 PostgreSQL integration tests were skipped.
No staging stack was started. This revision is **not deployed**.

New HTML uses `classic-newspaper-v2`; the renderer still accepts frozen v1 HTML
without recomposition. API/renderer `/html` versions must cut over together, then
the new bridge/UI can be activated. A saved frozen v1 edition stays v1 until an
explicit changed composition is saved and previewed; do not re-prepare a curated
edition merely to enable image associations. Keep current production images and
all deployed overlays when planning rollout (including the renderer network).

**PDF preview correction — deployed 2026-10-25 (`SehaRadar-rm9o`):** the panel now embeds
the actual rendered PDF and retains a new-window link. Layout overflow, overlap,
safe-area or pagination failures produce a diagnostic PDF with a visible warning;
they do not freeze the composition or enable approval. Other rendering/asset and
composition errors still fail. Only a fitting preview freezes the version.
The renderer must be updated before the backend because its response now includes
`fits` and `layout_errors`; the bridge forwards `X-EpiNews-Print-Fits` and a bounded
`X-EpiNews-Print-Warning`. User waived staging; surgical renderer → backend → Ghost
rollout passed 23 renderer/9 backend offline checks (36 SQL skips), Ghost bridge/
DOM/native-installer checks and 24 read-only production routes. Worker and PDF
nginx/native plugin remain unchanged. Exact images, preservation and rollback are
in the [deployment record](../FAYAALINK.md#embedded-diagnostic-pdf-preview--deployed-2026-10-25-seharadar-rm9o).
Live browser POST-preview acceptance remains with the parent; monitoring remains
stale/collection-failed. Deployment does not establish whole-system health.

**Image defaults — source-only (`SehaRadar-wd0w`):** newly included articles select
their first safe offered image by default. Editors can choose **بدون صورة**;
intentional omission survives reload and remove/reinclude. Text-only articles are
valid, and the imageless lead uses the full width with two text columns. Saved
and frozen versions are not backfilled. This change has not been deployed.

1. Open a saved **managed weekly issue** in native Ghost Admin and expand the
   print panel. The Ghost 6.67.0 overlay sits outside the editable document.
   `/ghost/epinews-print/{ghost_id}` verifies the native session and that staff
   member's post-edit permission; credentials remain server-side. Its backend
   routes are `/api/ghost/posts/{ghost_id}/print` and `/print/preview`.
2. **Prepare** reads the current digital weekly and its saved article membership,
   then currently public managed Ghost articles still referenced by that issue.
   It saves the opening/supporting copy, candidate content, source weekly HTML
   and current editorial dictionaries as a new print version. It does not run
    discovery or select main articles automatically. Unambiguous linked briefs
    and the study default to their first offered existing image. Re-prepare is an explicit
   fresh snapshot and requires another preview and approval.
3. **Manually select and edit** independently of the digital issue. There are
    **at most three main article slots**, each independently selected:
   `front-lead`, `back-main`, `back-support`. Each article and slot may occur only
    once; unselected slots remain empty. Review the default existing image or
    choose **بدون صورة**, and
   edit its print headline, brief, plain-text source, alt text and caption.
    Every selected article needs a headline, brief and source for preview.
    Each of the five briefs and the study also has a saved-candidate association
    and optional image controls. Select **بدون صورة** to omit a photo; bulk image
    selection/clearing applies to all associated blocks without including articles.
   Edit the title/week/date, opening, highlights, surveillance and knowledge too.
   Optional grounded opening/article suggestions require configured generation
   and explicit application; manual editing works without it. The study belongs
   only in knowledge, with attribution, not also in a selected article slot.
4. **Save** persists changed composition as a new immutable version; unchanged
   saves do not increment it. Saving is not approval. Prefilled drafts retain
   **all** highlights and surveillance rows, even over capacity, so editors can
   edit/remove them explicitly. Successful preview/final composition allows at
   most **five highlights and six surveillance rows**. No silent truncation or
   automatic fit is performed. Shorten or remove copy explicitly when it overflows.
5. **Preview both sides successfully.** The first successful preview freezes the
   exact self-contained HTML, including template/CSS, selected image bytes, logo
   and both fonts, with its HTML SHA-256, template version and validation report.
   A failed preview does not freeze it. Later previews and export use that HTML,
   not current assets or template files. Review both PDF pages before approval.
   To change a frozen composition, save a changed version (or explicitly
   re-prepare), then preview it again; source/template/dictionary edits alone do
   not refresh the saved preview or regenerate a PDF.
6. **Approve the exact saved, successfully previewed version.** First approval
   queues the initial export, including while the digital issue is still a draft
   or scheduled. Corrections saved/re-prepared before public publication cancel
   that waiting request and require the new version's preview and approval;
   prior version history remains. If already public, first approval queues export
   immediately. Approval alone never replaces an existing downloadable PDF.
7. **Publish the digital weekly through Ghost**, with `status=published` and
   `visibility=public`. Scheduling or member-only visibility is not sufficient.
   The independent worker export loop uses `POLL_INTERVAL_SECONDS` and the
   requested approved version. It checks Ghost publication/visibility directly
   before rendering and again before activating the result. Waiting for public
   publication requeues after 30 seconds without spending a failure attempt.
   Print failure does not block publication or rewrite the digital weekly.
8. A successful worker export stores the PDF and checks, then atomically makes
   that version the downloadable artifact. Later corrections require **save →
   successful preview → approval → explicit replacement export**. The export
   action requires `replace=true` if another artifact exists; the panel exposes
   this as its replacement action. Editing, preparing or approving alone does
   not replace the previous output.

The renderer validates exactly two portrait **279 × 432 mm** pages, front/back
page numbers **1/2**, **14 mm** safe margins, embedded Arsenica Arabic and Thmanyah
digit fonts, decoded/proportional images at least 150 DPI, and no overflow,
clipping, hidden copy, shrinking or PDF links/interactive features. Validation
success is not actual-size/duplex approval.

### Export recovery and public download

Export state is `idle`, `queued`, `rendering`, `failed` or `ready`. Rendering is
single-writer with a claim token and five-minute lease. Failed exports permit
**three failure attempts total**, with **30 seconds** before an automatic retry;
after the budget is exhausted, inspect publication and renderer availability,
then use the explicit export/replacement action for the same approved current
version. Reload saved panel state after an uncertain response or version conflict
before acting. Do not clear claims/barriers or reset counters in SQL.

The previous successful artifact remains stored and downloadable while a
replacement is pending or fails, provided the digital issue remains public.
Availability is determined on every request by a direct Ghost identity,
publication and visibility read, not by an old delivery marker or a visible link:

- `GET /api/public/weekly/{ghost_id}/print` returns availability and the download
  URL only for an approved completed artifact belonging to a currently public issue.
- `GET /api/public/weekly/{ghost_id}/print.pdf` returns the stored bytes after a
  SHA-256 check. Both routes use `private, no-store`; missing artifacts and
  draft/scheduled/non-public/unpublished/deleted issues are unavailable (404).
  A failed upstream read or corrupt artifact is not served as a successful PDF.
- Unpublishing or restricting visibility hides access without deleting the
  artifact. Republishing **the same Ghost identity** publicly exposes the same
  stored PDF bytes again, without rendering. Source/article/template edits do
  not trigger regeneration.

The public label is **تحميل النسخة المطبوعة**, outside the printable composition
and stored Ghost HTML. Both serving surfaces need the integration: Cloudflare
vinext `public-web/app/weekly-newsletter/page.tsx` and `[slug]/page.tsx` check
availability and append the link; origin `weekly-index.hbs` / `weekly-post.hbs`
use `weekly-print-download-v1.js` installed as a content-hashed theme asset.
The reader proxies the exact public GET endpoints to the origin without caching.
Production synchronized the persistent active theme
`/srv/docker/epinews/production-theme/edition-epinews-ea97608` as well: its installer
runs after the weekly overlay and can replace its templates. Retain both copies.
The native post template uses `foreach tags` / `#match slug` / `../id`, because
Ghost `has` matches display names, not slugs. **Never mutate a
weekly post's stored Ghost HTML to insert the download.**

### Storage, backups and runtime service

| PostgreSQL table | Durable data |
| --- | --- |
| `newsletter_print_editions` | Digest identity; current, requested and downloadable version pointers; status, failure attempts, availability time, claim token, lease and error |
| `newsletter_print_versions` | Immutable composition/source/dictionary JSON; first successful frozen HTML and hash/template/checks; approval; final PDF `bytea`, SHA-256 and checks |

The historical prototype PDF was **10,269,284 bytes**; the deployed runtime's
validated fixture PDF was **10,270,476 bytes (about 10.3 MB)**, not an exported
managed edition. PostgreSQL
`bytea` keeps artifacts with their edition/version metadata. A complete `pg_dump`
includes both tables, JSON, frozen HTML/embedded resources and PDF bytes: **no
extra print-artifact volume is required**. Include them in the existing coherent
PostgreSQL/MySQL/Ghost-content/configuration backup procedure. Preserve all print
versions, approvals, hashes and request/claim state on restore or code rollback.
Do not delete print-version history, bypass its immutability trigger, clear
barriers or regenerate completed artifacts as a recovery shortcut. Real
container-recreation/backup-restore persistence acceptance is still pending.

Root Compose adds a separate **`physical-renderer`** service on internal-only
network **`physical`**, with no published port. Backend/worker join that network
and use `PHYSICAL_RENDERER_URL=http://physical-renderer:8010`. It **does not reuse
the source-capture `browser` service**. The runtime Dockerfile separately bundles
the pinned Chrome base, UV-installed render dependencies, template, fonts and logo;
it runs as UID 1000 with read-only root and temporary `/tmp`, without artifact
mounts. `APP_TOKEN` is the only required application credential for its authenticated
`/html` and `/render` requests; `/health` is local-service health. **Current Compose
uses shared `env_file: .env.local` in source only.** Production has no `.env.local`;
`print.compose.yml` explicitly supplies private envfiles, with only `APP_TOKEN`
and non-secret configuration for the renderer, not all application secrets.
Production uses internal `epinews_physical` for backend/worker/renderer only,
no host port, UID1000/read-only root/tmpfs `/tmp`, and image-baked `HOME=/tmp`.
The latter fixes native Chrome crash-handler startup. Retain all five deployed
overlays: root, fayaalink, article-dictionaries, fourfixes, print. Backend/worker
original environment/mounts/commands/settings remain except renderer URL/network.
Production `single-theme.sh` bypasses the image entrypoint; retain its explicit
print-installer invocation and synchronized persistent active theme.

The **separate renderer runtime image was built and deployed**, in addition to the affected
backend/worker and Ghost integration images and public-reader build, before an
authorized runtime rollout. Future builds of the root backend or old prototype image
does not build this service. Layout/font/runtime changes require that separate
build for newly previewed versions; frozen versions continue to use their saved
HTML. No build/start command here authorizes starting a local or production stack.

### Deployed results and pending acceptance

- Deployed-image checks passed: **98 backend +64 worker/shared executions,
  99 distinct checks**. Final renderer **20/20** passed; the initial19/20 was a
  negative fixture overflowing before its intended fallback diagnostic, corrected
  with a shorter fixture, supplemental native check and full final-suite rerun.
  Offline bridge/DOM/native actual-Ghost installer checks and packaged-template
  `check_weekly_print_template.cjs` passed. Reader50 tests/typecheck/build/dry-run
  passed, with tests/typecheck rerun green after the template fix.
- **35 final apex/origin route checks passed**. Authenticated native Ghost state
  at weekly `6ad3e1feedcb3000015bd899` returned200, version0/composition null/idle.
  Desktop1440×1000/mobile390×844 panel visuals showed no overflow, outside the
  editor with Update disabled; exact-hash JS/CSS returned200. Both origin weekly
  pages have the correct placeholder and one hashed script; normal news has
  neither. Browser placeholders remain hidden/no href; availability/PDF404 no-store
  is expected because there is no approved artifact.
- Live renderer fixture: **two279×432mm pages,10,270,476 bytes**; initial8.6s,
  backend6.90s, worker6.68s, final backend→new renderer7.30s. No production
  prepare/save/approval/export, test post/message/vote or provider generation.
- Coherent held backup preserved all40 prior PostgreSQL public tables (31 business),
  98 MySQL tables, Ghost content/native SQLite/spool; two new print tables empty.
  All183 sent-alert payloads and34 missing-body identities matched. Final10
  services running/eight health-checked healthy/zero restarts is service evidence,
  **not monitoring freshness**. Final monitoring20:48:17Z remained stale/
  collection_failed,313.35s lag; all13 prior samples over146s were stale with
  backlog843–1051. Admission/INSERT lock-timeout evidence predates rollout;
  rollout-hold contribution cannot be isolated. No monitor repair/restart/config/
  index change occurred. See the deployment record for diagnosis and backups.

### Historical source-completion checks

Scoped checks at the earlier source-only checkpoint:

- **99 backend/editorial/worker checks passed**: 42 print composition, real local
  PostgreSQL/API and synthetic-transport tests, 56 existing digest/editorial
  regressions and one worker-thread wiring check. The disposable native PostgreSQL
  cluster used a unique Unix socket and was stopped and removed afterward.
- Runtime renderer **20 local Chrome tests passed**; offline bridge,
  injected-DOM editor and installer checks are green.
- Public reader **50 tests, typecheck and build passed**.
- Root Compose **static configuration validation passed only**. No integration
  container build or running Compose/staging acceptance is claimed.

Reproduce the scoped checks from the repository root:

```sh
uv run --with-requirements backend/requirements.txt python tests/newsletter/check_physical_sql.py test_physical test_digest test_editorial test_monitoring_boundaries.BoundaryTests.test_main_wires_actual_threads_and_supervisor_start_failure_is_non_business
bun tests/newsletter/check_print_bridge.cjs
```

The SQL runner requires native `initdb` and `pg_ctl` and creates only a disposable
cluster under the system temporary directory (`EPINEWS_TEST_TEMP` overrides it).
Renderer dependency pins/native Chrome instructions are in
`tests/newsletter/test_physical_renderer.py`. Reader commands are in
`public-web/README.md`. These checks do not replace the pending runtime acceptance.

`SehaRadar-0tp.9` is **partial**: deployed native HTTP/authenticated desktop/mobile
panel checks and runtime build/rendering passed. Actual prepare/save/preview/
approval/export/replacement end-to-end and populated-artifact recreation/restore
remain pending, as do **100% / Actual size** tabloid inspection and real long-edge
duplex proof. `.11` deployment is complete with the known monitoring degradation;
`.12` manual editorial/physical proof for the existing published issue was not
performed. It requires explicit selections and approval, not historical enrollment.

## Historical baseline — week 41 print revision, 2026-10-22

Two-sided Arabic print prototype from the captured **MMWR week 41, 11–17 October
2026** digital issue. The approved revision was regenerated and checked on
**2026-10-22**, exclusively in `epinews-physical-smoke`. Full mechanical checks,
renderer self-check and final diagnostics passed; front/back/paired PNGs were
opened and visually inspected. [Generated artifacts](../../docs/physical-weekly/README.md)
now show the revised composition. Actual-size physical/duplex approval is pending.

## Content and provenance

`issue.json` and `assets/` are immutable capture evidence: original opening,
highlights, six supporting sections, disclaimer, 21-article inventory, seeded
selection, source HTML and original images. `capture.resources` records URLs,
timestamps, response metadata, byte counts and SHA-256 hashes. Do not recapture
the changing latest issue to reproduce this edition.

The original draw uses seed `physicalv2:2026:MMWR:41`: five image-bearing
candidates (`01`, `02`, `03`, `04`, `10`), ranked by SHA-256 of UTF-8
`seed + LF + exact source_url`, yielding `02`, `04`, `10`, `01`.
The print renderer derives a separate selection without changing that evidence:

| Placement | Article | Subject |
| --- | --- | --- |
| Front lead | `article-02` | Pennsylvania measles containment |
| Back main | `article-01` | England urgent-care winter funding |
| Back support | `article-10` | Weight-loss treatment access in Scotland |
| دراسة على الماشي | Saved study section, source of `article-04` | Rapid metagenomic testing in paediatric intensive care |

The study retains its complete saved summary and a visible **BBC News** credit.
Its source must match an inventory record with saved body text. Missing source,
unknown source, missing source body or empty study text leaves the heading with
an **empty body**, without an invented fallback. Its URL is excluded from print
articles and highlights, ignoring tracking-only URL differences. A removed
highlight is replaced using a saved inventory title and first paragraph, avoiding
already-used sources. Insufficient saved alternatives fail explicitly for a layout
rebalance. The current five highlights need no replacement.

All rendered prose passes through shared
`backend/newsletter/editorial.py` (`load_dictionaries`, `standardize_text`), using
the adjacent `editorial-medical.json` and `editorial-numbers.json`. The renderer
loads that stdlib-only file directly with `importlib`, avoiding package startup
dependencies. Dictionaries are loaded once per render and included in `checks.json`;
the module, dictionaries, renderer, template, captured issue, fonts, logo and placed
images have SHA-256 entries. Raw HTML, URLs and saved evidence are not standardized.
Credits remain plain text and begin with **«المصدر:»** for every article,
highlight and study. Existing inline advice references retain their single
«المصدر:» label. At the user's request, the exact caption
«رسم توضيحي مولّد بالذكاء الاصطناعي» is omitted only from print; other captions,
saved alt text and capture/image provenance remain intact. Article sources are
not image-ownership claims.

### Editing the dictionaries

- `backend/newsletter/editorial-medical.json`: edit the `terms` mapping from an
  abbreviation or existing wording to its preferred Arabic wording. For example,
  `"WHO": "منظمة الصحة العالمية"`. Matching is case-sensitive and whole-term.
- `backend/newsletter/editorial-numbers.json`: edit prose `rules`, examples,
  `quantity_units` and `identifier_labels`. The approved baseline uses `0–9` and
  comma grouping (`25,000`); years and identifiers are not grouped. Recognized
  year ranges are ordered oldest first and isolated left-to-right (`2024-2025`).
  Bare ambiguous numbers remain unchanged; add a quantity unit when needed.
- Regenerate the print artifacts after edits. Future digital weekly LLM requests
  receive both dictionaries; their contents are frozen with selection inputs so
  retries retain the original conventions. Already-created issues are not rewritten.
  Backend images bundle these files, so digital production requires a separate
  authorized rebuild/deployment to receive changes.

## Historical prototype print design contract

Preserve SehaRadar's navy/sweep/pulse palette, canonical logo, Arsenica Arabic
Antiqua Demibold and Thmanyah Sans Bold for Western digits. This is refinement of
the existing print sheet, not a new application component system.

- White portrait **279 × 432 mm**, two pages, **14 mm safe margins**, zero bleed;
  usable area **251 × 404 mm**. Six equal structural columns with **5 mm gaps**.
- The masthead centers large standalone **41 (38 pt)** above **2026 (16 pt)**;
  **«11 إلى 17 أكتوبر»** sits to its side. The separate issue-strip row is removed.
  The back header uses the same date-only range.
- Below the masthead, centered **«ملخص الاسبوع»** precedes the opening paragraph.
  A full-width rule after that paragraph separates the summary from the news.
- Main separating rules share **y = 206 mm** relative to each sheet's top.
  Headlines and knowledge are clearly grouped below those rules.
- Body **13 pt**, opening 15 pt, lead title 29 pt, back main/support 26/19 pt.
  Prose is justified with `text-align-last: start`; no forced final-line expansion.
- Front/back footers show **1 / 2** respectively. Back disclaimer is exactly
  **«هذه النشرة لا تحل محل توصيات الجهات الصحية المختصة.»**
- Supporting labels: **«رصد الاسبوع»**, **«معرفة»**, **«رقم يهمك»**,
  **«دراسة على الماشي»**. Other saved supporting text remains complete.

| Area | Rows / gaps | Arrangement |
| --- | --- | --- |
| Front | `44, 9, 19, 108, 201, 8 mm`; `3 mm` gaps | Masthead with stacked week/year, summary heading, opening/rule, lead, highlights, footer |
| Lead | `auto 1fr`; `4 mm` gap | Full-width title, image/copy each span 3 columns |
| Highlights | `10 mm 1.06fr 1fr`; `3 mm` gaps | Heading, five briefs plus surveillance each span 2 |
| Back | `18, 162, 198, 8 mm`; `6 mm` gaps | Header, equal-width main/support articles, knowledge, footer |
| Back main | Spans 3 columns | 40%-width floated image; natural prose wraps around it |
| Back support | Spans 3 columns | Half-width floated saved article-10 image, excluding 5 mm gutter; complete body |
| Knowledge | `10 mm auto 1fr`; `5 mm` gaps | Heading; three two-column sections; seasonal/history span 3 |

Images retain original **1672 × 941 PNG** upload bytes and saved alt text;
only the exact requested caption is omitted: `width: 100%; height: auto; object-fit: contain`, no
crop, stretch, upsampling, cards or rounded edges. Measured placement:
lead **123.00 × 69.22 mm / 345.3 dpi**, back main **49.20 × 27.69 mm / 863.2 dpi**,
back support **59.00 × 33.20 mm / 719.8 dpi**. The unchanged 99 mm logo is
**188.3 dpi**. Font aliases map to the canonical
assets; checks inspect actual shaping fonts and embedded PDF vector glyphs.
Screen-only preview zoom and optional review guides do not affect paper geometry.

## Reproduce the historical prototype — isolated Docker job

Use **only `epinews-physical-smoke`**, with
`tests/newsletter/compose.physical-weekly.yml` and image
`epinews-physical-smoke-print:local`. The print Dockerfile reads the existing
`epinews-smoke-browser:local` base image without rebuilding or retagging it.
All new containers and output images belong to the separate physical project.

The renderer needs read-only repository inputs at `/repo`, writable output at
`/output` bound to `docs/physical-weekly`, Chrome at
`/opt/google/chrome/chrome`, Python with Playwright/Pillow/PyMuPDF, and no network
or application services. The coordinator built the dedicated image; run only
the disposable `print-weekly` service, without dependencies:

```sh
docker compose -p epinews-physical-smoke -f tests/newsletter/compose.physical-weekly.yml build print-weekly editorial-check
docker compose -p epinews-physical-smoke -f tests/newsletter/compose.physical-weekly.yml run --rm --no-deps print-weekly --diagnose
docker compose -p epinews-physical-smoke -f tests/newsletter/compose.physical-weekly.yml run --rm --no-deps print-weekly
docker compose -p epinews-physical-smoke -f tests/newsletter/compose.physical-weekly.yml run --rm --no-deps print-weekly --self-check
```

Focused digital-generation checks use a separate, portless, tmpfs PostgreSQL:

```sh
docker compose -p epinews-physical-smoke -f tests/newsletter/compose.physical-weekly.yml up -d --wait database
docker compose -p epinews-physical-smoke -f tests/newsletter/compose.physical-weekly.yml run --rm --no-deps editorial-check
docker compose -p epinews-physical-smoke -f tests/newsletter/compose.physical-weekly.yml stop database
```

Diagnosis writes `diagnostic.json`, `diagnostic-summary.json`, `diagnostic.pdf`
and front/back diagnostic screenshots even when fitting fails. The normal job
writes embedded `prototype.html`, two-page `prototype.pdf`, PDF-derived 120 dpi
`front.png` / `back.png`, `pair.png` and `checks.json`. PDF metadata can vary.

Checks retain full selected copy, geometry, safe-area, overlap, image proportions/
decoding/DPI, custom/embedded fonts, selectable text and no annotations/links.
New positive and mutation checks cover banner centering, single date/year contract,
aligned rules, justified prose/natural last lines, pagination, labels/disclaimer,
study credit/provenance/deduplication, saved highlight replacement and all four
empty-study cases. No clipping, shrinking, silent paragraph removal or extra page
is an acceptable fit solution.

## Verification evidence — 2026-10-22

- **56 editorial/digest tests passed**, including real isolated PostgreSQL checks
  of frozen dictionaries, retry behavior and existing weekly publication logic.

- Full render: **18 recorded positive checks, 45 negative mutations and 5 study
  scenarios passed**. The four ineligible-study scenarios also reject invented
  fallback text. Shared module/dictionary hashes are in `checks.json`.
  Two caption checks additionally confirm other captions survive (and their
  removal fails), with saved alt text and capture unchanged. Reintroducing the
  omitted visible label or changing saved alt text fails validation.
- `--self-check` passed actual composition content, study cases, escaped bidi
  text, missing-content/image/font mutations and independent geometry checks,
  including wrong paper dimensions, overlap, alignment and clipping.
- Final `--diagnose`: **zero validation errors**, zero bottom/side overflow;
  main rules **205.982 / 205.995 mm**, an approximately **0.012 mm** difference.
  Front lead has **6.18 mm** remaining bottom space, tightest brief **0.56 mm**; back main
  **0.72 mm**. Copy/dictionary changes require regeneration, not automatic fitting.
  Some glyph ranges extend 0.26 mm above their line box, within the unchanged
  one-CSS-pixel tolerance; no overlapping ink or safe-area violation was found.
- Chrome **153.0.8010.36**, two-page PDF **10,269,284 bytes**, exact paper/margins,
  embedded vector fonts, no PDF links/annotations/widgets, and 1440/390 px
  screen-preview checks passed.
- Opened `front.png`, `back.png`, `pair.png` directly: large 41 above 2026 centered
  inside the navy masthead, centered «ملخص الاسبوع» and rule after the opening,
  exact «رصد الاسبوع», every reference labelled «المصدر:», aligned rules, readable justified text
  with natural final lines, uncropped images without the requested caption, study credit and
  page numbers visible. Back knowledge retains white space below its content;
  panels are content-sized rather than stretched to fill it.
- The added summary fits by using 3 mm front row gaps and a 108 mm lead; highlights
  receive 201 mm. Back stories retain equal widths and wrapped images. Large
  digit/summary line heights were measured against actual glyph ranges.
  No body-size reduction, paragraph deletion or validation relaxation was used.
- New mutations reject small/unstacked/off-center week/year, added year wording,
  missing summary rule, wrong summary alignment/wording, unlabelled article/
  highlight/study credits, duplicate advice source labels, reintroduced image labels
  and changed alt text. The opening's bottom separator remains after the paragraph.
- The coordinator separately reported **56 backend editorial/digest tests passed**;
  this print-owner run did not start or run other services.

## Historical prototype approval status

The user approved these content/layout changes. Mechanical verification and
single-context screenshot review are complete; this is not a new independent
reviewer verdict. Physical **100% / Actual size**, 279 × 432 mm,
**long-edge duplex** readability/orientation approval remains pending.
That prototype task included no commit, deployment or Ghost integration. Current
source integration and its separate pending acceptance are described above.
