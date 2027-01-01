"""Build the Compose model from a validated, non-secret installation spec."""
import hashlib
import json
import os
import platform
import re
import secrets
import shutil
import ssl
import subprocess
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen

from .credentials import initialize
from .model import render

ROOT = Path(__file__).resolve().parents[1]
MODULES = ("authentik", "tailscale", "voice", "memory", "caveman", "quota", "gateway", "backup")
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
    return {
        "workspace": str(workspace), "users": users, "port": args.port, "modules": modules,
        "host_shell": args.host_shell, "memory_url": args.memory_url, "gateway_model": args.gateway_model,
        "ca": str(args.ca.resolve()) if args.ca else None,
    }


def write(path, contents):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x") as stream:
        stream.write(contents if isinstance(contents, str) else json.dumps(contents, indent=2) + "\n")


def mount(source, target):
    return {"type": "bind", "source": str(source), "target": target,
            "read_only": True, "bind": {"create_host_path": False}}


def compose(state, config):
    def run(*args, **options):
        return subprocess.run(["docker", "compose", "--env-file", "/dev/null",
                               "-p", config["project"], "-f", str(state / "compose.json"), *args],
                              check=True, **options)
    return run


def tailnet(base):
    directory = base / "tailnet"
    (directory / "state").mkdir(parents=True)
    write(directory / "serve.json", {
        "TCP": {"443": {"HTTPS": True}},
        "Web": {"${TS_CERT_DOMAIN}:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:3001"}}}},
    })


def gateway(state, keys):
    directory = state / "gateway"
    (directory / "auth").mkdir(parents=True)
    # JSON is valid YAML. Keep upstream credentials out of instance homes.
    write(directory / "config.yaml", {
        "host": "", "port": 8317, "auth-dir": "/auth", "api-keys": keys,
        "remote-management": {"allow-remote": False, "disable-control-panel": True},
        "usage-statistics-enabled": False, "logging-to-file": False, "ws-auth": True,
    })


def compressor(base, credentials):
    directory = base / "proxy"
    inbound = credentials["proxy_token"]
    gateway_key = credentials["gateway_key"]
    write(base / "access/gateway-key", inbound)
    write(directory / "proxy.env", f"CAVEMAN_AUTH_TOKEN={inbound}\nGATEWAY_KEY={gateway_key}\n")
    write(directory / "proxy.yaml", {"compat": {"gateway": {
        "base_url": "http://gateway:8317", "api_key_env": "GATEWAY_KEY",
    }}})
    recovery = base / "home/.caveman"
    recovery.mkdir()


def instance(base, service, config, user, credentials):
    home = base / "home"
    access = base / "access"
    modules = config["modules"]
    write(access / "ui-password", credentials["ui_password"] + "\n")
    write(access / "server-password", credentials["server_password"] + "\n")
    env = service.setdefault("environment", {})
    workdir = service["working_dir"]
    volumes = service["volumes"]
    if config["ca"]:
        volumes.append(mount(base / "trust.pem", "/run/trust.pem"))
        shutil.copyfile(config["ca"], base / "trust.pem")
        env["NODE_EXTRA_CA_CERTS"] = "/run/trust.pem"
    if config["host_shell"]:
        (base / "ssh").mkdir()
        volumes.append(mount(base / "ssh", "/run/ssh"))
        service.setdefault("extra_hosts", []).append("host.docker.internal:host-gateway")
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
        if "caveman" in modules:
            endpoint = f"http://compress-{user}:8787/compat/gateway/v1"
        else:
            endpoint = "http://gateway:8317/v1"
            write(access / "gateway-key", credentials["gateway_key"])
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


def create(state, config):
    users = config["users"]
    config["project"] = "chamberhost-" + secrets.token_hex(5)
    model = render(ROOT, state, config)
    credentials = initialize(state, users, config["modules"])
    for user in users:
        base = state / "users" / user
        workspace = Path(config["workspace"])
        if len(users) > 1:
            workspace /= user
        workspace.mkdir(parents=True, exist_ok=True)
        instance(base, model["services"]["web-" + user], config, user, credentials[user])
        if "tailscale" in config["modules"]:
            tailnet(base)
        if "proxy_token" in credentials[user]:
            compressor(base, credentials[user])
    if "gateway" in config["modules"]:
        gateway(state, [credentials[u]["gateway_key"] for u in users])
    write(state / "install.json", config)
    write(state / "compose.json", model)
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
