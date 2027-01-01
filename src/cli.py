"""Provision one Compose project and attach to its managed OpenCode servers."""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

from .integrations import authentik, quota, restic
from .provision import MODULES, compose, create, prepare, validate


def wizard(args):
    if not shutil.which("gum"):
        raise SystemExit("Gum is not installed. Install it separately or run setup without --gum.")
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise SystemExit("--gum needs a terminal. Use plain setup for automation.")

    def gum(*command):
        result = subprocess.run(["gum", *command], stdout=subprocess.PIPE, text=True, check=False)
        if result.returncode:
            raise SystemExit("Setup cancelled.")
        return result.stdout.rstrip("\n")

    def field(label, default):
        return gum("input", "--header", label, "--value", str(default))

    args.workspace = field("Workspace (parent directory for a household)", args.workspace)
    args.users = field("One user or comma-separated household names", args.users)
    args.port = int(field("First localhost web port", args.port))
    choice = gum("choose", "--header", "Optional modules", "None", "Choose modules")
    args.modules = ""
    if choice == "Choose modules":
        args.modules = ",".join(gum("choose", "--no-limit", "--header",
                                    "Space selects, Enter accepts", *MODULES).splitlines())
    if "memory" in args.modules.split(","):
        args.memory_url = field("OpenViking HTTPS MCP URL", args.memory_url or "")
    if "gateway" in args.modules.split(","):
        args.gateway_model = field("Model ID advertised by your gateway", args.gateway_model or "")
    access = gum("choose", "--header", "Shell access", "Container only", "SSH to host")
    args.host_shell = None
    if access == "SSH to host":
        args.host_shell = field("SSH target for the single user (user@host)", "")
        if not args.host_shell:
            raise SystemExit("Missing SSH target. Setup cancelled.")
        gum("confirm", "--default=false", "Grant terminal and agent shell access to this host account?")
    config = validate(args)
    print(f"Users: {args.users}; workspace: {config['workspace']}; first port: {args.port}; "
          f"modules: {args.modules or 'none'}; shell: {args.host_shell or 'container'}", file=sys.stderr)
    gum("confirm", "Write configuration?")
    return config


def dispatch():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=Path(".chamberhost"))
    commands = parser.add_subparsers(dest="action", required=True)
    setup = commands.add_parser("setup", help="create a new installation")
    setup.add_argument("--gum", action="store_true", help="use the optional interactive wizard")
    setup.add_argument("--workspace", default="./workspace")
    setup.add_argument("--users", default="owner", help="comma-separated instance names")
    setup.add_argument("--port", type=int, default=3001)
    setup.add_argument("--modules", default="", help=", ".join(MODULES))
    setup.add_argument("--host-shell", metavar="USER@HOST", help="opt into SSH for a single instance")
    setup.add_argument("--memory-url", metavar="HTTPS_URL")
    setup.add_argument("--gateway-model")
    setup.add_argument("--ca", type=Path, help="additional trusted PEM CA file")
    for action in ("up", "down", "status", "check", "build"):
        commands.add_parser(action)
    for action in ("tui", "quota"):
        sub = commands.add_parser(action)
        sub.add_argument("user", nargs="?", default=None)
        if action == "tui":
            sub.add_argument("--session", metavar="ID")
    auth = commands.add_parser("authentik")
    auth.add_argument("--origin", required=True, help="public https://hostname of the Authentik proxy")
    backup = commands.add_parser("backup")
    backup.add_argument("operation", choices=["init", "save", "check", "snapshots", "restore"])
    backup.add_argument("--repository", type=Path, required=True)
    backup.add_argument("--password-file", type=Path, required=True)
    backup.add_argument("--target", type=Path)
    backup.add_argument("--snapshot", default="latest")
    args = parser.parse_args()
    if args.action == "setup" and args.state.is_symlink():
        raise ValueError("Setup requires a real state directory, not a symlink.")
    args.state = args.state.resolve()
    if args.action == "setup":
        config = wizard(args) if args.gum else validate(args)
        create(args.state, config)
        print(f"Configuration: {args.state}/compose.json")
        for index, user in enumerate(config["users"]):
            print(f"{user}: http://127.0.0.1:{args.port + index}  "
                  f"password file: {args.state}/users/{user}/access/ui-password")
        return

    spec = args.state / "install.json"
    if args.action == "backup" and args.operation in ("snapshots", "check", "restore") and not spec.exists():
        restic(None, args, None)
        return
    config = json.loads(spec.read_text())
    run = compose(args.state, config)
    users = config["users"]
    action = args.action
    if action in ("quota", "backup", "authentik") and action not in config["modules"]:
        raise SystemExit(f"{action} is not enabled in this installation.")
    if action in ("tui", "quota"):
        user = args.user or users[0]
        if user not in users:
            raise SystemExit("Unknown instance.")
        if action == "tui":
            session = ["--session", args.session] if args.session else []
            run("exec", f"web-{user}", "chamber-attach", *session)
        else:
            quota(run, user)
    elif action == "backup":
        restic(run, args, config)
    elif action == "authentik":
        url = urlsplit(args.origin)
        if url.scheme != "https" or not re.fullmatch(r"[a-z0-9.-]+", url.netloc) or url.path or url.query or url.fragment:
            raise ValueError("Expected https://hostname with no path, port or credentials")
        authentik(run, args.state, config, args.origin)
    elif action == "check":
        run("config", "--quiet")
    elif action == "up":
        prepare(args.state, config)
        run("up", "--detach", "--wait", "--wait-timeout", "180", "--build")
    elif action == "build":
        run("build", "web-" + users[0])
    else:
        run("ps" if action == "status" else "down")


def main():
    try:
        dispatch()
    except KeyboardInterrupt:
        sys.exit("Cancelled.")
    except subprocess.CalledProcessError as error:
        sys.exit(f"Command failed (exit {error.returncode}).")
    except (OSError, ValueError) as error:
        sys.exit(str(error))
