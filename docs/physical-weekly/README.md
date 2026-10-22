# Review artifacts — physical weekly, week 41

**Layout exploration is ongoing; no layout has been selected or approved.**
This directory contains the baseline prototype. See the
[layout alternatives](layouts/README.md) for the different directions under review.

**Regenerated and verified on 2026-10-22** in the independent
`epinews-physical-smoke` print job. Full renderer, self-check and final diagnostics
passed; front/back/paired PNGs were opened and visually inspected.

- [Two-page PDF](prototype.pdf) — front then back, 279 × 432 mm, 14 mm margins.
- [Front](front.png), [back](back.png), [pair](pair.png) — PDF-derived 120 dpi previews.
- [Standalone HTML](prototype.html) — embedded fonts/images, screen-only scaling.
- [Mechanical evidence](checks.json) — generated checks and input hashes.
- [Final diagnostic summary](diagnostic-summary.json) — measured allocations and zero validation errors.
- [Source contract and isolated Docker commands](../../deployment/print-weekly/README.md).
- [Review record](REVIEW.md) — current verification and historical independent verdict.

The current baseline selects **02 front lead, 01 back main, 10 back support**.
The saved paediatric study appears only in **«دراسة على الماشي»**, with a BBC
credit; missing eligible evidence leaves an empty study body. Captured `issue.json`
and raw assets remain unchanged. Shared editable medical/numeric dictionaries
standardize rendered copy and are recorded with SHA-256 hashes.

The centered banner now stacks large **41** above **2026**, with side date
**«11 إلى 17 أكتوبر»** inside the masthead. Centered **«ملخص الاسبوع»** and a
opening brief are followed by a full-width separator before the news. Every article/highlight/study credit
starts with **«المصدر:»**; existing inline advice labels are preserved. The exact
image caption **«رسم توضيحي مولّد بالذكاء الاصطناعي»** is omitted only in print;
other captions, saved alt text and capture/image provenance remain intact.
Other changes: natural-final-line justified prose, main rules at **206 mm** on
both sides, page numbers, **«رصد الاسبوع»**, **«معرفة»**,
**«رقم يهمك»**, and the exact disclaimer
**«هذه النشرة لا تحل محل توصيات الجهات الصحية المختصة.»**

Paper, margins, fonts and original-image bytes remain unchanged. Back stories
now have equal three-column widths, with uncropped floated images. Image DPI:
**345.3 lead / 863.2 main / 719.8 support**, logo **188.3**.

**Results:** 18 recorded positive checks, 45 negative mutations, five study
scenarios; full self-check passed. Final diagnostics have zero validation errors.
Two caption checks verify other captions and saved alt/capture preservation;
mutations reject reintroducing the omitted label or changing alt text.
Separators measure **205.982 / 205.995 mm**; front lead has **6.18 mm**, tightest
brief **0.56 mm** remaining bottom space, back main **0.72 mm**. Chrome **153.0.8010.36** produced
the **10,269,284-byte**, two-page PDF; both custom fonts are embedded and
1440/390 px preview checks passed. Future copy changes require a fresh fit check.

Print checks ran with `--no-deps`. A separate portless PostgreSQL and disposable
editorial-check service in the same new project passed **56 editorial/digest tests**.
The existing smoke project was untouched. Physical actual-size/long-edge-duplex
approval remains pending; no commit or deployment was performed.

![Revised front and back](pair.png)
