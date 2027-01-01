"""Exercise the complete SSH command string via a local fixture, never an SSH daemon."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class HostShell(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=os.getenv("CHAMBERHOST_TEST_DIR", "."))
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.workspace = self.root / "Client's projects"
        self.nested = self.workspace / "deep tree" / "quotes ' and $(echo unexpected)"
        self.nested.mkdir(parents=True)
        self.home = self.root / "login"
        self.home.mkdir()
        (self.home / ".bash_profile").write_text('cd "$HOME"\n')
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        for tool in ("realpath", "stat", "env", "mv", "mkdir"):
            (bin_dir / tool).symlink_to("/usr/bin/" + tool)
        ssh = bin_dir / "ssh"
        ssh.write_text("""#!/bin/sh
set -eu
[ "$1" = "$EXPECTED_TTY" ]
case " $* " in
  *' -o StrictHostKeyChecking=yes -o UserKnownHostsFile=/run/ssh/known_hosts '*) ;;
  *) exit 91 ;;
esac
while [ "$#" -gt 2 ]; do shift; done
[ "$1" = worker@fixture.invalid ]
original=$(pwd -P)
cd "$HOME"
case "$CHANGE" in
  missing) mv "$original" "$HOME/moved" ;;
  replaced) mv "$original" "$HOME/moved"; mkdir "$original" ;;
esac
exec /bin/sh -c "$2"
""")
        ssh.chmod(0o700)
        self.env = {"PATH": str(bin_dir), "HOME": str(self.home), "TERM": "dumb",
                    "CHAMBER_SSH_TARGET": "worker@fixture.invalid", "CHAMBER_WORKSPACE": str(self.workspace)}

    def invoke(self, cwd, *args, login=False, change=""):
        script = 'printf "%s" "$PWD" > "shell proof"\nexit\n' if login else ""
        return subprocess.run([str(ROOT / "runtime/host-shell"), *args], cwd=cwd, check=False,
                              env={**self.env, "EXPECTED_TTY": "-tt" if login else "-T", "CHANGE": change},
                              input=script, capture_output=True, text=True, timeout=10)

    def test_login_and_command_follow_physical_workspace(self):
        for cwd in (self.workspace, self.nested):
            for args in ([], ["-l"], ["--login"], ["-c", """printf '%s' "$PWD" > "shell proof" """],
                         ["-lc", """printf '%s' "$PWD" > "shell proof" """]):
                with self.subTest(cwd=cwd, args=args):
                    p = self.invoke(cwd, *args, login=len(args) < 2)
                    self.assertEqual(p.returncode, 0, p.stderr)
                    proof = cwd / "shell proof"
                    self.assertEqual(proof.read_text(), str(cwd))
                    proof.unlink()
                    self.assertFalse((self.home / "shell proof").exists())

    def test_outside_workspace_including_symlink(self):
        link = self.workspace / "outside"
        link.symlink_to(self.home)
        for path in (self.home, link):
            p = self.invoke(path, "-c", "echo wrong > unintended")
            self.assertEqual(p.returncode, 125, p.stderr)
        self.assertFalse((self.home / "unintended").exists())

    def test_missing_host_directory_never_runs_command_in_home(self):
        p = self.invoke(self.nested, "-c", "echo wrong > unintended", change="missing")
        self.assertEqual(p.returncode, 125, p.stderr)
        self.assertFalse((self.home / "unintended").exists())

    def test_replaced_directory_refuses_interactive_shell(self):
        p = self.invoke(self.nested, "-l", login=True, change="replaced")
        self.assertEqual(p.returncode, 125, p.stderr)
        self.assertFalse(list(self.root.rglob("shell proof")))

    def test_matching_mount_and_clients(self):
        subprocess.run([str(ROOT / "chamberhost"), "setup", "--host-shell", "worker@fixture.invalid",
                        "--workspace", str(self.workspace)], cwd=self.root, capture_output=True, check=True)
        state = self.root / ".chamberhost"
        app = json.loads((state / "compose.json").read_text())["services"]["web-owner"]
        workdir = str(self.workspace)
        self.assertEqual(app["working_dir"], workdir)
        self.assertEqual(app["environment"]["CHAMBER_WORKSPACE"], workdir)
        self.assertEqual([v["source"] for v in app["volumes"] if v["target"] == workdir], [workdir])
        self.assertFalse(any(v["source"] == "/" or v["target"] == "/workspace" for v in app["volumes"]))
        settings = state / "users/owner/home/.config/openchamber/settings.json"
        self.assertEqual(json.loads(settings.read_text()), {"homeDirectory": workdir, "lastDirectory": workdir})
