# Implementation plan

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
