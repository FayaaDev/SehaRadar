# Ghost deployment and operator setup

**Production — 2026-10-15:** staff use `https://seharadar.com/ghost/`.
`https://epinews.fayaa92.sa` permanently redirects to the same path and query
on `seharadar.com`. Ghost and the integration use the canonical new origin;
staff must sign in again on the new domain. See
[domain cutover, scoped checks and rollback](FAYAALINK.md#production-domain--2026-10-15).

Ghost `/ghost/` is the sole editorial dashboard. Admin retirement is unconditional:
`/admin`, `/admin/` and every admin deep/asset link redirect to `/ghost/`, and story
PATCH/approve/reject endpoints return HTTP 410 in both modes. `frontend/` remains
archival source, not bundled in the UI image. Authenticated pipeline/configuration
controls remain in the [operator CLI](OPERATORS.md). Local retirement runtime
verification is pending for SehaRadar-kbs.6; old test-server retirement still requires
explicit user authorization. The authorized LIVE deployment and scoped checks below
do not establish full retirement acceptance.

**Local public-news checkpoint — 2026-10-14, before LIVE cutover:** public news after human publication
in Ghost is locally deployed and accepted, alongside weekly inclusion under the
existing eligibility rules. Drafts, scheduled posts and staff workspace/data/previews
stay private. Local Manfath theme/content are preserved; worker remains Created/held
and the old test-server deployment was unchanged at this checkpoint. Historical newsletter-only evidence and pending full
admin-retirement acceptance are separate from the scoped acceptance below.

### Local public-news acceptance — 2026-10-14

- Built Ghost route-boundary tests and local read-only HTTP checks passed three-tab navigation, news access and staff/API privacy.
- Isolated real Ghost using both Edition and a copy of active `manfath-newsroom` passed 16 full public article URLs across two native news pages with chronological publication dates; weekly/draft/scheduled exclusion and private URLs; private staff/data/preview with native login; internal-tag privacy; latest root/archive with five issues; and image upload with canonical origin and 50MiB rejection.
- Desktop/mobile inspection at 1440/390px covered active-theme populated news/root/archive/article and the normal empty root without overflow. Mobile menu exposed all three links.
- A fresh general finish reviewer substituted for the unavailable named UI reviewer. Disposition: **SHIP**, scoped to this public-news change.

This docs follow-up records supplied acceptance evidence; it did not rerun full
smoke ingestion or backend tests. These results do not establish full admin-retirement
acceptance, remote rollout, live-provider generation or SMTP delivery.

### Authorized LIVE Ghost deployment — 2026-10-14

At this checkpoint, production was deployed at `https://epinews.fayaa92.sa`,
separately from `/opt/seharadar-test`; the current canonical origin is above.
The coordinated migration preserved Ghost's one published post and one draft Page,
existing owner, **Newsroom publisher** integration, active Manfath theme and logo.
MySQL/content are paired under `/srv/data/epinews/{mysql,ghost-content}`; backup is
`/srv/backups/epinews-migration-20261014-180727`. Server worker startup was explicitly
authorized after checks with draft-first, approval and publishing true; assessment
remains disabled. Local worker stays held and local app writers are stopped.

Live integration read, native owner login/editor read/private workspace (200),
external HTTP privacy/three tabs/retired 410, canonical media and 1440/390px layouts
without overflow passed; repeated remote database/service-recreation preflight
passed. [Full deployment evidence](FAYAALINK.md#authorized-live-deployment--2026-10-14)
records local backend 241 tests (two skipped), Ghost boundary and resumed synthetic
smoke, including final real-Ghost 2/2 and persistence. No live generated article
has been delivered. Final checks confirmed all 49 existing non-Caddy containers
retained IDs/start times and stayed running, with AiNews/EpiNews health 200.
Initial discovery baselined 483 URLs from 18 sources; the preserved UN News — Health
feed returns 404 and needs a source-config follow-up. This is
scoped deployment evidence, not blanket admin-retirement acceptance or closure of
old test-server issues.

## Current testing policy

All new-feature automated, manual, browser and layout testing must use only the isolated `epinews-smoke` Docker project: public/Ghost/API origin `http://localhost:19080`, ChangeDetection `http://localhost:19500`. Run Compose commands from the repository root with `-p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml`; use its separate images and volumes.

Keep the entire normal local `epinews` stack stopped. Do not start, rebuild or recreate its services unless the user explicitly overrides this policy. Setup, maintenance and recovery instructions below are not permission to start the normal stack for testing. Historical records remain historical; the separately authorized LIVE deployment is separate, and any deployment requires a user request.

## Pins and installation

Ghost `6.67.0-alpine` uses MySQL `8.4.8` (MySQL 8, not MariaDB). Both are exact version tags. Ghost theme support is `>=5.0.0`. Edition commit `ea97608b985137e8439e96776a57328702e5b81b` includes actual compiled CSS/JS; the Docker `edition` stage downloads its SHA-256-verified archive and applies `deployment/edition/adapt.py`. Its original MIT license and Ghost Foundation attribution remain installed. No npm build or untracked manual upload is required.

Each Ghost startup copies packaged `edition-epinews-ea97608` and `epinews` into the corresponding `ghost_content/themes/` directories, including existing volumes, and applies the legacy/weekly overlays before delegating to the official entrypoint. The official entrypoint starts Ghost as its `node` user. Images and stored settings are preserved; active-theme selection is unchanged. These package-owned files are managed: change versioned sources, rebuild and recreate Ghost rather than editing the running copy. A new upstream pin should use a new theme directory and be explicitly activated after validation.

## Initial owner and theme settings

1. Set a nonempty `APP_TOKEN`, independent database passwords, the canonical `GHOST_PUBLIC_URL`, and transactional SMTP in private deployment configuration. Keep `GHOST_PUBLISHING_ENABLED=false`. Validate with `docker compose config --quiet`; do not print interpolated Compose configuration.
2. Build/start the stack. Visit `/ghost/` through the canonical public origin. Create the initial owner account manually using a real mailbox and strong password. Do this before opening public access to an unclaimed installation. Compose disables staff device verification through `security__staffDeviceVerification=false`, so staff login uses email/password without requiring SMTP.
3. For a new installation, explicitly choose the installed `edition-epinews-ea97608` or `epinews` theme in **Settings → Design & branding → Change theme → Installed**. Preserve an existing installation's active theme; the restored local installation retains `manfath-newsroom`. Activation is a persisted MySQL setting. Public routing/navigation overlays must support these themes without switching the active theme.
4. In **Settings → General → Publication language**, enter `ar`. This is Ghost's supported persisted `locale` setting, not an invented environment variable. Set an Arabic title, description, author names and tag names. The approved navigation partial must render exactly «اخبار» (`/news/`), «النشرة الوبائية الاسبوعية» (`/`) and «النشرات السابقة» (`/tag/weekly-newsletter/`) in that order; stored navigation does not add extra public tabs. Remove signup/signin links from stored navigation as well.
5. In **Settings → Membership → Access**, set **Nobody** / disable member signup (`members_signup_access=none`). Turn Portal's signup button off, disable comments, and do not configure paid tiers or newsletter sending. The image also disables Portal loading (`portal.url=false`); the theme removes membership forms, account/signin links, paywall upsells and member discussions. Managed posts use public visibility. Custom content/code injection must not reintroduce membership UI.
6. In theme design settings, use **Modern sans-serif** for title/body, **Text-only** feed for text-only generated stories, Arabic feed title `آخر الأخبار` and featured title `أخبار مختارة`. These are packaged defaults; existing persisted custom values may need changing manually. Edition's other feed/cover options remain available. Thmanyah Sans is copied from the repository's local font assets; no remote Arabic font fetch is needed.
7. In **Settings → Advanced → Integrations**, add a dedicated custom integration named **EpiNews publisher**. Copy its **Admin API key** (`id:secret`, not Content API key) into private `GHOST_ADMIN_API_KEY`. Do not put it into browser assets, the database URL, screenshots, logs or commits. EpiNews calls `http://ghost:2368`; the external origin remains the public reader URL. Existing integrations retain their identity and key; no recreation is needed for the branding change.
8. Check `/news/`, `/`, `/tag/weekly-newsletter/`, `/ghost/`, the active theme's font assets and `/health`. Verify news ordering and weekly-post exclusion, three-tab order and public individual-news URLs after human publication in Ghost. Draft/scheduled post URLs and unknown public URLs must return 404; retired staff workspace/data/preview requests must return 410 regardless of login. The weekly archive may return 404 when no issues are published. Verify `/admin`, `/admin/`, deep and asset links redirect to `/ghost/` rather than serving archived files. An unauthenticated `/api/stories` must return 401. Confirm staff email delivery before relying on login recovery.
9. During an authorized activation, set `GHOST_PUBLISHING_ENABLED=true` and opt in to `EPINEWS_GHOST_ONLY=true` for automatic draft intent; retain `EPINEWS_REQUIRE_APPROVAL=true`. Recreate backend/worker to apply environment changes only when worker startup is authorized. The first enabled startup records the activation boundary; later generation becomes eligible. Delivery can remain pending until Ghost/key configuration works. Mode changes do not reset existing intent or backfill history.

The underlying theme identity and RTL reading layout must remain. Public routing/navigation overlays must add the news feed and public published-article access while preserving the latest weekly root's empty/error states and native archive pagination. Search remains blocked. The theme descriptions below record the historical underlying packaged design, not runtime acceptance of the approved public-news routes.

## Historical SehaRadar brand theme — installation, settings and ZIP

This package/design record predates the EpiNews rename and newsletter-only overlay.
Its old package names and individual-news layouts are historical. Use the current
installed names/settings above and preserve the active theme; public routes follow
the current approved access table below.

The `seharadar-newsroom` public-health brand theme is built from the pinned Arabic Edition adaptation using `deployment/seharadar/`. The Ghost image includes both themes: Edition remains at `/opt/edition-newsroom-ea97608`, and SehaRadar is packaged at `/opt/seharadar-newsroom` with an upload-ready `/opt/seharadar-newsroom.zip`. Startup installs both into their managed `ghost_content/themes/` directories, including existing volumes, without changing the active theme. Update the versioned sources and rebuild/recreate Ghost rather than editing the running theme directory.

In Ghost **Settings → Design & branding → Change theme → Installed**, explicitly activate **seharadar-newsroom**. Activation persists in MySQL through service recreation. To return to Edition, activate **edition-newsroom-ea97608** in the same screen. Theme activation is separate from EpiNews's publication activation boundary.

Keep publication language `ar`, an Arabic site title/description, author/tag names, and membership disabled as above. The description supplies the homepage introduction; the large site-title heading is omitted. One horizontal lead shows the newest published Ghost featured article (latest published fallback), followed by compact thumbnail rows under «آخر الأخبار» and its full-width divider. The lead stacks on mobile; no slider is used. Lead duplication is omitted only within the first-page feed, preserving Ghost pagination boundaries and chronological data completeness. Configure primary navigation for the header and secondary navigation for the light footer. SehaRadar uses local Thmanyah fonts and the palette/layout in `DESIGN.md`. Set the site title to «رادار صحة» and an Arabic public-health description, which becomes the homepage introduction. Without a Ghost site logo, the header and footer show the bundled provisional radar logo beside the site title; uploading a final logo in Ghost Design replaces it. Light and dark colour schemes follow each reader's device setting. The footer links to <https://x.com/SehaRadar>.

SehaRadar removes unused `title_font`, `body_font`, `navigation_layout`, `publication_cover_style`, `feed_layout`, `show_featured_posts` and `featured_title` selectors. Feed title and article options remain available. Images render independently of existing persisted Text-only/featured-strip settings; no settings migration is required. Real `feature_image` is used in lead/feed/article media. Legacy image-less articles show the neutral bundled radar mark, not a guessed article picture. Edition's settings and templates remain available when Edition is active. SehaRadar retains native pagination, full article/tag/author/static-page/404 views and source attribution, with no membership UI.

After rebuilding the Ghost image and recreating the Ghost service from it, export the packaged ZIP from the project root:

```sh
docker compose cp ghost:/opt/seharadar-newsroom.zip ./seharadar-newsroom.zip
```

Alternatively, build and extract without starting Ghost or attaching runtime volumes:

```sh
docker compose build ghost
docker create --name newsroom-seharadar-export newsroom-ghost:local
docker cp newsroom-seharadar-export:/opt/seharadar-newsroom.zip ./seharadar-newsroom.zip
docker rm newsroom-seharadar-export
```

The ZIP can be uploaded through Ghost's theme installation screen, then explicitly activated. The local generated package is `seharadar-newsroom.zip` (gitignored; rebuild from the versioned sources).

### Manfath verification — 2026-10-05 (historical, before the SehaRadar rebrand)

This record predates the rename; the check script is now `tests/newsletter/check_seharadar_theme.py` and has not yet been rerun against a real Ghost for SehaRadar.

Verified with isolated `newsroom-manfath-check` Ghost 6.22.0/MySQL 8.4.8 resources and loopback port 19682, using disposable credentials and clearly labeled synthetic articles. Existing deployments were not recreated or activated by this check.

- Ghost image build compiled both themes and passed GScan's 157 rules for each. Ghost accepted the packaged ZIP through its actual theme-upload API and activated Manfath. Edition remained installed.
- `tests/newsletter/check_manfath_theme.py` checked empty home, bundled logo and configured-logo override, home/article/tag/author/static-page/pagination/404 routes, Arabic locale, and local font/image delivery. Ghost recreation retained theme activation, locale, all 12 fixture posts, and a content-volume marker.
- Browser checks at 1440px and 390px covered all reader routes, including an optional feature image. Thmanyah loaded and document width stayed within the viewport; 1872px home also passed. Long Arabic titles and Latin source URLs wrapped. Mobile menu opened/closed with three visible links and updated expanded state; Arabic Ghost search returned matching fixtures. Keyboard Tab showed a 3px focus outline and the skip link focused content. Native pagination worked with scripts disabled.
- Fixed the inherited slider's offscreen live-region RTL overflow and mobile control/title overlap; controls have separate 44px targets and Arabic labels. Final independent visual review returned **ship** across 18 captures in `.uizze/review/manfath/`. A general reviewer/documenter provided the skill roles because named UIZZE agents were unavailable. Detector advisories compare the public palette/type against editorial frontmatter; Manfath's separate approved system is documented in `DESIGN.md`.
- Compose configuration, JavaScript/shell syntax, ZIP integrity and `git diff --check` passed. These theme checks do not establish SMTP, live-provider generation or publication-outbox behavior.

The historical runner used `http://localhost:19682` and a separate project. It is
not the current new-feature testing workflow. Perform theme builds, uploads,
desktop/mobile inspection and recreation checks only in `epinews-smoke`, using
the [current test commands](../README.md#tests) and `http://localhost:19080`.

## Transactional account email decision

Use authenticated external SMTP for Ghost staff invitations and password recovery. Configure `GHOST_MAIL_FROM`, `GHOST_SMTP_HOST`, `GHOST_SMTP_PORT`, `GHOST_SMTP_SECURE`, `GHOST_SMTP_USER`, and `GHOST_SMTP_PASSWORD`. Use a provider-verified sender and its required DNS records. Port 587 defaults to STARTTLS; port 465 normally needs `GHOST_SMTP_SECURE=true`.

The sample loopback SMTP host intentionally provides no delivery service. For isolated tests, use a mail-capture service on the test network. Do not describe fresh-container health or successful API integration authentication as proof that account emails work. SMTP here does **not** enable EpiNews newsletter delivery, Mailgun bulk sending, public membership or subscriber management.

## Routes and trusted origin

**Reader staging/logging update — 2026-10-21:** Content API access and the independent
reader have been exercised in isolated smoke/approved edge staging, not production.
See [`../CF.MD`](../CF.MD) for exact results and blocked capacity acceptance; the
phase-1 source-only wording below describes the earlier checkpoint.
Ghost uses `logging__level=warn` plus versioned middleware that redacts query-key
values in logged request URLs while preserving `req.query` for native validation.
Nginx uses a server-scoped query-free access logger; Content API locations alone
disable native error logging because upstream diagnostics expose full URLs.
Status diagnostics remain in redacted access logs; other error logs remain active.
Workers observability uses `redact_query_string: true`. Any approved production
overlay must persist these settings and middleware/config mounts, plus separately
verified origin Tunnel/Caddy routing and trusted canonical host/protocol forwarding.
Do not infer live-edge login or actual 50 MiB upload acceptance from proxy tests or
the confirmed nginx `50m` / edge-plan 100 MB limits.

The table records the source contract. **Content API phase 1 is source-only,
not deployed (2026-10-21, `SehaRadar-8siq`, `CF.MD`).** Local public-news
acceptance is recorded above; full admin-retirement acceptance remains pending.

| Path | Target |
| --- | --- |
| `/admin`, `/admin/`, `/admin/…` | Redirect to `/ghost/`, including every legacy deep/asset link; no archived admin files served |
| `/api/…`, `/health` | Existing backend; bearer auth on operator API; `/health` unauthenticated |
| `PATCH /api/stories/{id}`, `POST /api/stories/{id}/approve`, `POST /api/stories/{id}/reject` | Retired unconditionally with HTTP 410 in both modes; no editorial mutation |
| `/ghost/…` | Ghost dashboard/Admin API; Ghost staff/integration authentication |
| `/ghost/staff-weekly/`, its data paths, `/ghost/staff-data/`, `/ghost/staff-preview/{slug}/`, `/api/staff/weekly` | Retired unconditionally with 410; no active workspace mounting |
| `/ghost/epinews-feedback/{postid}/` | GET/POST; native verified staff session and native post-edit authorization; saved managed drafts only; strict same-origin small JSON writes; private/no-store |
| `/ghost/api/content/…` and supported `/ghost/api/vN/content/…`, `/ghost/api/canary/content/…` equivalents | Public read-only Content API forwarded to native Ghost; reader-key validation and published-content semantics (source-only, not deployed) |
| `/` | Ghost latest published `weekly-newsletter` issue by `published_at desc`; empty/error states |
| `/news/` | First public tab «اخبار»: newest published Ghost posts excluding `weekly-newsletter`, by publication date then most recent Ghost update on that date |
| `/weekly-newsletter/` | 302 to `/`; no Ghost landing Page required |
| `/tag/weekly-newsletter/`, `/tag/weekly-newsletter/page/N/` | Published weekly archive including latest and native pagination; can be 404 when empty |
| Published weekly issue URLs | Public only for published posts with the public `weekly-newsletter` tag |
| Published individual news URLs | Public after human publication in Ghost; weekly inclusion retains existing eligibility rules |
| Draft/scheduled post URLs, other tag/author/listing routes, RSS (including newsletter RSS), sitemap, search, preview tokens, short URLs, AMP | 404 at the Ghost access middleware |
| `/assets/…`, `/public/…`, `/content/images/…`, `/content/media/…`, `/content/files/…`, `/favicon.ico` | Public shared assets/media; not a private attachment store |
| `POST /api/stories/{id}/social` | Retired individual sends/resends, HTTP 410; worker sends nothing |

Nginx derives forwarded host and protocol from validated `GHOST_PUBLIC_URL`, never incoming forwarding headers. Include the public port for local testing. A TLS edge must restrict accepted hostnames, redirect HTTP to HTTPS, and proxy to the loopback UI listener. Ghost upload limit is 50 MiB; EpiNews requests remain 128 KiB. Admin CSP is not imposed on Ghost's inline scripts, Admin application or search assets. Do not add a server-wide restrictive CSP without checking Ghost.

Internal Ghost tags are **no longer considered private**, as approved in `CF.MD`: Content API includes, tag listings and filters may expose values or membership. Existing managed themes omit these tags for presentation; the reader may likewise omit undisplayed tags. Source nginx and Ghost middleware now forward Content API requests to native Ghost rather than denying them. Native key validation and published-content semantics remain authoritative; drafts, scheduled, unpublished and deleted posts remain unavailable publicly. Admin authentication, retired staff routes and the existing feeds/search/sitemap/member/preview restrictions remain. Opening Content API does not enable Ghost search UI. Keep Ghost's port private on the Docker network. This policy supersedes historical tag-privacy and Content API denial records; **source-only, not deployed**. Deployment still requires separate approval and rebuilding/recreating affected Ghost/UI services from versioned sources, never editing installed volume themes.

Existing installations may still activate the legacy `manfath-newsroom` Edition derivative. `deployment/legacy-privacy-v1.cjs` is an idempotent startup compatibility overlay for that persisted theme only: it replaces native post/body class helper uses and adds two namespaced public-safe partials sourced from bundled Edition. It retains the installed theme, custom edits, CSS, fonts, provenance and active-theme setting; it does not copy SehaRadar over Manfath. Unsupported helper arguments or conflicting partials fail startup instead of silently retaining a leak or overwriting custom content. Back up the original theme ZIP/hash manifest before rollout. Recreating Ghost reapplies the versioned overlay to the existing volume; rolling back only the image does not restore modified templates, so recover the original theme from the coherent content backup if a full rollback is authorized.

Historically, startup installed newsletter templates/archive styling into Manfath,
then `install-weekly-access-v1.cjs` installed the versioned Ghost access middleware,
root/post templates and fixed two-tab navigation into `edition-epinews-ea97608`,
`epinews` and `manfath-newsroom`. The locally deployed update adds `/news/`, public
published-news URLs and three-tab navigation, preserving active-theme selection
and identity.
The Ghost middleware runs before API/frontend routers; nginx proxies Ghost APIs
and staff data. Both layers retain their other boundaries. Update versioned sources
and rebuild/recreate Ghost/UI; do not patch installed themes or Ghost code manually.

`deployment/legacy-branding-v1.cjs` replaces the legacy theme's visible footer with EpiWeeks, removes its former TikTok link, and supplies the approved circular logo for missing-image/logo fallbacks. Startup reapplies this overlay without replacing the layout or Ghost's uploaded publication logo. Unknown template anchors fail before template writes. Back up the installed theme before rollout; restoring the old image alone does not undo persisted template edits. Check replacement, idempotency and conflict protection using the smoke Ghost image with `docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml run --rm --no-deps --entrypoint node -v "$PWD/tests/newsletter:/checks:ro" ghost /checks/check_legacy_branding.cjs`.

Ghost and backend upstream names resolve at request time through Docker's embedded DNS (`127.0.0.11`), cached for five seconds. Variable-based `proxy_pass` targets have no URI suffix, preserving the original request path and query. After service recreation changes an IP, nginx refreshes it without a reload or restart. Brief 502 responses are still possible while the upstream starts or the cached address expires. `/health` checks only backend/PostgreSQL: a 200 does not prove Ghost is reachable; check `/` or a published article separately.

Backend/worker also receive `GHOST_PUBLIC_URL`: their direct internal Admin API requests must derive `X-Forwarded-Proto` and canonical host from this trusted configuration. Ghost 6.22 redirects authenticated HTTP requests when the configured public origin is HTTPS. Keep authenticated redirect-following disabled; passing the canonical headers prevents the redirect rather than forwarding credentials to another destination. The Ghost health check supplies the configured protocol for the same reason.

## Publication and recovery

PostgreSQL persists `publication_activated_at` once at the first enabled backend/worker initialization. Existing stories are not enqueued. Editing a historical story never enrolls it. After activation, new stories stay eligible even when credentials are missing, Ghost is offline, or publishing is temporarily disabled. Disabling stops synchronization, not eligibility, and does not remove public Ghost posts. Re-enabling resumes queued work; it does not reset the activation boundary or backfill the earlier archive.

With opt-in `EPINEWS_GHOST_ONLY=true`, every newly activation-eligible story receives explicit `ghost_status='draft'` intent atomically with story/job completion under activation lock and claim fencing, regardless of `EPINEWS_REQUIRE_APPROVAL`. Local pending review state records the original snapshot, not a Ghost review queue or human approval. Initial Jev context waits at most five minutes from outbox creation; disabled, failed or expired assessment uses an unavailable marker. Deferral releases the claim so other deliveries proceed. Context freezes before the first write and describes only the original snapshot; internal identity/assessment tags must remain absent from public output. The story topic is appended as a public tag. Editors edit, publish, schedule or discard only in Ghost. Under the approved contract, human publication releases individual news publicly and approves it for weekly inclusion under the existing eligibility rules; drafts and scheduled posts remain private.

`EPINEWS_GHOST_ONLY=false` retains legacy generation policy, not an editorial UI. With `EPINEWS_REQUIRE_APPROVAL=true`, new snapshots stay pending without automatic delivery intent; retired approval endpoints cannot release them. With approval false, legacy direct-publication intent remains. The public-news change does not authorize disabling approval or changing generation mode. Do not disable approval as a draft-first shortcut or convert existing intent on a mode change. Historical migration requires a fresh inventory and explicitly approved IDs through the scoped operator procedure.

Each completed news week gets one initial newsletter **draft** tagged «النشرة الأسبوعية» (`weekly-newsletter`), automatically or through operator `digest-prepare`. Only delivered managed identities confirmed currently published in Ghost qualify; draft/scheduled/deleted/unmanaged/unconfirmed posts are excluded and failed reads fail closed. Original source date, otherwise generation date in `EPINEWS_TIMEZONE`, determines the news week, not Ghost publication date. Freeze all current edited titles, complete HTML-to-text bodies, canonical Ghost URLs and original-snapshot advisory context before selection. All qualifying full article text is included deterministically; only model highlights are capped at 40 input stories. Missing LLM configuration uses a generic deterministic intro and first five highlights without invented facts; configured provider errors fail preparation. Generated links point to original sources. Complete or remove medical-fact/advice placeholders in Ghost, then publish the issue for readers.

Approved public navigation is fixed in order to «اخبار» at `/news/`, «النشرة الوبائية الاسبوعية» at `/` and «النشرات السابقة» at `/tag/weekly-newsletter/`. News lists newest published non-weekly Ghost posts by publication date then most recent Ghost update on that date. Root still selects the latest published issue, not necessarily the current epidemiological week. The unchanged archive lists all published issues, including latest, with individual issue links and pagination. `/weekly-newsletter/` redirects to root; preserve existing Page records but no Page setup is required. Draft/scheduled posts and the staff workspace remain private. Native feeds including `/tag/weekly-newsletter/rss/` remain blocked, so external RSS campaigns are not presently supported.

### Staff review and owned issue refresh

The weekly staff workspace and its data/preview routes are retired with 410. Open delivered drafts in native Ghost instead. The versioned coverage panel appears only on saved managed draft posts with native edit permission; shared votes are persisted in PostgreSQL and never mutate Ghost content. `feedback-bridge-v1.cjs` mounts independently before the public boundary; `install-feedback-v1.cjs` checks Ghost 6.67.0 and unique HTML/middleware anchors before installing readable JS/CSS and a single HTML reference. No minified bundles are patched. Every Ghost upgrade requires session/authorization, selector and real-browser regression checks. Ghost reads `APP_TOKEN` from private `.env.local` for internal backend forwarding; it must match the backend token.

**Isolated feedback acceptance — 2026-10-15:** Ghost 6.67.0 installed source was
inspected before coding. Bridge/installer JS checks, real native-session role and
ownership checks, CSRF/method/payload boundaries, shared vote change/clear/history,
no Ghost post mutation and retired 410 passed. Browser checks passed keyboard,
dirty prose/status preservation, failed-save retry, session expiry/recovery,
stale SPA cancellation, saved/unmanaged/unsaved/Page eligibility and
publish/schedule/delete transitions. Full backend suite ran 268 tests (266 passed,
two real-Ghost suite fixtures skipped); the added retirement regression passed
separately. Actual bridge and delivery checks used real Ghost regardless of those
skips. A real vote supplied frozen examples to a synthetic assessment provider:
coverage rejection created no Ghost post; clear/new assessment delivered a real
draft. Feedback history/state survived PostgreSQL/MySQL/Ghost/backend/UI
recreation. Current-source renderer checks and read-only smoke public routing
passed. This checkpoint does not verify production providers or authorize rollout.

Fresh review superseded the initial finish inspection: delayed-response focus
theft and hidden initial loading were reproduced and corrected. Focus recovery
now respects deliberate focus/pointer moves, including movement followed by blur.
The GET-only `/ghost/epinews-feedback/{postid}/eligibility/` preflight verifies
native session/edit authorization and managed-draft identity before exposing the
panel; the following vote GET has visible loading and disabled controls. It adds
one read per attachment and never infers a vote from eligibility. Unknown
eligibility stays hidden; unmanaged posts and Pages never expose controls.

Corrective verification passed delayed success/failure/background response typing
and focus preservation, deliberate move/blur, real eligibility/loading and the full
native browser checks above. Current-source staff/backend tests: 13 passed. The
smoke backend image was refreshed to include the main thread's newer operator
override semantics after a stale-image test mismatch was diagnosed. The detector
reported only the existing documented native focus-color advisory.

Fresh review handoff: `.uizze/review/feedback-{1440,390}.png` and
`.uizze/review/feedback-loading-{1440,390}.png`. All four captures were opened and
inspected. An independent general reviewer substituted for the unavailable named
UI reviewer and returned SHIP for both corrective findings (focus preservation and
visible loading). Final backend suite: 272 tests, 270 passed and two skipped.
SehaRadar-61s is closed; this scoped acceptance does not authorize rollout.

With the worker running and Ghost publishing enabled/configured, owned issues refresh hourly, including older published issues, even when `NEWSLETTER_WEEKDAY` is empty. A refresh re-reads the stored source-news week and replaces only the section between `<!--epinews-articles-begin-->` and `<!--epinews-articles-end-->` in the native HTML card. Title, URL, draft/scheduled/published status, surrounding human content and other native editor nodes are preserved. Highlights are not regenerated. Manual `digest-prepare` refreshes/resumes the last completed week. Delivered legacy issues lacking ownership markers are not automatically overwritten.

Each update persists frozen `pending_update` inputs/section/revision before PUT; confirmed inputs/revision advance only after acknowledgement. Ghost's `updated_at` guard protects concurrent edits, including its second-precision clock. A definitive HTTP 409 is a proven non-write: a later retry can rebase the same frozen section onto newly read human content. An uncertain PUT only reconciles the pending revision; it never resends automatically. Edited/missing/duplicated markers, changed native ownership cards or unconfirmed revisions block recovery. Never clear uncertainty barriers or create a replacement issue. Keep human additions outside the marked section.

Repeat all access and revision checks only in `epinews-smoke` using [README test commands](../README.md#public-access-and-weekly-revisions): `check_weekly_access.cjs` in the smoke Ghost image (`epinews-smoke-ghost:local`), read-only `check_weekly_http.py` explicitly targeting `http://localhost:19080`, and `check_digest_revision.py run`/`verify` through the smoke Compose project/files above. Manual staff, browser and desktop/mobile layout checks also target `http://localhost:19080`; keep the entire normal local stack stopped. Historical article-denial/two-tab assertions are superseded by the local public-news acceptance above. Revision/recovery checks remain separate from public-news access/layout acceptance. Local deployment is not proof of remote migration, live providers or SMTP delivery.

Generation and initial delivery are independent. Do not retry model generation to fix delivery. EpiNews automatically creates newly eligible individual articles once and never updates them after handoff; only the explicitly owned weekly issue section refreshes. Ghost is the sole article editor: edit headlines, bodies, tags, source citations, dates and publication state there. Initial attribution and capture time come from captured source records, not model claims. Source citations are ordinary editable Ghost content.

New initial deliveries attempt an optional feature illustration using `IMAGE_MODEL` (default `gpt-image-2`) and `IMAGE_BASE_URL` (default `https://api.openai.com/v1`). An empty `IMAGE_API_KEY` falls back to `LLM_API_KEY` only for the same provider host; both stay server-side. Generation requests one landscape image and accepts bounded inline base64 PNG/JPEG/WebP only, never provider-returned image URLs. Saved image bytes and uploaded URLs live in the PostgreSQL outbox; uploaded files live in Ghost content. Missing or expired credentials and generation failures deliver without a picture; upload errors retry delivery without regenerating article text. Ordinary retries reuse saved images; an ambiguous upload can leave an orphan file. Articles with an illustration include an AI-illustration caption and alt text. After handoff, replace images in Ghost; EpiNews never overwrites them or backfills historical articles.

Authenticated operator inspection retains read-only generation snapshots, not the current Ghost article. Ghost edits are not synchronized back. Story PATCH/approve/reject return 410 unconditionally in both modes. When the story response supplies `ghost_post_id`, open `/ghost/#/editor/post/{ghost_post_id}`; otherwise locate the article at `/ghost/#/posts/`. Confirmed delivery records initial handoff, not whether Ghost still publishes the article or its current text. Ghost staff authentication is separate from the operator token.

Use operator `status`, `stories` and `story STORY_ID` to inspect authenticated publication configuration, counts, activation timestamp and per-story status/error/link. Pending work waits for configuration; failed work retries with backoff. Operator `publication-retry STORY_ID` uses authenticated `POST /api/stories/{id}/publication/retry` to schedule reconciliation without generating another story or force-creating a post.

An uncertain remote write is not permission to create another post. PostgreSQL retains `integration_id`, `sent_revision` and the `mutation_pending` barrier. Ghost 6.22 generates its own post UUID and strips imported HTML comments, so reconciliation uses persisted **internal tags**:

- Identity: name `#newsroom-<integration_id>`, slug `newsroom-<integration_id>`.
- Sent revision: name `#newsroom-<integration_id>-r<sent_revision>`, with the corresponding slug without `#`.

Both tags must have `visibility=internal`. Reconciliation requires exactly one matching post, whose ID must match the stored `ghost_id` when present. An uncertain initial creation requires the expected revision tag and no other revision tag under that identity. Draft-origin handoff can be acknowledged when Ghost reports draft, scheduled or published; legacy public intent requires published status. Missing proof leaves initial delivery blocked; retry only rechecks and never repeats the create. These markers prove delivery; they do not track later Ghost edits. Do not remove, rename or manually fabricate them.

Previously confirmed handoff is terminal. Legacy pending or uncertain updates reconcile the existing identity without applying their queued content. A matching post retires that work even if staff changed its content, revision tags or publication state; an unproven newer revision is not recorded as delivered. A missing or mismatched identity cannot trigger a replacement create. Existing Ghost content is never overwritten to repair delivery state. Before intervening:

1. Disable publishing and stop worker publication activity. Back up coordinated PostgreSQL, MySQL and Ghost content before repair.
2. Inspect the recorded identity/revision, Ghost post ID and its internal identity/revision tags (Admin API responses must include `tags`). Do not infer identity from Ghost's UUID, an HTML comment, a similar headline or article slug.
3. Restore a missing managed Ghost post/consistent backup where possible, preserving its identity and markers. Retry reconciliation after restoration.
4. If the outcome cannot be proven, keep the story blocked for explicit operator reconciliation. Do not clear `mutation_pending`, delete outbox rows, alter the activation boundary, blindly create a replacement, or repeatedly click generation retry. There is no automatic force-create escape hatch.

Rotate compromised integration keys in Ghost and private configuration together, then recreate backend/worker. MySQL/PostgreSQL environment password changes do not rotate existing stored database accounts; update the accounts interactively as well. Never delete volumes to rotate credentials.

## Backups and acceptance

Follow the coordinated backup/restore commands in the root README. Preserve all four named volumes: PostgreSQL, CD, Ghost MySQL and Ghost content. MySQL contains theme activation, publication settings, accounts and integration records; content contains uploaded media and installed theme files. PostgreSQL contains the activation boundary and outbox identities. Restore them together with writers stopped, then inspect with publishing disabled.

Validate upgrades and all new features only in `epinews-smoke`, using the smoke Compose project/files above, its separate images/volumes and `http://localhost:19080` (CD `http://localhost:19500`). Keep the entire normal local stack stopped. Required runtime checks: authenticated MySQL and Ghost health; Edition activation survives recreation; uploaded media survives recreation; public home/article/tag/pagination/empty states at desktop/mobile; long Arabic headings and Latin URLs; keyboard focus and menu controls; `/admin`, `/admin/` and all deep/asset redirects to `/ghost/`; no bundled frontend assets; authenticated story PATCH/approve/reject HTTP 410 in both modes; retained operator authentication/recovery; Ghost staff login/editing/uploads; API health; rejection of spoofed forwarded origins; safe ambiguous-write recovery. Full local retirement runtime verification remains pending; the authorized LIVE rollout above does not complete that gate or old test-server retirement. Never apply smoke overrides or `down -v` to the normal project.

### Deployment verification — 2026-10-04 (historical, before admin retirement)

Verified using separate `newsroom-ghost-check` containers, disposable credentials, volumes and loopback port 19681. No normal-stack recreation or deployment secrets were used.

- Compose configuration and `git diff --check` passed. Ghost/UI images built successfully; every theme template compiled, and Ghost's GScan passed all 157 checked rules during the image build.
- MySQL 8.4.8 and Ghost 6.22.0 became healthy. Ghost accepted owner setup, `locale=ar`, `members_signup_access=none`, and activation of the installed Edition adaptation through its supported Admin API.
- Empty-state HTML and 12 synthetic Arabic posts exercised home, article, tag and native second-page routes. Actual browser inspection at 1440px/390px covered home and article; mobile tag/pagination were also inspected. Local font loaded, mixed-script links wrapped, no horizontal overflow appeared, menu opened, and keyboard skip-link focus had a visible 2px outline. Seeded Portal navigation is hidden until removed from Ghost settings.
- Forced recreation of the isolated MySQL/Ghost/nginx services retained Arabic settings, activated theme, all fixture articles and a content-volume marker served from `/content/images/`.
- Public/Ghost/admin/assets routes returned 200. Restrictive EpiNews CSP was present only on admin responses. Spoofed host/forwarded headers did not change Ghost's canonical public URL. Generated nginx configuration passed `nginx -t` for an HTTPS origin with a nondefault port.
- Ghost with an HTTPS origin returned 301 for an internal site-info request without forwarded protocol, and 200 with `X-Forwarded-Proto: https`; its source confirms the same redirect middleware follows private API authentication. Backend canonical-header integration belongs to the publication implementation's verification.

Visual finish review ran inline because this tool session had no subagent facility. Corrected the observed mobile control overlap, seeded signup link, and transparent paginated masthead; targeted confirmation passed. The detector's font/color advisories refer to the editorial palette; public Edition's separate local font and ink are explicitly documented in DESIGN.md. These checks do not verify SMTP delivery, live-provider generation, backend authentication or publication-outbox end-to-end behavior.

### DNS recovery regression — SehaRadar-6ve.7 (historical, before admin retirement)

Targeted check against the retained `newsroom-smoke` stack, with no smoke runner active:

- Before the fix, forced Ghost recreation changed its address from `172.18.0.8` to `172.18.0.11`. Ghost was healthy, but public requests remained 502 while `/health` returned 200.
- Rebuilt/recreated only the smoke UI to install the new config. Then forced another Ghost IP change, `172.18.0.11` to `172.18.0.10`, with nginx untouched. Home and an existing published article returned 200 within 0.65 seconds of the Ghost health wait completing. Nginx container ID, start time and master/worker PIDs were identical before and after.
- Public, Ghost Admin, RSS with a query string, backend health, authenticated API and admin assets passed. Unauthenticated API remained 401, restrictive CSP remained admin-only, and spoofed host/protocol headers did not change the canonical URL. `nginx -t`, Compose validation and `git diff --check` passed.

To repeat, first warm the public route and record nginx's container ID, start time and process IDs. Stop/remove **only the smoke Ghost container**, temporarily reserve its previous address with a disposable container on `newsroom-smoke_default`, and recreate Ghost with `--no-deps --wait`. Confirm its IP actually changed, then poll home and an existing article for up to 20 seconds after Ghost is healthy; compare nginx's recorded identity/process IDs. Remove the address-holder container afterward. No nginx reload/restart may occur during that comparison. Retain the smoke services and all named volumes, and coordinate this interruption with the smoke-test owner rather than starting the entire smoke runner.
