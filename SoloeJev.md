# SoloeJev — source-first, two-question editorial assessment

Status: source implementation and isolated-smoke acceptance complete; deployed 2026-10-19 and confirmed present in production 2026-10-21. Representative live-model comparison with human labels remains unverified.
Updated: 2026-10-21.

## Current implementation and deployment status — 2026-10-21

- `SehaRadar-bvn` records the authorized deployment of `09c8910` on 2026-10-19. The prospective activation boundary is `2026-10-19T19:32:55.478912Z`; no historical replay was performed. `SehaRadar-al7` records the deployed-policy/queue inventory as completed, but its notes explicitly leave the representative saved-source/live-Jev comparison with human labels unexecuted despite the task being closed.
- The 2026-10-21 production verification in `deployment/FAYAALINK.md` confirms SoloeJev was already running with all 24 backend modules matching source. This document review did not independently inspect production or run model comparisons.
- The source implements the two-question gate, separate assessment retries, prospective cutover and exact generation/delivery binding described below. One preservation discrepancy remains: source-policy jobs bypass `worker.screen()`, including its optional embedding/advisory-duplicate processing. They do not compute those duplicate flags, while `/api/status` still reports duplicate configuration availability. This is an implementation gap against the preservation requirement, not verified feature parity.
- The following 2026-10-19 checkpoint records historical source/smoke evidence, including image IDs and service state; it is not the current runtime inventory.

## Implementation checkpoint — 2026-10-19

- Implemented `source-editorial-v1` in `backend/newsletter/source_assessment.py`, with additive job-owned persistence, prospective cutover, separate provider/uncertainty retries, bounded redacted transport diagnostics, pre-generation authorization and exact story/delivery binding. Historical rows and explicit fast-track bypass remain intact.
- Operator inspection/retry is job-scoped; a new UUID can reassess an ungenerated eligible-policy job. Generated stories retain their fixed assessment identity. Votes preserve the bound source preference prediction without reusing legacy assessment IDs.
- Built-image suite: **572 tests in 131.930 seconds, 3 skipped, 9 previously recorded date-related failure assertions across 7 methods**. All new regressions passed. A subsequently added activation/insert concurrency check passed with all **28 source-assessment tests**. The full suite remains non-green.
- `tests/newsletter/check_source_editorial_real.py` passed ten source cases, six real Ghost draft/action flows, null-confidence diagnostics, uncertainty retry/hold, privacy and exact persistence after PostgreSQL/MySQL/Ghost/backend/UI/held-worker recreation. Renderer/generation HTTP and Jev transport were synthetic; Ghost HTTP was real. Evidence prefix `epinews-smoke-source-editorial-20261019-r3`; fingerprint `7bc64d8f98303f51c605120f16fc57b8501d8ba7c3dd5b9b3c449e6e41165eb7`.
- Backend and held worker share built image `sha256:aa8feaca78bf85d0697c65c891947df4df56f7196f42dd7ffb7c9683fecb2604`, without application source mounts. Smoke is stopped with worker Created; normal Mac data remains untouched.
- At this source/smoke checkpoint, no production access, deployment, history replay, commit or push had occurred. Deployed-policy/queue inventory and representative saved-source comparison with human labels were pre-rollout requirements; see the current status above for their subsequent disposition. See `deployment/OPERATORS.md` and `deployment/FAYAALINK.md`. `Planv1.md` remains deleted as requested.

## Goal and agreed scope

Replace classifier.dev and the separate post-generation significance assessment with one direct TypeSafe/Jev assessment of the saved original source. Ask exactly two questions:

1. **Is this about public health?**
2. **Does it fit our editorial preferences?**

Generate the Arabic brief only after the article qualifies. Human editors retain the final decision through Ghost and Telegram. Preserve **like → publish the managed draft** and **ignore → permanently delete the managed draft**, including their existing first-action, replay and uncertain-write behavior.

This file records the feature contract, historical implementation plan and current consistency notes. Operational controls and deployment evidence are in `deployment/OPERATORS.md`, `deployment/FAYAALINK.md` and the referenced Beads tasks. `Planv1.md` was intentionally deleted; do not recreate it.

## Why change

On 2026-10-19, eight captured articles retired after classifier failures, including five in the reported six-hour window. All sixteen historical classifier attempts returned HTTP 200. A diagnostic request returned the health label from `inclusionai/ling-3.0-flash` with `confidence: null` and `scores: null`.

Classifier.dev documents unscored results and its fallback implementation returns null confidence when usable token probabilities are absent. Our code rejects null confidence but collapses that condition into “classifier unavailable.” Historical response bodies were not retained; the provider's internal reason for changing serving paths remains unverified.

Direct Jev removes this intermediary and its model-fallback behavior. It does not eliminate provider failures, so useful response diagnostics remain part of the change.

## Intended flow

```text
ChangeDetection discovery
  → durable saved source capture
  → source freshness check
  → freeze source and editorial-preference evidence
  → one direct Jev request containing both questions
  → persist and validate both answers
  → qualify / exclude / hold
  → Arabic brief generation for qualifying sources
  → durable Ghost draft delivery
  → human editing and like/publish or ignore/delete
```

The existing `telegram-source-v1` fast-track keeps its explicit bypass of automatic screening/assessment. Do not silently route those requests through this new gate.

## Question and decision contract

Use two independent typed Choice questions in the same request, sharing the saved source state. Reuse the installed TypeSafe SDK and configured pinned Jev model; do not add another provider or an automatic LLM fallback.

### 1. Is this about public health?

- Answers: `public_health` / `not_public_health`.
- Include population health, disease and outbreaks, prevention, health systems/services/policy, environmental health, and research with a public-health connection.
- Do not require a major development, novelty, unusual severity or a separate newsworthiness/significance score. Routine surveillance and periodic reports can qualify.
- Individual wellness or clinical stories qualify only when their actual subject has a public-health connection; avoid a blanket rejection merely because an individual appears in the story.
- Unreadable or insufficient source evidence must not become a confident negative judgment.

### 2. Does it fit our editorial preferences?

- Preserve existing answer meanings: `favour`, `neutral`, `downrank`.
- Reuse frozen voting examples and the existing editorial-memory version/provenance where available. Judge the underlying coverage subject, not Arabic wording.
- Missing memory alone does not imply no evidence when examples exist, and missing examples do not negate supplied memory. With neither available, use the existing deterministic neutral behavior.
- Keep this decision independent of public-health relevance. A favourable preference cannot make a non-public-health article eligible.
- Human votes remain explicit publication/deletion actions as well as saved preference evidence; model preference never publishes or deletes an article.

### Eligibility

| Result | Action |
| --- | --- |
| `public_health` at confidence ≥ 0.70, with a valid preference result and no confident downrank | Allow Arabic generation |
| `not_public_health` at confidence ≥ 0.85 | Exclude before generation; preserve source and assessment |
| `downrank` at confidence ≥ 0.70 with preference evidence, unless already excluded as confident non-public-health | Withhold from generation, including when health is uncertain; preserve source and assessment |
| Public-health answer below its applicable threshold, without a confident preference downrank | Assessment uncertainty hold |
| Weak/uncertain preference evidence without a confident downrank | Do not invent a preference veto; public-health gate still applies |
| Missing/invalid answer, probabilities or confidence; failed provider request | Technical assessment hold, distinct from editorial exclusion |

Retain the existing asymmetric health thresholds and confident-downrank policy initially. Confidence measures decision certainty, not article quality. Validate numeric values and typed answer consistency; never substitute 1.0 or infer confidence from a label.

Both answers must validate before any decision, including deterministic neutral preference replacement when no preference evidence exists. Decision precedence is: technical validation failure → hold; confident non-public-health → exclude; confident evidenced downrank → withhold; confident public-health → allow; otherwise → uncertainty hold (`source_assessment.validate_result`).

## Durable execution and retries

- Assess jobs before a generated story exists. Current `newsletter_assessments` rows are story-owned: do not create placeholder stories or rewrite historical assessment identities to fit the new ordering.
- Add a minimal job-owned durable assessment record, reusing existing assessment/provider, validation and preference helpers where their contracts fit. Store the frozen source/input hash, capture identity, policy/model version, preference-evidence version, answers, probabilities, timestamps and attempt history.
- Version the new policy explicitly, for example `source-editorial-v1`. Existing `positive-health-v1`, `draftability-v1` and `public-health-significance-v1` evidence cannot authorize this new policy.
- Fence claims and result writes against the job, capture and assessment identity. Freeze preference evidence across a request's retries; a later explicit reassessment gets a new identity.
- A provider failure must not consume an Arabic-generation attempt. Claim assessment work separately; increment generation attempts only when starting the generation stage. Preserve the existing two-attempt generation limit.
- Reuse assessment-owned uncertainty handling: one retry after 30 seconds, then an assessment hold requiring a qualifying explicit request. Keep provider-failure backoff separate; failures do not become editorial rejection or generation retirement.
- Resume a qualifying job using its saved valid assessment. A generation retry must not purchase a new assessment unless its frozen inputs or policy are no longer applicable.
- Preserve lease recovery, atomic story/completion/outbox writes and activation rules. Recheck freshness after expensive work and before initial Ghost creation.
- Initial delivery must require the exact qualifying source assessment, not the old classifier pass or post-generation significance result. Reconcile existing delivered or uncertain identities before any new gate and never recreate deleted Ghost posts.

## Response diagnostics

Capture diagnostic evidence at the actual direct Jev transport/validation boundary, including failed responses that never reach SDK parsing:

- Assessment/job identity, attempt, timestamp, duration and configured/returned model.
- HTTP status, content type and provider request ID when supplied.
- Response body capped at **16 KiB**, with explicit truncation and original byte count when known.
- Distinct reason codes for missing confidence, invalid structured output, HTTP rejection, timeout and connection failure. A transport failure has no response body; represent that explicitly.
- Retain structured evidence per failed attempt so a later success cannot erase it, and emit a correlated structured warning to existing service logs. Reuse the project's operational-evidence foundation if it exists at implementation time; do not build the monitoring dashboard in this change.
- Redact configured credentials and authorization material before persistence/logging. Do not enable blanket SDK wire logging, log request headers or duplicate full source texts into diagnostics. Keep diagnostic bodies out of public endpoints.

Regression tests must exercise the exact observed null-confidence response and demonstrate that the evidence explains the failure. Retain diagnostics for the new Jev path even though classifier.dev is removed; temporary classifier-specific instrumentation is unnecessary if the replacement ships together.

## Compatibility and transition

1. Inventory deployed code, configuration and actual queue state read-only before rollout. Local source and production have historically differed in assessment versions; do not infer the deployed policy from this checkout.
2. Remove classifier.dev calls and configuration from the active automatic path. Remove active significance/descriptive-score questions and the post-generation automatic assessment queue. Preserve historical rows, model/rubric versions and read-only inspection.
3. Keep manual vote state, native Ghost/Telegram authorization, feedback/memory provenance, managed-draft actions and publication reconciliation unchanged.
4. Activate the new policy prospectively with a persisted cutover boundary. Already-claimed work must finish under its recorded policy or be explicitly handed off while writers are held; never mix policies within a claim.
5. Do not automatically reopen retired classifier failures, reassess history, enroll historical articles or reset delivered/uncertain publication barriers. Inventory pre-cutover undelivered jobs/drafts and present any proposed transition IDs for explicit approval.
6. Preserve unrelated features, weekly inclusion, source dates, images and Telegram announcements. Initial source-image capture remains possible before selection; AI image generation retains its publication-dependent rules.
7. Keep historical retry/reassessment controls interpretable by policy version. A historical story-level assessment request must not silently invoke the new job-level policy or release held legacy content.

Known preservation gap: `backend/newsletter/worker.py` routes source-policy work around `screen()`, which owns both the retired classifier call and optional advisory-duplicate processing. Duplicate computation is therefore absent on this lane; retained embedding settings and `/api/status` configuration reporting do not establish that it runs.

## Implementation sequence

1. **Trace and freeze contracts:** inspect nested agent instructions, current assessment/preference/worker/publication callers, schema constraints and deployed versions. Map concrete files and update canonical planning references when available.
2. **Add source-owned assessment persistence:** compatible migration, immutable inputs, fenced claims, append-only attempts and assessment-owned retry/hold states; preserve existing schemas and evidence.
3. **Implement two-question direct Jev evaluation:** source-only inputs, existing preference evidence, explicit policy version, validation and bounded response diagnostics.
4. **Reorder worker and delivery gates:** assessment before generation, no classifier.dev or significance call on the new path, separate generation attempt accounting, qualifying-assessment reuse and cutover-aware delivery checks.
5. **Update operator inspection/configuration/docs:** show factual exclusion/uncertainty/technical states, preserve historical inspection, document retired classifier settings and deployment/cutover procedure.
6. **Verify in isolated smoke:** complete the acceptance checks below and record evidence/blockers before requesting production rollout.

## Verification and acceptance

Use only Docker project `epinews-smoke`, fresh isolated fixture volumes where required, and synthetic provider transport. Keep the normal Mac stack stopped and hold the smoke worker except during scoped processing checks.

- Public-health pass + neutral/favour generates one Arabic brief and one managed Ghost draft.
- Confident non-public-health or confident preference downrank performs no generation or Ghost creation. Routine relevant reports are not rejected by a hidden significance/novelty rule.
- Missing preference evidence behaves neutrally; conflicting/weak preferences cannot become a fabricated confident downrank. Positive preference never bypasses public-health rejection or uncertainty.
- Null/missing/non-finite/string confidence, unknown labels, malformed JSON, 429/5xx, timeout and oversized bodies produce distinct saved diagnostics. Verify body limits, truncation, credential redaction and absence of a body on transport failure.
- Assessment failures do not spend generation attempts. Uncertainty retries once then holds; provider retries retain their own backoff. Retry/restart/expired-claim tests preserve evidence and prevent stale writes or duplicate generation/delivery.
- Both questions are sent in one direct Jev request using saved original source and frozen preferences. No classifier.dev or post-generation significance request occurs on the new automatic path.
- Real smoke Ghost/Telegram action checks: like publishes the same managed draft; ignore permanently deletes it; first accepted action wins; callback replay, manual edits and uncertain outcomes preserve existing barriers. Deleted identities are not recreated.
- Verify fast-track bypass, activation/no-backfill, freshness rechecks, existing delivery reconciliation, weekly inclusion and relevant image/announcement regressions.
- Recreate smoke PostgreSQL/backend/held worker and relevant Ghost services; confirm frozen assessments, failures, holds, votes and delivery markers survive. Run the relevant backend regression suite and report any pre-existing failures separately.
- Controlled transport verifies integration, not real Jev accuracy. The planned pre-rollout representative saved public-health/non-public-health comparison remains outstanding after deployment: assess without generation/publication, compare the two decisions with human labels and record model behavior. Deployment does not satisfy this acceptance check.

## Rollout boundary

The original plan required separate production approval after source/smoke acceptance. `SehaRadar-bvn` records that approval and the 2026-10-19 deployment, including the user's backup waiver; the current status above supersedes the original pending-rollout wording. This document authorizes no further production changes. For subsequent deployments, follow the production runbook for coordinated backups, holding writers, additive migration, explicit Compose files, backend/worker image alignment and health/privacy checks. Do not replay the eight retired articles without a separate approved scope.

Rollback must preserve new evidence and historical identities. Restore matching code/configuration only under a documented queue-policy handoff; do not let an old worker claim new-policy jobs blindly or remove persistent data to roll back.

## References

- Existing integration: `backend/newsletter/{source_assessment,screening,assessment,worker,publication,preferences,editorial_memory,db}.py`.
- Source-policy regressions: `tests/newsletter/test_source_{assessment,worker,publication,operator}.py` and `tests/newsletter/check_source_editorial_real.py`; related screening, assessment, draft-action and Telegram suites remain relevant.
- Implementation/deployment evidence: `SehaRadar-1vc`, `SehaRadar-bvn`, `SehaRadar-al7` and the 2026-10-21 production verification in `deployment/FAYAALINK.md`.
- Related durable work: `SehaRadar-urq` (classifier incident investigation), `SehaRadar-8hr.6` (broader attempt instrumentation; coordinate shared evidence, without expanding this change into dashboard work).
- Provider behavior: <https://classifier.dev/llms.txt> and <https://github.com/mrmps/classifier-dev/blob/HEAD/src/index.ts>.
- Direct typed decisions: <https://docs.typesafe.ai/primitives/choice.md>.
