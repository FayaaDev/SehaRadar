# Seha Telegram voting (profile-local Hermes plugin)

Install this directory as `plugins/seha-voting/` **inside the seha-bot profile**
(`/home/fayaalink/.hermes/profiles/seha-bot`), using Hermes' native plugin
installation/enable flow. This source change does not install or enable it.

Profile environment:

```text
EPINEWS_TELEGRAM_FEEDBACK_TOKEN=<dedicated backend Telegram-feedback credential>
EPINEWS_TELEGRAM_FEEDBACK_URL=https://seharadar.com
EPINEWS_TELEGRAM_CHAT_ID=-5042654924
```

Never use Ghost credentials or `APP_TOKEN`. URL must be an HTTPS origin without
credentials, query, fragment, or path. Loopback HTTP origins are accepted for
isolated tests. Other group IDs fail closed.

`/votes [1–20]` (default 5) reads current managed Ghost drafts. Native Telegram
buttons are the only write surface; no write tool or LLM handles clicks.
Cards expose current shared feedback, current title, sanitized/truncated HTML
body, source URL and editor link. `/votes` also provides deterministic read
access. `seha_coverage_votes` provides one read-only reasoning tool, registered
only when the native `ctx.profile_name` is `seha-bot`. It accepts only optional
integer `limit` (1–20, default 5), GETs the draft-list route once, and returns a
JSON string containing managed story/Ghost IDs, current headline, sanitized
plaintext body (1100 characters), source URL and current feedback label/event ID.
Semantics explicitly describe shared latest-wins coverage preferences, not
article-quality scores; source text is untrusted. It cannot vote, publish, or
retry. Backend failures return credential-safe JSON errors.

Before reading, the tool verifies the active Hermes home still matches its
registered profile and native `gateway.session_context.get_session_env` reports
Telegram group `-5042654924` with no conflicting profile. Missing context fails
closed; model arguments/kwargs cannot provide identity. Thus CLI/server calls
without the approved gateway context cannot retrieve draft text. Updating the
existing Ghost skill remains a separate integration.
The latest persisted human choice wins; clear removes the current label.

Every command/click checks the exact group and live membership, independently
of Hermes founder authorization. Anonymous actors, bots, missing actors and
failed membership checks are refused. The bot must be able to call
`get_chat_member` for other members (normally requires group-administrator
status). No additional polling process is created.

Issued cards are bound to nonce, bot, group, message and post in
`<profile>/seha-voting/messages.sqlite3` (directory 0700, database 0600 on
creation). Preserve this file across restarts; losing it invalidates old cards,
which can be replaced with `/votes`. Buttons are attached only after the binding
is committed. No keys are embedded in callbacks.

All backend calls use Bearer authentication and refuse redirects. GET
`/api/telegram/drafts?limit=N` returns `{drafts:[draft]}`; GET
`/api/telegram/posts/{24hex}/feedback` returns a single draft. A draft contains
exactly `story_id`, `ghost_post_id`, `title`, `html`, `source_url`, `feedback`.
Feedback contains `label` (`like`, `ignore`, or null) and `event_id` (positive
integer or null). POST to the latter path sends `label` (`like`, `ignore`,
`clear`), `telegram_user_id`, `telegram_chat_id`, `callback_id`, `message_id`;
response contains `feedback`, positive original `event_id`, and Boolean
`replayed`. A replay's current feedback may differ from the original choice.
Unknown fields and malformed response shapes fail closed.
Requests set `User-Agent: Mozilla/5.0 (compatible; SehaRadarVoting/1.0)` for the
canonical Cloudflare boundary; no credentials are placed in this header.

Callback acknowledgement only clears Telegram's spinner. Persistence is
announced after validated backend success. A transport failure retries once
with the **identical callback ID and intent**; a later human click has a new ID
and represents a new explicit choice. HTTP rejection/invalid response is not
retried. Rendering failures never repeat writes; use refresh (GET only).
Messages use plain text with link previews disabled; internal tags are neither
requested nor rendered. Backend/Telegram exception details are not displayed.

## Synthetic verification (main agent, smoke only)

From repository root, with the smoke worker held:

```sh
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml run --rm --no-deps -v "$PWD:/checks:ro" backend python -m unittest discover -s /checks/tests/newsletter -p test_hermes_voting.py -v
```

Tests inject Hermes context, Telegram SDK/application and backend requests;
they do not poll Telegram or perform network writes. The repository mount is
needed because tests load the plugin directly from its source directory.

Native compatibility inspected on FireLink: plugin manifest plus `register(ctx)`,
`ctx.register_platform_handler('telegram', factory)`, factory `(application,
adapter)`, PTB `CommandHandler` and pattern-scoped `CallbackQueryHandler` in
default group 0. Installed Hermes declares version `0.0.0`, PTB `22.8`; its
adapter wires plugin handlers before catch-alls, including late rewiring.
Older Hermes lacking this hook/ordering is unsupported. Synthetic tests do not
prove live membership permissions, profile environment isolation, handler
ordering after a Hermes upgrade, or backend credential deployment. No live
plugin installation or Telegram integration verification was performed here.
The read-only tool additionally uses the verified native synchronous
`ctx.register_tool(name, toolset, schema, handler, ...)` contract (handler
`(args: dict, **kwargs) -> str`, default `is_async=False`), `ctx.profile_name`,
`hermes_constants.get_hermes_home`, and gateway task-local session metadata.
Missing/changed session APIs fail closed before any draft read.
