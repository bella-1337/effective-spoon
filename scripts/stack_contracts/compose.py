"""Contracts on the rendered Compose model and the profile split."""

from __future__ import annotations

import ipaddress
import json
import re
from pathlib import Path
from typing import Any, Mapping

from maintenance_common import (
    ROOT,
    compose_capture,
    env_file_is_present,
)
import stack_yaml
import xberg_allowlist
from stack_contracts.edge import edge_and_abuse_compose_failures
from stack_contracts.public_surface import branding_failures, public_hostname_failures


COMPOSE_PROFILES = (
    "prod",
    "dev",
    "demo",
    "security",
    "lens",
    "openwebui",
    "bge-m3",
    "docs",
    "semantic-cache",
    "vector-store",
    "agents",
    "browser",
)




LENS_SERVICES = ("lens-preflight", "lens-clickhouse", "lens")


LENS_CORE_ENV_KEYS = frozenset({"LITELLM_LENS_SERVICE_TOKEN", "LENS_GATEWAY_SECRET"})


# Open WebUI (openwebui profile): its preflight, its database bootstrap in the
# shared PostgreSQL, and the web application itself.
OPENWEBUI_SERVICES = ("openwebui-preflight", "openwebui-db-init", "openwebui")


# Settings that keep Open WebUI on the region-locked production gateway, with
# forwarded user identity, and send its own web fetches through Xberg's egress
# proxy.
OPENWEBUI_REQUIRED_ENVIRONMENT = {
    "OPENAI_API_BASE_URL": "http://litellm-prod:4000/v1",
    "ENABLE_OLLAMA_API": "false",
    "ENABLE_FORWARD_USER_INFO_HEADERS": "true",
    "OFFLINE_MODE": "true",
    "ENABLE_COMMUNITY_SHARING": "false",
    "DEFAULT_USER_ROLE": "pending",
    # Entra SSO settings come from Compose, never the database, and the
    # legacy ID-token cookie stays off.
    "ENABLE_OAUTH_PERSISTENT_CONFIG": "false",
    "ENABLE_OAUTH_ID_TOKEN_COOKIE": "false",
    "WEBUI_SESSION_COOKIE_SECURE": "true",
    "WEBUI_AUTH_COOKIE_SECURE": "true",
    # Web search uses the stack's SearXNG and its snippets only; Open WebUI
    # does not fetch the result pages itself.
    "WEB_SEARCH_ENGINE": "searxng",
    "SEARXNG_QUERY_URL": "http://searxng:8080/search",
    "BYPASS_WEB_SEARCH_WEB_LOADER": "true",
    # Web pages leave through Squid, which takes the place of Open WebUI's own
    # address check; ENABLE_LOCAL_WEB_FETCH turns that check off so Open WebUI
    # can reach the proxy's private address.
    "HTTP_PROXY": "http://xberg-egress-proxy:3128",
    "HTTPS_PROXY": "http://xberg-egress-proxy:3128",
    "ENABLE_LOCAL_WEB_FETCH": "true",
    # Uploaded files are extracted by the sandboxed openwebui-xberg.
    "CONTENT_EXTRACTION_ENGINE": "external",
    "EXTERNAL_DOCUMENT_LOADER_URL": "http://openwebui-xberg:8000",
    # Traces and metrics to Alloy; logs already reach Loki from the container.
    "ENABLE_OTEL": "true",
    "ENABLE_OTEL_TRACES": "true",
    "ENABLE_OTEL_METRICS": "true",
    "ENABLE_OTEL_LOGS": "false",
    "OTEL_EXPORTER_OTLP_ENDPOINT": "http://alloy:4317",
}

# Open WebUI joins xberg-sandbox only to reach openwebui-xberg and the egress
# proxy.
OPENWEBUI_NETWORKS = {"edge", "internal", "xberg-sandbox"}
XBERG_PROXY_ENVIRONMENT = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")

# Open WebUI reaches tool servers only through the production gateway, so its
# key's MCP grant, guardrails, and per-user attribution apply to each call.
OPENWEBUI_TOOL_SERVER_PREFIX = "http://litellm-prod:4000/"


# Open WebUI's licence forbids replacing its logo, favicon, or splash in a
# deployment of more than 50 users without written permission or an enterprise
# licence. It copies them from /app/build/static into its static directory at
# every start, so a mount at either place would replace them.
OPENWEBUI_BRANDING_PATHS = ("/app/build", "/app/backend/open_webui/static")


# On-host BGE-M3 (bge-m3 profile). litellm-dev keeps BGE_M3_API_BASE and
# BGE_M3_API_KEY in .env; the profile's sizing settings live in .env.optional.
BGE_M3_SERVICES = ("bge-m3-preflight", "bge-m3-download", "bge-m3")


BGE_M3_CORE_ENV_KEYS = frozenset({"BGE_M3_API_BASE", "BGE_M3_API_KEY"})


# The model directory names the pinned BAAI/bge-m3 revision.
BGE_M3_MODEL_DIR = re.compile(r"/models/bge-m3/[0-9a-f]{40}")


GATEWAYS = ("litellm-prod", "litellm-dev")


def compose_profile_arguments() -> list[str]:
    return [
        argument
        for profile in COMPOSE_PROFILES
        for argument in ("--profile", profile)
    ]


def load_compose_config(
    env_file: Path,
    optional_env_file: Path | None = None,
) -> dict[str, Any]:
    resolved_optional_env = optional_env_file
    if resolved_optional_env is None:
        local_optional_env = ROOT / ".env.optional"
        # Fall back to the example only when no local file exists; an unsafe
        # local file must fail instead of validating placeholder values.
        resolved_optional_env = (
            local_optional_env
            if env_file_is_present(local_optional_env)
            else ROOT / ".env.optional.example"
        )
    output = compose_capture(
        [
            "--env-file",
            env_file,
            "--env-file",
            resolved_optional_env,
            *compose_profile_arguments(),
            "config",
            "--format",
            "json",
        ]
    )
    parsed = json.loads(output)
    if not isinstance(parsed, dict):
        raise ValueError("Docker Compose returned a non-object configuration")
    return parsed


def required_dependency_names(service: Mapping[str, Any]) -> set[str]:
    depends_on = service.get("depends_on", {})
    if isinstance(depends_on, list):
        return {value for value in depends_on if isinstance(value, str)}
    if not isinstance(depends_on, dict):
        return set()
    return {
        name
        for name, options in depends_on.items()
        if not isinstance(options, dict) or options.get("required", True) is not False
    }


def validate_compose_contracts(config: Mapping[str, Any]) -> list[str]:
    failures: list[str] = []
    services = config.get("services")
    if not isinstance(services, dict):
        return ["Compose configuration has no services object"]

    production = services.get("litellm-prod")
    if not isinstance(production, dict):
        failures.append("Compose configuration has no litellm-prod service")
    else:
        forbidden = required_dependency_names(production) & {"lens", "xberg"}
        if forbidden:
            failures.append(
                "Production LiteLLM still depends on auxiliary services: "
                + ", ".join(sorted(forbidden))
            )

    alloy_proxy = services.get("alloy-docker-proxy")
    alloy_environment = (
        alloy_proxy.get("environment", {}) if isinstance(alloy_proxy, dict) else {}
    )
    if not isinstance(alloy_environment, dict) or str(
        alloy_environment.get("NETWORKS")
    ) != "1":
        failures.append("Alloy Docker discovery lacks read-only network metadata access")

    # Prometheus, Grafana, Loki, and Alloy are the default observability set.
    for name in (
        "prometheus",
        "grafana-db-init",
        "grafana",
        "loki",
        "alloy",
    ):
        service = services.get(name)
        if not isinstance(service, dict):
            failures.append(f"Default observability service is missing: {name}")
        elif service.get("profiles"):
            failures.append(
                f"Default observability service must not require a profile: {name}"
            )

    # The opensearch profile was retired; nothing may bring a service back.
    retired = sorted(name for name in services if "opensearch" in name or name == "data-prepper")
    if retired:
        failures.append("Retired OpenSearch services are defined again: " + ", ".join(retired))

    failures.extend(lens_compose_failures(services))
    failures.extend(xberg_token_failures(services))
    failures.extend(openwebui_compose_failures(services))
    failures.extend(litellm_sso_failures(services))
    failures.extend(bge_m3_compose_failures(services))
    failures.extend(browser_compose_failures(services))
    failures.extend(secret_environment_failures(services))
    failures.extend(docs_compose_failures(services))

    for name in ("image-security-docker-proxy", "image-security-monitor"):
        service = services.get(name)
        if not isinstance(service, dict):
            failures.append(f"Optional image-security service is missing: {name}")
        elif service.get("profiles") != ["security"]:
            failures.append(
                f"Optional image-security service must stay in the security profile: {name}"
            )

    xberg = services.get("xberg")
    if not isinstance(xberg, dict):
        failures.append("Compose configuration has no xberg service")
    else:
        xberg_environment = xberg.get("environment", {})
        no_proxy = (
            str(xberg_environment.get("NO_PROXY", ""))
            if isinstance(xberg_environment, dict)
            else ""
        )
        healthcheck = xberg.get("healthcheck", {})
        health_test = (
            healthcheck.get("test", []) if isinstance(healthcheck, dict) else []
        )
        health_command = (
            " ".join(str(value) for value in health_test)
            if isinstance(health_test, list)
            else ""
        )
        if "127.0.0.1" not in no_proxy:
            failures.append("Xberg loopback health traffic is not excluded from its proxy")
        if "--fail" not in health_command:
            failures.append("Xberg healthcheck does not fail on HTTP error responses")
        probe = re.search(r"getent hosts ['\"]?([^'\"\s]+)", health_command)
        if not probe:
            failures.append("Xberg healthcheck does not validate sandbox DNS resolution")
        else:
            try:
                policy = xberg_allowlist.load_policy(ROOT)
            except xberg_allowlist.DestinationError:
                policy = None  # reported by the repository contracts
            # Allowlist mode: the name must be a [[destination]]; denylist
            # mode: it must not be denied by a [[deny]] entry.
            if policy is not None and not xberg_allowlist.host_allowed(policy, probe.group(1)):
                failures.append(
                    f"Xberg healthcheck probes {probe.group(1)}, which the {policy.mode} "
                    "in security/xberg-destinations.toml does not allow; set "
                    "XBERG_HEALTHCHECK_DOMAIN to a name it allows"
                )
        xberg_dns = xberg.get("dns", [])
        if not isinstance(xberg_dns, list) or len(xberg_dns) != 1:
            failures.append("Xberg does not use the sandbox DNS relay")
        if set(xberg.get("networks", {})) != {"xberg-sandbox"}:
            failures.append("Xberg must remain isolated to the xberg-sandbox network")
        command = xberg.get("command", [])
        if (
            not isinstance(command, list)
            or "--config" not in command
            or "/etc/xberg/xberg.toml" not in command
        ):
            failures.append("Xberg does not load its operator-owned SSRF policy")

    xberg_dns_relay = services.get("xberg-dns")
    if not isinstance(xberg_dns_relay, dict):
        failures.append("Compose configuration has no xberg-dns service")
    else:
        relay_networks = xberg_dns_relay.get("networks", {})
        if set(relay_networks) != {"egress", "xberg-sandbox"}:
            failures.append(
                "Xberg DNS relay must connect only to xberg-sandbox and egress"
            )
        sandbox_network = (
            relay_networks.get("xberg-sandbox", {})
            if isinstance(relay_networks, dict)
            else {}
        )
        relay_ip = (
            sandbox_network.get("ipv4_address")
            if isinstance(sandbox_network, dict)
            else None
        )
        xberg_dns = xberg.get("dns", []) if isinstance(xberg, dict) else []
        if (
            not isinstance(relay_ip, str)
            or not relay_ip
            or not isinstance(xberg_dns, list)
            or xberg_dns != [relay_ip]
        ):
            failures.append("Xberg DNS relay does not use the reserved sandbox address")

    searxng = services.get("searxng")
    if not isinstance(searxng, dict):
        failures.append("Compose configuration has no searxng service")
    else:
        if set(searxng.get("networks", {})) != {"internal"}:
            failures.append("SearXNG must stay on the internal network only")
        labels = searxng.get("labels", {})
        label_keys = (
            {str(label).partition("=")[0] for label in labels}
            if isinstance(labels, list)
            else set(labels) if isinstance(labels, dict) else set()
        )
        if any(key.startswith("traefik.") for key in label_keys):
            failures.append("SearXNG must not have a Traefik route")
        if searxng.get("ports"):
            failures.append("SearXNG must not publish host ports")

    # The Loki image is distroless: it has no shell, wget, or curl, so its
    # healthcheck can only run the loki binary itself.
    loki = services.get("loki")
    if isinstance(loki, dict):
        healthcheck = loki.get("healthcheck")
        test = healthcheck.get("test") if isinstance(healthcheck, dict) else None
        if not (
            isinstance(test, list)
            and len(test) >= 2
            and test[0] == "CMD"
            and str(test[1]).rsplit("/", 1)[-1] == "loki"
        ):
            failures.append(
                "Loki healthcheck must run the loki binary directly; the distroless image has no shell or HTTP client"
            )

    failures.extend(public_hostname_failures(services))
    failures.extend(branding_failures(services))
    failures.extend(edge_and_abuse_compose_failures(services))
    return failures


def service_label_keys(service: Mapping[str, Any]) -> set[str]:
    labels = service.get("labels", {})
    if isinstance(labels, list):
        return {str(label).partition("=")[0] for label in labels}
    return {str(key) for key in labels} if isinstance(labels, dict) else set()


def lens_compose_failures(services: Mapping[str, Any]) -> list[str]:
    """Keep LiteLLM Lens optional, private to its store, and least-privileged."""
    failures: list[str] = []
    for name in LENS_SERVICES:
        service = services.get(name)
        if not isinstance(service, dict):
            failures.append(f"Optional Lens service is missing: {name}")
        elif service.get("profiles") != ["lens"]:
            failures.append(f"Optional Lens service must stay in the lens profile: {name}")
        elif name != "lens-preflight" and "lens-preflight" not in required_dependency_names(
            service
        ):
            failures.append(f"{name} must depend on lens-preflight")

    for name in ("litellm-prod", "litellm-dev"):
        service = services.get(name)
        if not isinstance(service, dict):
            continue
        depends_on = service.get("depends_on", {})
        dependency = depends_on.get("lens") if isinstance(depends_on, dict) else None
        if not isinstance(dependency, dict) or (
            dependency.get("condition") != "service_healthy"
            or dependency.get("required") is not False
        ):
            failures.append(f"{name} must treat healthy Lens as an optional dependency")
        environment = service.get("environment", {})
        if not isinstance(environment, dict) or environment.get(
            "LITELLM_LENS_URL"
        ) != "http://lens:4318":
            failures.append(f"{name} must reach Lens on the private Compose network")
        command = service.get("command", [])
        command_text = " ".join(str(part) for part in command) if isinstance(command, list) else ""
        if "exec python /app/modules/prepare_runtime_config.py" not in command_text:
            failures.append(
                f"{name} must start through prepare_runtime_config.py so Lens stays optional"
            )

    store = services.get("lens-clickhouse")
    if isinstance(store, dict):
        if set(store.get("networks", {}) or {}) != {"lens-storage"}:
            failures.append("Lens ClickHouse must stay on the internal lens-storage network only")
        if store.get("ports") or any(key.startswith("traefik.") for key in service_label_keys(store)):
            failures.append("Lens ClickHouse must not be published or routed")

    lens = services.get("lens")
    if isinstance(lens, dict):
        if lens.get("ports"):
            failures.append("Lens must not publish host ports; route it through Traefik")
        if lens.get("read_only") is not True:
            failures.append("Lens must keep a read-only root filesystem")
        cap_drop = {str(cap).upper() for cap in lens.get("cap_drop", []) or []}
        if "ALL" not in cap_drop:
            failures.append("Lens must drop all Linux capabilities")
        environment = lens.get("environment", {})
        public_url = (
            str(environment.get("LENS_PUBLIC_URL", "")) if isinstance(environment, dict) else ""
        )
        if not public_url.startswith("https://"):
            failures.append("Lens public URL must use HTTPS so its session cookies stay secure")

    networks_by_service = {
        name: set(service.get("networks", {}) or {})
        for name, service in services.items()
        if isinstance(service, dict)
    }
    outsiders = sorted(
        name
        for name, networks in networks_by_service.items()
        if "lens-storage" in networks and name not in {"lens", "lens-clickhouse"}
    )
    if outsiders:
        failures.append(
            "Only Lens and its ClickHouse may join lens-storage: " + ", ".join(outsiders)
        )
    return failures


def openwebui_compose_failures(services: Mapping[str, Any]) -> list[str]:
    """Keep Open WebUI optional, on the production gateway, and least-privileged."""
    failures: list[str] = []
    for name in OPENWEBUI_SERVICES:
        service = services.get(name)
        if not isinstance(service, dict):
            failures.append(f"Optional Open WebUI service is missing: {name}")
        elif service.get("profiles") != ["openwebui"]:
            failures.append(
                f"Optional Open WebUI service must stay in the openwebui profile: {name}"
            )
        elif name != "openwebui-preflight" and "openwebui-preflight" not in required_dependency_names(
            service
        ):
            failures.append(f"{name} must depend on openwebui-preflight")

    for name in ("litellm-prod", "litellm-dev"):
        service = services.get(name)
        if isinstance(service, dict) and "openwebui" in required_dependency_names(service):
            failures.append(f"{name} must not depend on Open WebUI")

    preflight = services.get("openwebui-preflight")
    if isinstance(preflight, dict) and preflight.get("network_mode") != "none":
        failures.append("openwebui-preflight must run without a network")

    webui = services.get("openwebui")
    if not isinstance(webui, dict):
        return failures
    if webui.get("ports"):
        failures.append("Open WebUI must not publish host ports; route it through Traefik")
    if set(webui.get("networks", {}) or {}) != OPENWEBUI_NETWORKS:
        failures.append("Open WebUI must join only the edge, internal, and xberg-sandbox networks")
    cap_drop = {str(cap).upper() for cap in webui.get("cap_drop", []) or []}
    if "ALL" not in cap_drop:
        failures.append("Open WebUI must drop all Linux capabilities")
    gateway = webui.get("depends_on", {}).get("litellm-prod") if isinstance(
        webui.get("depends_on"), dict
    ) else None
    if not isinstance(gateway, dict) or gateway.get("required") is not False:
        failures.append("Open WebUI must treat litellm-prod as an optional dependency")
    environment = webui.get("environment", {})
    environment = environment if isinstance(environment, dict) else {}
    for key, expected in OPENWEBUI_REQUIRED_ENVIRONMENT.items():
        if str(environment.get(key, "")).lower() != expected.lower():
            failures.append(f"Open WebUI must set {key}={expected}")
    if not str(environment.get("WEBUI_URL", "")).startswith("https://"):
        failures.append("Open WebUI public URL must use HTTPS so its session cookies stay secure")
    name = str(environment.get("WEBUI_NAME", "")).strip()
    if not name or name.lower().startswith("ai chat"):
        failures.append("Open WebUI must take its name (WEBUI_NAME) from BRAND_COMPANY_NAME")
    if "(open webui)" in name.lower():
        failures.append(
            "WEBUI_NAME must not contain \"(Open WebUI)\"; Open WebUI appends it itself"
        )
    if environment.get("CUSTOM_NAME"):
        failures.append(
            "Open WebUI must not set CUSTOM_NAME: it downloads branding from api.openwebui.com"
        )
    for volume in webui.get("volumes", []) or []:
        # The rendered model lists mounts as mappings; short syntax is source:target.
        if isinstance(volume, dict):
            target = str(volume.get("target", ""))
        else:
            parts = str(volume).split(":")
            target = parts[1] if len(parts) > 1 else parts[0]
        target = target.rstrip("/")
        if any(
            target == path or target.startswith(path + "/") for path in OPENWEBUI_BRANDING_PATHS
        ):
            failures.append(
                f"Open WebUI must not mount over its built-in branding ({target}); "
                "its licence forbids replacing the logo or favicon above 50 users"
            )
    # The start command adds the password from its secret file.
    if environment.get("DATABASE_URL") != "postgresql://openwebui@postgres:5432/openwebui":
        failures.append("Open WebUI must use its own openwebui role and database in postgres")
    failures.extend(openwebui_sso_failures(environment))
    failures.extend(openwebui_token_failures(services))
    failures.extend(
        openwebui_tool_server_failures(
            environment.get("TOOL_SERVER_CONNECTIONS"),
            forwards_tokens="system_oauth" in str(environment.get("OPENAI_API_CONFIGS") or ""),
        )
    )
    failures.extend(openwebui_web_fetch_failures(environment))
    failures.extend(openwebui_xberg_failures(services))
    if "XBERG_API_TOKEN" not in secret_sources(webui):
        failures.append("openwebui must read XBERG_API_TOKEN, which openwebui-xberg requires")
    return failures


def secret_sources(service: Mapping[str, Any]) -> set[str]:
    """The Compose secrets a service reads, in short or rendered form."""
    return {
        str(item.get("source", "")) if isinstance(item, dict) else str(item)
        for item in service.get("secrets", []) or []
    }


def volume_mounts(service: Mapping[str, Any], volume: str) -> list[Mapping[str, Any]]:
    """The rendered mounts of a named volume in a service."""
    return [
        mount
        for mount in service.get("volumes", []) or []
        if isinstance(mount, dict) and mount.get("source") == volume
    ]


def xberg_token_failures(services: Mapping[str, Any]) -> list[str]:
    """Every Xberg process requires the API token, and only they and its writer hold the volume."""
    failures: list[str] = []
    writer = services.get("xberg-secrets-init")
    if not isinstance(writer, dict) or "XBERG_API_TOKEN" not in secret_sources(writer):
        failures.append("xberg-secrets-init must hand XBERG_API_TOKEN to the Xberg services")
    for name in ("xberg", "openwebui-xberg"):
        service = services.get(name)
        if not isinstance(service, dict):
            continue  # reported by the service's own contract
        environment = service.get("environment", {})
        if isinstance(environment, dict) and "XBERG_ALLOW_UNAUTHENTICATED" in environment:
            failures.append(f"{name} must not set XBERG_ALLOW_UNAUTHENTICATED")
        if not any(
            mount.get("target") == "/run/secrets" and mount.get("read_only") is True
            for mount in volume_mounts(service, "xberg-secrets")
        ):
            failures.append(f"{name} must mount the xberg-secrets volume read-only at /run/secrets")
        if "/run/secrets/XBERG_API_TOKEN" not in " ".join(str(part) for part in service.get("entrypoint", []) or []):
            failures.append(f"{name} must load XBERG_API_TOKEN in its entrypoint")
        if "xberg-secrets-init" not in required_dependency_names(service):
            failures.append(f"{name} must wait for xberg-secrets-init")
    outsiders = sorted(
        name
        for name, service in services.items()
        if name not in {"xberg", "openwebui-xberg", "xberg-secrets-init"}
        and isinstance(service, dict)
        and volume_mounts(service, "xberg-secrets")
    )
    if outsiders:
        failures.append("Only the Xberg services may mount xberg-secrets: " + ", ".join(outsiders))
    for name in ("litellm-prod", "litellm-dev"):
        gateway = services.get(name)
        if isinstance(gateway, dict) and "XBERG_API_TOKEN" not in secret_sources(gateway):
            failures.append(f"{name} must read XBERG_API_TOKEN, which xberg requires")
    return failures


def openwebui_xberg_failures(services: Mapping[str, Any]) -> list[str]:
    """Keep Open WebUI's upload extractor inside the Xberg sandbox, like xberg."""
    extractor = services.get("openwebui-xberg")
    if not isinstance(extractor, dict):
        return ["Optional Open WebUI service is missing: openwebui-xberg"]
    failures: list[str] = []
    if extractor.get("profiles") != ["openwebui"]:
        failures.append(
            "Optional Open WebUI service must stay in the openwebui profile: openwebui-xberg"
        )
    if set(extractor.get("networks", {}) or {}) != {"xberg-sandbox"}:
        failures.append("openwebui-xberg must join only the xberg-sandbox network")
    if extractor.get("ports"):
        failures.append("openwebui-xberg must not publish host ports")
    if extractor.get("read_only") is not True:
        failures.append("openwebui-xberg must keep a read-only root filesystem")
    if "ALL" not in {str(cap).upper() for cap in extractor.get("cap_drop", []) or []}:
        failures.append("openwebui-xberg must drop all Linux capabilities")
    command = extractor.get("command", [])
    if (
        not isinstance(command, list)
        or not command
        or command[0] != "serve"
        or "--config" not in command
        or "/etc/xberg/xberg.toml" not in command
    ):
        failures.append("openwebui-xberg must run `xberg serve` with the operator-owned SSRF policy")
    xberg = services.get("xberg")
    if isinstance(xberg, dict):
        if extractor.get("image") != xberg.get("image"):
            failures.append("openwebui-xberg must use the same image as xberg")
        if extractor.get("dns") != xberg.get("dns"):
            failures.append("openwebui-xberg must resolve names through the sandbox DNS relay")
        sandbox_env = xberg.get("environment", {}) if isinstance(xberg.get("environment"), dict) else {}
        extractor_env = (
            extractor.get("environment", {}) if isinstance(extractor.get("environment"), dict) else {}
        )
        cors = str(extractor_env.get("XBERG_CORS_ORIGINS", "")).strip()
        if not cors or "*" in cors:
            failures.append("openwebui-xberg must not allow every browser origin (XBERG_CORS_ORIGINS)")
        for key in XBERG_PROXY_ENVIRONMENT:
            if not sandbox_env.get(key) or extractor_env.get(key) != sandbox_env.get(key):
                failures.append(f"openwebui-xberg must send egress through the Xberg proxy ({key})")
        sandbox_mounts = {
            (str(m.get("source", "")), str(m.get("target", "")))
            for m in xberg.get("volumes", []) or []
            if isinstance(m, dict)
        }
        extractor_mounts = {
            (str(m.get("source", "")), str(m.get("target", "")))
            for m in extractor.get("volumes", []) or []
            if isinstance(m, dict)
        }
        if not any(target == "/etc/xberg/xberg.toml" for _, target in sandbox_mounts & extractor_mounts):
            failures.append("openwebui-xberg must mount the same SSRF policy file as xberg")
    return failures


def _filter_entry_blocks(entry: str, blocked: str) -> bool:
    """Whether a WEB_FETCH_FILTER_LIST block entry covers a NO_PROXY entry."""
    try:
        network = ipaddress.ip_network(blocked, strict=False)
    except ValueError:
        network = None
    if network is not None:
        try:
            return ipaddress.ip_address(entry) in network
        except ValueError:
            return False
    return entry == blocked or entry.endswith("." + blocked)


def openwebui_sso_failures(environment: Mapping[str, Any]) -> list[str]:
    """Keep Entra sign-in on the public HTTPS host and its account rules explicit."""
    if "MICROSOFT_CLIENT_ID" not in environment:
        return []
    failures: list[str] = []
    expected = str(environment.get("WEBUI_URL", "")).rstrip("/") + "/oauth/microsoft/callback"
    if str(environment.get("MICROSOFT_REDIRECT_URI", "")) != expected:
        failures.append(f"Open WebUI MICROSOFT_REDIRECT_URI must be {expected}")
    if "offline_access" not in str(environment.get("MICROSOFT_OAUTH_SCOPE", "")).split():
        failures.append(
            "Open WebUI MICROSOFT_OAUTH_SCOPE must include offline_access, or provider tokens expire after an hour"
        )
    for key in ("ENABLE_OAUTH_SIGNUP", "OAUTH_MERGE_ACCOUNTS_BY_EMAIL"):
        if key not in environment:
            failures.append(f"Open WebUI must set {key} explicitly when Entra sign-in is wired")
    return failures


def litellm_sso_failures(services: Mapping[str, Any]) -> list[str]:
    """Signed-in people must not get a gateway credential around the administrators."""
    gateway = services.get("litellm-prod")
    if not isinstance(gateway, dict):
        return []
    labels = gateway.get("labels") or {}
    if not isinstance(labels, dict):
        labels = dict(str(item).partition("=")[::2] for item in labels)
    router = "traefik.http.routers.litellm-prod-cli-login."
    rule = str(labels.get(router + "rule", ""))
    # Exactly /authorize: a prefix would also refuse MCP sign-in on /authorize/mcp-session.
    if "(PathPrefix(`/sso/cli`) || Path(`/authorize`))" not in rule or labels.get(
        router + "middlewares"
    ) != "deny-all@file":
        return [
            "litellm-prod must refuse /sso/cli and exactly /authorize at Traefik: "
            "they hand out credentials to anyone who signs in"
        ]
    return []


def openwebui_token_failures(services: Mapping[str, Any]) -> list[str]:
    """Open WebUI and the gateway must agree on whether Entra access tokens are forwarded."""
    gateway = services.get("litellm-prod")
    webui = services.get("openwebui")
    if not isinstance(gateway, dict) or not isinstance(webui, dict):
        return []
    accepted = gateway.get("environment") or {}
    sent = webui.get("environment") or {}
    audience = str(accepted.get("ENTRA_JWT_AUDIENCE") or "")
    failures: list[str] = []
    if str(sent.get("BYPASS_MODEL_ACCESS_CONTROL", "")).lower() != "true":
        failures.append("Open WebUI must set BYPASS_MODEL_ACCESS_CONTROL=true: only LiteLLM decides model access")
    api_scopes = [item for item in str(sent.get("MICROSOFT_OAUTH_SCOPE", "")).split() if item.startswith("api://")]
    if api_scopes != ([f"api://{audience}/access_as_user"] if audience else []):
        failures.append("Open WebUI must request an access token for exactly the audience litellm-prod accepts")
    if ("system_oauth" in str(sent.get("OPENAI_API_CONFIGS") or "")) != bool(audience):
        failures.append("Open WebUI must forward Entra tokens (system_oauth) only while litellm-prod accepts them")
    if audience and "per_user_models.py" not in str(webui.get("command") or ""):
        failures.append("Open WebUI must run openwebui/per_user_models.py while it forwards Entra tokens")
    if audience and accepted.get("ENTRA_JWT_TENANT_ID") != sent.get("MICROSOFT_CLIENT_TENANT_ID"):
        failures.append("litellm-prod and Open WebUI must use the same Entra tenant")
    return failures


def openwebui_web_fetch_failures(environment: Mapping[str, Any]) -> list[str]:
    """Refuse, as a page to fetch, every host Open WebUI reaches without the proxy.

    With ENABLE_LOCAL_WEB_FETCH on, Open WebUI no longer refuses private
    addresses itself, so a NO_PROXY host would be fetched directly. The filter
    list must block each one, and loopback.
    """
    no_proxy = [
        item.strip().lower().lstrip(".")
        for item in str(environment.get("NO_PROXY", "")).split(",")
        if item.strip()
    ]
    blocked = [
        item.strip().lower()[1:]
        for item in str(environment.get("WEB_FETCH_FILTER_LIST", "")).split(",")
        if item.strip().startswith("!")
    ]
    failures: list[str] = []
    if "*" in no_proxy:
        failures.append("Open WebUI NO_PROXY must not be *: every web fetch would skip the egress proxy")
    for entry in [*no_proxy, "localhost", "127.0.0.1", "::1"]:
        if entry != "*" and not any(_filter_entry_blocks(entry, block) for block in blocked):
            failures.append(
                f"Open WebUI WEB_FETCH_FILTER_LIST must block {entry}: "
                "it is fetched without the egress proxy"
            )
    return failures


def openwebui_tool_server_failures(raw: Any, *, forwards_tokens: bool = False) -> list[str]:
    """Keep Open WebUI's seeded tool servers behind the production gateway.

    While people's Entra tokens are forwarded for models, tools must use them
    too: with the shared key, everyone would get the tools that key holds.
    """
    if raw in (None, ""):
        return []
    try:
        connections = json.loads(str(raw))
    except json.JSONDecodeError:
        return ["Open WebUI TOOL_SERVER_CONNECTIONS must be valid JSON"]
    if not isinstance(connections, list):
        return ["Open WebUI TOOL_SERVER_CONNECTIONS must be a JSON list"]
    failures: list[str] = []
    for connection in connections:
        if not isinstance(connection, dict):
            failures.append("Each Open WebUI tool server must be a JSON object")
            continue
        server = (connection.get("info") or {}).get("id") or connection.get("url", "?")
        if not str(connection.get("url", "")).startswith(OPENWEBUI_TOOL_SERVER_PREFIX):
            failures.append(
                f"Open WebUI tool server {server} must go through {OPENWEBUI_TOOL_SERVER_PREFIX}"
            )
        if forwards_tokens:
            if connection.get("auth_type") != "system_oauth" or connection.get("key"):
                failures.append(
                    f"Open WebUI tool server {server} must send each person's Entra token "
                    "(system_oauth, without a key) while models use it"
                )
        elif connection.get("auth_type") != "bearer":
            failures.append(
                f"Open WebUI tool server {server} must authenticate with Open WebUI's gateway key (bearer)"
            )
    return failures


def docs_compose_failures(services: Mapping[str, Any]) -> list[str]:
    """Keep the documentation site optional, edge-only, stateless, and read-only."""
    docs = services.get("docs")
    if not isinstance(docs, dict):
        return ["Optional documentation service is missing: docs"]
    failures: list[str] = []
    if docs.get("profiles") != ["docs"]:
        failures.append("The documentation service must stay in the docs profile")
    if set(docs.get("networks", {}) or {}) != {"edge"}:
        failures.append("The documentation service must join only the edge network")
    if docs.get("ports"):
        failures.append("The documentation service must not publish host ports; route it through Traefik")
    if docs.get("volumes"):
        failures.append("The documentation service must not mount volumes; its site is in the image")
    if docs.get("read_only") is not True:
        failures.append("The documentation service must keep a read-only root filesystem")
    cap_drop = {str(cap).upper() for cap in docs.get("cap_drop", []) or []}
    if "ALL" not in cap_drop:
        failures.append("The documentation service must drop all Linux capabilities")
    if "traefik.http.routers.docs.rule" not in service_label_keys(docs):
        failures.append("The documentation service needs its Traefik route on DOCS_HOST")
    for name, service in sorted(services.items()):
        if name != "docs" and isinstance(service, dict) and "docs" in required_dependency_names(service):
            failures.append(f"{name} must not depend on the optional documentation service")
    return failures


def _is_root_user(service: Mapping[str, Any]) -> bool:
    user = str(service.get("user") or "").partition(":")[0]
    return user in {"", "0", "root"}


def _command_option(service: Mapping[str, Any], option: str) -> str | None:
    command = service.get("command")
    if not isinstance(command, list):
        return None
    for name, value in zip(command, command[1:]):
        if name == option:
            return str(value)
    return None


def bge_m3_compose_failures(services: Mapping[str, Any]) -> list[str]:
    """Keep the on-host BGE-M3 optional, offline, unpublished, and unprivileged."""
    failures: list[str] = []
    for name in BGE_M3_SERVICES:
        service = services.get(name)
        if not isinstance(service, dict):
            failures.append(f"Optional BGE-M3 service is missing: {name}")
        elif service.get("profiles") != ["bge-m3"]:
            failures.append(f"Optional BGE-M3 service must stay in the bge-m3 profile: {name}")
    for name, dependency in (
        ("bge-m3-download", "bge-m3-preflight"),
        ("bge-m3", "bge-m3-download"),
    ):
        service = services.get(name)
        if isinstance(service, dict) and dependency not in required_dependency_names(service):
            failures.append(f"{name} must depend on {dependency}")

    for name in GATEWAYS:
        service = services.get(name)
        if isinstance(service, dict) and "bge-m3" in required_dependency_names(service):
            failures.append(f"{name} must not require bge-m3; only the embedding features need it")

    preflight = services.get("bge-m3-preflight")
    if isinstance(preflight, dict) and preflight.get("network_mode") != "none":
        failures.append("bge-m3-preflight must run without a network")

    download = services.get("bge-m3-download")
    server = services.get("bge-m3")
    for name, service, network in (
        ("bge-m3-download", download, "bge-m3-download"),
        ("bge-m3", server, "bge-m3-local"),
    ):
        if not isinstance(service, dict):
            continue
        if set(service.get("networks", {}) or {}) != {network}:
            failures.append(f"{name} must join only the {network} network")
        if service.get("ports") or any(
            key.startswith("traefik.") for key in service_label_keys(service)
        ):
            failures.append(f"{name} must not be published or routed")
        if _is_root_user(service):
            failures.append(f"{name} must run as a non-root user")
        if service.get("read_only") is not True:
            failures.append(f"{name} must keep a read-only root filesystem")
        cap_drop = {str(cap).upper() for cap in service.get("cap_drop", []) or []}
        if "ALL" not in cap_drop or service.get("cap_add"):
            failures.append(f"{name} must drop all Linux capabilities")

    if isinstance(server, dict):
        environment = server.get("environment", {})
        if not isinstance(environment, dict):
            environment = {}
        if str(environment.get("HF_HUB_OFFLINE", "")) != "1":
            failures.append("bge-m3 must run offline (HF_HUB_OFFLINE=1)")
        if "API_KEY" not in environment:
            failures.append("bge-m3 must require BGE_M3_API_KEY through API_KEY")
        if any(
            isinstance(volume, dict)
            and volume.get("target") == "/models"
            and volume.get("read_only") is not True
            for volume in server.get("volumes", []) or []
        ):
            failures.append("bge-m3 must mount its model volume read-only")
        if isinstance(download, dict):
            download_environment = download.get("environment", {})
            directory = (
                download_environment.get("BGE_M3_MODEL_DIR")
                if isinstance(download_environment, dict)
                else None
            )
            if (
                not isinstance(directory, str)
                or not BGE_M3_MODEL_DIR.fullmatch(directory)
                or directory != _command_option(server, "--model-id")
            ):
                failures.append(
                    "bge-m3 must serve the pinned model directory bge-m3-download fetches "
                    "(/models/bge-m3/<40-character revision>)"
                )

    allowed = {
        # Prometheus scrapes bge-m3's /metrics; prod never joins.
        "bge-m3-local": {"bge-m3", "litellm-dev", "prometheus"},
        "bge-m3-download": {"bge-m3-download"},
    }
    for network, members in allowed.items():
        outsiders = sorted(
            name
            for name, service in services.items()
            if isinstance(service, dict)
            and network in set(service.get("networks", {}) or {})
            and name not in members
        )
        if outsiders:
            failures.append(f"Only {', '.join(sorted(members))} may join {network}: " + ", ".join(outsiders))
    return failures


# The web page reader runs untrusted pages: only its caller and its way out may
# share its network.
BROWSER_NETWORK_MEMBERS = frozenset({"browser-mcp", "litellm-dev", "xberg-egress-proxy"})


def browser_compose_failures(services: Mapping[str, Any]) -> list[str]:
    """Keep the web page reader optional, isolated, and free of secrets."""
    service = services.get("browser-mcp")
    if not isinstance(service, dict):
        return ["Optional browser-mcp service is missing"]
    failures: list[str] = []
    if service.get("profiles") != ["browser"]:
        failures.append("browser-mcp must stay in the browser profile")
    if set(service.get("networks", {}) or {}) != {"browser-sandbox"}:
        failures.append("browser-mcp must join only the browser-sandbox network")
    if service.get("dns") != ["127.0.0.1"]:
        failures.append("browser-mcp must not resolve outside names (dns: 127.0.0.1); its proxy does")
    if service.get("secrets") or service.get("volumes"):
        failures.append("browser-mcp runs untrusted pages and must hold no secret or volume")
    environment = service.get("environment")
    if not isinstance(environment, dict) or environment != {"BROWSER_PROXY_HOST": "xberg-egress-proxy"}:
        failures.append("browser-mcp may set only BROWSER_PROXY_HOST=xberg-egress-proxy")
    if service.get("ports") or any(key.startswith("traefik.") for key in service_label_keys(service)):
        failures.append("browser-mcp must not be published or routed")
    if service.get("read_only") is not True:
        failures.append("browser-mcp must keep a read-only root filesystem")
    cap_drop = {str(cap).upper() for cap in service.get("cap_drop", []) or []}
    if "ALL" not in cap_drop or service.get("cap_add") or service.get("privileged"):
        failures.append("browser-mcp must drop all Linux capabilities")
    if "no-new-privileges:true" not in (service.get("security_opt") or []):
        failures.append("browser-mcp must set no-new-privileges")
    for name in GATEWAYS:
        gateway = services.get(name)
        if isinstance(gateway, dict) and "browser-mcp" in required_dependency_names(gateway):
            failures.append(f"{name} must not require the optional browser-mcp")
    outsiders = sorted(
        name
        for name, other in services.items()
        if isinstance(other, dict)
        and "browser-sandbox" in set(other.get("networks", {}) or {})
        and name not in BROWSER_NETWORK_MEMBERS
    )
    if outsiders:
        failures.append(
            f"Only {', '.join(sorted(BROWSER_NETWORK_MEMBERS))} may join browser-sandbox: " + ", ".join(outsiders)
        )
    return failures


# YAML anchors cannot cross the Compose include boundary, so these top-level
# fragments are duplicated in compose.optional.yml and must stay identical.
SHARED_COMPOSE_FRAGMENTS = (
    "x-own-image-labels",
    "x-default-logging",
    "x-resources-tiny",
    "x-resources-small",
    "x-resources-medium",
    "x-resources-database",
)


def shared_compose_fragment_failures(core_source: str, optional_source: str) -> list[str]:
    """Keep the fragments duplicated across the include boundary in sync.

    YAML anchors cannot cross files, so both Compose files define these
    fragments; their parsed values must be equal.
    """
    failures: list[str] = []
    core = stack_yaml.mapping(stack_yaml.loads(core_source))
    optional = stack_yaml.mapping(stack_yaml.loads(optional_source))
    for key in SHARED_COMPOSE_FRAGMENTS:
        if key not in core or key not in optional:
            missing = "docker-compose.yml" if key not in core else "compose.optional.yml"
            failures.append(f"Shared Compose fragment {key} is missing from {missing}")
        elif core[key] != optional[key]:
            failures.append(
                f"Shared Compose fragment {key} differs between docker-compose.yml "
                "and compose.optional.yml"
            )
    return failures


GATEWAY_BASE = {"file": "compose.gateway.yml", "service": "litellm-gateway"}
# What a gateway may set itself; everything else comes from the shared base.
# Compose adds a gateway's own networks to the shared ones (litellm-dev joins
# bge-m3-local); the network contracts decide who may join which.
GATEWAY_OWN_KEYS = frozenset(
    {"extends", "logging", "profiles", "image", "volumes", "environment", "depends_on", "deploy", "labels", "networks",
     "secrets"}
)


# Services read credentials from files (Compose secrets), because `docker
# inspect` and every Docker API client can read a container's environment.
# These two optional dev profiles still use their environment.
SECRET_ENVIRONMENT_SERVICES = ("bge-m3", "bge-m3-preflight", "weather-agent")
SECRET_ENVIRONMENT_NAME = re.compile(
    r".*(?:PASSWORD|PASSWD|SECRET|SECRET_KEY|API_KEY|MASTER_KEY|ACCESS_KEY|ACCESS_KEY_ID|TOKEN|LICENSE|WEBHOOK_URL)"
)
URL_WITH_PASSWORD = re.compile(r"[a-z][a-z0-9+.-]*://[^/@\s:]*:[^/@\s]+@")


def secret_environment_failures(services: Mapping[str, Any]) -> list[str]:
    """No service may hold a credential in its environment."""
    failures: list[str] = []
    for name, service in services.items():
        if name in SECRET_ENVIRONMENT_SERVICES or not isinstance(service, dict):
            continue
        environment = service.get("environment")
        if not isinstance(environment, dict):
            continue
        exposed = sorted(
            key
            for key, value in environment.items()
            if value
            and (SECRET_ENVIRONMENT_NAME.fullmatch(key) or URL_WITH_PASSWORD.search(str(value)))
        )
        if exposed:
            failures.append(
                f"{name} must read credentials from Compose secrets, not its environment: " + ", ".join(exposed)
            )
    return failures


def gateway_extension_failures(core_source: str, gateway_source: str) -> list[str]:
    """Keep both LiteLLM gateways thin extensions of the one shared definition."""
    failures: list[str] = []
    services = stack_yaml.mapping(stack_yaml.mapping(stack_yaml.loads(core_source)).get("services"))
    base = stack_yaml.mapping(
        stack_yaml.mapping(stack_yaml.mapping(stack_yaml.loads(gateway_source)).get("services")).get(
            GATEWAY_BASE["service"]
        )
    )
    if not base.get("command") or not base.get("healthcheck"):
        failures.append("compose.gateway.yml must define the litellm-gateway service with its command and healthcheck")
    for name in GATEWAYS:
        gateway = stack_yaml.mapping(services.get(name))
        if gateway.get("extends") != GATEWAY_BASE:
            failures.append(f"{name} must extend litellm-gateway from compose.gateway.yml")
        extra = sorted(set(gateway) - GATEWAY_OWN_KEYS)
        if extra:
            failures.append(
                f"{name} redefines shared gateway settings; change them in compose.gateway.yml: "
                + ", ".join(extra)
            )
    return failures
