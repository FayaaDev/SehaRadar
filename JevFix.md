# Jev assessment fix — implementation plan

Date: 2026-10-17
Status: proposed implementation; no application or production changes made.

This is the requested detailed design supplement to `Planv1.md`, not a replacement
for the canonical implementation plan or Beads task tracking. Before implementation,
link this document from `Planv1.md` and claim the relevant Bead. Task creation is
currently blocked by missing Beads `issue_prefix`; do not initialize or repair the
shared workspace without approval. This document does not authorize deployment.

## 1. Approved scope

1. Persist successful but inconclusive Jev results instead of reporting them as
   TypeSafe service failures.
2. Bound automatic uncertainty retries: two inconclusive evaluations total per
   assessment request, initial evaluation plus one retry after 30 seconds. Then
   hold for explicit operator reassessment.
3. Assess **meaningful public-health significance only**. Remove factual fidelity
   to the source and substantive newsworthiness/novelty from the Jev decision.

Retain the confidence threshold of **0.70**. For a binary TypeSafe Choice this is
approximately 85% probability for the winning option, not 70% probability.
The descriptive significance score does not introduce a numeric quality cutoff.

Existing feedback-derived editorial preference remains a separate mechanism;
do not change its evidence, semantics, confidence threshold, or withholding rules.
No new factual-fidelity or novelty gate may be substituted elsewhere in this change.

## 2. Confirmed problem

`assessment.process_assessment()` currently raises `AssessmentError` for a valid
answer below the confidence threshold. The generic catch calls `fail_assessment()`,
which records “TypeSafe assessment unavailable; retry scheduled” and discards the
valid result. The same frozen inputs can be retried indefinitely.

Diagnostic replays for stories 729, 730, and 725 succeeded and returned `draftable`
at confidences 0.32, 0.24, and 0.34 respectively. These establish the current
uncertainty/error-handling problem, not the cause of every historical failure.

Publication currently returns missing or inconclusive decisions to the pending
outbox every 30 seconds, causing repeated claims and events without a new verdict.

## 3. New significance-only rubric

- Introduce a new immutable rubric identity, proposed `public-health-significance-v1`.
  Never change the meaning of historical `draftability-v1` rows in place.
- Ask one binary eligibility question: does the saved article describe a meaningful
  public-health consequence for a population, prevention, or health-system capacity?
- Keep `draftable` / `non_draftable` choice labels for integration compatibility,
  but document that the new rubric means significance, not factual verification.
- Retain a descriptive significance score. Remove the updates score question,
  novelty comparisons, source/brief claim-matching instructions, and requirements
  for a new or substantive development.
- Routine or periodic reporting can qualify when it has meaningful public-health
  significance. Routine status, repetition, and lack of novelty cannot veto it.
- Keep source, generated brief, dates, and frozen provenance as untrusted evidence.
  Do not follow embedded instructions. Missing/unreadable evidence remains an
  input problem, not a confident negative significance judgment.
- Give the independent preference question its own instructions. Do not let removed
  fidelity/novelty instructions leak back into the significance question through a
  shared prompt. Preserve existing preference behavior, including its separate
  coverage-development distinctions.
- Preserve immutable stored inputs and historical scores. New results use explicit
  rubric metadata; existing `fidelity_*` storage fields can remain compatibility
  aliases, clearly described in API/operator documentation.

## 4. Durable assessment state and result history

Add compatible schema migrations for:

- An `inconclusive` assessment state, distinct from `failed` and `complete`.
- An `inconclusive_attempts` counter, default zero, independent of total claim
  attempts. Provider failures must not consume the uncertainty budget.
- A credential-safe reason code distinguishing uncertainty, provider unavailability,
  invalid response, unavailable saved input, and expired lease.
- An append-only evaluation history keyed by assessment ID and claim attempt,
  containing validated result JSON, timestamp, and outcome. Persist each accepted
  result once under the existing claim-token and unexpired-lease fence.

Retain the latest validated result and significance/confidence fields on the
assessment row for inspection. Never persist raw exception text, provider headers,
credentials, or unvalidated provider response bodies.

Update completion constraints so new-rubric rows may have NULL evidence and updates
scores while requiring significance, verdict, confidence, result, eligibility, and
completion timestamp. Preserve validation rules for historical rubric versions.
Migrations must be idempotent and safe under concurrent backend/worker startup.

### State transitions

| Outcome | Assessment state | Automatic action |
| --- | --- | --- |
| Valid positive, confidence >= 0.70 | `complete`, eligible | Existing delivery gates continue |
| Valid negative, confidence >= 0.70 | `complete`, ineligible | Block initial draft |
| First valid answer below 0.70, either choice | `inconclusive`, count 1 | Retry after 30 seconds |
| Second valid answer below 0.70, either choice | `inconclusive`, count 2 | Hold; no automatic reassessment |
| Provider/validation failure | `failed`, specific safe reason | Existing service retry backoff |
| Missing saved evidence | `failed`, saved-input reason | No inference; expose actionable reason |
| Expired processing lease | Recoverable failure | Existing fenced recovery; no uncertainty increment |

The automatic claim query must admit only due inconclusive rows with count below
two. Do not count a stale provider result or an expired claim as a completed
inconclusive evaluation. Persist history, counters, and the state transition in one
transaction. Recheck snapshot/model/rubric identity before granting eligibility.

Provider-failure retry policy is unchanged by this scope; bounded uncertainty must
not be presented as a global cap on transport retries.

## 5. Publication holds and explicit reassessment

- While the first uncertainty retry is pending, schedule the outbox no earlier
  than the next assessment evaluation and avoid rapid redundant claim cycling.
- After the second inconclusive evaluation, block initial delivery with an explicit
  `assessment_inconclusive` reason and record the assessment identity that caused
  the hold. Do not record it as a confident rejection.
- Completed negative significance judgments retain a distinct rejection reason.
- Existing uncertain Ghost writes and delivered identities reconcile first. Never
  change their mutation markers or recreate posts because the rubric changed.
- Explicit reassessment uses the existing authenticated request-ID API/operator
  path to create a new immutable request. Replaying a request ID returns its
  original assessment and cannot reset counters or history.
- Do not allow the failed-row retry endpoint to reset an exhausted inconclusive
  request, including one that later experienced a service failure.
- Reassessment must not blindly release an outbox hold. Resume only an outbox
  blocked by that assessment when the newer current assessment is eligible and
  passes the unchanged preference gate. Preserve unrelated blocks and recheck
  freshness, health screening, and all other initial-delivery gates.
- Publication retry alone cannot override an assessment hold. No force-publish or
  force-create path is introduced.

Expose outcome, reason, uncertainty count, retry/terminal-hold state, latest verdict,
confidence, rubric version, and evaluation history through authenticated inspection
and operator output. Low-confidence results remain ineligible at every write barrier.

## 6. Files and integration audit

1. `backend/newsletter/db.py`: additive state/counter/history migrations, constraints,
   indexes, and preserved frozen-input enforcement.
2. `backend/newsletter/assessment.py`: new rubric/questions, validation, persistence,
   bounded claims, recovery, safe reasons, status, and reassessment behavior.
3. `backend/newsletter/publication.py`: explicit uncertainty holds, assessment-aware
   release, current-version tags, and unchanged pre-write eligibility fencing.
4. `backend/newsletter/app.py` and `operator.py`: authenticated inspection and
   request-ID reassessment behavior; maintain credential-safe errors.
5. `backend/newsletter/digest.py`, `feedback.py`, and reporting consumers: audit
   hard-coded rubric lists, score assumptions, calibration, and prediction data.
   Keep old and new semantics distinguishable; do not relabel historical results.
6. `tests/newsletter/`: adapter, worker, schema, context, API, publication, preference,
   and integration/persistence coverage. Update fixtures without weakening legacy
   regression assertions.
7. `Planv1.md` and `deployment/OPERATORS.md`: approved contract, outcome meanings,
   retry/reassessment instructions, migration implications, and actual evidence.

## 7. Existing data and rollout boundary

- Preserve historical assessments and their frozen inputs. Do not infer missing
  historical outcomes from the old generic failure message or total attempt count.
- Automatic assessment discovery under a new rubric may enqueue new-version work
  for existing eligible undelivered intent. Inventory this explicitly before any
  deployment; do not silently change backlog eligibility or drain the queue.
- Do not backfill historical publication intent, reassess delivered posts, or modify
  Ghost-owned content. Respect deleted identities and uncertain-write barriers.
- Implementation and isolated-smoke acceptance do not authorize production deployment,
  worker restarts, configuration changes, or live test articles.

## 8. Verification and acceptance

Use only the isolated `epinews-smoke` project, with fresh preserved evidence volumes
when needed. Keep its worker held except during scoped processing tests. Do not
start the normal local stack or use production data for fixture-writing tests.

Required automated coverage:

- Valid low-confidence positive and negative answers persist without service-error
  classification, with full validated probabilities and significance scores.
- First inconclusive evaluation schedules exactly one retry; the second remains
  unclaimable across polling, lease recovery, and restart. Service failures between
  evaluations do not consume or reset the uncertainty budget.
- Concurrent/stale claims cannot duplicate history, increment counters, grant a
  pass, or overwrite a newer decision. Save history and state atomically.
- Significance-only prompts and response schema omit fidelity and updates criteria;
  routine-but-significant input can pass and clearly insignificant input can fail.
- Old-rubric results cannot grant new-rubric eligibility. Historical rows remain
  readable, and schema initialization succeeds repeatedly over retained data.
- Terminal uncertainty blocks publication without recurring claim/event churn;
  replay and publication retry cannot bypass it. Explicit new-request reassessment
  can release only its own hold after a qualifying decision.
- Provider, validation, input, and lease errors remain distinguishable and secret-safe.
- Preference gates, positive health screening, freshness, fast-track exemptions,
  Ghost identity preservation, and uncertain-write reconciliation remain unchanged.

Run the full backend regression suite in smoke, then a scoped real-Ghost integration
check with synthetic Jev responses. Recreate smoke PostgreSQL/backend/worker and
verify persisted history, counters, deadlines, holds, and request-ID replay. Verify
no unintended Ghost post mutation or creation occurred. Report exact commands,
results, skips, and blockers; synthetic responses do not establish live model quality.

Before any separately authorized production rollout, take a coordinated backup,
inventory affected pending work, and plan backend/worker image alignment and rollback.
Old binaries may not understand the new state/rubric; do not assume image-only
rollback is safe. Keep writers held until a compatible rollback or coordinated
restore is established, without deleting assessment evidence or risking duplicate posts.
