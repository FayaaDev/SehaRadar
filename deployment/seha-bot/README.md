# Contained seha-bot: disabled integration, not a production cutover

Implementation authorization: user explicitly requested TelegramContainer.md and
EpiNews Docker inclusion, **without starting any container**. The plan's original
no-implementation status is superseded only for this scope. The user subsequently
authorized **offline selected-profile state provisioning only**, completed on
2026-10-16; see [STATE-PROVISIONING.md](STATE-PROVISIONING.md). Poller cutover,
container startup, production runner activation, commit and push remain unauthorized.

## What is implemented

`docker-compose.yml` extends `compose.yml`; production's
`/srv/docker/epinews/fayaalink.compose.yml` extends the same definition with an
absolute build context. The production root Compose is not replaced.

Three independent safeties: opt-in `seha-bot-cutover` profile; literal
`SEHA_BOT_START_APPROVED=false`; internal-only isolated network with no egress.
No bot container, image build, volume or network is created by config validation.
Even explicit service selection (which bypasses profile filtering) cannot pass
the launcher preflight. These are operator safeguards, not authorization for a
Docker administrator, who can override any Compose configuration.

The base image is the official multiarch digest
`nousresearch/hermes-agent@sha256:36099926da316742423544e055d4734777105ffe6341873af5459b957d0c2919`.
Registry metadata reports creation `2026-10-15T06:20:46Z`, amd64 manifest
`sha256:a11574b7fe8e1631d7d88d556677dac693bc058abf558cdeb899155688c1bf05`.
It is **not** assumed identical to the live host checkout
`46904a3b467f62616f5b3ee247adce30b1b277a0`. No mutable tag is used in the build.
Derived image tag is local; before any accepted deployment record its final
image ID/digest too. No runtime dependencies are downloaded by our Dockerfile.

The root/s6 dispatch is bypassed: `start.py` directly execs the native venv
`hermes --profile seha-bot gateway run`. Docker `init: true` handles reaping and
signal forwarding. There is one foreground gateway, no dashboard/default-profile
gateway, no automatic restart (`restart: no`); an exit requires operator
intervention. This non-root/read-only alternative still requires real runtime
acceptance with the pinned image. Do not relax isolation to make it start.

## Mount, permission and credential inventory

| Item | Container access | Current state |
| --- | --- | --- |
| `seha_bot_state` named volume | RW `/opt/data`, uid/gid 10000 | `epinews_seha_bot_state` provisioned offline; unattached |
| Native profile | `/opt/data/profiles/seha-bot` | Selected ZIP profile preserved; runtime/startup still blocked |
| `seha_bot_workspace` named volume | RW `/workspace` | Dedicated checkout only, never live source |
| Root filesystem / packaged plugin | Read-only | Plugin copied into image; no live checkout mount |
| `/tmp`, `/run` | Bounded tmpfs | Transient, no persisted secrets |
| Docker socket/home/SSH agent/production env/DB | No mount | No runner listener or deploy key |
| Networking | Dedicated internal-only bridge | Not `default` or `caddy_default`; egress disabled |

User/group `10000:10000`, no supplementary groups, all capabilities dropped,
default seccomp, `no-new-privileges`, 2 CPU, 2 GiB, 256 PIDs, bounded logs,
75-second stop grace period. No published ports, dependencies, host namespaces,
devices, env_file or inherited application environment. A bridge is not an
allowlist firewall: at cutover use independently enforced egress policy for
Telegram, the chosen provider, scoped backend HTTPS, and reviewed Git access;
deny host/private/unrelated services. Merely removing `internal: true` is NOT
an accepted network policy.

Read-only inventory command (never prints credential values):

```sh
python3 deployment/seha-bot/inventory.py
```

Observed host launcher: user unit `hermes-gateway-seha-bot.service`, native
`--profile seha-bot`, `HERMES_HOME=/home/fayaalink/.hermes/profiles/seha-bot`.
Profile UID/GID are 1002, private env/auth/DB files 0600; sessions/memories 0700.
`state.db-wal` and `state.db-shm` exist: **never raw-copy the running database**.
Voting DB is present and 0600. Packaged and live voting plugin source hashes
matched during inventory. No live SQLite integrity query or checkpoint ran.

Observed `.env` contains only the five key names in `.env.example`. Preserve
the distinct feedback token; it is not `APP_TOKEN`. Provider material exists
in private `auth.json`/configuration and must be curated independently. Do not
copy all provider accounts, inherited host integrations, tool approvals or
cron jobs blindly. Founder-only Ghost skill/state (if retained) needs a
separate credential and verified identity review before migration; it is not
enabled or granted by this implementation. No Git/deploy identity is supplied.
`TELEGRAM_ALLOWED_USERS` is not proof of production deployment authorization.

## Host runner boundary (intentionally disabled)

`runner.py` always returns `execution_disabled`, exit 78, for both test and
deploy requests. It reads no commands, stdin, env approvals or model identities.
It is NOT installed as a privileged service and has no SSH key, socket or sudo
rule. Do not run the repository copy under sudo or a forced-command account.
After independent review, any runner must be a root-owned copy outside bot
writable paths, including root-owned parents and dependencies. Host root
ownership alone is not enough if it executes mutable project orchestration.

`approval_fixture.py` is an **offline protocol fixture**, not a Telegram auth
adapter or deployer. An independently held HMAC key authenticates a simulated
ingress envelope. It checks exact operator/channel, explicit intent, full commit,
artifact digest, operation, target, short TTL, and durably consumes the request
once. Consumption is serialized by SQLite and records the actor/bindings; it
does not execute anything. Production targets always fail. Fixture success says
only that the binding/replay protocol works, NOT that a human authorized a real
deployment. No signing key or approval issuer is installed or exposed to Hermes.

Before replacing denial, independently implement: authenticated platform ingress
outside the model process (verified human actor and explicit reviewed release),
host-owned identity policy, replay-proof issuance, forced-command SSH with no
PTY/forwarding/general shell, immutable source/artifact staging, fixed trusted
build orchestration, deployment serialization, coherent PostgreSQL/MySQL/content
backup with writers coordinated, affected-service allowlist, health/privacy
checks, audit outcome and authorized rollback. Never execute bot-editable Compose
or Dockerfiles as privileged host policy. Never drain unrelated queues or change
the current worker configuration implicitly.

The test runner is also disabled: project tests are arbitrary code. Enabling
Docker access or running bot code as the host user would defeat containment.
Use a dedicated disposable VM/daemon without host secrets/unrelated networks,
immutable source transfer with traversal/symlink/size validation, bounded approved
test operations, and the `epinews-smoke` policy with held worker. No normal
production/local EpiNews stack may be used for bot development tests.

## Safe checks now (no starts/builds)

Run from `/srv/apps/source/SehaRadar`:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -W error::ResourceWarning -m unittest discover -s tests/newsletter -p test_seha_container.py -v
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests/newsletter -p test_hermes_voting.py -v
docker compose -p epinews --env-file /srv/docker/epinews/.env -f /srv/docker/epinews/docker-compose.yml -f /srv/docker/epinews/fayaalink.compose.yml --profile seha-bot-cutover config --quiet
docker ps -a --filter label=com.docker.compose.service=seha-bot
systemctl --user show hermes-gateway-seha-bot.service -p MainPID -p ActiveState -p ExecMainStartTimestamp
```

Do not print resolved `compose config`/`docker inspect` environment to a terminal
or logs. Tests parse configuration privately. For deployed security tests:

```sh
SEHA_TEST_ENV_FILE=/srv/docker/epinews/.env SEHA_TEST_COMPOSE_FILES='["/srv/docker/epinews/docker-compose.yml","/srv/docker/epinews/fayaalink.compose.yml"]' PYTHONDONTWRITEBYTECODE=1 python3 -W error::ResourceWarning -m unittest discover -s tests/newsletter -p test_seha_container.py -v
```

## Explicit acceptance gaps and future cutover/recovery

No runtime startup, build, coding-shell test, native image API compatibility,
signal/reaping/resource enforcement, filesystem denial, runtime SQLite/WAL
compatibility, persistence after recreation, network allowlisting, real Telegram
transport, human voting, operator identity channel or real runner acceptance is
claimed. Offline snapshot integrity/count/byte checks passed separately in
STATE-PROVISIONING.md; they do not establish runtime compatibility.
Static config and injected protocol tests cannot establish those runtime properties.
All TelegramContainer.md completion criteria requiring a running migrated bot
remain open. Beads tracking was attempted, but the existing embedded DB lacks
`issue_prefix`; `bd create` and non-destructive `bd init` failed. Repair tracking
separately; do not force-reinitialize or discard its data.

After separate authorization, first use disposable state/test bot credentials
and fresh isolated volume names, never the production Telegram token. Validate
the pinned native image and task-local plugin context; validate edits/shell,
reaping, SQLite/WAL and restart persistence, plus denial of host resources.
Only then obtain production cutover approval. Stop **and prevent auto-restart**
of the old host poller before a consistent profile backup. Inventory/curate
sessions, memories, SOUL/config, selected provider credentials, all SQLite state
and `seha-voting/messages.sqlite3` including outbound send barriers. With writers
stopped, verify SQLite `PRAGMA integrity_check` offline and preserve needed WAL
files; transfer only this profile (never `~/.hermes`), remap reviewed paths and
ownership to 10000, provision workspace checkout independently, preserve native
profile registration and private modes. Do not use `profile clone/export` blindly:
upstream may exclude state.db/history/auth. Back up curated secrets separately.

No start command is provided in this checkpoint: activation requires reviewed
changes to the literal gate/network policy and a separately authorized runbook.
Never enable two pollers. After cutover verify existing card bindings and native
`/votes`, human permissions, announcements barriers and persistence.

For current config-only rollback: restore the saved production overlay, validate
the same explicit Compose files with `config --quiet`; **do not run up/down**.
No data rollback or worker restart is necessary. Revert repository additions only
by reviewed edits, not a destructive reset. For future runtime rollback, stop the
container first, make a consistent backup of its newest state, reconcile send
barriers, then restore appropriate state to the old launcher ownership and resume
only that launcher under explicit authorization. Never restore stale outbound
markers or rotate persistent application encryption keys as a shortcut.
