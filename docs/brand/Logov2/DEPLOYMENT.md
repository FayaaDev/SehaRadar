# Logov2 — deployed 2026-10-26

## Larger footer mark — deployed 2026-10-26 (`SehaRadar-mdgk`)

User authorized commit/push/deploy; source `d732c1b` was pushed to `origin/main`
along with the two previously local Logov2 commits. Footer marks now measure
96×96px at 1440/390px; header marks stay 40/34px, name text 22/19px and copyright
14px. Only one CSS rule changed in each branding stylesheet; the design contract
was aligned. Local preview remains available separately.

Ghost alone was recreated on the same `28ee4b82…` image with all six overlays.
Its persistent/export/served CSS matches SHA-256
`5432888d552210b5e42aa319bb7d465dac1f5d02ccb01b68505ba57717f37eeb`;
117 other theme files and 52 unaffected container markers/configurations/networks
were unchanged. The stylesheet fingerprint changed to `VDKIjVUiELXkKqMZ`.
Seven origin route/CSS checks passed; ten services running, eight healthy where
checked, zero restarts. Monitoring remains stale/`collection_unavailable`, with
115,873.45s reported lag. Server source/dirty state and service images preserved.

Reader version `2a778086-b5fb-4458-a324-1457acbccda1` serves 100% of traffic via
deployment `594b9a0f-713a-4270-8368-4f790afeecff`, at
`2026-10-26T15:37:50.070421Z`. Its current apex route ID is
`feec1c4e20824bd2893b479144a473e7`; Kanban exclusions, bindings, secret, origin and
observability settings remain unchanged. Docker production build/dry-run and
Ghost installer checks passed. Live public QA passed six route checks and exact
CSS hashing, with desktop/mobile geometry verified and no overflow/browser errors.
Reader CSS uses `public, max-age=0, must-revalidate` and served the current bytes.

Scoped CSS/config backup:
`/srv/backups/epinews-footer-logo-mdgk-20261026/`. Its read-only rollback check
passed; rollback was not executed:

```sh
ssh fayaalink 'sudo -n python3 /srv/backups/epinews-footer-logo-mdgk-20261026/deploy.py rollback_check'
ssh fayaalink 'sudo -n python3 /srv/backups/epinews-footer-logo-mdgk-20261026/deploy.py rollback'
```

This restores only the old Ghost CSS through Ghost-only recreation. Separately
roll back the reader to `2a9ded64-cfb6-49bf-979b-f8406735fea3` if required.
The earlier whole-rebrand rollback below must be reviewed against this newer CSS.
No database/content/editorial/provider mutation or Mac stack startup occurred.

## Original Logov2 rollout

User authorized commit/deploy after waiving staging. Application source commit:
`472b2bb` (`feat: apply Logov2 branding across SehaRadar`). No Git push was requested
or performed. The server source checkout and its dirty state were preserved;
runtime artifacts were built from the committed payload over verified live bases.

## Fayaalink

Backup, persistent build inputs, image archives, manifests, logs and rollback:
`/srv/backups/epinews-logov2-b6nj-20261026/`.

| Service | Runtime tag | Image SHA-256 |
| --- | --- | --- |
| Renderer | `epinews-physical-renderer:logov2-472b2bb-b6nj` | `c3e9a5e0247384940290953c8cfaa207c798f387f834560b7f831bb6acbf184b` |
| UI | `epinews-ui:logov2-472b2bb-b6nj` | `03655f1927453d8ca3ff5b61c32b232a5a8a44f8abc01ab1602161de28dbe79e` |
| Ghost, unchanged image | `epinews-ghost:weeklyissuefixes-0d41b24` | `28ee4b82a8236d02c250ba1652f7cec0c76ecd1a38437ace95672d8c28ffcaf9` |

Only renderer, Ghost and UI were recreated. Backend remains
`bb2738454daba8a1d068d66353b132b059a1268368dc5f7cdb4a33530547337d`;
worker and monitor containers/images/configuration were preserved.

Use all **six** Compose files, in order, from `/srv/docker/epinews`, with explicit
project `epinews`, production `.env`, and processing/monitoring profiles:

1. `docker-compose.yml`
2. `fayaalink.compose.yml`
3. `article-dictionaries.compose.yml`
4. `fourfixes.compose.yml`
5. `print.compose.yml`
6. `logov2.compose.yml`

The sixth overrides only UI/renderer image and build definitions. The first five
and `single-theme.sh` are unchanged. Preserve default/physical networks and the
UI's external `caddy_default` network/`epinews-ui` alias.

Renderer inherits the exact live `7d9a2029…` base and changes only `runtime.py`,
`runtime-template.html` and the 512px PNG. An offline packaging permission failure
was corrected before cutover. The original UI image `85bfffeb…` was unavailable;
its unmounted running container was recovered as
`epinews-ui:recovery-logov2-b6nj`, image
`5376a3e9ca359b9e576bf44b2d55fcd0387e508f5ebf68d6dcac21f8ee7ef6ae`.
Runtime configuration was compared before using it as the surgical UI base.
Only monitoring dist changes; nginx and its origin entrypoint remain exact.
Old hashed monitoring assets remain available.

The active theme remains `edition-epinews-ea97608`. Exactly seven files changed in
its persistent export at `/srv/docker/epinews/production-theme/edition-epinews-ea97608`:
`default.hbs`, header/footer branding partials, branding CSS, and the three new
Logov2 PNGs. Installed/export manifests match; fonts, palette, other templates,
native social icons and native Admin overlays are preserved.

## Cloudflare reader

- Account: FayaaDev, `48327d5892e89d4a916a72b8dd3c112d`.
- Worker: `seharadar-reader`, version `2a9ded64-cfb6-49bf-979b-f8406735fea3`.
- Deployment: `4052fc23-5c6b-48e2-a009-58d80cbcc268`, 100% traffic at
  `2026-10-26T12:59:02.538042Z`, message `472b2bb Logov2 branding`.
- Prior version: `69a4d0b0-a1b0-40da-b4b2-1d0e3e18895f`.
- Route `seharadar.com/*` now has ID `d501b49f31104a6796fdac1dc6b5677d`.
  Unassigned `/kanban` and `/kanban/*` exclusions retain their original IDs.
- Secret binding, origin, local-origin flag, compatibility and observability
  settings are unchanged. Production build/dry-run and deployment used Docker,
  the generated production config and project Wrangler 4.151.3 with `--keep-vars`.

## Verification and preservation

- Reader: typecheck/build, 50 tests/1,565 assertions; final production Docker
  build and dry-run passed. Live checks: 13 expected routes/statuses and four
  exact branding asset hashes passed. Dynamic routes return private/no-store.
- Live reader news, existing article and populated weekly issue inspected at
  1440/390px: one mark/name per header/footer, 34/34 image instances decoded,
  no document overflow or captured browser errors/failed requests. Mobile weekly
  tables scroll within their container; its long page was captured in sections.
- Monitoring: 27 tests/207 assertions, TypeScript/build, live expanded/collapsed
  sidebar and mobile drawer checks passed. Eight dist files checked per host;
  Cloudflare's existing beacon injection was normalized only for HTML comparison.
- Ghost installer regression/idempotency/seven-file diff passed. Origin Ghost
  branding inspected at 1440/390px. Print/feedback overlays stayed exact; print
  asset version remains `02e625395bdc`.
- Final renderer: 31 passed/one optional current-edition fixture skipped;
  synthetic PDF pages visually inspected. No live preview/export or editorial
  action was performed. Physical-print acceptance remains pending.
- Server checks: 42 expected origin/apex route and asset results. Ten services
  running, eight healthy where checked, zero restarts. All 50 unaffected running
  container markers/configurations/mounts/networks remained exact.
- All 98 Ghost MySQL tables and 28/33 PostgreSQL business tables matched,
  including 652 stories/publications, two digests, one print edition/five versions.
  Five PostgreSQL tables changed while normal writers ran: jobs, captures, state,
  Buffer state and sources. Job count remained 927; whole-database identity is
  not claimed. All 383 original non-theme/non-log Ghost files matched; browser
  reads added eight thumbnail-cache derivatives of unchanged originals.
- **Monitoring remains degraded:** stale, `collection_unavailable`, reported lag
  115,873.45 seconds. Saved freshness payload matched the pre-rollout sample.
  Service/route health is not a whole-system-health claim.

This backup is scoped config/runtime/theme/images plus fingerprints, not a
coherent database snapshot. No database restore, schema migration, manual data
write, provider/message test, bot/plugin operation or Mac stack startup occurred.

## Rollback

The server rollback's read-only guard check passed; actual rollback was not run:

```sh
ssh fayaalink 'sudo -n python3 /srv/backups/epinews-logov2-b6nj-20261026/rollback.py --check'
ssh fayaalink 'sudo -n python3 /srv/backups/epinews-logov2-b6nj-20261026/rollback.py'
```

It guards against newer changes, restores the old seven-file theme and original
renderer/recovered UI, and recreates only those three services with six overlays.
It retains a recovery-image override rather than falling back to the stale PDF
UI image. Preserve live databases/content/spool/receipts/source.

Separately roll back `seharadar-reader` to prior version
`69a4d0b0-a1b0-40da-b4b2-1d0e3e18895f` using its deployment history or Wrangler's
version rollback. Look up the current reader route rather than reusing old route
IDs; preserve both Kanban exclusions. Recheck routes/assets/settings afterward.
