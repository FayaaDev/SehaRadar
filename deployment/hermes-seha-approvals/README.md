# Seha Approvals — staged UX update

T03 reuses the copied real ApprovalStore without changing its consent/vote protocol or database. Visible labels are Fayaa (`7123797904`, legacy `approve_ahmad`) and Dab (`242367638`, legacy `approve_abdullah`). Clicking the other founder's approval button raises an explicit native alert and never records a vote. The native list entrypoint is published as `application.bot_data['seha_plans']` for the operations menu; it receives the original Update/context. Text formatting explicitly disables parsing without a JSON-null parse mode; long plan lists split, but immutable consent cards never truncate. No live plugin state was opened or modified.

Staged-only native Hermes Telegram plugin for two-founder approval of imported plan versions.

The local CLI imports explicit JSON only and inspects state:

```sh
python3 cli.py --home /path/to/seha-profile import plan.json
python3 cli.py --home /path/to/seha-profile list
python3 cli.py --home /path/to/seha-profile show SR-OPS-002
python3 cli.py --home /path/to/seha-profile audit
```

It does not create cards. Cards are created only by `/plan PLAN_ID` in the allowed Telegram group by either founder. The plugin has no tools, prompts, network client, background tasks, or code runner. A handoff row is an audit signal only and does not execute any work.

## Frozen consent and limits (fix cycle 1)

`expires_at` is a finite numeric time in **UTC seconds since the Unix epoch**;
booleans, non-finite numbers, malformed values, and times at/before import time
are rejected with `invalid expiry`. It is normalized to a float before hashing,
storage, and display (for example, `2000` and `2000.0` mean the same time).
Metadata must contain strict JSON values with string object keys; NaN and
Infinity are rejected. IDs are 1–80 ASCII letters/digits/dot/underscore/hyphen,
starting with a letter/digit; versions are integers from 1 to 1,000,000.

The full canonical JSON consent includes ID, version, body, scope, sorted compact
metadata, normalized expiry, and the complete SHA-256 digest. The digest covers
all six frozen fields, including ID/version/expiry. Every card displays this
same full representation as plain text before buttons can be attached; content
is never truncated. Imports exceeding **3,840 UTF-16 units** for this representation
are rejected with `consent too large`, reserving 256 of Telegram's 4,096 units
for bounded dynamic status text. The displayed status is outside the frozen
consent/digest. Same-version changes to frozen content are rejected.

## Consumer authorization contract

Call `ApprovalStore(home).authorize_handoff(plan_id, version, full_digest)`
immediately before consuming authorization. It returns an exact identity/expiry
record only when a single SQLite transaction confirms a historical handoff is
unrevoked, the version is latest, the full content digest matches, expiry is
finite and in the future, and both exact founder/action pairs remain approved
without change/reject. Otherwise it returns `None`. A return value is a
point-in-time result, **not a permanent execution token**; never cache it as
authority. There is no automatic executor or execution lease in T01.

Reject/change/superseding imports annotate historical handoffs as revoked in the
same transaction as the invalidating write. Expiry/malformed time denies the
consumer query and lazily annotates revocation. Creation rows remain for audit,
and `handoff_count()` is a historical count only. Audit events are append-only
through this API. Opening an older staged database adds nullable revocation
columns; its old-format digests cannot pass the new full-digest check. Runtime
production state has not been migrated or opened by this fix cycle.

Telegram message receipts must match the expected bot, chat, message, and full
text before delivery is considered verified. A durable callback vote is never
retried merely because rendering/editing/confirmation fails; failure text
distinguishes local persistence from an unverified card update.
