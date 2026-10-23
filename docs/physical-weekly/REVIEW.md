# Physical weekly — review record

## Approved revision — verified 2026-10-22

The new source implements a large standalone 41 above 2026, centered in the
masthead, plus date-only side text. Centered exact «ملخص الاسبوع» and a rule
precede the opening; surveillance reads exact «رصد الاسبوع». Every article,
highlight and study credit starts with «المصدر:»; existing inline labels are
not duplicated. Only the exact requested «رسم توضيحي مولّد بالذكاء الاصطناعي»
caption is omitted in print; saved alt text, capture/image provenance and other
captions remain intact. The layout retains justified
prose with natural last lines, aligned main rules, page numbers and approved
labels/disclaimer. Article-10 replaces article-04 as back support; the latter's
saved study summary is reserved for «دراسة على الماشي» with a BBC source credit.
Shared editorial dictionaries standardize print copy without changing capture
evidence. New tests cover study source loss, empty text, missing saved body,
duplicate article/highlight sources and all revised layout/content contracts.

The separate issue-strip row was removed entirely; week/year and date now sit
inside the navy masthead. Front rows are `44/9/19/108/201/8 mm`, with 3 mm gaps; back rows are
`18/162/198/8 mm`. Back stories each span three columns, wrapping full copy around
uncropped images. Both main separators are at **206 mm**.

**Current result: mechanically passed and visually checked at prototype scope.**
This is the implementation owner's single-context inspection, not a new
independent reviewer verdict. Only the coordinator-built `print-weekly` service
was run under `epinews-physical-smoke`, with `--no-deps` and no network.

| Check | Result / evidence |
| --- | --- |
| Full renderer | Passed: 18 recorded positive checks, 45 negative mutations, five study scenarios and two caption checks in `checks.json` |
| Renderer self-check | Passed real composition content/study cases, escaping/bidi, missing content/assets/fonts, paper/alignment/overlap/clipping failures |
| Final diagnostics | Zero validation errors; separators 205.982 / 205.995 mm, approximately 0.012 mm apart |
| Fit | No bottom/side overflow; front lead 6.18 mm, tightest brief 0.56 mm remaining, back main 0.72 mm; no clipping, shrinking or body-copy deletion |
| PDF | Two pages, 279 × 432 mm, 14 mm safe area; 10,269,284 bytes; Chrome 153.0.8010.36; both custom fonts embedded |
| Media | Original bytes/alt and contained proportions; exact requested caption omitted; DPI 345.3 / 863.2 / 719.8, logo 188.3 |
| Preview | 1440/390 px checks passed; review guides/zoom do not leak into print |
| Visual inspection | Opened `front.png`, `back.png`, `pair.png`: requested caption absent, large 41/year stacked centered, summary with separator after opening, exact surveillance label, all source prefixes, aligned rules, natural final lines, page numbers and disclaimer |

The back retains white space below the content-sized knowledge panels. Full
saved text remains intact after shared editorial standardization. Study 04
appears once, credited to BBC; article10 replaces it in news. Captured JSON/raw
evidence remains unchanged. Hashes include the shared module and both dictionaries.
The coordinator separately reported 56 backend editorial/digest tests passed.

Actual-size printer/duplex readability and final distribution approval remain
pending (`press_ready: false`). Future copy or dictionary edits must rerun fitting.
The independent verdict below applies only to the **historical** composition.

## Historical physicalv2 independent finish review

**Disposition: SHIP at prototype-presentation scope.** Initial fresh review:
**FIX**. Corrective verdict: all three prior findings resolved. This record
replaces the obsolete Ministry-reference review.

A fresh general reviewer substituted for the unavailable named finish reviewer.
The corrective pass reopened `front.png`, `back.png` and `pair.png`, inspected
the renderer/assertions in `tests/newsletter/check_print_weekly.py`, and reviewed
the updated template and `checks.json`. This was a bounded verdict pass on the
existing findings, not a new audit.

| Initial finding | Corrective verdict | Evidence |
| --- | --- | --- |
| P1: article-04 capture date relabelled as source publication | **Resolved, superseded** | Print credits now show the source only (`BBC News` and `The Guardian`); saved capture/publication evidence remains in the source JSON. |
| P1: ambiguous RTL header date range | **Resolved** | Both reopened page headers clearly read «من 11 إلى 17 أكتوبر 2026». Renderer uses Arabic range words; an independent literal assertion checks the front issue strip. |
| P2: cyan panel's excess empty height | **Resolved** | `align-self: start` makes the panel content-sized; `B-section-1` measures 46.707 mm rather than 66.237 mm. Back and paired previews show the reduced tint area. Remaining page whitespace is acceptable at prototype scope. |

## Evidence and limits

- The user reports a fresh successful full isolated Docker job. The updated
  `checks.json` records the passed checks, all 15 negative checks and PDF size
  **10,671,213 bytes**. The reviewer did not rerun that job.
- The initial review accepted the source-based opening and supporting sections,
  three-article arrangement (02 lead, 01 main, 04 support), six-column structure,
  13 pt body, attached captions/credits and disclosed existing AI illustrations.
  This corrective pass resolves its remaining presentation findings.
- Detector evidence remains degraded regex-only; font aliases map to canonical
  Arsenica/Thmanyah assets and the alpha radar tint is review-only. No approved
  generated comp was used; the user-pinned code-led brief is the authority.
- Review was single-context because no subagent tool was available. Sources were
  not independently fact-checked. Editorial approval and actual-printer,
  actual-size readability/long-edge-duplex approval remain pending.
- `press_ready: false` remains appropriate. This verdict permits presenting the
  prototype for approval; it does not authorize distribution or Ghost integration.
