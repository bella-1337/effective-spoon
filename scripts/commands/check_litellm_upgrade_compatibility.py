"""Assess an immutable LiteLLM image without altering the live stack."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import secrets
import signal
import sys
import time
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Any

from maintenance_common import (
    LOG,
    ROOT,
    ScriptError,
    compose,
    fail,
    require_docker,
    run,
    run_main,
)
from maintenance_contracts import effective_config, load_compose_config

COMPOSE_FILE = ROOT / "docker-compose.yml"
LITELLM_DIR = ROOT / "litellm"
MODULES = LITELLM_DIR / "modules"
SOVEREIGN_MODELS = MODULES / "sovereign_models.py"
LAUNCHER = MODULES / "prepare_runtime_config.py"
# Placeholder (non-secret) Vertex credentials the validator mounts at /app/secrets.
VALIDATION_SECRETS = ROOT / "scripts" / "tests" / "fixtures" / "provider-secrets"
BASE = LITELLM_DIR / "config.base.yaml"
PROD = LITELLM_DIR / "config.prod.yaml"
DEV = LITELLM_DIR / "config.dev.yaml"
SEARCH = MODULES / "search.yaml"
GUARDRAILS = MODULES / "guardrails" / "presidio.yaml"
POLICIES = MODULES / "policies" / "eu-data-protection.yaml"
PROMETHEUS = LITELLM_DIR / "prometheus.yml"
IMAGE_PATTERN = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?(:[0-9]+)?(/[A-Za-z0-9._-]+)+:[A-Za-z0-9._-]+@sha256:[0-9a-f]{64}$")

USAGE = """Usage:
  scripts/maintenance.py upgrade check --candidate-image IMAGE_REF [--pull]

Assesses a candidate LiteLLM proxy image against this repository's
docker-compose.yml, litellm/config.prod.yaml, litellm/config.dev.yaml, and
litellm/modules/* before it is pinned for a real upgrade. Every check is
read-only: the live stack's services and databases are never started,
stopped, or modified, and no secret from .env is read or printed.

Required:
  --candidate-image IMAGE_REF  Fully pinned image reference to assess, in
                               registry/repository:tag@sha256:<64-hex-digest>
                               form. Floating tags without a digest are
                               rejected because they are not immutable.

Options:
  --pull       Allow a read-only 'docker pull' of IMAGE_REF if it is not
               already present locally. Without this flag, a missing image
               is reported as a failed check instead of being fetched.
  -h, --help   Show this help text.

Exit status:
  0  every check passed
  1  one or more checks failed
  2  usage error or an unsafe/incomplete environment (fails closed)
"""


class Reporter:
    def __init__(self) -> None:
        self.passed = 0
        self.failed = 0

    def pass_(self, message: str) -> None:
        LOG.info(f"PASS: {message}")
        self.passed += 1

    def fail_(self, message: str, detail: str = "") -> None:
        LOG.error(f"FAIL: {message}")
        if detail:
            LOG.error(f"      {detail}")
        self.failed += 1

    def note(self, message: str) -> None:
        LOG.info(f"NOTE: {message}")


def usage(stream: object = sys.stdout) -> None:
    print(USAGE, file=stream, end="")


@lru_cache(maxsize=1)
def compose_model() -> dict[str, Any]:
    """Rendered Compose model with every profile, resolved from the example env files.

    Reading the merged model instead of docker-compose.yml text keeps these
    checks independent of file layout, includes, and YAML anchors.
    """
    return load_compose_config(ROOT / ".env.example", ROOT / ".env.optional.example")


def service(name: str) -> dict[str, Any]:
    services = compose_model().get("services", {})
    value = services.get(name, {}) if isinstance(services, dict) else {}
    return value if isinstance(value, dict) else {}


def service_image(name: str) -> str:
    return str(service(name).get("image", ""))


def service_environment(name: str) -> dict[str, str]:
    environment = service(name).get("environment") or {}
    if not isinstance(environment, dict):
        return {}
    return {key: "" if value is None else str(value) for key, value in environment.items()}


def mounts_read_only(name: str, target: str) -> bool:
    return any(
        isinstance(volume, dict) and volume.get("target") == target and volume.get("read_only") is True
        for volume in service(name).get("volumes") or []
    )


def routes_host(name: str, host: str) -> bool:
    labels = service(name).get("labels") or {}
    return bool(host) and isinstance(labels, dict) and f"Host(`{host}`)" in labels.values()


def contains_exact(text: str, value: str) -> bool:
    return bool(re.search(rf"(^|[^A-Za-z0-9_.-]){re.escape(value)}([^A-Za-z0-9_.-]|$)", text))


LAUNCHER_PATTERN = re.compile(r"/app/[A-Za-z0-9_./-]+\.sh")


def service_launchers(name: str) -> list[str]:
    """Launcher scripts the rendered gateway command may start, in order."""
    command = service(name).get("command") or []
    text = " ".join(str(part) for part in command) if isinstance(command, list) else str(command)
    return list(dict.fromkeys(LAUNCHER_PATTERN.findall(text)))


def executable_paths(image: str, paths: list[str]) -> set[str] | None:
    """Return which paths are executable in the image, as its own user, or None on error."""
    probe = 'command -v python >/dev/null || exit 3; for p; do if [ -x "$p" ]; then echo "$p"; fi; done'
    result = run(
        ["docker", "run", "--rm", "--network", "none", "--read-only", "--cap-drop", "ALL",
         "--security-opt", "no-new-privileges:true", "--pids-limit", "64", "--memory", "128m",
         "--entrypoint", "/bin/sh", image, "-ec", probe, "sh", *paths],
        capture=True, check=False,
    )
    if result.returncode:
        return None
    return set(result.stdout.split())


def check_launchers(report: Reporter, image: str) -> None:
    """The validator runs `litellm` directly, so prove the Compose start command also works."""
    failures: list[str] = []
    for name in ("litellm-prod", "litellm-dev"):
        launchers = service_launchers(name)
        if not launchers:
            failures.append(f"{name} has no /app/*.sh launcher in its rendered command")
            continue
        found = executable_paths(image, launchers)
        if found is None:
            failures.append(f"could not run /bin/sh and python in the candidate image for {name}")
        elif not found & set(launchers):
            failures.append(f"{name} would start none of {', '.join(launchers)}")
    title = "Candidate image provides a launcher that the litellm-prod and litellm-dev start commands use"
    if failures:
        report.fail_(title, "; ".join(failures))
    else:
        report.pass_(title)


def effective_config_text(path: Path) -> str:
    import yaml

    return yaml.safe_dump(effective_config(ROOT, path.name), sort_keys=False)


def static_checks(report: Reporter) -> None:
    search_text, guard_text, policy_text = (path.read_text(encoding="utf-8") for path in (SEARCH, GUARDRAILS, POLICIES))
    # The profile configs extend config.base.yaml; check what the gateways
    # actually load, rendered back to YAML text.
    prod_text, dev_text = (effective_config_text(path) for path in (PROD, DEV))
    search_name = next((line.split(":", 1)[1].strip() for line in search_text.splitlines() if "search_tool_name:" in line), "")
    if search_name and "search_tools:" in search_text and all(re.search(r"^\s*-\s*modules/search\.yaml\s*$", text, re.M) for text in (prod_text, dev_text)):
        report.pass_("Modular search module (modules/search.yaml) is declared and included by both profiles")
    else:
        report.fail_("Modular search module (modules/search.yaml) is declared and included by both profiles")
    guard_name = next((line.split(":", 1)[1].strip() for line in guard_text.splitlines() if "guardrail_name:" in line), "")
    policy_name = next((line.strip().rstrip(":") for line in policy_text.splitlines() if re.fullmatch(r"  [A-Za-z0-9_-]+:", line)), "")
    policy_entries = {
        match.group(1)
        for match in re.finditer(r"^\s*-\s*([A-Za-z0-9_.-]+)\s*$", policy_text, re.M)
    }
    # The guardrails are defined in both profiles; the policy that applies them
    # is the dev-only pii-policy capability (register entry D2P-023).
    def includes(text: str, module: str) -> bool:
        return re.search(fr"^\s*-\s*modules/{module}\s*$", text, re.M) is not None

    guard_ok = all((
        bool(guard_name), bool(policy_name), "guardrails:" in guard_text, "policies:" in policy_text,
        "policy_attachments:" in policy_text, guard_name in policy_entries,
        includes(prod_text, "guardrails/presidio.yaml"), includes(dev_text, "guardrails/presidio.yaml"),
        includes(dev_text, "policies/eu-data-protection.yaml"),
        not includes(prod_text, "policies/eu-data-protection.yaml"),
    ))
    if guard_ok:
        report.pass_(f"Guardrail modules are in both profiles; policy '{policy_name}' (with '{guard_name}') is attached in dev only")
    else:
        report.fail_("Guardrail modules are in both profiles, and the data-protection policy is attached in dev only")
    vector_section = re.search(r"^vector_store_registry:\n(?P<body>(?:^(?!\S).*$\n?)*)", dev_text, re.M)
    vector_ok = (
        vector_section is not None
        and "custom_llm_provider: pg_vector" in dev_text
        and "vector_store_registry:" not in prod_text
        and not any(
            re.match(r"\s*api_(key|base):", line) and "os.environ/" not in line
            for line in vector_section.group("body").splitlines()
        )
    )
    (report.pass_ if vector_ok else report.fail_)("Vector-store registry is declared for development only and uses environment-sourced credentials")
    semantic_cache_ok = all(
        re.search(pattern, dev_text, re.M) is not None
        for pattern in (
            r"^\s*type:\s*qdrant-semantic\s*$",
            r"^\s*mode:\s*default_off\s*$",
            r"^\s*semantic_cache_scope:\s*end_user\s*$",
            r"^\s*qdrant_api_base:\s*os\.environ/QDRANT_API_BASE\s*$",
            r"^\s*qdrant_api_key:\s*os\.environ/QDRANT_API_KEY\s*$",
        )
    ) and re.search(r"^\s*type:\s*qdrant-semantic\s*$", prod_text, re.M) is None
    (report.pass_ if semantic_cache_ok else report.fail_)(
        "Qdrant semantic caching is development-only, opt-in, end-user scoped, and uses environment-sourced credentials"
    )
    prometheus = PROMETHEUS.read_text(encoding="utf-8")
    compose_text = json.dumps(compose_model())
    decisions_router_ok = all(
        item in text
        for text in (prod_text, dev_text)
        for item in (
            "model_name: strands-decider",
            "model: strands_decider/strands-decider-E4B-gemma4-v2-2611",
            "api_base: os.environ/STRANDS_DECIDER_API_BASE",
            "api_key: os.environ/STRANDS_DECIDER_API_KEY",
            "mode: decisions",
        )
    ) and all(
        item in SOVEREIGN_MODELS.read_text(encoding="utf-8")
        for item in (
            '("claude-router", "CLAUDE_ROUTER")',
            '"reasoning_effort": effort',
            '"model": "auto_router/complexity_router"',
            '"deployment_name": DECIDER_MODEL_NAME',
            'DECIDER_MODEL_NAME = "strands-decider"',
            '"classifier_fallback": "heuristic"',
            '"enable_context_window_escalation": True',
            '"modality_routing": True',
        )
    ) and all(
        stale not in compose_text + prometheus + dev_text + prod_text
        for stale in (
            "vllm-semantic-router-envoy",
            "semantic-fast",
            "semantic-reasoning",
            "VLLM_SR_HOST",
            "vllm-sr/d3-mini",
            "D3_DECISION_API_KEY",
        )
    ) and all(
        mounts_read_only(proxy, "/etc/ssl/certs/gpu-host-ca-bundle.pem")
        and service_environment(proxy).get("SSL_CERT_FILE") == "/etc/ssl/certs/gpu-host-ca-bundle.pem"
        for proxy in ("litellm-prod", "litellm-dev")
    )
    (report.pass_ if decisions_router_ok else report.fail_)(
        "Both profiles use the authenticated remote Strands Decider deployment through LiteLLM Auto Router"
    )
    required_settings = (
        r"^\s*disable_spend_logs:\s*false\s*$", r"^\s*store_prompts_in_spend_logs:\s*false\s*$",
        r"^\s*maximum_spend_logs_retention_period:\s*180d\s*$",
        r"^\s*maximum_health_check_retention_period:\s*7d\s*$",
        r"^\s*turn_off_message_logging:\s*true\s*$", r"^\s*store_audit_logs:\s*true\s*$",
    )
    retention_ok = all(
        re.search(pattern, config, re.M) is not None
        for config in (prod_text, dev_text)
        for pattern in required_settings
    ) and all(
        all(
            (
                environment.get("LITELLM_OTEL_BAGGAGE_PROMOTED_KEYS") == "",
                environment.get("LITELLM_OTEL_BAGGAGE_METADATA_KEYS") == "",
                environment.get("LITELLM_OTEL_BAGGAGE_TEAM_METADATA_KEYS") == "",
                environment.get("LITELLM_OTEL_V2") == "true",
                environment.get("OTEL_PYTHON_FASTAPI_EXCLUDED_URLS") == ".*",
            )
        )
        for environment in (service_environment("litellm-prod"), service_environment("litellm-dev"))
    )
    (report.pass_ if retention_ok else report.fail_)("Privacy, retention, and OTel span privacy settings match both profiles")
    expected_profiles = {
        "litellm-prod": ["prod"],
        "litellm-dev": ["dev"],
        "litellm-pgvector": ["dev", "vector-store"],
        "litellm-demo-data-prod": ["demo"],
    }
    prod_env, dev_env = service_environment("litellm-prod"), service_environment("litellm-dev")
    prod_text_model, dev_text_model = json.dumps(service("litellm-prod")), json.dumps(service("litellm-dev"))
    prod_host = prod_env.get("PROXY_BASE_URL", "").removeprefix("https://")
    dev_host = dev_env.get("PROXY_BASE_URL", "").removeprefix("https://")
    isolation_ok = all(service(name) for name in expected_profiles) and all((
        *(service(name).get("profiles") == profiles for name, profiles in expected_profiles.items()),
        "litellm_prod" in prod_env.get("DATABASE_URL", ""), "litellm_dev" in dev_env.get("DATABASE_URL", ""),
        routes_host("litellm-prod", prod_host), routes_host("litellm-dev", dev_host), prod_host != dev_host,
        "litellm_dev" not in prod_text_model, "litellm_prod" not in dev_text_model,
        "hosted_vllm/bge-m3" not in prod_text,
        "test-model" not in prod_text,
        "api_base: os.environ/BGE_M3_API_BASE" in dev_text,
        "api_key: os.environ/BGE_M3_API_KEY" in dev_text,
        "BGE_M3_API_KEY" not in prod_text_model,
        "vllm-semantic-router" not in compose_text,
        "envoyproxy/envoy" not in compose_text,
    ))
    (report.pass_ if isolation_ok else report.fail_)("Development and production services, databases, hostnames, and model lists remain isolated in the rendered Compose model")
    (report.pass_ if region_lock_ok(prod_text, dev_text, json.dumps(without_gateway_clients(compose_model()))) else report.fail_)(
        "Cloud models come only from the region-locked environment wiring, and no direct OpenAI credential remains"
    )


# Model routes allowed in the static configs: self-hosted models only. Every
# cloud model must come from sovereign_models.py, which locks it to
# DATA_SOVEREIGNTY_REGION.
# Self-hosted models only. strands_decider/ is the GPU host's Decider: the
# launcher accepts only an https:// base URL for it, so the provider's AWS
# AgentCore runtime ARNs, which would leave the host, are refused.
STATIC_MODEL_PREFIXES = ("hosted_vllm/", "strands_decider/")


def load_sovereign_models() -> Any:
    spec = importlib.util.spec_from_file_location("sovereign_models_under_check", SOVEREIGN_MODELS)
    if spec is None or spec.loader is None:
        raise ScriptError(f"could not load {SOVEREIGN_MODELS}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def region_policies_stay_in_region(module: Any) -> bool:
    """Each region's provider locations must belong to that region."""
    vertex_prefixes = {"eu": ("eu", "europe-"), "us": ("us",)}
    azure_excluded = {"eu": ("uk", "switzerland", "norway"), "us": ()}
    for region, policy in module.REGION_POLICIES.items():
        if region not in vertex_prefixes or policy.bedrock_profile != region:
            return False
        if any(not source.startswith(f"{region}-") for source in policy.bedrock_source_regions):
            return False
        if region == "eu" and {"eu-west-2", "eu-central-2"} & policy.bedrock_source_regions:
            return False
        if any(location == "global" or not location.startswith(vertex_prefixes[region])
               for location in policy.vertex_locations):
            return False
        if region == "eu" and {"europe-west2", "europe-west6"} & policy.vertex_locations:
            return False
        if any(name.startswith(azure_excluded[region]) for name in policy.azure_regions):
            return False
    return True


# Clients whose OpenAI-compatible key is a LiteLLM virtual key for this base
# URL, not a credential for OpenAI itself.
GATEWAY_CLIENT_BASE_URLS = {"openwebui": "http://litellm-prod:4000/v1"}


def without_gateway_clients(model: dict[str, Any]) -> dict[str, Any]:
    """Drop OPENAI_API_KEY from services that send it only to the gateway."""
    services = dict(model.get("services") or {})
    for name, base_url in GATEWAY_CLIENT_BASE_URLS.items():
        service = services.get(name)
        environment = service.get("environment") if isinstance(service, dict) else None
        if isinstance(environment, dict) and environment.get("OPENAI_API_BASE_URL") == base_url:
            services[name] = {
                **service,
                "environment": {key: value for key, value in environment.items() if key != "OPENAI_API_KEY"},
            }
    return {**model, "services": services}


def region_lock_ok(prod_text: str, dev_text: str, compose_text: str) -> bool:
    """Check that no cloud model can bypass the region lock."""
    def static_config_ok(text: str, allow_mock_test_model: bool) -> bool:
        models = re.findall(r"^\s+model:\s*(\S+)\s*$", text, re.M)
        allowed = all(
            model.startswith(STATIC_MODEL_PREFIXES)
            or (allow_mock_test_model and model == "openai/test-model")
            for model in models
        )
        mock_ok = "openai/test-model" not in text or re.search(
            r"model: openai/test-model\n\s+mock_response: \S", text
        ) is not None
        return allowed and mock_ok
    try:
        module = load_sovereign_models()
        empty_region, empty_models = module.sovereign_model_list({"DATA_SOVEREIGNTY_REGION": "eu"})
    except (ScriptError, OSError, ValueError, AttributeError):
        return False
    launcher = LAUNCHER.read_text(encoding="utf-8")
    return all((
        static_config_ok(prod_text, allow_mock_test_model=False),
        static_config_ok(dev_text, allow_mock_test_model=True),
        (empty_region, empty_models) == ("eu", []),
        region_policies_stay_in_region(module),
        "from sovereign_models import sovereign_model_list" in launcher,
        "with_sovereign_models(config, current)" in launcher,
        "${DATA_SOVEREIGNTY_REGION:?" in (ROOT / "compose.gateway.yml").read_text(encoding="utf-8"),
        all(
            service_environment(proxy).get("DATA_SOVEREIGNTY_REGION")
            for proxy in ("litellm-prod", "litellm-dev")
        ),
        # A direct OpenAI credential, not AZURE_OPENAI_API_KEY.
        re.search(r"(?<![A-Z_])OPENAI_API_KEY", compose_text + prod_text + dev_text) is None,
    ))


# Loading a full config peaks near 1 GiB from LiteLLM 1.111; below that the
# validator thrashes and never prints its policy-engine summary.
VALIDATOR_MEMORY_LIMIT = "2g"


# The gateways start through prepare_runtime_config.py, which adds Lens tracing
# only while lens resolves. Pointing that name at loopback makes the validator
# load the fullest config a gateway can run; every other start removes settings
# from it. The host is unreachable on the internal network, and the throwaway
# credentials only satisfy the launcher's checks.
PREPARED_CONFIG = "/tmp/runtime-config.yaml"
# Shared by the throwaway Xberg and the validated gateways, as in Compose.
VALIDATION_XBERG_TOKEN = "upgrade-check-placeholder-xberg-token"
# The validator configures one model per provider, an effort variant, and all
# three complexity routers, so the validated config holds every kind of
# generated entry.
VALIDATION_MODELS_MARKER = (
    "Data sovereignty region: eu; provider models: "
    "claude-sonnet-5-5, gpt-5.5, gemini-3.5-flash, sonnet-high, "
    "claude-router, claude-router-high-complexity, claude-router-max-complexity"
)
PREPARED_CONFIG_MARKERS = (
    "LiteLLM Lens tracing is enabled", VALIDATION_MODELS_MARKER,
)


def sovereign_validation_environment() -> list[str]:
    """Placeholder provider settings that exercise every generated model kind."""
    return [
        "-v", f"{VALIDATION_SECRETS}:/app/secrets:ro",
        "-e", "DATA_SOVEREIGNTY_REGION=eu",
        "-e", "BEDROCK_MODELS=anthropic.claude-sonnet-5-5",
        "-e", "BEDROCK_AWS_REGION=eu-central-1",
        "-e", "BEDROCK_ACCESS_KEY_ID=upgrade-check-placeholder",
        "-e", "BEDROCK_SECRET_ACCESS_KEY=upgrade-check-placeholder",
        "-e", "AZURE_OPENAI_DEPLOYMENTS=gpt-5.5",
        "-e", "AZURE_OPENAI_REGION=swedencentral",
        "-e", "AZURE_OPENAI_API_BASE=https://upgrade-check-placeholder.openai.azure.com",
        "-e", "AZURE_OPENAI_API_KEY=upgrade-check-placeholder",
        "-e", "VERTEX_MODELS=gemini-3.5-flash",
        "-e", "VERTEX_LOCATION=eu",
        "-e", "VERTEX_PROJECT=upgrade-check-placeholder",
        "-e", "VERTEX_CREDENTIALS_FILE=vertex-placeholder.json",
        "-e", "MODEL_EFFORT_VARIANTS=sonnet-high=claude-sonnet-5-5:high",
        "-e", "CLAUDE_ROUTER_DEFAULT_MODEL=claude-sonnet-5-5",
        "-e", "CLAUDE_ROUTER_SIMPLE_MODEL=gpt-5.5",
        "-e", "CLAUDE_ROUTER_MEDIUM_MODEL=gemini-3.5-flash",
        "-e", "CLAUDE_ROUTER_COMPLEX_MODEL=claude-sonnet-5-5,gpt-5.5",
        "-e", "CLAUDE_ROUTER_REASONING_MODEL=sonnet-high",
        "-e", "CLAUDE_ROUTER_HIGH_COMPLEXITY_DEFAULT_MODEL=sonnet-high",
        "-e", "CLAUDE_ROUTER_MAX_COMPLEXITY_DEFAULT_MODEL=sonnet-high",
        "-e", "CLAUDE_ROUTER_REASONING_KEYWORDS=architecture,design a system",
        "-e", "CLAUDE_ROUTER_ADAPTIVE=true",
        "-e", "CLAUDE_ROUTER_SESSION_AFFINITY=true",
    ]


def optional_integration_environment() -> list[str]:
    return [
        "--add-host", "lens:127.0.0.1",
        "-e", "LITELLM_LENS_URL=http://lens:4318",
        "-e", "LITELLM_LENS_PUBLIC_URL=https://lens.example.test",
        "-e", f"LITELLM_LENS_SERVICE_TOKEN={secrets.token_urlsafe(32)}",
        "-e", f"LENS_GATEWAY_SECRET={secrets.token_urlsafe(32)}",
    ]


def docker_run_validation(image: str, config: Path, network: str, extra_environment: list[str]) -> tuple[int, str]:
    name = f"litellm-upgrade-check-{os.getpid()}-{time.time_ns()}"
    args = [
        "docker", "run", "-d", "--name", name, "--network", network, "--read-only", "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges:true", "--pids-limit", "256", "--memory", VALIDATOR_MEMORY_LIMIT,
        "--tmpfs", "/tmp:mode=1777", "-v", f"{config}:/app/config.yaml:ro",
        "-v", f"{BASE}:/app/{BASE.name}:ro",
        "-v", f"{MODULES}:/app/modules:ro",
        # LiteLLM resolves includes and callback modules next to the config it
        # loads. The root filesystem is read-only, so the prepared config lives
        # in /tmp and needs the modules beside it, as /app/modules is in Compose.
        "-v", f"{MODULES}:{PurePosixPath(PREPARED_CONFIG).parent / 'modules'}:ro",
        # The success line goes to a pipe; buffered, it may never reach the log
        # while the validator keeps running, and the check then times out.
        "-e", "PYTHONUNBUFFERED=1",
        "-e", "DATABASE_URL=postgresql://upgrade-check-placeholder@127.0.0.1:5432/upgrade-check",
        "-e", "LITELLM_MASTER_KEY=sk-upgrade-check-placeholder",
        "-e", f"XBERG_API_TOKEN={VALIDATION_XBERG_TOKEN}",
        # As compose.gateway.yml sets them; the guardrail reads them at start.
        "-e", "PRESIDIO_ANALYZER_API_BASE=http://presidio-analyzer:3000",
        "-e", "PRESIDIO_ANONYMIZER_API_BASE=http://presidio-anonymizer:3000",
        "-e", "LITELLM_LOCAL_MODEL_COST_MAP=True", *sovereign_validation_environment(),
        *optional_integration_environment(), *extra_environment,
        "--entrypoint", "python", image,
        "/app/modules/prepare_runtime_config.py", "/app/config.yaml", PREPARED_CONFIG,
        "--", "litellm", "--config", PREPARED_CONFIG, "--validate_config",
    ]
    if run(args, check=False).returncode:
        return 125, "candidate validation container could not start"
    output = ""
    unchanged_polls = 0
    try:
        for _ in range(121):
            logs = run(["docker", "logs", name], capture=True, check=False)
            current = logs.stdout + logs.stderr
            unchanged_polls = unchanged_polls + 1 if current == output else 0
            output = current
            running = run(["docker", "inspect", "-f", "{{.State.Running}}", name], capture=True, check=False).stdout.strip()
            if running != "true":
                status = run(["docker", "inspect", "-f", "{{.State.ExitCode}}", name], capture=True, check=False).stdout.strip()
                if not status.isdigit():
                    return 125, output
                exit_code = int(status)
                if exit_code != 0 or "LiteLLM: config OK" not in output:
                    return exit_code or 125, output
                return prepared_status(output), output
            # The proxy prints search-tool and policy summaries after the first
            # success line, so wait until its startup output has settled.
            if (
                re.search(r"LiteLLM: config OK|LiteLLM: Proxy initialized with Config, Set models:", output)
                and unchanged_polls >= 5
            ):
                return prepared_status(output), output
            time.sleep(1)
        return 124, output
    finally:
        run(["docker", "rm", "-f", name], check=False, capture=True)


def prepared_status(output: str) -> int:
    """0 only when the launcher enabled both integrations and wired every model kind."""
    return 0 if all(marker in output for marker in PREPARED_CONFIG_MARKERS) else 125


def validation_failure_detail(code: int, output: str) -> str:
    lines = output.splitlines()
    last = lines[-1] if lines else ""
    missing = [marker for marker in PREPARED_CONFIG_MARKERS if marker not in output]
    if missing:
        return (
            "prepare_runtime_config.py did not report "
            + " and ".join(f"'{marker}'" for marker in missing)
            + f", so the validated config is not the full runtime config; exit {code}; last output line: {last}"
        )
    return f"'litellm --validate_config' exited {code}; last output line: {last}"


def start_validation_mcp_server(network: str) -> str:
    """Start the digest-pinned Xberg dependency on the isolated network."""
    xberg_image = service_image("xberg")
    if not re.search(r"@sha256:[0-9a-f]{64}$", xberg_image):
        fail("xberg must use a digest-pinned image before candidate validation", 2)
    name = f"litellm-upgrade-check-xberg-{os.getpid()}-{time.time_ns()}"
    command = [
        "docker", "run", "-d", "--name", name, "--network", network, "--network-alias", "xberg",
        "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
        "--pids-limit", "256", "--memory", "1g", "--tmpfs", "/tmp:mode=1777",
        # Load the operator's SSRF policy as Compose does, so the candidate is
        # validated against the Xberg configuration that actually runs.
        "--volume", f"{ROOT / 'security' / 'xberg-config.toml'}:/etc/xberg/xberg.toml:ro",
        "-e", f"XBERG_API_TOKEN={VALIDATION_XBERG_TOKEN}",
        xberg_image,
        "mcp", "--transport", "http", "--host", "0.0.0.0", "--port", "8001",
        "--allowed-host", "xberg", "--allowed-host", "xberg:8001",
        "--config", "/etc/xberg/xberg.toml",
    ]
    if run(command, check=False).returncode:
        fail("could not start the isolated Xberg MCP validator", 2)
    for _ in range(10):
        result = run(["docker", "logs", name], capture=True, check=False)
        if "Starting MCP HTTP server on http://0.0.0.0:8001" in (
            result.stdout + result.stderr
        ):
            return name
        time.sleep(1)
    run(["docker", "rm", "-f", name], capture=True, check=False)
    fail("isolated Xberg MCP validator did not become ready", 2)


def start_validation_qdrant(network: str) -> str:
    """Start the digest-pinned Qdrant dependency on the isolated network."""
    qdrant_image = service_image("qdrant")
    if not re.search(r"@sha256:[0-9a-f]{64}$", qdrant_image):
        fail("qdrant must use a digest-pinned image before candidate validation", 2)
    name = f"litellm-upgrade-check-qdrant-{os.getpid()}-{time.time_ns()}"
    command = [
        "docker", "run", "-d", "--name", name, "--network", network,
        "--network-alias", "qdrant", "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges:true", "--pids-limit", "256",
        "--memory", "512m", "--tmpfs", "/qdrant/storage:rw,noexec,nosuid,size=256m",
        "-e", "QDRANT__SERVICE__API_KEY=upgrade-check-placeholder",
        "-e", "QDRANT__TELEMETRY_DISABLED=true", qdrant_image,
    ]
    if run(command, check=False).returncode:
        fail("could not start the isolated Qdrant cache validator", 2)
    for _ in range(20):
        result = run(
            ["docker", "exec", name, "bash", "-ec", ": >/dev/tcp/127.0.0.1/6333"],
            capture=True,
            check=False,
        )
        if result.returncode == 0:
            return name
        time.sleep(1)
    run(["docker", "rm", "-f", name], capture=True, check=False)
    fail("isolated Qdrant cache validator did not become ready", 2)


def identifier_counts(image: str, identifiers: list[str]) -> dict[str, int]:
    program = (
        "import importlib.util,pathlib,sys\n"
        "spec=importlib.util.find_spec('litellm')\n"
        "locations=list(spec.submodule_search_locations or ()) if spec else []\n"
        "root=pathlib.Path(locations[0]) if locations else None\n"
        "if root is None:\n"
        " roots=[p for p in pathlib.Path('/app').rglob('litellm') if p.is_dir()]\n"
        " root=next((p for p in roots if 'site-packages' in p.parts), next(iter(roots), None))\n"
        "for term in sys.argv[1:]:\n"
        " count=sum(1 for p in root.rglob('*') if p.is_file() and term in p.read_text(errors='ignore')) if root else 0\n"
        " print(f'{term}:{count}')\n"
    )
    name = f"litellm-upgrade-check-identifiers-{os.getpid()}-{time.time_ns()}"
    try:
        result = run(["docker", "run", "--rm", "--name", name, "--network", "none", "--read-only",
                      "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true", "--pids-limit", "256",
                      "--memory", "512m", "--tmpfs", "/tmp:mode=1777", "--entrypoint", "python", image,
                      "-c", program, *identifiers], capture=True, check=False)
    finally:
        run(["docker", "rm", "-f", name], capture=True, check=False)
    if result.returncode:
        return {item: 0 for item in identifiers}
    counts: dict[str, int] = {}
    for line in result.stdout.splitlines():
        key, separator, value = line.partition(":")
        if separator and value.isdigit():
            counts[key] = int(value)
    return counts


def main() -> None:
    candidate = ""
    pull = False
    args = sys.argv[1:]
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--candidate-image":
            if index + 1 >= len(args) or not args[index + 1]:
                fail("--candidate-image requires a value", 2)
            candidate, index = args[index + 1], index + 2
        elif arg.startswith("--candidate-image="):
            candidate, index = arg.partition("=")[2], index + 1
        elif arg == "--pull":
            pull, index = True, index + 1
        elif arg in {"-h", "--help"}:
            usage()
            return
        else:
            usage(sys.stderr)
            fail(f"unknown argument: {arg}", 2)
    if not candidate:
        usage(sys.stderr)
        fail("--candidate-image is required", 2)
    try:
        require_docker(daemon=True)
    except ScriptError as error:
        fail(str(error), 2)
    for path in (COMPOSE_FILE, BASE, PROD, DEV, SEARCH, GUARDRAILS, POLICIES):
        if not path.is_file() or path.is_symlink():
            fail(f"required repository file is missing: {path}", 2)
    if compose(["--env-file", str(ROOT / ".env.example"), "config", "--quiet"], check=False).returncode:
        fail("docker-compose.yml does not pass static validation with .env.example", 2)
    report = Reporter()
    LOG.info("== Candidate image ==")
    LOG.info(candidate)
    try:
        compose_model()
    except (ScriptError, ValueError) as error:
        fail(f"could not render the Compose model: {error}", 2)
    current_prod = service_image("litellm-prod")
    current_dev = service_image("litellm-dev")
    LOG.info(f"Currently pinned production image: {current_prod}")
    LOG.info(f"Currently pinned development image: {current_dev}")
    if candidate == current_prod:
        report.note("candidate image matches the production pin; this is a re-verification for that profile")
    if candidate == current_dev:
        report.note("candidate image matches the development pin; this is a re-verification for that profile")
    LOG.info("")
    LOG.info("== Repository configuration checks ==")
    static_checks(report)
    LOG.info("\n== Candidate image compatibility checks ==")
    valid = bool(IMAGE_PATTERN.fullmatch(candidate))
    if valid:
        report.pass_("Candidate image reference is pinned to an immutable digest")
    else:
        report.fail_(
            "Candidate image reference is pinned to an immutable digest",
            "expected registry/repository:tag@sha256:<64-hex-digest>; "
            f"got: {candidate} (a floating tag alone is not reproducible and must be rejected)",
        )
    available = False
    if valid and run(["docker", "image", "inspect", candidate], check=False, capture=True).returncode == 0:
        report.pass_("Candidate image is available locally")
        available = True
    elif valid and pull:
        LOG.info("Candidate image is not present locally; pulling read-only (no service is started)...")
        if run(["docker", "pull", candidate], check=False).returncode == 0:
            report.pass_("Candidate image was retrieved read-only via 'docker pull'")
            available = True
        else:
            report.fail_(
                "Candidate image is available locally",
                f"'docker pull {candidate}' failed; verify registry access, authentication, and that the digest exists",
            )
    elif valid:
        report.fail_(
            "Candidate image is available locally",
            f"image not present locally; re-run with --pull to fetch it read-only, or run 'docker pull {candidate}' yourself first",
        )
    else:
        report.fail_("Candidate image is available locally", "skipped: the image reference failed immutability validation")
    if available:
        check_launchers(report, candidate)
        network = f"litellm-upgrade-check-{os.getpid()}-{time.time_ns()}"
        if run(["docker", "network", "create", "--internal", network], check=False).returncode:
            fail("could not create the isolated candidate-validation network", 2)
        xberg_container = ""
        qdrant_container = ""
        previous_handlers = {
            signal.SIGINT: signal.getsignal(signal.SIGINT),
            signal.SIGTERM: signal.getsignal(signal.SIGTERM),
            signal.SIGHUP: signal.getsignal(signal.SIGHUP),
        }

        def terminate(signum: int, _frame: object) -> None:
            raise SystemExit({signal.SIGINT: 130, signal.SIGTERM: 143, signal.SIGHUP: 129}[signum])

        for sig in previous_handlers:
            signal.signal(sig, terminate)
        try:
            xberg_container = start_validation_mcp_server(network)
            qdrant_container = start_validation_qdrant(network)
            decision_environment = [
                "-e", "STRANDS_DECIDER_API_BASE=https://decider.example.test:8443",
                "-e", "STRANDS_DECIDER_API_KEY=upgrade-check-placeholder-key",
            ]
            prod_code, prod_output = docker_run_validation(
                candidate, PROD, network, decision_environment
            )
            dev_code, dev_output = docker_run_validation(candidate, DEV, network,
                                                          [*decision_environment,
                                                           "-e", "PG_VECTOR_API_BASE=http://upgrade-check-placeholder:8000",
                                                           "-e", "PG_VECTOR_API_KEY=upgrade-check-placeholder",
                                                           "-e", "QDRANT_API_BASE=http://qdrant:6333",
                                                           "-e", "QDRANT_API_KEY=upgrade-check-placeholder",
                                                           "-e", "BGE_M3_API_BASE=http://bge-m3:8080/v1",
                                                           "-e", "BGE_M3_API_KEY=upgrade-check-placeholder",
                                                           # Xberg indexing (xberg-index capability); the
                                                           # callback stays off without XBERG_AUTO_INDEX_ENABLED.
                                                           "-e", "VECTOR_DATABASE_URL=postgresql://upgrade-check-placeholder@127.0.0.1:5432/vector_store",
                                                           "-e", "XBERG_INDEX_EMBEDDING_API_BASE=http://bge-m3:8080/v1",
                                                           "-e", "XBERG_INDEX_EMBEDDING_API_KEY=upgrade-check-placeholder"])
        finally:
            if xberg_container:
                run(["docker", "rm", "-f", xberg_container], check=False, capture=True)
            if qdrant_container:
                run(["docker", "rm", "-f", qdrant_container], check=False, capture=True)
            run(["docker", "network", "rm", network], check=False, capture=True)
            for sig, handler in previous_handlers.items():
                signal.signal(sig, handler)
        success_output = re.compile(r"LiteLLM: config OK|LiteLLM: Proxy initialized with Config, Set models:")
        for label, code, output in (("prod", prod_code, prod_output), ("dev", dev_code, dev_output)):
            title = f"Candidate image loads the prepared litellm/config.{label}.yaml runtime config without error"
            if code == 0 and success_output.search(output):
                report.pass_(title)
            else:
                report.fail_(title, validation_failure_detail(code, output))
        search_name = next((line.split(":", 1)[1].strip() for line in SEARCH.read_text().splitlines() if "search_tool_name:" in line), "")
        guard_name = next((line.split(":", 1)[1].strip() for line in GUARDRAILS.read_text().splitlines()
                           if "guardrail_name:" in line), "")
        policy_name = next((line.strip().rstrip(":") for line in POLICIES.read_text().splitlines()
                            if re.fullmatch(r"  [A-Za-z0-9_-]+:", line)), "")
        # The policy is the dev-only pii-policy capability (register entry
        # D2P-023), so only the dev validator output names it.
        evidence = all(
            "Search Tools:" in output
            and (not search_name or contains_exact(output, search_name))
            for output in (prod_output, dev_output)
        ) and (
            re.search(r"Policy Engine", dev_output, re.I) is not None
            and (not policy_name or contains_exact(dev_output, policy_name))
            and (not guard_name or contains_exact(dev_output, guard_name))
        )
        if evidence:
            report.pass_("Candidate image's own output confirms it recognizes the modular search tool in both profiles and the guardrail policy in dev")
        else:
            report.fail_(
                "Candidate image's own output confirms it recognizes the modular search tool in both profiles and the guardrail policy in dev",
                f"expected 'Search Tools:' with '{search_name}' in the validator output for both configs, "
                f"and 'Policy Engine' with policy '{policy_name}' and guardrail '{guard_name}' for dev",
            )
        identifiers = ["pg_vector", "presidio", "searxng", "qdrant-semantic", "semantic_cache_scope",
                       "maximum_spend_logs_retention_period",
                       "maximum_health_check_retention_period", "store_prompts_in_spend_logs", "disable_spend_logs",
                       "turn_off_message_logging", "store_audit_logs", "LITELLM_OTEL_V2",
                       "LITELLM_OTEL_BAGGAGE_PROMOTED_KEYS", "LITELLM_OTEL_BAGGAGE_METADATA_KEYS",
                       "LITELLM_OTEL_BAGGAGE_TEAM_METADATA_KEYS",
                       "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT"]
        counts = identifier_counts(candidate, identifiers)
        identifiers_ok = True
        for identifier in identifiers:
            if counts.get(identifier, 0) == 0:
                identifiers_ok = False
                report.note(f"candidate image has no reference to '{identifier}' in its installed package")
        if identifiers_ok:
            report.pass_("Candidate image's installed package recognizes the provider, OTel, and privacy/retention identifiers this repository depends on")
        else:
            report.fail_(
                "Candidate image's installed package recognizes the provider, OTel, and privacy/retention identifiers this repository depends on",
                "one or more identifiers used by litellm/config.*.yaml and litellm/modules/* were not found "
                "anywhere in the candidate image's litellm package; it may silently ignore that setting or provider",
            )
        isolated = not any(
            item in prod_output
            for item in ("test-model", "bge-m3", "vector_store")
        )
        if isolated:
            report.pass_("Production and development candidate-image validations ran in fully isolated containers without leaking one profile's models into the other")
        else:
            report.fail_(
                "Production and development candidate-image validations ran in fully isolated containers without leaking one profile's models into the other",
                "the production config's validator output unexpectedly referenced development-only models or the vector store",
            )
    else:
        for message in (
            "Candidate image loads the prepared litellm/config.prod.yaml runtime config without error",
            "Candidate image loads the prepared litellm/config.dev.yaml runtime config without error",
            "Candidate image's own output confirms it recognizes the modular search tool in both profiles and the guardrail policy in dev",
            "Candidate image's installed package recognizes the provider, OTel, and privacy/retention identifiers this repository depends on",
            "Production and development candidate-image validations ran in fully isolated containers without leaking one profile's models into the other",
        ):
            report.fail_(message, "skipped: candidate image is unavailable")
    LOG.info("\n== Summary ==")
    LOG.info(f"Passed: {report.passed}\nFailed: {report.failed}")
    if report.failed:
        LOG.info("Result: NOT compatible for upgrade. Resolve every FAIL above, then re-run this check before pinning the new digest in docker-compose.yml.")
        raise SystemExit(1)
    LOG.info("Result: compatible. Still review upstream release notes, back up the databases (scripts/maintenance.py db backup), update the pinned digest, and re-run scripts/verify-schema.sql and scripts/maintenance.py check pgvector after deploying.")


if __name__ == "__main__":
    run_main(main)
