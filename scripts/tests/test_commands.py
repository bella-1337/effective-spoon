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
            if command.module is None:
                continue  # built into maintenance.py; CommandTableTests checks its handler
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


class CommandTableTests(unittest.TestCase):
    def setUp(self) -> None:
        import maintenance

        self.maintenance = maintenance
        self.enterContext(patch.dict(os.environ, {"MAINTENANCE_FILE_LOGGING": "false"}))

    def test_every_built_in_command_has_a_handler_and_help(self) -> None:
        built_in = {command.name for command in commands.COMMANDS if command.module is None}
        self.assertEqual(built_in, set(self.maintenance.BUILTINS))
        for name in built_in:
            with self.subTest(command=name):
                self.assertTrue(commands.BY_NAME[name].description, "a built-in command needs its own help text")

    def test_names_are_unique_and_groups_are_declared(self) -> None:
        names = [command.name for command in commands.COMMANDS]
        aliases = [alias for command in commands.COMMANDS for alias in command.aliases]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(len(aliases), len(set(aliases)))
        top_level = {name for name in names if " " not in name}
        self.assertFalse(set(aliases) & (top_level | commands.GROUP_NAMES), "an alias must not shadow a name")
        self.assertFalse(top_level & commands.GROUP_NAMES)
        for command in commands.COMMANDS:
            with self.subTest(command=command.name):
                self.assertLessEqual(len(command.name.split()), 2)
                if command.group is not None:
                    self.assertIn(command.group, commands.GROUP_NAMES)
        for group in commands.GROUPS:
            with self.subTest(group=group.name):
                self.assertTrue(any(command.group == group.name for command in commands.COMMANDS))

    def test_every_name_before_the_grouping_still_resolves(self) -> None:
        # Installed systemd timers, CI jobs, and released runbooks call these.
        old_names = {
            "game-day-preflight": "check game-day",
            "security-scan": "security scan",
            "sbom": "security sbom",
            "security-schedule": "security schedule",
            "security-scheduler": "security run-scheduler",
            "backup": "db backup",
            "restore": "db restore",
            "upgrade-check": "upgrade check",
            "upgrade-prepare": "upgrade prepare",
            "pre-upgrade": "upgrade preflight",
            "upgrade-verify": "upgrade verify",
            "post-upgrade": "upgrade verify",
            "rollback": "upgrade rollback",
            "xberg-allowlist": "xberg policy",
            "xberg-denylist": "xberg denylist",
            "gateway-modules": "check gateway-modules",
            "verify-pgvector": "check pgvector",
            "verify-semantic-cache": "check semantic-cache",
            "fetch-dashboards": "generate dashboards",
            "gpu-host-ca-bundle": "generate gpu-ca-bundle",
            "stack-env": "env",
        }
        for old, new in old_names.items():
            with self.subTest(old=old):
                command, group, rest = self.maintenance.resolve([old, "--flag"])
                self.assertEqual((command.name if command else None, group, rest), (new, None, ["--flag"]))

    def test_resolution_of_groups_actions_and_unknown_names(self) -> None:
        resolve = self.maintenance.resolve
        self.assertEqual(resolve(["upgrade", "check", "--pull"])[0], commands.BY_NAME["upgrade check"])
        self.assertEqual(resolve(["upgrade", "check", "--pull"])[2], ["--pull"])
        self.assertEqual(resolve(["upgrade"]), (None, "upgrade", []))
        self.assertEqual(resolve(["upgrade", "nope"]), (None, "upgrade", ["nope"]))
        self.assertEqual(resolve(["security", "schedule", "install"])[2], ["install"])
        self.assertEqual(resolve(["bogus"]), (None, None, ["bogus"]))
        # A grouped name typed as one argument, or an action without its group, is not a command.
        self.assertEqual(resolve(["db backup"])[0], None)
        self.assertEqual(resolve(["check"])[1], "check")
        self.assertEqual(resolve(["preflight"])[0], None)

    def test_dispatcher_runs_a_grouped_tool_under_its_full_name(self) -> None:
        seen: dict[str, object] = {}
        tool = ModuleType("commands.backup_databases")
        tool.__file__ = str(SCRIPTS / "commands" / "backup_databases.py")
        tool.main = lambda: seen.setdefault("argv", list(sys.argv))  # type: ignore[attr-defined]
        for argv in (["db", "backup", "--x"], ["backup", "--x"]):
            seen.clear()
            with (
                self.subTest(argv=argv),
                patch.object(self.maintenance.importlib, "import_module", return_value=tool) as imported,
                patch.object(sys, "argv", ["scripts/maintenance.py", *argv]),
            ):
                self.maintenance.entry()
            imported.assert_called_once_with("commands.backup_databases")
            self.assertEqual(seen["argv"], ["scripts/maintenance.py db backup", "--x"])

    def test_help_of_a_built_in_command_runs_nothing(self) -> None:
        names = [command.name for command in commands.COMMANDS if command.module is None]
        names += [alias for name in names for alias in commands.BY_NAME[name].aliases]
        for name in names:
            for flag in ("--help", "-h"):
                with (
                    self.subTest(command=name, flag=flag),
                    patch.object(sys, "argv", ["scripts/maintenance.py", *name.split(), "-d", flag]),
                    patch.object(self.maintenance, "doctor", side_effect=AssertionError("ran doctor")),
                    patch.object(self.maintenance, "compose", side_effect=AssertionError("ran compose")),
                    patch.object(self.maintenance, "require_docker", side_effect=AssertionError("ran docker")),
                    patch("sys.stdout.write") as write,
                ):
                    self.maintenance.main()
                command = self.maintenance.resolve(name.split())[0]
                self.assertTrue(write.call_args.args[0].startswith(f"Usage: scripts/maintenance.py {command.name}"))

    def test_group_help_and_unknown_actions(self) -> None:
        for argv in (["upgrade"], ["upgrade", "--help"], ["help", "upgrade"]):
            with (
                self.subTest(argv=argv),
                patch.object(sys, "argv", ["scripts/maintenance.py", *argv]),
                patch("sys.stdout.write") as write,
            ):
                self.maintenance.main()
            text = write.call_args.args[0]
            self.assertTrue(text.startswith("Usage: scripts/maintenance.py upgrade ACTION"), text)
            for action in ("check", "prepare", "preflight", "verify", "rollback"):
                self.assertIn(f"  upgrade {action}", text)
        for argv in (["upgrade", "nope"], ["bogus"], ["help", "bogus"]):
            with (
                self.subTest(argv=argv),
                patch.object(sys, "argv", ["scripts/maintenance.py", *argv]),
                patch("sys.stderr"),
                patch.object(self.maintenance.LOG, "error"),
                self.assertRaises(SystemExit) as raised,
            ):
                self.maintenance.main()
            self.assertEqual(raised.exception.code, 2)

    def test_main_help_lists_every_command_and_no_alias(self) -> None:
        text = self.maintenance.main_help()
        for command in commands.COMMANDS:
            with self.subTest(command=command.name):
                self.assertIn(f"\n  {command.name}", text)
        for alias in ("upgrade-check", "post-upgrade", "xberg-allowlist", "stack-env"):
            self.assertNotIn(f"\n  {alias}", text)

    def test_compose_wrappers_point_at_compose_help(self) -> None:
        for name in ("up", "stop", "down"):
            with self.subTest(command=name):
                text = self.maintenance.command_help(commands.BY_NAME[name])
                self.assertIn(f"docker compose {name} --help", text)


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
