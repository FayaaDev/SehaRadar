# Physical Weekly — week 41 print revision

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

## Print design contract — Read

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

## Reproduce — isolated Docker job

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

## Approval status

The user approved these content/layout changes. Mechanical verification and
single-context screenshot review are complete; this is not a new independent
reviewer verdict. Physical **100% / Actual size**, 279 × 432 mm,
**long-edge duplex** readability/orientation approval remains pending.
No commit, deployment or Ghost integration is part of this task.
