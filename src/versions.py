"""Check release pins and every running member without installing or restarting anything."""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
VERSION = r"[0-9]+\.[0-9]+\.[0-9]+"


def pins():
    source = (ROOT / "Dockerfile").read_text()
    versions = []
    for arg in ("OPENCODE", "OPENCHAMBER"):
        match = re.search(rf"^ARG {arg}=({VERSION})$", source, re.MULTILINE)
        if not match:
            raise ValueError(f"Missing stable Dockerfile pin: {arg}")
        versions.append(match[1])
    return tuple(versions)


def latest(package):
    with urlopen(f"https://registry.npmjs.org/{package}/latest", timeout=15) as response:
        value = json.load(response)["version"]
    if not re.fullmatch(VERSION, value):
        raise ValueError(f"Expected a stable version for {package}")
    return value


def output(*args, source=None):
    return subprocess.run(args, input=source, capture_output=True, text=True, timeout=35, check=True).stdout.strip()


def matches(report, target):
    oc, web = target
    return (report["ready"] is True and all(report[key] == oc for key in ("cli", "package", "api"))
            and report["web"] == report["health"] == web)


def check_service(project, name, image, target):
    ids = output("docker", "ps", "-q", "--filter", f"label=com.docker.compose.project={project}",
                 "--filter", f"label=com.docker.compose.service={name}",
                 "--filter", "label=com.docker.compose.oneoff=False").split()
    if len(ids) != 1:
        print(f"{name}: expected one running service, found {len(ids)}")
        return False
    running, tag = output("docker", "inspect", "--format", "{{.Image}} {{.Config.Image}}", ids[0]).split()
    expected = output("docker", "image", "inspect", "--format", "{{.Id}}", image)
    same_image = tag == image and running == expected
    probe = (ROOT / "scripts/check-runtime.mjs").read_text()
    report = json.loads(output("docker", "exec", "-i", ids[0], "node", "--input-type=module", source=probe))
    print(f"{name}: CLI {report['cli']}, package {report['package']}, API {report['api']}; "
          f"web {report['web']}, health {report['health']}, ready={report['ready']}, image matches={same_image}")
    return same_image and matches(report, target)


def main():
    parser = argparse.ArgumentParser(prog="check-opencode-version.sh", description=__doc__)
    parser.add_argument("--state", type=Path, default=Path(".chamberhost"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--offline", action="store_true", help="compare running versions to pins without querying npm")
    mode.add_argument("--registry-only", action="store_true", help="compare pins to npm without a running installation")
    parser.add_argument("--host-cli", type=Path, help="also check an optional host OpenCode executable")
    args = parser.parse_args()
    target = pins()
    print(f"Dockerfile: OpenCode {target[0]}, OpenChamber {target[1]}")
    current = True
    if not args.offline:
        published = latest("@opencode/cli"), latest("@openchamber/web")
        print(f"npm latest: OpenCode {published[0]}, OpenChamber {published[1]}")
        current = target == published
    if args.host_cli:
        host = output(str(args.host_cli.resolve(strict=True)), "--version").removeprefix("opencode v")
        if not re.fullmatch(VERSION, host):
            raise ValueError("Invalid host CLI version")
        print("Host CLI:", host)
        current &= host == target[0]
    if not args.registry_only:
        config = json.loads((args.state / "install.json").read_text())
        services = json.loads((args.state / "compose.json").read_text())["services"]
        if not config["users"]:
            raise ValueError("Empty member list")
        failed = False
        for user in config["users"]:
            name = "web-" + user
            try:
                current &= check_service(config["project"], name, services[name]["image"], target)
            except (OSError, subprocess.SubprocessError, ValueError, KeyError):
                print(f"{name}: runtime check unavailable", file=sys.stderr)
                failed = True
        if failed:
            return 2
    print("Versions match." if current else "Version or runtime drift detected.")
    return int(not current)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, subprocess.SubprocessError, KeyError, ValueError, TypeError):
        print("Check unavailable. Verify the state path, Docker access and npm connectivity.", file=sys.stderr)
        sys.exit(2)
