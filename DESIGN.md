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

`/news/` reuses the active theme's existing loop rows and native pagination for
published non-weekly articles, ordered by `published_at desc`. Three tabs appear
in order: «اخبار» (`/news/`), «النشرة الوبائية الاسبوعية» (`/`, latest published
issue) and «النشرات السابقة» (`/tag/weekly-newsletter/`, paginated archive).
Root retains weekly empty/error states; its former cover partial stays disabled.
No visual identity changes: preserve active `manfath-newsroom`, typography, palette,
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
- Locally hosted Thmanyah Sans Regular/Bold from `docs/tham/` supplies heading/body roles. Arabic tracking is zero, heading line height 1.5, and prose/excerpts 1.9.
- Public ink follows Edition `#15171a` on white; muted metadata uses `#636363` for readability. Mobile menu/search targets are 44px with explicit separation.
- Feed/calendar spacing and previous/next arrows follow reading direction. Tiny Slider keeps its physical LTR coordinate system with RTL article text. Code and the photo viewer remain isolated LTR; mixed-script article links use bidi isolation and wrap.
- Native Arabic pagination remains usable without JavaScript; empty feeds explain that news will appear after publishing. Home, tag and author feeds use persisted Ghost content.
- Missing pages explain the problem in Arabic and offer a native link back to the publication home. Reading time labels express the numeric unit without assuming Arabic plural forms.
- Skip-to-content and visible keyboard outlines complement Edition's controls. Mobile uses Edition's existing 575/767px breakpoints; titles wrap and metadata can wrap. Reduced-motion preference suppresses decorative animation.
- Membership forms, account links, paywall upsells and member discussions are absent. Site title, description, navigation, tags and authors are owner-provided Arabic content. Ghost settings disable signup and Portal.

Theme contract is embedded in the installed root template. Operator setup, theme activation, exact source checksum and provenance are documented in `deployment/GHOST.md` and `deployment/edition/PROVENANCE.md`. Required visual acceptance: desktop/mobile home, article, tag, pagination and empty states; long Arabic headlines, Latin URLs, keyboard navigation, visible focus and no horizontal overflow. Build/template validation alone is not a rendered visual pass.

## Public publication — SehaRadar brand

SehaRadar — Arabic name «رادار صحة» (<https://x.com/SehaRadar>) — is the public-health brand theme, `seharadar-newsroom`, derived from the pinned Arabic Edition adaptation and rebranded from the earlier Manfath theme. Implementation and provenance live in `deployment/seharadar/`. Native Ghost Admin is separate from the public brand; Edition remains available. Installing or updating either theme does not choose the active theme: operators explicitly activate it in Ghost Design, with the selection persisted in MySQL.

- **Palette — from the رادار صحة logo (night navy and radar cyan):** tokens in `seharadar.css` switch automatically with the reader's `prefers-color-scheme`. Every text pair meets WCAG AA; bright cyan is decorative only on light backgrounds. The light canvas is a soft blue-grey rather than near-white to reduce glare.

  | Role | Light | Dark |
  | --- | --- | --- |
  | Canvas | `#e9eff4` (soft blue-grey) | `#03121c` |
  | Surface (menus) | `#f3f6f9` | `#0b1a27` |
  | Tint (fallback/hover surfaces) | `#dfe8ef` | `#08243a` |
  | Ink | `#0b1a27` (15.2:1) | `#e6eef4` (16.2:1) |
  | Muted text | `#445b6e` (6.1:1) | `#a9bfd0` (10.0:1) |
  | Rules | `#c3d0dc` | `#1b2d3d` |
  | Brand / wordmark | `#0d5075` (7.5:1) | `#45d2e7` (10.5:1) |
  | Links / focus outline | `#135f87` (6.0:1) | `#6fd6ef` link (11.3:1), `#45d2e7` focus |
  | Hover | `#0d5075` | `#a6e7f7` |
  | Selection | `#c9e9f5` | `#0d5075` |
  | Decorative accent | `#22bade` | `#45d2e7` |

  Grades for future work. Radar (cyan-blue): 50 `#ecfaff`, 100 `#d2f3fc`, 200 `#a6e7f7`, 300 `#6fd6ef`, 400 `#45d2e7`, 500 `#22bade`, 600 `#1b8bb8`, 700 `#156d99`, 800 `#0d5075`, 900 `#0a3b5a`, 950 `#042c45`. Night (navy neutrals): 50 `#f5f8fb`, 100 `#e6eef4`, 200 `#cfdce7`, 300 `#a9bfd0`, 400 `#7c97ad`, 500 `#5a7489`, 600 `#445b6e`, 700 `#2f4456`, 800 `#1b2d3d`, 900 `#0b1a27`, 950 `#03121c`. Light themes use 50–200 surfaces with 600–900 text; dark themes use 900–950 surfaces with 100–400 text.
- **Typography:** local Noto Naskh Arabic Regular 400 / Bold 700 (SIL OFL; Arabic and Latin subsets with `unicode-range`), Arabic RTL and mixed-script isolation; Edition's root is 10px per rem. Article title `clamp(30px, 4vw, 48px)` / 1.5 (30px mobile); section headings 20px / 1.5, lead title `clamp(26px, 2.6vw, 36px)` / 1.55 (26px mobile), compact feed titles 20px / 1.55 (18px mobile). Prose 18px / 1.9 (17px mobile), lead excerpts 18px / 1.9 (16px mobile), feed excerpts 16px / 1.9 (14px mobile); intro description 18px / 1.9 (16px mobile). The homepage omits the large site-title heading; «آخر الأخبار» is its right-aligned main heading, with a divider spanning the feed width.
- **Logo:** the owner-supplied رادار صحة radar logo, cut to a circle with transparent corners (256px), is bundled as `assets/images/seharadar-logo.png`; the brand kit with all sizes is `docs/brand/`. Until a Ghost site logo is uploaded, header and footer show it as a 40px circular mark (34px mobile, 48px footer) beside the Ghost site title. An uploaded site logo replaces the wordmark in both places, with site-title alternative text. Image-less legacy posts show the logo contained on its own navy `#03121c` surface.
- **Layout:** sticky header with a fixed 72px height; header logo width 116px desktop / 96px mobile; centered 1240px maximum container with 40px desktop / 20px mobile gutters. Footer: a centered wordmark (or 144px uploaded logo), bold 14px `© year` line (prefixed by the site title when a logo replaces the wordmark), then 20px X and Instagram icons in 44px link targets to `https://x.com/SehaRadar` and `https://www.instagram.com/SehaRadar/`. The brand occupies the middle of three desktop columns, with Ghost secondary navigation and attribution at the sides; below 700px the footer stacks centrally. Caption uses `#666`, icon `#111`, with 7px/12px caption margins and 30px footer padding. The header uses Ghost primary navigation.
- **Reader content — layout contract (Read):** user-approved Wathba newsletter reference supplies hierarchy: one large horizontal lead above compact thumbnail/article rows. Query exactly one newest published Ghost featured article (`published_at desc`), falling back to latest published; do not use a slider. Lead uses a 16:9 image beside headline/excerpt/date in an equal-column RTL grid with 40px gap, then stacks image first below 768px with 24px gap. Separate lead/feed by generous space and fine rules; chronological rows use 160px thumbnails/24px gap (96px/16px mobile). Real `feature_image` renders regardless of persisted Text-only settings; cover crops apply to lead, feed and article feature media. Image-less legacy posts use the bundled logo contained on its navy surface, with decorative alternative text, never fabricated article-specific imagery. New generated pictures belong to the backend's delivery contract. Skip a lead duplicated within the first-page feed only; preserve Ghost's existing page boundaries and all stories, including old featured stories on their chronological page. Native Arabic pagination works without JavaScript, with 44px minimum-height, 6px-radius controls. Retain full article, tag, author, static-page and Arabic 404 recovery views, source attribution, visible author names in the article footer, empty states and reduced-motion support. No membership, signup, account or paywall UI; no equal-card grid or decorative metrics.
- **Controls:** separated 44px menu/search targets with Arabic labels; navigation has an Arabic landmark label, menu `aria-controls` and live `aria-expanded`. Lead/row headline links cover their story area, with visible keyboard focus, natural DOM reading order and wrapping mixed-script text. All lead/feed content and pagination remain available without JavaScript.
- **Settings:** unused font, navigation-layout, publication-cover, feed-layout and featured-strip selectors are removed from SehaRadar; feed title and article options stay available. Brand typography, header layout and image-led reading layout are fixed by the theme, independent of old persisted selector values. Edition retains its separate settings and templates.

Final visual-review scope is the full 18-capture set: desktop/mobile home, article, tag, author, static page, 404, pagination and image-enabled content, plus the settled mobile menu and 1872px home. Empty feeds and logo overrides have API evidence; keyboard, search and JavaScript-free pagination have browser checks. Reviewer disposition and detailed final evidence belong in `deployment/GHOST.md`.
