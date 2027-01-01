"""Use Compose's own YAML parser and interpolator, then expand the owner topology."""
import json
import os
import subprocess
from pathlib import Path


def member_model(root, state, config, index):
    user = config["users"][index]
    workspace = Path(config["workspace"])
    if len(config["users"]) > 1:
        workspace /= user
    port = str(config["port"] + index)
    env = dict(os.environ, CHAMBER_UID=str(os.getuid()), CHAMBER_GID=str(os.getgid()),
               CHAMBER_STATE=str(state), CHAMBER_USER=user, CHAMBER_PORT=port,
               CHAMBER_WORKSPACE=str(workspace), COMPOSE_PROJECT_NAME=config["project"],
               CHAMBER_WORKDIR=str(workspace) if config["host_shell"] else "/workspace")
    # Keep env_file references: interpolating the proxy keys into compose.json would
    # copy private data into a file intended for inspecting the service topology.
    result = subprocess.run([
        "docker", "compose", "--env-file", "/dev/null", "--profile", "*",
        "-p", config["project"], "-f", str(root / "compose.yaml"),
        "config", "--no-env-resolution", "--format", "json",
    ], env=env, capture_output=True, text=True, check=False)
    if result.returncode:
        raise ValueError("Cannot render compose.yaml. Check docker compose --profile '*' config -q "
                         "and support for config --no-env-resolution.")
    model = json.loads(result.stdout)
    services = model["services"]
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
    users = config["users"]
    modules = config["modules"]
    services = {}
    networks = {}
    for index, user in enumerate(users):
        model = member_model(root, state, config, index)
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
