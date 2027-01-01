import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src import versions


class VersionCheck(unittest.TestCase):
    def test_runtime_requires_current_image_and_consistent_server(self):
        target = versions.pins()
        oc, web = target
        report = {"cli": oc, "package": oc, "api": oc, "web": web, "health": web, "ready": True}
        for image, change, expected in [
            ("correct", {}, True),
            ("stale", {}, False),
            ("correct", {"api": "0.0.0"}, False),
            ("correct", {"web": "0.0.0"}, False),
            ("correct", {"ready": False}, False),
        ]:
            responses = ["container", f"{image} app:local", "correct", json.dumps(report | change)]
            with self.subTest(image=image, change=change), patch.object(versions, "output", side_effect=responses), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(versions.check_service("fixture", "web-owner", "app:local", target), expected)

    def test_registry_only_never_inspects_an_installation(self):
        with patch.object(sys, "argv", ["check-opencode-version.sh", "--registry-only"]), \
                patch.object(versions, "latest", side_effect=["0.0.0", "0.0.0"]), \
                patch.object(versions, "output") as command, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(versions.main(), 1)
            command.assert_not_called()
