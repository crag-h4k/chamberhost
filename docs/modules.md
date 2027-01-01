# Optional modules

Choose modules during `setup`. The examples below are alternatives for **new**
installs. Combine names in one `--modules` list. A private user directory
means `.chamberhost/users/USER/` or its equivalent under `--state`.
Keep passwords, enrollment files and private settings mode 0600.

## Authentik LAN sign-in

Use an existing Authentik installation with a proxy outpost, browser-trusted
TLS, LAN DNS and one existing Authentik username per instance. The blueprint
uses the standard authentication, implicit-consent authorization and
invalidation flows and managed proxy scopes.

```sh
./chamberhost setup --users alice,bob --modules authentik
./chamberhost up
./chamberhost authentik --origin https://chat.example.org
```

The last command authenticates locally, registers an OpenChamber browser client
per user, and writes a **secret** `.chamberhost/authentik.yaml`. Import it
privately via [Authentik blueprints](https://docs.goauthentik.io/customize/blueprints/).
Assign the generated proxy provider to your outpost. On the same Docker host,
attach the outpost to each network printed by the command; declare those
networks external in the outpost's own Compose project. Use one outpost per
installation to avoid ambiguous service names. Route the public HTTPS hostname
to the outpost, including WebSocket upgrades. Keep the app ports loopback-only.

The application policy accepts only active members. The scope mapping selects
the exact username's backend and injects that backend's bearer token. Unknown
users have no working fallback. Test both users in separate private windows,
then a nonmember. Verify the displayed workspace and that a session created
as one user is absent for the other. Revoke LAN clients in each OpenChamber
instance if the blueprint leaks. Move the old blueprint aside before generating
a replacement, apply it and revoke old clients. Disconnect an externally managed
outpost from the project networks before `down` and reconnect after `up`.

## Tailscale phone access

```sh
./chamberhost setup --users alice,bob --modules tailscale
```

Enable MagicDNS and HTTPS certificates on your tailnet. Provision a separate
enrollment key in each user's `tailnet/key` file. Restrict each node's port 443
to the intended user with tailnet grants. Run `./chamberhost up`. Each userspace
sidecar shares only its own web container's network namespace. Tailscale Serve
terminates HTTPS and forwards to `127.0.0.1:3001`. There is no public Funnel,
Docker socket, TUN mount or host network. The Tailscale CLI inside the sidecar
uses `--socket=/tmp/tailscaled.sock`.

On the phone, join the tailnet and open the HTTPS machine name listed in the
Tailscale console. Sign in with **that instance's web password** and check the
session picker. Test denial from another account. Node state persists in
`tailnet/state/`; protect it like an enrollment key. Use one-use keys and
revoke them after enrollment. The mounted key file must still exist on
subsequent starts. To replace a node, revoke the old machine first.

## Voice

`--modules voice` enables local dictation with automatic sending off. In the
web voice settings, download a local recognition model and a local speech
model for your language. Select local playback for read-aloud. Allow microphone
access on localhost or a trusted HTTPS origin. Dictate a short phrase, verify
the draft, then use read-aloud on a message. The server stores downloaded
models in the user's home. The CPU, memory and download size depend on model
choice. The base build includes native speech support and downloads no models.

## OpenViking memory

```sh
./chamberhost setup --modules memory --memory-url https://memory.example.org/mcp
```

Supply a reachable [OpenViking MCP](https://docs.openviking.ai/en/agents/mcp)
server with HTTPS and OAuth enabled. For a private trust chain, also pass
`--ca /path/to/public-ca.pem`. In each TUI open `/mcps`, authorize that
user's identity and check the connection before saving a test memory. Use a
different OpenViking account or appropriately restricted private scope per
user; instance isolation cannot isolate a shared remote account. This enables
MCP tools. Automatic conversation capture requires a separately reviewed
plugin. Do not put credentials in URLs.

## Caveman and the shared model gateway

`--modules caveman` installs Caveman MCP per user. `up` downloads the pinned
Linux executable from the upstream release and verifies its SHA-256 before
mounting it read-only. Check for `caveman` in `/mcps`. Its tools compress
payloads and retrieve exact originals. The local recovery store contains
uncompressed material; include it in your data retention decisions.

```sh
./chamberhost setup --users alice,bob --modules gateway --gateway-model example-model
```

This starts one CLIProxyAPI endpoint on the two private networks. Each user
has a distinct generated gateway key. The upstream account, limits, billing
and gateway administrator are shared. Check that your provider permits this.
There is no shared session database. The gateway has no published port.

Before `up`, edit the operator-only `.chamberhost/gateway/config.yaml`.
It starts as JSON (valid YAML). Preserve its `api-keys`, `auth-dir` and other
settings. For an OpenAI-compatible upstream, add a top-level entry like this
inside the JSON object, with a comma after the preceding field:

```json
"openai-compatibility": [{
  "name": "upstream",
  "base-url": "https://provider.example.org/v1",
  "api-key-entries": [{"api-key": "REPLACE_IN_PRIVATE_FILE"}],
  "models": [{"name": "provider-model-id", "alias": "example-model"}]
}]
```

Use the alias from `--gateway-model`. See the
[pinned server example](https://github.com/router-for-me/CLIProxyAPI/blob/v7.3.19/config.example.yaml)
for other account types. Start the project and select the `gateway` model.
Without upstream credentials the service can start but cannot answer prompts.

Choosing **both** `gateway,caveman` routes the configured gateway provider
through a separate authenticated Caveman proxy per user. This enables lossy
compression and shares that user's recovery database with their MCP server.
The proxy can reach the named gateway; other providers and the memory service
keep their own routes. The image compressor has narrower language support
than the native release. To keep gateway traffic direct, select `gateway`
alone. Treat the private proxy environment and resolved Compose output as
secret. Use `check` rather than dumping configuration.

## Quota

With `--modules quota`, run `./chamberhost quota alice` to request the web
server's account usage summary. It reports supported Codex or Claude login
windows without account names or credentials. A missing login yields an empty
report. This checks the user's connected accounts, not an upstream account
held only by a separate gateway. It does not submit a model prompt.

## Host shell

Default terminal and agent shell commands execute in the container. For an
explicit single-user SSH opt-in:

```sh
./chamberhost setup --workspace "/srv/Team Projects" --host-shell worker@host.docker.internal
```

Provision `ssh/identity` and `ssh/known_hosts` in that user's private directory.
Use a dedicated non-root account, a narrowly authorized key and a host key
verified independently. The SSH client requires a pinned host key and
noninteractive authentication. `up` checks both files before starting.

Target the **same Linux host** that owns the Docker bind mount. The account
needs a POSIX-compatible login shell, Bash, GNU coreutils and access to the
workspace. Only the chosen workspace is mounted at its canonical absolute
host path. Open that path in the web UI and TUI, e.g. `/srv/Team Projects`.
File tools and SSH commands then use identical absolute and relative paths.

For each terminal or command the wrapper enters the current physical
directory on the host, including nested project directories. It checks both
the path and filesystem device/inode against the container. Missing, replaced
or inaccessible directories and working directories outside the mount fail
closed. The resulting Bash skips profile and rc files to prevent startup
scripts from changing directories. Check `pwd -P` in a nested project before
using the shell. Recreate the installation's mount configuration if you move
the workspace. Neither a second machine nor a separate checkout is supported.

This grants the agent and anyone controlling that instance the SSH account's
permissions. The instance can read its key. Avoid Docker or administrator
access on that account. Revoke the key to withdraw access.

## Encrypted backup

`--modules backup` enables the offline restic commands in the
[operations guide](operations.md). It adds no long-running service.
