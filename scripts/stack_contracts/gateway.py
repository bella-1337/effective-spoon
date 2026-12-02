"""LiteLLM guardrail, key and creation default, and data-protection contracts."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

import stack_yaml


def _litellm_settings(config: Mapping[str, Any]) -> dict[str, Any]:
    return stack_yaml.mapping(config.get("litellm_settings"))


def _positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _guardrail_params(source: Any, name: str) -> dict[str, Any]:
    for guardrail in stack_yaml.sequence(stack_yaml.mapping(source).get("guardrails")):
        if stack_yaml.mapping(guardrail).get("guardrail_name") == name:
            return stack_yaml.mapping(guardrail.get("litellm_params"))
    return {}


def litellm_guardrail_failures(root: Path) -> list[str]:
    """Keep the prompt-injection screen, Presidio chunking, and key safety nets wired."""
    failures: list[str] = []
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
    for config_name in ("config.prod.yaml", "config.dev.yaml"):
        config = stack_yaml.mapping(stack_yaml.load(root / "litellm" / config_name))
        if "modules/guardrails/prompt-injection.yaml" not in stack_yaml.sequence(config.get("include")):
            failures.append(f"{config_name} does not include the prompt-injection guardrail")
        defaults = stack_yaml.mapping(_litellm_settings(config).get("default_key_generate_params"))
        if not all(_positive_int(defaults.get(key)) for key in ("max_parallel_requests", "rpm_limit")):
            failures.append(f"{config_name} must set default per-key request limits")
    failures.extend(creation_default_failures(root))
    return failures


CREATION_DEFAULT_KEYS: Mapping[str, tuple[str, ...]] = {
    "default_team_params": ("max_budget", "budget_duration", "rpm_limit"),
    "default_internal_user_params": ("user_role", "max_budget", "budget_duration"),
}


def creation_default_failures(root: Path) -> list[str]:
    """Keep team and user creation defaults set, and the same, in both profiles.

    The YAML owns these keys, so the admin UI cannot change them and a database
    restore does not either; a dev-to-prod move carries them only through
    config.prod.yaml, so a drift between the files would go unnoticed.
    """
    failures: list[str] = []
    values: dict[str, dict[str, Any]] = {}
    for config_name in ("config.prod.yaml", "config.dev.yaml"):
        settings = _litellm_settings(stack_yaml.mapping(stack_yaml.load(root / "litellm" / config_name)))
        values[config_name] = {}
        for key, fields in CREATION_DEFAULT_KEYS.items():
            block = settings.get(key)
            values[config_name][key] = block
            if not isinstance(block, dict) or any(block.get(field) in (None, "") for field in fields):
                failures.append(f"{config_name} must set litellm_settings.{key} ({', '.join(fields)})")
            elif "user_role" in block and block["user_role"] != "internal_user":
                failures.append(f"{config_name} {key} must default new users to internal_user")
    for key in CREATION_DEFAULT_KEYS:
        if values["config.prod.yaml"][key] != values["config.dev.yaml"][key]:
            failures.append(f"litellm_settings.{key} differs between config.prod.yaml and config.dev.yaml")
    return failures


PII_ASSIST_MODEL = "pii-assist"


# The only allowed content of litellm/modules/policies/eu-data-protection.yaml,
# apart from the description texts, which must be present.
DATA_PROTECTION_POLICY: Mapping[str, Any] = {
    "policies": {
        "eu-data-protection": {"guardrails": {"add": ["pii-assist", "presidio-pii", "pii-restore"]}},
        "local-pii-assist": {"guardrails": {"add": []}},
    },
    "policy_attachments": [
        {"policy": "eu-data-protection", "scope": "*", "default": True},
        {"policy": "local-pii-assist", "models": [PII_ASSIST_MODEL]},
    ],
}


def data_protection_policy_failures(source: str) -> list[str]:
    """Keep Presidio masking on every request except the local pii-assist model's.

    The global attachment is a default (it applies when nothing else matches), so
    any other attachment would silently remove masking from the requests it
    matches. The only other one allowed exempts the on-host detection model,
    which must see text unmasked; pii-assist must run before presidio-pii, and
    pii-restore (which puts reversibly masked values back into the response)
    after it.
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
        f"{PII_ASSIST_MODEL} model; any other attachment would remove masking from the "
        "requests it matches"
    ]
