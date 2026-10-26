# Physical Weekly — approved implementation plan

## 1. Purpose and scope

Produce a curated, print-ready edition of each weekly newsletter for physical printing and distribution. The existing online newsletter is internally called **Digital Weekly**; its printable edition is internally called **Physical Weekly**. Neither track name appears publicly.

The physical edition uses the same رادار صحة identity and follows the digital issue's opening section, but includes only manually selected articles, condensed into image-prominent headlines and brief descriptions.

This document records the approved design and implementation plan for epic `SehaRadar-0tp`. On **2026-10-24**, the user selected **Classic Newspaper** via `docs/physical-weekly/layouts/classic-newspaper-front.png`; after the matching back was announced, the user said **“Proceed”**. The selection covers the paired front/back design and its two-page `classic-newspaper.pdf` as the standard for all future new physical issues.

**Current authorization/status:** the user subsequently requested **“Commit, push, deploy”**. Source `23d89d7` and correction `338a0fb` are committed/pushed and the integration is deployed to Fayaalink and the existing Cloudflare reader. Staging was explicitly skipped. Actual-size physical/duplex proof, populated editorial/export lifecycle and artifact recreation/restore acceptance remain pending; no existing weekly was prepared or exported during rollout. See `deployment/FAYAALINK.md` for verified checks, backups and active monitoring degradation. This supersedes the earlier planning/source-only restriction.

## 2. Fixed output contract

| Property | Requirement |
| --- | --- |
| Paper | Tabloid, 279 × 432 mm, portrait |
| Physical extent | One sheet, printed double-sided |
| PDF extent | Exactly two pages: front and back |
| Pagination | Front numbered 1, back numbered 2; no extra pages or article continuations |
| Language | Arabic, right-to-left, with correct mixed Arabic/English rendering |
| Content | Digital opening section followed by a manually selected subset of articles |
| Article treatment | Prominent image, headline and brief description; no full-length articles |
| Identity | Existing رادار صحة logo, fonts and theme adapted for print |
| Digital features | No hyperlinks, QR codes, buttons, navigation, playback controls or interactive elements |

The PDF must contain embedded fonts and sharp text, with images suitable for their placed dimensions. It must not contain clickable link annotations. Source attribution needed for editorial integrity may remain as plain text; do not add URL lists or other digital navigation aids.

The website download control is outside the printable composition.

## 3. Editorial content rules

### Opening section

- Prefill the issue title, date/week and existing editorial opening from the digital issue, including introduction/highlights where present.
- Reserve its layout space before arranging selected articles.
- If the opening cannot fit its allocation, offer a condensed version for explicit editorial approval. Never silently truncate it.

### Articles and images

The editor manually chooses which issue articles to include, their order, front/back placement and lead treatment. A newly included article defaults to its first available existing image; the editor may choose no image. Saved image choices and deliberate omissions are preserved. Inclusion is never automatic merely because an article belongs to the digital issue.

Prepare candidate headlines and briefs from saved digital content using the existing generation capability where configured. Treat these as editable suggestions requiring editorial approval. Do not introduce facts, remove essential qualifications or modify the original digital articles. Missing generation configuration must still permit manual copy entry.

The editor approves the final print headline and description for each selected article. Each article must fit wholly within its assigned block. Content that does not fit requires editorial shortening, a different approved arrangement or removal of an article—not an additional page or automatic font shrinking.

Use selected existing images only. Do not generate substitutes for video, audio or interactive cards; images are sufficient. Do not add links, QR codes, poster-link cards or playback symbols as equivalents.

## 4. Print design

Approved reference: [Classic front](docs/physical-weekly/layouts/classic-newspaper-front.png), [matching back](docs/physical-weekly/layouts/classic-newspaper-back.png) and [two-page PDF](docs/physical-weekly/layouts/classic-newspaper.pdf). The fixed composition is recorded in [the Classic design contract](docs/physical-weekly/layouts/DESIGN.md).

The earlier `docs/MoHweek.jpeg` reference informed exploration. Classic Newspaper now governs the strong masthead, prominent lead story, ruled news columns and reverse-side knowledge desk, retaining رادار صحة branding. Other layouts and the earlier baseline remain comparison/check evidence.

### Front

- Branded masthead with the issue date/week.
- Opening section following the digital issue.
- Prominent lead article and supporting article blocks.
- Footer page number **1**.

### Back

- Additional selected article blocks in a deliberate editorial arrangement.
- Three-column knowledge desk and restrained branding/footer with page number **2**, without digital navigation.

### Layout rules

- White paper, dark text and restrained existing brand-color accents; avoid full-page dark website backgrounds.
- Reuse the current Arsenica Arabic and Thmanyah digit fonts, subject to actual-size readability checks.
- Fixed 14 mm safe margins on 279 × 432 mm pages; 251 × 404 mm content area, no full bleed.
- Use the fixed Classic editorial slots: six-column base grid with 5 mm gutters; front rows **44 / 9 / 19 / 96 / 213 / 8 mm** with 3 mm gaps; back rows **18 / 162 / 198 / 8 mm** with 6 mm gaps. Detailed lead/news/knowledge geometry is in the Classic design contract.
- Keep headlines, descriptions and their images together within each slot.
- Preserve meaningful image content and proportions; flag unsuitable resolution or cropping.
- Never conceal overflow, clip copy or reduce all text to force a fit.
- Review the front and back together at actual tabloid print size, including duplex orientation.

**Design gate status:** Classic front/back selection is approved and source integration is authorized. Every future new physical issue defaults to Classic. Page numbers 1/2 supersede the original no-page-numbers requirement and retain the later baseline's numbered pages. Physical actual-size/duplex proof remains pending; source implementation does not establish that acceptance.

## 5. Editorial UI: Ghost weekly-editor panel

Ghost Admin remains the sole editorial dashboard. Add a dedicated print-edition panel within the managed weekly issue's editor, using the project's existing version-pinned overlay pattern.

The panel provides:

1. **Issue articles:** image thumbnail, headline and inclusion checkbox for each article belonging to the digital issue.
2. **Arrangement:** use Classic by default; choose front/back slots, order and lead article within its fixed geometry.
3. **Print copy:** edit the opening, selected headlines and brief descriptions independently of digital content.
4. **Images:** review the default existing image for each article block, select another, or choose no image.
   The three reports, five briefs and study each support one existing image.
   Brief/study photos are linked to a saved issue article without replacing the
   edited print text. Section heights follow their content so short copy does
   not leave fixed empty article boxes; the edition still occupies two sides.
5. **Preview:** inspect the two actual tabloid sides, with text-overflow, selected-image loading and image-resolution feedback.
6. **Save and approve:** persist composition, explicitly approve the current print version and request final export.
7. **Export status:** show preparing, ready and failure/retry states, plus an explicit replacement-export action.

Persist panel state through the authenticated backend bridge, separate from the weekly post's editable document. Reopening the editor must restore selections, copy and placement. A separate Ghost composition post is not required.

### Ghost extension approach

- Reuse the overlay mechanism already used by the project's Ghost voting controls.
- Reuse native Ghost-session verification and post-edit permission checks for the panel's backend operations.
- Use existing server-side Ghost integration access where needed for content reads; never expose integration credentials to the browser.
- Ghost Integrations provide API access, not editor-panel registration. This panel is a custom, version-dependent extension and must be checked against the pinned Ghost version and future upgrades.
- Keep keyboard operation, visible focus and loading/empty/error states usable.

## 6. Publication freeze for both editions

### Digital Weekly

- Continue automatic preparation and article-section refresh while the weekly issue is a draft.
- Once published, stop all automatic editorial-content refreshes for that issue.
- Late article approvals must not update an already-published issue.
- Editors may still change the digital issue manually through Ghost.
- Preserve the existing draft, scheduled and uncertain-write reconciliation behavior; scheduled content must not be treated as publicly published.
- Persist the publication freeze so subsequent unpublishing or a status transition does not silently re-enable automatic rewriting of a previously published issue.

The implementation must cover all callers of weekly refresh, not only the routine worker path. Read-only state reconciliation remains permitted; it must not become a content update.

### Physical Weekly

- Freeze the approved composition associated with the completed export.
- Do not automatically regenerate or replace a PDF after a digital edit, article update or template change.
- Apply the Classic default prospectively to new issues. Preserve frozen prior compositions and artifacts with their approved template inputs; a new template/default must not migrate or regenerate them.
- Physical corrections are made manually in the Ghost print panel and require an explicit approval and replacement export.
- Existing exports remain intact if a replacement fails. A successful explicit replacement becomes the downloadable artifact atomically.

There is no automatic post-publication revision policy for either edition.

## 7. Preparation, export and download lifecycle

1. Prepare the digital weekly draft using the existing flow.
2. Open its print panel and select articles, images and arrangement.
3. Review and approve the opening, headlines and descriptions.
4. Inspect the complete front/back preview and resolve fit or image problems.
5. Publish the digital weekly through Ghost.
6. Export when both the approved print composition and confirmed digital publication are present. If approval is already saved, publication can trigger this first export; otherwise explicit approval completes the conditions later.
7. Add the completed PDF download at the end of the individual digital issue and its latest-weekly view.

Public download label: **تحميل النسخة المطبوعة**. Do not display the internal track names.

If print preparation is incomplete at digital publication, keep the digital issue available and add the download when the print edition is ready. PDF errors must not block or rewrite digital publication.

Draft/scheduled issues must not expose a public PDF. Stop public download access when the associated digital issue is unpublished or deleted, preserving the saved artifact and editorial state. A previously approved PDF may be served again after manual republication without regeneration.

## 8. Technical work

### Existing integration points

- `backend/newsletter/digest.py`: draft preparation, current Ghost issue reads, weekly refresh and post-publication freeze.
- `backend/newsletter/worker.py`: independent export processing and reconciliation, without another newsletter-generation pipeline.
- `backend/newsletter/db.py`: additive durable composition, approval, export state and artifact metadata.
- `backend/newsletter/app.py`: internal panel operations and public issue-bound PDF download.
- `deployment/feedback-bridge-v1.cjs` and existing editor overlay assets: patterns for native session authorization and Ghost editor integration.
- Existing Chromium/Playwright infrastructure: evaluate reuse for isolated HTML-to-PDF rendering.
- Persistent public theme/startup overlays: bottom-of-issue download control, outside editor-owned content.

Trace these paths and their callers before implementation. Keep the print workflow separate from article publication and weekly delivery markers.

### Composition and artifact state

Persist issue identity, selected source content, approved print copy, image references, arrangement/slots, composition version, approval, export request/status and final artifact identity. Capture approved rendering inputs so later source changes cannot silently alter an export in progress.

Use additive schema changes compatible with existing volumes and concurrent backend/worker startup. Choose the simplest durable artifact storage after measuring representative PDF sizes; preserve it through container recreation and include it in documented backups.

### Renderer

- Render dedicated print HTML/CSS rather than printing the public web page.
- Produce exactly two 279 × 432 mm pages with deterministic front/back boundaries.
- Wait for embedded fonts and image decoding before export.
- Supply required assets without weakening existing browser network restrictions; validate the same approach in isolated smoke.
- Bound rendering concurrency so print work does not starve source capture.
- Validate page count, dimensions, asset completion, overflow and absence of PDF link annotations before marking an artifact ready.
- Export only the approved composition version; concurrent edits must not publish an unapproved or mixed-version result.
- Retry transient failures against the same approved inputs; never replace a completed PDF without an explicit replacement request.

## 9. Existing published weekly issue

The user reports one currently published weekly issue. After implementation, verify that inventory and create its physical edition explicitly:

1. Read its current published Ghost content without rewriting it.
2. Prefill the opening and prepare candidate article briefs.
3. Have the editor choose articles, images and front/back placement in the panel.
4. Approve and export the two-page PDF.
5. Inspect both sides at actual print size and attach the download to that existing issue.

This is an explicitly requested initial edition, not an automatic historical backfill. Production execution remains part of a separately authorized rollout.

## 10. Delivery phases and verification

| Phase | Deliverable | Acceptance |
| --- | --- | --- |
| 1. Design | Classic front/back selected on 2026-10-24; fixed slots approved for source integration | Selection complete; actual-size readability, opening fit and physical duplex proof remain pending |
| 2. Publication freeze | Published issues excluded from automatic content refresh | Draft refresh still works; late approvals, repeated worker passes and all refresh callers preserve published content; manual Ghost edits still work |
| 3. Ghost panel | Selection, placement, copy editing, approval and preview | Native authorization, keyboard use, saved-state restoration and important error states verified |
| 4. PDF export | Durable two-page tabloid artifact | Exact dimensions, embedded Arabic fonts, no clipping or extra pages, no links/digital features, correct approved content |
| 5. Download | Bottom-of-issue download section | Only completed approved PDFs exposed; draft/scheduled/unpublished/deleted access handled correctly |
| 6. End-to-end and persistence | Automated regression and real Ghost/browser checks | Publication/approval in either order, render failure/retry, concurrent edits, explicit replacement and service recreation pass |
| 7. Initial edition and rollout | Physical edition of the existing published weekly | Manual selection approved; final PDF and real double-sided print inspected; live download verified after deployment authorization |

Staging is explicitly skipped this session. When eventual physical-weekly staging is authorized, use only the dedicated `epinews-physical-smoke` Docker project with `tests/newsletter/compose.physical-weekly.yml`. Keep its worker held except when a scoped test requires processing; do not operate the existing feature-work `epinews-smoke` or normal Mac `epinews` stacks. This replaces the earlier physical-weekly `epinews-smoke` instruction without changing historical check evidence.

Test short and overfull compositions, long Arabic headlines, mixed-language copy, missing/low-resolution images, font/image loading failures, failed replacements and post-publication manual edits. Inspect panel/download UI at desktop/mobile widths and the PDF at actual print size. Verify composition and artifact persistence after the relevant database/application service recreation.

Update operating and backup documentation during implementation. Real Ghost integration and composition/artifact persistence through service recreation remain separate pending acceptance. This approval/spec update reports no completed backend functionality or new test results. No commit, push or production deployment is authorized.
