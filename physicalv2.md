# Physical Weekly — prototype redesign v2

## Goal and scope

Redesign the two-sided preview as a premium Arabic public-health tabloid using
SehaRadar’s existing identity. Compose images and text together as one publication,
rather than placing articles into decorative cards.

Follow the weekly newsletter’s structure: headlines, selected articles, medical
information, seasonal advice and «في مثل هذا الأسبوع». Opinion, classifieds,
advertising and standalone calendar modules are out of scope.

This plan revises the prototype design in `PhysicalNewsletter.md`. Its editorial
approval, immutable-export and publication requirements remain applicable. This
document does not authorize production deployment.

## 1. Actual weekly content

- Use the published week 41 issue, **11–17 October 2026**, inspected at
  `https://seharadar.com/weekly-newsletter/`, as the preview’s source issue.
- Randomly sample articles from that issue and record the selection so the preview
  remains reproducible. Random selection is for this preview, not future editions.
- Retain the actual digital opening and supporting newsletter sections. Any
  condensation requires explicit editorial approval.
- Use the selected articles’ existing images, accurate captions and plain-text
  source credits. Do not reuse enlarged crops from the Ministry reference.
- Inspect image proportions and resolution before assigning lead/support placement.
  Preserve factual qualifications and do not invent material to fill space.

## 2. Editorial grid and page composition

Use a six-column structural grid, with stories spanning multiple columns rather
than six narrow text columns.

- **Front:** strong branded masthead, issue/date strip, compact opening, dominant
  lead story and supporting briefs.
- **Back:** complementary article arrangement, followed by medical information,
  seasonal advice and «في مثل هذا الأسبوع».
- Align headlines, photographs, captions and rules to shared column edges and a
  consistent baseline rhythm.
- Vary story sizes and reading measures instead of repeating equal image boxes or
  alternating image/text rows.
- Set the final article count and fixed arrangements through content-fit review;
  do not force the previous five-slot layout.
- Use sourced sidebars or extracted emphasis only when supported by the issue’s
  actual content. Do not invent quotations or independent editorial claims.

## 3. SehaRadar print identity

Use the canonical assets and swatches in `docs/brand/`, including `brand.pdf` and
`palette.css`.

| Color | Role |
| --- | --- |
| Night navy `#03121c` | Masthead and primary text |
| Sweep blue `#0d5075` | Section headings and rules |
| Radar cyan `#45d2e7` | Selective emphasis |
| Pulse `#a6e7f7` | Restrained sidebar backgrounds |

Keep white paper with concentrated branded color areas. Reserve coral `#e86f5c`
for genuine health alerts, as specified by the brand guide.

## 4. Typography system

- Retain Arsenica Arabic and Thmanyah for Western digits.
- Define distinct styles for masthead, lead headline, supporting headline, opening,
  brief, body, caption and attribution.
- Start body-copy proofs around **13 pt**, then assess Arabic readability at actual
  print size; this is a starting point, not an approved final size.
- Coordinate type sizes, line heights, spacing and reading measures with the grid.
- Verify Arabic shaping and mixed Arabic/English/digit ordering.
- Prevent orphaned headlines, detached source lines and article continuations.
- Resolve overflow editorially; never clip copy or automatically shrink text.

## 5. Native editorial imagery

- Photography belongs to the editorial grid. Align image edges with story columns,
  headlines and captions; size and placement reflect the story’s importance.
- Compose images and text together rather than inserting pictures into decorative
  containers after the layout is established.
- Remove rounded containers, drop shadows, unnecessary borders and padded image
  boxes. Do not use a decorative card treatment for articles or photographs.
- Let image proportions inform the composition. Use deliberate aspect ratios and
  focal positioning while preserving meaningful subjects.
- Do not stretch photographs or arbitrarily crop them to fill preset boxes.
- Separate stories through whitespace, typography and occasional fine rules only
  where these clarify reading order.
- Place concise captions and credits directly beneath photographs, within the same
  story module. Keep headlines, copy and images together.
- Report inadequate image resolution; CSS and export resolution cannot recover
  missing source detail.

## 6. Print CSS and physical geometry

- Define `@page` as **279 × 432 mm**, portrait, rather than relying on a printer’s
  approximate “Tabloid” preset.
- Produce exactly two fixed physical pages: front and back.
- Use **14 mm safe margins** and **zero bleed** for this printer-safe edition.
- Provide safe-area and grid guides in review mode only; omit them from the PDF.
- Use explicit page-break controls and `break-inside: avoid` for story modules.
- Keep preview-only scaling separate from physical print dimensions.
- No extra pages, clipping, automatic font shrinking, page numbers, clickable
  links, QR codes, navigation or playback controls.
- Keep source attribution as plain text. The website download control remains
  outside the printable composition.

## 7. Reusable issue template

Separate issue content from the shared layout so subsequent editions reuse the
same masthead, issue/date treatment, opening, story modules, briefs, captions,
advice sections and back-page structure.

Use a small set of reviewed fixed arrangements rather than a freeform canvas.
Keep future article selection manual and preserve independent print-copy approval.

## 8. Implementation and verification

1. Capture the source issue’s actual content and image inventory, record the random
   preview selection, and verify attribution and image suitability.
2. Recompose the full front/back pair using the brand palette, editorial grid,
   typography system and native imagery treatment above.
3. Reuse the existing Docker HTML-to-PDF renderer. Extend existing checks for shared
   grid alignment, unintended overlap, crop quality and section completeness.
4. Verify two-page count, exact dimensions, safe areas, font embedding, Arabic and
   mixed-language rendering, image decoding/resolution, text fit and absence of
   clickable PDF annotations. Retain negative checks for overfull copy and failed
   assets.
5. Regenerate the PDF and PDF-derived front/back previews. Review both together
   independently against the user’s feedback, including the rejection of generic
   card layouts and misplaced imagery.
6. Apply the requested `design-taste-frontend` and `web-design-guidelines` skills
   where relevant to the HTML preview. Print requirements take precedence over
   web-only defaults such as animation or viewport-based geometry.
7. Present the complete revised prototype for explicit user approval before Ghost
   publishing integration. Verify actual-size readability and long-edge duplex
   orientation on the intended printer before physical-print approval.

All implementation testing uses isolated `epinews-smoke` Docker jobs. Keep the
normal Mac stack stopped and the smoke worker held unless a scoped test requires
processing. No commit, push or production deployment is implied by this plan.
