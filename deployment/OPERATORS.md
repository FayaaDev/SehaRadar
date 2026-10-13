# SehaRadar operators

`Planv1.md` → **Current implementation authority — SehaRadar-kbs** defines
Ghost-only rollout. Ghost `/ghost/` owns daily editing, publication, scheduling
and discard. Commands below operate saved snapshots and independent pipeline
queues; they never edit Ghost posts.

`/admin`, `/admin/` and every legacy admin deep/asset link redirect to `/ghost/`;
`frontend/` is archival and not bundled. Story PATCH/approve/reject are retired
unconditionally with HTTP 410 in both modes. The authenticated commands below
remain available; the CLI has no story-edit/approve/reject command. Local retirement
runtime verification is pending for SehaRadar-kbs.6, and final remote rollout
requires explicit user authorization.

`NEWSROOM_GHOST_ONLY=true` remains an opt-in generation policy: newly
activation-eligible stories receive automatic draft intent regardless of
`NEWSROOM_REQUIRE_APPROVAL`. Legacy false has no editorial UI; approval-required
snapshots stay pending without automatic intent or an approval endpoint, while
approval-disabled generation retains direct-publication intent. Mode changes never
reset existing intent or authorize historical backfill; use the scoped migration
procedure only for explicitly approved IDs.

## Authenticated HTTP CLI

Run from repository root with Python 3.10+; this CLI uses only the standard library.
Load `APP_TOKEN` privately into the environment. Never supply tokens as command
arguments, paste them into tickets, or enable shell tracing. `--base-url` accepts
an HTTPS origin or loopback HTTP origin; redirects are refused. The CLI fails
closed without a token and does not echo HTTP error bodies. API authentication
must remain enabled on the server.

```sh
export PYTHONPATH=backend
python3 -m newsletter.operator --base-url http://localhost:8090 status
```

Set `NEWSROOM_OPERATOR_URL` to omit `--base-url`. Normal local origin is
`http://localhost:8080`; the authorized test-server tunnel uses
`http://localhost:8090`. HTTP commands can use the tunnel without SSH execution.

### Sources, watches and topics

```sh
python3 -m newsletter.operator sources
python3 -m newsletter.operator source-add 'Agency feed' 'https://agency.example/feed.xml'
python3 -m newsletter.operator source-set WATCH_UUID paused
python3 -m newsletter.operator source-set WATCH_UUID enabled
python3 -m newsletter.operator sync
python3 -m newsletter.operator topics
python3 -m newsletter.operator topic-add 'Topic' --description 'Model guidance'
python3 -m newsletter.operator topic-set TOPIC_ID 'Topic' --description 'Replacement guidance'
python3 -m newsletter.operator topic-delete TOPIC_ID
```

Source IDs are ChangeDetection watch UUIDs. ChangeDetection owns advanced watch
settings (selectors, cadence, fetch backend, credentials); use its own authenticated
UI for these, then `sync` to import authoritative watch details. The existing
newsroom API supports creation and enabled/paused state only. Topic-set replaces
both name and guidance; omitting description clears it. Deletion rejects referenced
topics and the final topic. Manual sync forces discovery and can enqueue new
generation work; it is not a read-only health check.

### Inspect and recover one domain

```sh
python3 -m newsletter.operator status
python3 -m newsletter.operator jobs
python3 -m newsletter.operator events JOB_ID
python3 -m newsletter.operator stories
python3 -m newsletter.operator story STORY_ID
python3 -m newsletter.operator assessment STORY_ID
python3 -m newsletter.operator generation-retry JOB_ID
python3 -m newsletter.operator assessment-retry STORY_ID
python3 -m newsletter.operator assessment-retry STORY_ID --request-id STABLE_UUID
python3 -m newsletter.operator publication-retry STORY_ID
```

- **Generation:** retry unfinished work using saved evidence where available.
  Completed jobs cannot regenerate. Retrying a skipped job explicitly bypasses
  health screening. Active claims reject retry until lease recovery.
- **Assessment:** inspect the compact saved-snapshot assessment returned by the
  authenticated story API. Plain retry resumes a failed current assessment with
  frozen inputs. A stable UUID requests a new assessment with newer context;
  reuse that UUID after a lost response. Assessments never regenerate or enqueue
  publication. Full frozen evidence/result provenance remains in PostgreSQL;
  the existing HTTP API exposes the summary, not a full-provenance endpoint.
- **Publication:** retry only an existing outbox row. This requests identity/revision
  reconciliation and preserves uncertainty barriers. It cannot force-create.
  Processing rows reject retry; handed-off rows remain Ghost-owned. A blocked
  uncertain write needs Ghost identity/revision inspection. If no confirming post
  exists, retry remains blocked; never clear the barrier or delete the outbox.

`publication_status='published'`, publication count `published`, and a Ghost post
ID mean **handoff complete**, including draft-origin delivery. They do **not** mean
currently public. `ghost_status` is original intent. `story` explicitly reports
live public state as unknown. Inspect current status in Ghost; the HTTP API does
not supply a live-state endpoint. Later Ghost edits are not reflected in snapshots.

A transport timeout leaves a mutation outcome unknown. Inspect before repeating.
Publication retries reconcile; stable assessment request UUIDs replay safely.
Feedback, source creation and sync have no general request deduplication: check
their current state before repeating a lost-response call.

### Explicit feedback, calibration and weekly drafts

```sh
python3 -m newsletter.operator feedback STORY_ID like
python3 -m newsletter.operator feedback STORY_ID ignore
python3 -m newsletter.operator feedback STORY_ID clear
python3 -m newsletter.operator calibration
python3 -m newsletter.operator digests
python3 -m newsletter.operator digest-prepare
```

Feedback labels the original saved snapshot, not later Ghost edits. Relabel/clear
changes future examples without rewriting history, completed assessments or
existing issues. Publishing/discarding in Ghost never implies a label. Calibration
uses first non-clear labels and predictions saved before first feedback; agreement
counts only confident directional predictions, with model/rubric and weekly cohorts.

Manual digest preparation builds/resumes one draft for the completed news week.
Only delivered managed identities confirmed currently published in Ghost qualify;
failed Ghost reads fail closed. Freeze current edited content and canonical URLs
before selection, using source date (otherwise generation date) for the news week,
not Ghost publication date. Scheduled/draft/deleted posts must not qualify merely
because handoff completed. Retry keeps frozen inputs and existing issue identity.
Medical-fact/advice sections remain manual; no external email is sent.

Social remains disabled in the current installation. This CLI does not offer sends
or resends. Uncertain social deliveries require explicit editor resend consent
through the existing API if separately authorized; publication retry is unrelated.

## Scoped pending migration — preparation only until authorized rollout

Migration uses the installed backend dependencies and `DATABASE_URL` inside the
backend container. It does not call initialize, change activation, approve stories,
regenerate snapshots, or alter assessment history. An additive
`newsletter_migration_runs` ledger is created under activation lock `710301` only
by `prepare`; no central schema hook is required. Back up this table with PostgreSQL.

Execution requires `NEWSROOM_GHOST_ONLY=true`, configured/enabled publication, and
`process_publication(story_id=...)` whose claim **and expired-claim recovery** are
scoped to that exact ID. The global worker must be held for controlled rollout;
the migration makes one scoped attempt per selected ID, never drains the outbox.
Keep unrelated background publication writers held during inventory/execution.

Local invocation examples (do not run against user data without authorization):

```sh
docker compose exec -T backend python -m newsletter.migration inventory
docker compose exec -T backend python -m newsletter.migration dry-run --ids 12 19
docker compose exec -T backend python -m newsletter.migration prepare --run-id RUN_UUID --ids 12 19
docker compose exec -T backend python -m newsletter.migration audit --run-id RUN_UUID
docker compose exec -T backend python -m newsletter.migration resume --run-id RUN_UUID
docker compose exec -T backend python -m newsletter.migration audit --run-id RUN_UUID
```

Use a real stable UUID for `RUN_UUID` and approved IDs, not the example IDs. Remote
commands must use the `paramiko-test-server` helper and the installation's
`/opt/seharadar-test/compose.sh` wrapper; do not deploy or start services via these
examples. Keep the local worker held. Deployment and coherent backup are rollout
gates owned by the main integration task.

1. Immediately before authorized rollout, hold writers, take coherent
   PostgreSQL/MySQL/Ghost-content backup, and retain rollback images/configuration.
2. Run **inventory**: a repeatable-read, read-only report of exact eligible IDs,
   activation timestamps, original job/revision/capture, outbox identity/state/lease,
   and per-story exclusions. **dry-run** restricts the report to supplied IDs and
   reports missing IDs. Neither command creates a ledger or changes queues.
3. Get explicit approval of the exact ID set. Eligible means pending, undelivered,
   completed capture/generation, created at/after persisted publication activation
   and no later than inventory cutoff. Rejected, approved, handed-off, historical,
   public-intent, processing and uncertain/blocked rows are excluded. Inventory and
   preparation exclude every processing row, including an expired claim.
4. **prepare** rechecks that exact set under story/outbox locks and persists a
   fresh inventory and IDs atomically. Any missing/ineligible ID rejects the whole
   preparation. Same UUID/set replays the original ledger; a changed set is refused.
   Preparation creates no delivery intent. Audit the stored set before execution.
5. **resume** processes only persisted IDs. It rechecks eligibility and frozen
   snapshot identity/revision and frozen/checkpointed outbox identity before any
   recovery or insertion. Only an expired, identity-matched, non-ambiguous processing
   claim already in the prepared run may reach scoped publication recovery. Live
   claims, missing leases, changed snapshots/identities and write barriers remain
   untouched. Resume does not clear claims itself.
   New draft intent sets `ghost_only=true`. An eligible legacy draft gets only that
   metadata flag set under the same story/outbox locks before delivery, enabling
   initial Jev tag preparation. Content, identity, availability/backoff and uncertainty
   markers are preserved; the publisher owns subsequent claim/delivery transitions.
   Enqueue and its identity checkpoint commit before Ghost is called. A crash
   resumes from those durable records. No synthetic review/approval event is added.
6. **audit** is read-only: compare durable IDs/inventory/outcomes with current
   per-ID state. Successful delivery is handoff, not a live publication claim.
   Verify at most one Ghost identity per selected story and inspect current status
   in Ghost. Compare unrelated queues, snapshots, jobs and existing Ghost content
   with the backup/inventory; they must remain untouched by migration.

An ambiguous write blocks resumption for that story. Inspect Ghost and request
`publication-retry` only for the selected ID to reconcile; while the worker is held,
an authorized operator can invoke `process_publication(story_id=ID)` to perform
that exact reconciliation. No absent post proves non-delivery. If reconciliation
confirms handoff, audit records completion; otherwise retain the barrier and block.
Public intent is never converted to draft. Missing/changed outbox identity after a
checkpoint blocks rather than creating a replacement. Failed draft delivery retains
its backoff; resume later, or explicitly request a selected-ID publication retry.
Blocked/changed stories do not prevent processing other selected IDs. Resume makes
one attempt per ID and can return pending/failed/blocked outcomes; command success
does not mean all handoffs completed. Assessment deferral and retry backoff may
require a later resume. These commands do not authorize rollout.
