from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from types import ModuleType

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

import yaml  # noqa: E402

# The verify command imports truststore, which the unit-test requirements do
# not install; these tests never open a TLS connection. The stub is removed
# again so other tests see the real import state.
_STUBBED = "truststore" not in sys.modules
if _STUBBED:
    sys.modules["truststore"] = ModuleType("truststore")
try:
    from commands import verify_litellm_upgrade as verify  # noqa: E402
finally:
    if _STUBBED:
        del sys.modules["truststore"]

REFUSAL = {"jsonrpc": "2.0", "id": 1, "error": {
    "code": -32600, "message": "The key is not allowed to access the requested MCP servers: xberg"}}


def sse(message: dict[str, object]) -> bytes:
    return f"event: message\ndata: {json.dumps(message)}\n\n".encode()


class McpResponseTests(unittest.TestCase):
    def test_reads_server_sent_events_and_plain_json(self) -> None:
        message = {"jsonrpc": "2.0", "id": 1, "result": {"content": [], "isError": False}}
        self.assertEqual(verify.mcp_messages(sse(message)), [message])
        self.assertEqual(verify.mcp_messages(json.dumps(message)), [message])
        self.assertEqual(verify.mcp_messages(b'{"detail": "x"}'), [{"detail": "x"}])
        self.assertEqual(verify.mcp_messages(b"<html>bad gateway</html>"), [])

    def test_classifies_grant_refusal_tool_error_and_success(self) -> None:
        ok = {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": "{}"}], "isError": False}}
        tool_error = {"jsonrpc": "2.0", "id": 1, "result": {"content": [], "isError": True}}
        refused_in_result = {"jsonrpc": "2.0", "id": 1, "result": {"content": [
            {"type": "text", "text": "Error: The key is not allowed to access the requested MCP servers: xberg"}],
            "isError": True}}
        self.assertEqual(verify.mcp_outcome(200, [ok]), "ok")
        self.assertEqual(verify.mcp_outcome(200, [tool_error]), "error")
        self.assertEqual(verify.mcp_outcome(200, [REFUSAL]), "refused")
        self.assertEqual(verify.mcp_outcome(200, [refused_in_result]), "refused")
        self.assertEqual(verify.mcp_outcome(403, []), "refused")
        self.assertEqual(verify.mcp_outcome(500, []), "error")
        self.assertEqual(verify.mcp_outcome(200, []), "error")


class XbergAccessContractTests(unittest.TestCase):
    def test_tool_arguments_cover_the_gateway_allowlist(self) -> None:
        config = yaml.safe_load((SCRIPTS.parent / "litellm" / "config.base.yaml").read_text())
        allowed = config["mcp_servers"]["xberg"]["allowed_tools"]
        self.assertEqual(sorted(verify.XBERG_TOOL_ARGUMENTS), sorted(f"xberg-{name}" for name in allowed))
        self.assertLessEqual(set(verify.XBERG_TOOLS_WITH_RESULT), set(verify.XBERG_TOOL_ARGUMENTS))

    def test_identity_headers_are_the_ones_the_gateway_maps(self) -> None:
        config = yaml.safe_load((SCRIPTS.parent / "litellm" / "config.base.yaml").read_text())
        mapped = {item["header_name"] for item in config["general_settings"]["user_header_mappings"]}
        self.assertEqual(set(verify.OPENWEBUI_USER_HEADERS), mapped)

    def test_check_is_registered(self) -> None:
        self.assertIn("xberg-access", verify.ALL_CHECKS)
        self.assertTrue(callable(verify.Suite.check_xberg_access))
        self.assertIn("xberg-access", verify.USAGE)


if __name__ == "__main__":
    unittest.main()
