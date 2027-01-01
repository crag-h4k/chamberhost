# Operations

## Storage and boundaries

`setup` records the absolute workspace and a random Compose project name in
`.chamberhost/install.json`. The generated `compose.json` can be inspected
with `docker compose --env-file /dev/null -f .chamberhost/compose.json config -q`.
The build context admits only the Dockerfile and three runtime scripts.

* `users/USER/home/` is `/home/node`: OpenChamber preferences, session indexes,
  OpenCode databases, credentials, cache, speech models and optional Caveman
  recovery data. Global OpenCode settings are in `.config/opencode/opencode.json`
  there. The CLI and browser use the same service and location namespace.
* `users/USER/access/` holds the web password, the internal OC2 password and
  an optional client key. These files mount read-only. Other module secrets
  belong to the corresponding sidecar or operator. Keep the whole state
  directory private, including client registrations and backups.
* The workspace is a read-write bind mount at `/workspace` by default.
  [Host shell](modules.md#host-shell) instead mounts it at the same absolute
  path on both sides. Give it only projects you trust.
  Project instructions, scripts and plugins can run with the instance's access.
  Containers have outbound network access and can access their own home and
  credentials. The host filesystem, Docker socket, SSH agent and host home
  are not mounted by default. Separate networks do not protect against a
  privileged host operator.

The source ignores `.chamberhost/` and `workspace/`. Put custom storage and
backup paths outside the checkout. Never publish private files, generated
Compose output, browser tokens or logs.

## Verification

`./chamberhost check` validates the Compose model. `./chamberhost status`
should show a healthy web service per user. A fresh anonymous request to
`/api/info` must return 401. Open the configured workspace in the browser and resume its
session in the TUI. After `down` followed by `up`, check the same session ID
and a workspace file. No prompt or provider is necessary for these checks.

```sh
python3 -m unittest discover -s tests -v
python3 tests/smoke.py --household
```

Unit checks use Python, Compose, Bash and GNU coreutils. The host-shell tests
replace SSH with a local fixture and run without a network connection or keys.
They cover nested login and command shells, path quoting and directory changes.
The real wizard test also needs Gum and Python `pexpect` and otherwise skips.
Smoke tests require Docker build and
network access for dependencies. They choose free loopback ports, generate
unique projects, use temporary data, and remove their own projects, image
tags and directories. Set `CHAMBERHOST_TEST_DIR` to an existing directory
on the Docker host to override the temporary parent. Omit `--household`
for the base test only.

The smoke test creates sessions from both clients, compares IDs and locations,
recreates containers and verifies persistence. Household checks cover separate
workspaces, credentials and sessions, Caveman connectivity, gateway auth,
speech catalogues, quota without a login, Authentik blueprint generation and
a verified restic restore. Live SSO, phone enrollment, microphone capture,
speech playback, remote memory, SSH and provider billing require your services.
Use the checks in [modules](modules.md) for those.

## Backup and restore

For a setup with `--modules backup`, use a dedicated mounted backup filesystem
and a strong random passphrase in a separate mode-0600 file. Store another
copy of the **passphrase** off the machine. These examples assume that file
already exists. Use a new repository for each installation.

```sh
backup() {
  ./chamberhost backup "$@" --repository /mnt/backups/chamberhost \
    --password-file "$HOME/.config/chamberhost-backup-password"
}
backup init
./chamberhost down
backup save
backup check
./chamberhost up
backup snapshots
backup restore --snapshot latest --target /srv/restore-inspection
```

Initialize only once. Before each save, stop other writers to the workspaces
and disconnect external outposts. The helper refuses to snapshot a running
project. Restic runs offline as your UID, with read-only source mounts and
no network. It backs up all private state and the selected workspaces, not
unrelated household sibling folders, the application source, or remote services.
Keep a separate copy of the source version. Schedule this sequence in a
maintenance window if you need regular backups. Check failures before relying
on a snapshot.

Restore requires a new directory and verifies the restored files. `snapshots`,
`check` and `restore` also work from a clean copy of the source after losing
local state. Inspect `state/` and `workspace/` inside the target. Check the
files and SQLite databases offline. With the original deployment stopped,
restore the directories to their original paths and ownership. Preserve any
existing directories separately for rollback. The state contains node identities
and session credentials: don't run a second live copy. Verify session IDs and
provider access after startup.

## Upgrade or move

1. Record the current source version and runtime pair. Take a verified offline
   backup. Read both upstreams' release notes, especially schema migrations.
2. For a runtime update, change the two Dockerfile version arguments together,
   update the smoke expectations and verify a clean build. `./chamberhost build`
   builds the image; `./chamberhost up` rebuilds and starts the project.
   Source changes to the generator do not rewrite an existing Compose model.
3. For a layout, path, module or membership change, provision a **separate**
   state directory and empty workspace first. Compare the generated mount
   map, networks and ports. Keep the old installation stopped while migrating
   data. Retain the destination's generated project name, access files and
   per-user module settings. Do not rerun `setup` over old credentials.
4. If moving an existing installation with compatible versions, copy each
   user's workspace and stopped home to its corresponding destination. Merge
   provider and MCP settings deliberately; keep destination shell and secret
   references. Reconnect provider and memory accounts, LAN clients and phone
   identities as needed. A database may retain absolute project paths: use
   the original `/workspace` layout where possible and verify each session.
   From a different layout or an older product version, prefer upstream
   export/import and fresh logins to transplanting live databases.
5. Validate the project, check each user's login and a known session, and test
   isolation. For rollback, stop the new project and restore the previous
   source **and** pre-upgrade data. Never point an older runtime at a database
   already migrated by a newer one.
