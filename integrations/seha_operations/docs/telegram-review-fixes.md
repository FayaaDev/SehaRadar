# Telegram monetary event hold — reviewer fix

## Scope and result

Only `seha_ops/telegram.py`, `tests/test_telegram_ops.py`, this document and `evidence/telegram-review-fix*` were changed by this fix agent. Existing staged implementation and other agents' files were preserved. No commits, deployment, installs, production network/credentials, real Telegram Updates/sends, bank operations, approvals, votes or announcements were performed.

The finding reproduced: after a committed proposal claim but before any ledger commit, a restarted controller could issue and confirm a fresh nonce for the same event. Both an injected process interruption (`SystemExit`, preserving `processing`) and an ordinary exception (`RuntimeError`, preserving `uncertain`) allowed a second Store invocation before this fix. The RED matrix observed this for invoice confirmation and reimbursement alike.

## Fix

- Reuse the persisted proposal journal as an event-level hold; no new table, migration or release mechanism is required. Existing `processing`/`uncertain` rows remain authoritative after restart and expiry.
- Identify invoice confirmations by canonical expense ID and reimbursements by `reference.strip().casefold()`, matching the Store's existing reimbursement uniqueness normalization. Actor, nonce, changed evidence and reference case/whitespace/Unicode-casefold aliases do not create a different event.
- Within `BEGIN IMMEDIATE`, proposal creation fetches all prior processing/uncertain payloads of the same kind and rejects a matching logical event **before** superseding any pending row or inserting another pending intent. It does not just examine the newest row, current actor, current nonce or non-expired rows.
- Within the callback claim transaction, a still-pending legacy card must pass the same event-level check before it can become processing. A hold rejection leaves its state and callback ID unchanged.
- Return a fixed, plain Arabic error directing the founder to `/expenses` and founder review of the canonical payment record and prior proposal. It explicitly says the hold is not lifted automatically. It exposes no exception details and claims no successful ledger write.
- Preserve existing actor/chat/message/bot/nonce/expiry/snapshot/callback replay checks, pending supersession, ordinary cancellation and Store validation/duplicate guards. Cancelling a separate still-pending card cannot clear an older held journal row.

The immutable proposal preview is still sent without controls before the persistence transaction, as required by the existing receipt-binding protocol. If the event is held, no pending row or controls are issued; the safe error follows. The tests also interleave a peer controller's claim during that preview send to prove that the hold is checked after the await, inside proposal persistence rather than only in an early preflight.

This remains a payment-recording safeguard, not a bank-transfer executor or atomic exactly-once claim/ledger transaction. Reconciliation and any release remain separately reviewed founder administration; no manual release/reconciliation UI, journal-clearing path or automatic retry was added.

## Observed vertical TDD

1. Baseline: **14 Telegram tests passed**.
2. Added `test_interrupted_event_blocks_fresh_proposal_after_restart`: observed **four assertion failures**, one per invoice/reimbursement × processing/uncertain combination. Each failure was an actual forbidden fresh Store invocation, not a harness error. Implemented the proposal hold; **15 Telegram tests passed**.
3. Added `test_existing_pending_card_cannot_bypass_any_older_event_hold`: observed **four assertion failures** where an existing pending card invoked the Store despite an older hold. Implemented the callback claim hold; **16 Telegram tests passed**.
4. Added preservation/interleaving regression coverage without further production changes. Final Telegram integration: **18 tests passed**. Related native approval-UX/pagination integration: **15 tests passed**.

New regressions use real disposable SQLite Stores with synthetic native Update/Message fixtures and injected faults. `SystemExit` models the crash boundary after the durable claim and before the mutator commits; the test runner itself is not killed. Stores and controllers are reopened from the same temporary database. No bank or Telegram receipt is invented or represented as live evidence.

The restart matrix verifies an expired hold still blocks a fresh card from the other founder, including a reimbursement alias (`Held-STRASSE` / `held-straße`), changed evidence, zero retry mutator calls, no new pending row/controls, no successful confirmation text, and unchanged ledger/journal. The legacy-history matrix seeds explicitly offline pre-fix journal fixtures containing an older held row, newer unrelated held row, newer same-event cancelled row and a bound pending card. Both proposal and callback paths inspect beyond newer rows and preserve every row on rejection. Positive checks prove distinct invoices/references still complete while other events are held; canonical-reference pending supersession and cancellation followed by a fresh confirmation still work.

## Exact harness and evidence

All commands ran from:

`/home/fayaalink/.hermes/profiles/seha-bot/state/worktrees/sr-ops-003-direct`

Verified branch: `seha-bot/sr-ops-003-direct` (existing linked worktree). Existing backend image ID:

`sha256:dc96f19edd58209a91fbf39919c878d02e289db77031e1db9409fcb082466f9f`

Each test command used `set -o pipefail`, the following Docker prefix, the listed unittest arguments, and `2>&1 | tee integrations/seha_operations/evidence/<file>`:

```sh
docker run --rm --label com.docker.compose.project=epinews-smoke \
  --network none --read-only --tmpfs /scratch:rw,size=128m \
  -w /workspace -e TMPDIR=/scratch -e PYTHONDONTWRITEBYTECODE=1 \
  -e PYTHONPATH=/workspace/integrations/seha_operations:/workspace/backend:/workspace/tests/newsletter \
  -v /home/fayaalink/.hermes/profiles/seha-bot/state/worktrees/sr-ops-003-direct:/workspace:ro \
  --entrypoint python epinews-backend:fayaalink
```

| Evidence file (under `integrations/seha_operations/evidence/`) | Exact Python arguments | Observed result |
| --- | --- | --- |
| `telegram-review-fix-00-baseline.txt` | `-m unittest discover -s /workspace/integrations/seha_operations/tests -p test_telegram_ops.py -v` | 14 tests, OK |
| `telegram-review-fix-01-event-hold-red.txt` | `-m unittest discover -s /workspace/integrations/seha_operations/tests -p test_telegram_ops.py -k interrupted_event -v` | 1 test, 4 subtest failures, exit 1 |
| `telegram-review-fix-02-event-hold-green.txt` | `-m unittest discover -s /workspace/integrations/seha_operations/tests -p test_telegram_ops.py -v` | 15 tests, OK |
| `telegram-review-fix-03-claim-hold-red.txt` | `-m unittest discover -s /workspace/integrations/seha_operations/tests -p test_telegram_ops.py -k existing_pending_card -v` | 1 test, 4 subtest failures, exit 1 |
| `telegram-review-fix-04-claim-hold-green.txt` | `-m unittest discover -s /workspace/integrations/seha_operations/tests -p test_telegram_ops.py -v` | 16 tests, OK |
| `telegram-review-fix-05-final-telegram.txt` | `-m unittest discover -s /workspace/integrations/seha_operations/tests -p test_telegram_ops.py -v` | 18 tests, OK |
| `telegram-review-fix-06-related-integration.txt` | `-m unittest test_approval_ux test_vote_pagination -v` | 15 tests, OK |

For the last row only, the prefix's `PYTHONPATH` was exactly `/workspace/integrations/seha_operations:/workspace/integrations/seha_operations/tests:/workspace/backend:/workspace/tests/newsletter`, so unittest could resolve the two named test modules. Every container had the smoke ownership label, no external network, read-only worktree/root and disposable `/scratch` tmpfs. The existing authenticated loopback web-read integration runs only inside that network-none container; no production service is contacted.

Parent owns complete regression, independent re-review and task transitions. This evidence does not claim live Telegram acceptance or authorization to activate the staged plugin.
