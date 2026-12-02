from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

import commands  # noqa: E402


class CommandLayoutTests(unittest.TestCase):
    def test_every_command_has_a_module(self) -> None:
        for command in commands.COMMANDS:
            with self.subTest(command=command.name):
                self.assertTrue((SCRIPTS / "commands" / f"{command.module}.py").is_file())
        self.assertEqual(len(commands.BY_NAME), len(commands.COMMANDS), "command names must be unique")

    def test_every_old_path_is_an_executable_shim_for_a_command(self) -> None:
        for legacy, command in commands.LEGACY_SCRIPTS.items():
            with self.subTest(legacy=legacy):
                shim = SCRIPTS / legacy
                self.assertIn(command, commands.BY_NAME)
                self.assertTrue(os.access(shim, os.X_OK), f"scripts/{legacy} must stay executable")
                text = shim.read_text(encoding="utf-8")
                self.assertIn('if __name__ == "__main__":\n    forward(Path(__file__).name)', text)
                self.assertLess(len(text.splitlines()), 20, "a shim only forwards")

    def test_command_modules_declare_no_dependencies_of_their_own(self) -> None:
        # One environment: dependencies belong in maintenance.py's inline
        # metadata and its single lock file.
        for module in (SCRIPTS / "commands").glob("*.py"):
            with self.subTest(module=module.name):
                self.assertNotIn("# /// script", module.read_text(encoding="utf-8"))
        locks = sorted(path.name for path in SCRIPTS.glob("*.lock"))
        self.assertEqual(locks, ["maintenance.py.lock"])

    def test_dispatcher_runs_a_tool_with_its_own_arguments(self) -> None:
        import maintenance

        seen: dict[str, object] = {}
        tool = ModuleType("commands.fake")
        tool.__file__ = str(SCRIPTS / "commands" / "fake.py")

        def fake_main() -> int:
            seen["argv"] = list(sys.argv)
            return 3

        tool.main = fake_main  # type: ignore[attr-defined]
        fake = commands.Command("fake", "fake", "test")
        with (
            patch.dict(maintenance.BY_NAME, {"fake": fake}),
            patch.object(maintenance.importlib, "import_module", return_value=tool),
            patch.object(sys, "argv", ["scripts/maintenance.py", "fake", "--flag", "value"]),
            patch.dict(os.environ, {"MAINTENANCE_FILE_LOGGING": "false"}),
            self.assertRaises(SystemExit) as raised,
        ):
            maintenance.entry()
        self.assertEqual(raised.exception.code, 3)
        self.assertEqual(seen["argv"], ["scripts/maintenance.py fake", "--flag", "value"])


class MigrateLayoutTests(unittest.TestCase):
    def setUp(self) -> None:
        import maintenance
        import maintenance_common

        self.maintenance = maintenance
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.enterContext(patch.object(maintenance, "ROOT", self.root))
        self.enterContext(patch.object(maintenance_common, "VAR_DIR", self.root / "var"))
        self.enterContext(patch.object(maintenance, "require_docker"))
        self.enterContext(patch.object(maintenance, "INSTALLED_SCAN_UNIT", self.root / "absent.service"))
        self.enterContext(patch.dict(os.environ, {"MAINTENANCE_FILE_LOGGING": "false"}))

    def tearDown(self) -> None:
        self.directory.cleanup()

    def write(self, relative: str, text: str = "x") -> None:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_moves_old_folders_into_var(self) -> None:
        self.write("security-state/state.json", "{}")
        self.write("security-state/.gitkeep", "")
        self.write("backups/litellm-stack-1/metadata.txt")
        self.write("upgrade-state/.gitkeep", "")
        with patch.object(self.maintenance, "service_is_running", return_value=False):
            self.maintenance.migrate_layout([])
        self.assertEqual((self.root / "var/security-state/state.json").read_text(), "{}")
        self.assertTrue((self.root / "var/backups/litellm-stack-1/metadata.txt").is_file())
        self.assertFalse((self.root / "security-state").exists())
        self.assertFalse((self.root / "backups").exists())
        self.assertTrue((self.root / "upgrade-state").exists(), "an empty old folder is not migration work")

    def test_refuses_conflicts_and_running_mounts(self) -> None:
        import maintenance_common

        self.write("logs/backup.log")
        self.write("var/logs/backup.log")
        with patch.object(self.maintenance, "service_is_running", return_value=False):
            with self.assertRaisesRegex(maintenance_common.ScriptError, "var/logs/backup.log"):
                self.maintenance.migrate_layout([])
        with patch.object(self.maintenance, "service_is_running", side_effect=lambda name: name == "node-exporter"):
            with self.assertRaisesRegex(maintenance_common.ScriptError, "docker compose stop node-exporter"):
                self.maintenance.migrate_layout([])
        self.assertTrue((self.root / "logs/backup.log").is_file(), "nothing moves after a refusal")


if __name__ == "__main__":
    unittest.main()
