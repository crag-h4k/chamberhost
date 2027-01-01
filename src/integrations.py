"""Operator-only integrations. No Docker socket or backup password enters a web container."""
import json
import os
import re
import subprocess
from pathlib import Path

from .provision import write

RESTIC = "restic/restic:0.19.1@sha256:136600b6ff6843d61d355f7f71f460a166429f35de6fd11b568fece3c9a4d510"


def web(run, user, operation):
    # Authenticate inside the intended service, never against an unverified host port.
    result = run("exec", "-T", "web-" + user, "node", "--input-type=module", "-", operation,
                 input=Path(__file__).with_name("web.mjs").read_text(), text=True, stdout=subprocess.PIPE)
    return json.loads(result.stdout)


def quota(run, user):
    accounts = web(run, user, "quota")["accounts"]
    if not accounts:
        print("No supported account connected.")
    for account in accounts:
        provider = account["providerId"]
        if provider not in ("codex", "claude"):
            continue
        reading = account.get("reading") or {}
        windows = reading.get("usage", {}).get("windows", {})
        status = account.get("status")
        if status not in {"fresh", "expired", "missing", "unsupported", "transient", "cooldown"}:
            status = "unavailable"
        print(f"{provider}: {status}")
        for window in windows.values():
            used = window.get("usedPercent")
            seconds = window.get("windowSeconds")
            if isinstance(used, (int, float)):
                label = f"{seconds / 3600:g}h" if isinstance(seconds, int) else "window"
                print(f"  {label}: {used:g}% used")


def authentik(run, state, config, origin):
    outfile = state / "authentik.yaml"
    if outfile.exists():
        raise ValueError("Private blueprint exists. Move it aside before rotating browser clients.")
    routes = {}
    for user in config["users"]:
        token = web(run, user, "client")["token"]
        routes[user] = [f"http://web-{user}:3001", token]
    # References use Authentik blueprint YAML tags. The policy and the mapping
    # both reject accounts without an exact match, even during rollout.
    project = config["project"]
    write(outfile, f"""version: 1
metadata:
  name: {project}
entries:
  - model: authentik_providers_oauth2.scopemapping
    id: dispatch
    identifiers: {{name: {project}-route}}
    attrs:
      scope_name: chamberhost
      expression: |
        routes = {routes!r}
        route = routes.get(request.user.username)
        if route is None or not request.user.is_active:
            return {{"ak_proxy": {{"backend_override": "http://127.0.0.1:9"}}}}
        return {{"ak_proxy": {{"backend_override": route[0], "host_header": "{origin[8:]}",
                "user_attributes": {{"additionalHeaders": {{"Authorization": "Bearer " + route[1]}}}}}}}}
  - model: authentik_providers_proxy.proxyprovider
    id: proxy
    identifiers: {{name: {project}}}
    attrs:
      mode: proxy
      external_host: "{origin}"
      internal_host: http://127.0.0.1:9
      intercept_header_auth: false
      authentication_flow: !Find [authentik_flows.flow, [slug, default-authentication-flow]]
      authorization_flow: !Find [authentik_flows.flow, [slug, default-provider-authorization-implicit-consent]]
      invalidation_flow: !Find [authentik_flows.flow, [slug, default-provider-invalidation-flow]]
      property_mappings:
        - !Find [authentik_providers_oauth2.scopemapping, [managed, goauthentik.io/providers/oauth2/scope-openid]]
        - !Find [authentik_providers_oauth2.scopemapping, [managed, goauthentik.io/providers/oauth2/scope-profile]]
        - !Find [authentik_providers_oauth2.scopemapping, [managed, goauthentik.io/providers/proxy/scope-proxy]]
        - !KeyOf dispatch
  - model: authentik_core.application
    id: app
    identifiers: {{slug: {project}}}
    attrs:
      name: {project}
      provider: !KeyOf proxy
      policy_engine_mode: all
  - model: authentik_policies_expression.expressionpolicy
    id: members
    identifiers: {{name: {project}-members}}
    attrs:
      expression: return request.user.is_active and request.user.username in {list(routes)!r}
  - model: authentik_policies.policybinding
    identifiers:
      order: 0
      target: !KeyOf app
      policy: !KeyOf members
    attrs: {{failure_result: false}}
""")
    print("Private Authentik blueprint:", outfile)
    print("Outpost networks:", ", ".join(f"{project}_net-{u}" for u in routes))


def restic(run, args, config):
    repo = args.repository.resolve()
    key = args.password_file.resolve(strict=True)
    workspace = Path(config["workspace"]) if config else args.state
    if not key.is_file() or key.stat().st_mode & 0o077 or not key.stat().st_size:
        raise ValueError("Use a nonempty private password file (0600).")
    for source in (workspace, args.state, repo):
        if key.is_relative_to(source):
            raise ValueError("Keep the backup password outside state, workspaces and repository.")
    if any(repo.is_relative_to(p) or p.is_relative_to(repo) for p in (workspace, args.state)):
        raise ValueError("Choose a separate repository.")
    if args.operation == "init":
        repo.mkdir(parents=True, exist_ok=True)
    command = ["docker", "run", "--rm", "--network", "none", "--cap-drop", "ALL",
               "--security-opt", "no-new-privileges", "--user", f"{os.getuid()}:{os.getgid()}"]

    def bind(path, target, writable=False):
        if "," in str(path):
            raise ValueError("Backup paths cannot contain commas.")
        command.extend(["--mount", f"type=bind,src={path},dst={target}" + ("" if writable else ",readonly")])

    bind(key, "/password")
    bind(repo, "/repo", True)
    action = [args.operation]
    if args.operation == "save":
        if run("ps", "--quiet", stdout=subprocess.PIPE).stdout.strip():
            raise ValueError("Stop the project with down before taking a consistent backup.")
        # The operator's seed is never a container input, even for offline backups.
        # Restores use the already-provisioned access files and gateway configuration.
        if (args.state / "secrets.json").exists():
            for name in ("install.json", "compose.json", "users", "gateway", "authentik.yaml"):
                source = args.state / name
                if source.is_symlink():
                    raise ValueError("Backup requires real state files and directories.")
                if source.exists():
                    bind(source, "/state/" + name)
        else:
            bind(args.state, "/state")
        paths = ["/state"]
        if len(config["users"]) == 1:
            bind(workspace, "/workspace")
            paths.append("/workspace")
        else:
            for user in config["users"]:
                bind(workspace / user, "/workspace/" + user)
                paths.append("/workspace/" + user)
        action = ["backup", "--host", config["project"], *paths]
    elif args.operation == "restore":
        if not args.target or not re.fullmatch(r"latest|[a-f0-9]{8,64}", args.snapshot):
            raise ValueError("Restore requires a new --target and a snapshot ID or latest.")
        target = args.target.resolve()
        if any(target.is_relative_to(p) for p in (workspace, args.state, repo)):
            raise ValueError("Restore outside the running installation and repository.")
        target.mkdir(parents=True)
        bind(target, "/restore", True)
        action = ["restore", args.snapshot, "--target", "/restore", "--verify"]
    subprocess.run([*command, RESTIC, "--no-cache", "--password-file", "/password",
                    "--repo", "/repo", *action], check=True)
