"""LiteLLM guardrail, key and creation default, and data-protection contracts."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Mapping

import stack_yaml
from maintenance_common import ROOT

# config_layers lives with the gateway modules, so the gateway and these
# contracts build the effective profile configs with the same code.
sys.path.insert(0, str(ROOT / "litellm" / "modules"))
import config_layers  # noqa: E402

PROFILE_CONFIGS = ("config.prod.yaml", "config.dev.yaml")
BASE_CONFIG = "config.base.yaml"


def effective_config(root: Path, name: str) -> dict[str, Any]:
    """A profile config layered on the shared base, as the gateway loads it."""
    path = root / "litellm" / name
    if not path.is_file():
        return {}
    return config_layers.effective(path, lambda source: stack_yaml.mapping(stack_yaml.load(source)))[0]


def capability_failures(root: Path) -> list[str]:
    """Tie every capability module to its register entry and keep prod explicit.

    A capability is one dev-to-prod register entry; promoting it to production
    means listing it in config.prod.yaml's x-capabilities in a reviewed change.
    """
    failures: list[str] = []
    register = root / "docs" / "dev-to-prod-promotion-register.md"
    register_text = register.read_text(encoding="utf-8") if register.is_file() else ""
    directory = root / "litellm" / config_layers.CAPABILITY_DIRECTORY
    names = sorted(path.stem for path in directory.glob("*.yaml")) if directory.is_dir() else []
    for name in names:
        meta = stack_yaml.mapping(stack_yaml.mapping(stack_yaml.load(directory / f"{name}.yaml")).get(config_layers.CAPABILITY_KEY))
        entry = meta.get("register")
        if not isinstance(entry, str) or f"`{entry}`" not in register_text:
            failures.append(f"capability {name} must name its dev-to-prod register entry (register: D2P-NNN)")
        if not isinstance(meta.get("requires"), list) or not isinstance(meta.get("env"), list):
            failures.append(f"capability {name} must list requires and env, even if empty")
    for config_name in PROFILE_CONFIGS:
        raw = stack_yaml.mapping(stack_yaml.load(root / "litellm" / config_name))
        for name in raw.get(config_layers.CAPABILITIES_KEY, []) or []:
            if name not in names:
                failures.append(f"{config_name} lists capability {name}, which has no module")
        try:
            effective_config(root, config_name)
        except (ValueError, OSError) as error:
            failures.append(f"{config_name} does not build: {error}")
    return failures


def _litellm_settings(config: Mapping[str, Any]) -> dict[str, Any]:
    return stack_yaml.mapping(config.get("litellm_settings"))


def _positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _guardrail_params(source: Any, name: str) -> dict[str, Any]:
    for guardrail in stack_yaml.sequence(stack_yaml.mapping(source).get("guardrails")):
        if stack_yaml.mapping(guardrail).get("guardrail_name") == name:
            return stack_yaml.mapping(guardrail.get("litellm_params"))
    return {}


def profile_config_failures(root: Path) -> list[str]:
    """Keep both profile configs thin layers on the shared base."""
    failures: list[str] = []
    if not (root / "litellm" / BASE_CONFIG).is_file():
        failures.append(f"litellm/{BASE_CONFIG} is missing")
    for name in PROFILE_CONFIGS:
        raw = stack_yaml.mapping(stack_yaml.load(root / "litellm" / name))
        if raw.get(config_layers.BASE_KEY) != BASE_CONFIG:
            failures.append(f"litellm/{name} must start with {config_layers.BASE_KEY}: {BASE_CONFIG}")
    return failures


def litellm_guardrail_failures(root: Path) -> list[str]:
    """Keep the prompt-injection screen, Presidio chunking, and key safety nets wired."""
    failures: list[str] = [*profile_config_failures(root), *capability_failures(root)]
    modules = root / "litellm" / "modules" / "guardrails"
    injection = _guardrail_params(stack_yaml.load(modules / "prompt-injection.yaml"), "prompt-injection-tool-output")
    mode = injection.get("mode")
    modes = mode if isinstance(mode, list) else [mode]
    if (
        injection.get("guardrail") != "litellm_content_filter"
        or "post_mcp_call" not in modes
        or injection.get("default_on") is not True
    ):
        failures.append("MCP tool output must pass a default-on prompt-injection guardrail")
    chunk = _guardrail_params(stack_yaml.load(modules / "presidio.yaml"), "presidio-pii").get(
        "presidio_analyze_chunk_size_bytes"
    )
    if not _positive_int(chunk) or chunk > 200_000:
        failures.append("Presidio analysis must chunk prompts at 200 KB or less")
    presidio = _guardrail_params(stack_yaml.load(modules / "presidio.yaml"), "presidio-pii")
    if "presidio_analyzer_api_base" in presidio or "presidio_anonymizer_api_base" in presidio:
        failures.append(
            "presidio.yaml must not set the Presidio endpoints; compose.gateway.yml's "
            "PRESIDIO_ANALYZER_API_BASE and PRESIDIO_ANONYMIZER_API_BASE are their one source"
        )
    gateway = stack_yaml.mapping(
        stack_yaml.mapping(stack_yaml.mapping(stack_yaml.load(root / "compose.gateway.yml")).get("services")).get(
            "litellm-gateway"
        )
    )
    environment = stack_yaml.mapping(gateway.get("environment"))
    for name in ("PRESIDIO_ANALYZER_API_BASE", "PRESIDIO_ANONYMIZER_API_BASE"):
        if not str(environment.get(name, "")).startswith("http://presidio-"):
            failures.append(f"compose.gateway.yml must set {name} for both gateways")
    for config_name in PROFILE_CONFIGS:
        config = effective_config(root, config_name)
        if "modules/guardrails/prompt-injection.yaml" not in stack_yaml.sequence(config.get("include")):
            failures.append(f"{config_name} does not include the prompt-injection guardrail")
        defaults = stack_yaml.mapping(_litellm_settings(config).get("default_key_generate_params"))
        if not all(_positive_int(defaults.get(key)) for key in ("max_parallel_requests", "rpm_limit")):
            failures.append(f"{config_name} must set default per-key request limits")
    failures.extend(creation_default_failures(root))
    failures.extend(xberg_client_failures(root))
    return failures


CREATION_DEFAULT_KEYS: Mapping[str, tuple[str, ...]] = {
    "default_team_params": ("max_budget", "budget_duration", "rpm_limit"),
    "default_internal_user_params": ("user_role", "max_budget", "budget_duration"),
}


def creation_default_failures(root: Path) -> list[str]:
    """Keep team and user creation defaults in the shared base config only.

    The YAML owns these keys, so the admin UI cannot change them and a database
    restore does not either. Setting them once, in config.base.yaml, keeps the
    two profiles identical, so a dev-to-prod move cannot leave them apart.
    """
    failures: list[str] = []
    settings = _litellm_settings(stack_yaml.mapping(stack_yaml.load(root / "litellm" / BASE_CONFIG)))
    for key, fields in CREATION_DEFAULT_KEYS.items():
        block = settings.get(key)
        if not isinstance(block, dict) or any(block.get(field) in (None, "") for field in fields):
            failures.append(f"{BASE_CONFIG} must set litellm_settings.{key} ({', '.join(fields)})")
        elif "user_role" in block and block["user_role"] != "internal_user":
            failures.append(f"{BASE_CONFIG} {key} must default new users to internal_user")
        for name in PROFILE_CONFIGS:
            profile = _litellm_settings(stack_yaml.mapping(stack_yaml.load(root / "litellm" / name)))
            if key in profile:
                failures.append(f"litellm_settings.{key} belongs in {BASE_CONFIG} only, not in {name}")
    return failures


def xberg_client_failures(root: Path) -> list[str]:
    """Both gateways must send Xberg its token, read from the environment, never written here."""
    failures: list[str] = []
    for name in PROFILE_CONFIGS:
        servers = stack_yaml.mapping(effective_config(root, name).get("mcp_servers"))
        xberg = stack_yaml.mapping(servers.get("xberg"))
        if xberg.get("auth_type") != "bearer_token" or xberg.get("auth_value") != "os.environ/XBERG_API_TOKEN":
            failures.append(f"{name} must call xberg with auth_type bearer_token and auth_value os.environ/XBERG_API_TOKEN")
    return failures


PII_ASSIST_MODEL = "pii-assist"

# The example A2A agent (agents profile): its two inbound model names, and the
# tag that exempts its own model calls only together with its exact key alias
# (callers can set any tag, but not another key's alias).
AGENT_PII_EXEMPT_MODELS = ["a2a/weather-agent", "a2a_agent/Weather Agent"]
AGENT_PII_EXEMPT_KEYS = ["weather-agent"]
AGENT_PII_EXEMPT_TAGS = ["agent-pii-exempt"]


# The only allowed content of litellm/modules/policies/eu-data-protection.yaml,
# apart from the description texts, which must be present.
DATA_PROTECTION_POLICY: Mapping[str, Any] = {
    "policies": {
        "eu-data-protection": {"guardrails": {"add": ["pii-assist", "presidio-pii", "pii-restore"]}},
        "local-pii-assist": {"guardrails": {"add": []}},
        "agent-pii-exempt": {"guardrails": {"add": []}},
    },
    "policy_attachments": [
        {"policy": "eu-data-protection", "scope": "*", "default": True},
        {"policy": "local-pii-assist", "models": [PII_ASSIST_MODEL]},
        {"policy": "agent-pii-exempt", "models": AGENT_PII_EXEMPT_MODELS},
        {"policy": "agent-pii-exempt", "keys": AGENT_PII_EXEMPT_KEYS, "tags": AGENT_PII_EXEMPT_TAGS},
    ],
}


def data_protection_policy_failures(source: str) -> list[str]:
    """Keep Presidio masking on every request except two reviewed exemptions.

    The global attachment is a default (it applies when nothing else matches), so
    any other attachment would silently remove masking from the requests it
    matches. Only these are allowed: the on-host detection model, which must
    see text unmasked, and the example weather agent, whose inbound calls match
    by model name and whose own model calls match only by its tag together with
    its exact key alias, never by a tag alone. pii-assist must run before
    presidio-pii, and pii-restore (which puts reversibly masked values back
    into the response) after it.
    """
    try:
        parsed = stack_yaml.loads(source)
    except stack_yaml.YamlUnavailableError:
        raise
    except Exception:
        parsed = None
    policy = stack_yaml.mapping(parsed)
    policies = stack_yaml.mapping(policy.get("policies"))
    descriptions = [stack_yaml.mapping(item).get("description") for item in policies.values()]
    without_descriptions = {
        "policies": {
            name: {key: value for key, value in stack_yaml.mapping(item).items() if key != "description"}
            for name, item in policies.items()
        },
        "policy_attachments": policy.get("policy_attachments"),
    }
    if (
        set(policy) == set(DATA_PROTECTION_POLICY)
        and all(isinstance(text, str) and text.strip() for text in descriptions)
        and without_descriptions == DATA_PROTECTION_POLICY
    ):
        return []
    return [
        "litellm/modules/policies/eu-data-protection.yaml must attach eu-data-protection "
        "(pii-assist, presidio-pii, then pii-restore) as the global default and exempt only the "
        f"{PII_ASSIST_MODEL} model and the weather agent (its inbound models, and its key alias "
        "together with its tag); any other attachment would remove masking from the requests it matches"
    ]
