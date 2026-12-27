"""URL rules of the browser MCP server, without its third-party packages."""

from __future__ import annotations

import asyncio
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

SOURCE = Path(__file__).resolve().parents[2] / "browser" / "browser_server.py"


class ToolError(Exception):
    pass


def load_module() -> types.ModuleType:
    names = (
        "uvicorn", "mcp", "mcp.server", "mcp.server.mcpserver", "mcp.server.mcpserver.exceptions",
        "mcp.server.transport_security", "starlette", "starlette.requests", "starlette.responses",
    )
    stubs = {name: MagicMock() for name in names}
    stubs["mcp.server.mcpserver.exceptions"].ToolError = ToolError
    # The decorators must hand the tool functions back, so tests can call them.
    stubs["mcp.server"].MCPServer.return_value.tool.return_value = lambda function: function
    spec = importlib.util.spec_from_file_location("browser_server", SOURCE)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, stubs):
        spec.loader.exec_module(module)
    return module


class CheckedUrlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module()

    def test_public_https_urls_pass(self) -> None:
        for url, host in (
            ("https://www.example.com/a?b=c#d", "www.example.com"),
            (" https://Example.com:443/ ", "example.com"),
            ("https://bücher.example/", "xn--bcher-kva.example"),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.module.checked_url(url)[1], host)

    def test_everything_else_is_refused(self) -> None:
        for url in (
            "", "example.com", "http://example.com/", "file:///etc/passwd", "ftp://example.com/",
            "javascript:alert(1)", "https://example.com:8443/", "https://example.com:x/",
            "https://user:pass@example.com/", "https://@example.com/", "https://127.0.0.1/",
            "https://169.254.169.254/latest", "https://[::1]/", "https://2130706433/", "https://0x7f.1/",
            "https://localhost/", "https://litellm-dev/", "https:///x", "https://example.com/a b",
            "https://example.com\\@evil.test/", "https://example.com/\n--proxy", "--proxy=http://x",
            "https://example.com/" + "a" * 2048,
        ):
            with self.subTest(url=url[:60]), self.assertRaises(ToolError):
                self.module.checked_url(url)


class ExtractLinksTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module()

    def links(self, lines: list[str], cut: bool = False) -> list[str]:
        async def load(url: str, dump: str) -> tuple[str, bool]:
            return "\n".join(lines), cut

        with patch.object(self.module, "load", load):
            result = asyncio.run(self.module.extract_links("https://example.com/"))
        self.assertLessEqual(len(result), self.module.MAX_CHARACTERS + 50)
        return result.splitlines()

    def test_a_short_list_is_complete_without_repeats_or_other_schemes(self) -> None:
        first, second = "https://example.com/a\tA", "http://example.com/b\tB"
        self.assertEqual(self.links([first, "mailto:x@example.com\tM", second, first]), [first, second])

    def test_a_long_list_keeps_whole_links_and_says_it_was_cut(self) -> None:
        for count, length in ((450, 200), (501, 10)):
            with self.subTest(count=count):
                lines = [f"https://example.com/{n}/{'a' * length}\ttext" for n in range(count)]
                *kept, blank, notice = self.links(lines)
                self.assertEqual(kept, lines[: len(kept)])
                self.assertEqual((blank, notice), ("", f"[Cut after {len(kept)} links]"))

    def test_the_last_link_of_cut_output_is_dropped(self) -> None:
        lines = ["https://example.com/a\tA", "https://example.com/b"]
        self.assertEqual(self.links(lines, cut=True), [lines[0], "", "[Cut after 1 links]"])


if __name__ == "__main__":
    unittest.main()
