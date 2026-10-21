# physicalv2 — independent finish review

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
