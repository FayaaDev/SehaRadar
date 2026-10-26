# Physical weekly — approved Classic design contract

**Approved 2026-10-24 for epic `SehaRadar-0tp`: Classic Newspaper.** The user chose
[the Classic front](classic-newspaper-front.png) and said **“Proceed”** after the
matching back was announced. The reference is the paired
[front](classic-newspaper-front.png), [back](classic-newspaper-back.png) and
[two-page PDF](classic-newspaper.pdf). Classic is the default for every future new
physical issue; preserve frozen prior compositions/template inputs/PDFs without
automatic regeneration when the template changes.

**Mode: Read.** Readers read a complete two-sided printed edition at a desk, under
ordinary room light. White paper, the incumbent navy/cyan palette, embedded
Arsenica Arabic Antiqua Demibold, Thmanyah Western digits and exact logo are fixed.
This contract governs the physical edition's source Ghost/backend integration,
now authorized. Staging is explicitly skipped this session. Actual-size physical/
duplex proof and real Ghost/service-recreation acceptance remain pending separately;
no completed integration or new test results are claimed. No production deployment,
commit or push is authorized.

## Fixed Classic geometry

**Runtime revision approved 2026-10-25 (`SehaRadar-7386`), source-only:** the user
requested fewer empty areas and images on briefs/study. New v2 compositions use
content-sized lead, brief, paired-report and knowledge rows, with three report
photos, up to five brief photos and one study photo. Back-report photos use the
full lane; photos preserve intrinsic proportions and can be omitted individually.
The paper, margins, six-column basis, palette, fonts and minimum body size remain.
The exact current week-42 copy and nine existing photos passed actual two-page
rendering and visual review. This does not authorize automatic rewriting of
frozen v1 editions or establish deployment/physical duplex acceptance.

The table below retains the original fixed v1 reference geometry. It is also the
contract for previously frozen v1 HTML, not the new v2 section-height policy.

| Element | Approved geometry |
| --- | --- |
| Paper | Two portrait 279 × 432 mm sides; 14 mm safe margins; 251 × 404 mm content area; no bleed |
| Base grid | Six equal columns, 5 mm gutters |
| Front rows | Masthead 44 mm, summary heading 9 mm, opening 19 mm, lead 96 mm, news 213 mm, footer 8 mm; 3 mm row gaps |
| Front lead | Full-width 28 pt headline; image spans two base columns, copy spans four with two text columns, 5 mm text gap and 0.2 mm rule |
| Front news | Three equal lanes, each spanning two columns; 6 mm gutters; heading row 10 mm then two rows at 1.06:1; 0.2 mm inline rules and 3 mm inset; brief headings 15.5 pt |
| Back rows | Header 18 mm, paired reports 162 mm, knowledge 198 mm, footer 8 mm; 6 mm row gaps |
| Back reports | Each spans three base columns; main heading 24 pt; 0.2 mm main-report rule with 4 mm inset; existing uncropped floated images |
| Knowledge | Three equal columns with 5 mm gutters; rows 10 mm / auto / remaining space with 5 mm gaps; seasonal block spans two columns with two text columns and 6 mm gap; history occupies the third |
| Pagination | Footer **1** on front, **2** on back; no extra pages or article continuations |

Page numbers supersede the original spec's no-page-numbers requirement and retain
the later baseline's numbering. The earlier baseline's aligned 206 mm separators
are historical check evidence, not Classic geometry. Keep the selected HTML's
masthead, fine rules and white knowledge blocks; do not borrow arrangements from
the retained alternatives or shrink text to force a fit.

## Retained comparison directions

- **Classic Newspaper:** broad lead, newspaper columns and fine vertical rules;
  a calm, familiar front page with a three-column knowledge desk on the reverse.
- **Editorial Magazine:** a tall lead feature beside a two-column news digest;
  larger photographs and asymmetric knowledge blocks on the reverse.
- **Compact Bulletin:** full-width briefing rows with separate headline/text lanes;
  stacked horizontal reports and a concise reference grid on the reverse.

All choices retain two 279 × 432 mm sides with 14 mm internal safe margins.
The centered 41/2026, summary heading → opening → separator, article selection,
every source credit, complete text, study only in knowledge, and uncropped image
bytes are inherited verbatim from `../prototype.html`. No new factual copy,
visible AI captions, synthetic imagery, gradients or decorative cards.
Body copy stays at least 13 pt; small source credits retain their incumbent sizes.

The offline chooser presents equal-salience front/back previews, concrete style
descriptions and ordinary links to open each HTML. Native keyboard links have
visible focus. Small-screen previews scale the paper, never reflow the print grid.
The chooser remains comparison evidence, not an unresolved selection. No global design change.

Finish: compare source content/assets, render both sides, inspect fit and images,
check desktop/mobile chooser, and record local evidence and remaining physical
print limitations in README. Docker/staging checks are explicitly waived this session;
eventual authorized staging uses only `epinews-physical-smoke` with
`tests/newsletter/compose.physical-weekly.yml`, separate from feature-work
`epinews-smoke` and normal local `epinews`.
