# Smoke branding

## Expert statement presentation — source-only, 2026-10-29

The reader moves the leading `aside.epinews-expert-statement` from already
sanitized Ghost HTML to immediately after the headline, before feature media.
Whitespace and Ghost HTML-card comments before it are ignored. The origin
branding script moves the same existing DOM node (never clones it) after the
headline. Both retain edited contents, label, inline formatting and newlines;
the 500-character limit belongs to intake, not subsequent Ghost edits.
No custom React component or article write is involved.

Only the first significant top-level node qualifies. Missing/deleted/renamed,
nested or later blocks stay in the body; extra manually authored blocks are
preserved rather than deleted. Weekly issues and static pages are excluded.
HTML normalization happens first: the reader's existing sanitizer and the
origin browser repair malformed HTML according to their parsers. A repaired
leading aside can qualify, including content absorbed by an unclosed aside;
this is not validation of the original Lexical HTML card. Editors should retain
the closed aside wrapper. Literal escaped markup remains text. The reader
continues its existing sanitization; origin retains Ghost's native HTML trust
model. Without JavaScript, origin retains the single statement in the body;
the reader's headline placement is server-rendered.

**Origin rollout requirement:** updating repository files or the packaged
`deployment/seharadar` theme alone does not update production. Apply this
branding installer and its new `expert-statement.js` input to a copy of the
current exported `/srv/docker/epinews/production-theme/edition-epinews-ea97608`
artifact, preserving its other files. Carry the resulting `default.hbs`,
`assets/smoke-branding/branding.css` and content-hashed statement JS into that
persistent export and the installed theme through the existing `single-theme.sh`
workflow. Keep all seven deployed Compose overlays and existing installers.
The installer is idempotent and replaces the script reference when its hash
changes. Verify the actual script/CSS bytes, desktop/mobile article placement,
no-statement fallback and preservation across Ghost recreation before declaring
origin rollout complete. Reader build/deployment is separate. No rollout is
authorized or performed by these source changes.

Standalone checks (no Compose startup): reader `bun run typecheck`, `bun run test`
and `bun run build` in the existing reader checks image; `check.cjs` against the
pinned Ghost image; `tests/newsletter/check_expert_statement_browser.py` in the
browser image with this repository read-only at `/repo`. Label each container
`com.docker.compose.project=epinews-smoke`. Browser checks cover 1440/390px,
identity-preserving movement, order, repeated execution, scope and overflow.

The isolated `epinews-smoke` Compose override mounts this overlay and
`docs/brand`. Its entrypoint applies the PDF palette, logos and fonts to the
bundled Edition theme before Ghost copies it into its persistent content volume.
The active theme, stories, navigation and native Ghost Admin remain unchanged.
Normal local does not load this overlay. Production EpiNews uses its exported
theme at `/srv/docker/epinews/production-theme/edition-epinews-ea97608`, installed
by `/srv/docker/epinews/single-theme.sh`; it retains only that theme.

The footer always shows the branded wordmark and the three public navigation
links, including when Ghost has an uploaded logo or empty secondary navigation.
The header always shows the radar icon and «رادار صحة», matching smoke even
when Ghost has an uploaded logo or a publication title with an English suffix.

The fonts are the supplied ManFath Arsenica Arabic Antiqua Demibold and
digit-only Thmanyah Sans Bold. Brand PNGs and canonical swatches remain in
`docs/brand`; they are not duplicated here.

Check installation against an unmodified or already branded Edition theme:

```sh
docker exec epinews-smoke-ghost-1 node /opt/smoke-branding/check.cjs /opt/edition-epinews-ea97608 /opt/smoke-brand-assets
```

To apply to an existing smoke container without rebuilding its installed
feature code, run from the repository root:

```sh
docker cp deployment/smoke-branding epinews-smoke-ghost-1:/opt/
docker cp docs/brand epinews-smoke-ghost-1:/opt/smoke-brand-assets
docker exec epinews-smoke-ghost-1 node /opt/smoke-branding/install.cjs /opt/edition-epinews-ea97608 /opt/smoke-brand-assets
docker restart epinews-smoke-ghost-1
```

New smoke containers use the mounted entrypoint automatically. Theme assets
are public; staff feedback remains inside native Ghost Admin.

## Verification — 2026-10-15

Installation checks passed for first install, byte-identical reapplication,
missing inputs, changed anchors and unrelated-file preservation. A disposable
container verified the mounted entrypoint installs branding and retains the
weekly homepage template. Resolved Compose configuration retains Ghost's
explicit startup command. The retained smoke container was patched and
restarted, not recreated, preserving its installed feedback feature.

Browser checks covered news, latest issue, archive and article at 1440px and
390px without horizontal overflow. Brand images loaded; Chromium confirmed
Arsenica text and Thmanyah for all ten Western digits. Mobile navigation opened
with all three links. Public pages, health, native Admin, anonymous feedback
denial and blocked discovery endpoints passed scoped HTTP checks.

Existing fixture article images include broken URLs. The main-branch
`check_weekly_http.py` still expects 401 for the old staff workspace; the
feedback runtime intentionally returns 410. These are outside branding
acceptance. A full fresh-stack smoke run was not performed.
