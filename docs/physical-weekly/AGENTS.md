# Physical weekly — current status and working instructions

## Status

**Illustrated Classic v2 — source-only, 2026-10-25 (`SehaRadar-7386`):** the user
approved removing large empty allocations and adding optional images to all five
briefs and the study, alongside the three reports. Content-sized sections and
larger proportional back-report photos replace the fixed v1 heights for new
compositions. Exact current week-42 copy with nine existing editorial photos
passed two-page rendering/visual review; no copy was removed. V1 frozen editions
remain compatible and unchanged. Staging waived; no deployment implied. See
`deployment/print-weekly/README.md` for focused checks and rollout compatibility.

**Classic Newspaper is the approved standard for all future new physical issues.**
On **2026-10-24**, the user explicitly selected
`layouts/classic-newspaper-front.png`; after the matching back was announced,
the user said **“Proceed”**. Use that front with `layouts/classic-newspaper-back.png`
and the two-page `layouts/classic-newspaper.pdf` as the paired reference.
The user subsequently authorized commit, push and deployment of epic `SehaRadar-0tp`;
source `23d89d7` and correction `338a0fb` are deployed. Staging was explicitly
**skipped**; physical actual-size/duplex proof, populated editorial/export lifecycle
and artifact recreation/restore acceptance remain pending separately.
This supersedes the earlier no-selection/exploration-only scope. Earlier “SHIP”
wording remains limited to its reviewed artifact; it is not new test evidence.

The saved sample is **MMWR week 41, 11–17 October 2026**. The parent directory holds
the current baseline HTML/PDF, front/back/paired PNGs and check evidence. `layouts/`
holds the selected Classic Newspaper and four retained full-layout alternatives—Editorial Magazine,
Compact Bulletin, The Editorial and The Weekly Atlas—and an earlier knowledge-only
experiment. Start with `layouts/README.md`; its chooser covers only the first three.
Do not assume similarly named files or other sibling experiments are approved.

## Editorial and visual direction

- Preserve SehaRadar's navy/cyan identity, logo, Arsenica Arabic text and Thmanyah
  Western digits. Standard paper is 279 × 432 mm, two sides, 14 mm safe margins.
- Use the fixed Classic geometry in `layouts/DESIGN.md`: 251 × 404 mm content,
  six-column base/5 mm gutters; front rows 44/9/19/96/213/8 mm with 3 mm gaps;
  back rows 18/162/198/8 mm with 6 mm gaps. Front is page **1**, back page **2**.
  Numbering supersedes the original spec's no-page-numbers rule.
- Baseline banner: large centered week number with year below, date at the side.
  Below it: centered **ملخص الاسبوع**, opening brief, then a separator before news.
- Current labels: **رصد الاسبوع**, **معرفة**, **رقم يهمك**, **دراسة على الماشي**.
  References use **المصدر:**; pages are numbered. Baseline prose is justified with
  natural final lines. The earlier baseline's aligned separators are historical;
  the selected Classic composition controls current geometry.
- Disclaimer: **هذه النشرة لا تحل محل توصيات الجهات الصحية المختصة.**
- The study has a source and must not repeat in other print articles/highlights;
  leave its body empty when no eligible study exists. Current baseline places
  articles 02 / 01 / 10 and reserves study 04 for the knowledge section.
- Omit the exact visible caption **رسم توضيحي مولّد بالذكاء الاصطناعي** in print,
  preserving other captions, saved alt text and capture/image provenance.
- Shared editable dictionaries live in `backend/newsletter/editorial-medical.json`
  and `editorial-numbers.json`. They feed print formatting and future digital
  weekly LLM generation. Use Western digits, quantity grouping and oldest-first
  year ranges; do not group years or identifiers. Digital generation freezes its
  dictionary inputs. Source changes do not establish production deployment.

## Sources and generation

- `deployment/print-weekly/issue.json` and `assets/` are saved capture evidence;
  preserve them. Derive layout changes without rewriting captured source copy.
- Baseline source template: `deployment/print-weekly/prototype.html`; renderer:
  `tests/newsletter/check_print_weekly.py`. Parent HTML/PDF/PNGs are generated outputs.
- First three alternatives: `deployment/print-weekly/layout_variants.py` and
  `layouts/render.mjs`. Other experiments use the adjacent Bun `.ts` generators
  and CSS. Read `layouts/README.md` before regenerating; preserve user edits.
- Default future new issues to Classic; preserve frozen prior compositions,
  template inputs and PDFs without automatic migration or regeneration on template changes.
- Retain the earlier baseline and alternatives as evidence.
  Do not overwrite another experiment, remove evidence or declare approval merely
  because rendering passes. Update documentation and hashes when regenerating.

## Verification boundaries

The baseline has recorded isolated Docker print checks and 56 focused
editorial/digest tests. First-three alternative PDFs have recorded local Chrome
checks and inspected previews. The Editorial, Atlas and knowledge-only experiment
have structural-only evidence; rendered fit and pagination remain pending.
Check the corresponding evidence files rather than transferring results between
layouts. Classic selection does not complete physical actual-size/duplex proof
or real Ghost/service-recreation acceptance. No new checks are reported here.

Source integration is implemented in `backend/newsletter/physical.py` and
`deployment/print-weekly/runtime.py` with the Classic `runtime-template.html`.
For the current scoped test results and operations, read
`deployment/print-weekly/README.md`; historical prototype results above do not
replace runtime acceptance.

The user requested a **separate** smoke environment because the existing smoke
project is used for feature work. If Docker testing is authorized, use only
`epinews-physical-smoke` with `tests/newsletter/compose.physical-weekly.yml`;
do not operate the existing `epinews-smoke` or normal local `epinews` stacks.
Docker checks were explicitly skipped for the layout alternatives, and staging
is waived this session. Use the dedicated project for eventual authorized staging.
Use Bun for JavaScript and UV for Python.

Production integration is deployed under the user's commit/push/deploy instruction;
this document does not assert completed end-to-end or physical-print acceptance.
No existing issue was prepared/approved/exported during deployment. Follow Beads
and `deployment/FAYAALINK.md` for remaining acceptance, monitoring degradation and
the separately curated existing-weekly edition.
