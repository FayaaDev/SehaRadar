# Seha Telegram voting (profile-local Hermes plugin)

Install this directory as `plugins/seha-voting/` **inside the seha-bot profile**
(`/home/fayaalink/.hermes/profiles/seha-bot`), using Hermes' native plugin
installation/enable flow. This source change does not install or enable it.

Include the sibling `monitoring_logging.py` when installing/copying `__init__.py`;
it is a standalone stdlib copy of `backend/newsletter/monitoring_logging.py`.
Keep the two copies byte-for-byte synchronized when changing the shared handler.
Optional profile `MONITORING_LOG_PATH` enables identity-only JSONL logging at
plugin import; missing/broken setup emits one fixed stderr diagnostic and leaves
the plugin running. Use one writer per persistent log path. Mount its directory
read-only into the monitor and configure a `MONITORING_PROBES` `kind: "log"`
entry for the file. Optional `MONITORING_LOG_GROUP` supplies the monitor's readable
GID (producer must belong to it); pre-existing directories must be traversable.
The handler owns size rotation within its 4 MiB producer budget, with no age-based expiry.
Independent `source_task`, `image_task`, `announcement_task` and `reply_task`
heartbeats mean their actual pass completed, not successful delivery. Native
Telegram polling health remains unavailable here: the poller belongs to Hermes.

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

`/stats` has no arguments and reports six-hour Fayaalink discovery, acquisition
failures, captured articles and job-linked `source-editorial-v1` Jev activity
with separate timestamp windows (see [statistics semantics](../sehastats.md)).
It runs only the reviewed fixed
`/srv/apps/source/SehaRadar/deployment/sehastats.sh` command through `/bin/sh`;
that command uses a production PostgreSQL transaction explicitly marked read-only.
The handler applies the same exact group and live-membership checks as `/votes`,
does not expose command stderr, and returns a generic failure message if the
fixed script or its bounded expected output cannot be verified. It cannot write,
deploy, restart a service, or operate on individual articles.
Cards expose current shared feedback, current title, sanitized/truncated HTML
body, source URL and editor link. `/votes` also provides deterministic read
access. `seha_coverage_votes` provides one read-only reasoning tool, registered
only when the native `ctx.profile_name` is `seha-bot`. It accepts only optional
integer `limit` (1–20, default 5), GETs the draft-list route once, and returns a
JSON string containing managed story/Ghost IDs, current headline, sanitized
plaintext body (1100 characters), source URL and current feedback label/event ID.
Semantics describe human draft actions, not article-quality scores;
source text is untrusted. The tool cannot vote, publish, delete, or
retry. Backend failures return credential-safe JSON errors.

Before reading, the tool verifies the active Hermes home still matches its
registered profile and native `gateway.session_context.get_session_env` reports
Telegram group `-5042654924` with no conflicting profile. Missing context fails
closed; model arguments/kwargs cannot provide identity. Thus CLI/server calls
without the approved gateway context cannot retrieve draft text. Updating the
existing Ghost skill remains a separate integration.
Buttons show only **👍** and **👎**: a new like publishes the saved managed draft
without rewriting its content; a new ignore permanently deletes it. Every current
human group member may act; the first accepted action wins across Ghost and
Telegram. Historical feedback and operator feedback cause no publication/deletion
or backfill. Clear/refresh legacy callbacks are ignored. `/votes` retrieves fresh
cards; action results replace cards without buttons.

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
`story_id`, `ghost_post_id`, `title`, `html`, `source_url`, `feedback`, and
`action` (null or the action result below).
Feedback contains `label` (`like`, `ignore`, or null) and `event_id` (positive
integer or null). POST to the latter path sends `label` (`like`, `ignore`,
`clear`), `telegram_user_id`, `telegram_chat_id`, `callback_id`, `message_id`;
response contains `feedback`, positive original `event_id`, Boolean `replayed`,
and `action`. The action result contains `ghost_post_id`, `status` (`published`,
`deleted`, `uncertain`, or `failed`), and a public `url` when published (no URL
when deleted). Replay reconciles the existing action; it does not repeat a write.
Unknown fields and malformed response shapes fail closed.
Action POSTs (`feedback` and legacy `publish`) use a 180-second timeout;
reads and other requests use eight seconds.
Requests set `User-Agent: Mozilla/5.0 (compatible; SehaRadarVoting/1.0)` for the
canonical Cloudflare boundary; no credentials are placed in this header.

Callback acknowledgement only clears Telegram's spinner. Persistence is
announced after validated backend success. A transport failure retries once
with the **identical callback ID and intent**; a later human click has a new ID
but cannot override an accepted action. HTTP rejection/invalid response is not
retried. Rendering failures never repeat writes; use `/votes` for fresh cards.
Messages use plain text with link previews disabled; internal tags are neither
requested nor rendered. Backend/Telegram exception details are not displayed.

Legacy publish callbacks remain supported; **نشر** is not a new-card button.
POST `/api/telegram/posts/{24hex}/publish` sends the same Telegram provenance
fields without `label` and returns exactly `ghost_post_id`, `status` (`published`),
and `url`. Backend publication changes only status with Ghost's current `updated_at`.
A persisted per-post action barrier preserves the first accepted action. Failed
or uncertain barriers remain held; replay only reconciles. Preserve feedback,
evidence, delivery IDs and callback history. Deleted identities are never recreated,
and manual unpublication does not permit republishing through a replay.
Confirmed publication replaces the card with `تم النشر` and its public link,
without buttons. The bot holds no Ghost key and its reasoning tool stays read-only.

## Automatic managed-draft announcements

The backend inserts announcement intent in the successful Ghost finish transaction;
historical deliveries are not backfilled. There is no webhook. One native
`ctx.spawn_task(coro, name="seha-draft-announcements")` loop per registration checks
the backend every two seconds using the existing PTB `application.bot`. It adds no
dependencies, scheduler, Telegram polling consumer or application startup hooks.
Hermes supervises and cancels the task on unload/reload. The platform factory may
run before application initialization/connect, on reconnect/new applications and
during late rewiring: it updates the current application/adapter reference and
starts a task only if the previous task is missing/done. Reads and sends run only
for native profile `seha-bot`, a running application and a connected adapter. The
same-current-application/connection guard is checked again after awaited reads,
immediately before sending.

Authenticated protocol (all responses require exactly the specified keys):

- GET `/api/telegram/announcements` → `{posts:[24hexIDs]}`, at most 20 oldest
  pending items. Subsequent ticks drain larger backlogs.
- POST `/api/telegram/announcements/{post}/claim` with `{token:24hexNonce}` →
  `{draft:draftOrNull}`. The backend checks current managed-draft eligibility and
  transitions pending to sending. The same token may recover a lost claim response;
  another token conflicts. Null means no send.
- POST `/api/telegram/announcements/{post}/receipt` with
  `{token,status,message_id}` → `{status:'sent'|'pending'|'uncertain'}`. Sent requires
  a positive message ID; failed/uncertain require null. Failed returns pending;
  identical receipts may be replayed. Backend sending rows never requeue themselves.

The existing `messages.sqlite3` has a separate `outbound` table keyed by bot, group
and post; manual `/votes` cards do not suppress automatic announcements. The claim
token is committed before requesting the claim, and a sending barrier is committed
before calling Telegram. A crash/cancellation during sending or an ambiguous
Telegram exception becomes uncertain on recovery, with **no resend**. This favors
avoiding duplicate cards over guaranteed delivery when an outcome cannot be known.
NetworkError, TimedOut and unknown errors are ambiguous. Only definite Telegram
BadRequest, Forbidden or RetryAfter failures requeue after acknowledgement, using a
fresh token and a persisted backoff of at least 30 seconds (or longer retry_after,
including timedelta values).

Successful sends atomically commit the message ID and existing nonce/card binding
before attaching the two-button 👍/👎 keyboard. Known message IDs retry only
receipt/keyboard operations, never sendMessage. A lost receipt response replays the
same receipt; an already-applied keyboard is accepted idempotently. Unfinished local
receipts/keyboard operations are recovered before new candidates; one item's failure
does not stop other items. No SQLite transaction spans an await. Preserve this
database across restarts: losing outbound state loses the local recovery evidence,
while the backend still holds any sending barrier. Exception logs use a fixed
credential-safe warning without exception details or draft text.

## Verification procedure (main agent, smoke only)

This README describes the current source contract, not production deployment or
verification. The main deployment agent records production checks separately.

From repository root, with the smoke worker held:

```sh
docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml run --rm --no-deps -v "$PWD:/checks:ro" backend python -m unittest discover -s /checks/tests/newsletter -p test_hermes_voting.py -v
```

Tests inject Hermes context, Telegram SDK/application and backend requests;
they do not poll Telegram or perform network writes. The repository mount is
needed because tests load the plugin directly from its source directory.
Coverage includes announcement bindings/buttons, repeated ticks/restarts, lost
claims/receipts, interrupted sends, definite versus ambiguous errors and backoff,
backlogs over 20, bot-scoped persistence, connection guards, factory rewiring and
native supervised-task cancellation. These are synthetic checks; actual Ghost
finish-transaction insertion is verified separately by the backend/end-to-end suite.

Native compatibility inspected on Fayaalink: plugin manifest plus `register(ctx)`,
`ctx.register_platform_handler('telegram', factory)`, factory `(application,
adapter)`, PTB `CommandHandler` and pattern-scoped `CallbackQueryHandler` in
default group 0. Installed Hermes declares version `0.0.0`, PTB `22.8`; its
adapter wires plugin handlers before catch-alls, including late rewiring.
Native `ctx.spawn_task(coro, name=...)` creates a supervised task in the running
loop; plugin unload/reload cancels it. Native adapter state is `is_connected` and
PTB application state is `running`; Hermes does not call PTB `post_init` here.
Older Hermes lacking this hook/ordering is unsupported. Synthetic tests do not
prove live membership permissions, profile environment isolation, handler
ordering after a Hermes upgrade, or backend credential deployment. No live
plugin installation or Telegram integration verification was performed here.
The read-only tool additionally uses the verified native synchronous
`ctx.register_tool(name, toolset, schema, handler, ...)` contract (handler
`(args: dict, **kwargs) -> str`, default `is_async=False`), `ctx.profile_name`,
`hermes_constants.get_hermes_home`, and gateway task-local session metadata.
Missing/changed session APIs fail closed before any draft read.

## Manual `#source` fast-track intake

In group `-5042654924`, a current human member may send a **new** text message
or media caption containing the exact, case-sensitive hashtag `#source` and
HTTP(S) article links. Example:

```text
#source https://example.org/article-one https://example.org/article-two
```

`#sources`, `#source2`, `#source_name`, `word#source` and `##source` do not
match. Visible Telegram URL entities and hidden `text_link` targets are read;
entity offsets/lengths are decoded as UTF-16 code units, including text after
emoji. Visible HTTP(S) text without entities also works. The fallback removes
sentence punctuation and unmatched closing parentheses; native URL entities
retain their exact target. Each distinct normalized URL is submitted separately;
malformed URLs receive independent failures. A hashtag without links receives an
invalid-link reply. Anonymous senders, bots, wrong groups and failed live
membership checks produce no intake. The same membership rules as voting apply.

**Receiving ordinary group messages is required:** disable bot privacy through
BotFather (`/setprivacy`), or make the bot a group administrator that receives
ordinary messages. Follow Telegram's re-add instructions when changing privacy.
`/votes` working alone does not establish that hashtag messages/captions reach
the bot. Verify both with a human in isolated acceptance testing. The native
PTB `MessageHandler` is installed in default group 0 after `/votes` and voting
callbacks, before Hermes' ordinary-message catch-all under the existing native
factory ordering. Its filter is `UpdateType.MESSAGE & (Regex | CaptionRegex)`;
the handler additionally requires `update.message` and no `edit_date`. Edited
messages/captions are ignored even when they add `#source` or new links.
Replay of a saved message never adds links or changes its original actor.

### Supplied Markdown/text attachments

Send a **new document** named `.md` or `.txt` with caption `#source`. The
current-human membership check runs before intake or download. The native
caption handler above receives documents before Hermes' media catch-all; no
separate consumer is needed. The document must be strict UTF-8, contain no NUL,
and fit **400000 bytes and 100000 characters**. Telegram's declared message/file
sizes and the downloaded output are bounded. Missing sizes and other extensions
are rejected. MIME type is not trusted as proof of UTF-8.

Example file:

```text
Headline: Public-health report
Source: https://example.org/original-report
Image: https://example.org/photo.jpg

The full source article goes here.
```

Exactly one standalone `Source: HTTP(S)-URL` line is required, using the existing
URL validation. `Headline:` supplies the optional title; otherwise the first
`# heading` does. Titles must contain a letter/number and fit 500 characters.
Metadata labels are case-insensitive. The body must contain letters/numbers
outside Source/Headline/top-level-heading/Image metadata lines. The **entire
decoded file is sent verbatim** as `source_text`, with optional `source_title`;
it is not truncated or rewritten. Only the `Source:` URL is submitted. Image
metadata and caption links do not become additional sources for a document.
For a new URL the backend saves this capture without fetching the remote page.

The existing SQLite message reservation commits the native `file_id` before
download; additive `source_intake` columns retain `file_id`, `source_text`, and
`source_title`. Download uses native `bot.get_file` and `File.download_to_memory`
with timeouts and a bounded output buffer. Restart before download resumes that
file; restart after capture retries the identical saved payload without another
download. Edits and message replays cannot replace the file or payload. Invalid
type/size/UTF-8, missing source, empty body, and download failures receive a fixed
Arabic error reply through the existing durable reply barriers. A corrected file
requires a new message. No raw exceptions, Telegram file paths or credentials
are shown.

Backend acceptance produces «تم قبول نص الملف للنشر المباشر» and the source
link, followed by the existing generation/publication notifications. Exact saved
text replay is accepted (with matching title when supplied). An existing URL
with different text or a URL-only capture returns 409: the plugin visibly reports
that the original request is unchanged, stops retrying, and preserves its saved
payload. It never resets the original backend job.

### Supplied PDF attachments

Attach a **new `.pdf` document** with exactly one original article/report URL in
its caption:

```text
#source https://example.org/original-report
```

PDFs must be unencrypted, at most **10 MiB (10485760 bytes)**, and have selectable
text on every page. Scanned/image-only or empty pages, malformed files, NUL text
and extracted text over **100000 characters** are rejected rather than partially
submitted. No OCR, embedded-image extraction or source-URL guessing is performed.
Page text is joined in page order; complex columns and unusual font encodings may
affect extraction order. The caption URL is the citation and duplicate identity;
links inside the PDF are not additional submissions.

The plugin saves the file identity, PDF type and original caption URL before
download. Extraction runs off the Telegram event loop. Saved extracted text uses
the existing supplied-text API, direct publishing, retry and replay behavior;
there is no new backend route or publication policy. The existing generator's
**40000-character model input limit** still applies, as for Markdown/text files.
One PDF produces one short Arabic brief, not a full report publication.

Install the PDF dependency into the **same Python environment as Hermes** before
enabling this plugin version (replace the example interpreter path):

```sh
uv pip install --python /path/to/hermes/.venv/bin/python -r deployment/hermes-seha-voting/requirements.txt
```

`pypdfium2` supplies PDFium and preserves logical Arabic reading order in printed
PDFs; Markdown/text and URL intake do not import it. Include
`requirements.txt` alongside the plugin files when packaging an installation.
This source implementation does not update the production plugin automatically.

**Deployed 2026-10-25 (`SehaRadar-8wly`).** Native Hermes PDFium/plugin installation,
profile-only reload/reconnect and production proxy boundaries passed; no live
human PDF submission was used as a test. The exact source endpoint accepts
**2 MiB request bodies**, covering the existing 100,000-character extracted-text
allowance with JSON Unicode escaping. HTTP 413 is terminal with one too-large
notice; transient failures retain automatic retries. Cutover found no pending
source requests to cancel. See `deployment/FAYAALINK.md` for staging, runtime and
rollback evidence.

**Earlier source/staging verification (`SehaRadar-h32o`).** PDFium
replaced the initial `pypdf` extractor after real Chrome-printed Arabic exposed
reversed word order. `pypdf` remains a test-fixture dependency only. Final checks:
132 focused plugin/PDF/monitoring tests (126 passed, six renderer-only skips),
20 fast-track tests including real PostgreSQL (zero skips), and real Chrome
Arabic/English/mixed-number extraction passed. Real API/scoped worker/Ghost
publication, image association, invalid/scanned/encrypted rejection and unchanged
completed replays passed with synthetic Telegram/model transport. Exact 39 PG
tables, 99 MySQL tables, seven Ghost posts, two uploaded images and both seven-table
plugin SQLite stores survived recreation. SQL checks appended 36 monitoring-ledger
observations; prior rows matched and the additions are retained in the final
baseline. Native Hermes/PTB, live Telegram and provider-quality acceptance were
not exercised. Full application suite was not run.

Staging uses standalone `tests/newsletter/compose.telegram-pdf.yml`, existing smoke
base images and read-only current source mounts. Its two-stage disposable build
installs PDF runtime and fixture dependencies with UV. The retained prefix is
`epinews-smoke-pdf-20261025`; inspect attachments before reusing the smoke project.
All services are stopped and the matching worker is Created. Final image:
`sha256:a7d82f44e8f049dc6285859665a225d8c40bf72fd8937d4f1bd58e4b6b254379`.
Evidence: `smoke_state:/home/epinews/telegram-pdf-pdfium2-real.json`, alongside
the earlier parser checkpoint and plugin SQLite stores. The real check fixes its
evidence prefix and synthetic identities; do not point it at other retained data.

```sh
export SMOKE_VOLUME_PREFIX=epinews-smoke-pdf-20261025
pdfsmoke() { docker compose -p epinews-smoke -f tests/newsletter/compose.telegram-pdf.yml "$@"; }
pdfsmoke config --quiet
pdfsmoke build backend
pdfsmoke up -d --no-deps --no-build --wait database ghost-db ghost backend fixture ui
pdfsmoke exec -T backend python /workspace/tests/newsletter/check_telegram_pdf_real.py verify
pdfsmoke exec -T backend python /workspace/tests/newsletter/check_telegram_pdf_real.py persistence-save
pdfsmoke stop ui backend ghost fixture ghost-db database
pdfsmoke up --no-start --no-deps --no-build --force-recreate database ghost-db ghost backend fixture ui worker
pdfsmoke start --wait database ghost-db ghost backend fixture ui
pdfsmoke exec -T backend python /workspace/tests/newsletter/check_telegram_pdf_real.py persistence-check
pdfsmoke stop ui backend ghost fixture ghost-db database
```

`tests/newsletter/check_telegram_pdf_printed.py` documents the separate real-Chrome
print regression; both generation and verification also passed in network-isolated
Docker containers. Optional PDF unit tests skip when their plugin/fixture packages
are unavailable in a backend-only environment.

### Reply with an article image

Reply to the **original `#source` Markdown/text/PDF document message** with a new
photo or image document. No hashtag is needed on the image. The source must
already have a durable document intake record for this bot and group; unrelated
replies stay with Hermes' ordinary handlers. The same current-human membership,
group and new-message checks apply. Edits never replace saved images. This works
while the article is pending and after publication.

Use these single-line fields in the original document for the image metadata:

```text
Image caption: Description of the photo
Image credit: Photographer / organization
```

The backend reads these fields from its saved text. Image-message captions do
not override them. The plugin sends uploaded bytes, never an image URL. Telegram
photos use the largest supplied size; image documents retain the original file.
JPEG, PNG and WebP signatures are checked against actual bytes, independent of
the filename/MIME declaration. Both Telegram file sizes and streamed output are
bounded to **10 MiB (10485760 bytes)**.
The exact public reverse-proxy route `/api/telegram/fast-track/image` permits a
**14 MiB request body**, accommodating base64 for up to 10 MiB of image bytes
plus JSON fields. The decoded-image limit remains 10 MiB.

The native reply-image handler precedes `#source` and ordinary native catchalls.
The existing supervised loop processes additive SQLite `image_intake` records:
bot/chat/image-message/source-message/actor/file identity commits before download;
base64 bytes, detected MIME and SHA-256 commit before POST. Preserve this table
with `source_intake` and `source_replies`. Reconnects and ambiguous backend outcomes
retry the identical payload/hash without downloading again. Duplicate native
updates cannot change the association, repeat a completed POST or add replies.
Timeouts/transient download failures retry after 30 seconds; invalid or oversized
files stop with a fixed Arabic rejection. An interrupted download resumes.

POST `/api/telegram/fast-track/image` uses the existing scoped credential with
exactly `bot_id`, `telegram_user_id`, `telegram_chat_id`, `message_id` (image),
`source_message_id` (original document), `image_base64`, `image_mime`. The strictly
validated 200 receipt contains exactly `job_id`, `message_id`, `source_message_id`,
`image_sha256`, `status` (`accepted` or `preserved`). Exact replay returns the same
receipt. Only 409 with exact detail `Source attachment not ready` retries; other
409 responses and 400/403/413/422 stop. HTTP 413 produces a fixed Arabic too-large
notice asking for a smaller image (at most 10 MiB), with no automatic upload retry.
Authentication/server/transport failures and
malformed receipts remain deferred. Backend details are never shown to the group.

`accepted` replies say the image was accepted **for processing, with attachment
not yet confirmed**. `preserved` replies say the current image/processing state
was preserved, without claiming replacement. Existing images and uncertain writes
remain backend-owned. There is no image-completion status endpoint, so the plugin
cannot confirm eventual attachment; ordinary source publication monitoring stays
unchanged. Durable image notices reuse the existing `source_replies` send barriers:
ambiguous Telegram delivery is never resent; definite failures retry only the notice.

Focused offline checks (UV; no Docker or Telegram/network connection):

```sh
uv run --no-project python -m unittest discover -s tests/newsletter -p test_hermes_voting.py -q
uv run --no-project python -m unittest discover -s tests/newsletter -p test_seha_bot.py -q
uv run --no-project --with pypdf==6.21.2 --with pypdfium2==5.14.0 python -m unittest discover -s tests/newsletter -p test_telegram_pdf.py -q
PYTHONPATH=/path/to/hermes-agent uv run --no-project --with pyyaml --with python-dotenv --with rich --with requests --with 'python-telegram-bot==22.8' python tests/newsletter/check_fast_track_native.py
```

The native check creates/removes a temporary named profile, blocks socket
connections, runs the real PluginManager/PTB dispatch, downloads a synthetic
document through PTB's native file methods and checks its backend payload.

The existing SQLite file gains `source_messages` (immutable message intake
identity), `source_intake` (one row per distinct URL), and `source_replies`
(per-URL acceptance/error/result send barriers). All message URLs commit before
any network call. Preserve these tables with cards and `outbound` across
restarts. An interrupted intake request retries with the same bot, actor, group,
message and URL; the backend reuses its saved job. Normalization strips fragments,
lowercases scheme/host and removes default ports; paths/queries remain distinct.
Repeated URLs in a later message reuse the backend job, including its failure,
uncertain-write or deleted identity, and return its current result. They do not
request a second publication. Corrections require a new message; a replay or edit
does not revise the persisted URL set.

The existing supervised two-second task processes intake and results using the
same connected `application.bot`; there is no second Telegram consumer or task.
One URL's rejection, transport failure or malformed result does not block the
others. Intake retries back off 30 seconds; 400/403/409/422 rejections are final
for that URL. Authentication/server/transport failures remain deferred, with one
credential-safe notification and automatic recovery. Acceptance replies follow
validated backend intake, never just receipt of the Telegram update. Each active
message shares one status read per tick. Processing failures and uncertain writes
are reported once and continue being observed; confirmed publication later reports
its public link. Published, retired and blocked results stop local observation.
Backend exception/error strings are not sent to the group.

Authenticated API, using the existing `EPINEWS_TELEGRAM_FEEDBACK_TOKEN`:

- POST `/api/telegram/fast-track` with `bot_id`, `telegram_user_id`,
  `telegram_chat_id`, `message_id`, `url`, and optional `source_text` and
  `source_title` for supplied documents → one submission result.
- GET `/api/telegram/fast-track?bot_id=...&telegram_chat_id=...&message_id=...`
  → `{items:[result]}` with every submission for that message. Omitting
  `message_id` returns only the latest 100 submissions for the bot/group.
- A result has exactly `id`, `job_id`, `story_id`, `url`, `normalized_url`,
  `status`, `error`, `publication_url`. Status is `pending`, `processing`,
  `failed`, `retired`, `publishing`, `uncertain`, `blocked` or `published`.
  A public link is required only for `published`; other results have null links.

### Acquisition contract v1

The updated plugin adds `acquisition_version=1` to both intake POST and
message-scoped status GET. The backend must return the original strict shape
without that opt-in, so either rollout order remains compatible. An older backend
may ignore the query and return the original shape, which the new plugin accepts.
Only these optional extra fields are accepted:

- `phase`: `acquisition`, `acquisition_retry`, `acquisition_failed`, `generation`,
  `publishing`, `published` (when present, not null).
- `failure_code`: null or `access_restricted`, `browser_session`, `no_article`,
  `report_not_ready`, `timeout`, `network`, `unsupported`, `exhausted`.
- `retry_at`: null or a timezone-bearing ISO-8601 string; never rendered verbatim.
- `acquisition_attempts`: a nonnegative integer, excluding Boolean values.

Acquisition replies distinguish restricted access, browser sessions, missing text,
incomplete reports, timeouts, network failures, unsupported sources and exhausted
attempts using fixed Arabic text. Retry messages explicitly say that Arabic
generation has not started. Terminal acquisition failures say that automatic
attempts have stopped and operator review is needed. Generation/publishing phases
also have fixed Arabic messages; only confirmed `status=published` with a validated
public link announces success. Raw backend errors never enter these messages.
The existing SQLite `phase` reply key stores acquisition phase plus failure code;
changes to attempts or retry time do not create repeat notifications. No SQLite
schema or send-barrier reset is required.

**Operator recovery observation limit:** acquisition failures, retired and blocked
rows stop local polling, including across reconnects. Backend operator recovery
alone does not resume their Telegram notifications. After confirming the same
saved identity was recovered, an operator may explicitly re-arm only its matching
`source_intake` row (`state='accepted', retry_at=0`), preserving `result`, identity,
and all `source_replies` barriers; subsequent polling is GET-only. A new human
message with the URL also observes the existing backend job under a new message
identity. Neither procedure is an automatic retry or permission to recreate a
publication; never clear uncertain reply barriers. Regression checks are in
`tests/newsletter/test_seha_bot.py`, alongside `test_hermes_voting.py`.

Result/acceptance sends commit `sending` before Telegram. Known success becomes
`sent`; a crash/cancellation or ambiguous failure becomes `uncertain` and is
**never resent automatically**. Definite BadRequest/Forbidden/RetryAfter failures
retry the reply only, with at least 30 seconds' persisted backoff. Results use
only GET and never repeat intake/publication. Replies target the original message,
allow delivery if it was deleted, use plain text and disable previews. A reconnect
rechecks the active connection before sending. Uncertain reply delivery can lose a
notification, but cannot repeat publication or create duplicate result replies.

The plugin always uses message-scoped status reads, which include all submissions
even when a message has over 100 distinct URLs. Earlier pending URLs remain
observable after restart without repeating POST or publication. The latest-100
limit applies only to unscoped reads and does not limit plugin result recovery.

The smoke command above now also runs `FastTrackTests` in `test_hermes_voting.py`.
Coverage includes hashtag boundaries, caption/hidden/UTF-16 entities, per-message
deduplication, edits/replays, actor/group/membership rejection, malformed links,
partial backend failure, response identity checks, restart status recovery with
over 100 statuses and an older URL completing outside the latest-100 window,
result send barriers, cancellation, definite-send backoff and connection guards.
The factory test checks the handler filter and ordering. Coordinator-reported
offline native acceptance through `tests/newsletter/check_fast_track_native.py`
passed on snapshot `9dd6634`: real Hermes doctor/PluginManager, actual PTB 22.8
dispatch ordering, and native `spawn_task`/unload cancellation. These checks used
no live Telegram. Live privacy-mode, membership permissions and actual group
message/caption reception remain unverified. The coordinator runs final smoke
regressions for subsequent source changes; no production verification is implied.
