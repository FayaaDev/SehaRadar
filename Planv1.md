# Implementation plan: Ghost-only SehaRadar with Jev

## Current implementation authority — public news and weekly newsletter (2026-10-14)

This section is the source of truth for the user-approved workflow, superseding
the earlier newsletter-only public boundary and EpiNews-first review requirements.
Ghost is the sole editor; staff review approved news in the native-session weekly
workspace. The public-news change is locally deployed and accepted as of
2026-10-14, separately from historical newsletter-only evidence and pending full
admin-retirement acceptance. Local Manfath theme/content are preserved; worker
remains Created/held; the old test-server deployment was unchanged at that checkpoint.

**Discovery → saved capture → health filter → immutable Arabic brief + initial
Jev assessment → automatic Ghost draft → human edit/approve by publishing
in Ghost (individual news becomes public in the اخبار feed and at its own URL)
→ private weekly workspace → complete weekly newsletter draft → human publish
issue → latest issue and archive for readers.**

### Authorized LIVE rollout — 2026-10-14

User explicitly authorized deployment to `https://epinews.fayaa92.sa` and server
worker startup after checks, separately from old `/opt/seharadar-test`. Source is
`/srv/apps/source/EpiNews`; root/overlay Compose copies and private `.env` are in
`/srv/docker/epinews`; data is `/srv/data/epinews/{postgres,mysql,changedetection,ghost-content}`.
Coordinated backup `/srv/backups/epinews-migration-20261014-180727` preserved 19
sources, zero stories/jobs at cutover, Ghost's one published post and one draft
Page, owner, **Newsroom publisher** integration, Manfath theme and logo.

Server worker is started with draft-first, approval and publishing true; generation
configuration was privately reused from AiNews and assessment remains disabled
like local. Local worker stays held and local app writers are currently stopped.
Only web joins Caddy's `caddy_default` as `epinews-ui`; CD is loopback 19502 and
existing Cloudflare wildcard is unchanged. [Recorded checks](deployment/FAYAALINK.md#recorded-checks-and-remaining-scope)
passed backend 241 tests (two skipped), Ghost boundary, resumed all-phase synthetic
smoke (final real-Ghost 2/2 and persistence), live HTTP privacy/three tabs/410,
provider model presence/integration read, native owner login/editor/private
workspace 200, live 1440/390px no overflow/canonical media and repeated remote
database/service-recreation preflight. Final preservation checks confirmed all 49
existing non-Caddy containers retained IDs/start times and stayed running, with
AiNews and EpiNews health 200. Initial discovery baselined 483 URLs from 18 sources;
the preserved UN News — Health feed returns 404. No live generated article has
been delivered. This scoped rollout
does not establish blanket admin-retirement acceptance or close old test-server issues.

### Authorization and ownership

- Keep explicit opt-in `EPINEWS_GHOST_ONLY=true` mode; keep existing installations
  in their current generation mode until authorized rollout. In Ghost-only mode every new
  activation-eligible outbox row explicitly requests `ghost_status='draft'`,
  regardless of `EPINEWS_REQUIRE_APPROVAL`. Never use disabling approval as a
  draft-first shortcut, never set a synthetic human approval timestamp.
- Local `review_status='pending'` means an original generated snapshot, not a
  live Ghost review queue. Jev assesses this saved snapshot independently.
  Retire legacy story PATCH/approve/reject endpoints unconditionally with HTTP 410
  in both modes. Saved snapshots remain immutable, including pending draft-origin
  snapshots after a mode rollback; Ghost owns all article editing.
- Admin retirement is independent of draft-mode opt-in: `/admin`, `/admin/` and
  every admin deep/asset link redirect to `/ghost/`. `frontend/` remains archival
  source and is not bundled in the UI image. Legacy `EPINEWS_GHOST_ONLY=false`
  has no editorial UI: approval-required generation leaves pending snapshots with
  no automatic intent or approval endpoint; approval-disabled generation retains
  legacy direct-publication intent. Neither mode change authorizes historical migration.
- Persist story, completed job and draft intent atomically with current activation
  lock and claim fencing. No historical automatic backfill. Disabled publishing
  pauses delivery, not eligibility. Existing individual Ghost posts remain editor-owned;
  retries reconcile identities/revisions and never update, delete or force-create.
- Images remain optional. Preserve evidence, attribution, source dates, identities,
  volumes, assessment history, feedback examples and uncertain-write barriers.

### Initial Jev gate — draftability-v1 (2026-10-15)

- Health/classifier is one positive gate before generation: health label confidence
  ≥0.7, persisted as `positive-health-v1`. Disabled, failed or uncertain checks retry;
  confident non-health skips. Retry and historical override flags cannot bypass it.
- Jev `draftability-v1` explicitly decides `draftable` / `non_draftable`: faithful
  source-grounded brief AND meaningful public-health significance/substantive news.
  Routine week-22 influenza/vaccination reporting fails without a consequential change.
  Significance/updates scores describe the decision; no numeric quality threshold,
  weighted total or evidence-strength assessment. Confidence ≥0.7 concerns certainty
  of the decision, not its quality. Confident rejection blocks initial drafts.
- Disabled, missing, failed, stale or inconclusive Jev checks hold for retry without
  timeout bypass. Deferrals release claims. Current passes are required even with
  cached tags; historic `health-v3` decisions cannot pass. Existing undelivered draft
  intent can receive new assessments without creating historical outboxes. Delivered
  content and uncertain-write reconciliation remain protected; no snapshot edits.
- Freeze compact original-snapshot verdict, rubric and confidence before the first
  write barrier. Display through native internal Ghost tags only if public theme,
  feeds, structured metadata and exposed Content API checks confirm privacy.
  Never label this as validation of later Ghost edits or refresh handed-off posts.
  Full results and provenance remain private in PostgreSQL/operator inspection.

### Gate verification

**Gate verification — 2026-10-15:** implemented locally, not deployed remotely.
Final built backend suite: 250 tests, 248 passed / two real-Ghost tests skipped;
those two passed separately against isolated real Ghost. Full synthetic smoke
passed ingestion, renderer/browser boundaries, retries, reconciliation and service
recreation using `epinews-smoke-draftability-20261015` volumes. Real draft-only
checks passed disabled/rejected holds, positive reassessment delivery, immutable
snapshots, weekly inclusion and restart persistence. Public checks passed 256
private-surface denials, six public articles with no internal tag exposure, weekly
root/archive, and 2,456 Content API denials. Normal worker stayed Created; smoke
worker is stopped. Historical fidelity-only live samples cannot calibrate the new
newsworthiness decision; fresh editor-labelled routine/development pairs remain
needed. No live-provider quality claim, remote deployment or normal worker resume.

### Newsletter policy

- Use delivered managed identities to read current Ghost posts. Only confirmed
  `published` posts qualify; drafts, scheduled, deleted/unpublished, invalid or
  unconfirmed posts do not. A failed Ghost read fails preparation closed, without
  falling back to saved pre-edit text or handoff-complete status.
- Retain the news-week policy: original source date, otherwise generation date in
  `EPINEWS_TIMEZONE`, using configured MMWR/ISO week system. Ghost publication
  date does not move a story to another news week; refresh uses its stored week/system.
- Bound and validate current edited title, HTML-to-text body and canonical public
  URL. Freeze current content, source/news date, URLs, advisory *original-snapshot*
  Jev context, preference examples and issue cutoff before generation. Retries
  reuse frozen inputs even if Ghost changes. Ground all IDs/figures in those inputs.
  Keep manual medical/advice placeholders, fixed awareness calendar, one initial
  draft per completed week and reconciliation barriers.
- Include every qualifying current edited full article text deterministically in
  the marked owned section; no 40-article inclusion cap. The model sees at most 40
  candidates for highlights. Without LLM configuration, use the deterministic
  generic intro and first five highlights, never fake facts. A configured provider
  error/invalid output fails preparation. Render links to original source articles.
- Refresh owned article sections hourly when the worker runs and publishing is
  enabled/configured, including older published issues; new-issue weekday can be
  empty without disabling refresh. Preserve title, URL, native publication status,
  surrounding human content and native editor nodes outside the section. Do not
  regenerate model highlights or rewrite issues for advisory-only changes.
- Freeze inputs and pending revision before PUT. Confirmed inputs/revision remain
  authoritative until acknowledgement. Uncertain writes only reconcile the pending
  section, never resend. Guard updates with Ghost `updated_at`; definitive 409 allows
  a later rebase of the same frozen section onto current human edits. Edited/missing
  ownership markers block recovery. Preexisting delivered legacy unmarked issues
  are not automatically overwritten.

### Public and staff access

- Three public tabs in order: «اخبار» at `/news/`, «النشرة الوبائية الاسبوعية»
  at `/` and «النشرات السابقة» at `/tag/weekly-newsletter/`. News lists newest
  published Ghost posts excluding `weekly-newsletter`, by `published_at desc`.
  Root still renders latest published `weekly-newsletter` by `published_at desc`,
  not necessarily the current news week. Archive is unchanged, including the
  latest issue and native pagination.
  `/weekly-newsletter/` redirects to root (302); no landing Page is required.
- Human publication of individual news in Ghost releases its public post URL and
  approves it for inclusion under the existing managed-identity/news-week rules.
  Published weekly issues remain public. Drafts and scheduled posts stay private.
  Deny other listing routes, Content API, search, sitemaps, preview tokens, short
  URLs, AMP and native feeds, including newsletter RSS. External RSS campaigns are
  not presently supported. Keep shared images/media/files and theme assets public;
  page privacy is not media privacy. Email/subscriber delivery remains outside scope.
- `/ghost/staff-weekly/` requires a verified native Ghost staff session, as do its
  data and `/ghost/staff-preview/{slug}/` previews; no member/operator-token access.
  Set staff responses private/no-store and noindex/nofollow. Group approved news by
  source-news week, separating unmanaged posts. Link private previews and native
  editor. Show confirmed inclusion/revision, pending inclusion/update and title
  differences. Inclusion does not prove issue publication or body equality. Only
  delivered managed identities qualify for automatic issues.
- Individual social sends/resends return HTTP 410. The worker social hook is a
  no-op; retain historical delivery/target rows and inventory configuration only.

### Operators and scoped migration

- Authenticated commands reuse existing APIs for source/watch/topic configuration,
  pipeline status, generation/assessment retries, delivery reconciliation, explicit
  like/ignore/clear feedback, calibration and weekly-draft preparation. Delivery
  completion must be distinguished from current Ghost public status. Never infer
  preferences from publishing. Keep auth fail-closed and credentials out of output.
- Migration requires a fresh read-only inventory and explicit approved story IDs.
  Persist that exact set and outcomes; only pending, undelivered, activation-eligible
  snapshots qualify. Exclude rejected, delivered and out-of-scope history. Reuse
  existing outbox identity and uncertainty markers; ambiguous/public-intent cases
  block instead of silently clearing state. Process selected IDs only, never drain
  the global outbox. Dry-run and restart/resume must be idempotent.

### Verification, rollout and rollback gates

Local public-news evidence (2026-10-14): built Ghost route-boundary tests and local
read-only HTTP three-tab/news/staff/API privacy checks passed. Isolated real Ghost
with Edition and copied active `manfath-newsroom` passed 16 full public article URLs
across two native news pages in chronological publication-date order, weekly/draft/
scheduled exclusion and private URLs, native staff login/private data/previews,
internal-tag privacy, latest root/archive with five issues, and canonical image
upload/50MiB rejection. Active-theme populated news/root/archive/article and normal
empty root were inspected at 1440/390px without overflow; mobile menu has three
links. Fresh general finish review substituted for the unavailable named UI
reviewer: **SHIP**, scoped to this change. This docs follow-up records supplied
evidence, not a rerun of full smoke ingestion or backend tests. Broader gates below
remain separate, including full admin-retirement acceptance and old test-server rollout;
the separately authorized LIVE rollout is recorded above.

1. Verify additive draft mode, stale claims, concurrency, assessment fallback,
   immutable snapshots, operator auth/retries, exact migration scope and frozen
   published-only newsletter inputs, uncapped full text, missing-LLM fallback,
   staff inclusion provenance and frozen pending revisions with PostgreSQL-backed
   `test_digest.py`/`test_staff.py` tests (README commands).
2. Run isolated Docker smoke with actual Ghost: draft → edit → publish → weekly
   draft, no duplicate creation across restarts, private metadata absent from
   public outputs, optional-image fallback. Run `check_weekly_access.cjs` and the
   read-only `check_weekly_http.py`; inspect authenticated staff groups/private
   previews/native editing at desktop/mobile. In isolated smoke only, run
   `check_digest_revision.py run`, recreate retained databases/Ghost, then `verify`
    for real PUT, uncertain acknowledgement, native-node preservation and 409 guards.
   Historical newsletter-only checks asserted individual-article denial and two
   tabs; those assertions are superseded, not public-news acceptance evidence.
   Verify `/news/` ordering and weekly-post exclusion, three-tab order, anonymous
   access to human-published posts, denial of draft/scheduled posts and private
   staff routes, and unchanged weekly root/archive at desktop/mobile widths.
3. Remote rollout requires explicit user authorization (granted for the LIVE
   deployment above, not old test-server retirement). Recheck live configuration,
   take coherent PostgreSQL/MySQL/content backup with writers stopped, retain old
   images/routing and use the target installation's SSH/Compose procedure. Keep local
   worker held. Execute only approved migration IDs; record results and health.
4. Verify retirement of `/admin` and all `/admin/` deep/asset links to `/ghost/`,
   absence of bundled admin assets and unconditional HTTP 410 for story
   PATCH/approve/reject in both modes. Preserve authenticated operator APIs,
   canonical Ghost proxy and upload limits; never apply former admin CSP to Ghost.
   Full local retirement runtime verification is pending. Old test-server retirement
   requires explicit user authorization after replacement and rollback readiness checks.
   Documentation changes alone do not establish deployed retirement.

Rollback restores previous images/routing/configuration with writers held. Retain
all added rows, snapshots and delivery markers; never resend an uncertain write,
regenerate delivered snapshots or overwrite Ghost edits. Reverting mode must not
make a draft-origin pending snapshot editable or approvable in EpiNews. Mode rollback
does not restore the retired UI or endpoints; prior image/routing rollback is a
separate explicitly authorized operation.

## Historical implementation record (superseded workflow)

## 1. Target workflow

Keep SehaRadar as the foundation and add Jev to the existing editorial review process:

**Discovery → saved source capture → health-relevance filter → Arabic brief → Jev assessment → editor approval → Ghost → weekly newsletter**

Initial-release decisions:

- Retain SehaRadar’s health classifier.
- Use Jev for evidence checking and editorial ranking.
- Disable embedding-based duplicate detection.
- Keep human approval authoritative.
- Assess stories as they enter review, rather than waiting for a weekly batch.
- Show recommended ordering without automatically discarding stories or imposing a five-story publishing limit.

## 2. Assessment criteria

### A. Separate evidence-fidelity check

Jev compares the generated brief with its saved source evidence.

| Verdict | Meaning | Review behavior |
|---|---|---|
| **Supported** | Source supports the brief’s claims and essential context. | Eligible for recommended ranking. |
| **Needs correction** | Brief misrepresents or overstates the supplied evidence. | Clearly flagged for editorial correction. |
| **Insufficient evidence** | Captured text cannot support a reliable assessment. | Clearly flagged for source review. |

Checks must cover figures, units, dates, locations, reporting authority, suspected versus confirmed cases, preliminary findings, and association versus causation.

Start with a **0.7 confidence threshold** for ranking eligibility, subject to calibration. Low confidence means “needs review,” not automatic rejection.

**This gate controls Jev’s recommendation, not the editor’s ability to approve.**

### B. Weighted editorial score

Score each criterion from **0–4**:

| Criterion | Weight | Assessment |
|---|---:|---|
| **Evidence strength** | **40%** | Whether the evidence is appropriate to the claim, transparent about methods and limitations, and accurately attributed. |
| **Public-health significance** | **35%** | Implications for disease burden, prevention, safety, access and health-system performance. |
| **Meaningful updates** | **25%** | Whether the story adds consequential information compared with supplied recent coverage. |

Calculate the total in application code:

```text
score / 100 =
    25 × (
        0.40 × evidence_strength
      + 0.35 × public_health_significance
      + 0.25 × meaningful_updates
    )
```

Judge evidence according to story type: outbreak reporting, research, official guidance or health-service news. Do not assume that only peer-reviewed research can support valuable coverage.

**Acceptance:** deterministic weighting; invalid scores rejected; a high total cannot override an unsuccessful fidelity check.

## 3. Backend implementation

### Implement the assessment components

Include:

- TypeSafe/Jev SDK integration.
- Typed response validation.
- Probability and numeric validation.
- Credential-safe error handling.
- Input-size limits and persisted assessment metadata.

Implement these in a focused `backend/newsletter/assessment.py` module.

### Add durable assessment records

Store:

- Story identity and content revision.
- Assessment status, attempts and next retry time.
- Claim token and lease.
- Model and rubric versions.
- Frozen assessment inputs, comparison context and input hash.
- Fidelity verdict and confidence.
- Individual scores and calculated total.

Use existing database migration and worker-claim patterns.

### Process assessments independently

- Queue assessments for new stories awaiting review.
- Run assessment work independently of generation and Ghost delivery.
- Persist inputs before calling Jev.
- Retry provider failures with backoff.
- Recover interrupted work after restart.
- Prevent one failed assessment from blocking other stories.
- Assessment retries must never regenerate a brief or create publication intent.

### Handle editorial changes

When an editor changes a pending brief:

1. Increment its content revision.
2. Mark the previous assessment as outdated.
3. Queue assessment of the revised content.
4. Prevent an in-flight response for an older revision from becoming the current recommendation.

**Acceptance:** crashes, retries, concurrent workers and pending-story edits preserve correct assessment ownership.

## 4. Meaningful-update comparison without embeddings

Provide Jev with bounded comparison context drawn from:

- Recent approved coverage.
- Other recent pending briefs, distinguished from approved coverage.

**Proposed initial window:** the previous 14 days, subject to an explicit input-size budget.

Include story IDs, headlines, briefs and relevant dates. Freeze the selected context when assessment starts so retries evaluate the same inputs.

Required behavior:

- Compare substantive developments, not wording.
- Treat repeated coverage and genuine updates differently.
- Record omitted-context counts.
- Never interpret missing comparison coverage as proof of novelty.
- Keep possible repetition advisory.

For the initial release, scores represent the context available at assessment time; new arrivals do not trigger continuous reassessment of every older story.

**Acceptance:** repeated-event and meaningful-update examples produce distinguishable assessments; incomplete context is explicitly represented.

## 5. Disable embeddings and expose Jev in EpiNews

### Configuration

Change both `.env.example` and the Compose default to:

```dotenv
EMBEDDING_MODEL=
```

Explicitly clear any existing deployment value during rollout. Clearing the embedding API key alone is insufficient because the existing implementation can reuse same-host model credentials.

Add server-side Jev configuration:

```dotenv
ASSESSMENT_ENABLED=false
TYPESAFE_API_KEY=
TYPESAFE_MODEL=jev-1.13.0
```

Use the pinned model as the initial candidate, confirming availability and SDK compatibility before release. Keep approval enabled.

### Existing review interface

Add to each story:

- Assessment state: pending, processing, complete, unavailable or outdated.
- Fidelity verdict and confidence.
- Three component scores and total.
- Assessment timestamp.
- Assessment-only retry action.

Add a **recommended order** option. Keep unassessed and flagged stories visible, with existing editing, approval and rejection controls.

Use the current Arabic interface, native controls and established visual patterns. Preserve unsaved edits during refreshes.

**Acceptance:** zero embedding requests when disabled; assessment errors remain recoverable; ranking never hides the editorial queue.

## 6. Verification and rollout

### Automated checks

Cover:

- Exact 40/35/25 weighting and separate fidelity eligibility.
- Malformed responses, non-finite numbers and credential-safe errors.
- Context limits and incomplete-coverage handling.
- Restart recovery, retries and stale-claim fencing.
- Editing during an in-flight assessment.
- No automatic approval or publication intent.
- No embedding calls, including when reusable credentials exist.
- Existing approval and Ghost-delivery behavior.

Run the relevant backend tests, isolated Docker smoke procedure, JavaScript checks, and desktop/mobile review-interface checks.

### Editorial calibration — implemented prospective feedback

The approved implementation uses shared editorial labels, not retrospective-only sample scoring:

- Authenticated `POST /api/stories/{id}/feedback` appends `like`, `ignore` or `clear` events with the saved article snapshot, revision, attribution and dates. Labels are workspace-wide. Clear/relabel changes the active example without deleting event history or altering stories, existing assessments, publication state or Ghost content.
- `preferences.py` supplies assessments and digest selection with the latest active label per story at a frozen cutoff. Use frozen event snapshots, exclude assessment targets or all digest candidates, and select newest examples within each label, bounded to **12 examples / 8,000 UTF-8 bytes**. Both labels present means at most six each; one label alone may fill the limit. Omit whole over-budget examples and record omissions. Retries preserve the original examples and cutoff; new reassessments may freeze newer feedback.
- `assessment.py` uses fixed rubric **health-v3**. Jev makes an independent `favour`/`neutral`/`downrank` preference choice from examples; missing examples mean neutral. Fidelity and the **40/35/25** health weights remain unchanged. Only current completed pending-story assessments with supported fidelity at confidence **≥0.7** are ranking eligible. Within eligible stories, preference confidence **≥0.7** orders favour first, neutral/uncertain/missing next, downrank last, then descending overall/evidence/significance scores and ascending story ID. Keep every story visible and manual approval authoritative.
- At the **first feedback event**, `app.py` freezes the current prediction identity and saves its preference only if already complete. Metrics compare that saved pre-event prediction with the story's **first non-clear label**, even if a clear event came first. Missing or unfinished predictions never receive hindsight credit after completion; later labels and clears never rewrite the comparison. Authenticated `GET /api/preferences/calibration` reports labelled, predicted, confident directional, agreement, false favour, false downrank and neutral counts. Agreement uses only directional predictions at confidence **≥0.7**; neutral and uncertain results are excluded from its denominator. Include model/rubric breakdowns and Monday-start ISO weekly groups by first-label date in configured `NEWSROOM_TIMEZONE`, independent of digest week numbering.
- `digest.py` passes the same shared examples and available completed current-revision `health-v3` Jev predictions at the cutoff to its own OpenAI-compatible selection model. Persist stories, predictions, examples, issue date and week system before the provider call; retries reuse frozen selection inputs. Examples are untrusted priority context, never selectable stories or factual sources. Predictions never exclude candidates or override grounding. Existing issues and Ghost drafts are not changed by subsequent feedback.
- UI controls are **أريد أخبارًا كهذا**, **قلّل أخبارًا كهذا** and **إزالة التفضيل**, with saved-label state and recoverable saves. A native expandable **متابعة توافق التقييم مع تفضيلاتك** summary presents actual calibration counts and breakdowns. Preserve drafts, focus and the full editorial queue.

**Verification:** 189 backend tests run: 187 passed, two skipped; both real-Ghost tests passed in isolated full smoke. After the grounding review, all 12 digest tests passed, including rejection of example-only figures in generated prose. Real-backend browser checks at desktop/mobile widths verified feedback persistence, relabel/clear, failed-save recovery, reviewed-story controls, calibration after filtering, draft preservation and keyboard focus recovery. No horizontal overflow at 1440/390px. Labels and calibration survived isolated backend recreation. UI finish review shipped after two focus fixes. The normal worker remains held; running-stack rollout and live-provider preference quality are separate from these checks.

### Release sequence

1. Deploy additive schema and code with assessment disabled.
2. Verify embeddings are disabled in the effective configuration.
3. Begin collecting editorial labels; examples without a prior prediction train future context but do not validate past predictions.
4. Authorize Jev activation for newly generated pending stories and confirm pinned-model availability.
5. Compare subsequent first labels with prior predictions over time; report model/rubric cohorts before refining the rubric.
6. Backfill existing pending stories only through an explicitly scoped operation.

**Rollback:** disable assessment; normal generation, manual review and Ghost publication continue. Retain assessment records for inspection.

## Completion criteria

The initial release is ready when:

- SehaRadar remains the operational foundation.
- Jev uses **40% evidence, 35% significance, 25% meaningful updates**.
- Fidelity failures remain separate from ranking.
- Embeddings make no requests.
- Assessments survive retries and become outdated correctly after edits.
- Editors retain full control over publication.
- Verification passes and prospective editorial measurement is available; report observed live-provider agreement separately.

**Scope boundary:** the previously identified digest/Ghost-correction gap should remain a separate follow-up, keeping this release focused on assessment and review.
