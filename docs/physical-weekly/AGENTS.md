# Physical weekly — current status and working instructions

## Status

The physical weekly is **an exploratory print prototype**. **No final layout has
been selected or approved.** User-requested corrections and technical review of
individual artifacts do not imply layout, editorial or distribution approval.
Earlier “SHIP” wording is limited to the reviewed prototype presentation.

The saved sample is **MMWR week 41, 11–17 October 2026**. The parent directory holds
the current baseline HTML/PDF, front/back/paired PNGs and check evidence. `layouts/`
holds five full-layout alternatives—Classic Newspaper, Editorial Magazine,
Compact Bulletin, The Editorial and The Weekly Atlas—and an earlier knowledge-only
experiment. Start with `layouts/README.md`; its chooser covers only the first three.
Do not assume similarly named files or other sibling experiments are approved.

## Editorial and visual direction

- Preserve SehaRadar's navy/cyan identity, logo, Arsenica Arabic text and Thmanyah
  Western digits. Standard paper is 279 × 432 mm, two sides, 14 mm safe margins.
- Baseline banner: large centered week number with year below, date at the side.
  Below it: centered **ملخص الاسبوع**, opening brief, then a separator before news.
- Current labels: **رصد الاسبوع**, **معرفة**, **رقم يهمك**, **دراسة على الماشي**.
  References use **المصدر:**; pages are numbered. Baseline prose is justified with
  natural final lines, and front/back main separators share a vertical position.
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
- Keep alternatives separate from the baseline until the user selects a direction.
  Do not overwrite another experiment, remove evidence or declare approval merely
  because rendering passes. Update documentation and hashes when regenerating.

## Verification boundaries

The baseline has recorded isolated Docker print checks and 56 focused
editorial/digest tests. First-three alternative PDFs have recorded local Chrome
checks and inspected previews. The Editorial, Atlas and knowledge-only experiment
have structural-only evidence; rendered fit and pagination remain pending.
Check the corresponding evidence files rather than transferring results between
layouts. Physical actual-size/duplex approval remains pending for all layouts.

The user requested a **separate** smoke environment because the existing smoke
project is used for feature work. If Docker testing is authorized, use only
`epinews-physical-smoke` with `tests/newsletter/compose.physical-weekly.yml`;
do not operate the existing `epinews-smoke` or normal local `epinews` stacks.
Docker checks were explicitly skipped for the layout alternatives; ask before
expanding that testing scope. Use Bun for JavaScript and UV for Python.

No commit, push, production deployment, Ghost integration or distribution is
authorized by this exploration. Follow repository Beads tracking and parent
instructions for subsequent work.
