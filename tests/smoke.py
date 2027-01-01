"""Run against disposable Compose projects, without sending any model requests."""
import http.cookiejar
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def ports():
    for _ in range(40):
        with socket.socket() as first, socket.socket() as second:
            first.bind(("127.0.0.1", 0))
            port = first.getsockname()[1]
            try:
                second.bind(("127.0.0.1", port + 1))
            except (OSError, OverflowError):
                continue
            return port
    raise RuntimeError("No pair of free loopback ports")


def browser(port, password):
    origin = f"http://127.0.0.1:{port}"
    jar = http.cookiejar.CookieJar()
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(jar))

    def request(path, data=None):
        req = urllib.request.Request(origin + path, headers={"Origin": origin, "Content-Type": "application/json"},
                                     data=json.dumps(data).encode() if data else None)
        with client.open(req, timeout=20) as response:
            return json.load(response)

    try:
        request("/api/info")
    except urllib.error.HTTPError as error:
        assert error.code == 401
    else:
        raise RuntimeError("Web API accepted an anonymous request")
    request("/auth/session", {"password": password.read_text().strip()})
    return request


def exercise(household):
    root = Path(tempfile.mkdtemp(prefix="chamberhost-test-", dir=os.getenv("CHAMBERHOST_TEST_DIR", "."))).resolve()
    state = root / ".chamberhost"
    port = ports()
    image = None

    def run(*args, **options):
        return subprocess.run([str(ROOT / "chamberhost"), *args], cwd=root, check=True, **options)

    def compose(*args):
        return subprocess.check_output(["docker", "compose", "--env-file", "/dev/null",
                                        "-f", str(state / "compose.json"), *args], cwd=root, text=True)

    def cli(*args):
        return json.loads(compose("exec", "-T", "web-owner", "chamber-attach", "api", *args))

    try:
        extras = ["--users", "owner,guest", "--modules", "voice,caveman,gateway,authentik,quota,backup",
                  "--gateway-model", "smoke"] if household else []
        if household:
            state.mkdir(mode=0o700)
            seed = {"users": {"owner": {"ui_password": secrets.token_urlsafe(32),
                                       "server_password": secrets.token_urlsafe(32)}}}
            bundle = state / "secrets.json"
            bundle.write_text(json.dumps(seed))
            bundle.chmod(0o600)
        run("setup", "--port", str(port), *extras)
        model = json.loads((state / "compose.json").read_text())
        image = model["services"]["web-owner"]["image"]
        run("up")
        access = state / "users/owner/access"
        web = browser(port, access / "ui-password")
        assert web("/health")["isOpenCodeReady"]
        assert web("/api/info")["version"] == cli("get", "/api/info")["version"] == "2.6.1"
        assert web("/health")["openchamberVersion"] == "2.10.2"
        data = {"title": "Browser session", "location": {"directory": "/workspace"}}
        session = web("/api/session", data)["data"]["id"]
        assert cli("get", "/api/session/" + session)["data"]["title"] == data["title"]
        data["title"] = "CLI session"
        other = cli("post", "/api/session", "--data", json.dumps(data))["data"]["id"]
        assert web("/api/session/" + other)["data"]["location"] == data["location"]
        marker = secrets.token_hex()
        compose("exec", "-T", "web-owner", "sh", "-c", 'echo "$1" > /workspace/proof', "sh", marker)
        if household:
            assert (access / "ui-password").read_text().strip() == seed["users"]["owner"]["ui_password"]
            assert (access / "server-password").read_text().strip() == seed["users"]["owner"]["server_password"]
            guest = state / "users/guest/access"
            for key in ("ui-password", "server-password", "gateway-key"):
                assert (access / key).read_bytes() != (guest / key).read_bytes()
            assert not browser(port + 1, guest / "ui-password")("/api/session")["data"]
            compose("exec", "-T", "web-guest", "test", "!", "-e", "/workspace/proof")
            assert model["services"]["web-guest"]["networks"] != model["services"]["web-owner"]["networks"]
            voice = web("/api/dictation/status")
            assert voice["provider"] == "local" and voice["models"] and voice["ttsModels"]
            mcp = web("/api/mcp?location%5Bdirectory%5D=%2Fworkspace")["data"]
            assert any(m["name"] == "caveman" and m["status"]["status"] == "connected" for m in mcp)
            probe = """
                const key = require('fs').readFileSync('/run/chamber/gateway-key', 'utf8');
                const url = 'http://compress-owner:8787/compat/gateway/v1/models';
                Promise.all([fetch(url, {headers: {Authorization: 'Bearer ' + key}}), fetch(url)])
                    .then(([ok, denied]) => process.exit(ok.status === 200 && denied.status === 401 ? 0 : 1));
            """
            compose("exec", "-T", "web-owner", "node", "-e", probe)
            run("quota", "owner")
            run("authentik", "--origin", "https://chamber.example.org")
            assert (state / "authentik.yaml").stat().st_mode & 0o777 == 0o600
        run("down")
        if household:
            password = root / "restic-password"
            password.write_text(secrets.token_urlsafe(32))
            password.chmod(0o600)
            for action in ("init", "save", "check", "restore"):
                flags = ["--target", "restored"] if action == "restore" else []
                run("backup", action, "--repository", "repo", "--password-file", str(password), *flags)
            assert (root / "restored/workspace/owner/proof").read_text().strip() == marker
            assert (root / "restored/state/users/owner/access/ui-password").read_bytes() == (access / "ui-password").read_bytes()
            assert not (root / "restored/state/secrets.json").exists()
        compose("up", "--detach", "--wait", "--wait-timeout", "180", "--no-build")
        assert browser(port, access / "ui-password")("/api/session/" + session)["data"]["id"] == session
        assert compose("exec", "-T", "web-owner", "cat", "/workspace/proof").strip() == marker
        print("PASS:", "household + optional integrations" if household else "base + persistence")
    finally:
        if image:
            run("down")
            if subprocess.run(["docker", "image", "inspect", image], capture_output=True, check=False).returncode == 0:
                subprocess.run(["docker", "image", "rm", image], check=True)
        shutil.rmtree(root)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled.")
    exercise(False)
    if "--household" in sys.argv:
        exercise(True)
