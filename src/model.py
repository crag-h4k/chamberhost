"""Use Compose's own YAML parser and interpolator, then expand the owner topology."""
import json
import os
import subprocess
from pathlib import Path


def compose_config(root, project, *, template=None, env=None):
    source = str(root / "compose.yaml") if template is None else "-"
    command = [
        "docker", "compose", "--env-file", "/dev/null", "--profile", "*",
        "--project-directory", str(root), "-p", project, "-f", source,
        "config", "--no-env-resolution", "--format", "json",
    ]
    if template is None:
        command.extend(["--no-interpolate", "--no-path-resolution"])
    result = subprocess.run(command, input=template, env=env, capture_output=True, text=True, check=False)
    if result.returncode:
        raise ValueError("Cannot render compose.yaml. Check docker compose --profile '*' config -q "
                         "and support for config --no-env-resolution.")
    return json.loads(result.stdout)


def member_model(root, state, config, index, template):
    user = config["users"][index]
    workspace = Path(config["workspace"])
    if len(config["users"]) > 1:
        workspace /= user
    port = str(config["port"] + index)
    env = dict(os.environ, CHAMBER_UID=str(os.getuid()), CHAMBER_GID=str(os.getgid()),
               CHAMBER_STATE=str(state), CHAMBER_USER=user, CHAMBER_PORT=port,
               CHAMBER_WORKSPACE=str(workspace), COMPOSE_PROJECT_NAME=config["project"],
               CHAMBER_WORKDIR=str(workspace) if config["host_shell"] else "/workspace")
    model = compose_config(root, config["project"], template=template, env=env)
    services = model["services"]
    for name, entries in model.pop("x-chamberhost-env-files").items():
        for entry in entries:
            entry["path"] = str(root / entry["path"])
        services[name]["env_file"] = entries
    if set(services) != {"web-owner", "phone-owner", "compress-owner", "gateway"}:
        raise ValueError("Preserve the four service names in compose.yaml.")
    web = services["web-owner"]
    ports = web.get("ports", [])
    if (len(ports) != 1 or ports[0].get("host_ip") != "127.0.0.1"
            or str(ports[0].get("published")) != port or ports[0].get("target") != 3001):
        raise ValueError("Keep the web service on the selected loopback port.")
    for name, service in services.items():
        if name != "web-owner" and service.get("ports"):
            raise ValueError("Only the web service can publish a port.")
        for volume in service.get("volumes", []):
            if volume["type"] == "bind" and (state / "secrets.json").is_relative_to(Path(volume["source"]).resolve()):
                raise ValueError("A bind mount would expose the installation's credential bundle.")
    return model


def render(root, state, config):
    # Compose 2.38 resolves and drops env_file despite --no-env-resolution.
    # Parse unexpanded YAML first. An extension keeps paths interpolatable
    # without letting Compose load file contents into the saved service model.
    raw = compose_config(root, config["project"])
    raw["x-chamberhost-env-files"] = {
        name: service.pop("env_file") for name, service in raw["services"].items() if "env_file" in service
    }
    template = json.dumps(raw)
    users = config["users"]
    modules = config["modules"]
    services = {}
    networks = {}
    for index, user in enumerate(users):
        model = member_model(root, state, config, index, template)
        source = model["services"]
        network = model["networks"]["net-owner"]
        network.pop("name", None)  # Compose supplies a project-scoped name at startup.
        networks["net-" + user] = network
        selected = ["web-owner"]
        if "tailscale" in modules:
            selected.append("phone-owner")
        if "gateway" in modules:
            if not index:
                selected.append("gateway")
            if "caveman" in modules:
                selected.append("compress-owner")
        for name in selected:
            service = source[name]
            service.pop("profiles", None)
            if name == "phone-owner":
                service["network_mode"] = "service:web-" + user
                dependencies = service.get("depends_on", {})
                if "web-owner" in dependencies:
                    dependencies["web-" + user] = dependencies.pop("web-owner")
            else:
                options = service["networks"]["net-owner"]
                members = users if name == "gateway" else [user]
                service["networks"] = {"net-" + member: options for member in members}
            if index and name == "web-owner":
                service.pop("build", None)  # All members run the same project image.
            key = name.removesuffix("-owner") + "-" + user if name != "gateway" else name
            services[key] = service
    return {"name": config["project"], "services": services, "networks": networks}
