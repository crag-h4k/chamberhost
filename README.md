# chamberhost

Run OpenChamber and OpenCode 2 on one always-on Linux machine. Start a session
in the browser, close the tab, then reopen the same session in the terminal.
OpenChamber manages one OpenCode server per user. Docker restarts the service
after a reboot unless you stopped it.

The default install has one user, one workspace, one persistent home and one
loopback web port. It needs no provider, model, account or optional service to
start. Sending a prompt requires a provider you configure.

## Install

Use a non-root account with a local Docker Engine, Docker Compose v2.24+
with `config --no-env-resolution`, Python 3.10+ and internet access for the build. Linux x86-64 is
the tested platform. Run commands from this directory. Keep the source and
private state outside any workspace you give to the agent.

Clone the repository and run plain setup without a terminal:

```sh
git clone https://github.com/crag-h4k/chamberhost.git
cd chamberhost
docker compose config -q
./chamberhost setup
./chamberhost check
./chamberhost up
```

For an interactive install, install [Gum](https://github.com/charmbracelet/gum#installation)
yourself and substitute `./chamberhost setup --gum` for `./chamberhost setup`.
Press Enter for the defaults. To select modules, choose **Choose modules**,
mark items with Space, then press Enter. Host SSH is a separate decision with
a default-no confirmation. Ctrl-C or declining the final prompt exits before
writing files. If Gum or a terminal is unavailable, use plain setup.

Both paths read [compose.yaml](compose.yaml) and generate the same Compose model,
apart from fresh credentials, project ID and installation-specific paths.
Setup writes private `.chamberhost/compose.json` and `.chamberhost/secrets.json`
files and prints the location of each UI password file. It refuses to replace
an existing installation. `up` builds the pinned runtime and waits for OpenCode
readiness.

1. Open <http://127.0.0.1:3001> on the Docker host. Use the password in
   `.chamberhost/users/owner/access/ui-password`. From another computer, use
   a trusted tunnel or the [access modules](docs/modules.md).
2. Open `/workspace` in OpenChamber. That is `./workspace` on the host.
   Configure your own provider with the web provider settings or the TUI's
   `/connect`. Choose a model before sending a prompt.
3. Run `./chamberhost tui`. Select the browser session in the session picker,
   or use `./chamberhost tui owner --session SESSION_ID`. The wrapper runs
   the pinned CLI inside the service with an explicit `--server`. Port 4096
   stays inside the container.

For a different workspace or port, pass `--workspace /srv/projects --port 3100`
to `setup`. To keep generated files elsewhere, put `--state /path/to/state`
**before** the subcommand on every invocation. Use absolute paths in automation.
`./chamberhost status` shows health and ports. `./chamberhost down` removes
the project's containers and networks; `up` reuses the homes and workspaces.

## Customize before setup

Read or edit [compose.yaml](compose.yaml) before installing. Check all four
service definitions with `docker compose --profile '*' config -q`. This works
without credentials. `setup` supplies the private files, project ID, workspace
paths and selected services. Use `./chamberhost up` to start that installation.

The public service settings live in [`envs/*.yaml`](envs/). Compose loads
them with `extends`. Edit the fragments before setup or set the documented
interpolation variables. Optional local files can add settings not defined
in YAML.

For operator-supplied credentials, start from [secrets.example.json](secrets.example.json).
The private seed goes in the selected state directory, never in `compose.yaml`.
See [Compose customization and credential handling](docs/operations.md#compose-and-environment-files)
for per-service `envs/` paths, raw Compose prerequisites and partial seeds.

## Household

For a fresh installation:

```sh
./chamberhost setup --users alice,bob --workspace ./workspace --port 3100
./chamberhost up
./chamberhost tui bob
```

Alice gets port 3100 and `workspace/alice`; Bob gets port 3101 and
`workspace/bob`. Each has separate UI and server passwords, settings,
provider logins, sessions, storage and a Compose network. Each container
sees only its own workspace as `/workspace`. Use distinct, trusted names
and real directories. The host operator and anyone with Docker access can
read both users' data. This is for a trusted household, not hostile tenants.

## Options and operations

Pass a comma-separated list to `setup --modules`:
`authentik`, `tailscale`, `voice`, `memory`, `caveman`, `quota`, `gateway`,
`backup`. Some choices need additional inputs **before** `up`.
`--host-shell USER@HOST` explicitly enables single-user SSH on the Docker
host. In this mode only, open the workspace at its absolute host path instead
of `/workspace`. `--ca PATH` adds an operator-supplied public
PEM CA certificate to web and OpenCode trust. No CA is required by default.

* [Modules: prerequisites, access boundaries and checks](docs/modules.md)
* [Persistence, tests, upgrades, backup, restore and migration](docs/operations.md)
* [MIT license](LICENSE) and [upstream notices and pins](docs/third-party.md)

## Checks

Run `scripts/check.sh` for the same lint and lightweight tests as CI.
Use `scripts/check-opencode-version.sh --offline` to compare a running
installation with the Dockerfile pins. Omit `--offline` to check npm latest
too. See [requirements and exit codes](docs/operations.md#verification).

## Repository layout

`./chamberhost` starts the CLI in [`src/`](src/), alongside the installer
and integration helpers. [compose.yaml](compose.yaml) defines the services.
The root [Dockerfile](Dockerfile) copies only the
container scripts in [`runtime/`](runtime/). See [`scripts/`](scripts/) for
maintenance checks, [`docs/`](docs/) for operator guides and [`tests/`](tests/)
for the setup and Docker tests.
