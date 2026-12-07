"""Tests for clients/claude-code-vscode.py, the per-folder Claude Code setup tool."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "clients" / "claude-code-vscode.py"
VIRTUAL_KEY = "sk-folder-key-0001"
ACCOUNT_KEY = "sk-account-key-0002"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("claude_code_vscode", SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"could not load {SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look the module up by name
    spec.loader.exec_module(module)
    return module


class FakeGateway(BaseHTTPRequestHandler):
    """Enough of LiteLLM's API for setup, status, and remove."""

    routers: tuple[str, ...] = ("claude-router", "claude-router-high-complexity", "claude-router-max-complexity")
    calls: list[tuple[str, str, str, Any]] = []

    def log_message(self, *_args: object) -> None:
        return

    def _reply(self, status: int, payload: Any) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _handle(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length)) if length else None
        key = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
        type(self).calls.append((self.command, self.path, key, body))
        if key not in (VIRTUAL_KEY, ACCOUNT_KEY):
            self._reply(401, {"error": {"message": "Authentication Error"}})
        elif self.path == "/v1/models":
            self._reply(200, {"data": [{"id": name} for name in (*self.routers, "claude-sonnet-5-5")]})
        elif self.path == "/key/generate":
            self._reply(200, {"key": VIRTUAL_KEY, "key_alias": body["key_alias"]})
        elif self.path == "/v1/messages":
            self._reply(200, {"model": "claude-haiku-5-5", "content": [{"type": "text", "text": "ready"}]})
        elif self.path == "/key/info":
            self._reply(200, {"info": {"spend": 1.5, "max_budget": 50, "budget_duration": "30d"}})
        elif self.path == "/key/delete":
            self._reply(200, {"deleted_keys": body["keys"]})
        else:
            self._reply(404, {"detail": "Not Found"})

    do_GET = _handle
    do_POST = _handle


class FakeKeyring:
    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def set_password(self, service: str, account: str, value: str) -> None:
        self.store[(service, account)] = value

    def get_password(self, service: str, account: str) -> str | None:
        return self.store.get((service, account))

    def delete_password(self, service: str, account: str) -> None:
        del self.store[(service, account)]


class UnitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tool = load_script()

    def test_gateway_url_requires_https_except_localhost(self) -> None:
        url = self.tool.gateway_url
        self.assertEqual(url("https://litellm.example.com/", allow_http=False), "https://litellm.example.com")
        self.assertEqual(url("http://127.0.0.1:4000", allow_http=True), "http://127.0.0.1:4000")
        for bad in ("http://litellm.example.com", "ftp://x", "litellm.example.com",
                    "https://user:pw@litellm.example.com", "https://litellm.example.com/?key=1"):
            with self.subTest(bad=bad), self.assertRaises(self.tool.SetupError):
                url(bad, allow_http=True)
        with self.assertRaises(self.tool.SetupError):
            url("http://localhost:4000", allow_http=False)

    def test_model_sizes_map_to_routers_and_fall_back(self) -> None:
        full = self.tool.model_map(set(self.tool.ROUTERS))
        self.assertEqual(full, {
            "default": "claude-router", "haiku": "claude-router",
            "sonnet": "claude-router-high-complexity", "opus": "claude-router-max-complexity",
        })
        only_router = self.tool.model_map({"claude-router"})
        self.assertEqual(set(only_router.values()), {"claude-router"})
        no_max = self.tool.model_map({"claude-router", "claude-router-high-complexity"})
        self.assertEqual(no_max["opus"], "claude-router-high-complexity")
        with self.assertRaises(self.tool.SetupError):
            self.tool.model_map({"claude-sonnet-5-5"})

    def test_account_is_stable_readable_and_path_free(self) -> None:
        folder = Path("/home/alice/code/My Project")
        account = self.tool.account_for(folder)
        self.assertEqual(account, self.tool.account_for(folder))
        self.assertTrue(self.tool.ACCOUNT_RE.fullmatch(account))
        self.assertTrue(account.startswith("claude-code-my-project-"))
        self.assertNotIn("alice", account)
        self.assertNotEqual(account, self.tool.account_for(Path("/home/bob/code/My Project")))

    def test_settings_merge_keeps_other_entries_and_remove_restores_them(self) -> None:
        existing = {"permissions": {"allow": ["Bash(ls)"]}, "env": {"MY_VAR": "1", "ANTHROPIC_AUTH_TOKEN": "old"}}
        models = self.tool.model_map(set(self.tool.ROUTERS))
        merged = self.tool.claude_settings(existing, base_url="https://gw", models=models,
                                           helper="uv run x key acct", key=VIRTUAL_KEY, ca_file=None)
        self.assertEqual(merged["model"], "claude-router")
        self.assertEqual(merged["apiKeyHelper"], "uv run x key acct")
        self.assertNotIn("ANTHROPIC_AUTH_TOKEN", merged["env"], "a stored token would override apiKeyHelper")
        self.assertEqual(merged["env"]["ANTHROPIC_DEFAULT_OPUS_MODEL"], "claude-router-max-complexity")
        self.assertEqual(merged["env"]["MY_VAR"], "1")
        self.assertNotIn(VIRTUAL_KEY, json.dumps(merged))
        self.assertEqual(self.tool.without_owned(merged), {"permissions": {"allow": ["Bash(ls)"]}, "env": {"MY_VAR": "1"}})

    def test_helper_paths_refuse_shell_expansion(self) -> None:
        self.assertEqual(self.tool.safe_for_shell(Path("/opt/my tools/uv")), "/opt/my tools/uv")
        for bad in ("/opt/$HOME/uv", "/opt/a`b`/uv", '/opt/a"b/uv', "/opt/%PATH%/uv"):
            with self.subTest(bad=bad), self.assertRaises(self.tool.SetupError):
                self.tool.safe_for_shell(Path(bad))

    def test_key_command_rejects_foreign_accounts(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.tool.main(["key", "some-other-service"]), 1)


class EndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tool = load_script()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeGateway)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.gateway = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self) -> None:
        FakeGateway.calls = []
        self.folder = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.folder)
        self.settings = self.folder / ".claude" / "settings.local.json"

    def run_tool(self, *argv: str, env: dict[str, str] | None = None) -> tuple[int, str]:
        out = io.StringIO()
        with patch.dict(os.environ, env or {}), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = self.tool.main(list(argv))
        return code, out.getvalue()

    def test_file_store_setup_writes_private_settings_and_git_exclude(self) -> None:
        if shutil.which("git"):
            subprocess.run(["git", "init", "-q", str(self.folder)], check=True)
        code, output = self.run_tool("setup", str(self.folder), "--gateway", self.gateway, "--allow-http",
                                     "--key-store", "file", env={"LITELLM_VIRTUAL_KEY": VIRTUAL_KEY})
        self.assertEqual(code, 0, output)
        self.assertNotIn(VIRTUAL_KEY, output)
        settings = json.loads(self.settings.read_text(encoding="utf-8"))
        self.assertEqual(settings["env"]["ANTHROPIC_AUTH_TOKEN"], VIRTUAL_KEY)
        self.assertEqual(settings["env"]["ANTHROPIC_BASE_URL"], self.gateway)
        self.assertEqual(settings["env"]["ANTHROPIC_DEFAULT_SONNET_MODEL"], "claude-router-high-complexity")
        self.assertNotIn("apiKeyHelper", settings)
        if os.name == "posix":
            self.assertEqual(self.settings.stat().st_mode & 0o777, 0o600)
        vscode = json.loads((self.folder / ".vscode" / "settings.json").read_text(encoding="utf-8"))
        self.assertIs(vscode["claudeCode.disableLoginPrompt"], True)
        test_call = next(call for call in FakeGateway.calls if call[1] == "/v1/messages")
        self.assertEqual(test_call[3]["model"], "claude-router")
        if shutil.which("git"):
            ignored = subprocess.run(["git", "-C", str(self.folder), "check-ignore", "-q", ".claude/settings.local.json"])
            self.assertEqual(ignored.returncode, 0, "settings.local.json must be ignored by Git")

    def test_create_key_limits_it_to_the_routers_and_never_sends_the_path(self) -> None:
        code, output = self.run_tool("setup", str(self.folder), "--gateway", self.gateway, "--allow-http",
                                     "--key-store", "file", "--create-key", "--max-budget", "20", "--no-test",
                                     env={"LITELLM_ACCOUNT_KEY": ACCOUNT_KEY})
        self.assertEqual(code, 0, output)
        generate = next(call for call in FakeGateway.calls if call[1] == "/key/generate")
        self.assertEqual(generate[2], ACCOUNT_KEY)
        body = generate[3]
        self.assertEqual(sorted(body["models"]), sorted(FakeGateway.routers))
        self.assertEqual(body["max_budget"], 20.0)
        self.assertEqual(body["key_alias"], self.tool.account_for(self.folder))
        self.assertNotIn(str(self.folder), json.dumps(body))
        self.assertNotIn("/v1/messages", [call[1] for call in FakeGateway.calls])
        self.assertNotIn(ACCOUNT_KEY, self.settings.read_text(encoding="utf-8"))

    def test_credential_store_setup_status_and_remove(self) -> None:
        fake = FakeKeyring()
        self.settings.parent.mkdir()
        self.settings.write_text(json.dumps({"permissions": {"allow": ["Bash(ls)"]}}), encoding="utf-8")
        with patch.object(self.tool, "key_store_backend", return_value=fake), \
                patch.object(self.tool, "install_helper", return_value='"uv" run --quiet --script "/h/t.py" key'):
            code, output = self.run_tool("setup", str(self.folder), "--gateway", self.gateway, "--allow-http",
                                         "--no-vscode-settings", env={"LITELLM_VIRTUAL_KEY": VIRTUAL_KEY})
            self.assertEqual(code, 0, output)
            account = self.tool.account_for(self.folder)
            self.assertEqual(fake.store[(self.tool.KEYRING_SERVICE, account)], VIRTUAL_KEY)
            settings = json.loads(self.settings.read_text(encoding="utf-8"))
            self.assertTrue(settings["apiKeyHelper"].endswith(f" key {account}"))
            self.assertNotIn(VIRTUAL_KEY, self.settings.read_text(encoding="utf-8"))
            self.assertEqual(settings["permissions"], {"allow": ["Bash(ls)"]})
            self.assertFalse((self.folder / ".vscode").exists())

            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(self.tool.main(["key", account]), 0)
            self.assertEqual(out.getvalue(), VIRTUAL_KEY)

            code, output = self.run_tool("status", str(self.folder))
            self.assertEqual(code, 0, output)
            self.assertIn("1.50 USD of 50 USD per 30d", output)
            self.assertNotIn(VIRTUAL_KEY, output)

            code, output = self.run_tool("remove", str(self.folder), "--revoke", env={"LITELLM_ACCOUNT_KEY": ACCOUNT_KEY})
            self.assertEqual(code, 0, output)
            delete = next(call for call in FakeGateway.calls if call[1] == "/key/delete")
            self.assertEqual((delete[2], delete[3]), (ACCOUNT_KEY, {"keys": [VIRTUAL_KEY]}))
            self.assertEqual(fake.store, {})
            self.assertEqual(json.loads(self.settings.read_text(encoding="utf-8")), {"permissions": {"allow": ["Bash(ls)"]}})

    def test_wrong_key_fails_without_writing_settings(self) -> None:
        code, output = self.run_tool("setup", str(self.folder), "--gateway", self.gateway, "--allow-http",
                                     "--key-store", "file", env={"LITELLM_VIRTUAL_KEY": "sk-wrong"})
        self.assertEqual(code, 1)
        self.assertIn("HTTP 401", output)
        self.assertFalse(self.settings.exists())


if __name__ == "__main__":
    unittest.main()
