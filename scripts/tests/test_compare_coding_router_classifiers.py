from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

from maintenance_common import ScriptError  # noqa: E402

EXAMPLE = SCRIPTS / "tests" / "fixtures" / "coding-router-eval.example.jsonl"
KEY = "k" * 64
MODEL = "strands-decider-E4B-gemma4-v2-2611"
URL = "https://decider.example.com:8443"
PEM = "-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n"


def contains(command: list[str], expected: list[str]) -> bool:
    return any(command[index : index + len(expected)] == expected for index in range(len(command)))


def load_script() -> ModuleType:
    path = SCRIPTS / "commands" / "compare_coding_router_classifiers.py"
    spec = importlib.util.spec_from_file_location("compare_coding_router_classifiers", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"could not load {path}")
    module = importlib.util.module_from_spec(spec)
    # Dataclasses resolve their annotations through sys.modules.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class CompareClassifiersTests(unittest.TestCase):
    def setUp(self) -> None:
        self.module = load_script()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def prompts(self, lines: list[Any], mode: int = 0o600) -> Path:
        path = self.directory / "prompts.jsonl"
        path.write_text(
            "".join((line if isinstance(line, str) else json.dumps(line)) + "\n" for line in lines),
            encoding="utf-8",
        )
        path.chmod(mode)
        return path

    def test_reads_the_example_file(self) -> None:
        path = self.prompts(EXAMPLE.read_text(encoding="utf-8").splitlines())

        cases = self.module.read_cases(path)

        self.assertEqual([case.id for case in cases][:2], ["greeting", "rename-variable"])
        self.assertEqual(cases[1].acceptable, frozenset({"MEDIUM"}))
        self.assertEqual(cases[3].system_prompt, "You are a coding agent working in a Python repository.")

    def test_refuses_a_readable_or_linked_prompt_file(self) -> None:
        readable = self.prompts([{"prompt": "hi", "expected_tier": "SIMPLE"}], mode=0o644)
        with self.assertRaisesRegex(ScriptError, "chmod 600"):
            self.module.read_cases(readable)
        link = self.directory / "link.jsonl"
        readable.chmod(0o600)
        link.symlink_to(readable)
        with self.assertRaisesRegex(ScriptError, "symbolic link"):
            self.module.read_cases(link)

    def test_refuses_invalid_records(self) -> None:
        cases = (
            (["not json"], "not a JSON object"),
            ([[1, 2]], "not a JSON object"),
            ([{"prompt": "hi", "expected_tier": "EASY"}], "expected_tier"),
            ([{"prompt": " ", "expected_tier": "SIMPLE"}], "prompt must be"),
            ([{"prompt": "hi", "expected_tier": "SIMPLE", "label": "x"}], "unknown fields"),
            ([{"prompt": "hi", "expected_tier": "SIMPLE", "acceptable_tiers": "MEDIUM"}], "acceptable_tiers"),
            ([{"id": "a b", "prompt": "hi", "expected_tier": "SIMPLE"}], "id must be"),
            (
                [{"id": "a", "prompt": "hi", "expected_tier": "SIMPLE"}] * 2,
                "duplicate id",
            ),
            ([""], "no prompts"),
        )
        for lines, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ScriptError, message):
                self.module.read_cases(self.prompts(lines))

    def test_parses_decider_endpoints(self) -> None:
        endpoint = self.module.parse_decider(f"strands-decider={MODEL}@{URL}/")

        self.assertEqual(
            (endpoint.name, endpoint.model, endpoint.api_base),
            ("strands-decider", MODEL, URL),
        )
        local = self.module.parse_decider(f"local={MODEL}@http://decider:8000")
        self.assertEqual(local.api_base, "http://decider:8000")
        for value in (
            "strands-decider",
            f"heuristic={MODEL}@{URL}",
            f"decider={MODEL}@https://user:secret@decider.example.com:8443",
            f"decider={MODEL}@{URL}/v1/systemone",
            f"decider={MODEL}@{URL}?key=x",
            f"decider={MODEL}@ftp://decider.example.com",
            f"decider={MODEL}@https://decider.example.com:99999",
            f"decider=@{URL}",
        ):
            with self.subTest(value=value), self.assertRaisesRegex(ScriptError, "--decider"):
                self.module.parse_decider(value)

    def test_the_d3_option_is_gone(self) -> None:
        prompts = self.prompts([{"prompt": "hi", "expected_tier": "SIMPLE"}])
        with self.assertRaisesRegex(ScriptError, "usage"):
            self.module.main(["--prompts", str(prompts), "--d3", f"d3={MODEL}@{URL}"])
        self.assertFalse(hasattr(self.module, "parse_d3"))

    def test_help_names_the_decider_options(self) -> None:
        for option in ("--decider NAME=MODEL@URL", "--ca-bundle FILE", "STRANDS_DECIDER_API_KEY", "GPU_HOST_CA_BUNDLE"):
            self.assertIn(option, self.module.USAGE)
        for stale in ("--d3", "d3-local", "D3_DECISION"):
            self.assertNotIn(stale, self.module.USAGE)

    def test_scores_tiers_fallbacks_and_latency(self) -> None:
        cases = self.module.read_cases(
            self.prompts(
                [
                    {"id": "a", "prompt": "x", "expected_tier": "SIMPLE"},
                    {"id": "b", "prompt": "x", "expected_tier": "COMPLEX", "acceptable_tiers": ["REASONING"]},
                    {"id": "c", "prompt": "x", "expected_tier": "REASONING"},
                    {"id": "d", "prompt": "x", "expected_tier": "MEDIUM"},
                ]
            )
        )
        answer = "jev_classifier"
        results = [
            {"id": "a", "classifier": "heuristic", "tier": "SIMPLE", "cause": "heuristic_scorer"},
            {"id": "b", "classifier": "heuristic", "tier": "MEDIUM", "cause": "heuristic_scorer"},
            {"id": "c", "classifier": "heuristic", "tier": "SIMPLE", "cause": "heuristic_scorer"},
            {"id": "d", "classifier": "heuristic", "tier": "COMPLEX", "cause": "heuristic_scorer"},
            {"id": "a", "classifier": "decider", "tier": "SIMPLE", "cause": answer, "latency_ms": 10},
            {"id": "b", "classifier": "decider", "tier": "REASONING", "cause": answer, "latency_ms": 30},
            {"id": "c", "classifier": "decider", "tier": "SIMPLE", "cause": "heuristic_scorer",
             "fallback_reason": "timeout", "latency_ms": 3000},
            {"id": "d", "classifier": "decider", "tier": None, "cause": None, "error": "RuntimeError",
             "latency_ms": 1},
        ]

        heuristic, _, decider = self.module.summarise(cases, results, ["decider"])

        self.assertEqual(
            (heuristic["exact"], heuristic["acceptable"], heuristic["under_routed"], heuristic["over_routed"]),
            (1, 1, 2, 1),
        )
        self.assertEqual(heuristic["confusion"]["COMPLEX"], {"MEDIUM": 1})
        self.assertEqual(
            (decider["exact"], decider["acceptable"], decider["under_routed"], decider["errors"]),
            (1, 2, 1, 1),
        )
        self.assertEqual((decider["decider_answered"], decider["decider_answered_exact"]), (2, 1))
        self.assertEqual(decider["fallbacks"], {"timeout": 1})
        self.assertEqual((decider["latency_ms_p50"], decider["latency_ms_p95"]), (10.0, 30.0))
        self.assertEqual(decider["confusion"]["MEDIUM"], {"none": 1})
        lines = self.module.summary_lines([heuristic, decider])
        self.assertTrue(any(line.startswith("decider: Decider answered 2/4") for line in lines), lines)

    def test_runs_the_classifiers_in_a_locked_down_container(self) -> None:
        cases = self.module.read_cases(
            self.prompts([{"id": "a", "prompt": "secret prompt text", "expected_tier": "SIMPLE"}])
        )
        endpoint = self.module.parse_decider(f"strands-decider={MODEL}@{URL}")
        output = {"litellm_version": "1", "results": []}
        completed = subprocess.CompletedProcess([], 0, stdout=json.dumps(output), stderr="")
        with (
            patch.object(self.module, "env_or_dotenv", return_value=KEY),
            patch.object(self.module.subprocess, "run", return_value=completed) as run,
        ):
            result = self.module.run_classifiers(cases, [endpoint], 3000, "image@sha256:x", "net", False)

        self.assertEqual(result, output)
        command = run.call_args.args[0]
        for expected in (
            ["--network", "net"],
            ["--read-only"],
            ["--cap-drop", "ALL"],
            ["--security-opt", "no-new-privileges"],
            ["--user", "65534:65534"],
            ["--env", "STRANDS_DECIDER_API_KEY"],
        ):
            self.assertTrue(contains(command, expected), (expected, command))
        self.assertNotIn(KEY, " ".join(command))
        self.assertNotIn("SSL_CERT_FILE", " ".join(command))
        self.assertEqual(run.call_args.kwargs["env"]["STRANDS_DECIDER_API_KEY"], KEY)
        self.assertIs(run.call_args.kwargs["shell"], False)
        self.assertIn("secret prompt text", run.call_args.kwargs["input"])
        request = json.loads(run.call_args.kwargs["input"])
        self.assertEqual(request["decider"], [{"name": "strands-decider", "model": MODEL, "api_base": URL}])
        self.assertNotIn(KEY, run.call_args.kwargs["input"])

    def test_requires_the_decider_key(self) -> None:
        cases = self.module.read_cases(self.prompts([{"prompt": "hi", "expected_tier": "SIMPLE"}]))
        endpoint = self.module.parse_decider(f"strands-decider={MODEL}@{URL}")
        with (
            patch.object(self.module, "env_or_dotenv", return_value=""),
            patch.object(self.module.subprocess, "run") as run,
            self.assertRaisesRegex(ScriptError, "STRANDS_DECIDER_API_KEY is not set"),
        ):
            self.module.run_classifiers(cases, [endpoint], 3000, "image", None, False)
        run.assert_not_called()

    def test_without_a_decider_the_key_stays_out_of_the_container(self) -> None:
        cases = self.module.read_cases(self.prompts([{"prompt": "hi", "expected_tier": "SIMPLE"}]))
        completed = subprocess.CompletedProcess([], 0, stdout=json.dumps({"results": []}), stderr="")
        with (
            patch.dict(os.environ, {"STRANDS_DECIDER_API_KEY": KEY}),
            patch.object(self.module.subprocess, "run", return_value=completed) as run,
        ):
            self.module.run_classifiers(cases, [], 3000, "image", "none", False)
        self.assertNotIn("STRANDS_DECIDER_API_KEY", run.call_args.args[0])
        self.assertNotIn("STRANDS_DECIDER_API_KEY", run.call_args.kwargs["env"])

    def test_mounts_the_ca_bundle_read_only_with_ssl_cert_file(self) -> None:
        cases = self.module.read_cases(self.prompts([{"prompt": "hi", "expected_tier": "SIMPLE"}]))
        endpoint = self.module.parse_decider(f"strands-decider={MODEL}@{URL}")
        bundle = self.directory / "gpu-host-ca-bundle.pem"
        bundle.write_text(PEM, encoding="utf-8")
        completed = subprocess.CompletedProcess([], 0, stdout=json.dumps({"results": []}), stderr="")
        with (
            patch.object(self.module, "env_or_dotenv", return_value=KEY),
            patch.object(self.module.subprocess, "run", return_value=completed) as run,
        ):
            self.module.run_classifiers(cases, [endpoint], 3000, "image", None, False, bundle)
        command = run.call_args.args[0]
        self.assertTrue(
            contains(command, ["--volume", f"{bundle}:/etc/ssl/certs/gpu-host-ca-bundle.pem:ro"]), command
        )
        self.assertTrue(contains(command, ["--env", "SSL_CERT_FILE=/etc/ssl/certs/gpu-host-ca-bundle.pem"]), command)
        self.assertLess(command.index("SSL_CERT_FILE=/etc/ssl/certs/gpu-host-ca-bundle.pem"), command.index("image"))

    def test_resolves_the_ca_bundle(self) -> None:
        bundle = self.directory / "bundle.pem"
        bundle.write_text(PEM, encoding="utf-8")
        other = self.directory / "other.pem"
        other.write_text(PEM, encoding="utf-8")
        with patch.object(self.module, "env_or_dotenv", return_value=str(other)):
            # --ca-bundle wins over GPU_HOST_CA_BUNDLE.
            self.assertEqual(self.module.resolve_ca_bundle(bundle), bundle.resolve())
            self.assertEqual(self.module.resolve_ca_bundle(None), other.resolve())
        with patch.object(self.module, "env_or_dotenv", return_value=""):
            self.assertIsNone(self.module.resolve_ca_bundle(None))
        with (
            patch.object(self.module, "env_or_dotenv", return_value="bundle.pem"),
            patch.object(self.module, "ROOT", self.directory),
        ):
            # A relative GPU_HOST_CA_BUNDLE is relative to the stack, as in Compose.
            self.assertEqual(self.module.resolve_ca_bundle(None), bundle.resolve())

    def test_refuses_a_missing_or_empty_ca_bundle(self) -> None:
        empty = self.directory / "empty.pem"
        empty.write_text("not a certificate\n", encoding="utf-8")
        for option, configured, message in (
            (self.directory / "missing.pem", "", "--ca-bundle names a CA bundle that does not exist"),
            (empty, "", "--ca-bundle holds no -----BEGIN CERTIFICATE-----"),
            (self.directory, "", "--ca-bundle must name a CA bundle file"),
            (None, str(self.directory / "missing.pem"), "GPU_HOST_CA_BUNDLE names a CA bundle that does not exist"),
            (None, str(empty), "GPU_HOST_CA_BUNDLE holds no"),
        ):
            with (
                self.subTest(message=message),
                patch.object(self.module, "env_or_dotenv", return_value=configured),
                self.assertRaisesRegex(ScriptError, message),
            ):
                self.module.resolve_ca_bundle(option)

    def run_main(self, *arguments: str, configured: dict[str, str] | None = None) -> tuple[Any, Any]:
        """Run main with Docker and the container mocked; return the run_classifiers mock and require_docker."""
        prompts = self.prompts([{"id": "a", "prompt": "hi", "expected_tier": "SIMPLE"}])
        settings = {"CLAUDE_ROUTER_CLASSIFIER_TIMEOUT_MS": "3000", "STRANDS_DECIDER_API_KEY": KEY, **(configured or {})}
        output = {"litellm_version": "1", "results": []}
        with (
            patch.object(self.module, "require_docker") as docker,
            patch.object(self.module, "stack_image", return_value="pinned-image") as image,
            patch.object(self.module, "run_classifiers", return_value=output) as run,
            patch.object(self.module, "env_or_dotenv", side_effect=lambda name, default: settings.get(name, default)),
            patch.object(self.module.LOG, "info"),
        ):
            self.module.main(["--prompts", str(prompts), *arguments])
        image.assert_called_once()
        return run, docker

    def test_network_defaults_to_the_default_bridge_with_a_decider(self) -> None:
        run, _ = self.run_main("--decider", f"strands-decider={MODEL}@{URL}")
        _, _, _, image, network, _, ca_bundle = run.call_args.args
        self.assertEqual(image, "pinned-image")
        self.assertIsNone(network)
        self.assertIsNone(ca_bundle)

    def test_network_defaults_to_none_without_a_decider(self) -> None:
        run, _ = self.run_main()
        self.assertEqual(run.call_args.args[4], "none")

    def test_network_option_overrides_the_default(self) -> None:
        run, _ = self.run_main("--decider", f"strands-decider={MODEL}@{URL}", "--network", "gpu-route")
        self.assertEqual(run.call_args.args[4], "gpu-route")
        with self.assertRaisesRegex(ScriptError, "--network"):
            self.run_main("--network", "container:abc")

    def test_main_passes_the_configured_ca_bundle(self) -> None:
        configured = self.directory / "configured.pem"
        configured.write_text(PEM, encoding="utf-8")
        chosen = self.directory / "chosen.pem"
        chosen.write_text(PEM, encoding="utf-8")
        decider = ("--decider", f"strands-decider={MODEL}@{URL}")
        run, _ = self.run_main(*decider, configured={"GPU_HOST_CA_BUNDLE": str(configured)})
        self.assertEqual(run.call_args.args[6], configured.resolve())
        run, _ = self.run_main(
            *decider, "--ca-bundle", str(chosen), configured={"GPU_HOST_CA_BUNDLE": str(configured)}
        )
        self.assertEqual(run.call_args.args[6], chosen.resolve())
        # Without a Decider the configured bundle is not needed, even when it is broken.
        run, _ = self.run_main(configured={"GPU_HOST_CA_BUNDLE": str(self.directory / "missing.pem")})
        self.assertIsNone(run.call_args.args[6])
        with self.assertRaisesRegex(ScriptError, "--ca-bundle needs at least one --decider"):
            self.run_main("--ca-bundle", str(chosen))

    def test_a_missing_ca_bundle_fails_before_docker_runs(self) -> None:
        with (
            patch.object(self.module, "require_docker") as docker,
            self.assertRaisesRegex(ScriptError, "does not exist"),
        ):
            self.module.main(
                [
                    "--prompts", str(self.prompts([{"prompt": "hi", "expected_tier": "SIMPLE"}])),
                    "--decider", f"strands-decider={MODEL}@{URL}",
                    "--ca-bundle", str(self.directory / "missing.pem"),
                ]
            )
        docker.assert_not_called()

    def test_runner_failure_does_not_echo_its_output(self) -> None:
        cases = self.module.read_cases(self.prompts([{"prompt": "secret prompt text", "expected_tier": "SIMPLE"}]))
        failed = subprocess.CompletedProcess([], 1, stdout="", stderr="secret prompt text")
        with patch.object(self.module.subprocess, "run", return_value=failed):
            with self.assertRaises(ScriptError) as raised:
                self.module.run_classifiers(cases, [], 3000, "image", "none", False)
        self.assertNotIn("secret prompt text", str(raised.exception))
        self.assertIn("--runner-log", str(raised.exception))

    def test_report_holds_ids_and_tiers_but_no_prompt_text(self) -> None:
        prompts = self.prompts([{"id": "a", "prompt": "secret prompt text", "expected_tier": "SIMPLE"}])
        report = self.directory / "report.json"
        output = {
            "litellm_version": "1.108.9",
            "results": [
                {"id": "a", "classifier": name, "tier": "SIMPLE", "cause": "heuristic_scorer",
                 "fallback_reason": None, "error": None, "latency_ms": 1.0}
                for name in ("heuristic", "heuristic_v2")
            ],
        }
        with (
            patch.object(self.module, "require_docker"),
            patch.object(self.module, "run_classifiers", return_value=output),
            patch.dict(os.environ, {"CLAUDE_ROUTER_CLASSIFIER_TIMEOUT_MS": "3000"}),
            patch.object(self.module.LOG, "info"),
        ):
            self.module.main(
                ["--prompts", str(prompts), "--image", "image", "--network", "none", "--report", str(report)]
            )

        text = report.read_text(encoding="utf-8")
        self.assertNotIn("secret prompt text", text)
        data = json.loads(text)
        self.assertEqual(data["results"][0]["expected_tier"], "SIMPLE")
        self.assertEqual(data["summary"][0]["exact"], 1)
        self.assertEqual(report.stat().st_mode & 0o777, 0o600)

    def test_rejects_a_timeout_outside_the_gateway_range(self) -> None:
        prompts = self.prompts([{"prompt": "hi", "expected_tier": "SIMPLE"}])
        for value in ("99", "30001", "3s"):
            with self.subTest(value=value), self.assertRaisesRegex(ScriptError, "--timeout-ms"):
                self.module.main(["--prompts", str(prompts), "--timeout-ms", value])


if __name__ == "__main__":
    unittest.main()
