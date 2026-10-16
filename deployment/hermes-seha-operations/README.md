# Native Seha operations — staged only

This directory is a Hermes native plugin, not a second Telegram consumer. `register(ctx)` registers a factory using `ctx.register_platform_handler('telegram', factory)`; the factory attaches python-telegram-bot command/callback handlers to the gateway's existing application. It reads no Telegram credentials and starts no polling/background task.

## Runtime prerequisites after separate deployment approval

- Active profile `seha-bot`; resolve profile paths through `get_hermes_home()`.
- Existing Hermes Telegram adapter/python-telegram-bot runtime.
- The reviewed `integrations/seha_operations` directory on the gateway's Python import path, exposing **the same** `seha_ops.store.Store` used by the web board and report process. Do not vendor a second Store.
- Canonical database: `$HERMES_HOME/state/seha-operations/operations.sqlite3`. Configure the web server against that exact file; the report CLI uses it too. There is intentionally no plugin-local path override.
- Existing native voting plugin plus the staged approvals plugin for direct menu routing. At click time the operations plugin resolves `application.bot_data['seha_votes']` and `['seha_plans']`. Handlers receive the original native Update and context, with no synthesized user, callback, vote or approval. Missing optional handlers produce explicit `/votes` or `/plans` instructions instead.

Do **not** copy this into a live profile, enable it, alter service environment or restart the gateway without separate authorization. This artifact has not been activated.

## User commands

`/ops` shows tasks, awaiting me, add task, plans, Votes, expenses and report. `/tasks`, `/waiting`, `/expenses`, `/report` read canonical data. `/addtask`, `/taskupdate`, `/expense`, `/confirmexpense`, `/reimburse` accept a JSON object after the command; examples and safeguards are in `integrations/seha_operations/docs/T03.md`.

Only human founders Fayaa `7123797904` and Dab `242367638` in group `-5042654924` administer tasks/accounting. `/ops` and the Votes route are not founder-only: the original Votes handler retains membership checks and original publishing/deleting action semantics. The menu itself never casts votes.

Monetary confirmation/reimbursement persists an identity-bound proposal in the canonical database before attaching controls. Only the originating founder may confirm/cancel on the exact bot/chat/message for ten minutes. A consumed nonce cannot be replayed. Uncertain processing is deliberately not automatically retried. No money is transferred.

Messages explicitly use empty `parse_mode` (never JSON null), disable previews, preserve literal HTML-like text, and split ordinary long output by UTF-16 units. Sensitive proposals are bounded and never silently truncated.

See `integrations/seha_operations/evidence/telegram-*.txt` for isolated Docker test output. Runtime PTB constructors are controlled stubs in smoke tests; no real Telegram Update has been injected or message sent.
