# Selected-profile offline provisioning — 2026-10-16

## Authorization and observed state

The user authorized only `profiles/seha-bot/` from the supplied ZIP, asserted the
snapshot was recent with no newer state, permitted host mountpoint operations as
root, and explicitly prohibited starting bot/helper containers. Other archived
profiles were **excluded**, not deleted from the ZIP or the live host. No live
profile, service configuration or host poller was changed. No build, up, run,
container create/exec, Hermes launch, plugin import or runner launch was performed.

**Important discrepancy:** the host unit was already `inactive`, `MainPID=0`,
with `ExecMainStartTimestamp=Fri 2026-10-16 05:30:31 +03` at the migration preflight
and remained so afterward. A read-only accessible-process check found no process
carrying the seha-bot `HERMES_HOME`. It would be incorrect to claim the host poller
was active. No attempt was made to stop, start or otherwise repair it.

Freshness is based solely on the user's assertion, **not a tested comparison to
current host data**. If the host poller resumes or another writer advances state,
this provisioned snapshot can become stale. Reconcile newest sessions, card bindings,
callback receipts and especially outbound barriers before any separately approved
cutover. Never activate two pollers or restore stale send barriers.

## Source, backup and mapping

- Source: `/srv/apps/source/SehaRadar/hermes-backup-2026-10-16-050331.zip`.
- ZIP mode secured from `0664` to `0600`; original contents unchanged.
- SHA-256 before and after:
  `65069ffe2126b6c4b62b9839e24b78cb766492c8d8e79cddcac755ebcdddb150`.
- Secure selected-profile snapshot and private evidence:
  `/srv/backups/epinews-seha-state-20261016-053327/` (root-owned, directory `0700`,
  files `0600`). Includes `snapshot/profiles/seha-bot/`, `source-manifest.json`,
  `before.json`, `after.json`, `evidence.json`, `independent-verification.json`,
  provisioning/verification scripts and pre-documentation README/ignore copies.
  The ignore copy already contains the new protective patterns.
- Earlier failed preflight snapshot retained, not deleted:
  `/srv/backups/epinews-seha-state-20261016-053259/`. Extraction and SQLite checks
  passed there; plugin equality stopped provisioning before volume creation.
- Existing target-volume inventory showed **absent**. No state overwritten.
- Only newly created Docker resource: local named volume **`epinews_seha_bot_state`**,
  with Compose labels `project=epinews`, `volume=seha_bot_state`.
- Host mountpoint: `/var/lib/docker/volumes/epinews_seha_bot_state/_data`.
- Existing Compose mapping: `seha_bot_state:/opt/data`.
- Native profile: `/opt/data/profiles/seha-bot`.
- All volume files/directories owned by **10000:10000**, files **0600**,
  directories **0700**, no symlinks or special files.
- All **586** selected files copied byte-for-byte (19,946,418 bytes). No selected
  config, auth, plugin, receipt, SQLite or outbound state was rewritten/curated.
  Added only root `active_profile` containing `seha-bot\n` and empty private
  `profiles/seha-bot/home/` for the configured HOME.
- Root contains only `active_profile` and `profiles/`; the sole profile is `seha-bot`.
  No default credentials, other profiles or global archive registry were copied.
- Native source inspection: explicit `--profile seha-bot` plus profile-shaped
  `HERMES_HOME` resolves the dedicated `/opt/data` root and its named profile.
  Identity markers (`profile.yaml`, `config.yaml`, etc.) are preserved; local
  inspected source uses marker-based registration, not a central JSON registry.
  Two selector functions were AST-extracted for an offline resolution contract
  check with explicit test dependencies, without importing/launching Hermes.
  This is **not** native CLI acceptance of the unbuilt pinned image.

## Offline verification evidence

Path validation rejected absolute/noncanonical/traversing paths, duplicate entries,
backslashes, encrypted entries, symlinks and special files; bounded selected size
before extraction. Only the selected prefix was extracted into a private backup
before creating the volume. The backup remains root-owned; only volume state was
remapped to 10000. All six archived SQLite stores had no accompanying WAL and
passed `PRAGMA integrity_check` in read-only immutable mode, both before and after
copy. An independent pass rehashed every selected file directly against the ZIP,
checked exact file inventory, modes, ownership, sole-profile selection and counts:

| Store | Result |
| --- | --- |
| `state.db` | integrity ok; **4 sessions, 843 messages** |
| `seha-voting/messages.sqlite3` | integrity ok; **32 cards, 6 outbound** |
| `cron/executions.db` | integrity ok |
| `state/approvals/approvals.sqlite3` | integrity ok; 2 cards |
| `state/approvals/approvals.before-ops003-setup.sqlite3` | integrity ok; 1 card |
| `telemetry/shared_metrics/metrics.sqlite3` | integrity ok |

All original container IDs/status/start timestamps and the host unit lifecycle
were identical before/after the successful provisioning operation. Volume remains
unattached; no seha-bot container exists; workspace volume remains absent.
Explicit production Compose validation passed with the existing start gate false
and internal-only network. No unrelated Compose settings were edited.

The archived voting plugin remains byte-identical to the ZIP:

- `__init__.py`: `c8fb96243d7e4fe945e89b37b65f3d7d0ad9967170e4a061018eeac06f026c68`
- `plugin.yaml`: `c2656051715c1a898df89e8991355a9f5f9fbc12a63626678d89248d93c147f3`

Initially both matched repository packaged source. During this session unrelated
working-tree changes appeared; packaged `__init__.py` then hashed to
`ca48c520672239b263ec74730217d591e82b37a45142ddcc8545392d16793e87`.
It no longer matches the archive, while `plugin.yaml` still matches. **Launcher
plugin equality would reject this state against that packaged source.** No newer
plugin was substituted, and no other session's edits were reverted.

## Inherited configuration review — not startup approval

Preserved, not enabled by this migration:

- Broad CLI/Telegram tools including terminal, code execution, computer use,
  connections, delegation and cron tooling. Defaults/host paths of those tools
  have not been accepted inside the container.
- Archived `approvals.destructive_slash_confirm=false` needs explicit review.
- Both `seha-voting` and `seha-approvals` appear in the enabled plugin list;
  `seha-approvals.allow_tool_override` is **false**. No approvals plugin code was
  executed or granted host privileges.
- One archived cron job, **disabled**; cron files/history retained unchanged.
- Profile-local `auth.json` has provider/credential-pool material; `.env` includes
  Telegram, scoped feedback and Ghost/admin material. None printed or copied
  from another profile. This is preservation, **not credential-scope approval**.
- No host-home/live-checkout references found in archived `config.yaml`,
  `opencode.json`, `.env` or `auth.json`; historical sessions/skills may still
  reference old paths and were deliberately not rewritten.
- Stale runtime locks/heartbeats/process metadata retained as archive evidence;
  any startup-specific cleanup requires separate review, not silent deletion.

Literal `SEHA_BOT_START_APPROVED=false`, opt-in Compose profile, internal-only
network and disabled host runner remain unchanged. No Docker socket, host home,
SSH agent, extra auth source, privileged capability or production deploy access
was added. Runtime, pinned-image compatibility, workspace provisioning, path/tool
curation, network allowlisting, credentials/identity, plugin reconciliation,
Telegram delivery and recreation persistence remain **disabled/unverified**.

## Exact no-start verification commands

```sh
sudo -n /usr/bin/python3 /srv/backups/epinews-seha-state-20261016-053327/verify-seha-state.py
docker compose -p epinews --env-file /srv/docker/epinews/.env -f /srv/docker/epinews/docker-compose.yml -f /srv/docker/epinews/fayaalink.compose.yml --profile seha-bot-cutover config --quiet
docker volume inspect epinews_seha_bot_state --format '{{.Name}} {{.Mountpoint}}'
docker ps -a --filter volume=epinews_seha_bot_state
docker ps -a --filter label=com.docker.compose.service=seha-bot
systemctl --user show hermes-gateway-seha-bot.service -p MainPID -p ActiveState -p ExecMainStartTimestamp
git check-ignore hermes-backup-2026-10-16-050331.zip profiles/seha-bot/auth.json hermes-backup-2026-10-16-050331/profiles/seha-bot/.env
```

The verifier writes only private verification evidence under the backup directory;
it reads the volume/ZIP/SQLite stores and never starts a container or bot. Do not
rerun provisioning: it intentionally refuses an existing volume.

## Reversibility and remaining tracking blocker

Safest rollback is leave the unattached volume disabled; no service rollback is
needed. Preserve the original ZIP and secure selected snapshot. Do not delete,
replace or restore state merely to resolve the plugin mismatch. If later removal
is explicitly approved, first verify no volume consumers and retain these backups;
remove **only** `epinews_seha_bot_state`, not workspace/application volumes.
Never copy this snapshot over live host state or restart either poller implicitly.

`.gitignore` excludes Hermes ZIPs, matching extraction directories and common
accidentally unpacked root private trees/auth/state. No archive was unpacked in
the repository, staged, committed or pushed. Beads `prime`/read commands worked;
task creation failed with missing `issue_prefix`. No DB reinitialization attempted.
