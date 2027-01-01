import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    import pexpect
except ImportError:
    pexpect = None

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src import integrations


class Setup(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(dir=os.getenv("CHAMBERHOST_TEST_DIR", "."))
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()

    def setup(self, name, *flags, env=None, success=True):
        cmd = [sys.executable, str(ROOT / "chamberhost"), "--state", name, "setup", *flags]
        p = subprocess.run(cmd, cwd=self.root, env=env, stdin=subprocess.DEVNULL, capture_output=True, check=False)
        self.assertEqual(p.returncode == 0, success, p.stderr.decode())
        return p

    def test_default_and_rerun(self):
        self.setup("state")
        state = self.root / "state"
        services = json.loads((state / "compose.json").read_text())["services"]
        self.assertEqual(list(services), ["web-owner"])
        app = services["web-owner"]
        self.assertEqual(Path(app["build"]["context"]), ROOT)
        workspace = next(v for v in app["volumes"] if v["target"] == "/workspace")
        self.assertEqual(Path(workspace["source"]), self.root / "workspace")
        port, = app["ports"]
        self.assertEqual((port["host_ip"], str(port["published"]), port["target"]), ("127.0.0.1", "3001", 3001))
        self.assertEqual({v["target"] for v in app["volumes"]}, {"/workspace", "/home/node", "/run/chamber"})
        self.assertNotIn("CHAMBER_SSH_TARGET", app["environment"])
        key = state / "users/owner/access/ui-password"
        self.assertEqual(key.stat().st_mode & 0o777, 0o600)
        initial = key.read_bytes()
        self.setup("state", success=False)
        self.assertTrue(key.read_bytes() == initial)

    def test_unavailable_gum_and_non_tty(self):
        p = self.setup("state", "--gum", env={"PATH": str(self.root)}, success=False)
        self.assertIn(b"not installed", p.stderr)
        self.setup("state", "--gum", success=False)
        self.assertFalse(list(self.root.iterdir()))

    def test_validation_precedes_writes(self):
        for flags in [
            ["--users", "a,a"], ["--users", "alice,../escape"], ["--workspace", "."],
            ["--users", "a,b", "--host-shell", "user@host"], ["--host-shell", "-F bad"],
            ["--modules", "unknown"], ["--modules", "memory", "--memory-url", "http://example.test/mcp"],
            ["--users", "a,b", "--port", "65535"],
        ]:
            self.setup("state", *flags, success=False)
        self.assertFalse(list(self.root.iterdir()))

    def test_addons_and_host_scope(self):
        self.setup("state", "--modules", "memory,voice,quota,authentik,tailscale,backup,caveman,gateway",
                   "--memory-url", "https://memory.example.org/mcp", "--gateway-model", "demo",
                   "--host-shell", "worker@host.docker.internal")
        state = self.root / "state"
        apps = json.loads((state / "compose.json").read_text())["services"]
        self.assertEqual(apps["phone-owner"]["network_mode"], "service:web-owner")
        self.assertEqual(apps["web-owner"]["environment"]["SHELL"], "/usr/local/bin/host-shell")
        for service in ("phone-owner", "gateway", "compress-owner"):
            self.assertNotIn("ports", apps[service])
        code = json.loads((state / "users/owner/home/.config/opencode/opencode.json").read_text())
        self.assertEqual(set(code["mcp"]["servers"]), {"caveman", "openviking"})
        self.assertIn("compress-owner", code["providers"]["gateway"]["settings"]["baseURL"])

    def test_quota_omits_account_identifiers_and_handles_weekly_only(self):
        account = {"providerId": "codex", "status": "fresh", "label": "private",
                   "reading": {"usage": {"windows": {"weekly": {"windowSeconds": 604800, "usedPercent": 23}}}}}
        out = io.StringIO()
        with patch.object(integrations, "web", return_value={"accounts": [account]}), contextlib.redirect_stdout(out):
            integrations.quota(None, "owner")
        self.assertIn("168h: 23% used", out.getvalue())
        self.assertNotIn("private", out.getvalue())

    @unittest.skipUnless(pexpect and shutil.which("gum"), "real Gum test needs Gum and pexpect")
    def test_wizard_matches_plain_and_cancels_cleanly(self):
        def wizard(name):
            process = pexpect.spawn(str(ROOT / "chamberhost"), ["--state", name, "setup", "--gum"],
                                    cwd=str(self.root), env={**os.environ, "TERM": "xterm-256color", "NO_COLOR": "1"},
                                    timeout=10, encoding="utf8")
            self.addCleanup(process.close, force=True)
            process.expect("Workspace")
            return process

        stopped = wizard("cancel")
        stopped.sendcontrol("c")
        stopped.expect(pexpect.EOF)
        self.assertFalse(list(self.root.iterdir()))
        child = wizard("wizard")
        child.send("\r")
        for pattern, reply in [("One user", ",guest\r"), ("First localhost", "\r"),
                               ("Optional modules", "\x1b[B\r"), ("Space selects", " \x1b[B\x1b[B \r"),
                               ("Shell access", "\r"), ("Write configuration", "\r")]:
            child.expect(pattern)
            child.send(reply)
        child.expect(pexpect.EOF)
        child.close()
        self.assertEqual(child.exitstatus, 0)
        self.setup("plain", "--users", "owner,guest", "--modules", "voice,authentik")

        def normalized(name):
            state = self.root / name
            config = json.loads((state / "install.json").read_text())
            project = config.pop("project")
            model = (state / "compose.json").read_text().replace(str(state), "$state").replace(project, "$project")
            return config, json.loads(model)

        self.assertEqual(normalized("wizard"), normalized("plain"))


if __name__ == "__main__":
    unittest.main()
