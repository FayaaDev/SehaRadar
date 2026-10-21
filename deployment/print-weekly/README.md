# Physical Weekly — week 41 redesign (physicalv2)

Two-sided Arabic print prototype from the captured **MMWR week 41, 11–17 October
2026** digital issue. Implements [`physicalv2.md`](../../physicalv2.md); independent
review is SHIP at prototype-presentation scope. Editorial and physical-print
approvals remain pending.
Review the [PDF and paired previews](../../docs/physical-weekly/README.md) together.
This replaces the Ministry-reference five-slot sample.

## Content and provenance

`issue.json` separates the opening, five highlights, six supporting sections,
disclaimer, 21-article inventory, seeded selection, selected article records and
capture evidence. `capture.resources` records public URLs, retrieval timestamps,
saved HTML/original image paths, response metadata, byte counts and SHA-256 hashes.
The weekly issue has no embedded article images: exact-title listing matches and
source-citation-matched individual pages establish the existing image identities.

The reproducible draw uses seed `physicalv2:2026:MMWR:41`: filter to the **five
image-bearing candidates** (`01`, `02`, `03`, `04`, `10`), rank ascending by
lowercase hex SHA-256 of UTF-8 `seed + LF + exact source_url`, then take four:
`article-02`, `article-04`, `article-10`, `article-01`. The initial unfiltered draw
had no images; image eligibility was declared before the final draw, without
changing the seed or filtering by subject/length.

Content-fit review produced **three final articles**, recorded separately from
the four-article source selection:

| Placement | Article | Subject |
| --- | --- | --- |
| Front lead | `article-02` | CDC support for Pennsylvania measles containment |
| Back main | `article-01` | England urgent-care winter funding |
| Back support | `article-04` | Rapid metagenomic testing in paediatric intensive care |

`article-10` is excluded from this arrangement for fit; its source copy remains
intact in JSON. The actual opening, **all five full highlights**, the three placed
articles' titles/two body paragraphs, all six supporting sections and disclaimer
are preserved without condensation or editorial correction. Supporting sections:
«رصد الأوبئة» on the front; «رقم الأسبوع»، «دراسة الأسبوع مبسّطة»، «معلومة طبية»،
«نصيحة موسمية» and «في مثل هذا الأسبوع» on the back.

Credits are plain text, not links or image-ownership claims. Exact original
source-title/date evidence stays in JSON, while print credits show the source
name only. Both date headers render **«من 11 إلى 17 أكتوبر 2026»**, replacing
the directionally ambiguous day-range dash without changing the saved source.

## Delivered print design

White portrait **279 × 432 mm**, exactly two pages, **14 mm safe margins**, zero
bleed; usable area **251 × 404 mm**. RTL six-column structural grid: equal
columns `(251 − 25) / 6 = 37.667 mm`, **5 mm column gaps**. Stories span columns;
these are not six narrow body-text columns. Current template allocations:

| Area | Rows / gaps | Column arrangement |
| --- | --- | --- |
| Front sheet | `36, 10, 19, 120, 199 mm`; `5 mm` row gaps | Full-width masthead, issue strip, opening, lead, highlights |
| Lead | `auto 1fr`; `4 mm` row gap | Full-width title; image columns `1 / span 4`, copy `5 / span 2` |
| Highlights | `10 mm 1fr 1fr`; `4 mm` row gaps | Full-width heading; five highlights + surveillance each span 2 |
| Back sheet | `18, 218, 142, 8 mm`; `6 mm` row gaps | Header; main spans 4, support spans 2; knowledge; disclaimer footer |
| Back main copy | Two text columns; `5 mm` gap | Within the four-column main article |
| Knowledge | `1fr 1fr`; `5 mm` row gap | First three sections span 2 each; seasonal/history span 3 each |

Navy `#03121c` masthead/text, sweep `#0d5075` headings/rules, radar `#45d2e7`
accents and restrained pulse `#a6e7f7` emphasis use existing SehaRadar identity.
«رقم الأسبوع»، «نصيحة موسمية» و«في مثل هذا الأسبوع» share the pulse-blue
background; images remain unframed editorial material rather than cards.
Body **13 pt**, opening 15 pt, lead title 29 pt, back main/support titles
26/19 pt; captions/source lines 9 pt (highlight credits 8.5 pt).

Images are native, sharp-edged rectangles aligned directly to the editorial grid:
`width: 100%; height: auto; object-fit: contain`. **No cropping, stretching,
rounded image boxes, shadows or article cards.** All three use original
**1672 × 941 PNG** upload bytes, without upsampling, and retain the existing
«رسم توضيحي مولّد بالذكاء الاصطناعي» caption. Placed lead/main images are about
165.67 × 93.24 mm (**256.4 dpi**); support is 80.34 × 45.21 mm (**528.6 dpi**).
The existing 99 mm-wide logo measures **188.3 dpi**. These measurements are not
physical-print approval.

Print-only aliases `Print Text` → Arsenica Arabic Antiqua Demibold and
`Print Digits` → Thmanyah Sans Bold (Western digits only) load the existing files.
Custom-font use and embedded vector glyphs are checked; Chrome embeds Thmanyah
as Type 3 vector CharProcs. Alias-related degraded-font detector results and
review-guide tint findings are advisory: inspect actual font identity/embedding
and the untinted print output. Screen-only safe/grid guides and preview zoom do
not enter the PDF. No global `DESIGN.md` change is required or made.

## Reproduce — standalone Docker job

From repository root, with `epinews-smoke-browser:local` available and the
`docs/physical-weekly` output directory present:

```sh
docker compose -p epinews-smoke -f tests/newsletter/compose.print-weekly.yml config --quiet
docker compose -p epinews-smoke -f tests/newsletter/compose.print-weekly.yml build print-weekly
docker compose -p epinews-smoke -f tests/newsletter/compose.print-weekly.yml run --rm --no-deps print-weekly
```

The dedicated Compose file runs only a disposable, network-disabled job with
read-only inputs and the artifact output bind: no credentials, retained data
mounts or service dependencies. It uses Chrome from the existing smoke image;
all checks are isolated, without retained-stack mutations. Keep the normal Mac
stack stopped and smoke worker held. Do not use `down` or `--remove-orphans` with
this reduced Compose file. The Dockerfile pins UV and Python dependencies;
`checks.json` records Chrome and input hashes. PDF metadata may vary between runs.

`capture_issue.py` defaults to offline verification of saved evidence; `--capture`
requires an empty output directory and anonymous public GETs. Reproduction of
this edition uses saved inputs, not a fresh capture of the changing latest route.

Outputs: standalone embedded `prototype.html`, two-page `prototype.pdf`, PDF-derived
120 dpi `front.png` / `back.png`, side-by-side `pair.png`, and `checks.json`.
Validation covers complete copy/credits, date provenance, grid edges, slot/text
fit, overlap, image decoding/proportions/resolution, custom/embedded fonts, exact
paper/safe areas, selectable PDF text and no links/annotations/widgets. The
**15 negative checks** cover overfull opening/headline/article; module overlap,
grid misalignment, clipping; missing section/highlight paragraph/article paragraph/
surveillance; leaf-copy overlap; missing image; broken Arsenica/Thmanyah; and a
synthetic low-resolution warning. No clipping, automatic shrinking or extra page
is accepted as a fit solution.

Correction regeneration and the fresh full isolated Docker check passed.
The updated `checks.json` records PDF size **10,671,213 bytes**. The corrective
reviewer reopened all three previews and inspected the script and evidence;
this documentation/verdict pass did not rerun tests.

## Approval gates

Independent review initially returned **FIX**; the corrective verdict is
**SHIP at prototype-presentation scope**. Attribution, date-range and cyan-panel
spacing findings are resolved; see [review evidence](../../docs/physical-weekly/REVIEW.md).
Explicit user editorial approval of selection, arrangement and copy is
also pending. Print on the intended printer at **100% / Actual size**, exact
279 × 432 mm portrait, **long-edge duplex**, no fit-to-page or browser headers/
footers; verify readability and upright front/back orientation. Actual-printer
approval remains pending. **Ghost publishing integration is gated on approval.**
