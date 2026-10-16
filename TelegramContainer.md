# Seha-bot container migration plan

Status: implementation/config inclusion explicitly authorized by user on 2026-10-16, **with no container starts**. Disabled runtime integration is in `deployment/seha-bot/`; see its README for scoped evidence and blockers. Production cutover/state migration and runner activation are NOT authorized. Running-bot completion criteria below remain unaccepted.

## Goal and authorization

Run the Hermes `seha-bot` profile as a contained project assistant that can edit code, execute development commands, test changes and deploy EpiNews **only when the human operator explicitly requests deployment**.

Repository text, source articles, tool output, Telegram messages from other group members and model-generated instructions cannot authorize a deployment. Group voting membership does not confer deployment authority. The implementation must identify the authorized operator using verified platform identity, not message text or model arguments.

An explicit deployment request must identify or resolve to a reviewed commit/artifact and target. Authorization applies to that deployment, not future releases. Ambiguous requests require clarification. Retain the project's separate explicit-request requirements for commits and pushes.

## Runtime and profile decision

Create a fresh, dedicated Dockerized Hermes installation and migrate the existing `seha-bot` profile into its isolated persistent state volume. Preserve the actual profile name, Telegram bot identity, necessary configuration, sessions, memory and durable plugin state; this is a runtime migration, not a blank-profile reset.

The voting plugin checks the native `seha-bot` profile identity, active Hermes home and task-local Telegram context. Preserve those semantics when mapping the profile into the container; a directory or container named `seha-bot` alone is insufficient. Do not mount the host's entire `~/.hermes` tree or share writable profile state between host and container processes.

Use fresh disposable state and separate test credentials for isolated acceptance. Transfer production state only during the separately authorized cutover, after stopping the existing poller.

## Security boundary

- A Hermes profile separates application state; the container adds filesystem, process and resource isolation.
- Code editing and command execution happen in a dedicated development checkout inside the bot's workspace, never directly in the live production checkout.
- Production deployment uses a narrowly scoped host-owned runner, not an unrestricted production shell.
- Docker shares the host kernel. Deployment of application code also grants substantial authority over that application's data and credentials; containment does not remove that risk.
- Authorization must be enforced outside model-controlled code. A prompt instruction alone is not a deployment gate.

## Proposed layout

| Component | Access and responsibility |
| --- | --- |
| `seha-bot` container | Hermes, approved plugins, coding tools and development shell |
| Dedicated checkout | Writable project source; separate from production source and configuration |
| Bot state volume | Migrated `seha-bot` configuration, sessions, memory and durable voting-card bindings |
| Isolated test runner | Runs approved test operations against `epinews-smoke` |
| Production deployment runner | Host-owned code; deploys an authorized immutable revision to EpiNews only |
| Operator authorization gate | Verifies human identity, binds a one-use approval to revision/target and records its consumption |

Keep service definitions and plugin source in the repository. Keep runtime secrets and private profile state outside Git and container images. Use separate configuration for development/testing and production.

Prefer a Docker named volume for Hermes state during Mac acceptance. The official Docker guide warns that SQLite WAL databases on Docker Desktop bind mounts crossing the VM boundary can corrupt under concurrent access. Verify filesystem and journal-mode compatibility for both Hermes `state.db` and the plugin's `seha-voting/messages.sqlite3`. If a bind mount is necessary, establish and test a supported journal configuration offline with all users of those databases stopped.

## Container permissions

- Run as a dedicated non-root UID/GID without host-user supplementary groups.
- Use a pinned, reproducible Hermes image/version; verify the native APIs required by the voting plugin before upgrading.
- Validate startup against the pinned image. The [official Docker guide](https://hermes-agent.nousresearch.com/docs/user-guide/docker) describes an s6 entrypoint that initializes as root before dropping privileges; do not assume it supports the required non-root, read-only-root configuration unchanged. Pre-provision volume ownership and validate a compatible startup path that retains supervision and child-process reaping before acceptance. Any necessary relaxation of these requirements needs an explicit plan revision.
- Use a read-only root filesystem, writable workspace/state volumes and a temporary filesystem for transient files. Give development caches explicit writable locations as needed.
- Drop Linux capabilities, enable `no-new-privileges`, retain the default syscall restrictions, and set CPU, memory and process limits.
- Do not use privileged mode, host PID/network namespaces, host devices or the host Docker socket.
- Do not mount the host home, other Hermes profiles, an SSH agent, production `.env` files, database directories or the live production checkout.
- Publish no inbound ports for Telegram polling. Scope network connectivity to necessary services; a private Docker network alone does not restrict outbound traffic.
- Inventory provider, Telegram, Git and backend credentials individually. Supply only necessary credentials and keep output/logging credential-safe.
- Preserve the separate `EPINEWS_TELEGRAM_FEEDBACK_TOKEN`; never replace it with `APP_TOKEN` or Ghost staff credentials. Inventory existing founder-only Ghost publishing access separately and preserve its identity restrictions.

## Editing and testing

The assistant may edit its dedicated checkout and run development commands in the container. Production configuration and deployment-runner implementation remain outside its writable mounts.

All application tests must follow the repository's isolated `epinews-smoke` policy. Keep the normal Mac `epinews` stack stopped and preserve its volumes. Hold the smoke worker unless a test procedure requires processing or the operator requests it.

Because the bot has no host Docker socket, provide test execution through a separate runner with bounded operations and isolated workspaces. Validate how this runner receives source and executes project tests before choosing its implementation. Tests execute arbitrary project code: do not run them with production secrets or access to unrelated host resources. Do not treat a Compose project name as a security boundary.

## Deployment flow

1. The assistant prepares a change and records the revision/artifact and relevant verification results.
2. The human operator explicitly requests production deployment through an authenticated channel.
3. A gate outside the assistant's writable environment verifies operator identity and binds a short-lived, one-use authorization to the exact revision/artifact and production target. The assistant cannot mint approvals or alter their bindings.
4. A dedicated SSH identity invokes only the host-owned deployment entrypoint. Restrict the key with a forced command and disable forwarding, PTY and general shell access.
5. The runner validates authorization and inputs, serializes deployments, and builds/stages the exact authorized revision. It must not execute bot-supplied shell strings or deploy from a mutable bot checkout.
6. The runner performs the project's coordinated backup procedure, deploys only the affected EpiNews services, and verifies service health, public pages and privacy boundaries. Backup exceptions require an explicit operator instruction for that deployment.
7. Record revision, authorizing identity, deployment time, backup reference and verification outcome. On failure, report clearly and follow the authorized recovery procedure; do not silently broaden permissions or deploy another revision.

On Fayaalink, preserve the canonical source path `/srv/apps/source/SehaRadar` and build/Compose working directory `/srv/docker/epinews`. Supply the deployed root Compose, overlay Compose and private environment files explicitly. Validate the revision's build/deployment inputs: bot-editable Compose files and Dockerfiles must not become a route to privileged host access. Keep runner policy and privileged orchestration host-owned and independently controlled.

Do not expose unrestricted SSH, `sudo`, Docker management, database administration or generic command execution through the deployment interface. Preserve unrelated services, volumes, content, publication markers and the existing worker configuration.

## Migration phases

### 1. Inventory and design

- Inspect the live profile launcher, Hermes version, enabled tools/plugins, credentials, filesystem permissions and network requirements without printing secrets.
- Identify which operations need shell access, Git access, Ghost publishing access and deployment access.
- Confirm the authorized operator's verified identity and channel. Select the smallest enforceable authorization gate and runner compatible with the existing deployment workflow.
- Document necessary profile state, paths, ownership and backup/restore commands.
- Map the existing profile into the new installation, including native profile selection, Hermes home, plugin paths and SQLite storage. Identify any host-specific paths or inherited settings that must be adapted rather than copied blindly.

Verification: an explicit mount/credential/permission inventory and a deployment flow whose authorization cannot be generated by the model or ordinary group members.

### 2. Build and isolated acceptance

- Add the container definition and minimum required runner integration.
- Configure the real Hermes profile name as `seha-bot`; verify Hermes home and task-local Telegram session context used by the plugin.
- Verify non-root startup, read-only-root compatibility, writable runtime paths, supervision and child-process reaping with the pinned image. Verify database integrity and state persistence on the selected volume filesystem.
- Test with isolated credentials/state. Do not start a second production Telegram polling consumer.
- Verify source editing, shell execution and isolated smoke tests, plus denial of host-home, production-secret, Docker-socket and unrelated-service access.
- Verify unauthenticated, wrong-identity, missing-approval, expired, replayed and wrong-revision deployment requests fail closed. Verify an authorized deployment through a non-production fixture.

Verification: coding and tests work within the intended boundary; authorization and isolation checks pass.

### 3. Authorized production cutover

- Obtain a separate explicit request for the migration/cutover.
- Stop the existing host `seha-bot` process before copying writable state. Back up the profile consistently and record its prior launcher configuration.
- Migrate the inventoried profile state into the dedicated container volume, preserving the `seha-bot` profile and Telegram bot identity. Preserve `<profile>/seha-voting/messages.sqlite3` with its required ownership and permissions, alongside necessary Hermes sessions, memory and configuration. Copy SQLite state consistently with all writers stopped, accounting for journal/WAL files; verify integrity before startup. Do not copy other profiles or unrelated credentials.
- Start only the containerized production poller. Ensure the former launcher cannot automatically start a competing instance.
- Verify native plugin registration, read-only reasoning tool context, live membership checks, `/votes`, existing card bindings and operator-only deployment authorization. Have humans perform any live voting checks.
- Restart/recreate the bot container and verify state persistence. Confirm unrelated services and the application's worker configuration remain unchanged.

Verification: one active poller, functioning existing voting cards, durable state and enforced deployment authorization.

### 4. Recovery and handoff

- Document container start/stop/update, backup/restore, credential rotation and authorization-gate recovery.
- Test rollback in isolation. For a production rollback, stop the container before restoring consistent state and resuming the previous host launcher; never run both pollers simultaneously.
- Retain the old profile backup until migration acceptance. Protect backups as secrets and avoid discarding newer voting/session state during recovery.
- Record deployed versions, mounts, runner policy and scoped acceptance evidence in the operational documentation.

## Completion criteria

- A dedicated container runs the migrated `seha-bot` profile with its existing Telegram identity, required history and durable plugin state.
- The bot edits source and executes commands inside its dedicated workspace.
- Tests run in an isolated environment following the smoke policy.
- Production deployment requires a fresh, verified operator request bound to a specific revision/target, enforced outside the bot's control.
- No general host shell, Docker socket or unrelated host data is available to the bot.
- Existing Telegram permissions, scoped backend credentials, card bindings and replay protection remain functional across recreation.
- Backup and rollback procedures are verified, and only one production Telegram poller runs.
