"""The on-host BGE-M3 profile's preflight refuses bad settings before any start."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OPTIONAL_COMPOSE = ROOT / "compose.optional.yml"
VALID_KEY = "k" * 64


def preflight_script() -> str:
    """Return bge-m3-preflight's shell script as the container receives it."""
    lines = OPTIONAL_COMPOSE.read_text(encoding="utf-8").splitlines()
    start = lines.index("  bge-m3-preflight:")
    block_start = next(
        index for index in range(start, len(lines)) if lines[index].strip() == "- |"
    )
    indent = len(lines[block_start]) - len(lines[block_start].lstrip()) + 2
    script: list[str] = []
    for line in lines[block_start + 1 :]:
        if line.strip() and len(line) - len(line.lstrip()) < indent:
            break
        script.append(line[indent:])
    # Compose turns $$ into a literal $ before the shell sees it.
    return "\n".join(script).replace("$$", "$") + "\n"


@unittest.skipUnless(shutil.which("sh") and shutil.which("grep"), "needs a POSIX shell")
class BgeM3PreflightTests(unittest.TestCase):
    def setUp(self) -> None:
        self.script = preflight_script()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.bin = Path(directory.name) / "bin"
        self.bin.mkdir()
        self.calls = Path(directory.name) / "calls"
        self.owner = Path(directory.name) / "owner"
        self.owner.write_text("10001:10001\n", encoding="utf-8")
        # stat reports the recorded owner; chmod and chown only record calls.
        self.write_tool("stat", f'cat "{self.owner}"')
        for tool in ("chmod", "chown"):
            self.write_tool(tool, f'echo "{tool} $*" >> "{self.calls}"')

    def write_tool(self, name: str, body: str) -> None:
        path = self.bin / name
        path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        path.chmod(0o755)

    def run_preflight(self, **overrides: str) -> subprocess.CompletedProcess[str]:
        environment = {
            "PATH": f"{self.bin}{os.pathsep}{os.environ.get('PATH', '')}",
            "BGE_M3_API_BASE": "http://bge-m3:8080/v1",
            "BGE_M3_API_KEY": VALID_KEY,
            "BGE_M3_GPU_DEVICE_ID": "0",
            **overrides,
        }
        return subprocess.run(
            ["sh", "-ec", self.script],
            env=environment,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    def test_accepts_valid_settings(self) -> None:
        for overrides in (
            {},
            {"BGE_M3_GPU_DEVICE_ID": "1"},
            {"BGE_M3_GPU_DEVICE_ID": "GPU-0a1b2c3d-4e5f"},
            {"BGE_M3_API_KEY": "k" * 512},
        ):
            with self.subTest(overrides=overrides):
                result = self.run_preflight(**overrides)
                self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.calls.exists(), "an owned volume must not be changed")

    def test_rejects_invalid_settings(self) -> None:
        cases = (
            ({"BGE_M3_API_BASE": "https://bge-m3.example.test:9443/v1"}, "BGE_M3_API_BASE"),
            ({"BGE_M3_API_BASE": "http://bge-m3:8080"}, "BGE_M3_API_BASE"),
            ({"BGE_M3_API_BASE": ""}, "BGE_M3_API_BASE"),
            ({"BGE_M3_API_KEY": ""}, "BGE_M3_API_KEY"),
            ({"BGE_M3_API_KEY": "short"}, "BGE_M3_API_KEY"),
            ({"BGE_M3_API_KEY": "k" * 513}, "BGE_M3_API_KEY"),
            ({"BGE_M3_API_KEY": "replace_with_random_32_byte_bge_m3_api_key"}, "BGE_M3_API_KEY"),
            ({"BGE_M3_API_KEY": f"{VALID_KEY}\n{VALID_KEY}"}, "BGE_M3_API_KEY"),
            ({"BGE_M3_API_KEY": f"{VALID_KEY}$"}, "BGE_M3_API_KEY"),
            ({"BGE_M3_GPU_DEVICE_ID": "0,1"}, "BGE_M3_GPU_DEVICE_ID"),
            ({"BGE_M3_GPU_DEVICE_ID": "all"}, "BGE_M3_GPU_DEVICE_ID"),
        )
        for overrides, variable in cases:
            with self.subTest(overrides=overrides):
                result = self.run_preflight(**overrides)
                self.assertEqual(result.returncode, 64, result.stderr)
                self.assertIn(variable, result.stderr)
                self.assertNotIn(VALID_KEY, result.stderr)
        self.assertFalse(self.calls.exists(), "a rejected setting must not touch the volume")

    def test_hands_a_new_volume_to_the_bge_m3_user(self) -> None:
        self.owner.write_text("0:0\n", encoding="utf-8")

        result = self.run_preflight()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.calls.read_text(encoding="utf-8").splitlines(),
            ["chmod 0750 /models", "chown 10001:10001 /models"],
        )


if __name__ == "__main__":
    unittest.main()
