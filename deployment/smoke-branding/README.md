# Smoke branding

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
