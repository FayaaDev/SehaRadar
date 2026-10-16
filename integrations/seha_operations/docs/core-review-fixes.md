# Core reviewer fixes (source only)

Worktree: `/home/fayaalink/.hermes/profiles/seha-bot/state/worktrees/sr-ops-003-direct`; branch `seha-bot/sr-ops-003-direct`. No commits, activation, production calls, credentials, package installs, worker edits/restarts, or database schema/journal-mode changes.

## Fixed defects and observed RED → GREEN

1. **Task edit identity after refresh:** `render()` clears the edit target together with rebuilding the blank form. Real Chrome selects Task A, explicitly refreshes or records an invoice (which triggers refresh), fills the blank form and saves a new task. Task A's entire record remains unchanged. Both refresh paths failed by overwriting A before the fix. Evidence: `core-review-fix-01-red.txt` → `core-review-fix-01-green-fixed-harness.txt`.
   - The first attempted GREEN (`core-review-fix-01-green.txt`) encountered an existing browser harness race: login DOM was available before external app.js finished loading. Both Chrome tests now wait for document readiness before submitting login. The failed run remains preserved rather than presented as passing.
2. **Explicit payment evidence:** `confirm_expense()` requires payer, paid_on and nonblank evidence in its *new fields*, validates them before merging the invoice, and retains the existing one-way confirmation guard. Invoice-source evidence cannot satisfy omitted payment evidence. HTTP tests exercise a previously populated payer/source invoice with omitted payer/date/evidence, whitespace evidence and empty fields; reject with 400 and preserve the exact state and audit count. Complete new payment fields still succeed. Evidence: `core-review-fix-02-red.txt` → `core-review-fix-02-green.txt`.
3. **Complete web-state snapshot:** `Store.read_state()` reads tasks, expenses and reimbursements in one explicit deferred read transaction. `/api/state` uses this result; its summary is calculated from precisely those returned expense/reimbursement rows using the existing 80-digit Decimal accounting helper. Standalone `expense_summary()` retains its own consistent read snapshot and uses that same arithmetic. No WAL or permanent database settings were added. An HTTP reader is paused between task and expense reads while another thread stages a task update, confirmation and reimbursement. The RED response mixed old tasks with new ledger rows; GREEN returns a coherent snapshot. The test waits only a bounded interval before allowing the reader to finish, then joins the writer *after* the request returns, avoiding rollback-journal reader/writer deadlock. Evidence: `core-review-fix-03-red.txt` → `core-review-fix-03-green.txt`.
4. **Invalid Unicode scalar input:** central `text()` validation rejects non-UTF-8-encodable surrogate strings as safe `OpsError` input errors before persistence. HTTP raw escaped `\ud800`, low-surrogate task edits, invoice creation, confirmation and reimbursement writes return 400 instead of SQLite encoding exceptions/disconnects. HTTP and direct-store regressions check unchanged state/audit; healthy authenticated state reads and valid Arabic/emoji remain supported. Evidence: `core-review-fix-04-red.txt` → `core-review-fix-04-green.txt`.

All evidence paths above are relative to `integrations/seha_operations/evidence/`. Each defect's failing test was executed before its production fix, in vertical RED → minimal GREEN order.

## Repeatable exact commands

Run from the worktree root. Targeted backend tests used this command prefix:

```sh
docker run --rm --label com.docker.compose.project=epinews-smoke --network none \
  --read-only --tmpfs /scratch:rw,size=128m -w /workspace \
  -e TMPDIR=/scratch -e PYTHONDONTWRITEBYTECODE=1 \
  -e PYTHONPATH=/workspace/integrations/seha_operations:/workspace/integrations/seha_operations/tests:/workspace/backend \
  -v "$PWD:/workspace:ro" --entrypoint python epinews-backend:fayaalink \
  -m unittest TEST_TARGET -v
```

Targets for each RED/GREEN pair:

- 02: `test_web.WebTests.test_http_confirmation_requires_new_payment_fields_not_invoice_source`
- 03: `test_web.WebTests.test_http_state_is_one_snapshot_during_concurrent_ledger_writes`
- 04 (both targets in the same command): `test_web.WebTests.test_http_lone_surrogates_are_client_errors_without_task_or_ledger_mutation test_store.StoreTests.test_lone_surrogates_are_rejected_centrally_before_persistence`

Real Chrome target 01:

```sh
docker run --rm --label com.docker.compose.project=epinews-smoke --network none \
  --read-only --tmpfs /scratch:rw,size=512m -w /workspace \
  -e TMPDIR=/scratch -e HOME=/scratch -e PYTHONDONTWRITEBYTECODE=1 \
  -e PYTHONPATH=/workspace/integrations/seha_operations:/workspace/integrations/seha_operations/tests:/workspace/backend \
  -v "$PWD:/workspace:ro" --entrypoint python3 epinews-browser:fayaalink \
  -m unittest test_web.WebTests.test_browser_refresh_resets_task_edit_identity_with_blank_form -v
```

Full core regression (actual result: **19 tests, OK, no skips**; `core-review-fix-05-browser-core.txt`):

```sh
docker run --rm --label com.docker.compose.project=epinews-smoke --network none \
  --read-only --tmpfs /scratch:rw,size=512m -w /workspace \
  -e TMPDIR=/scratch -e HOME=/scratch -e PYTHONDONTWRITEBYTECODE=1 \
  -e PYTHONPATH=/workspace/integrations/seha_operations:/workspace/backend \
  -v "$PWD:/workspace:ro" --entrypoint python3 epinews-browser:fayaalink \
  -m unittest discover -s /workspace/integrations/seha_operations/tests -p 'test_[sw]*.py' -v
```

Complete operations regression at this checkpoint (actual result: **72 tests, OK, 2 Chrome-only skips**; `core-review-fix-06-operations.txt`; both Chrome tests passed in the separate core run):

```sh
docker run --rm --label com.docker.compose.project=epinews-smoke --network none \
  --read-only --tmpfs /scratch:rw,size=128m -w /workspace \
  -e TMPDIR=/scratch -e PYTHONDONTWRITEBYTECODE=1 \
  -e PYTHONPATH=/workspace/integrations/seha_operations:/workspace/backend:/workspace/tests/newsletter \
  -v "$PWD:/workspace:ro" --entrypoint python epinews-backend:fayaalink \
  -m unittest discover -s /workspace/integrations/seha_operations/tests -p 'test_*.py' -v
```

Additional concurrency repetition: **10/10 tests passed**, with each writer finishing after the HTTP reader released its snapshot (`core-review-fix-07-concurrency-repeat.txt`). This used the targeted backend prefix above followed by:

```sh
-c 'import unittest; names=["test_web.WebTests.test_http_state_is_one_snapshot_during_concurrent_ledger_writes"]*10; result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromNames(names)); raise SystemExit(not result.wasSuccessful())'
```

Scoped `git diff --check` passed for all five changed core source/test files. Repository-wide `git diff --check` reports an existing blank line at EOF in `evidence/pagination-21-scope.txt:9`; that unrelated evidence file was left untouched.

Actual output was retained with `set -o pipefail; COMMAND 2>&1 | tee EVIDENCE_PATH`. Parallel Telegram fixes belong to the other agent and are not claimed as this core patch. No broad PostgreSQL suite was run; parent owns aggregate verification. Reports/bootstrap/pagination/approval source logic is unchanged. Task tracker remains open.
