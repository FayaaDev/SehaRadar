# Domain language

## Managed-draft actions

- **Managed draft:** a Ghost draft post associated with a saved EpiNews story through
  `newsletter_publications`. Ghost owns its editable content.
- **Coverage feedback:** append-only `like`, `ignore` or `clear` evidence, including
  actor provenance and the prediction captured before the first label. Operator
  feedback alone does not publish or delete a post.
- **Managed-draft acceptance:** accepting feedback from the Ghost staff or Telegram
  adapter and, for `like` or `ignore`, recording the corresponding publication or
  deletion intent atomically before attempting a Ghost write. `clear` records
  feedback without a draft-action intent.
- **Draft-action intent:** the durable first-action record for a managed draft.
  Acceptance commits it before the external write; a failed or uncertain outcome
  does not allow a competing action to replace it.
- **Expert statement:** human-supplied text accepted with a Telegram `like` action.
  Its text and originating reply identity are frozen with the action; Ghost receives
  the statement and publication in the same revision-checked update.
- **Replay:** repeating a previously accepted request. Ghost staff may repeat the
  same action to retrieve or reconcile its result. Telegram may replay the original
  callback with the same provenance and statement, but a new callback cannot claim
  an already-accepted action. Historical callbacks never create new action intent.
- **Reconciliation:** inspecting Ghost to establish the outcome of an uncertain
  action without issuing another publication or deletion write.

## Agreed ownership — 2026-11-07

The managed-draft action module owns the modern acceptance protocol: connection
and session-lock lifetime, atomic feedback/intent acceptance, statement preflight,
and the choice between a fresh mutation and reconciliation. The Ghost staff and
Telegram adapters retain request authentication, input validation and their existing
response contracts. Their distinct replay semantics remain explicit.

The legacy Telegram explicit-publish flow remains separate, including its existing
failure handling and compatibility checks against modern action records. Standalone
coverage feedback remains independent. This behavior-preserving refactor requires
verification in isolated `epinews-smoke` staging; production rollout is a separate action.

Decision tracking: `SehaRadar-afpj`. Existing behavior is described in
`deployment/OPERATORS.md`; architecture-review proposals are not new editorial rules.
