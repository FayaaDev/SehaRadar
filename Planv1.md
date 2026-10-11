# Implementation plan: SehaRadar with Jev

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

### Editorial calibration

Use a small, editor-labelled set of saved health articles covering:

- Official outbreak updates.
- Strong and preliminary research.
- Unsupported or overstated briefs.
- Repeated coverage.
- Material corrections and new developments.

Compare Jev’s verdicts and ordering with editorial judgment. Treat fixture success and live-provider quality as separate verification.

### Release sequence

1. Deploy additive schema and code with assessment disabled.
2. Verify embeddings are disabled in the effective configuration.
3. Enable Jev for an agreed calibration sample.
4. Review results and refine the rubric if needed.
5. Enable assessment for newly generated pending stories.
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
- Verification and editorial calibration pass.

**Scope boundary:** the previously identified digest/Ghost-correction gap should remain a separate follow-up, keeping this release focused on assessment and review.
