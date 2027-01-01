import json
import os
import secrets
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src import integrations


class Credentials(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(dir=os.getenv("CHAMBERHOST_TEST_DIR", "."))
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.state = self.root / "state"
        self.bundle = self.state / "secrets.json"

    def seed(self, contents):
        self.state.mkdir(mode=0o700)
        self.bundle.write_text(contents)
        self.bundle.chmod(0o600)

    def setup(self, *flags, success=True):
        command = [str(ROOT / "chamberhost"), "--state", "state", "setup", *flags]
        result = subprocess.run(command, cwd=self.root, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode == 0, success)
        return result.stdout + result.stderr

    def test_generated_values_are_distinct_and_not_rotated(self):
        output = self.setup("--users", "one,two")
        before = self.bundle.read_bytes()
        users = json.loads(before)["users"]
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.bundle.stat().st_mode & 0o777, 0o600)
        values = []
        for member in ("one", "two"):
            access = self.state / "users" / member / "access"
            self.assertEqual(set(users[member]), {"ui_password", "server_password"})
            for field, filename in (("ui_password", "ui-password"), ("server_password", "server-password")):
                value = users[member][field]
                values.append(value)
                self.assertTrue((access / filename).read_text().strip() == value)
                self.assertEqual((access / filename).stat().st_mode & 0o777, 0o600)
        self.assertEqual(len(set(values)), 4)
        output += self.setup("--users", "one,two", success=False)
        self.assertTrue(self.bundle.read_bytes() == before)
        self.assertFalse(any(value in output for value in values))

    def test_seed_routes_only_each_members_keys(self):
        seed = {user: {key: secrets.token_urlsafe(32) for key in
                       ("ui_password", "server_password", "gateway_key", "proxy_token")}
                for user in ("one", "two")}
        original = json.dumps({"users": seed})
        self.seed(original)
        output = self.setup("--users", "one,two", "--modules", "gateway,caveman", "--gateway-model", "test")
        self.assertTrue(self.bundle.read_text() == original)
        compose = (self.state / "compose.json").read_text()
        services = json.loads(compose)["services"]
        public = output + compose + (self.state / "install.json").read_text()
        gateway = json.loads((self.state / "gateway/config.yaml").read_text())
        self.assertTrue(gateway["api-keys"] == [seed[u]["gateway_key"] for u in ("one", "two")])
        for service in services.values():
            for mount in service.get("volumes", []):
                self.assertFalse(self.bundle.is_relative_to(Path(mount["source"])))
        for user, keys in seed.items():
            base = self.state / "users" / user
            access = base / "access"
            self.assertTrue((access / "ui-password").read_text().strip() == keys["ui_password"])
            self.assertTrue((access / "server-password").read_text().strip() == keys["server_password"])
            self.assertTrue((access / "gateway-key").read_text() == keys["proxy_token"])
            env = dict(line.split("=", 1) for line in (base / "proxy/proxy.env").read_text().splitlines())
            self.assertTrue(env == {"CAVEMAN_AUTH_TOKEN": keys["proxy_token"], "GATEWAY_KEY": keys["gateway_key"]})
            self.assertFalse(any(value in public for value in keys.values()))

    def test_partial_seed_keeps_original_and_fills_runtime_files(self):
        key = secrets.token_urlsafe(32)
        original = json.dumps({"users": {"owner": {"ui_password": None, "gateway_key": key}}})
        self.seed(original)
        self.setup("--modules", "gateway", "--gateway-model", "test")
        access = self.state / "users/owner/access"
        self.assertTrue(self.bundle.read_text() == original)
        self.assertTrue((access / "gateway-key").read_text() == key)
        self.assertGreaterEqual(len((access / "ui-password").read_text().strip()), 24)

    def test_bad_seeds_fail_before_provisioning_without_disclosing_input(self):
        marker = secrets.token_urlsafe(32)
        self.seed("")
        cases = [
            "{", "[]", '{"users":{},"users":{}}', '{"users":[]}',
            json.dumps({"users": {"other": {"ui_password": marker}}}),
            json.dumps({"users": {"owner": {marker: "unexpected"}}}),
            json.dumps({"users": {"owner": {"ui_password": marker, "server_password": marker}}}),
            json.dumps({"users": {"owner": {"ui_password": marker + "\ninvalid"}}}),
            json.dumps({"users": {"owner": {"gateway_key": marker}}}),
            '{"users":{"owner":{"ui_password":"short"}}}',
            '{"users":{"owner":{"ui_password":123}}}',
        ]
        for index, contents in enumerate(cases):
            with self.subTest(case=index):
                self.bundle.write_text(contents)
                output = self.setup(success=False)
                self.assertFalse(marker in output)
                self.assertTrue(self.bundle.read_text() == contents)
                self.assertEqual(list(self.state.iterdir()), [self.bundle])
                self.assertFalse((self.root / "workspace").exists())

    def test_rejects_unsafe_storage_and_links(self):
        self.seed('{"users":{}}')
        self.bundle.chmod(0o644)
        self.setup(success=False)
        self.bundle.chmod(0o600)
        self.state.chmod(0o755)
        self.setup(success=False)
        self.state.chmod(0o700)
        target = self.root / "external"
        self.bundle.rename(target)
        self.bundle.symlink_to(target)
        self.setup(success=False)
        self.assertEqual(target.read_text(), '{"users":{}}')
        self.assertFalse((self.root / "workspace").exists())

    def test_backup_mounts_projections_without_the_bundle(self):
        self.setup("--modules", "backup")
        password = self.root / "fixture-password"
        password.write_text(secrets.token_urlsafe(32))
        password.chmod(0o600)
        args = SimpleNamespace(operation="save", repository=self.root / "repo", state=self.state,
                               password_file=password)
        config = json.loads((self.state / "install.json").read_text())
        with patch.object(integrations.subprocess, "run") as docker:
            integrations.restic(Mock(return_value=SimpleNamespace(stdout=b"")), args, config)
        command = docker.call_args.args[0]
        sources = {Path(arg.split(",")[1].removeprefix("src="))
                   for arg in command if arg.startswith("type=bind,src=")}
        self.assertIn(self.state / "users", sources)
        self.assertFalse(any(self.bundle.is_relative_to(path) for path in sources))
