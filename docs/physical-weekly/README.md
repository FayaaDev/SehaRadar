# Review artifacts — physicalv2, week 41

Actual captured **MMWR week 41, 11–17 October 2026** redesign; not approved for
publication/distribution. Replaces the Ministry-reference five-slot sample.

- [Two-page PDF](prototype.pdf) — front then back, white 279 × 432 mm, 14 mm safe margins, zero bleed.
- [Front](front.png), [back](back.png), [paired review](pair.png) — 120 dpi previews derived from the PDF.
- [Standalone HTML](prototype.html) — embedded assets; screen-only review note/guides and scaling.
- [Mechanical evidence](checks.json) — geometry, copy, fonts, image DPI, input hashes and 15 negative checks.
- [Design, selection/capture provenance, exact CSS allocations and Docker reproduction](../../deployment/print-weekly/README.md).

Final three articles: **02 front lead, 01 back main, 04 back support**, from the
seeded four-article draw among five image-bearing candidates. Article 10 was
excluded for fit with source JSON intact. The actual opening, all five highlights
and six supporting sections survive uncondensed. Original 1672 × 941 images retain
their AI-illustration labels, proportions and sharp rectangular edges, without
crops or cards; placed DPI is approximately 256/529 (logo 188). Body is 13 pt.

Headers read «من 11 إلى 17 أكتوبر 2026». Plain-text article credits show their
source only. Print font aliases map to existing Arsenica/Thmanyah; degraded alias/review-tint
detector findings are advisory alongside actual font and print checks.

Correction regeneration and the fresh full isolated Docker check passed.
The updated report records PDF size **10,671,213 bytes**. The corrective reviewer
reopened all three previews and inspected the script and evidence without
rerunning tests; checks use the isolated standalone Docker job.

Independent review initially returned **FIX**; the corrective verdict is
**SHIP at prototype-presentation scope**, with attribution, date and cyan-panel
spacing findings resolved. See [review evidence](REVIEW.md).
Explicit user editorial approval and actual-printer
**100% / Actual size, long-edge duplex** readability/orientation approval remain
pending. Prototype SHIP is not distribution approval; Ghost integration remains gated.
