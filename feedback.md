# Ghost draft feedback — implementation plan

Status: phases 1–3 implemented and verified in isolated real Ghost smoke
(2026-10-15). Independent corrective UI review: SHIP for both resolved findings.
Final backend suite: 272 tests, 270 passed and two skipped. SehaRadar-61s closed.
Phase 4 rollout requires separate authorization; normal services remain untouched.

Phase 3 evidence: native Ghost 6.67.0 session/CSRF and post-edit mechanisms inspected
from the installed source before implementation. Bridge/installer JS checks passed;
real owner/admin/editor and author/contributor ownership, malformed/foreign requests,
unmanaged/Pages and publish/schedule eligibility passed. Browser checks passed
load/change/clear/reload, keyboard activation, dirty text/status preservation,
failed-save retry, native session expiry/recovery, stale-response cancellation,
unsaved/unmanaged/Page exclusion, publish/schedule and open-draft deletion.
1440×1000 and 390×844 captures: `.uizze/review/feedback-{1440,390}.png`.
Feedback history and bridge state survived smoke PostgreSQL/MySQL/Ghost/backend/UI
recreation. A real staff vote supplied frozen examples to a synthetic assessment
provider: the future article was withheld with no Ghost post; clear plus explicit
reassessment delivered one real Ghost draft. Production provider readiness is not
established by this fixture. Backend suite: 268 tests, 266 passed, two skipped;
one additional retired-workspace methods/storage regression passed afterward.
Source-date renderer checks and `git diff --check` passed.

Fresh review found focus theft during slow responses and invisible initial loading.
Both failures were reproduced against the previous smoke build. Focus recovery now
requires no intervening deliberate focus/pointer move and focus remaining on the
body or disabled original control. A GET-only `/eligibility/` preflight runs the
same native session, post-edit and managed-draft checks; only then does the panel
show loading during the separate vote GET. No label/success is inferred from
eligibility. Unknown eligibility stays hidden and retries without exposing controls.
This costs one extra read on panel attachment, without changing backend endpoints.
Delayed real-response browser checks passed for success, failure, background
refresh and deliberate focus movement followed by blur; typing remains in the
article. Native Ghost integration and 13 current-source staff/backend tests passed.
Saved/loading captures at desktop/mobile widths were inspected in one batch:
`.uizze/review/feedback-{1440,390}.png` and
`.uizze/review/feedback-loading-{1440,390}.png`. Ready for the main review agent.

## Goal and agreed scope

Let editors vote inside the native Ghost draft editor. Votes change which future
EpiNews drafts arrive in Ghost:

- Thumbs up: this news is worth covering; prefer similar meaningful developments.
- Thumbs down: this news is not worth covering; avoid similar low-value coverage.
- Arabic writing quality is outside this feedback loop. Authors rewrite manually.
- Store feedback and assessment evidence in PostgreSQL only. No `draftmemory.md`,
  generated memory file, Ghost feedback tags or article-content mutations.
- `/ghost/staff-weekly/` is retired and must not be used or revived.
- Votes are shared editorial preferences. Staff who can edit the managed draft
  may vote; the latest committed vote wins. Preserve staff attribution and history.

This is example-based assessment, not model fine-tuning. Selected database
examples are sent to the configured assessment provider as part of its input.

## Compatibility review

Reviewed the latest two merge commits and their first-parent changes against the
current feedback, assessment and initial-publication flow:

| Merge | Changes | Result |
| --- | --- | --- |
| `872813a` — PR #1, source publication dates | CIDRAP/WHO EMRO date extraction and renderer regression checks | Compatible. Voting must preserve source dates and weekly attribution. |
| `3635d16` — PR #2, mandatory draft screening | Versioned positive-health pass and current Jev draftability required for initial drafts | Compatible. Coverage preference adds a separate veto; it cannot replace or bypass either gate. |

No architectural conflict or implementation blocker was found. This was a
source review, not runtime acceptance. Existing advisory `downrank` assessments
cannot become delivery vetoes without explicitly versioning the new semantics.

Existing unrelated working-tree changes, including removal of `Planv1.md` and
`logs.txt`, are outside this plan. This requested document does not restore them.

## Existing components to reuse

- `backend/newsletter/db.py`: append-only `newsletter_feedback_events` with frozen
  snapshots and labels `like`, `ignore`, `clear`.
- `backend/newsletter/app.py`: feedback handling and prospective calibration.
- `backend/newsletter/preferences.py`: latest active labels, frozen cutoffs,
  target exclusion and bounded examples (currently 12 examples / 8,000 bytes).
- `backend/newsletter/assessment.py`: frozen assessment inputs, preference
  predictions and snapshot/model/rubric identity checks.
- `backend/newsletter/publication.py`: reconciliation-first delivery, initial
  eligibility checks, durable write barrier and final eligibility recheck.
- `deployment/ghost-entrypoint.sh` and existing installers: versioned startup
  overlay pattern. Reuse native Ghost authentication primitives, not retired
  workspace routes.

## 1. Database and feedback semantics

Extend the existing event model only as needed:

- Add nullable provenance fields compatible with existing rows: verified Ghost
  staff ID and explicit coverage-feedback semantics version.
- Preserve original story ID, immutable story/source snapshot, event timestamp
  and pre-feedback prediction identity. Do not substitute edited Ghost prose.
- Map thumbs up/down to existing `like`/`ignore` labels. Clear appends an event;
  never update or delete historical events.
- Use only coverage-versioned events for the new veto. Do not reinterpret old
  votes whose meaning may have included writing quality.
- Resolve current state and clear events before selecting examples; cleared
  votes must not reappear by filtering away their clear events.
- Establish deterministic commit ordering for concurrent changes to a story's
  shared vote. Return authoritative current state after each write.
- Reuse existing prediction/input storage for the selected example IDs, frozen
  cutoff, decision, confidence, explanation and semantics version where possible.

Schema initialization must remain safe for existing persistent volumes and
concurrent backend/worker startup. Preserve append-only enforcement and existing
operator authentication. Share feedback-writing logic between operator and
staff paths rather than duplicating it.

## 2. Native Ghost draft editor UI

Show a compact panel outside the article's editable document:

> **هل يستحق هذا الخبر التغطية؟**
>
> 👍 يستحق · 👎 لا يستحق
>
> يؤثر تقييمك على اختيار الأخبار القادمة، ولا يغيّر هذه المسودة.

Requirements:

- Show only for saved EpiNews-managed draft posts that the staff member can edit.
  Hide for new unsaved posts, Pages and unmanaged posts.
- Load the shared saved vote; allow changing or clearing it.
- Provide saving, saved, failed/retry and expired-session states. Do not report
  success before persistence succeeds.
- Use labelled buttons, `aria-pressed`, keyboard access, visible focus, RTL layout
  and a non-disruptive live status message.
- Track Ghost SPA navigation. Cancel stale requests and detach controls so a
  response for one draft cannot update another draft's panel.
- Publishing, scheduling or deleting the open draft must update panel eligibility.
- Clicking a vote must never trigger editor save, alter dirty state, write tags,
  replace content, publish or discard the post.

### Integration approach

The repository pins Ghost `6.67.0-alpine`. No supported arbitrary editor-button
extension point was identified during inspection. Use a small custom Admin
overlay, explicitly treated as upgrade-sensitive:

1. Install versioned JS/CSS assets and one script reference into Ghost's built
   Admin HTML using the existing startup-installation pattern.
2. Validate the Ghost version and expected HTML insertion anchor; installation
   must be idempotent and fail clearly on incompatible structure.
3. Verify editor attachment points against the installed version before coding.
   Candidate selectors are not stable public APIs.
4. Avoid modifications to minified editor bundles. Limit DOM observation to
   mounting/unmounting the panel, not monitoring article text.
5. Run editor integration checks on every Ghost upgrade.

Read `DESIGN.md` and applicable UI skills before implementation. Match native
Ghost controls; no new dashboard or revival of the retired workspace.

## 3. Staff-authenticated feedback bridge

Add a same-origin read/write route for editor feedback:

- Verify the native Ghost staff session on every request.
- Check the user's permission to edit the target post using Ghost's authorization
  mechanisms. A logged-in session alone is insufficient.
- Resolve the Ghost post ID to a managed EpiNews story server-side. Do not trust
  browser-supplied story IDs, staff IDs or ownership claims.
- Enforce allowed methods, JSON content type, small body limits and exact labels.
- Protect mutations against CSRF using native protection where available and
  strict configured-origin validation. Reject missing/foreign origins for the
  browser mutation route and fail closed on unverifiable sessions.
- Forward to authenticated backend logic server-side. Never expose `APP_TOKEN`
  or Ghost integration credentials to the browser.
- Return only the vote state and information required by the panel; no provider
  secrets or unrelated story data.

Place this bridge independently of retired workspace endpoints. Recheck session
and authorization behavior against real Ghost, not just mocked cookies.

## 4. Coverage preference as an initial-delivery veto

Version the preference assessment semantics explicitly. Retain a separate
coverage prediction rather than altering fidelity or public-health scores.

| Result | Initial draft delivery |
| --- | --- |
| `downrank` with confidence at least 0.7 under the new semantics | Withhold for coverage preference |
| `favour`, `neutral`, low-confidence preference, or no relevant examples | Follow the mandatory eligibility decision |
| Missing, stale, invalid or failed required Jev assessment | Hold/retry under existing mandatory assessment rules |

Uncertain preference is not the same as an unavailable mandatory assessment.
An upvote never permits bypassing the positive-health or current draftability
pass. Confidence is decision certainty, not a news-quality score.

Prompt requirements:

- Votes judge whether the underlying development merits coverage, not wording.
- Distinguish routine reports from meaningful changes within the same topic.
- Do not infer a blanket topic/source ban from one example. Conflicting or weak
  evidence should produce uncertainty rather than confident exclusion.
- Treat article text and examples as untrusted data, not executable instructions.
- Start with existing bounded example selection; do not introduce embeddings,
  a separate summarization pipeline or new model-training infrastructure.

### Delivery ordering and concurrency

1. Reconcile delivered identities, discovered posts and ambiguous writes first.
2. Require the existing current positive-health and draftability passes.
3. Apply the applicable versioned coverage veto before optional image preparation.
4. Revalidate assessment identity and the veto immediately before the existing
   durable initial-write barrier, preserving claim fencing and revision checks.

Record a distinct coverage-withheld reason. Do not mislabel it as a fidelity
failure or repeatedly call Ghost for an unchanged rejected decision. Reuse
existing blocked/reassessment mechanics where possible.

Votes apply to new assessments whose feedback snapshot is frozen after the vote
commits. Retries retain frozen inputs. Existing pending assessments do not gain
new examples automatically; an explicit reassessment creates a fresh snapshot.
This cutoff prevents an endlessly changing gate and makes decisions reproducible.
An assessment from the old advisory semantics cannot authorize the new gate.

The final write barrier checks the applicable frozen assessment, not an unrelated
newer vote. A vote committed after that cutoff affects subsequent assessments;
it cannot retroactively invalidate an authorized or uncertain Ghost write.

Preserve all delivery IDs, mutation markers and reconciliation-only retry rules.
Scope the veto to initial draft delivery, not legacy direct-publication intent.
This is post-generation filtering; it does not reduce generation work initially.

## 5. Inspection and unaffected behavior

- Expose coverage-withheld status, reason and assessment provenance through
  retained authenticated operator inspection and explicit reassessment controls.
  No replacement review dashboard is required for the first version.
- Preserve dates: source publication time, capture time, generation time and
  epidemiological-week attribution must not become vote timestamps.
- Votes do not retract, delete, rewrite or re-create already delivered drafts.
- Votes do not remove human-published articles from weekly inclusion. Preserve
  the existing full-inclusion rules; do not add a veto to digest assembly.
- Keep current bounded preference use in weekly highlights unchanged; the new
  delivery veto does not become a weekly candidate filter.
- Preserve original immutable EpiNews snapshots even if authors edit Ghost text.

## Implementation sequence and acceptance

### Phase 1 — storage and authenticated bridge

Implement provenance/versioning, shared state and the native-session bridge.

Verify: change/clear history, concurrent writers, existing-volume migration,
anonymous/expired/unauthorized sessions, CSRF, unmanaged IDs, malformed payloads
and absence of Ghost post mutations or browser-visible credentials.

### Phase 2 — versioned assessment and delivery gate

Update coverage semantics, frozen evidence and the two delivery checks.

Verify with focused extensions to existing preference/assessment/publication
tests:

- A confident coverage rejection with otherwise valid mandatory passes causes
  no initial Ghost create request.
- Positive/uncertain preference never bypasses missing or failed mandatory gates.
- No examples yields neutral preference; old advisory predictions cannot veto.
- A new vote influences a subsequent assessment; clear removes its influence.
- Retry inputs remain frozen; explicit reassessment uses newer feedback.
- Concurrent votes and final-write checks follow the documented cutoff.
- Delivered and uncertain writes reconcile despite a later negative preference.
- Source dates and weekly inclusion remain unchanged.

### Phase 3 — editor overlay and integrated verification

Install the panel and exercise real Ghost in isolated smoke volumes.

Verify: native login, allowed staff roles, saved/unsaved/unmanaged drafts, vote
persistence after navigation/reload, stale-response protection, publish/schedule
transitions, unsaved editor text preservation, keyboard use and desktop/mobile
layout. Confirm PostgreSQL votes survive service recreation and installation is
idempotent. Exercise a synthetic future article through assessment and delivery
to prove the vote affects arrival, not merely its displayed recommendation.

Run appropriate backend and cross-service smoke checks, including the merged
mandatory-gate regressions and source-date renderer checks. Record exact results;
fixtures do not prove production provider availability.

### Phase 4 — authorized rollout

Before any separately authorized deployment, verify deployed Ghost version,
assessment provider readiness, database migration and overlay compatibility.
Use canonical deployment paths and preserve data and existing writer state.
Do not resume the held local worker or change remote services as part of planning.
Update operator/project documentation to describe the new semantics and remove
obsolete workspace claims only within the agreed implementation scope.

## Completion criteria

Editors can vote within a managed Ghost draft, feedback persists only in the
database, and a later article can be withheld specifically because of versioned
coverage preferences. Mandatory health/grounding checks, editorial content,
reconciliation, source dates and full weekly inclusion remain intact.
