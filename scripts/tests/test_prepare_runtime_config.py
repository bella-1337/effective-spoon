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
                    "STRANDS_DECIDER_API_BASE": "https://decider.example.test:8443",
                    "STRANDS_DECIDER_API_KEY": "k" * 32,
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
                        "success_callback": ["prometheus"],
                    }
                }
            ),
            encoding="utf-8",
        )
        return source, destination

    def test_decider_endpoint_accepts_only_https(self) -> None:
        for value in (
            "https://decider.example.test:8443",
            "https://decider.example.test:8443/",
            "https://10.0.0.5",
        ):
            with self.subTest(value=value):
                self.assertTrue(self.module.validate_decider_endpoint(
                    {"STRANDS_DECIDER_API_BASE": value, "STRANDS_DECIDER_API_KEY": "k" * 32}
                ))

    def test_decider_endpoint_fails_closed_before_writing_the_config(self) -> None:
        for value in (
            "http://decider.example.test:8000",
            # The on-host d3 profile is gone; its address is no longer accepted.
            "http://d3-mini:8000",
            "decider:8000",
            "https://",
            "https://user:secret@decider.example.test",
            "https://decider.example.test/v1/systemone",
            "https://decider.example.test?key=value",
            "https://decider.example.test:99999",
            "https://decider.example.test:0",
            "ftp://decider.example.test",
        ):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as directory:
                source, destination = self.write_config(directory)
                with patch.dict(os.environ, {"STRANDS_DECIDER_API_BASE": value}):
                    with self.assertRaisesRegex(ValueError, "STRANDS_DECIDER_API_BASE must be"):
                        self.module.prepare_config(source, destination)
                self.assertFalse(destination.exists())

    def test_leftover_d3_setting_stops_the_gateway(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source, destination = self.write_config(directory)
            with patch.dict(os.environ, {"D3_DECISION_API_BASE": "https://d3-mini.example.test:8443"}):
                with self.assertRaisesRegex(ValueError, "D3-mini was removed.*STRANDS_DECIDER_API_BASE"):
                    self.module.prepare_config(source, destination)
            self.assertFalse(destination.exists())

    def test_bge_m3_endpoint_accepts_only_the_on_host_profile(self) -> None:
        self.assertFalse(self.module.validate_bge_m3_endpoint({}))
        self.assertTrue(self.module.validate_bge_m3_endpoint(
            {"BGE_M3_API_BASE": "http://bge-m3:8080/v1", "BGE_M3_API_KEY": "k" * 32}
        ))
        with self.assertRaisesRegex(ValueError, "BGE_M3_API_KEY is required"):
            self.module.validate_bge_m3_endpoint({"BGE_M3_API_BASE": "http://bge-m3:8080/v1"})
        for value in (
            "https://bge-m3.example.test:9443/v1",
            "http://bge-m3:8080",
            "http://bge-m3:8080/v1/",
            "http://bge-m3.example.test:8080/v1",
        ):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as directory:
                source, destination = self.write_config(directory)
                with patch.dict(os.environ, {"BGE_M3_API_BASE": value, "BGE_M3_API_KEY": "k" * 32}):
                    with self.assertRaisesRegex(ValueError, "BGE_M3_API_BASE must be http://bge-m3:8080/v1"):
                        self.module.prepare_config(source, destination)
                self.assertFalse(destination.exists())

    def lens_environment(self, **overrides: str) -> dict[str, str]:
        environment = {
            "LITELLM_LENS_URL": "http://lens:4318",
            "LITELLM_LENS_PUBLIC_URL": "https://lens.example.test",
            "LITELLM_LENS_SERVICE_TOKEN": "s" * 64,
            "LENS_GATEWAY_SECRET": "g" * 64,
            "DATA_SOVEREIGNTY_REGION": "eu",
            "STRANDS_DECIDER_API_BASE": "https://decider.example.test:8443",
            "STRANDS_DECIDER_API_KEY": "k" * 32,
            "UNRELATED": "kept",
        }
        environment.update(overrides)
        return environment

    def prepare_with_lens(
        self, directory: str, available: bool, environment: dict[str, str]
    ) -> tuple[bool, dict[str, Any]]:
        source, destination = self.write_config(directory)
        with (
            patch.object(self.module, "lens_is_available", return_value=available),
        ):
            result = self.module.prepare_config(source, destination, environment)
        return result, json.loads(destination.read_text(encoding="utf-8"))

    def prepare_with_switches(self, directory: str, running: bool, **switches: str) -> bool:
        environment = self.lens_environment(**switches)
        source, destination = self.write_config(directory)
        with (
            patch.object(self.module, "lens_is_available", return_value=running),
        ):
            return self.module.prepare_config(source, destination, environment)

    def test_integration_switches_override_detection(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            self.assertTrue(self.prepare_with_switches(directory, True))
            self.assertFalse(self.prepare_with_switches(directory, True, LITELLM_LENS="OFF"))
            self.assertTrue(self.prepare_with_switches(directory, True, LITELLM_LENS="on"))
            self.assertFalse(self.prepare_with_switches(directory, False))

    def test_browser_tools_follow_their_switch(self) -> None:
        for running, switch, expected in (
            (True, "auto", True), (True, "off", False), (False, "auto", False), (True, "on", True)
        ):
            with self.subTest(running=running, switch=switch), tempfile.TemporaryDirectory() as directory:
                source, destination = self.write_config(directory)
                with (
                    patch.object(self.module, "lens_is_available", return_value=False),
                    patch.object(self.module, "browser_is_available", return_value=running),
                ):
                    self.module.prepare_config(source, destination, self.lens_environment(LITELLM_BROWSER=switch))
                servers = json.loads(destination.read_text(encoding="utf-8")).get("mcp_servers", {})
                self.assertEqual("browser" in servers, expected)
                if expected:
                    self.assertEqual(servers["browser"]["allowed_tools"], ["read_page", "extract_links"])

    def test_a_required_integration_must_be_running(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "LITELLM_LENS=on but Lens is not running; start the lens"):
                self.prepare_with_switches(directory, False, LITELLM_LENS="on")
            with self.assertRaisesRegex(ValueError, "LITELLM_LENS must be one of auto, on, off"):
                self.prepare_with_switches(directory, True, LITELLM_LENS="yes")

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

    def test_runs_without_the_decider_and_removes_its_model(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source, destination = self.write_config(directory)
            config = json.loads(source.read_text(encoding="utf-8"))
            config["model_list"] = [
                {"model_name": "strands-decider", "litellm_params": {"model": "strands_decider/strands-decider-E4B-gemma4-v2-2611"}},
                {"model_name": "test-model", "litellm_params": {"model": "openai/test-model"}},
            ]
            source.write_text(json.dumps(config), encoding="utf-8")
            with (
                patch.object(self.module, "lens_is_available", return_value=False),
            ):
                self.module.prepare_config(source, destination, {"DATA_SOVEREIGNTY_REGION": "eu"})
                written = json.loads(destination.read_text(encoding="utf-8"))
                self.assertEqual([item["model_name"] for item in written["model_list"]], ["test-model"])
                self.module.prepare_config(source, destination, {
                    "DATA_SOVEREIGNTY_REGION": "eu",
                    "STRANDS_DECIDER_API_BASE": "https://decider.example.test:8443",
                    "STRANDS_DECIDER_API_KEY": "k" * 32,
                })
                written = json.loads(destination.read_text(encoding="utf-8"))
        self.assertEqual([item["model_name"] for item in written["model_list"]], ["strands-decider", "test-model"])
        with self.assertRaisesRegex(ValueError, "STRANDS_DECIDER_API_KEY is required"):
            self.module.validate_decider_endpoint({"STRANDS_DECIDER_API_BASE": "https://decider.example.test:8443"})
        self.assertFalse(self.module.validate_decider_endpoint({"STRANDS_DECIDER_API_KEY": "k" * 32}))

    def test_gpu_host_bundle_is_trusted_only_when_it_holds_certificates(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            bundle = Path(directory) / "gpu-host-ca-bundle.pem"
            remote = {"STRANDS_DECIDER_API_BASE": "https://decider.example.test:8443"}
            with patch.object(self.module, "GPU_HOST_CA_PATH", str(bundle)):
                bundle.write_text("-----BEGIN CERTIFICATE-----\nAA==\n-----END CERTIFICATE-----\n", encoding="utf-8")
                environment = {"SSL_CERT_FILE": str(bundle), **remote}
                self.assertTrue(self.module.gpu_host_trust(environment))
                self.assertEqual(environment["SSL_CERT_FILE"], str(bundle))

                # The placeholder Compose mounts when GPU_HOST_CA_BUNDLE is empty.
                bundle.write_text((ROOT / "litellm" / "no-gpu-host-ca-bundle.pem").read_text(encoding="utf-8"),
                                  encoding="utf-8")
                # The on-host BGE-M3 is plain HTTP and needs no GPU host CA.
                for local in ({}, {"BGE_M3_API_BASE": "http://bge-m3:8080/v1"}):
                    with self.subTest(local=local):
                        environment = {"SSL_CERT_FILE": str(bundle), **local}
                        self.assertFalse(self.module.gpu_host_trust(environment))
                        self.assertNotIn("SSL_CERT_FILE", environment)
                with self.assertRaisesRegex(ValueError, "generate gpu-ca-bundle"):
                    self.module.gpu_host_trust({"SSL_CERT_FILE": str(bundle), **remote})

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
            lens_enabled, config = self.prepare_with_lens(directory, False, environment)

        self.assertFalse(lens_enabled)
        self.assertNotIn("general_settings", config)
        self.assertEqual(
            environment,
            {
                "DATA_SOVEREIGNTY_REGION": "eu",
                "STRANDS_DECIDER_API_BASE": "https://decider.example.test:8443",
                "STRANDS_DECIDER_API_KEY": "k" * 32,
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
            lens_enabled, config = self.prepare_with_lens(directory, True, environment)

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
                    patch.object(self.module, "lens_is_available", return_value=True),
                ):
                    with self.assertRaisesRegex(ValueError, message):
                        self.module.prepare_config(
                            source, destination, self.lens_environment(**overrides)
                        )
                self.assertFalse(destination.exists())

    def test_launcher_execs_command_without_lens_variables(self) -> None:
        environment = self.lens_environment()
        with tempfile.TemporaryDirectory() as directory:
            source, destination = self.write_config(directory)
            with (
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

    ENTRA = {
        "ENTRA_JWT_AUDIENCE": "33333333-3333-3333-3333-333333333333",
        "ENTRA_JWT_TENANT_ID": "11111111-1111-1111-1111-111111111111",
        "LITELLM_LICENSE": "placeholder",
    }

    def test_entra_tokens_are_scoped_to_the_tenant_and_audience(self) -> None:
        mappings = [
            {"header_name": "X-OpenWebUI-User-Id", "litellm_user_role": "internal_user"},
            {"header_name": "X-OpenWebUI-User-Email", "litellm_user_role": "customer"},
        ]
        config: dict[str, Any] = {"general_settings": {"user_header_mappings": mappings}}
        environ = dict(self.ENTRA)
        self.assertTrue(self.module.with_entra_jwt(config, environ))
        authority = f"https://login.microsoftonline.com/{self.ENTRA['ENTRA_JWT_TENANT_ID']}"
        self.assertEqual(environ["JWT_PUBLIC_KEY_URL"], f"{authority}/discovery/v2.0/keys")
        self.assertEqual(environ["JWT_ISSUER"], f"{authority}/v2.0")
        self.assertEqual(environ["JWT_AUDIENCE"], self.ENTRA["ENTRA_JWT_AUDIENCE"])
        settings = config["general_settings"]
        self.assertIs(settings["enable_jwt_auth"], True)
        self.assertEqual(settings["litellm_jwtauth"]["user_id_jwt_field"], "oid")
        # A person's own key, else their teams in LiteLLM, else nothing.
        jwt_settings = settings["litellm_jwtauth"]
        self.assertEqual(jwt_settings["virtual_key_claim_field"], "email")
        self.assertEqual(jwt_settings["unregistered_jwt_client_behavior"], "fallback_team_mapping")
        self.assertIs(jwt_settings["fallback_to_db_teams"], True)
        self.assertIs(jwt_settings["enforce_team_based_model_access"], True)
        # Nothing in the token may grant access.
        self.assertEqual({name for name in jwt_settings if name.endswith("_jwt_field")},
                         {"user_id_jwt_field", "user_email_jwt_field"})
        # LiteLLM's default would make a token claiming it a proxy administrator.
        second: dict[str, Any] = {}
        self.module.with_entra_jwt(second, dict(self.ENTRA))
        admin_scope = jwt_settings["admin_jwt_scope"]
        self.assertGreaterEqual(len(admin_scope), 40)
        self.assertNotEqual(admin_scope, second["general_settings"]["litellm_jwtauth"]["admin_jwt_scope"])
        defaults = config["litellm_settings"]
        self.assertEqual(defaults["default_team_params"]["models"], ["no-default-models"])
        self.assertEqual(defaults["default_internal_user_params"],
                         {"user_role": "internal_user_viewer", "models": ["no-default-models"]})
        self.assertEqual(defaults["key_generation_settings"]["personal_key_generation"],
                         {"allowed_user_roles": ["proxy_admin"]})
        # The header would replace the token's user, and with it the budget.
        self.assertEqual(settings["user_header_mappings"], mappings[1:])

    def test_entra_tokens_are_off_without_an_audience(self) -> None:
        config: dict[str, Any] = {"general_settings": {}}
        environ = {**self.ENTRA, "ENTRA_JWT_AUDIENCE": "", "JWT_PUBLIC_KEY_URL": "https://stray.example.test"}
        self.assertFalse(self.module.with_entra_jwt(config, environ))
        self.assertEqual(config, {"general_settings": {}})
        self.assertNotIn("JWT_PUBLIC_KEY_URL", environ)

    def test_the_licence_can_be_added_last(self) -> None:
        config: dict[str, Any] = {}
        environ = {**self.ENTRA, "LITELLM_LICENSE": " "}
        self.assertTrue(self.module.with_entra_jwt(config, environ))
        self.assertNotIn("LITELLM_LICENSE", environ)
        # Never half on: the checks are in place before the licence arrives.
        self.assertIn("JWT_AUDIENCE", environ)
        self.assertIs(config["general_settings"]["litellm_jwtauth"]["enforce_team_based_model_access"], True)
        self.assertIn("until LITELLM_LICENSE is set", self.module.entra_jwt_status(True, environ))

    def test_incomplete_entra_token_settings_stop_the_gateway(self) -> None:
        for name, value in (
            ("ENTRA_JWT_AUDIENCE", "my-api"),
            ("ENTRA_JWT_TENANT_ID", "common"),
            ("ENTRA_JWT_TENANT_ID", self.module.PERSONAL_ACCOUNTS_TENANT),
        ):
            with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                self.module.with_entra_jwt({}, {**self.ENTRA, name: value})

    SSO = {
        "MICROSOFT_CLIENT_ID": "44444444-4444-4444-4444-444444444444",
        "MICROSOFT_CLIENT_SECRET": "Abc8Q~x.y_z-0123456789",
        "MICROSOFT_TENANT": "11111111-1111-1111-1111-111111111111",
        "MICROSOFT_USER_EMAIL_ATTRIBUTE": "",
    }

    def test_entra_sign_in_leaves_keys_to_administrators(self) -> None:
        config: dict[str, Any] = {"litellm_settings": {"default_internal_user_params": {"user_role": "internal_user", "max_budget": 50}}}
        environ = dict(self.SSO)
        self.assertTrue(self.module.with_entra_sso(config, environ))
        settings = config["litellm_settings"]
        self.assertEqual(settings["default_internal_user_params"], {"user_role": "internal_user_viewer", "models": ["no-default-models"], "max_budget": 50})
        self.assertEqual(settings["key_generation_settings"]["personal_key_generation"]["allowed_user_roles"], ["proxy_admin"])
        self.assertEqual(settings["key_generation_settings"]["team_key_generation"]["allowed_team_member_roles"], [])
        self.assertEqual(environ["MICROSOFT_USER_EMAIL_ATTRIBUTE"], "userPrincipalName")

    def test_entra_sign_in_is_off_when_empty(self) -> None:
        config: dict[str, Any] = {}
        environ = {name: "" for name in self.SSO} | {"MICROSOFT_USER_EMAIL_ATTRIBUTE": "mail"}
        self.assertFalse(self.module.with_entra_sso(config, environ))
        # LiteLLM treats an empty client ID as configured sign-in.
        self.assertEqual((config, environ), ({}, {}))

    def test_bad_entra_sign_in_settings_stop_the_gateway(self) -> None:
        for name, value in (
            ("MICROSOFT_CLIENT_SECRET", ""),
            ("MICROSOFT_CLIENT_SECRET", "has space"),
            ("MICROSOFT_CLIENT_ID", "litellm"),
            ("MICROSOFT_TENANT", "common"),
            ("MICROSOFT_TENANT", self.module.PERSONAL_ACCOUNTS_TENANT),
            ("MICROSOFT_USER_EMAIL_ATTRIBUTE", "displayName"),
            ("ENTRA_JWT_AUDIENCE", self.SSO["MICROSOFT_CLIENT_ID"]),
        ):
            with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                self.module.with_entra_sso({}, {**self.SSO, name: value})



class SecretFileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module()

    def setUp(self) -> None:
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name, value in {"LITELLM_MASTER_KEY": "sk-file\n", "PG_PASSWORD": "p@ss/1", "AZURE_OPENAI_API_KEY": ""}.items():
            (self.directory / name).write_text(value, encoding="utf-8")

    def test_files_become_variables_and_complete_the_database_url(self) -> None:
        environ = {"GATEWAY_SECRETS_DIR": str(self.directory), "DATABASE_URL": "postgresql://litellm@postgres:5432/db"}
        self.module.load_secret_files(environ)
        self.assertEqual(environ["LITELLM_MASTER_KEY"], "sk-file")
        self.assertEqual(environ["AZURE_OPENAI_API_KEY"], "")
        self.assertEqual(environ["DATABASE_URL"], "postgresql://litellm:p%40ss%2F1@postgres:5432/db")
        self.assertNotIn("PG_PASSWORD", environ)

    def test_nothing_changes_without_the_setting(self) -> None:
        environ = {"LITELLM_MASTER_KEY": "sk-env"}
        self.module.load_secret_files(environ)
        self.assertEqual(environ, {"LITELLM_MASTER_KEY": "sk-env"})

    def test_empty_required_files_stop_the_gateway(self) -> None:
        (self.directory / "LITELLM_MASTER_KEY").write_text("\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "LITELLM_MASTER_KEY") as raised:
            self.module.load_secret_files({"GATEWAY_SECRETS_DIR": str(self.directory)})
        self.assertNotIn("p@ss", str(raised.exception))

    def test_a_url_with_its_own_password_is_refused_without_showing_it(self) -> None:
        environ = {"GATEWAY_SECRETS_DIR": str(self.directory), "DATABASE_URL": "postgresql://u:hidden@postgres/db"}
        with self.assertRaisesRegex(ValueError, "no password") as raised:
            self.module.load_secret_files(environ)
        self.assertNotIn("hidden", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
