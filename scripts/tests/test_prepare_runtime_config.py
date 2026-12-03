from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "litellm" / "modules" / "prepare_runtime_config.py"


def load_module() -> Any:
    yaml_stub = ModuleType("yaml")
    yaml_stub.YAMLError = ValueError
    yaml_stub.safe_load = json.load
    yaml_stub.safe_dump = lambda value, stream, sort_keys=False: json.dump(
        value, stream
    )
    spec = importlib.util.spec_from_file_location("prepare_runtime_config_test", MODULE_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"could not load {MODULE_PATH}")
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"yaml": yaml_stub}), patch.object(
        sys, "path", [str(MODULE_PATH.parent), *sys.path]
    ):
        spec.loader.exec_module(module)
    return module


class PrepareRuntimeConfigTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module()

    def setUp(self) -> None:
        # Every gateway start needs a region; tests that pass their own
        # environment add it there.
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "DATA_SOVEREIGNTY_REGION": "eu",
                    "D3_DECISION_API_BASE": "https://d3-mini.example.test:8443",
                    "D3_DECISION_API_KEY": "k" * 32,
                },
            )
        )
        self.enterContext(patch("sys.stdout"))

    def write_config(self, directory: str) -> tuple[Path, Path]:
        source = Path(directory) / "config.yaml"
        destination = Path(directory) / "runtime.yaml"
        source.write_text(
            json.dumps(
                {
                    "include": ["modules/search.yaml"],
                    "litellm_settings": {
                        "callbacks": [
                            "modules.langfuse_user_attribution.proxy_handler_instance",
                            "langfuse_otel",
                        ],
                        "success_callback": ["prometheus"],
                    }
                }
            ),
            encoding="utf-8",
        )
        return source, destination

    def test_removes_only_langfuse_callbacks_when_service_is_absent(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source, destination = self.write_config(directory)
            with (
                patch.object(self.module, "langfuse_is_available", return_value=False),
                patch.object(self.module, "lens_is_available", return_value=False),
            ):
                enabled, _ = self.module.prepare_config(source, destination)

            self.assertFalse(enabled)
            config = json.loads(destination.read_text(encoding="utf-8"))
            self.assertEqual(config["include"], ["modules/search.yaml"])
            self.assertNotIn("callbacks", config["litellm_settings"])
            self.assertEqual(
                config["litellm_settings"]["success_callback"], ["prometheus"]
            )

    def test_keeps_callbacks_when_service_and_credentials_are_available(self) -> None:
        environment = {
            "LANGFUSE_PUBLIC_KEY": "pk-test",
            "LANGFUSE_SECRET_KEY": "sk-test",
            "LANGFUSE_USER_ID_SALT": "test-salt",
        }
        with tempfile.TemporaryDirectory() as directory:
            source, destination = self.write_config(directory)
            with (
                patch.object(self.module, "langfuse_is_available", return_value=True),
                patch.object(self.module, "lens_is_available", return_value=False),
                patch.dict(os.environ, environment, clear=False),
            ):
                enabled, _ = self.module.prepare_config(source, destination)

            self.assertTrue(enabled)
            config = json.loads(destination.read_text(encoding="utf-8"))
            self.assertEqual(
                config["litellm_settings"]["callbacks"],
                [
                    "modules.langfuse_user_attribution.proxy_handler_instance",
                    "langfuse_otel",
                ],
            )

    def test_fails_closed_when_langfuse_is_available_without_credentials(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source, destination = self.write_config(directory)
            with (
                patch.object(self.module, "langfuse_is_available", return_value=True),
                patch.object(self.module, "lens_is_available", return_value=False),
                patch.dict(
                    os.environ,
                    {
                        "LANGFUSE_PUBLIC_KEY": "",
                        "LANGFUSE_SECRET_KEY": "",
                        "LANGFUSE_USER_ID_SALT": "",
                    },
                    clear=False,
                ),
            ):
                with self.assertRaisesRegex(
                    ValueError, "LANGFUSE_PUBLIC_KEY"
                ):
                    self.module.prepare_config(source, destination)

            self.assertFalse(destination.exists())


    def test_d3_endpoint_accepts_https_or_the_on_host_service(self) -> None:
        for value in (
            "https://d3-mini.example.test:8443",
            "https://d3-mini.example.test:8443/",
            "https://10.0.0.5",
            "http://d3-mini:8000",
        ):
            with self.subTest(value=value):
                self.assertTrue(self.module.validate_d3_endpoint(
                    {"D3_DECISION_API_BASE": value, "D3_DECISION_API_KEY": "k" * 32}
                ))

    def test_d3_endpoint_fails_closed_before_writing_the_config(self) -> None:
        for value in (
            "http://d3-mini.example.test:8000",
            "http://d3-mini:8001",
            "http://d3-mini:8000/",
            "d3-mini:8000",
            "https://",
            "https://user:secret@d3.example.test",
            "https://d3.example.test/v1/systemone",
            "https://d3.example.test?key=value",
            "https://d3.example.test:99999",
            "https://d3.example.test:0",
            "ftp://d3.example.test",
        ):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as directory:
                source, destination = self.write_config(directory)
                with patch.dict(os.environ, {"D3_DECISION_API_BASE": value}):
                    with self.assertRaisesRegex(ValueError, "D3_DECISION_API_BASE must be"):
                        self.module.prepare_config(source, destination)
                self.assertFalse(destination.exists())

    def lens_environment(self, **overrides: str) -> dict[str, str]:
        environment = {
            "LITELLM_LENS_URL": "http://lens:4318",
            "LITELLM_LENS_PUBLIC_URL": "https://lens.example.test",
            "LITELLM_LENS_SERVICE_TOKEN": "s" * 64,
            "LENS_GATEWAY_SECRET": "g" * 64,
            "DATA_SOVEREIGNTY_REGION": "eu",
            "D3_DECISION_API_BASE": "http://d3-mini:8000",
            "D3_DECISION_API_KEY": "k" * 32,
            "UNRELATED": "kept",
        }
        environment.update(overrides)
        return environment

    def prepare_with_lens(
        self, directory: str, available: bool, environment: dict[str, str]
    ) -> tuple[tuple[bool, bool], dict[str, Any]]:
        source, destination = self.write_config(directory)
        with (
            patch.object(self.module, "langfuse_is_available", return_value=False),
            patch.object(self.module, "lens_is_available", return_value=available),
        ):
            result = self.module.prepare_config(source, destination, environment)
        return result, json.loads(destination.read_text(encoding="utf-8"))

    def prepare_with_switches(self, directory: str, running: bool, **switches: str) -> tuple[bool, bool]:
        environment = self.lens_environment(
            LANGFUSE_PUBLIC_KEY="pk", LANGFUSE_SECRET_KEY="sk", LANGFUSE_USER_ID_SALT="salt", **switches
        )
        source, destination = self.write_config(directory)
        with (
            patch.object(self.module, "langfuse_is_available", return_value=running),
            patch.object(self.module, "lens_is_available", return_value=running),
        ):
            return self.module.prepare_config(source, destination, environment)

    def test_integration_switches_override_detection(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(self.prepare_with_switches(directory, True), (True, True))
            self.assertEqual(
                self.prepare_with_switches(directory, True, LITELLM_LANGFUSE="off", LITELLM_LENS="OFF"),
                (False, False),
            )
            self.assertEqual(self.prepare_with_switches(directory, True, LITELLM_LENS="on"), (True, True))
            self.assertEqual(self.prepare_with_switches(directory, False), (False, False))

    def test_a_required_integration_must_be_running(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "LITELLM_LENS=on but Lens is not running; start the lens"):
                self.prepare_with_switches(directory, False, LITELLM_LENS="on")
            with self.assertRaisesRegex(ValueError, "LITELLM_LANGFUSE must be one of auto, on, off"):
                self.prepare_with_switches(directory, True, LITELLM_LANGFUSE="yes")

    def write_capability_config(self, directory: str) -> tuple[Path, Path]:
        root = Path(directory)
        (root / "modules" / "capabilities").mkdir(parents=True)
        (root / "modules" / "capabilities" / "cache.json").write_text("{}", encoding="utf-8")
        for name, body in {
            "embeddings": {"x-capability": {"requires": [], "env": ["EMBED_KEY"]},
                           "model_list": [{"model_name": "embed", "litellm_params": {"model": "x/embed"}}]},
            "cache": {"x-capability": {"requires": ["embeddings"], "env": []},
                      "litellm_settings": {"cache": True}},
        }.items():
            (root / "modules" / "capabilities" / f"{name}.yaml").write_text(json.dumps(body), encoding="utf-8")
        source = root / "config.yaml"
        source.write_text(json.dumps({
            "x-capabilities": ["embeddings", "cache"],
            "litellm_settings": {"success_callback": ["prometheus"]},
        }), encoding="utf-8")
        return source, root / "runtime.yaml"

    def prepare_capabilities(self, directory: str, **environment: str) -> dict[str, Any]:
        source, destination = self.write_capability_config(directory)
        with (
            patch.object(self.module, "langfuse_is_available", return_value=False),
            patch.object(self.module, "lens_is_available", return_value=False),
        ):
            self.module.prepare_config(source, destination, self.lens_environment(**environment))
        return json.loads(destination.read_text(encoding="utf-8"))

    def test_capabilities_are_merged_and_need_their_environment(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "capability embeddings needs EMBED_KEY"):
                self.prepare_capabilities(directory)
        with tempfile.TemporaryDirectory() as directory:
            config = self.prepare_capabilities(directory, EMBED_KEY="k")
        self.assertTrue(config["litellm_settings"]["cache"])
        self.assertIn("embed", [model["model_name"] for model in config["model_list"]])
        self.assertNotIn("x-capabilities", config)

    def test_gpu_host_capabilities_are_skipped_without_their_setting(self) -> None:
        def prepare(directory: str, **environment: str) -> dict[str, Any]:
            source, destination = self.write_capability_config(directory)
            path = Path(directory) / "modules" / "capabilities" / "embeddings.yaml"
            body = json.loads(path.read_text(encoding="utf-8"))
            body["x-capability"]["skip_without"] = ["EMBED_BASE"]
            body["x-capability"]["env"] = ["EMBED_BASE", "EMBED_KEY"]
            path.write_text(json.dumps(body), encoding="utf-8")
            with (
                patch.object(self.module, "langfuse_is_available", return_value=False),
                patch.object(self.module, "lens_is_available", return_value=False),
            ):
                self.module.prepare_config(source, destination, self.lens_environment(**environment))
            return json.loads(destination.read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory() as directory:
            config = prepare(directory)
        self.assertNotIn("cache", config["litellm_settings"])
        self.assertEqual(config["model_list"], [])
        with tempfile.TemporaryDirectory() as directory:
            config = prepare(directory, EMBED_BASE="https://embed.example.test", EMBED_KEY="k")
        self.assertTrue(config["litellm_settings"]["cache"])
        # Naming a skipped capability keeps it, so the missing setting fails closed.
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "capability embeddings needs EMBED_BASE, EMBED_KEY"):
                prepare(directory, LITELLM_CAPABILITIES="cache")

    def test_runs_without_d3_and_removes_its_model(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source, destination = self.write_config(directory)
            config = json.loads(source.read_text(encoding="utf-8"))
            config["model_list"] = [
                {"model_name": "d3-mini", "litellm_params": {"model": "hosted_vllm/vllm-sr/d3-mini"}},
                {"model_name": "test-model", "litellm_params": {"model": "openai/test-model"}},
            ]
            source.write_text(json.dumps(config), encoding="utf-8")
            with (
                patch.object(self.module, "langfuse_is_available", return_value=False),
                patch.object(self.module, "lens_is_available", return_value=False),
            ):
                self.module.prepare_config(source, destination, {"DATA_SOVEREIGNTY_REGION": "eu"})
                written = json.loads(destination.read_text(encoding="utf-8"))
                self.assertEqual([item["model_name"] for item in written["model_list"]], ["test-model"])
                self.module.prepare_config(source, destination, {
                    "DATA_SOVEREIGNTY_REGION": "eu",
                    "D3_DECISION_API_BASE": "http://d3-mini:8000",
                    "D3_DECISION_API_KEY": "k" * 32,
                })
                written = json.loads(destination.read_text(encoding="utf-8"))
        self.assertEqual([item["model_name"] for item in written["model_list"]], ["d3-mini", "test-model"])
        with self.assertRaisesRegex(ValueError, "D3_DECISION_API_KEY is required"):
            self.module.validate_d3_endpoint({"D3_DECISION_API_BASE": "http://d3-mini:8000"})
        self.assertFalse(self.module.validate_d3_endpoint({"D3_DECISION_API_KEY": "k" * 32}))

    def test_gpu_host_bundle_is_trusted_only_when_it_holds_certificates(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            bundle = Path(directory) / "gpu-host-ca-bundle.pem"
            remote = {"D3_DECISION_API_BASE": "https://d3-mini.example.test:8443"}
            with patch.object(self.module, "GPU_HOST_CA_PATH", str(bundle)):
                bundle.write_text("-----BEGIN CERTIFICATE-----\nAA==\n-----END CERTIFICATE-----\n", encoding="utf-8")
                environment = {"SSL_CERT_FILE": str(bundle), **remote}
                self.assertTrue(self.module.gpu_host_trust(environment))
                self.assertEqual(environment["SSL_CERT_FILE"], str(bundle))

                # The placeholder Compose mounts when GPU_HOST_CA_BUNDLE is empty.
                bundle.write_text((ROOT / "litellm" / "no-gpu-host-ca-bundle.pem").read_text(encoding="utf-8"),
                                  encoding="utf-8")
                for d3 in ({}, {"D3_DECISION_API_BASE": "http://d3-mini:8000"}):
                    with self.subTest(d3=d3):
                        environment = {"SSL_CERT_FILE": str(bundle), **d3}
                        self.assertFalse(self.module.gpu_host_trust(environment))
                        self.assertNotIn("SSL_CERT_FILE", environment)
                for settings in (remote, {"BGE_M3_API_BASE": "https://bge-m3.example.test:9443/v1"}):
                    with self.subTest(settings=settings), self.assertRaisesRegex(ValueError, "gpu-host-ca-bundle"):
                        self.module.gpu_host_trust({"SSL_CERT_FILE": str(bundle), **settings})

                # Docker creates a directory when the configured file is missing.
                bundle.unlink()
                bundle.mkdir()
                environment = {"SSL_CERT_FILE": str(bundle)}
                self.assertFalse(self.module.gpu_host_trust(environment))
                self.assertNotIn("SSL_CERT_FILE", environment)
        self.assertFalse(self.module.gpu_host_trust({}))

    def test_capabilities_can_be_narrowed_but_not_extended(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config = self.prepare_capabilities(directory, LITELLM_CAPABILITIES="none")
        self.assertNotIn("cache", config["litellm_settings"])
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "may only narrow.*not declared: vector-store"):
                self.prepare_capabilities(directory, EMBED_KEY="k", LITELLM_CAPABILITIES="cache,vector-store")

    def test_strips_lens_connection_when_service_is_absent(self) -> None:
        environment = self.lens_environment()
        with tempfile.TemporaryDirectory() as directory:
            (_, lens_enabled), config = self.prepare_with_lens(directory, False, environment)

        self.assertFalse(lens_enabled)
        self.assertNotIn("general_settings", config)
        self.assertEqual(
            environment,
            {
                "DATA_SOVEREIGNTY_REGION": "eu",
                "D3_DECISION_API_BASE": "http://d3-mini:8000",
                "D3_DECISION_API_KEY": "k" * 32,
                "UNRELATED": "kept",
            },
        )

    def test_removes_configured_lens_store_when_service_is_absent(self) -> None:
        environment = self.lens_environment()
        with tempfile.TemporaryDirectory() as directory:
            source, destination = self.write_config(directory)
            config = json.loads(source.read_text(encoding="utf-8"))
            config["general_settings"] = {
                "master_key": "os.environ/LITELLM_MASTER_KEY",
                "tracing": {"store": {"type": "lens"}},
            }
            source.write_text(json.dumps(config), encoding="utf-8")
            with (
                patch.object(self.module, "langfuse_is_available", return_value=False),
                patch.object(self.module, "lens_is_available", return_value=False),
            ):
                self.module.prepare_config(source, destination, environment)
            written = json.loads(destination.read_text(encoding="utf-8"))

        self.assertEqual(
            written["general_settings"], {"master_key": "os.environ/LITELLM_MASTER_KEY"}
        )

    def test_enables_lens_store_and_keeps_connection_when_service_runs(self) -> None:
        environment = self.lens_environment()
        with tempfile.TemporaryDirectory() as directory:
            (_, lens_enabled), config = self.prepare_with_lens(directory, True, environment)

        self.assertTrue(lens_enabled)
        self.assertEqual(config["general_settings"]["tracing"], {"store": {"type": "lens"}})
        self.assertEqual(environment, self.lens_environment())

    def test_fails_closed_when_lens_runs_with_invalid_connection(self) -> None:
        invalid = (
            ({"LITELLM_LENS_SERVICE_TOKEN": ""}, "LITELLM_LENS_SERVICE_TOKEN"),
            ({"LENS_GATEWAY_SECRET": "short"}, "LENS_GATEWAY_SECRET must contain"),
            ({"LENS_GATEWAY_SECRET": "x" * 513}, "LENS_GATEWAY_SECRET must contain"),
            ({"LENS_GATEWAY_SECRET": "s" * 64}, "must be different secrets"),
            ({"LITELLM_LENS_PUBLIC_URL": "https://"}, "LENS_HOST"),
            ({"LITELLM_LENS_URL": "lens:4318"}, "LITELLM_LENS_URL"),
        )
        for overrides, message in invalid:
            with self.subTest(overrides=overrides), tempfile.TemporaryDirectory() as directory:
                source, destination = self.write_config(directory)
                with (
                    patch.object(self.module, "langfuse_is_available", return_value=False),
                    patch.object(self.module, "lens_is_available", return_value=True),
                ):
                    with self.assertRaisesRegex(ValueError, message):
                        self.module.prepare_config(
                            source, destination, self.lens_environment(**overrides)
                        )
                self.assertFalse(destination.exists())

    def test_launcher_execs_command_without_lens_variables(self) -> None:
        environment = self.lens_environment(LANGFUSE_PUBLIC_KEY="")
        with tempfile.TemporaryDirectory() as directory:
            source, destination = self.write_config(directory)
            with (
                patch.object(self.module, "langfuse_is_available", return_value=False),
                patch.object(self.module, "lens_is_available", return_value=False),
                patch.dict(os.environ, environment, clear=True),
                patch.object(self.module.os, "execvpe") as execvpe,
                patch("sys.stdout"),
            ):
                status = self.module.main(
                    [str(source), str(destination), "--", "/app/entrypoint.sh", "--port=4000"]
                )

        self.assertEqual(status, 0)
        program, argv, launched_environment = execvpe.call_args.args
        self.assertEqual(program, "/app/entrypoint.sh")
        self.assertEqual(argv, ["/app/entrypoint.sh", "--port=4000"])
        self.assertFalse(set(self.module.LENS_ENV) & set(launched_environment))
        self.assertEqual(launched_environment["UNRELATED"], "kept")

    def test_traces_always_go_to_the_default_alloy(self) -> None:
        environment = self.lens_environment(OTEL_ENDPOINT="http://alloy:4317")
        with tempfile.TemporaryDirectory() as directory:
            self.prepare_with_lens(directory, False, environment)
        self.assertEqual(environment["OTEL_ENDPOINT"], "http://alloy:4317")

    def test_launcher_does_not_start_command_when_preparation_fails(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source, destination = self.write_config(directory)
            with (
                patch.object(self.module, "langfuse_is_available", return_value=False),
                patch.object(self.module, "lens_is_available", return_value=True),
                patch.dict(os.environ, {}, clear=True),
                patch.object(self.module.os, "execvpe") as execvpe,
                patch("sys.stderr"),
            ):
                status = self.module.main([str(source), str(destination), "--", "/bin/true"])

        self.assertEqual(status, 1)
        execvpe.assert_not_called()

    def test_launcher_rejects_malformed_arguments(self) -> None:
        for arguments in ([], ["only-source"], ["a", "b", "c"], ["a", "b", "--"]):
            with self.subTest(arguments=arguments), patch("sys.stderr"):
                self.assertEqual(self.module.main(arguments), 64)


if __name__ == "__main__":
    unittest.main()
