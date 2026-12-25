from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tools" / "claude_code_managed_settings.py"
URL = "https://llm.example.test"
HELPER = "/usr/local/bin/litellm-key"


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


tool = load("claude_code_managed_settings", SCRIPT)
sovereign = load("sovereign_models_for_managed_settings", ROOT / "litellm" / "modules" / "sovereign_models.py")


class SettingsTests(unittest.TestCase):
    def test_routers_match_the_gateway(self) -> None:
        self.assertEqual(tuple(router[:2] for router in tool.ROUTERS), sovereign.ROUTERS)

    def test_locks_claude_code_to_the_gateway_and_all_routers(self) -> None:
        settings = tool.managed_settings(URL, tool.ROUTER_NAMES, target_os="linux")
        self.assertEqual(settings["allowedProviders"], ["customEndpoint"])
        self.assertEqual(settings["requiredMinimumVersion"], "2.1.314")
        self.assertEqual(settings["availableModels"], list(tool.ROUTER_NAMES))
        self.assertEqual(settings["availableModelsMatch"], "exact")
        self.assertIs(settings["enforceAvailableModels"], True)
        self.assertEqual(settings["model"], "claude-router")
        self.assertNotIn("apiKeyHelper", settings)
        env = settings["env"]
        self.assertEqual(env["ANTHROPIC_BASE_URL"], URL)
        self.assertEqual(
            [env[f"ANTHROPIC_DEFAULT_{alias}_MODEL"] for alias in tool.ALIASES], list(tool.ROUTER_NAMES)
        )
        self.assertNotIn("ANTHROPIC_AUTH_TOKEN", env)
        # Claude Code refuses an apiKeyHelper session when a login is forced.
        self.assertFalse([key for key in settings if key.startswith("forceLogin")])

    def test_aliases_use_only_enabled_routers(self) -> None:
        base, high, maximum = tool.ROUTER_NAMES
        for enabled, expected in (
            ([base], [base, base, base]),
            ([maximum], [maximum, maximum, maximum]),
            ([maximum, base], [base, base, maximum]),
            ([high, maximum], [high, high, maximum]),
        ):
            with self.subTest(enabled=enabled):
                settings = tool.managed_settings(URL, enabled, HELPER, target_os="linux")
                self.assertEqual(
                    [settings["env"][f"ANTHROPIC_DEFAULT_{alias}_MODEL"] for alias in tool.ALIASES], expected
                )
                self.assertEqual(set(settings["availableModels"]), set(enabled))
                self.assertEqual(settings["model"], expected[0])

    def test_hardening_is_always_on(self) -> None:
        settings = tool.managed_settings(URL, ["claude-router"], target_os="linux")
        permissions = settings["permissions"]
        for rule in ("Read(//**/.env)", "Read(~/.ssh/**)", "Read(//**/*.kdbx)", "PowerShell(*KPScript*)"):
            self.assertIn(rule, permissions["deny"])
        self.assertNotIn("Read(//**/.env.example)", permissions["deny"])
        self.assertIn("Bash(git push *)", permissions["ask"])
        self.assertIn("PowerShell(git push *)", permissions["ask"])
        self.assertNotIn("allow", permissions)
        self.assertEqual(permissions["disableBypassPermissionsMode"], "disable")
        self.assertIs(permissions["blockWritesOutsideWorkingDirectories"], True)
        self.assertEqual(settings["cleanupPeriodDays"], 14)
        self.assertEqual(settings["sandbox"], {"enabled": True})
        self.assertNotIn("allowManagedHooksOnly", settings)

    def test_strict_adds_the_lockdown(self) -> None:
        settings = tool.managed_settings(URL, ["claude-router"], target_os="macos", strict=True)
        for key in ("allowManagedPermissionRulesOnly", "allowManagedHooksOnly", "allowManagedMcpServersOnly"):
            self.assertIs(settings[key], True)
        self.assertEqual(settings["allowedMcpServers"], [])
        self.assertEqual(
            settings["strictKnownMarketplaces"], [settings["extraKnownMarketplaces"]["litellm"]["source"]]
        )
        self.assertEqual(
            settings["sandbox"], {"enabled": True, "failIfUnavailable": True, "allowUnsandboxedCommands": False}
        )

    def test_registers_the_gateways_marketplace_by_default(self) -> None:
        settings = tool.managed_settings(URL + "/", ["claude-router"], target_os="linux")
        source = {"source": "url", "url": f"{URL}/claude-code/marketplace.json"}
        self.assertEqual(settings["extraKnownMarketplaces"], {"litellm": {"source": source}})
        self.assertEqual(settings["pluginSuggestionMarketplaces"], ["litellm"])
        self.assertNotIn("strictKnownMarketplaces", settings)

    def test_other_or_no_marketplace(self) -> None:
        for value, source in (
            ("acme-tools=https://git.example.test/a/b.git", {"source": "git", "url": "https://git.example.test/a/b.git"}),
            ("acme=https://p.example.test/m.json", {"source": "url", "url": "https://p.example.test/m.json"}),
        ):
            settings = tool.managed_settings(
                URL, ["claude-router"], target_os="linux", strict=True, marketplace=value
            )
            self.assertEqual(settings["extraKnownMarketplaces"], {value.partition("=")[0]: {"source": source}})
            self.assertEqual(settings["strictKnownMarketplaces"], [source])
        settings = tool.managed_settings(URL, ["claude-router"], target_os="linux", strict=True, marketplace="none")
        self.assertNotIn("extraKnownMarketplaces", settings)
        self.assertEqual(settings["strictKnownMarketplaces"], [])
        for value in (
            "https://p.example.test/m.json", "a=http://p.example.test/m.json", "a=https://u:hunter2@p.example.test/m.json",
            "a=https://p.example.test/m.json?key=hunter2", "a=https://p.example.test/", "A B=https://p.example.test/m.json",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError) as raised:
                tool.checked_marketplace(value, URL)
            self.assertNotIn("hunter2", str(raised.exception))

    def test_windows_has_no_sandbox_settings(self) -> None:
        for strict in (False, True):
            settings = tool.managed_settings(URL, ["claude-router"], target_os="windows", strict=strict)
            self.assertNotIn("sandbox", settings)

    def test_managed_key_helper_is_opt_in(self) -> None:
        self.assertEqual(tool.managed_settings(URL, ["claude-router"], HELPER, target_os="linux")["apiKeyHelper"], HELPER)

    def test_refuses_no_or_unknown_routers(self) -> None:
        for routers in ([], ["claude-opus-5-6"]):
            with self.subTest(routers=routers), self.assertRaises(ValueError):
                tool.managed_settings(URL, routers, HELPER, target_os="linux")


class InputTests(unittest.TestCase):
    def test_gateway_url(self) -> None:
        self.assertEqual(tool.checked_gateway_url("https://llm.example.test:8443/"), "https://llm.example.test:8443")
        for url in (
            "http://llm.example.test", "llm.example.test", "https://", "https://user:hunter2@llm.example.test",
            "https://llm.example.test/anthropic", "https://llm.example.test?a=b", "https://llm.example.test/#",
            "https://llm.example.test:port", "https://bad_host.test",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError) as raised:
                tool.checked_gateway_url(url)
            self.assertNotIn("hunter2", str(raised.exception))

    def test_helper_refuses_literal_keys_without_printing_them(self) -> None:
        for command in ("", "  ", "a\nb", "echo sk-abcdefgh12345678", "printf %s 'sk-abcdefgh12345678'"):
            with self.subTest(command=command), self.assertRaises(ValueError) as raised:
                tool.checked_helper(command)
            self.assertNotIn("abcdefgh12345678", str(raised.exception))
        command = "security find-generic-password -s litellm-claude-code -w"
        self.assertEqual(tool.checked_helper(command), command)


class CommandTests(unittest.TestCase):
    def run_tool(self, *arguments: str) -> tuple[int, str, str]:
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = tool.main(["--output", "-", *arguments])
        return code, output.getvalue(), errors.getvalue()

    def test_reads_host_and_enabled_routers_from_the_stack(self) -> None:
        values = {
            "LITELLM_PROD_HOST": "llm.example.test", "LITELLM_DEV_HOST": "llm-dev.example.test",
            "CLAUDE_ROUTER_DEFAULT_MODEL": "sonnet-medium", "CLAUDE_ROUTER_MAX_COMPLEXITY_DEFAULT_MODEL": "opus-high",
        }
        with mock.patch.object(tool, "stack_value", lambda name: values.get(name, "")):
            code, output, _ = self.run_tool("--profile", "dev")
        self.assertEqual(code, 0)
        settings = json.loads(output)
        self.assertEqual(settings["env"]["ANTHROPIC_BASE_URL"], "https://llm-dev.example.test")
        self.assertEqual(settings["availableModels"], ["claude-router", "claude-router-max-complexity"])

    def test_reports_missing_stack_settings(self) -> None:
        with mock.patch.object(tool, "stack_value", lambda name: ""):
            code, output, errors = self.run_tool()
            self.assertEqual((code, output), (1, ""))
            self.assertIn("LITELLM_PROD_HOST", errors)
            code, output, errors = self.run_tool("--gateway-url", URL)
            self.assertEqual((code, output), (1, ""))
            self.assertIn("no Claude router is enabled", errors)

    def test_output_file_is_readable_and_replaced_only_with_force(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "managed-settings.json"
            arguments = ("--gateway-url", URL, "--routers", "claude-router", "--output", str(path))
            self.assertEqual(self.run_tool(*arguments)[0], 0)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o644)
            path.write_text("mine", encoding="utf-8")
            self.assertEqual(self.run_tool(*arguments)[0], 1)
            self.assertEqual(path.read_text(encoding="utf-8"), "mine")
            self.assertEqual(self.run_tool(*arguments, "--force")[0], 0)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["model"], "claude-router")
            self.assertEqual(os.listdir(directory), ["managed-settings.json"])

    def test_default_output_is_this_systems_managed_settings_path(self) -> None:
        self.assertEqual(set(tool.DEFAULT_OUTPUTS), set(tool.OPERATING_SYSTEMS.values()))
        arguments = ["--gateway-url", URL, "--routers", "claude-router", "--target-os"]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ClaudeCode" / "managed-settings.json"
            errors = io.StringIO()
            # Every system's path is replaced, so no test can write the real one.
            with mock.patch.dict(tool.DEFAULT_OUTPUTS, dict.fromkeys(tool.DEFAULT_OUTPUTS, str(path))), \
                    mock.patch.object(tool.sys, "platform", "linux"), contextlib.redirect_stderr(errors):
                self.assertEqual(tool.main([*arguments, "windows"]), 1)
                self.assertFalse(path.parent.exists())
                self.assertEqual(tool.main([*arguments, "linux"]), 0)
                self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o755)
                self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["model"], "claude-router")
                self.assertEqual(tool.main([*arguments, "linux"]), 1)
                with mock.patch.object(tool.tempfile, "mkstemp", side_effect=PermissionError(13, "denied", str(path))):
                    self.assertEqual(tool.main([*arguments, "linux", "--force"]), 1)
        self.assertIn("--output is required", errors.getvalue())
        self.assertIn("already exists", errors.getvalue())
        self.assertIn("run as an administrator", errors.getvalue())

    def test_runs_alone_with_the_standard_library(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            copy = Path(directory) / "tool.py"
            copy.write_bytes(SCRIPT.read_bytes())
            result = subprocess.run(
                [sys.executable, "-I", "-S", str(copy),
                 "--gateway-url", URL, "--routers", "claude-router", "--output", "-"],
                capture_output=True, text=True, check=True, cwd=directory,
            )
        self.assertEqual(json.loads(result.stdout)["env"]["ANTHROPIC_BASE_URL"], URL)


class FolderTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name).resolve() / "payments-api"
        self.folder.mkdir()
        self.path = self.folder / ".claude" / "settings.local.json"

    def run_tool(self, *arguments: str, target: str = "windows") -> tuple[int, str]:
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            code = tool.main(["--folder", str(self.folder), "--target-os", target, *arguments])
        return code, errors.getvalue()

    def read(self) -> dict:
        return json.loads(self.path.read_text(encoding="utf-8"))

    def test_windows_reads_the_folders_own_keepass_entry(self) -> None:
        code, message = self.run_tool()
        self.assertEqual(code, 0)
        self.assertIn("litellm-claude-code-payments-api", message)
        self.assertEqual(self.read(), {"apiKeyHelper": tool.keepass_helper("litellm-claude-code-payments-api")})
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(self.run_tool("--keepass-entry", "Team key")[0], 1)
        self.assertEqual(self.run_tool("--keepass-entry", "Team key", "--force")[0], 0)
        self.assertIn("'-ref-Title:Team key'", self.read()["apiKeyHelper"])

    def test_keepass_command_is_one_cmd_argument_without_a_password(self) -> None:
        helper = tool.keepass_helper("litellm-claude-code-x")
        self.assertIn("KPScript.exe", helper)
        self.assertNotIn("-pw:", helper)
        self.assertNotIn("%", helper)
        self.assertEqual(helper.count('"'), 2)
        for title in ("", "a'; calc; '", 'a"b', "a%PATH%", "a$(calc)", "//.*//", "a&b", "a|b", "a`b", "a\nb", "a "):
            with self.subTest(title=title), self.assertRaises(ValueError):
                tool.keepass_helper(title)

    def test_other_systems_need_a_command(self) -> None:
        for target in ("macos", "linux"):
            self.assertEqual(self.run_tool(target=target)[0], 1)
            self.assertFalse(self.path.parent.exists())
            self.assertEqual(self.run_tool("--api-key-helper", HELPER, target=target)[0], 0)
            self.assertEqual(self.read()["apiKeyHelper"], HELPER)
            self.path.unlink()
            self.path.parent.rmdir()

    def test_keeps_the_folders_other_settings(self) -> None:
        self.path.parent.mkdir()
        self.path.write_text('{"permissions": {"allow": ["Bash(ls)"]}, "env": {"A": "b"}}', encoding="utf-8")
        self.assertEqual(self.run_tool()[0], 0)
        settings = self.read()
        self.assertEqual((settings["permissions"], settings["env"]), ({"allow": ["Bash(ls)"]}, {"A": "b"}))

    def test_leaves_a_file_with_a_key_or_bad_json_alone(self) -> None:
        self.path.parent.mkdir()
        for content in ('{"env": {"ANTHROPIC_AUTH_TOKEN": "sk-secret-value"}}', "{", "[]"):
            self.path.write_text(content, encoding="utf-8")
            with self.subTest(content=content):
                code, message = self.run_tool("--force")
                self.assertEqual(code, 1)
                self.assertNotIn("sk-secret-value", message)
                self.assertEqual(self.path.read_text(encoding="utf-8"), content)

    def test_refuses_options_of_the_other_mode(self) -> None:
        for arguments in (["--output", "-"], ["--routers", "claude-router"], ["--gateway-url", URL], ["--strict"]):
            with self.subTest(arguments=arguments), self.assertRaises(SystemExit):
                self.run_tool(*arguments)


if __name__ == "__main__":
    unittest.main()
