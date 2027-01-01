"""Build the Compose model from a validated, non-secret installation spec."""
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import ssl
import subprocess
from urllib.parse import urlsplit
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
MODULES = ("authentik", "tailscale", "voice", "memory", "caveman", "quota", "gateway", "backup")
GATEWAY = "eceasy/cli-proxy-api:v7.3.19@sha256:d8fb8d2d7a847696332d8abf66bd907b129174fa626d84fd1c95e587d620010a"
TAILSCALE = "tailscale/tailscale:v1.106.6@sha256:b6f00ab1c0a8423591e587847c58ac21f64c043fc644a161a7f85791dbd94f45"
PROXY = "ghcr.io/juliusbrussee/caveman-proxy:bin-v2.1.0@sha256:da293df3c6929c7b31eba580f7af74da0448e83a55a973cca86e81041877d0bb"
CAVEMAN = {
    "x86_64": ("amd64", "24339e645da66fb3580e3d9410743499845748238f01d0dc8097330fcb0f9bde"),
    "aarch64": ("arm64", "fb49b996eee5a297a674a067979931d9a28d59cbe735be2b9104e7519ef7042a"),
}


def validate(args):
    if not os.getuid():
        raise ValueError("Run setup as the non-root owner of the workspace.")
    users = [name.strip() for name in args.users.split(",")]
    if len(set(users)) != len(users) or not all(re.fullmatch("[a-z][a-z0-9-]{0,23}", u) for u in users):
        raise ValueError("Use distinct lowercase user names, 1–24 letters, digits or hyphens, starting with a letter.")
    if not 1024 <= args.port <= 65536 - len(users):
        raise ValueError("Choose consecutive unprivileged ports below 65536.")
    if not args.workspace.strip():
        raise ValueError("Workspace required.")
    workspace = Path(args.workspace).expanduser().resolve()
    if workspace == Path.home() or args.state.is_relative_to(workspace) or workspace.is_relative_to(args.state) \
            or ROOT.is_relative_to(workspace) or workspace in (Path("/etc"), Path("/var"), Path("/home"), Path("/run")):
        raise ValueError("Choose a dedicated workspace separate from the installation and private state.")
    for path in (workspace, args.state, ROOT):
        if any(c in str(path) for c in "$\n\r,"):
            raise ValueError("Installation paths cannot contain commas, newlines or dollar signs.")
    for path in [workspace] + ([workspace / u for u in users] if len(users) > 1 else []):
        if path.is_symlink() or (path.exists() and not path.is_dir()):
            raise ValueError("Workspace entries must be real directories.")
    modules = sorted({m.strip() for m in args.modules.split(",") if m.strip()})
    if set(modules) - set(MODULES):
        raise ValueError("Unknown module. Choices: " + ", ".join(MODULES))
    if "caveman" in modules and platform.machine() not in CAVEMAN:
        raise ValueError("Caveman requires x86_64 or aarch64 Linux.")
    if args.host_shell is not None and (len(users) != 1 or not re.fullmatch(
            r"[a-z_][a-z0-9_-]*@[A-Za-z0-9][A-Za-z0-9.-]*", args.host_shell)):
        raise ValueError("Host shell requires a single user and an explicit user@host target.")
    if args.host_shell and any(workspace.is_relative_to(p) or Path(p).is_relative_to(workspace)
                               for p in ("/home/node", "/run", "/usr", "/bin", "/sbin", "/lib", "/lib64",
                                         "/etc", "/proc", "/sys", "/dev")):
        raise ValueError("SSH workspace conflicts with a required container path.")
    if "gateway" in modules and not re.fullmatch(r"[\w.-]+", args.gateway_model or ""):
        raise ValueError("Set --gateway-model to an upstream model ID.")
    if "memory" in modules:
        url = urlsplit(args.memory_url or "")
        if url.scheme != "https" or not url.hostname or url.username or url.password or url.query \
                or url.fragment or not url.path.endswith("/mcp"):
            raise ValueError("Set --memory-url to the HTTPS OpenViking /mcp endpoint without credentials.")
    elif args.memory_url:
        raise ValueError("--memory-url requires the memory module.")
    if args.ca:
        ssl.create_default_context(cafile=str(args.ca))
        if b"PRIVATE KEY" in args.ca.read_bytes():
            raise ValueError("Supply only public CA certificates.")
    return dict(workspace=str(workspace), users=users, port=args.port, modules=modules,
                host_shell=args.host_shell, memory_url=args.memory_url, gateway_model=args.gateway_model,
                ca=str(args.ca.resolve()) if args.ca else None)


def write(path, contents):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x") as stream:
        stream.write(contents if isinstance(contents, str) else json.dumps(contents, indent=2) + "\n")


def mount(source, target, writable=False):
    return {"type": "bind", "source": str(source), "target": target,
            "read_only": not writable, "bind": {"create_host_path": False}}


def compose(state, config):
    def run(*args, **options):
        return subprocess.run(["docker", "compose", "--env-file", "/dev/null",
                               "-p", config["project"], "-f", str(state / "compose.json"), *args],
                              check=True, **options)
    return run


def runtime():
    return {"restart": "unless-stopped", "init": True, "user": f"{os.getuid()}:{os.getgid()}",
            "cap_drop": ["ALL"], "security_opt": ["no-new-privileges:true"],
            "logging": {"driver": "json-file", "options": {"max-size": "10m", "max-file": "3"}}}


def tailnet(base, user, project):
    directory = base / "tailnet"
    (directory / "state").mkdir(parents=True)
    write(directory / "serve.json", {
        "TCP": {"443": {"HTTPS": True}},
        "Web": {"${TS_CERT_DOMAIN}:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:3001"}}}},
    })
    return {**runtime(), "image": TAILSCALE, "network_mode": f"service:web-{user}",
            "environment": {"TS_HOSTNAME": f"{project}-{user}", "TS_USERSPACE": "true",
                            "TS_AUTH_ONCE": "true", "TS_AUTHKEY": "file:/run/tailnet/key",
                            "TS_STATE_DIR": "/var/lib/tailscale", "TS_SOCKET": "/tmp/tailscaled.sock",
                            "TS_SERVE_CONFIG": "/run/tailnet/serve.json",
                            "TS_EXTRA_ARGS": "--accept-dns=false --accept-routes=false"},
            "volumes": [mount(directory / "state", "/var/lib/tailscale", True),
                        mount(directory / "serve.json", "/run/tailnet/serve.json"),
                        mount(directory / "key", "/run/tailnet/key")]}


def gateway(state, users, keys):
    directory = state / "gateway"
    (directory / "auth").mkdir(parents=True)
    # JSON is valid YAML. Keep upstream credentials out of instance homes.
    write(directory / "config.yaml", {
        "host": "", "port": 8317, "auth-dir": "/auth", "api-keys": keys,
        "remote-management": {"allow-remote": False, "disable-control-panel": True},
        "usage-statistics-enabled": False, "logging-to-file": False, "ws-auth": True,
    })
    return {**runtime(), "image": GATEWAY, "networks": ["net-" + u for u in users],
            "environment": {"HOME": "/auth"},
            "volumes": [mount(directory / "auth", "/auth", True),
                        mount(directory / "config.yaml", "/CLIProxyAPI/config.yaml")]}


def compressor(base, user, gateway_key):
    directory = base / "proxy"
    inbound = secrets.token_urlsafe(32)
    write(base / "access/gateway-key", inbound)
    write(directory / "proxy.env", f"CAVEMAN_AUTH_TOKEN={inbound}\nGATEWAY_KEY={gateway_key}\n")
    write(directory / "proxy.yaml", {"compat": {"gateway": {
        "base_url": "http://gateway:8317", "api_key_env": "GATEWAY_KEY",
    }}})
    recovery = base / "home/.caveman"
    recovery.mkdir()
    return {**runtime(), "image": PROXY, "networks": ["net-" + user],
            "env_file": [str(directory / "proxy.env")],
            "environment": {"CAVEMAN_LISTEN": "0.0.0.0:8787", "CAVEMAN_HOME": "/data",
                            "CAVEMAN_CONFIG": "/etc/proxy.yaml", "CAVEMAN_CCR_DB": "/data/ccr.db",
                            "CAVEMAN_MODE": "compress", "CAVEMAN_RECOVERY": "mcp",
                            "CAVE_SSRF_ALLOWLIST": "gateway", "DO_NOT_TRACK": "1"},
            "volumes": [mount(directory / "proxy.yaml", "/etc/proxy.yaml"), mount(recovery, "/data", True)]}


def instance(base, workspace, config, index, keys):
    home = base / "home"
    access = base / "access"
    modules = config["modules"]
    user = config["users"][index]
    for password in ("ui-password", "server-password"):
        write(access / password, secrets.token_urlsafe(32) + "\n")
    env = {}
    workdir = str(workspace) if config["host_shell"] else "/workspace"
    volumes = [mount(home, "/home/node", True), mount(workspace, workdir, True),
               mount(access, "/run/chamber")]
    if config["ca"]:
        volumes.append(mount(base / "trust.pem", "/run/trust.pem"))
        shutil.copyfile(config["ca"], base / "trust.pem")
        env["NODE_EXTRA_CA_CERTS"] = "/run/trust.pem"
    if config["host_shell"]:
        (base / "ssh").mkdir()
        volumes.append(mount(base / "ssh", "/run/ssh"))
        env.update(CHAMBER_SSH_TARGET=config["host_shell"], CHAMBER_WORKSPACE=workdir,
                   SHELL="/usr/local/bin/host-shell",
                   OPENCHAMBER_TERMINAL_SHELL="/usr/local/bin/host-shell")
    code = {"$schema": "https://opencode.ai/config.json", "update": "disable"}
    if config["host_shell"]:
        code["shell"] = env["SHELL"]
    mcp = {}
    if "caveman" in modules:
        volumes.append(mount(base / "caveman-mcp", "/usr/local/bin/caveman-mcp"))
        mcp["caveman"] = {"type": "local", "command": ["/usr/local/bin/caveman-mcp"]}
    if "memory" in modules:
        mcp["openviking"] = {"type": "remote", "url": config["memory_url"]}
    if mcp:
        code["mcp"] = {"servers": mcp}
    if "gateway" in modules:
        keys.append(secrets.token_urlsafe(32))
        if "caveman" in modules:
            endpoint = f"http://compress-{user}:8787/compat/gateway/v1"
        else:
            endpoint = "http://gateway:8317/v1"
            write(access / "gateway-key", keys[-1])
        model = config["gateway_model"]
        code["providers"] = {"gateway": {
            "name": "Shared gateway", "package": "@ai-sdk/openai-compatible",
            "settings": {"baseURL": endpoint, "apiKey": "{file:/run/chamber/gateway-key}"},
            "models": {model: {"name": model}},
        }}
    write(home / ".config/opencode/opencode.json", code)
    settings = {"lastDirectory": workdir, "homeDirectory": workdir}
    if "voice" in modules:
        settings.update(dictationEnabled=True, dictationAutoSend=False, sttProvider="local")
    write(home / ".config/openchamber/settings.json", settings)
    service = {
        **runtime(), "image": config["project"] + "-runtime:local", "pull_policy": "never",
        "working_dir": workdir, "volumes": volumes, "environment": env, "networks": ["net-" + user],
        "ports": [f"127.0.0.1:{config['port'] + index}:3001"],
        "healthcheck": {
            "test": ["CMD", "node", "-e", "fetch('http://127.0.0.1:3001/health')"
                     ".then(r=>r.json()).then(h=>process.exit(h.isOpenCodeReady?0:1))"],
            "start_period": "60s", "interval": "10s", "timeout": "5s", "retries": 8,
        },
    }
    if index == 0:
        service["build"] = {"context": str(ROOT), "args": {
            "OWNER_UID": str(os.getuid()), "OWNER_GID": str(os.getgid()),
        }}
    if config["host_shell"]:
        service["extra_hosts"] = ["host.docker.internal:host-gateway"]
    return service


def create(state, config):
    # Exclusive creation is the lock. Never regenerate an existing installation's keys.
    if state.exists():
        raise ValueError("State directory already exists. Use its existing configuration or a new --state.")
    state.mkdir(parents=True)
    config["project"] = "chamberhost-" + secrets.token_hex(5)
    users = config["users"]
    services = {}
    networks = {}
    keys = []
    for index, user in enumerate(users):
        base = state / "users" / user
        workspace = Path(config["workspace"])
        if len(users) > 1:
            workspace /= user
        workspace.mkdir(parents=True, exist_ok=True)
        networks["net-" + user] = {}
        services["web-" + user] = instance(base, workspace, config, index, keys)
        if "tailscale" in config["modules"]:
            services["phone-" + user] = tailnet(base, user, config["project"])
        if keys and "caveman" in config["modules"]:
            services["compress-" + user] = compressor(base, user, keys[-1])
    if keys:
        services["gateway"] = gateway(state, users, keys)
    write(state / "install.json", config)
    write(state / "compose.json", {"name": config["project"], "services": services, "networks": networks})
    compose(state, config)("config", "--quiet")


def prepare(state, config):
    for user in config["users"]:
        base = state / "users" / user
        required = []
        if config["host_shell"]:
            required.extend(["ssh/identity", "ssh/known_hosts"])
        if "tailscale" in config["modules"]:
            required.append("tailnet/key")
        for filename in required:
            path = base / filename
            if not path.is_file() or not path.stat().st_size or path.stat().st_mode & 0o077:
                raise ValueError(f"Supply a non-empty mode 0600 file at {path}")
        if "caveman" in config["modules"]:
            arch, checksum = CAVEMAN[platform.machine()]
            binary = base / "caveman-mcp"
            if binary.exists():
                content = binary.read_bytes()
            else:
                url = "https://github.com/JuliusBrussee/caveman/releases/download/bin-v2.1.0/"
                with urlopen(url + "caveman-mcp_linux_" + arch, timeout=90) as response:
                    content = response.read()
            if hashlib.sha256(content).hexdigest() != checksum:
                raise ValueError("Caveman MCP checksum mismatch")
            if not binary.exists():
                with binary.open("xb") as stream:
                    stream.write(content)
                binary.chmod(0o700)
