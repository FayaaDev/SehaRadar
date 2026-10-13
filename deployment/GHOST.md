# Ghost deployment and operator setup

Ghost `/ghost/` is the sole editorial dashboard. Admin retirement is unconditional:
`/admin`, `/admin/` and every admin deep/asset link redirect to `/ghost/`, and story
PATCH/approve/reject endpoints return HTTP 410 in both modes. `frontend/` remains
archival source, not bundled in the UI image. Authenticated pipeline/configuration
controls remain in the [operator CLI](OPERATORS.md). Local retirement runtime
verification is pending for SehaRadar-kbs.6; final remote rollout requires explicit
user authorization. Historical verification below does not establish retirement acceptance.

## Pins and installation

Ghost `6.67.0-alpine` uses MySQL `8.4.8` (MySQL 8, not MariaDB). Both are exact version tags. Ghost theme support is `>=5.0.0`. Edition commit `ea97608b985137e8439e96776a57328702e5b81b` includes actual compiled CSS/JS; the Docker `edition` stage downloads its SHA-256-verified archive and applies `deployment/edition/adapt.py`. Its original MIT license and Ghost Foundation attribution remain installed. No npm build or untracked manual upload is required.

Each Ghost startup copies the packaged theme into `ghost_content/themes/edition-newsroom-ea97608`, including existing volumes, before delegating to the official entrypoint. The official entrypoint starts Ghost as its `node` user. Images, other themes and stored settings are preserved. This theme directory is managed: change the versioned overlay, rebuild, and recreate Ghost rather than editing the running copy. A new upstream pin should use a new theme directory and be explicitly activated after validation.

## Initial owner and theme settings

1. Set a nonempty `APP_TOKEN`, independent database passwords, the canonical `GHOST_PUBLIC_URL`, and transactional SMTP in private deployment configuration. Keep `GHOST_PUBLISHING_ENABLED=false`. Validate with `docker compose config --quiet`; do not print interpolated Compose configuration.
2. Build/start the stack. Visit `/ghost/` through the canonical public origin. Create the initial owner account manually using a real mailbox and strong password. Do this before opening public access to an unclaimed installation. Compose disables staff device verification through `security__staffDeviceVerification=false`, so staff login uses email/password without requiring SMTP.
3. In Ghost **Settings → Design & branding → Change theme → Installed**, activate `edition-newsroom-ea97608`. The Docker image installs it; activation is a one-time, persisted MySQL setting. If desired, upload the same packaged theme as a ZIP through Ghost, but do not substitute an unpinned marketplace download.
4. In **Settings → General → Publication language**, enter `ar`. This is Ghost's supported persisted `locale` setting, not an invented environment variable. Set an Arabic title, description, author names and tag names. Configure navigation labels such as `الرئيسية` and `عن الموقع`; remove signup/signin links from both navigation lists.
5. In **Settings → Membership → Access**, set **Nobody** / disable member signup (`members_signup_access=none`). Turn Portal's signup button off, disable comments, and do not configure paid tiers or newsletter sending. The image also disables Portal loading (`portal.url=false`); the theme removes membership forms, account/signin links, paywall upsells and member discussions. Managed posts use public visibility. Custom content/code injection must not reintroduce membership UI.
6. In theme design settings, use **Modern sans-serif** for title/body, **Text-only** feed for text-only generated stories, Arabic feed title `آخر الأخبار` and featured title `أخبار مختارة`. These are packaged defaults; existing persisted custom values may need changing manually. Edition's other feed/cover options remain available. Thmanyah Sans is copied from the repository's local font assets; no remote Arabic font fetch is needed.
7. In **Settings → Advanced → Integrations**, add a dedicated custom integration named **EpiNews publisher**. Copy its **Admin API key** (`id:secret`, not Content API key) into private `GHOST_ADMIN_API_KEY`. Do not put it into browser assets, the database URL, screenshots, logs or commits. EpiNews calls `http://ghost:2368`; the external origin remains the public reader URL. Existing integrations retain their identity and key; no recreation is needed for the branding change.
8. Check `/`, `/ghost/`, `/assets/fonts/thmanyahsans-Regular.woff2`, `/assets/fonts/thmanyahsans-Bold.woff2`, and `/health`. Verify `/admin`, `/admin/`, deep and asset links redirect to `/ghost/` rather than serving archived files. Public fonts are built directly from `docs/tham/`. An unknown public URL should show the Arabic recovery page. An unauthenticated `/api/stories` must return 401. Confirm staff email delivery before relying on login recovery.
9. During an authorized activation, set `GHOST_PUBLISHING_ENABLED=true` and opt in to `NEWSROOM_GHOST_ONLY=true` for automatic draft intent; retain `NEWSROOM_REQUIRE_APPROVAL=true`. Recreate backend/worker to apply environment changes only when worker startup is authorized. The first enabled startup records the activation boundary; later generation becomes eligible. Delivery can remain pending until Ghost/key configuration works. Mode changes do not reset existing intent or backfill history.

Theme layout intentionally preserves Edition's masthead, restrained rules, chronological feed, cover, featured articles and narrow reading column. RTL adapts navigation, metadata, previous/next controls and mixed-script article links. Native Arabic pagination works without JavaScript; empty lists say `ستظهر الأخبار هنا بعد نشرها.` Upstream Tiny Slider retains physical LTR offsets while article text is RTL.

## SehaRadar brand theme — installation, settings and ZIP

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

Repeat from the project root:

```sh
docker build --target ghost -t seharadar-ghost:check .
python3 tests/newsletter/check_seharadar_theme.py
```

The runner leaves the fixture site at `http://localhost:19682` for visual review. Remove only its isolated resources before rerunning or when finished:

```sh
python3 tests/newsletter/check_seharadar_theme.py --cleanup
```

## Transactional account email decision

Use authenticated external SMTP for Ghost staff invitations and password recovery. Configure `GHOST_MAIL_FROM`, `GHOST_SMTP_HOST`, `GHOST_SMTP_PORT`, `GHOST_SMTP_SECURE`, `GHOST_SMTP_USER`, and `GHOST_SMTP_PASSWORD`. Use a provider-verified sender and its required DNS records. Port 587 defaults to STARTTLS; port 465 normally needs `GHOST_SMTP_SECURE=true`.

The sample loopback SMTP host intentionally provides no delivery service. For isolated tests, use a mail-capture service on the test network. Do not describe fresh-container health or successful API integration authentication as proof that account emails work. SMTP here does **not** enable EpiNews newsletter delivery, Mailgun bulk sending, public membership or subscriber management.

## Routes and trusted origin

| Path | Target |
| --- | --- |
| `/admin`, `/admin/`, `/admin/…` | Redirect to `/ghost/`, including every legacy deep/asset link; no archived admin files served |
| `/api/…`, `/health` | Existing backend; bearer auth on API |
| `PATCH /api/stories/{id}`, `POST /api/stories/{id}/approve`, `POST /api/stories/{id}/reject` | Retired unconditionally with HTTP 410 in both modes; no editorial mutation |
| `/ghost/…` | Ghost dashboard/Admin API; Ghost staff/integration authentication |
| `/ghost/api/content`, `/ghost/api/content/…`, `/ghost/api/vN/content/…`, `/ghost/api/canary/content/…` | 404 at nginx, including normalized/encoded paths and case variants |
| `/`, `/assets/…`, `/content/…`, `/tag/…`, `/page/…`, article URLs, RSS | Ghost |

Nginx derives forwarded host and protocol from validated `GHOST_PUBLIC_URL`, never incoming forwarding headers. Include the public port for local testing. A TLS edge must restrict accepted hostnames, redirect HTTP to HTTPS, and proxy to the loopback UI listener. Ghost upload limit is 50 MiB; EpiNews requests remain 128 KiB. Admin CSP is not imposed on Ghost's inline scripts, Admin application or search assets. Do not add a server-wide restrictive CSP without checking Ghost.

Internal Ghost tags are **not a Content API privacy boundary**: includes, tag listings and filters can expose their values or membership. Both managed themes replace `post_class` and tag-bearing `body_class` rendering with public-tag-only partials preserving the existing layout, route and font classes. The public nginx boundary denies the entire Content API subtree; staff dashboard and authenticated Admin API remain available. Public themes render server-side without Content API access. Ghost's bundled search may request Content API and receives 404 at this boundary; do not reopen it to restore that client feature. Keep Ghost's port private on the Docker network, with no alternate public proxy or port bypassing nginx. Admin API intentionally retains the native internal tags for staff and integration reconciliation. Rebuild/recreate Ghost and UI to apply both halves of this boundary to existing volumes; never edit the installed volume theme.

Existing installations may still activate the legacy `manfath-newsroom` Edition derivative. `deployment/legacy-privacy-v1.cjs` is an idempotent startup compatibility overlay for that persisted theme only: it replaces native post/body class helper uses and adds two namespaced public-safe partials sourced from bundled Edition. It retains the installed theme, custom edits, CSS, fonts, provenance and active-theme setting; it does not copy SehaRadar over Manfath. Unsupported helper arguments or conflicting partials fail startup instead of silently retaining a leak or overwriting custom content. Back up the original theme ZIP/hash manifest before rollout. Recreating Ghost reapplies the versioned overlay to the existing volume; rolling back only the image does not restore modified templates, so recover the original theme from the coherent content backup if a full rollback is authorized.

Startup also installs the two managed newsletter templates and their archive-link stylesheet into an existing Manfath theme. This adds the latest-issue page and weekly tag archive while retaining that theme's existing layout and activation. These three newsletter files are package-owned and refreshed on recreation.

`deployment/legacy-branding-v1.cjs` replaces the legacy theme's visible footer with EpiWeeks, removes its former TikTok link, and supplies the approved circular logo for missing-image/logo fallbacks. Startup reapplies this overlay without replacing the layout or Ghost's uploaded publication logo. Unknown template anchors fail before template writes. Back up the installed theme before rollout; restoring the old image alone does not undo persisted template edits. Check replacement, idempotency and conflict protection with `docker run --rm --entrypoint node -v "$PWD/tests/newsletter:/checks:ro" epinews-ghost:local /checks/check_legacy_branding.cjs`.

Ghost and backend upstream names resolve at request time through Docker's embedded DNS (`127.0.0.11`), cached for five seconds. Variable-based `proxy_pass` targets have no URI suffix, preserving the original request path and query. After service recreation changes an IP, nginx refreshes it without a reload or restart. Brief 502 responses are still possible while the upstream starts or the cached address expires. `/health` checks only backend/PostgreSQL: a 200 does not prove Ghost is reachable; check `/` or a published article separately.

Backend/worker also receive `GHOST_PUBLIC_URL`: their direct internal Admin API requests must derive `X-Forwarded-Proto` and canonical host from this trusted configuration. Ghost 6.22 redirects authenticated HTTP requests when the configured public origin is HTTPS. Keep authenticated redirect-following disabled; passing the canonical headers prevents the redirect rather than forwarding credentials to another destination. The Ghost health check supplies the configured protocol for the same reason.

## Publication and recovery

PostgreSQL persists `publication_activated_at` once at the first enabled backend/worker initialization. Existing stories are not enqueued. Editing a historical story never enrolls it. After activation, new stories stay eligible even when credentials are missing, Ghost is offline, or publishing is temporarily disabled. Disabling stops synchronization, not eligibility, and does not remove public Ghost posts. Re-enabling resumes queued work; it does not reset the activation boundary or backfill the earlier archive.

With opt-in `NEWSROOM_GHOST_ONLY=true`, every newly activation-eligible story receives explicit `ghost_status='draft'` intent atomically with story/job completion under activation lock and claim fencing, regardless of `NEWSROOM_REQUIRE_APPROVAL`. Local pending review state records the original snapshot, not a Ghost review queue or human approval. Initial Jev context waits at most five minutes from outbox creation; disabled, failed or expired assessment uses an unavailable marker. Deferral releases the claim so other deliveries proceed. Context freezes before the first write and describes only the original snapshot; internal identity/assessment tags must remain absent from public output. The story topic is appended as a public tag. Editors edit, publish, schedule or discard only in Ghost.

`NEWSROOM_GHOST_ONLY=false` retains legacy generation policy, not an editorial UI. With `NEWSROOM_REQUIRE_APPROVAL=true`, new snapshots stay pending without automatic delivery intent; retired approval endpoints cannot release them. With approval false, legacy direct-publication intent remains. Do not disable approval as a draft-first shortcut or convert existing intent on a mode change. Historical migration requires a fresh inventory and explicitly approved IDs through the scoped operator procedure.

Each week EpiNews also creates one newsletter **draft** tagged «النشرة الأسبوعية» (slug `weekly-newsletter`), automatically or through operator `digest-prepare`. Only delivered managed identities confirmed currently published in Ghost qualify; draft/scheduled/deleted/unconfirmed posts are excluded and failed reads fail closed. Original source date, otherwise generation date in the configured timezone, determines the news week, not Ghost publication date. Current edited titles, HTML-to-text bodies, canonical URLs and original-snapshot advisory context are frozen before selection; retries reuse them. Existing issues remain unchanged. Complete the manual medical-fact/advice sections in Ghost, then publish; `/tag/weekly-newsletter/rss/` feeds the external email service.

For public newsletter navigation, create and publish a Ghost **Page** with slug `weekly-newsletter` and template **Newsletter**. Add primary navigation labels «النشرة الوبائية الاسبوعية» linking to `/weekly-newsletter/` and «النشرات السابقة» linking to `/tag/weekly-newsletter/`. Both Edition and SehaRadar provide the latest-issue page template and a dedicated native tag archive. The page renders the most recently published tagged issue; the archive lists every published issue by its epidemiological-week title, linking to its individual Ghost article, with native pagination for older weeks. Drafts and scheduled issues remain private; the latest-issue page explains when no issue has been published. Ghost serves the tag archive only once it has published issues. Publication order determines latest and archive order; retain the generated week/year in issue titles. Publishing a new tagged issue updates both views automatically, without editing the page body.

Generation and initial delivery are independent. Do not retry model generation to fix delivery. EpiNews automatically creates newly eligible articles once and never updates existing Ghost articles. After handoff, Ghost is the sole article editor: edit headlines, bodies, tags, source citations, dates and publication state there. Initial attribution and capture time come from captured source records, not model claims. Source citations are ordinary editable Ghost content.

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

Validate upgrades in a separate Compose project with its own ports and volumes. Required runtime checks: authenticated MySQL and Ghost health; Edition activation survives recreation; uploaded media survives recreation; public home/article/tag/pagination/empty states at desktop/mobile; long Arabic headings and Latin URLs; keyboard focus and menu controls; `/admin`, `/admin/` and all deep/asset redirects to `/ghost/`; no bundled frontend assets; authenticated story PATCH/approve/reject HTTP 410 in both modes; retained operator authentication/recovery; Ghost staff login/editing/uploads; API health; rejection of spoofed forwarded origins; safe ambiguous-write recovery. Local retirement runtime verification remains pending, and final remote rollout requires explicit authorization. Never apply smoke overrides or `down -v` to the normal project.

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
