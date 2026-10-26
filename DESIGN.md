---
version: historical-admin
name: Ghost-style-EpiNews-admin
description: Historical retired EpiNews admin reference; public theme contracts below remain active. Native Ghost Admin is the sole editorial dashboard.
mode: Operate
colors:
  canvas: "#fff"
  canvas-soft: "#f8f9fa"
  ink: "#30343b"
  body: "#5d626b"
  line: "#e5e7eb"
  control-line: "#858b94"
  primary: "#30343b"
  on-primary: "#fff"
  primary-hover: "#15171a"
  selected: "#e9ebee"
  hover: "#eceef1"
  disabled: "#eef0f2"
  selection: "#dce5f4"
  focus: "#245ac4"
  negative: "#a72027"
  negative-bg: "#fcecef"
  positive: "#216044"
  positive-bg: "#edf6f0"
  positive-line: "#c9dfd1"
  warning: "#775014"
  warning-bg: "#fff3d9"
  processing: "#285594"
  processing-bg: "#edf2fa"
typography:
  heading-page:
    fontFamily: Thmanyah Sans, system-ui, sans-serif
    fontSize: 28px
    fontWeight: 700
    lineHeight: 1.5
  heading-section:
    fontFamily: Thmanyah Sans, system-ui, sans-serif
    fontSize: 20px
    fontWeight: 650
    lineHeight: 1.5
  heading-story:
    fontFamily: Thmanyah Sans, system-ui, sans-serif
    fontSize: 18px
    fontWeight: 650
    lineHeight: 1.5
  body:
    fontFamily: Thmanyah Sans, system-ui, sans-serif
    fontSize: 16px
    fontWeight: 400
    lineHeight: 1.5
  preview:
    fontFamily: Thmanyah Sans, system-ui, sans-serif
    fontSize: 16px
    fontWeight: 400
    lineHeight: 1.65
  metadata:
    fontFamily: Thmanyah Sans, system-ui, sans-serif
    fontSize: 14px
    fontWeight: 400
    lineHeight: 1.5
  button:
    fontFamily: Thmanyah Sans, system-ui, sans-serif
    fontSize: 16px
    fontWeight: 600
    lineHeight: 1.5
rounded:
  none: 0px
  control: 6px
spacing:
  xs: 4px
  sm: 8px
  md: 12px
  lg: 16px
  xl: 24px
  2xl: 32px
  3xl: 48px
components:
  sidebar:
    backgroundColor: "{colors.canvas-soft}"
    borderColor: "{colors.line}"
    width: 240px
  button-primary:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.on-primary}"
    typography: "{typography.button}"
    rounded: "{rounded.control}"
    minHeight: 44px
  text-input:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink}"
    borderColor: "{colors.control-line}"
    typography: "{typography.body}"
    rounded: "{rounded.control}"
    minHeight: 44px
  story-row:
    backgroundColor: "{colors.canvas}"
    borderColor: "{colors.line}"
    rounded: "{rounded.none}"
    padding: 24px 0
---

## Editorial workspace — historical retired EpiNews admin

**Historical contract, superseded by SehaRadar-kbs.6.** The frontmatter and editorial sections through Acceptance evidence preserve the retired EpiNews design; they are not current implementation instructions. Ghost `/ghost/` is the sole editorial dashboard. `/admin`, `/admin/` and all admin deep/asset links redirect there; `frontend/` is archival source, not bundled. Story PATCH/approve/reject return HTTP 410 unconditionally in both modes. Authenticated configuration/recovery/feedback/calibration/weekly-draft controls remain in `deployment/OPERATORS.md`. Local retirement runtime verification is pending; final remote rollout requires explicit authorization. Preserve native Ghost Admin and the active public-theme contracts below.

### Typography and surfaces

- Self-host **Thmanyah Sans** from `/admin/fonts/`: Regular 400, Medium 500–600, Bold 650–800 and Black 900. Use the local faces with `font-display: swap`, system sans fallback and no synthetic weights. Black is available, not the default heading weight. Arabic tracking stays natural.
- Page/section/story headings are 28/20/18px with 1.5 line height and weights 700/650/650. Body is 16px/1.5; three-line story previews use 1.65. Metadata and navigation are 14px; navigation uses 600, form labels 700. Brand text is 22px/700.
- White `#fff` is the main canvas; `#f8f9fa` is sidebar and supporting notice surface. Ink `#30343b` carries headings/actions; body `#5d626b` carries secondary text. Fine 1px rules use `#e5e7eb`; form/control borders use `#858b94`.
- Primary buttons use ink with white text, hovering to `#15171a`. Quiet controls are white; neutral hover is `#eceef1`, selected navigation `#e9ebee`, disabled fill `#eef0f2`. Text selection is `#dce5f4`. No lime accent, oversized display typography, pill controls or elevated story cards.
- Focus is a 3px `#245ac4` outline offset 3px. Errors/destructive actions use `#a72027`, with `#fcecef` for failed badges/destructive hover. Success uses `#216044` on `#edf6f0`; blocked publication uses `#775014` on `#fff3d9`; processing uses `#285594` on `#edf2fa`. Always pair status color with text.

### Shell, feed and topic settings

- Arabic RTL shell: fixed 240px sidebar at inline start on desktop, with news, sources, processing and topic-settings navigation. Active navigation uses `aria-current`. Public-site and Ghost links occupy a separate sidebar navigation area.
- Main content and footer offset by 240px. Main padding is 32px top, `clamp(24px, 4vw, 64px)` horizontally and 64px bottom. Page headings/actions wrap. At widths ≤767px, navigation becomes an in-flow wrapping header above one content column; main padding becomes 24px 20px 48px, footer and list actions stack.
- **النشرة الأسبوعية** page: numbering-standard and schedule notes, one primary «إعداد نشرة الأسبوع الوبائي الماضي» action (up to four minutes, with busy text), and a list of weekly drafts with status, epidemiological week, story count, errors and a Ghost editor link. The feed path is isolated LTR.
- News is one flat chronological feed in API order. No topic headers, topic counts or topic grouping. White story rows have square edges and fine dividers, 24px vertical padding (20px mobile), a headline, three-line preview, wrapping source/time metadata, review state with **اعتماد ونشر**/**اعتماد كمسودة**/**تحرير قبل الاعتماد**/**رفض** actions (the editor reuses the protected inline form with headline, body and topic select), a free **المشاركة** row (X intent link, Instagram caption copy, illustration link) for published deliveries, publication state and inline actions/history. A native **عرض** select filters the feed by review state with counts; the pipeline summary shows how many stories await review.
- Topic settings are an independent page for names and model guidance. Snapshot topic assignments are read-only; delivered article tags are edited in Ghost. Topics do not structure the feed. Empty-topic deletion is available where supported. Markdown export is removed from the editorial UI.
- Supporting panels/notices/forms use 6px corners, 1px rules and 24px padding (16px mobile). Inline add forms cap at 720px; authentication caps at 560px. Buttons and fields have 6px corners and ≥44px minimum height; buttons also have ≥44px minimum width. Textareas resize vertically and start at 120px.
- URLs and tokens remain LTR; editorial text uses automatic direction. Long headings, URLs, metadata and actions wrap without horizontal overflow. Use logical spacing/borders for RTL rather than physical left/right positioning.

### Editing, operational detail and recovery

- Show generated snapshots read-only, with concise source/time metadata and recorded initial-delivery state. State explicitly that snapshots do not reflect later Ghost edits or current publication state. Link to `/ghost/#/editor/post/{ghost_post_id}` when the API supplies that ID, otherwise `/ghost/#/posts/`. Article editing, including source citations, belongs to Ghost after handoff. Preserve source/topic configuration drafts through failed saves, authentication recovery, navigation and reload; restore focus to a useful control.
- Use native `details`/`summary` for operational status and story/job history. Operational status defaults closed on news/topic settings and open on sources/processing. Its summary signals attention for missing model/publication configuration, synchronization/publication errors and failed/blocked publication. Editors can expand it without leaving the feed.
- Story preference controls are **أريد أخبارًا كهذا**, **قلّل أخبارًا كهذا** and **إزالة التفضيل**. Like/ignore buttons expose the shared saved label with `aria-pressed`; clear appears only for an active label. Explain that feedback concerns the saved snapshot and guides future assessments/newsletters. Disable controls during saving, announce success, retain inline errors and restore keyboard focus without discarding editor drafts. Feedback does not reject or hide a story.
- The news view includes a native expandable **متابعة توافق التقييم مع تفضيلاتك** calibration summary with loading, empty-denominator, error and refresh states. Show real labelled/predicted/confident directional counts, agreement and directional errors, model/rubric breakdowns and weekly counts. Explain that comparison uses the first non-clear label and a completed prediction saved before the first feedback event; neutral predictions do not enter the agreement denominator and relabelling does not rewrite history. Recommended ordering explains preference tiers followed by health scores, with all stories still available.
- Sources expose real watch state, capture time, pause/resume and synchronization recovery. Processing exposes real persisted job states, attempts, errors and retry. Publication state/retry remains independent of generation; never imply a queued retry has already succeeded.
- Keep explicit loading, empty, error, missing-configuration and retry states. Refresh reloads persisted data; synchronization requests source updates. Save/mutation controls disable while pending and show actionable inline errors; failed edits remain available to correct and resubmit.
- Preserve safe text rendering, keyboard access, skip-to-content, visible focus, live success/status announcements, alert errors and `aria-busy` during loads. Only animate control backgrounds when reduced motion is not requested.

### Acceptance evidence

Prospective-feedback extension: isolated real-backend desktop/mobile checks at 1440px/390px passed selected labels, save/reload, ignore/clear, failed-save retry, reviewed-story controls, calibration after filtering, unsaved-editor preservation and keyboard focus recovery. No horizontal overflow; preference controls measured 44px high. Labels and calibration survived backend recreation. Fresh general-agent finish review substituted for the unavailable specialized reviewer: **SHIP**, with both listed focus fixes resolved. Captures: `.uizze/review/preferences-{desktop,mobile}.png` and corresponding `-viewport.png` files. Existing visual identity remains authoritative.

Reviewer disposition: **SHIP**. Live-browser checks covered 187 stories at 1440px and 390px without horizontal overflow, navigation, and editor error/draft preservation. Backend verification ran 109 tests: 107 passed and two real-Ghost smoke checks were skipped. Frontend regression checks cover the flat feed, empty state and topic deletion guards.

Prospective-feedback update evidence reported by the implementation owner: 189 backend tests run, 187 passed and two skipped; isolated full smoke, including two real-Ghost tests, passed. The normal worker remains held. Desktop/mobile verification of the new feedback controls and calibration summary is pending; the earlier SHIP disposition above does not establish acceptance of this update.

## Native Ghost coverage extension — 2026-10-15

Operate-mode extension, not a replacement visual system. The versioned panel
inherits Ghost Admin's font, `.gh-btn` controls, current light/dark colors and
editor column. It sits before `.gh-editor-title-container`, outside the editable
document. Arabic RTL question precedes like/ignore/clear buttons and live status;
controls wrap at mobile widths, retain ≥44px targets and visible keyboard focus.
Loading, saving, saved, retry and expired-session states use factual Arabic copy.
The panel remains hidden while its GET-only eligibility preflight verifies native
edit permission and managed-draft identity, then displays initial loading during
the vote-state GET. No saved label is inferred from eligibility. Focus recovery
after async completion is limited to an implicitly displaced original control;
deliberate movement into the article, even followed by blur, takes precedence.
The native `--blue` focus token's `#0069d9` fallback is intentional; the detector's
historical-admin palette advisory does not govern this native Ghost extension.
The thumbs glyphs follow the user's specified labels, not a new icon system.
The former staff weekly workspace and previews are retired with 410.

Isolated real Ghost 6.67.0 browser checks passed at 1440×1000 and 390×844:
RTL, no overflow, 44px controls, keyboard activation/focus, saved vote reload,
change/clear, failed write retry, native session expiry/recovery, dirty prose/status
preservation, stale SPA cancellation, Page/unmanaged/unsaved exclusion and
publish/schedule/delete transitions. Captures: `.uizze/review/feedback-{1440,390}.png`.
Fresh-review corrections also passed delayed success/error/background refresh
typing/focus checks. Initial loading captures:
`.uizze/review/feedback-loading-{1440,390}.png`. Corrective verification is ready
for the main review agent; the earlier in-thread inspection is superseded.
This evidence covers the extension only; normal/local rollout remains unauthorized.

## Current public news and weekly views — 2026-10-14

**2026-10-15 routing update (deployed):** `/` permanently redirects to `/news/`. Latest weekly issue and its navigation link move to `/weekly-newsletter/`, preserving the same layout and empty/error states. Archive stays unchanged. Production news and empty weekly page passed rendered 1440/390px checks without horizontal overflow; the following describes the earlier acceptance checkpoint.

`/news/` reuses the active theme's existing loop rows and native pagination for
published non-weekly articles, ordered by `published_at desc`. Three tabs appear
in order: «اخبار» (`/news/`), «النشرة الوبائية الاسبوعية» (`/`, latest published
issue) and «النشرات السابقة» (`/tag/weekly-newsletter/`, paginated archive).
Root retains weekly empty/error states; its former cover partial stays disabled.
At that acceptance checkpoint, no visual identity changes were made: preserve active `manfath-newsroom`, typography, palette,
RTL layout, uploaded logo and content; Edition remains separately installed.
Populated news/root/archive/article and normal empty root were inspected at
1440/390px without overflow; mobile menu showed three links. Fresh general finish
review substituted for the unavailable named UI reviewer: **SHIP**, scoped to this
change. Detailed local acceptance is in `deployment/GHOST.md`; full admin-retirement
acceptance remains pending.

## Public publication — Edition Arabic

The historical admin reference above does not govern native Ghost Admin or public pages. Public Ghost pages retain separate approved visual authorities: the actual upstream **Edition** theme, commit `ea97608b985137e8439e96776a57328702e5b81b`, and the **SehaRadar** brand theme below. Edition stays available as its own installed theme. Do not transfer the retired admin reference, application controls or dashboard navigation onto either public theme.

**Mode: Read.** Readers browse dated stories, read source-attributed articles and follow adjacent stories/topics. Preserve Edition's white canvas, dark typography, fine gray rules, masthead, optional publication cover and featured strip, chronological feed, and narrow article measure. Default generated-story feed is upstream's Text-only variant because generated stories do not supply images; real editorial cover/feature images remain supported.

The versioned adaptation lives in `deployment/edition/`; the build retains upstream templates, compiled CSS/JS, icons and MIT license. `newsroom-rtl.css` overlays rather than rebuilds that visual system:

- Document direction is RTL; supported Ghost publication language is `ar`.
- System sans-serif supplies the base Edition heading/body roles; the obsolete `docs/tham/` fonts are no longer bundled. Arabic tracking is zero, heading line height 1.5, and prose/excerpts 1.9. The current production branding supplies its own separate font overlay.
- Public ink follows Edition `#15171a` on white; muted metadata uses `#636363` for readability. Mobile menu/search targets are 44px with explicit separation.
- Feed/calendar spacing and previous/next arrows follow reading direction. Tiny Slider keeps its physical LTR coordinate system with RTL article text. Code and the photo viewer remain isolated LTR; mixed-script article links use bidi isolation and wrap.
- Native Arabic pagination remains usable without JavaScript; empty feeds explain that news will appear after publishing. Home, tag and author feeds use persisted Ghost content.
- Missing pages explain the problem in Arabic and offer a native link back to the publication home. Reading time labels express the numeric unit without assuming Arabic plural forms.
- Skip-to-content and visible keyboard outlines complement Edition's controls. Mobile uses Edition's existing 575/767px breakpoints; titles wrap and metadata can wrap. Reduced-motion preference suppresses decorative animation.
- Membership forms, account links, paywall upsells and member discussions are absent. Site title, description, navigation, tags and authors are owner-provided Arabic content. Ghost settings disable signup and Portal.

Theme contract is embedded in the installed root template. Operator setup, theme activation, exact source checksum and provenance are documented in `deployment/GHOST.md` and `deployment/edition/PROVENANCE.md`. Required visual acceptance: desktop/mobile home, article, tag, pagination and empty states; long Arabic headlines, Latin URLs, keyboard navigation, visible focus and no horizontal overflow. Build/template validation alone is not a rendered visual pass.

## Public publication — SehaRadar brand

SehaRadar — Arabic name «رادار صحة» (<https://x.com/SehaRadar>) — is the public-health brand theme, `seharadar-newsroom`, derived from the pinned Arabic Edition adaptation and rebranded from the earlier Manfath theme. Implementation and provenance live in `deployment/seharadar/`. Native Ghost Admin is separate from the public brand; Edition remains available. Installing or updating either theme does not choose the active theme: operators explicitly activate it in Ghost Design, with the selection persisted in MySQL.

### Logo authority — Logov2, adopted 2026-10-26

`docs/brand/Logov2/` supersedes the PDF's radar artwork for current app branding.
Use its transparent square mark beside the existing live app name (Arabic in public
headers/footers, English in the monitoring sidebar); preserve the image's proportions and
orientation. Header mark slots remain 40px desktop and 34px mobile; the footer
mark uses a 96px square at both sizes, beside the unchanged app-name text. Browser
and touch icons use the kit's navy-backed icon exports. The packaged theme's
image-less article fallback contains the square mark; actual editorial images
retain precedence. Print places the transparent mark beside the publication name
in a bounded 22mm square within the existing 44mm masthead. Keep the palette,
typography, navigation, and content layout below. No new wordmark is supplied in
this kit, so use live text rather than the retired PDF horizontal lockup.
Status: source-only; no production rollout established. Reported checks passed:
actual reader `RootLayout` desktop/mobile screenshots (branding shell, not populated
reader acceptance), monitoring in Docker Chromium, and print prototype geometry tests.
Final substitute review returned **SHIP** for the narrow source/diff and reader
screenshots; monitoring/print screenshots were unavailable to that reviewer. The
final renderer image passed 31 checks, including synthetic PDF rendering, with one
optional exact-current-edition fixture skipped. Physical-print acceptance remains pending.

### Historical artwork authority — PDF, adopted 2026-10-15

[`docs/brand/brand.pdf`](docs/brand/brand.pdf) (14 pages) supersedes the earlier logo-derived palette, Noto typography and logo fallback guidance in this section. Brand name: **رادار صحة**; descriptor: **رصد يومي لأخبار الصحة العامة**. This is the design and asset contract; adoption here does not establish that the running theme has been updated. Preserve explicit Ghost theme activation and uploaded-logo precedence.

- **Palette — page 6:** use the printed hex values, not colors sampled from compressed PDF pixels. Reusable variables are in [`docs/brand/palette.css`](docs/brand/palette.css). These are canonical swatches, not an invented light/dark scale.

  | Token | Arabic name | Hex | RGB | Intended use |
  | --- | --- | --- | --- | --- |
  | `night` | كحلي الليل | `#03121c` | 3, 18, 28 | Main brand background; footer and image placeholders |
  | `sweep` | أزرق المسح | `#0d5075` | 13, 80, 117 | Radar sweep, axes and quiet decorative lines |
  | `range` | أزرق المدى | `#2a9fc0` | 42, 159, 192 | Inner range rings and secondary graphic elements |
  | `radar` | سماوي الرادار | `#45d2e7` | 69, 210, 231 | Outer ring, needle and highlighted headings |
  | `pulse` | سماوي النبضة | `#a6e7f7` | 166, 231, 247 | Heartbeat and section labels |
  | `alert` | مرجاني التنبيه | `#e86f5c` | 232, 111, 92 | Health alerts only; never a default decorative accent |
  | `text` | نص فاتح | `#e6eef4` | 230, 238, 244 | Primary text on navy |
  | `muted` | نص ثانوي | `#a9bfd0` | 169, 191, 208 | Sources, dates and descriptor on navy |
  | `surface` | سطح البطاقات | `#0b1a27` | 11, 26, 39 | Supporting surfaces above navy |

  The PDF is navy-first, with a separate light-background logo variant; it does not specify a complete automatic light UI. Use navy text on light surfaces, never cyan body text there. Maintain WCAG AA text contrast and visible keyboard focus when applying these tokens; decorative sweep/range colors are not body-text colors. Pair alert color with a label.
- **Typography — page 7:** Arsenica Arabic Antiqua for text; the supplied ManFath face is static Demibold 600. Western digits `0–9` alone use Thmanyah Sans Bold 700, restricted to `U+0030–0039` and placed first in the shared font stack. Arabic-Indic digits, punctuation, Arabic and Latin text remain Arsenica. No Arial, synthetic font weights or numeral conversion. The PDF contains raster lettering, not reusable font files. Retain Arabic RTL, mixed-script isolation and Edition's 10px rem baseline. Existing web sizing remains: article title `clamp(30px, 4vw, 48px)` / 1.5 (30px mobile); section headings 20px / 1.5, lead title `clamp(26px, 2.6vw, 36px)` / 1.55 (26px mobile), compact feed titles 20px / 1.55 (18px mobile). Prose 18px / 1.9 (17px mobile), lead excerpts 18px / 1.9 (16px mobile), feed excerpts 16px / 1.9 (14px mobile); intro description 18px / 1.9 (16px mobile). These web sizes are retained layout values, not measurements specified by the PDF.
- **Logo — pages 2–5:** radar symbol with an open outer ring, concentric ranges, 45° sweep/needle and heartbeat target. Use the full symbol at **64px and above**; below 64px use the simplified icon with heavier strokes, one inner range ring and a dot instead of the ECG. Keep proportions and orientation; never stretch, rotate or recolor it. On light backgrounds the colored symbol must retain a navy backing circle. Horizontal lockup is primary (symbol at the right of the Arabic name); stacked lockup includes the descriptor. Monochrome is available for photographic/print contexts; coral heartbeat is reserved for actual alerts. Transparent exports include a small crop margin, not a PDF-specified clear-space unit; allow surrounding breathing room.
- **Layout:** retain the sticky 72px header, centered 1240px maximum container and 40px desktop / 20px mobile gutters. The compact header fallback uses the simplified icon at 40px desktop / 34px mobile beside the live site title; retain the 116px desktop / 96px mobile width for owner-uploaded logos. Footer: centered horizontal lockup on navy at 240px wide, so its full symbol remains ≥64px (or 144px owner-uploaded logo), 14px `© year` line, then 20px X/Instagram icons in 44px link targets to `https://x.com/SehaRadar` and `https://www.instagram.com/SehaRadar/`. If less space is available, use the simplified icon beside live text rather than shrinking the full lockup below its symbol-size threshold. Keep existing three-column desktop structure and centered stacking below 700px. Footer caption uses `muted`, social icons use `text`, and focus uses `radar`; keep 7px/12px caption margins and 30px padding. These dimensions are web-layout choices, not PDF measurements. Use site-title alternative text for the linked brand image; avoid repeating the name beside a complete lockup. Preserve Ghost secondary navigation and attribution. The header uses Ghost primary navigation.

### Extracted assets and placement

All paths below are relative to `docs/brand/`. PNGs are extracted from the PDF's embedded **3840 × 2160 raster pages**, with near-background JPEG noise removed for transparent logo exports. They are not vector originals; do not upscale them as if they were SVG artwork. Page numbers are PDF page numbers.

| Asset | Source | Placement |
| --- | --- | --- |
| `seharadar-logo-horizontal-dark.png` | Page 4 | Footer or spacious header on navy at ≥240px wide; light Arabic lettering, colored symbol |
| `seharadar-logo-horizontal-light.png` | Page 4 | Light footer, documents or email; navy lettering and backed symbol |
| `seharadar-logo-stacked-dark.png` | Page 4 | Spacious brand placement with descriptor on navy |
| `seharadar-symbol.png` | Page 2 | Full transparent symbol, displayed ≥64px on navy |
| `seharadar-symbol-monochrome.png` | Page 4 | White monochrome symbol; ensure contrast over photography |
| `seharadar-icon.png` | Page 4 | Simplified transparent symbol for displays below 64px |
| `seharadar-favicon-16.png`, `-32.png`, `-48.png` | Page 4 simplified icon | Browser favicon PNGs on solid navy; filename prefix is `seharadar-favicon` for each size |
| `seharadar-apple-touch-icon.png` | Page 2 symbol | 180 × 180 navy touch icon; no baked-in rounded corners |
| `seharadar-badge.png` | Page 2 symbol | 512 × 512 navy-backed square for site/app/avatar use; platform may clip it to a circle |
| `seharadar-placeholder.png` | Page 2 symbol | 1200 × 675 (16:9), centered radar on navy; image-less article fallback |
| `palette.css` | Page 6 printed swatches | Nine `--seharadar-*` custom properties |

For article placeholders, contain the mark rather than crop/stretch it; use decorative `alt=""` when the adjacent headline already identifies the link. Real editorial imagery retains precedence. The placeholder is brand identification, not article-specific evidence. Favicon/touch-icon files must be served and linked through the theme/Ghost integration when implemented; creating the kit alone does not change Ghost's site icon. Uploaded Ghost logos continue to override bundled fallbacks.

Reproduce exports with `uv run --no-project --with pillow --with pymupdf python docs/brand/extract_brand.py`. The script verifies the PDF page count, nonempty logo crops and PNG decoding. It generates only the named kit assets and palette; existing unrelated assets remain preserved.

**Other applications — pages 8–13:** link/share image 1200 × 630, newsletter masthead 1200 × 300, X cover 1500 × 500, LinkedIn cover 6:1; social layouts include 16:9, 3:4 and 4:5 variants. Ordinary news uses a pulse-colored section label; health alerts add a coral label/top rule; weekly covers use the week/date and actual issue headlines. The subtle radar-ring background is decorative. These PDF examples are layout references, not implemented social publishing or email delivery.
- **Reader content — layout contract (Read):** user-approved Wathba newsletter reference supplies hierarchy: one large horizontal lead above compact thumbnail/article rows. Query exactly one newest published Ghost featured article (`published_at desc`), falling back to latest published; do not use a slider. Lead uses a 16:9 image beside headline/excerpt/date in an equal-column RTL grid with 40px gap, then stacks image first below 768px with 24px gap. Separate lead/feed by generous space and fine rules; chronological rows use 160px thumbnails/24px gap (96px/16px mobile). Real `feature_image` renders regardless of persisted Text-only settings; cover crops apply to lead, feed and article feature media. Image-less legacy posts use the bundled logo contained on its navy surface, with decorative alternative text, never fabricated article-specific imagery. New generated pictures belong to the backend's delivery contract. Skip a lead duplicated within the first-page feed only; preserve Ghost's existing page boundaries and all stories, including old featured stories on their chronological page. Native Arabic pagination works without JavaScript, with 44px minimum-height, 6px-radius controls. Retain full article, tag, author, static-page and Arabic 404 recovery views, source attribution, visible author names in the article footer, empty states and reduced-motion support. No membership, signup, account or paywall UI; no equal-card grid or decorative metrics.
- **Controls:** separated 44px menu/search targets with Arabic labels; navigation has an Arabic landmark label, menu `aria-controls` and live `aria-expanded`. Lead/row headline links cover their story area, with visible keyboard focus, natural DOM reading order and wrapping mixed-script text. All lead/feed content and pagination remain available without JavaScript.
- **Settings:** unused font, navigation-layout, publication-cover, feed-layout and featured-strip selectors are removed from SehaRadar; feed title and article options stay available. Brand typography, header layout and image-led reading layout are fixed by the theme, independent of old persisted selector values. Edition retains its separate settings and templates.

Historical pre-PDF visual-review scope was the full 18-capture set: desktop/mobile home, article, tag, author, static page, 404, pagination and image-enabled content, plus the settled mobile menu and 1872px home. Empty feeds and logo overrides have API evidence; keyboard, search and JavaScript-free pagination have browser checks. Reviewer disposition and detailed final evidence belong in `deployment/GHOST.md`. That evidence does not establish rendered acceptance of the new PDF brand kit; theme integration requires fresh desktop/mobile checks.
