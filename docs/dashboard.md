# Decision Monitoring Dashboard — Initial Plan

## Status

**Proposal only.** This document defines an initial implementation direction for a private decision-monitoring dashboard. It does not authorize code changes, schema migrations, deployment, provider calls, changes to the news worker, or publication actions.

## Goal

Give authorized SehaRadar reviewers one place to inspect every material pipeline decision and, where policy permits, record a human override without losing the original automated record.

The dashboard must answer, for every article/job:

1. What was captured and when?
2. What did the health Classifier decide, with which version and confidence?
3. What did Jev decide, with which model, rubric, inputs, result, and attempts?
4. What pipeline state followed each decision?
5. Did a human override a decision, who did so, why, and what is effective now?
6. Did an override trigger a permitted follow-up such as a reassessment, hold, or draft delivery?
7. Jev perference with embeddings.
## Boundaries and source of truth

- **PostgreSQL is the source of truth** for pipeline state, automated decisions, human overrides, and the audit trail.
- **The backend API is the only dashboard write path.** The browser must not connect to PostgreSQL directly.
- **Ghost remains the editorial CMS.** It owns edits, publication, scheduling, and deletion of Ghost posts.
- **Hermes Kanban remains the work tracker.** It is not a pipeline-decision database.
- Existing immutable snapshots, claim fencing, lease recovery, source freshness rules, Ghost reconciliation, and publication barriers remain intact.
- The dashboard must not expose provider credentials, tokens, raw internal configuration, or unrestricted captured source text.

## Current foundation

The backend already stores most of the necessary pipeline context in PostgreSQL:

- `newsletter_jobs` holds the captured article/job, lifecycle state, source publication date, relevance score, and relevance version.
- `newsletter_events` provides a chronological job event trail.
- `newsletter_assessments` holds frozen Jev inputs, model/rubric identity, result, confidence, and status.
- `newsletter_assessment_evaluations` preserves accepted Jev evaluations as append-only attempt history.
- Publication and draft-action tables preserve delivery state and mutation barriers.

The main gap is a unified, reviewable record for **every classifier outcome** and a first-class, append-only record for **human overrides**. The current relevance fields alone cannot show the complete classifier decision history, reason, actor, or effective override.

## Proposed data model

### 1. `newsletter_decisions`

Append-only ledger for automated decisions. One row represents one evaluated decision attempt.

Suggested fields:

- `id`
- `job_id` and nullable `story_id`
- `stage`: `classifier` or `jev`
- `decision_key`: stable idempotency identity for the evaluated input/version
- `engine`, `model_or_version`, and `policy_version`
- `input_reference` and `input_hash`; reference existing frozen snapshots rather than duplicating large source text
- `outcome`: for example `pass`, `reject`, `inconclusive`, `failed`
- `confidence`, where relevant
- `reason_code` and bounded structured `result`
- `assessment_id` for Jev decisions where applicable
- `attempt`, `created_at`, and `completed_at`

Jev's existing assessment tables remain canonical for frozen Jev input/result detail. The decision ledger can either reference them or be exposed through a PostgreSQL view that normalizes Jev and classifier records into one timeline. The implementation should choose one canonical-write path and avoid duplicate contradictory records.

### 2. `newsletter_decision_overrides`

Append-only human override ledger. It must never overwrite an automated decision.

Suggested fields:

- `id`
- `decision_id` and `job_id`/`story_id` for efficient filtering
- `action`: `allow`, `block`, `hold`, `request_reassessment`, or another explicitly approved action
- `reason_code` and required reviewer note
- authenticated `actor_id` and actor display/audit metadata
- `policy_version`
- `created_at`
- optional `supersedes_override_id` for an explicit replacement chain
- idempotency/request identity and result metadata

A database constraint and trigger should prevent update/delete of finalized decision and override rows. Corrections must be new records that reference the prior entry.

### 3. Effective-decision projection

Create a read model or SQL view that resolves the current workflow result without hiding history:

1. Start from the latest valid automated decision for the active story/job revision and policy/model version.
2. Apply only a valid, authorized override permitted for that exact decision scope.
3. Expose both the original outcome and the effective outcome.
4. Mark stale decisions clearly when the story revision, policy, or model/rubric version no longer matches.

The projection must be deterministic and must not make an old positive decision valid for a newer story revision.

## Override policy

Human overrides need narrow, explicit semantics. Initial proposed actions:

- **Classifier allow:** permit the article to proceed through the normal downstream path after a classifier reject/hold.
- **Classifier hold/block:** stop further automatic processing pending review.
- **Jev request reassessment:** enqueue a new explicit assessment against the current immutable snapshot when that is permitted.
- **Jev allow/block:** change the workflow outcome only when an approved policy explicitly permits it.

An override must not:

- rewrite Jev or Classifier output;
- bypass source-freshness checks, uncertain-write barriers, or Ghost reconciliation;
- recreate delivered/deleted Ghost content;
- publish an article automatically;
- turn a stale assessment into a current pass;
- silently release a hold without a recorded actor and reason.

The exact authorization model, permitted roles, override actions, and whether one or both founders must approve high-impact actions require a separate product decision before implementation.

## Backend design

### Decision writers

- Extend `screening.py` to persist a classifier decision attempt for successful, rejected, inconclusive, and failed evaluations.
- Reuse `assessment.py` and existing assessment tables for Jev; add a normalized decision reference/view instead of storing duplicate Jev payloads.
- Use the same transaction as the relevant job/publication transition wherever possible.
- Preserve retries as separate attempts, never as an in-place update of historical result data.

### Authenticated API

Add a dedicated authenticated backend surface, separated from public routes and Ghost editor behavior:

- `GET /api/monitoring/jobs` — paginated job list and filters.
- `GET /api/monitoring/jobs/{job_id}` — full timeline, decisions, overrides, and permitted actions.
- `POST /api/monitoring/decisions/{decision_id}/overrides` — create an authorized override.
- `POST /api/monitoring/jobs/{job_id}/reassess` — request a policy-permitted reassessment.

The API should enforce server-side authorization and validate every state transition. It should return safe, bounded, redacted data and use cursor pagination for large histories.

## Dashboard design

The dashboard is a separate private, authenticated interface over the backend API. It should not be added to the retired staff workspace or replace Ghost's editor.

### Initial screens

1. **Queue**
   - jobs awaiting review, blocked/held jobs, rejected jobs, and recently overridden decisions;
   - filters by date, source, stage, outcome, confidence band, decision version, and reviewer;
   - counts derived from the API rather than hard-coded totals.

2. **Job detail**
   - ordered timeline: capture → classifier → generation → Jev → publication/Ghost state;
   - decision cards with model/version, confidence, reason, input references, and result summary;
   - override cards showing actor, time, reason, previous outcome, effective outcome, and downstream effect;
   - safe links to the source and the related Ghost draft when one exists.

3. **Override dialog**
   - explicit action and mandatory reason;
   - summary of the decision being overridden and its current revision/version;
   - confirmation of the exact allowed follow-up;
   - clear rejection for stale, unauthorized, delivered, uncertain, or otherwise ineligible actions.

## Delivery phases

### Phase 0 — policy and inventory

- Confirm what counts as a reviewable decision and which human roles may override each stage.
- Inventory existing PostgreSQL tables, data retention, authenticated routes, and production deployment boundaries.
- Define the minimum safe fields shown to reviewers and redaction policy.
- Decide whether Jev appears through a normalized SQL view or duplicated ledger references; choose one canonical path.

### Phase 1 — durable ledger and read API

- Add additive PostgreSQL schema and append-only protections.
- Record classifier decisions for all outcome types.
- Normalize existing Jev evidence into the monitoring read model without rewriting history.
- Implement authenticated, paginated read endpoints and database-backed audit queries.
- Add migration, compatibility, and persistence tests.

### Phase 2 — read-only dashboard

- Build the private job queue and detail timeline.
- Validate permissions, redaction, empty/error/loading states, desktop/mobile usability, and pagination.
- Verify that visible decisions match the PostgreSQL records exactly.

### Phase 3 — controlled overrides

- Implement one narrowly scoped override action at a time.
- Require actor identity, reason, idempotency, authorization, and append-only audit history.
- Test duplicate submissions, stale decision/revision, unauthorized actor, race conditions, restart/recovery, and blocked/uncertain delivery states.
- Add additional actions only after the first action is accepted.

### Phase 4 — operational acceptance

- Validate backup/restore retention of decisions and overrides.
- Verify service-recreation persistence in isolated smoke infrastructure.
- Perform founder acceptance using real authorized accounts on explicitly selected test records.
- Deploy only with separate approval; no dashboard plan approval authorizes production rollout or worker changes.

## Acceptance criteria

Before the first production rollout, the implementation must demonstrate:

- Every new Classifier and Jev decision can be traced from a job to its source/versioned inputs and outcome.
- A reviewer can distinguish original AI outcome from effective workflow outcome.
- Overrides are immutable, attributed, reasoned, authorized, and idempotent.
- An override cannot bypass independent safety boundaries or cause unintended Ghost mutation/publication.
- Job timelines, filters, and counts are derived from real persisted data.
- Unauthorized, stale, repeated, and conflicting actions are rejected safely.
- Decision/override history survives backend and database recreation in the isolated smoke environment.
- Production deployment, service restart, provider invocation, and live article action remain separately approved steps.

## Open decisions

- Which exact roles can view the dashboard and submit overrides?
- Which override actions, if any, require both founders' approval?
- Should the first release permit only holds and reassessment requests, or also allow a classifier/Jev rejection to proceed?
- How much source/model evidence may be displayed while preserving privacy and avoiding credential/prompt exposure?
- Will the dashboard live under the existing authenticated backend/host or as a separately deployed private service?
- What retention and export policy applies to decision records and reviewer notes?
