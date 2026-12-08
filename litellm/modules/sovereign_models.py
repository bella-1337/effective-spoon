"""Build the LiteLLM model list from environment variables, locked to one region.

The stack's central setting is DATA_SOVEREIGNTY_REGION. Every cloud model is
declared in the environment, and none is required: with no provider models set,
the gateway starts without cloud models. Each provider is enabled only when its
model list is set, and then fails closed when its credentials are missing or
its location would let a prompt leave the chosen region.

The generated entries hold only os.environ/ references, never secret values,
so the runtime config written to disk contains no credentials.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Mapping

REGION_ENV = "DATA_SOVEREIGNTY_REGION"
SECRETS_DIR = PurePosixPath("/app/secrets")
DEFAULT_AZURE_API_VERSION = "2025-04-01-preview"
TIERS = ("SIMPLE", "MEDIUM", "COMPLEX", "REASONING")
# Each complexity router: (model name, prefix of its own model settings).
# Every router reads the shared CLAUDE_ROUTER_* classifier, keyword, and flag
# settings below; only the default and tier models are its own.
ROUTERS = (
    ("claude-router", "CLAUDE_ROUTER"),
    ("claude-router-high-complexity", "CLAUDE_ROUTER_HIGH_COMPLEXITY"),
    ("claude-router-max-complexity", "CLAUDE_ROUTER_MAX_COMPLEXITY"),
)
ROUTER_NAMES = frozenset(name for name, _ in ROUTERS)
# Names the static configs already use for self-hosted and internal models.
RESERVED_MODEL_NAMES = frozenset({"strands-decider", "bge-m3", "test-model", *ROUTER_NAMES})
# LiteLLM maps reasoning_effort to adaptive thinking with output_config.effort
# on current Claude models, and to each provider's own effort setting elsewhere.
REASONING_EFFORTS = ("low", "medium", "high", "xhigh", "max")
EFFORT_VARIANTS_ENV = "MODEL_EFFORT_VARIANTS"
DECIDER_API_BASE_ENV = "STRANDS_DECIDER_API_BASE"
DECIDER_MODEL_NAME = "strands-decider"
# coding-router became claude-router; a leftover value must stop the gateway,
# not silently remove the router that clients call.
LEGACY_ROUTER_ENV = "CODING_ROUTER_DEFAULT_MODEL"
MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
BEDROCK_MODEL_ID = re.compile(r"[a-z0-9-]+\.[A-Za-z0-9._:-]+")
AZURE_DEPLOYMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
VERTEX_MODEL_ID = re.compile(r"[a-z0-9][a-z0-9.@_-]{0,127}")
CREDENTIALS_FILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
# Bedrock profile prefixes that route across geographies (or worldwide).
BEDROCK_ROUTING_PREFIXES = ("global.", "us.", "eu.", "apac.", "jp.", "au.", "ca.", "us-gov.")
DEFAULT_CLASSIFIER_TIMEOUT_MS = 3000
MAX_TIER_KEYWORDS = 50
ROUTER_KEYWORD = re.compile(r"[^\x00-\x1f\x7f,]{1,100}")
FLAG_VALUES = {"": False, "false": False, "0": False, "no": False, "true": True, "1": True, "yes": True}
# Settings every enabled router shares; they need at least one router.
SHARED_ROUTER_SETTINGS = (
    *(f"CLAUDE_ROUTER_{tier}_KEYWORDS" for tier in TIERS),
    "CLAUDE_ROUTER_CLASSIFIER", "CLAUDE_ROUTER_CLASSIFIER_TIMEOUT_MS", "CLAUDE_ROUTER_ADAPTIVE",
    "CLAUDE_ROUTER_SESSION_AFFINITY", "CLAUDE_ROUTER_STALL_ESCALATION",
)
# Every router setting, for Compose and the documentation contract.
ROUTER_SETTINGS = (
    *(
        name
        for _, prefix in ROUTERS
        for name in (f"{prefix}_DEFAULT_MODEL", *(f"{prefix}_{tier}_MODEL" for tier in TIERS))
    ),
    *SHARED_ROUTER_SETTINGS,
)


@dataclass(frozen=True)
class RegionPolicy:
    """Provider locations whose processing stays inside one region."""

    description: str
    # Bedrock geographic inference-profile prefix for this region.
    bedrock_profile: str
    # Source Regions from which that profile routes only to Regions in this
    # region. Some sources add outside Regions (for example eu-west-2 adds
    # London and eu-central-2 adds Zurich to the "eu" profile).
    bedrock_source_regions: frozenset[str]
    # Azure regions whose Data Zone deployments process inside this region.
    azure_regions: frozenset[str]
    # Vertex AI multi-region and single-region locations inside this region.
    vertex_locations: frozenset[str]


REGION_POLICIES: Mapping[str, RegionPolicy] = {
    "eu": RegionPolicy(
        description="European Union member states",
        bedrock_profile="eu",
        bedrock_source_regions=frozenset({
            "eu-central-1", "eu-north-1", "eu-south-1", "eu-south-2", "eu-west-1", "eu-west-3",
        }),
        azure_regions=frozenset({
            "francecentral", "germanywestcentral", "italynorth", "northeurope",
            "polandcentral", "spaincentral", "swedencentral", "westeurope",
        }),
        vertex_locations=frozenset({
            "eu", "europe-central2", "europe-north1", "europe-north2", "europe-southwest1",
            "europe-west1", "europe-west3", "europe-west4", "europe-west8", "europe-west9",
            "europe-west10", "europe-west12",
        }),
    ),
    "us": RegionPolicy(
        description="United States",
        bedrock_profile="us",
        bedrock_source_regions=frozenset({"us-east-1", "us-east-2", "us-west-1", "us-west-2"}),
        azure_regions=frozenset({
            "centralus", "eastus", "eastus2", "northcentralus", "southcentralus",
            "westus", "westus2", "westus3",
        }),
        vertex_locations=frozenset({
            "us", "us-central1", "us-east1", "us-east4", "us-east5", "us-south1",
            "us-west1", "us-west2", "us-west3", "us-west4",
        }),
    ),
}


def region_policy(environ: Mapping[str, str]) -> tuple[str, RegionPolicy]:
    region = environ.get(REGION_ENV, "").strip().lower()
    if region not in REGION_POLICIES:
        raise ValueError(
            f"{REGION_ENV} must be one of: {', '.join(sorted(REGION_POLICIES))}"
        )
    return region, REGION_POLICIES[region]


def parse_list(environ: Mapping[str, str], name: str, pattern: re.Pattern[str]) -> list[tuple[str | None, str]]:
    """Parse a comma-separated list of ``value`` or ``model-name=value`` items."""
    items: list[tuple[str | None, str]] = []
    for raw in environ.get(name, "").split(","):
        item = raw.strip()
        if not item:
            continue
        alias, separator, value = item.partition("=")
        alias, value = (alias.strip(), value.strip()) if separator else (None, alias.strip())
        if alias is not None and not MODEL_NAME.fullmatch(alias):
            raise ValueError(f"{name}: invalid model name {alias!r}")
        if not pattern.fullmatch(value):
            raise ValueError(f"{name}: invalid entry {value!r}")
        items.append((alias, value))
    return items


def require(environ: Mapping[str, str], provider: str, names: tuple[str, ...]) -> None:
    missing = [name for name in names if not environ.get(name, "").strip()]
    if missing:
        raise ValueError(f"{provider} models are set but these variables are missing: {', '.join(missing)}")


def require_location(provider: str, name: str, value: str, allowed: frozenset[str], region: str) -> None:
    if value not in allowed:
        raise ValueError(
            f"{name}={value!r} can process {provider} requests outside {REGION_ENV}={region}; "
            f"use one of: {', '.join(sorted(allowed))}"
        )


def bedrock_models(environ: Mapping[str, str], region: str, policy: RegionPolicy) -> list[dict[str, Any]]:
    models = parse_list(environ, "BEDROCK_MODELS", BEDROCK_MODEL_ID)
    if not models:
        return []
    require(environ, "Bedrock", ("BEDROCK_AWS_REGION", "BEDROCK_ACCESS_KEY_ID", "BEDROCK_SECRET_ACCESS_KEY"))
    source = environ["BEDROCK_AWS_REGION"].strip()
    require_location("Bedrock", "BEDROCK_AWS_REGION", source, policy.bedrock_source_regions, region)
    entries = []
    for alias, model_id in models:
        if model_id.startswith(BEDROCK_ROUTING_PREFIXES):
            raise ValueError(
                f"BEDROCK_MODELS: give {model_id!r} without its routing prefix; "
                f"the {region!r} inference profile is added for you"
            )
        entries.append({
            "model_name": alias or model_id.split(".", 1)[1],
            "litellm_params": {
                "model": f"bedrock/converse/{policy.bedrock_profile}.{model_id}",
                "aws_region_name": source,
                "aws_access_key_id": "os.environ/BEDROCK_ACCESS_KEY_ID",
                "aws_secret_access_key": "os.environ/BEDROCK_SECRET_ACCESS_KEY",
            },
        })
    return entries


def azure_models(environ: Mapping[str, str], region: str, policy: RegionPolicy) -> list[dict[str, Any]]:
    deployments = parse_list(environ, "AZURE_OPENAI_DEPLOYMENTS", AZURE_DEPLOYMENT)
    if not deployments:
        return []
    require(environ, "Azure OpenAI", ("AZURE_OPENAI_REGION", "AZURE_OPENAI_API_BASE", "AZURE_OPENAI_API_KEY"))
    resource_region = environ["AZURE_OPENAI_REGION"].strip().lower()
    require_location("Azure OpenAI", "AZURE_OPENAI_REGION", resource_region, policy.azure_regions, region)
    if not environ["AZURE_OPENAI_API_BASE"].strip().startswith("https://"):
        raise ValueError("AZURE_OPENAI_API_BASE must be an https:// URL")
    api_version = "os.environ/AZURE_OPENAI_API_VERSION" if environ.get("AZURE_OPENAI_API_VERSION", "").strip() else DEFAULT_AZURE_API_VERSION
    return [
        {
            "model_name": alias or deployment,
            "litellm_params": {
                "model": f"azure/{deployment}",
                "api_base": "os.environ/AZURE_OPENAI_API_BASE",
                "api_key": "os.environ/AZURE_OPENAI_API_KEY",
                "api_version": api_version,
            },
        }
        for alias, deployment in deployments
    ]


def vertex_models(
    environ: Mapping[str, str], region: str, policy: RegionPolicy, secrets_dir: PurePosixPath
) -> list[dict[str, Any]]:
    models = parse_list(environ, "VERTEX_MODELS", VERTEX_MODEL_ID)
    if not models:
        return []
    require(environ, "Vertex AI", ("VERTEX_LOCATION", "VERTEX_PROJECT", "VERTEX_CREDENTIALS_FILE"))
    location = environ["VERTEX_LOCATION"].strip().lower()
    require_location("Vertex AI", "VERTEX_LOCATION", location, policy.vertex_locations, region)
    file_name = environ["VERTEX_CREDENTIALS_FILE"].strip()
    if not CREDENTIALS_FILE_NAME.fullmatch(file_name):
        raise ValueError("VERTEX_CREDENTIALS_FILE must be a file name inside PROVIDER_SECRETS_DIR, not a path")
    credentials = str(secrets_dir / file_name)
    return [
        {
            "model_name": alias or model_id,
            "litellm_params": {
                "model": f"vertex_ai/{model_id}",
                "vertex_location": location,
                "vertex_project": "os.environ/VERTEX_PROJECT",
                "vertex_credentials": credentials,
            },
        }
        for alias, model_id in models
    ]


def env_flag(environ: Mapping[str, str], name: str) -> bool:
    value = environ.get(name, "").strip().lower()
    if value in FLAG_VALUES:
        return FLAG_VALUES[value]
    raise ValueError(f"{name} must be true or false")


def env_int(environ: Mapping[str, str], name: str, default: int, minimum: int, maximum: int) -> int:
    value = environ.get(name, "").strip()
    if not value:
        return default
    if not value.isdigit() or not minimum <= int(value) <= maximum:
        raise ValueError(f"{name} must be a whole number from {minimum} to {maximum}")
    return int(value)


def tier_keywords(environ: Mapping[str, str], name: str) -> list[str]:
    keywords = [item.strip() for item in environ.get(name, "").split(",") if item.strip()]
    if len(keywords) > MAX_TIER_KEYWORDS:
        raise ValueError(f"{name}: at most {MAX_TIER_KEYWORDS} keywords")
    for keyword in keywords:
        if not ROUTER_KEYWORD.fullmatch(keyword):
            raise ValueError(f"{name}: invalid keyword {keyword!r}")
    return keywords


def router_classifier(environ: Mapping[str, str]) -> dict[str, Any]:
    """Classifier settings: Strands Decider with a short timeout, or the call-free heuristic.

    The Strands Decider is the default only while STRANDS_DECIDER_API_BASE is
    set; without the GPU host the routers use the heuristic.
    """
    decider_configured = bool(environ.get(DECIDER_API_BASE_ENV, "").strip())
    classifier = environ.get("CLAUDE_ROUTER_CLASSIFIER", "").strip().lower() or (
        DECIDER_MODEL_NAME if decider_configured else "heuristic"
    )
    if classifier == "d3-mini":
        raise ValueError(
            f"CLAUDE_ROUTER_CLASSIFIER=d3-mini was removed; use {DECIDER_MODEL_NAME} "
            f"(with {DECIDER_API_BASE_ENV}) or heuristic"
        )
    if classifier == DECIDER_MODEL_NAME and not decider_configured:
        raise ValueError(f"CLAUDE_ROUTER_CLASSIFIER={DECIDER_MODEL_NAME} needs {DECIDER_API_BASE_ENV}")
    timeout_ms = env_int(environ, "CLAUDE_ROUTER_CLASSIFIER_TIMEOUT_MS", DEFAULT_CLASSIFIER_TIMEOUT_MS, 100, 30000)
    if classifier == "heuristic":
        if environ.get("CLAUDE_ROUTER_CLASSIFIER_TIMEOUT_MS", "").strip():
            raise ValueError(
                f"CLAUDE_ROUTER_CLASSIFIER_TIMEOUT_MS applies only to CLAUDE_ROUTER_CLASSIFIER={DECIDER_MODEL_NAME}"
            )
        return {"classifier_type": "heuristic"}
    if classifier != DECIDER_MODEL_NAME:
        raise ValueError(f"CLAUDE_ROUTER_CLASSIFIER must be {DECIDER_MODEL_NAME} or heuristic")
    return {
        "classifier_type": "oss_classifier",
        "opensource_classifier_config": {"deployment_name": DECIDER_MODEL_NAME, "timeout_ms": timeout_ms},
        # A timed-out or failed classification is scored locally instead of
        # sending every such request to the default model.
        "classifier_fallback": "heuristic",
    }


def effort_variants(environ: Mapping[str, str], entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return MODEL_EFFORT_VARIANTS entries: a provider model at a fixed reasoning effort.

    Each item is ``variant-name=model-name:effort``. The variant copies the
    named model's region-checked parameters and adds only reasoning_effort, so
    a router tier can ask for, say, Sonnet with deeper thinking without a
    second provider deployment.
    """
    by_name = {entry["model_name"]: entry for entry in entries}
    variants = []
    for raw in environ.get(EFFORT_VARIANTS_ENV, "").split(","):
        item = raw.strip()
        if not item:
            continue
        name, separator, target = (part.strip() for part in item.partition("="))
        base, colon, effort = (part.strip() for part in target.rpartition(":"))
        if not separator or not colon or not MODEL_NAME.fullmatch(name):
            raise ValueError(f"{EFFORT_VARIANTS_ENV}: write {item!r} as variant-name=model-name:effort")
        if base not in by_name:
            raise ValueError(f"{EFFORT_VARIANTS_ENV}: {base!r} is not a configured provider model")
        if effort not in REASONING_EFFORTS:
            raise ValueError(f"{EFFORT_VARIANTS_ENV}: effort for {name!r} must be one of: {', '.join(REASONING_EFFORTS)}")
        variants.append({
            "model_name": name,
            "litellm_params": {**by_name[base]["litellm_params"], "reasoning_effort": effort},
        })
    return variants


def model_pool(environ: Mapping[str, str], name: str, available: set[str]) -> list[str]:
    pool = list(dict.fromkeys(item.strip() for item in environ.get(name, "").split(",") if item.strip()))
    for model in pool:
        if model not in available:
            raise ValueError(f"{name}: {model!r} is not a configured provider model")
    return pool


def shared_router_config(environ: Mapping[str, str]) -> dict[str, Any]:
    """Classifier, keyword, and flag settings every router uses."""
    keyword_rules = [
        {"keywords": keywords, "tier": tier}
        for tier in TIERS
        if (keywords := tier_keywords(environ, f"CLAUDE_ROUTER_{tier}_KEYWORDS"))
    ]
    session_affinity = env_flag(environ, "CLAUDE_ROUTER_SESSION_AFFINITY")
    stall_escalation = env_flag(environ, "CLAUDE_ROUTER_STALL_ESCALATION")
    if session_affinity and stall_escalation:
        raise ValueError(
            "CLAUDE_ROUTER_SESSION_AFFINITY and CLAUDE_ROUTER_STALL_ESCALATION cannot both be true; "
            "a pinned session is never reclassified, so a stall could not be detected"
        )
    config: dict[str, Any] = {
        **router_classifier(environ),
        "adaptive": env_flag(environ, "CLAUDE_ROUTER_ADAPTIVE"),
        "session_affinity": session_affinity,
        "stall_escalation_enabled": stall_escalation,
        # Both only act on a request that would otherwise fail: a prompt larger
        # than every model of its tier, or an image sent to a text-only model.
        "enable_context_window_escalation": True,
        "modality_routing": True,
        "modality_pin_override": True,
    }
    if keyword_rules:
        config["keyword_tier_rules"] = keyword_rules
    return config


def claude_routers(environ: Mapping[str, str], available: set[str]) -> list[dict[str, Any]]:
    """Return one complexity-router entry for each router whose DEFAULT_MODEL is set.

    Every model a tier names must be a generated provider model or effort
    variant, so routing can only choose between deployments that already
    passed the region check.
    """
    if environ.get(LEGACY_ROUTER_ENV, "").strip():
        raise ValueError(
            f"{LEGACY_ROUTER_ENV} is no longer read: coding-router is now claude-router; "
            "rename every CODING_ROUTER_* setting to CLAUDE_ROUTER_*"
        )
    routers = []
    for model_name, prefix in ROUTERS:
        default = environ.get(f"{prefix}_DEFAULT_MODEL", "").strip()
        tier_names = [f"{prefix}_{tier}_MODEL" for tier in TIERS]
        if not default:
            stray = [name for name in tier_names if environ.get(name, "").strip()]
            if stray:
                raise ValueError(f"{', '.join(stray)} need {prefix}_DEFAULT_MODEL")
            continue
        if default not in available:
            raise ValueError(f"{prefix}_DEFAULT_MODEL={default!r} is not a configured provider model")
        tiers: dict[str, str | list[str]] = {}
        for tier, name in zip(TIERS, tier_names):
            pool = model_pool(environ, name, available)
            tiers[tier] = pool[0] if len(pool) == 1 else pool or default
        routers.append((model_name, default, tiers))
    if not routers:
        stray = [
            name for name in SHARED_ROUTER_SETTINGS
            if environ.get(name, "").strip().lower() not in ("", "false", "0", "no")
        ]
        if stray:
            raise ValueError(
                f"{', '.join(stray)} only configure the Claude routers, and no router is enabled: set "
                "CLAUDE_ROUTER_DEFAULT_MODEL (or CLAUDE_ROUTER_HIGH_COMPLEXITY_DEFAULT_MODEL or "
                "CLAUDE_ROUTER_MAX_COMPLEXITY_DEFAULT_MODEL) to a provider model from BEDROCK_MODELS, "
                "AZURE_OPENAI_DEPLOYMENTS, or VERTEX_MODELS, or leave these settings empty"
            )
        return []
    shared = shared_router_config(environ)
    return [
        {
            "model_name": model_name,
            "litellm_params": {
                "model": "auto_router/complexity_router",
                "complexity_router_default_model": default,
                "complexity_router_config": {**shared, "tiers": tiers},
            },
        }
        for model_name, default, tiers in routers
    ]


def sovereign_model_list(
    environ: Mapping[str, str], secrets_dir: PurePosixPath = SECRETS_DIR
) -> tuple[str, list[dict[str, Any]]]:
    """Return (region, generated model entries) or raise ValueError."""
    region, policy = region_policy(environ)
    entries = [
        *bedrock_models(environ, region, policy),
        *azure_models(environ, region, policy),
        *vertex_models(environ, region, policy, secrets_dir),
    ]
    entries += effort_variants(environ, entries)
    names = [entry["model_name"] for entry in entries]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        raise ValueError(f"model names are configured twice: {', '.join(duplicates)}; set model-name=ID aliases")
    reserved = sorted(RESERVED_MODEL_NAMES.intersection(names))
    if reserved:
        raise ValueError(f"model names are reserved by the stack: {', '.join(reserved)}")
    return region, [*entries, *claude_routers(environ, set(names))]
