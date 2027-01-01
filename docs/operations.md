# Operations

## Compose and environment files

[compose.yaml](../compose.yaml) is the service definition for the installer and
for a raw, single-owner deployment. Before setup, run `docker compose config -q`
for the base or `docker compose --profile '*' config -q` for everything. To inspect
the merged YAML without expanding variables or resolving private env files, use
`docker compose --profile '*' config --no-interpolate --no-env-resolution`.

Compose loads each service's public `environment` from its `extends` fragment.
`setup` asks Compose to parse the YAML once without expanding variables. It
keeps env-file paths separate while Compose renders each member, then restores
the references in the saved model. This avoids embedding env-file contents on
versions such as Compose 2.38.2. The installer passes the operator
UID/GID, state path, member, workspace, working directory, port and unique project
name. It uses `--env-file /dev/null` to skip implicit `.env` interpolation. It assigns
per-member names and networks, connects a shared gateway to the selected networks,
adds requested CA, MCP and SSH mounts, and writes the resulting `compose.json`.
`up`, `down`, `build`, `check` and `status` use that saved model. Earlier
installations keep using their saved models without requiring a new seed.

Edit service defaults such as logging, resource limits, image pins or labels
**before setup**. Keep the four service names, `net-owner`, mount targets,
path variables, health endpoint and loopback publishing contract. Setup expands
the existing services; adding arbitrary services or networks is outside its
model. Use the migration procedure below to adopt a changed YAML definition.
Changing the root YAML or fragments does not rewrite an existing installation.

| Public Compose fragment | Settings | Optional local additions |
| --- | --- | --- |
| [web.yaml](../envs/web.yaml) | Web relay and internal OC2 listener | `envs/web.env` |
| [gateway.yaml](../envs/gateway.yaml) | CLIProxyAPI writable home | `envs/gateway.env` |
| [caveman.yaml](../envs/caveman.yaml) | Proxy listener, recovery and compression | `envs/caveman.env` |
| [tailscale.yaml](../envs/tailscale.yaml) | Userspace networking, socket and Serve | `envs/tailscale.env` |

**Precedence:** settings under `environment`, including the fragments, win
over `env_file`. Change a defined value in its fragment or use a supported
shell variable at setup time. `CHAMBER_OPENCODE_PORT` changes the internal
server port (default 4096, distinct from the web listener on 3001).
`CHAMBER_CAVEMAN_MODE` selects the proxy mode (default `compress`).
For example, `CHAMBER_OPENCODE_PORT=4188 ./chamberhost setup` records 4188
in the installation. These are Compose interpolation inputs, not service
env-file entries. For raw Compose, supply them on each invocation.

Git ignores `envs/*.env`. They are optional and can add nonsecret `KEY=value`
settings absent from the YAML, for example `TZ=UTC`. Compose reads these
files when resolving the saved project, including on `check` and `up`.
An `up` that recreates the container applies changes to every instance of
that service type. The private per-user proxy file loads last among its
env files. Keep credentials out of both public and local settings. For
validation use `config -q`; `--no-env-resolution` alone can still print
resolved credentials on older Compose versions.

### Raw Compose

`config` needs no private inputs. Starting containers does: run plain
`./chamberhost setup` from the checkout first. For a default, single-owner
installation only, the following uses the same project, paths and port as
the installer. Run it instead of a second independent `up`.

```sh
project=$(python3 -c 'import json; print(json.load(open(".chamberhost/install.json"))["project"])')
CHAMBER_UID="$(id -u)" CHAMBER_GID="$(id -g)" \
  docker compose --env-file /dev/null -p "$project" -f compose.yaml up -d --build --wait
```

Use `./chamberhost up` for household, custom paths, SSH, CA or optional modules.
Profiles expose the optional service definitions for inspection. Selecting
a profile alone cannot provision keys, enroll devices or install MCP binaries.

## Credentials

With no seed, `setup` creates a private mode-0700 state directory, generates
32 random bytes per enabled credential and stores their URL-safe encodings in
`secrets.json` (0600). `--state` changes both the installation path and the
seed location. There is no shared checkout-level secret store.

To pre-seed a **new** installation, prepare a directory containing only a
private copy of [secrets.example.json](../secrets.example.json):

```sh
mkdir -m 700 .chamberhost
install -m 600 secrets.example.json .chamberhost/secrets.json
```

Edit the private copy in a trusted editor before `./chamberhost setup`. Replace
`owner` with your selected username or create entries matching `--users`.
Omitted users, fields and `null` values receive fresh defaults. Supply unique
random strings of 24–128 characters drawn from `A–Z`, `a–z`, `0–9`, `_` and
`-`. Unknown or duplicate fields, unknown users, reused credentials, unsafe
permissions and non-null keys for disabled services are rejected.

* `ui_password` and `server_password` become separate per-user files under
  `users/USER/access/`. Only that user's web instance mounts the directory.
* `gateway_key` authorizes the member at the gateway. With a direct connection,
  the member reads it from `access/gateway-key`. With compression, the proxy
  receives this key and `proxy_token` via its private `proxy/proxy.env`; the
  web instance receives only the proxy token as its gateway client key.
  The gateway's private `config.yaml` contains the authorized gateway keys.

Setup never rewrites a supplied seed. For a partial seed the generated values
exist in the provisioned service files only. The seed is read once; editing it
later does not rotate installed credentials. A second setup against an existing
installation is refused. Keep SSH identity and known-host files, Tailscale keys,
provider credentials, Authentik client tokens and the restic passphrase in the
separate formats described in [modules](modules.md) and below.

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

Git ignores `secrets.json` at any depth, `.chamberhost/` and `workspace/`.
Put custom storage and
backup paths outside the checkout. Never publish private files, generated
Compose output, browser tokens or logs.

## Verification

`./chamberhost check` validates the Compose model. `./chamberhost status`
should show a healthy web service per user. A fresh anonymous request to
`/api/info` must return 401. Open the configured workspace in the browser and resume its
session in the TUI. After `down` followed by `up`, check the same session ID
and a workspace file. No prompt or provider is necessary for these checks.

For contributor checks use Linux, Git, Python 3.10+, Compose v2.24+ with
`config --no-env-resolution`, Bash, GNU coreutils, Node.js 22+, ShellCheck
0.9+ and [prek](https://prek.j178.dev/) 0.5.4 (the CI version). The first
prek run downloads its pinned Ruff environment.

```sh
prek run --all-files             # lint tracked files only
scripts/check.sh                 # lint, Compose and JS validation, unit tests
python3 -B tests/smoke.py --household  # separate, starts disposable services
```

GitHub Actions runs `scripts/check.sh` for pull requests and pushes to `main`,
with read-only repository access. It needs no provider or running installation.
The host-shell tests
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

### Version and drift check

```sh
scripts/check-opencode-version.sh --registry-only
scripts/check-opencode-version.sh --state /path/to/state --offline
scripts/check-opencode-version.sh
```

The first command compares Dockerfile pins to the two public npm `latest`
versions. The second checks the image ID and tag, OpenCode CLI, package and
authenticated API, plus the web package, health version and readiness of
**every** project member. The last runs both checks using `.chamberhost/`
relative to the current directory. The bundled TUI runs in the web container.
If you also maintain a host binary, `--host-cli /path/to/opencode2` checks its
`--version`. The helper never starts a server, installs updates or sends prompts.

Exit status: `0` matches, `1` drift or missing service, `2` unavailable check
or invalid input. A newer npm release is a reason to test an upgrade, not
evidence that the pinned pair is incompatible.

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
no network. For installations with `secrets.json`, the helper mounts only
`install.json`, `compose.json`, `users/`, and any `gateway/` and `authentik.yaml`
from state, plus the selected workspaces. The backup includes working credentials
but excludes the full seed and unrelated state files. Keep a separately encrypted
copy of the seed if you need the original. A restore runs from the provisioned
files without a seed. Older installations without a bundle retain whole-state
backup behavior. Preserve the source version and any public env customizations
separately. Schedule this sequence in a
maintenance window if you need regular backups. Check failures before relying
on a snapshot.

Restore requires a new directory and verifies the restored files. `snapshots`,
`check` and `restore` also work from a clean copy of the source after losing
local state. Inspect `state/` and `workspace/` inside the target. Check the
files and SQLite databases offline. With the original deployment stopped,
restore the directories to their original paths and ownership and restrict the
state directory to mode 0700. Preserve any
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
