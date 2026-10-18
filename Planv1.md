# Implementation plan

## Guardian publication-day timezone — SehaRadar-ls1

Source-only fix: the reported urgent-care article displays 18 October 2026
00.00 BST, but Guardian JSON-LD and Open Graph metadata contain
`2026-10-17T23:00:43.000Z`. The renderer previously truncated that UTC date.
Guardian timezone-aware publication timestamps now use `Europe/London` before
extracting the date; date-only/naive values and other publishers retain their
existing behavior. This preserves the publisher's day across UK DST changes.

Verification: reproduced the failure before the fix; the complete
`check_article_render.py` passed in a disposable, network-isolated
`epinews-smoke-changedetection:local` container with current renderer/tests
mounted read-only. Regressions cover JSON-LD/Open Graph, summer/winter and DST
transition dates, offset/naive/date-only values and another publisher. Parsing
the actual source HTML with the fixed renderer returned `2026-10-18`.
No production changes. Existing captured dates and published Ghost content
require a separately authorized correction; the Saturday/Sunday difference can
also affect weekly issue inclusion. Existing smoke services and held worker
were not changed.

## Source-first article images — SehaRadar-zyb

Approved source-only scope, 2026-10-18:

- New captures persist main source image bytes with `image_policy='source-first-v1'`:
  `og:image` → structured image metadata → first article image. Already-captured
  jobs with NULL policy retain legacy behavior; no backfill.
- Source images accompany Ghost drafts with source credit and no AI label.
  Missing/rejected source permits worker AI only after confirmed Ghost publication
  via native publish, like, publish button or fast-track (immediate publication).
  The image may appear shortly after publication.
- At most ONE generation attempt, durably recorded by `image_attempted`; failure,
  crash or unknown outcome cannot rebill. Reuse saved bytes and Ghost upload URL
  for upload retries. An uncertain image-only PUT is never resent. Preserve editor
  images and do not restore a delivered source image removed by an editor.
- Explicit corrupt-source upload rejection (400/415/422) lets text delivery
  continue with captured evidence preserved. Existing title/body/status remain
  untouched. Weekly issues reuse each article's same Ghost image URL with safe
  alt/caption; revisions track images, with no separate generation.

Current checkpoint: fresh real-smoke checker passed four captures/drafts through
actual browser/ChangeDetection, corrupt rejection on real Ghost upload, real
ignore deletion, two fixture-provider generations after native publication,
unchanged editorial content and weekly URL reuse. Backend/ChangeDetection built;
Ghost uses the retained image with current smoke branding. Evidence prefix:
`epinews-smoke-article-images-20261018`.

Verification: **81 focused checks passed**; final built-image suite ran **504 tests
in 75.817s**, with **3 skipped and 9 pre-existing failure assertions in 7 date-related
methods**, reproduced on unmodified main. All new image regressions passed, including
source-photo removal after lost-response reconciliation. Full suite remains non-green.
Real checker persistence-save/check passed after PostgreSQL/MySQL/Ghost/backend/UI
recreation, preserving exact SQL/Ghost snapshots, image hashes and weekly inputs.
Browser DOM checks passed image decoding and no overflow on three articles plus the
weekly issue at 1440/390px; tiny synthetic PNGs do not establish real-image composition
quality. Screenshot capture timed out. Renderer and fetch-boundary checks passed.
See [runnable checks and retained mounts](deployment/OPERATORS.md#source-first-article-images--source-only-2026-10-18).
All smoke services stopped; held worker is Created. Backend/worker match final image
`sha256:5792db7fe276a7dac2938801f7d58dec7211025044de96db64304c9abac365f7`.
Normal Mac stack remains stopped. Baseline failures concern the separately tracked
missing-date behavior (`SehaRadar-vy8`); no date logic was changed by this feature.

Deployed to Fayaalink on 2026-10-18 after explicit authorization: pushed
`83d8c9b` and `8c6babe`, rebuilt backend/worker and ChangeDetection, and resumed
the worker after held verification. Coordinated backup:
`/srv/backups/epinews-article-images-20261018-200052`. Runtime hashes/schema,
non-empty private image-provider settings and canonical health/news/weekly/Ghost
200 checks passed; affected services have zero restarts. Production source
synchronization retains a generic retry condition with seven source-level errors;
no test publication or image generation occurred. See `deployment/FAYAALINK.md`.

## Telegram stale card after native Ghost publication — SehaRadar-gyx

Source-only, 2026-10-17: identify the existing non-draft vote rejection with
`X-EpiNews-Error: post_not_draft`; Telegram renders «لم يعد المقال مسودة.»
and removes the keyboard on the next vote. Other conflicts retain their errors.
Verified **131 tests passed** in isolated smoke containers: 66 Hermes plugin
tests and 65 Telegram feedback/announcement/coverage tests with real PostgreSQL
and simulated Ghost/Telegram, including card → native-edit/publication simulation
→ both vote buttons, unchanged edited content, and no feedback/action/Ghost writes.
Smoke database returned to stopped; worker stayed stopped. No deployment.

## Arabic-led generation prompt — SehaRadar-9hv

Approved source-only scope: reconstruct news from supplied facts using idiomatic
Arabic instructions and meaning-preserving examples; retain factual fidelity,
uncertainty, exact figures, input security, JSON keys/allowed columns, headline
≤90 characters and body ≤700 (target 450–600), exactly two paragraphs.
Verify the existing mocked generation/protocol regressions in an isolated smoke
one-off container with current source mounted read-only and no database startup.
Keep existing smoke services/worker stopped and retained evidence intact.
No real provider calls, deployment, commit or push.

Accepted 2026-10-17: `test_publication.GhostProtocolTests` **12 passed, 0 skipped**
in **0.036s**, including prompt/90–700 boundaries, JSON/column validation,
one invalid-output retry and request-error behavior. Ran with:

```sh
SMOKE_VOLUME_PREFIX=epinews-smoke-jevfix-20261017 docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml run --rm --no-deps --pull never -v "$PWD/backend/newsletter:/app/newsletter:ro" -v "$PWD/tests/newsletter:/checks:ro" -v epinews-smoke-jevfix-20261017_editorial_memory:/data/editorial-memory:ro -v epinews-smoke-jevfix-20261017_smoke_state:/home/epinews:ro -e PYTHONDONTWRITEBYTECODE=1 backend sh -c 'unset ASSESSMENT_ENABLED TEST_DATABASE_URL; python -m unittest test_publication.GhostProtocolTests -v'
```

Existing image `sha256:cc4229d48f1106549ca10e563d3c0343662a0a79dd2cbe7a1c3a6afb9c70496f`
supplied dependencies; current source was mounted read-only. No image rebuild or
service restart. Compose warned about historical volume prefixes and left those
volumes untouched; both attached evidence volumes were read-only. These mocked
checks verify the prompt/protocol contract, not live Arabic generation quality.
Database/Ghost end-to-end checks were not rerun at that initial checkpoint.

Review follow-up 2026-10-17: corrected the missed English prompt assertions in
`test_backend.BackendTests.respond` to their Arabic equivalents. Searched all
tests for prompt consumers and old wording; remaining English matches concern
the separate image/editorial-memory/Jev prompts, not `generate_story`. Applied
the loaded simplify skill review: keep the existing handler/assertion pattern;
no new helpers or behavioral changes needed.

Started only the existing `epinews-smoke-database-1` container, verified
`pg_isready -U epinews -d epinews` and healthy status, then ran the full suite
against disposable PostgreSQL test schemas:

```sh
SMOKE_VOLUME_PREFIX=epinews-smoke-jevfix-20261017 docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml run --rm --no-deps --pull never -v "$PWD:/repo:ro" -v "$PWD/backend/newsletter:/app/newsletter:ro" -v epinews-smoke-jevfix-20261017_editorial_memory:/data/editorial-memory:ro -v epinews-smoke-jevfix-20261017_smoke_state:/home/epinews:ro -e PYTHONPATH=/app:/repo/tests/newsletter -e PYTHONDONTWRITEBYTECODE=1 backend sh -c 'unset ASSESSMENT_ENABLED; TEST_DATABASE_URL="$DATABASE_URL" python -m unittest discover -s /repo/tests/newsletter -p "test_*.py" -v'
```

Result: **472 tests in 72.825s; OK (skipped=3)**, no failures/errors. Includes
the real backend handler, generation validation/retries, worker integration and
prompt protocol regressions. Skips: two retained real-Ghost tests and the static
Compose test class requiring host Docker CLI. Provider/Ghost HTTP was mocked;
live language quality remains untested. Full output is retained at
`/Users/fayaamini/.local/share/opencode/tool-output/tool_14a104c81001693k5FhUnf2Lzt`.
Stopped the database afterward; verified all nine retained smoke containers
stopped and no normal `epinews` containers running. No settings changes, rebuild,
recreation, real provider calls or deployment. `git diff --check` passed.

## Jev significance and bounded uncertainty — SehaRadar-42p

Implement [JevFix.md](JevFix.md): immutable `public-health-significance-v1`
rubric, persisted validated inconclusive evaluations with one 30-second retry,
then an assessment-specific delivery hold. Preserve the independent preference
gate and all other delivery/identity gates. Explicit request-ID reassessment
creates new work; replay cannot reset its uncertainty budget. Acceptance uses
isolated smoke only; implementation does not authorize production rollout.

Accepted 2026-10-17: built-image suite **472 tests / 3 skipped** in 76.959s;
real-Ghost synthetic-Jev uncertainty holds, scoped explicit release to one draft,
unchanged other posts, and exact persistence after PostgreSQL/backend/held-worker
recreation passed. Evidence prefix `epinews-smoke-jevfix-20261017`; see
[operator evidence and commands](deployment/OPERATORS.md#jevfix-smoke-acceptance--2026-10-17).
Live Jev quality is untested; production remains on its separately deployed rubric.

## Telegram fast-track — SehaRadar-8z9, source-only checkpoint 2026-10-17

This section records the approved fast-track scope; acceptance and closure status
remain in Beads. This is not production rollout authority.

### Approved contract

- Any current human member of the configured Telegram group may submit a new
  message/caption containing exact case-sensitive `#source` and one or more
  HTTP(S) article links. Check live membership; ignore anonymous/bot actors,
  wrong groups and edits. Persist the original actor and URL set before network
  work. Normalize/deduplicate URLs; later submissions reuse the same group URL's
  job, including failed, uncertain and deleted identities.
- Call `articles.render_page(..., mode='article')` directly through the existing
  authenticated ChangeDetection renderer, without source/watch discovery. Save
  evidence before `services.generate_story`; require an Arabic headline ≤90
  characters and body ≤700 characters in exactly two nonempty paragraphs.
- Only immutable `newsletter_fast_track` provenance with server-fixed policy
  `telegram-source-v1` grants the manual exception: bypass discovery/baseline,
  health/duplicate screening, Jev, freshness, draft/approval and image generation.
  Keep guarded fetching, structured validation, claim fencing, two-attempt
  generation budget and Ghost identity/uncertain-write reconciliation. Ordinary
  automatic processing retains its gates. Publishing still requires enabled,
  valid server-side Ghost configuration; there is no new global bypass flag.
- Create Ghost posts directly as `published`. Source date becomes `published_at`
  at 00:00 UTC, otherwise Ghost uses publication time. Real Ghost accepted a
  future source date as **published**, not scheduled. `/news/` ordering follows
  Ghost `published_at desc`. Weekly selection independently uses saved source
  date, else generation date in `EPINEWS_TIMEZONE`; old/future articles do not
  enter the current week merely because submitted today. Existing historical
  issues may refresh, including published issues; missing historical issues are
  not automatically backfilled by intake.
- Report acceptance and per-URL outcome via the existing supervised native
  Hermes task/Telegram connection. Message-scoped status GET returns every
  result; only GET without `message_id` is latest-100. Preserve PostgreSQL
  provenance/jobs/stories/outbox/events and profile SQLite intake/reply barriers.
  Replay never recreates deleted Ghost posts or republishes manually unpublished
  identities. Ambiguous Telegram replies are not automatically resent.

### Verification and handoff

Implementation/smoke acceptance is complete: final suite **456 tests / 3 skipped**
in 73.386 seconds, including 65 plugin tests and backend/plugin >100-result
regressions. The command recorded in `deployment/OPERATORS.md` mounts current
`backend/newsletter` read-only at `/app/newsletter`. Evidence also covers real renderer/backend/Ghost,
historical weekly draft, recovery/concurrency/lost-response reconciliation and
exact PostgreSQL/Ghost/SQLite persistence after recreation. Actual screenshots
at 1440/390px passed two-paragraph/citation/no-image/no-overflow inspection.
`check_fast_track_native.py` also passed offline against actual Hermes snapshot
`9dd6634c5635321cf38840cc30e9b51226689128`, Python 3.12.12 and PTB 22.8 in a
disposable UV Docker container with `--network none`: native doctor,
`PluginManager`, seha-bot tool registration, actual text/caption/edited-message
and catch-all routing, and `ctx.spawn_task` reconnect/unload lifecycle. Model and
Telegram transports were synthetic; live group privacy/membership/caption reception
and provider quality remain untested. Bead closure remains with the coordinator.

Fresh evidence prefix: `epinews-smoke-fast-track-20261017`; retain
`/home/epinews/fast-track-smoke.json` in its smoke state volume. All smoke services
are stopped, including the database. Final backend build passed; backend/worker
are refreshed Created/held on identical image
`sha256:8b027ba6b65249d915865eb3be5a007dbdac8af9b8db0265d6a9a82cc2b7d7b4`.
Normal Mac stayed untouched/stopped. No deployment, commit, push or real
Telegram-group message.

Operations/recovery: [OPERATORS.md](deployment/OPERATORS.md#telegram-source-fast-track--source-only-2026-10-17).
Conditional rollout/rollback: [FAYAALINK.md](deployment/FAYAALINK.md#telegram-fast-track--rollout-handoff-only-2026-10-17).
