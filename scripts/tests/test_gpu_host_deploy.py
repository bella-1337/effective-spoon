from __future__ import annotations

import importlib.util
import io
import os
import shutil
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("gpu_host_deploy", ROOT / "gpu-host" / "deploy.py")
assert SPEC and SPEC.loader
deploy = importlib.util.module_from_spec(SPEC)
sys.modules["gpu_host_deploy"] = deploy
SPEC.loader.exec_module(deploy)


class GpuHostDeployTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.values = {
            "DECIDER_SERVER_NAME": "strands-decider.example.test",
            "DECIDER_API_KEY": "a" * 32,
            "DECIDER_MODEL_REVISION": "0123456789abcdef0123456789abcdef01234567",
        }

    def tearDown(self) -> None:
        self.directory.cleanup()

    def write_env(self, content: str, mode: int = 0o600) -> Path:
        path = self.root / "env"
        path.write_text(content, encoding="utf-8")
        os.chmod(path, mode)
        return path

    def test_env_file_must_be_private(self) -> None:
        path = self.write_env("DECIDER_API_KEY=x\n", 0o640)
        with self.assertRaisesRegex(deploy.DeployError, "chmod 600"):
            deploy.parse_env_file(path)

    def test_env_file_is_parsed_without_shell_evaluation(self) -> None:
        path = self.write_env('# comment\n\nDECIDER_SERVER_NAME="$(id)"\nGPU_DEVICE_ID=1\n')
        self.assertEqual(
            deploy.parse_env_file(path),
            {"DECIDER_SERVER_NAME": "$(id)", "GPU_DEVICE_ID": "1"},
        )

    def test_valid_settings_fill_defaults(self) -> None:
        settings = deploy.validate(self.values)
        self.assertEqual(settings["DECIDER_PUBLIC_PORT"], "8443")
        self.assertEqual(settings["DECIDER_MAX_CONCURRENCY"], "1")
        self.assertEqual(settings["HF_TOKEN"], "")

    def test_validation_rejects_unsafe_settings(self) -> None:
        cases = {
            "DECIDER_API_KEY": ("replace_with_random_32_byte_decider_api_key", "URL-safe"),
            "DECIDER_MODEL_REVISION": ("main", "40-character"),
            "DECIDER_SERVER_NAME": ("strands_decider.example.test", "DNS hostname"),
            "TLS_EXTRA_NAMES": ("gpu.example.test, not a name", "hostnames or IP addresses"),
            "DECIDER_PUBLIC_PORT": ("70000", "port between"),
            "DECIDER_BIND_ADDRESS": ("example.test", "IP address"),
            "DECIDER_MEMORY_LIMIT": ("lots", "Docker size"),
            "DECIDER_MAX_CONCURRENCY": ("0", "positive integer"),
            "HF_TOKEN": ("hf token\nINJECTED=1", "access token"),
            "GPU_DEVICE_ID": ("all", "nvidia-smi index"),
        }
        for key, (value, message) in cases.items():
            with self.subTest(key=key), self.assertRaisesRegex(deploy.DeployError, message):
                deploy.validate({**self.values, key: value})
        with self.assertRaisesRegex(deploy.DeployError, "DECIDER_MODEL_REVISION"):
            deploy.validate({key: value for key, value in self.values.items() if key != "DECIDER_MODEL_REVISION"})

    def test_removed_services_are_reported_not_used(self) -> None:
        values = {**self.values, "D3_API_KEY": "x", "BGE_M3_API_KEY": "y"}
        self.assertEqual(deploy.obsolete_settings(values), ["BGE_M3_API_KEY", "D3_API_KEY"])
        state = self.root / "state"
        (state / "d3").mkdir(parents=True)
        (state / "bge-m3.env").write_text("API_KEY=x\n", encoding="utf-8")
        self.assertEqual(deploy.obsolete_state(state), [state / "d3", state / "bge-m3.env"])

    def test_auth_config_matches_only_the_exact_key(self) -> None:
        rendered = deploy.render_auth_config("Key.with~dots-0123456789abcdefABCDEF")
        self.assertIn('"~^Bearer Key[.]with~dots-0123456789abcdefABCDEF$" 1;', rendered)
        self.assertIn("default 0;", rendered)

    def test_certificate_names_cover_the_endpoint_once(self) -> None:
        settings = deploy.validate(
            {**self.values, "TLS_EXTRA_NAMES": "gpu.example.test, 10.0.0.5, strands-decider.example.test"}
        )
        self.assertEqual(
            deploy.certificate_names(settings),
            ["strands-decider.example.test", "gpu.example.test", "10.0.0.5"],
        )

    @unittest.skipUnless(shutil.which("mkcert") and shutil.which("openssl"), "mkcert and openssl are required")
    def test_certificate_is_issued_once_from_the_dedicated_ca(self) -> None:
        state = self.root / "state"
        settings = deploy.validate(self.values)
        deploy.prepare_state(settings, state)
        self.assertTrue(deploy.ensure_certificate(settings, state))
        self.assertFalse(deploy.ensure_certificate(settings, state))
        self.assertTrue((state / "mkcert" / "rootCA.pem").is_file())
        self.assertTrue(deploy.ensure_certificate({**settings, "TLS_EXTRA_NAMES": "gpu.example.test"}, state))

    def test_rendered_state_is_private_and_reports_key_changes(self) -> None:
        state = self.root / "state"
        settings = deploy.validate(self.values)
        self.assertTrue(deploy.prepare_state(settings, state))
        self.assertFalse(deploy.prepare_state(settings, state))
        self.assertTrue(deploy.prepare_state({**settings, "DECIDER_API_KEY": "b" * 32}, state))
        self.assertEqual((state / "decider-download.env").read_text(encoding="utf-8"), "")
        deploy.prepare_state({**settings, "HF_TOKEN": "hf_abcdefgh"}, state)
        self.assertEqual((state / "decider-download.env").read_text(encoding="utf-8"), "HF_TOKEN=hf_abcdefgh\n")
        for path in [state, *state.rglob("*")]:
            mode = stat.S_IMODE(path.stat().st_mode)
            self.assertEqual(mode, 0o700 if path.is_dir() else 0o600, path)

    def test_compose_serves_the_model_deploy_probes(self) -> None:
        compose = (ROOT / "gpu-host" / "compose.yml").read_text(encoding="utf-8")
        self.assertEqual(compose.count(f"- {deploy.DECIDER_REPOSITORY}\n"), 2)
        self.assertIn(f"- {deploy.DECIDER_MODEL_NAME}\n", compose)

    def test_output_goes_to_the_console_and_a_private_readable_log_file(self) -> None:
        state = self.root / "state"
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(sys, "stdout", stdout), patch.object(sys, "stderr", stderr):
            with patch.dict(os.environ, {deploy.FILE_LOGGING_VARIABLE: "true"}):
                with deploy.file_logging(state) as path:
                    deploy.LOG.info("Strands Decider is ready over TLS.")
                    deploy.LOG.error("ERROR: curl is required")
        self.assertEqual(stdout.getvalue(), "Strands Decider is ready over TLS.\n")
        self.assertEqual(stderr.getvalue(), "ERROR: curl is required\n")
        assert path is not None
        self.assertEqual(path, state / "logs" / "deploy.log")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
        lines = path.read_text(encoding="utf-8").splitlines()
        self.assertRegex(lines[0], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} [+-]\d{4} INFO    \[deploy\] Strands Decider")
        self.assertRegex(lines[1], r" ERROR   \[deploy\] curl is required$")
        self.assertEqual(len(deploy.LOG.handlers), 1)


if __name__ == "__main__":
    unittest.main()
