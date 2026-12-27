"""The gateway's optional integrations and capabilities, as data.

prepare_runtime_config.py walks these registries instead of hard-coding each
feature, so adding one means adding an entry here (and its module), not
editing the launcher.

Integrations connect the gateway to an optional profile's service (Lens, Browser).
Each has a switch variable:

- ``on``: required. The gateway refuses to start when the service does not
  resolve on the Compose network or its credentials are missing.
- ``off``: never enabled, even while the profile runs.
- ``auto`` (default): enabled while the service resolves at start, as before
  the switches existed. Recreate the gateway after starting or stopping the
  profile.

Capabilities are bundles of LiteLLM settings in modules/capabilities/, one per
dev-to-prod register entry (docs/dev-to-prod-promotion-register.md). A profile
config lists the ones it uses in ``x-capabilities``; config_layers adds each
with the capabilities it requires. LITELLM_CAPABILITIES can narrow that list
for one gateway but never extend it: enabling a capability is a reviewed
config change.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Mapping, MutableMapping, Sequence

SWITCH_VALUES = ("auto", "on", "off")
CAPABILITIES_ENV = "LITELLM_CAPABILITIES"

Config = dict[str, Any]
Environment = MutableMapping[str, str]


@dataclass(frozen=True)
class Integration:
    name: str
    switch: str
    profile: str
    detect: Callable[[], bool]
    enable: Callable[[Config, Environment], None]
    disable: Callable[[Config, Environment], None]


@dataclass(frozen=True)
class IntegrationState:
    name: str
    enabled: bool
    reason: str


def switch_value(integration: Integration, environ: Mapping[str, str]) -> str:
    value = environ.get(integration.switch, "").strip().lower() or "auto"
    if value not in SWITCH_VALUES:
        raise ValueError(f"{integration.switch} must be one of {', '.join(SWITCH_VALUES)}, not {value!r}")
    return value


def apply_integrations(
    integrations: Sequence[Integration], config: Config, environ: Environment
) -> list[IntegrationState]:
    """Enable or disable each integration according to its switch."""
    states: list[IntegrationState] = []
    for integration in integrations:
        value = switch_value(integration, environ)
        if value == "off":
            enabled, reason = False, f"{integration.switch}=off"
        elif value == "on":
            if not integration.detect():
                raise ValueError(
                    f"{integration.switch}=on but {integration.name} is not running; start the "
                    f"{integration.profile} profile first, or set {integration.switch}=off"
                )
            enabled, reason = True, f"{integration.switch}=on"
        else:
            enabled = integration.detect()
            reason = f"auto: the {integration.profile} profile is {'running' if enabled else 'not running'}"
        (integration.enable if enabled else integration.disable)(config, environ)
        states.append(IntegrationState(integration.name, enabled, reason))
    return states


def selected_capabilities(declared: Sequence[str], environ: Mapping[str, str]) -> list[str] | None:
    """The capabilities LITELLM_CAPABILITIES keeps, or None when it is unset."""
    raw = environ.get(CAPABILITIES_ENV)
    if raw is None or not raw.strip():
        return None
    names = [] if raw.strip().lower() == "none" else [name.strip() for name in raw.split(",") if name.strip()]
    unknown = sorted(set(names) - set(declared))
    if unknown:
        raise ValueError(
            f"{CAPABILITIES_ENV} may only narrow this gateway's x-capabilities "
            f"({', '.join(declared) or 'none'}); not declared: {', '.join(unknown)}"
        )
    return names


def skipped_capabilities(
    capabilities: Sequence[Mapping[str, Any]], environ: Mapping[str, str], selected: Sequence[str] | None
) -> list[str]:
    """Capabilities left out because a ``skip_without`` setting is empty.

    Such a capability (BGE-M3 embeddings without the bge-m3 profile) and every
    capability that requires it are skipped, so the gateway starts without
    them. Naming any of them in LITELLM_CAPABILITIES keeps them, and the
    gateway then fails closed on the missing setting.
    """
    if selected is not None:
        return []
    skipped: list[str] = []
    for capability in capabilities:  # in dependency order: requirements first
        missing = any(not environ.get(name, "").strip() for name in capability.get("skip_without", []))
        if missing or any(name in skipped for name in capability.get("requires", [])):
            skipped.append(capability["name"])
    return skipped


def missing_capability_environment(capabilities: Sequence[Mapping[str, Any]], environ: Mapping[str, str]) -> list[str]:
    """Problems with the environment the enabled capabilities need."""
    problems: list[str] = []
    for capability in capabilities:
        missing = [name for name in capability.get("env", []) if not environ.get(name, "").strip()]
        if missing:
            problems.append(f"capability {capability['name']} needs {', '.join(missing)}")
    return problems
