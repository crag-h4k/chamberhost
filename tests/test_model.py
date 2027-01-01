import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src import provision


class ComposeModel(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(dir=os.getenv("CHAMBERHOST_TEST_DIR", "."))
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.state = self.root / "private state"
        self.config = {
            "users": ["one", "two"], "workspace": str(self.root / "work tree"),
            "modules": ["tailscale", "gateway", "caveman"], "gateway_model": "test",
            "port": 4001, "host_shell": None, "ca": None,
        }
        self.template = (ROOT / "compose.yaml").read_text()
        (self.root / "envs").mkdir()
        for name in ("web", "gateway", "caveman", "tailscale"):
            relative = Path("envs") / (name + ".yaml")
            shutil.copyfile(ROOT / relative, self.root / relative)

    def install(self, yaml):
        (self.root / "compose.yaml").write_text(yaml)
        with patch.object(provision, "ROOT", self.root):
            provision.create(self.state, self.config)
        return json.loads((self.state / "compose.json").read_text())

    def test_fresh_raw_compose_with_and_without_profiles(self):
        (self.root / "compose.yaml").write_text(self.template)
        for profiles, count in [([], 1), (["--profile", "*"], 4)]:
            output = subprocess.check_output(["docker", "compose", "--env-file", "/dev/null", *profiles,
                                              "config", "--format", "json"], cwd=self.root,
                                             env=dict(os.environ, CHAMBER_OPENCODE_PORT="", CHAMBER_CAVEMAN_MODE=""))
            apps = json.loads(output)["services"]
            self.assertEqual(len(apps), count)
            self.assertEqual(apps["web-owner"]["environment"]["OPENCODE_PORT"], "4096")
            if profiles:
                self.assertEqual(apps["gateway"]["environment"]["HOME"], "/auth")
                self.assertEqual(apps["compress-owner"]["environment"]["CAVEMAN_MODE"], "compress")
                self.assertEqual(apps["phone-owner"]["environment"]["TS_USERSPACE"], "true")
                self.assertEqual(apps["phone-owner"]["environment"]["TS_AUTHKEY"], "file:/run/tailnet/key")
        self.assertFalse(self.state.exists())

    def test_fragment_edits_and_interpolation_survive_setup(self):
        for name in ("web", "gateway", "caveman", "tailscale"):
            fragment = self.root / "envs" / (name + ".yaml")
            with fragment.open("a") as stream:
                stream.write(f"      TEST_FRAGMENT: {name}\n")
        with patch.dict(os.environ, CHAMBER_OPENCODE_PORT="4188", CHAMBER_CAVEMAN_MODE="record"):
            model = self.install(self.template)
        for name, app in model["services"].items():
            role = name.split("-", 1)[0]
            expected = {"phone": "tailscale", "compress": "caveman"}.get(role, role)
            self.assertEqual(app["environment"]["TEST_FRAGMENT"], expected)
            self.assertNotIn("extends", app)
            if role == "web":
                self.assertEqual(app["environment"]["OPENCODE_PORT"], "4188")
            if role == "compress":
                self.assertEqual(app["environment"]["CAVEMAN_MODE"], "record")
                self.assertNotIn("CAVEMAN_AUTH_TOKEN", app["environment"])
                self.assertNotIn("GATEWAY_KEY", app["environment"])
                self.assertEqual(Path(app["env_file"][-1]["path"]),
                                 self.state / "users" / name.split("-", 1)[1] / "proxy/proxy.env")

    def test_custom_yaml_is_used_and_household_expansion_keeps_references(self):
        edited = self.template.replace("restart: unless-stopped", 'restart: "no"')
        edited = edited.replace("    pull_policy:", "    labels: {test.source: custom}\n    pull_policy:")
        model = self.install(edited)
        services = model["services"]
        self.assertTrue(all(app["restart"] == "no" for app in services.values()))
        self.assertEqual(set(services["gateway"]["networks"]), {"net-one", "net-two"})
        self.assertEqual(set(model["networks"]), {"net-one", "net-two"})
        for user in ("one", "two"):
            web = services["web-" + user]
            self.assertEqual(web["labels"]["test.source"], "custom")
            self.assertEqual(set(web["networks"]), {"net-" + user})
            self.assertEqual(services["phone-" + user]["network_mode"], "service:web-" + user)
            for service, filename in [("web-" + user, "web"), ("gateway", "gateway"),
                                      ("compress-" + user, "caveman"), ("phone-" + user, "tailscale")]:
                entry = services[service]["env_file"][0]
                self.assertEqual(Path(entry["path"]), self.root / "envs" / (filename + ".env"))
                self.assertFalse(entry["required"])
                self.assertNotIn("profiles", services[service])
        self.assertNotIn("build", services["web-two"])
        self.assertEqual(services["web-one"]["image"], services["web-two"]["image"])

    def test_exposing_web_or_bundle_fails_before_state_creation(self):
        for changed in [self.template.replace("127.0.0.1:", "0.0.0.0:"),
                        self.template.replace("/users/${CHAMBER_USER:-owner}/access", "")]:
            with self.assertRaises(ValueError):
                self.install(changed)
            self.assertFalse(self.state.exists())

    def test_legacy_install_uses_saved_model_without_requiring_template_or_seed(self):
        self.state.mkdir()
        (self.state / "install.json").write_text(json.dumps({"project": "legacy-test", "users": ["owner"]}))
        model = {"services": {"web-owner": {"image": "unused:local"}}}
        (self.state / "compose.json").write_text(json.dumps(model))
        subprocess.run([str(ROOT / "chamberhost"), "--state", str(self.state), "check"],
                       cwd=self.root, check=True)
        self.assertEqual(json.loads((self.state / "compose.json").read_text()), model)
        self.assertFalse((self.state / "secrets.json").exists())
