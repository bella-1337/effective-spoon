"""Run every repository contract; the checks live in stack_contracts, one module per area.

The names below are re-exported so maintenance scripts keep one import point.
"""

from __future__ import annotations

import re
import runpy
from pathlib import Path

import stack_yaml
from maintenance_common import (
    ROOT,
    compose_command,
)
from stack_contracts.compose import (
    COMPOSE_PROFILES,
    LENS_SERVICES,
    LENS_CORE_ENV_KEYS,
    D3_SERVICES,
    D3_CORE_ENV_KEYS,
    D3_GATEWAYS,
    compose_profile_arguments,
    load_compose_config,
    required_dependency_names,
    validate_compose_contracts,
    service_label_keys,
    lens_compose_failures,
    docs_compose_failures,
    _is_root_user,
    _command_option,
    d3_compose_failures,
    SHARED_COMPOSE_FRAGMENTS,
    shared_compose_fragment_failures,
    GATEWAY_BASE,
    GATEWAY_OWN_KEYS,
    gateway_extension_failures,
)
from stack_contracts.supply_chain import (
    LICENCE_REGISTER,
    LICENCE_REGISTER_IMAGE_SECTIONS,
    RUNTIME_LIFECYCLE_POLICY,
    LOCAL_BUILD_DOCKERFILES,
    REMOTE_BUILD_CONTEXT_RE,
    DOCKERFILE_FROM_RE,
    GPU_HOST_COMPOSE,
    GPU_HOST_REVISION_SOURCES,
    GPU_HOST_REVISION_RE,
    TRIVY_IMAGE_RE,
    OWN_IMAGE_REQUIRED_LABELS,
    OWN_IMAGE_OVERRIDDEN_LABELS,
    REGISTER_ROW_RE,
    VERSION_TABLE,
    VERSION_ROW_RE,
    remote_build_revision,
    image_without_digest,
    register_image_rows,
    auxiliary_images,
    compose_model_revisions,
    rendered_supply_chain_failures,
    final_base_image,
    runtime_lifecycle_failures,
    own_image_label_failures,
    licence_register_failures,
    version_table_failures,
)
from stack_contracts.public_surface import (
    TRAEFIK_HOST_RULE_RE,
    HARDCODED_HOST_FALLBACK_RE,
    STACK_DOMAIN_REFERENCE,
    BRAND_RASTER_SIGNATURES,
    BRAND_IMAGE_VARIABLES,
    BRAND_CONTAINER_DIR,
    UNSAFE_SVG_RE,
    branding_failures,
    public_hostname_failures,
    brand_asset_failures,
    public_hostname_source_failures,
)
from stack_contracts.operations import (
    BACKUP_FRESHNESS_METRIC,
    RESTORE_DATABASE_CLIENTS,
    ACTIVE_ROLLBACK_OVERRIDE,
    ACTIVE_ROLLBACK_MARKER,
    backup_freshness_metrics,
    restore_database_names,
    terminate_database_connections_sql,
    render_rollback_override,
)
from stack_contracts.observability import (
    EXPECTED_ALERT_UIDS,
    alert_rule_uids,
    GRAFANA_FOLDER,
    grafana_folder_failures,
    alloy_openwebui_failures,
    _contains_url,
    grafana_notification_failures,
)
from stack_contracts.edge import (
    _mentions,
    traefik_dynamic_config_failures,
    EDGE_MIDDLEWARES,
    WEAK_TLS12_CIPHER_RE,
    traefik_edge_hardening_failures,
    edge_and_abuse_compose_failures,
    gateway_identity_headers,
    identity_header_strip_failures,
    xberg_sandbox_policy_failures,
)
from stack_contracts.gateway import (
    capability_failures,
    profile_config_failures,
    effective_config,
    BASE_CONFIG,
    PROFILE_CONFIGS,
    _litellm_settings,
    _positive_int,
    _guardrail_params,
    litellm_guardrail_failures,
    CREATION_DEFAULT_KEYS,
    creation_default_failures,
    PII_ASSIST_MODEL,
    DATA_PROTECTION_POLICY,
    data_protection_policy_failures,
)

# Both LiteLLM gateways extend the litellm-gateway service in this file.
GATEWAY_COMPOSE_FILE = "compose.gateway.yml"

__all__ = [
    "capability_failures",
    "profile_config_failures",
    "effective_config",
    "BASE_CONFIG",
    "PROFILE_CONFIGS",
    "GATEWAY_COMPOSE_FILE",
    "COMPOSE_PROFILES",
    "LENS_SERVICES",
    "LENS_CORE_ENV_KEYS",
    "D3_SERVICES",
    "D3_CORE_ENV_KEYS",
    "D3_GATEWAYS",
    "compose_profile_arguments",
    "load_compose_config",
    "required_dependency_names",
    "validate_compose_contracts",
    "service_label_keys",
    "lens_compose_failures",
    "docs_compose_failures",
    "_is_root_user",
    "_command_option",
    "d3_compose_failures",
    "SHARED_COMPOSE_FRAGMENTS",
    "shared_compose_fragment_failures",
    "GATEWAY_BASE",
    "GATEWAY_OWN_KEYS",
    "gateway_extension_failures",
    "LICENCE_REGISTER",
    "LICENCE_REGISTER_IMAGE_SECTIONS",
    "RUNTIME_LIFECYCLE_POLICY",
    "LOCAL_BUILD_DOCKERFILES",
    "REMOTE_BUILD_CONTEXT_RE",
    "DOCKERFILE_FROM_RE",
    "GPU_HOST_COMPOSE",
    "GPU_HOST_REVISION_SOURCES",
    "GPU_HOST_REVISION_RE",
    "TRIVY_IMAGE_RE",
    "OWN_IMAGE_REQUIRED_LABELS",
    "OWN_IMAGE_OVERRIDDEN_LABELS",
    "REGISTER_ROW_RE",
    "VERSION_TABLE",
    "VERSION_ROW_RE",
    "remote_build_revision",
    "image_without_digest",
    "register_image_rows",
    "auxiliary_images",
    "compose_model_revisions",
    "rendered_supply_chain_failures",
    "final_base_image",
    "runtime_lifecycle_failures",
    "own_image_label_failures",
    "licence_register_failures",
    "version_table_failures",
    "TRAEFIK_HOST_RULE_RE",
    "HARDCODED_HOST_FALLBACK_RE",
    "STACK_DOMAIN_REFERENCE",
    "BRAND_RASTER_SIGNATURES",
    "BRAND_IMAGE_VARIABLES",
    "BRAND_CONTAINER_DIR",
    "UNSAFE_SVG_RE",
    "branding_failures",
    "public_hostname_failures",
    "brand_asset_failures",
    "public_hostname_source_failures",
    "BACKUP_FRESHNESS_METRIC",
    "RESTORE_DATABASE_CLIENTS",
    "ACTIVE_ROLLBACK_OVERRIDE",
    "ACTIVE_ROLLBACK_MARKER",
    "backup_freshness_metrics",
    "restore_database_names",
    "terminate_database_connections_sql",
    "render_rollback_override",
    "EXPECTED_ALERT_UIDS",
    "alert_rule_uids",
    "GRAFANA_FOLDER",
    "grafana_folder_failures",
    "alloy_openwebui_failures",
    "_contains_url",
    "grafana_notification_failures",
    "_mentions",
    "traefik_dynamic_config_failures",
    "EDGE_MIDDLEWARES",
    "WEAK_TLS12_CIPHER_RE",
    "traefik_edge_hardening_failures",
    "edge_and_abuse_compose_failures",
    "gateway_identity_headers",
    "identity_header_strip_failures",
    "xberg_sandbox_policy_failures",
    "_litellm_settings",
    "_positive_int",
    "_guardrail_params",
    "litellm_guardrail_failures",
    "CREATION_DEFAULT_KEYS",
    "creation_default_failures",
    "PII_ASSIST_MODEL",
    "DATA_PROTECTION_POLICY",
    "data_protection_policy_failures",
    "validate_repository_contracts",
]


def validate_repository_contracts(root: Path = ROOT) -> list[str]:
    failures: list[str] = []
    failures.extend(runtime_lifecycle_failures(root))
    policy_file = root / "litellm" / "modules" / "policies" / "eu-data-protection.yaml"
    if not policy_file.is_file() or policy_file.is_symlink():
        failures.append("Data-protection policy is missing or unsafe")
    else:
        failures.extend(data_protection_policy_failures(policy_file.read_text(encoding="utf-8")))

    traefik_dynamic = root / "traefik" / "dynamic.yml"
    if not traefik_dynamic.is_file() or traefik_dynamic.is_symlink():
        failures.append("Traefik dynamic configuration is missing or unsafe")
    else:
        traefik_source = traefik_dynamic.read_text(encoding="utf-8")
        failures.extend(traefik_dynamic_config_failures(traefik_source))
        failures.extend(traefik_edge_hardening_failures(traefik_source))
        gateway_configs = {
            f"litellm/{name}": (root / "litellm" / name).read_text(encoding="utf-8")
            for name in ("config.base.yaml", "config.prod.yaml", "config.dev.yaml")
            if (root / "litellm" / name).is_file() and not (root / "litellm" / name).is_symlink()
        }
        failures.extend(identity_header_strip_failures(traefik_source, gateway_configs))

    failures.extend(xberg_sandbox_policy_failures(root))
    failures.extend(litellm_guardrail_failures(root))

    compose_file = root / "docker-compose.yml"
    optional_compose_file = root / "compose.optional.yml"
    core_env_example = root / ".env.example"
    optional_env_example = root / ".env.optional.example"
    required_files = (compose_file, optional_compose_file, core_env_example, optional_env_example)
    missing_files = [path.name for path in required_files if not path.is_file() or path.is_symlink()]
    if missing_files:
        failures.append(
            "Required Compose split files are missing or unsafe: "
            + ", ".join(sorted(missing_files))
        )
    else:
        compose_source = compose_file.read_text(encoding="utf-8")
        optional_compose_source = optional_compose_file.read_text(encoding="utf-8")
        compose_model = stack_yaml.mapping(stack_yaml.loads(compose_source))
        core_declared = set(stack_yaml.mapping(compose_model.get("services")))
        optional_declared = set(
            stack_yaml.mapping(stack_yaml.mapping(stack_yaml.loads(optional_compose_source)).get("services"))
        )
        includes = [stack_yaml.mapping(item) for item in stack_yaml.sequence(compose_model.get("include"))]
        if not any(
            item.get("path") == "compose.optional.yml"
            and item.get("env_file") in (".env.optional.example", [".env.optional.example"])
            for item in includes
        ):
            failures.append(
                "Core Compose does not include the optional module with safe defaults"
            )
        core_services = ("prometheus", "grafana", "loki", "alloy")
        for service in core_services:
            if service not in core_declared:
                failures.append(
                    f"Default observability service is missing from the core Compose file: {service}"
                )
            if service in optional_declared:
                failures.append(
                    f"Default observability service is in the optional Compose file: {service}"
                )
        optional_services = (
            "langfuse-web",
            "lens",
            "lens-clickhouse",
            "openwebui",
            "image-security-monitor",
            "d3-mini",
        )
        for service in optional_services:
            if service in core_declared:
                failures.append(
                    f"Optional service remains in the core Compose file: {service}"
                )
            if service not in optional_declared:
                failures.append(
                    f"Optional service is missing from the optional Compose file: {service}"
                )

        def env_keys(path: Path) -> set[str]:
            return {
                line.partition("=")[0]
                for line in path.read_text(encoding="utf-8").splitlines()
                if re.fullmatch(r"[A-Z][A-Z0-9_]*=.*", line)
            }

        core_env_keys = env_keys(core_env_example)
        optional_env_keys = env_keys(optional_env_example)

        def env_values(path: Path) -> dict[str, str]:
            return {
                key: value
                for key, _, value in (
                    line.partition("=")
                    for line in path.read_text(encoding="utf-8").splitlines()
                    if re.fullmatch(r"[A-Z][A-Z0-9_]*=.*", line)
                )
            }

        failures.extend(
            shared_compose_fragment_failures(compose_source, optional_compose_source)
        )
        gateway_compose = root / GATEWAY_COMPOSE_FILE
        failures.extend(
            gateway_extension_failures(
                compose_source,
                gateway_compose.read_text(encoding="utf-8") if gateway_compose.is_file() else "",
            )
        )
        failures.extend(brand_asset_failures(root, env_values(core_env_example)))
        failures.extend(
            public_hostname_source_failures(
                {
                    compose_file.name: compose_source,
                    optional_compose_file.name: optional_compose_source,
                    GATEWAY_COMPOSE_FILE: (root / GATEWAY_COMPOSE_FILE).read_text(encoding="utf-8")
                    if (root / GATEWAY_COMPOSE_FILE).is_file()
                    else "",
                },
                {
                    core_env_example.name: env_values(core_env_example),
                    optional_env_example.name: env_values(optional_env_example),
                },
            )
        )
        core_langfuse_keys = {
            "LANGFUSE_PUBLIC_KEY",
            "LANGFUSE_SECRET_KEY",
            "LANGFUSE_USER_ID_SALT",
        }
        misplaced_optional_keys = {
            key
            for key in core_env_keys
            if key.startswith(("LANGFUSE_", "LENS_", "IMAGE_SECURITY_"))
            and key not in core_langfuse_keys
            and key not in LENS_CORE_ENV_KEYS
        } | {
            key for key in core_env_keys if key.startswith("D3_") and key not in D3_CORE_ENV_KEYS
        }
        if misplaced_optional_keys:
            failures.append(
                "Optional variables remain in .env.example: "
                + ", ".join(sorted(misplaced_optional_keys))
            )
        misplaced_core_keys = {
            key for key in optional_env_keys if key.startswith("GRAFANA_")
        }
        if misplaced_core_keys:
            failures.append(
                "Core variables are in .env.optional.example: "
                + ", ".join(sorted(misplaced_core_keys))
            )
        missing_core_keys = {"GRAFANA_ADMIN_PASSWORD"} - core_env_keys
        if missing_core_keys:
            failures.append(
                "Core variables are missing from .env.example: "
                + ", ".join(sorted(missing_core_keys))
            )
        missing_core_langfuse_keys = core_langfuse_keys - core_env_keys
        if missing_core_langfuse_keys:
            failures.append(
                "Core-consumed Langfuse variables are missing from .env.example: "
                + ", ".join(sorted(missing_core_langfuse_keys))
            )
        duplicated_core_langfuse_keys = core_langfuse_keys & optional_env_keys
        if duplicated_core_langfuse_keys:
            failures.append(
                "Core-consumed Langfuse variables remain in .env.optional.example: "
                + ", ".join(sorted(duplicated_core_langfuse_keys))
            )
        missing_core_lens_keys = LENS_CORE_ENV_KEYS - core_env_keys
        if missing_core_lens_keys:
            failures.append(
                "Core-consumed Lens variables are missing from .env.example: "
                + ", ".join(sorted(missing_core_lens_keys))
            )
        duplicated_core_d3_keys = D3_CORE_ENV_KEYS & optional_env_keys
        if duplicated_core_d3_keys:
            failures.append(
                "Core-consumed D3 variables remain in .env.optional.example: "
                + ", ".join(sorted(duplicated_core_d3_keys))
            )
        duplicated_core_lens_keys = LENS_CORE_ENV_KEYS & optional_env_keys
        if duplicated_core_lens_keys:
            failures.append(
                "Core-consumed Lens variables remain in .env.optional.example: "
                + ", ".join(sorted(duplicated_core_lens_keys))
            )
        required_optional_keys = {
            "LANGFUSE_POSTGRES_PASSWORD",
            "LENS_ADMIN_TOKEN",
            "LENS_CLICKHOUSE_PASSWORD",
            "IMAGE_SECURITY_UID",
        }
        missing_optional_keys = required_optional_keys - optional_env_keys
        if missing_optional_keys:
            failures.append(
                "Required optional variables are missing from .env.optional.example: "
                + ", ".join(sorted(missing_optional_keys))
            )

    missing_alerts = EXPECTED_ALERT_UIDS - alert_rule_uids(
        root / "grafana" / "alerting"
    )
    if missing_alerts:
        failures.append(
            "Required production alerts are missing: "
            + ", ".join(sorted(missing_alerts))
        )
    failures.extend(grafana_folder_failures(root))
    failures.extend(alloy_openwebui_failures(root))
    failures.extend(grafana_notification_failures(root))

    # The helpers' behaviour is covered by unit tests; the workflow bindings
    # below make sure the scripts actually use them.
    gitignore = (root / ".gitignore").read_text(encoding="utf-8").splitlines()
    if ACTIVE_ROLLBACK_OVERRIDE.name not in gitignore:
        failures.append("The persistent rollback override is not ignored by Git")

    workflow_bindings = {
        "commands/backup_databases.py": {
            "backup_freshness_metrics": backup_freshness_metrics,
            "compose_command": compose_command,
        },
        "commands/restore_databases.py": {
            "RESTORE_DATABASE_CLIENTS": RESTORE_DATABASE_CLIENTS,
            "restore_database_names": restore_database_names,
            "terminate_database_connections_sql": terminate_database_connections_sql,
        },
        "commands/rollback_litellm_upgrade.py": {
            "ACTIVE_ROLLBACK_MARKER": ACTIVE_ROLLBACK_MARKER,
            "ACTIVE_ROLLBACK_OVERRIDE": ACTIVE_ROLLBACK_OVERRIDE,
            "render_rollback_override": render_rollback_override,
        },
    }
    for script_name, expected_bindings in workflow_bindings.items():
        script = root / "scripts" / script_name
        if not script.is_file() or script.is_symlink():
            failures.append(
                f"Required maintenance workflow is missing or unsafe: {script_name}"
            )
            continue
        try:
            namespace = runpy.run_path(
                str(script),
                run_name=f"_maintenance_contract_{script.stem.replace('-', '_')}",
            )
        except (ImportError, OSError, RuntimeError, SyntaxError, ValueError) as error:
            failures.append(f"Could not load maintenance workflow {script_name}: {error}")
            continue
        disconnected = [
            name
            for name, expected in expected_bindings.items()
            if namespace.get(name) is not expected
        ]
        if disconnected:
            failures.append(
                f"Maintenance workflow {script_name} is disconnected from shared contracts: "
                + ", ".join(sorted(disconnected))
            )

    return failures
