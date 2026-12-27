#!/usr/bin/env python3
"""Prepare a LiteLLM config with region-locked models and Lens.

Usage: prepare_runtime_config.py SOURCE DESTINATION [-- COMMAND [ARGUMENT...]]

Cloud models come only from the environment: sovereign_models.py turns the
provider variables into model entries locked to DATA_SOVEREIGNTY_REGION and
appends them to the source config's static model list. With no provider models
set, the gateway starts with only its static self-hosted models.

The optional integration (Lens) and the config's capabilities are
listed in gateway_features.py; see there for their switches. An enabled
integration fails closed when its credentials are missing, and an enabled
capability when its environment is. LiteLLM enables its Lens exporter whenever
LITELLM_LENS_URL is set, so with a COMMAND the launcher replaces itself with
that command after removing the Lens connection variables when Lens is off.

With GATEWAY_SECRETS_DIR set, credentials come from the files in that directory
(Compose secrets), so they never appear in the container's configuration.
"""

from __future__ import annotations

import ipaddress
import os
import re
import secrets
import socket
import sys
from pathlib import Path
from typing import Any, Mapping, MutableMapping, Sequence
from urllib.parse import quote, urlsplit

import yaml
from config_layers import declared_capabilities, layered, with_capabilities
from gateway_features import (
    Integration,
    apply_integrations,
    missing_capability_environment,
    selected_capabilities,
    skipped_capabilities,
)
from sovereign_models import sovereign_model_list

LENS_HOST = "lens"
LENS_PORT = 4318
BROWSER_HOST = "browser-mcp"
BROWSER_PORT = 8002
LENS_ENV = (
    "LITELLM_LENS_URL",
    "LITELLM_LENS_PUBLIC_URL",
    "LITELLM_LENS_SERVICE_TOKEN",
    "LENS_GATEWAY_SECRET",
)
LENS_SECRETS = ("LITELLM_LENS_SERVICE_TOKEN", "LENS_GATEWAY_SECRET")
# Lens and LiteLLM both reject connection secrets outside this length range.
LENS_SECRET_LENGTH = range(32, 513)
# The Strands Decider receives every claude-router prompt. It runs on the
# remote GPU host and is reached only over HTTPS. Left empty, the stack runs
# without it and the routers use the heuristic.
DECIDER_API_BASE_ENV = "STRANDS_DECIDER_API_BASE"
DECIDER_API_KEY_ENV = "STRANDS_DECIDER_API_KEY"
DECIDER_MODEL_NAME = "strands-decider"
# D3-mini was removed; a leftover setting stops the gateway with a message.
LEGACY_D3_API_BASE_ENV = "D3_DECISION_API_BASE"
# BGE-M3 runs only in the on-host bge-m3 profile, reachable solely on the
# internal bge-m3-local network. Left empty, the embedding capabilities are
# skipped.
BGE_M3_API_BASE_ENV = "BGE_M3_API_BASE"
BGE_M3_API_KEY_ENV = "BGE_M3_API_KEY"
BGE_M3_LOCAL_API_BASE = "http://bge-m3:8080/v1"
# compose.gateway.yml mounts GPU_HOST_CA_BUNDLE here and points SSL_CERT_FILE
# at it. Without the GPU host the file is empty, and an SSL_CERT_FILE naming it
# would break every HTTPS call, cloud providers included.
GPU_HOST_CA_PATH = "/etc/ssl/certs/gpu-host-ca-bundle.pem"
PEM_CERTIFICATE = "-----BEGIN CERTIFICATE-----"
SECRETS_DIR_ENV = "GATEWAY_SECRETS_DIR"
REQUIRED_SECRET_FILES = ("LITELLM_MASTER_KEY", "PG_PASSWORD")
# Database URL -> secret file with its password. The URL in Compose has none.
DATABASE_URL_PASSWORDS = {"DATABASE_URL": "PG_PASSWORD", "VECTOR_DATABASE_URL": "PG_VECTOR_PASSWORD"}


def with_database_password(url: str, password: str) -> str:
    """Add the password to a database URL that names a user but no password."""
    parts = urlsplit(url)
    if not parts.username or parts.password is not None:
        raise ValueError("a database URL used with secret files must name a user and no password")
    user, _, host = parts.netloc.rpartition("@")
    return parts._replace(netloc=f"{user}:{quote(password, safe='')}@{host}").geturl()


def load_secret_files(environ: MutableMapping[str, str]) -> None:
    """Read each file of GATEWAY_SECRETS_DIR into the variable it is named after.

    An empty file is an unset optional credential. Does nothing without the
    setting. Errors name the secret, never its value.
    """
    raw = environ.get(SECRETS_DIR_ENV, "").strip()
    if not raw:
        return
    values: dict[str, str] = {}
    for path in sorted(Path(raw).iterdir()):
        if path.is_file():
            values[path.name] = path.read_text(encoding="utf-8").rstrip("\r\n")
    missing = [name for name in REQUIRED_SECRET_FILES if not values.get(name)]
    if missing:
        raise ValueError(f"empty or missing secret files in {raw}: " + ", ".join(missing))
    for url_name, secret_name in DATABASE_URL_PASSWORDS.items():
        # The gateway needs the URL only, not the password beside it.
        password = values.pop(secret_name, "")
        if password and environ.get(url_name):
            environ[url_name] = with_database_password(environ[url_name], password)
    environ.update(values)


def service_resolves(host: str, port: int) -> bool:
    try:
        socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return False
    return True


def lens_is_available(host: str = LENS_HOST) -> bool:
    return service_resolves(host, LENS_PORT)


def general_settings(config: dict[str, Any]) -> dict[str, Any]:
    settings = config.setdefault("general_settings", {})
    if not isinstance(settings, dict):
        raise ValueError("general_settings must be a mapping")
    return settings


def with_lens_tracing(config: dict[str, Any]) -> dict[str, Any]:
    general_settings(config)["tracing"] = {"store": {"type": "lens"}}
    return config


def without_lens_tracing(config: dict[str, Any]) -> dict[str, Any]:
    settings = config.get("general_settings")
    if isinstance(settings, dict):
        settings.pop("tracing", None)
    return config


def validate_lens_environment(environ: Mapping[str, str] = os.environ) -> None:
    missing = [name for name in LENS_ENV if not environ.get(name)]
    if missing:
        raise ValueError(
            "Lens is running but LiteLLM is missing required environment variables: "
            + ", ".join(missing)
        )
    for name in LENS_SECRETS:
        if len(environ[name].encode()) not in LENS_SECRET_LENGTH:
            raise ValueError(f"{name} must contain between 32 and 512 characters")
    if environ["LITELLM_LENS_SERVICE_TOKEN"] == environ["LENS_GATEWAY_SECRET"]:
        raise ValueError(
            "LITELLM_LENS_SERVICE_TOKEN and LENS_GATEWAY_SECRET must be different secrets"
        )
    for name in ("LITELLM_LENS_URL", "LITELLM_LENS_PUBLIC_URL"):
        parsed = urlsplit(environ[name])
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError(
                f"{name} must be an http(s) URL with a host; set LENS_HOST in .env.optional"
            )


def validate_decider_endpoint(environ: Mapping[str, str] = os.environ) -> bool:
    """Return whether the Strands Decider is configured; fail closed on an unsafe endpoint."""
    if environ.get(LEGACY_D3_API_BASE_ENV, "").strip():
        raise ValueError(
            f"D3-mini was removed: delete {LEGACY_D3_API_BASE_ENV} and D3_DECISION_API_KEY from .env, "
            f"and set {DECIDER_API_BASE_ENV} and {DECIDER_API_KEY_ENV} for the GPU host's Strands Decider"
        )
    value = environ.get(DECIDER_API_BASE_ENV, "").strip()
    if not value:
        return False
    if not environ.get(DECIDER_API_KEY_ENV, "").strip():
        raise ValueError(f"{DECIDER_API_BASE_ENV} is set, so {DECIDER_API_KEY_ENV} is required")
    parsed = urlsplit(value)
    try:
        port_is_valid = parsed.port is None or parsed.port > 0
    except ValueError:
        port_is_valid = False
    if (
        not port_is_valid
        or parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path.rstrip("/")
    ):
        raise ValueError(
            f"{DECIDER_API_BASE_ENV} must be an https:// base URL without a path, "
            "or empty to run without the Strands Decider"
        )
    return True


def validate_bge_m3_endpoint(environ: Mapping[str, str] = os.environ) -> bool:
    """Return whether BGE-M3 is configured; only the on-host profile is accepted."""
    value = environ.get(BGE_M3_API_BASE_ENV, "").strip()
    if not value:
        return False
    if value != BGE_M3_LOCAL_API_BASE:
        raise ValueError(
            f"{BGE_M3_API_BASE_ENV} must be {BGE_M3_LOCAL_API_BASE} (the on-host bge-m3 profile), "
            "or empty to run without BGE-M3"
        )
    if not environ.get(BGE_M3_API_KEY_ENV, "").strip():
        raise ValueError(f"{BGE_M3_API_BASE_ENV} is set, so {BGE_M3_API_KEY_ENV} is required")
    return True


def without_decider(config: dict[str, Any]) -> None:
    """Remove the static strands-decider model, which needs STRANDS_DECIDER_API_BASE."""
    static = config.get("model_list") or []
    config["model_list"] = [
        item for item in static if not (isinstance(item, dict) and item.get("model_name") == DECIDER_MODEL_NAME)
    ]


def gpu_host_trust(environ: MutableMapping[str, str]) -> bool:
    """Return whether the GPU host CA bundle is trusted.

    SSL_CERT_FILE is kept only while it names a file holding certificates.
    Otherwise it is removed, so the image's public roots apply, and a
    Strands Decider URL, which needs the GPU host's CA, fails closed.
    """
    path = environ.get("SSL_CERT_FILE")
    if path is None:
        return False
    try:
        usable = Path(path).is_file() and PEM_CERTIFICATE in Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        usable = False
    if usable:
        return path == GPU_HOST_CA_PATH
    environ.pop("SSL_CERT_FILE")
    if environ.get(DECIDER_API_BASE_ENV, "").strip().startswith("https://"):
        raise ValueError(
            f"{DECIDER_API_BASE_ENV} points at the GPU host, but GPU_HOST_CA_BUNDLE is not a certificate "
            "bundle; build it with ./scripts/maintenance.py generate gpu-ca-bundle --root-ca rootCA.pem, "
            f"or leave {DECIDER_API_BASE_ENV} empty to run without the GPU host"
        )
    return False


def with_sovereign_models(config: dict[str, Any], environ: Mapping[str, str]) -> tuple[str, list[str]]:
    """Append the environment's provider models; return (region, model names)."""
    region, entries = sovereign_model_list(environ)
    for entry in entries:
        credentials = entry["litellm_params"].get("vertex_credentials")
        if credentials and not Path(credentials).is_file():
            raise ValueError(
                f"Vertex AI credentials file {credentials} is missing; put "
                "VERTEX_CREDENTIALS_FILE in PROVIDER_SECRETS_DIR"
            )
    static = config.get("model_list") or []
    if not isinstance(static, list):
        raise ValueError("model_list must be a list")
    clashes = sorted(
        {item.get("model_name") for item in static if isinstance(item, dict)}
        & {entry["model_name"] for entry in entries}
    )
    if clashes:
        raise ValueError(f"model names already defined in the static config: {', '.join(clashes)}")
    config["model_list"] = [*entries, *static]
    return region, [entry["model_name"] for entry in entries]


PII_ASSIST_MODEL_NAME = "pii-assist"
PII_ASSIST_API_BASE_ENV = "PII_ASSIST_API_BASE"
PII_ASSIST_API_KEY_ENV = "PII_ASSIST_API_KEY"
PII_ASSIST_VLLM_MODEL_ENV = "PII_ASSIST_VLLM_MODEL"
# The name the vLLM server serves (vllm serve ... --served-model-name gemma4).
PII_ASSIST_DEFAULT_VLLM_MODEL = "gemma4"
# A served model name or a Hugging Face repository id (organisation/name).
VLLM_MODEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}(?:/[A-Za-z0-9][A-Za-z0-9._-]{0,95})?")
API_KEY_RE = re.compile(r"[A-Za-z0-9._~-]{32,512}")


def validate_local_api_base(value: str) -> str:
    """Accept only an on-host or private-network model server, never a cloud API."""
    parsed = urlsplit(value)
    host = parsed.hostname or ""
    if (
        parsed.scheme not in {"http", "https"}
        or not host
        or parsed.path not in {"", "/", "/v1", "/v1/"}
        or parsed.query
        or parsed.fragment
        or parsed.username
        or parsed.password
    ):
        raise ValueError(
            f"{PII_ASSIST_API_BASE_ENV} must be an http(s) base URL, optionally ending in /v1, "
            "without other path segments or credentials"
        )
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    local = (
        host == "host.docker.internal"
        or (address is None and "." not in host)  # a Compose service name
        or (address is not None and address.is_private and not address.is_link_local)
    )
    if not local:
        raise ValueError(
            f"{PII_ASSIST_API_BASE_ENV} must name host.docker.internal, a Compose service, or a "
            "private address: personal data is sent to this model unmasked, so it must not be a "
            "cloud API (cloud models come only from the region-locked provider variables)"
        )
    # vLLM serves its OpenAI-compatible API under /v1.
    return f"{parsed.scheme}://{parsed.netloc}/v1"


def with_pii_assist(config: dict[str, Any], environ: Mapping[str, str]) -> str | None:
    """Add the local pii-assist model when configured; return its vLLM model name."""
    api_base = environ.get(PII_ASSIST_API_BASE_ENV, "").strip()
    if not api_base:
        return None
    api_base = validate_local_api_base(api_base)
    model = environ.get(PII_ASSIST_VLLM_MODEL_ENV, "").strip() or PII_ASSIST_DEFAULT_VLLM_MODEL
    if not VLLM_MODEL_RE.fullmatch(model):
        raise ValueError(
            f"{PII_ASSIST_VLLM_MODEL_ENV} must be the model name the vLLM server serves, such as gemma4"
        )
    # The model reads prompts unmasked, so its server must require a key.
    api_key = environ.get(PII_ASSIST_API_KEY_ENV, "")
    if not API_KEY_RE.fullmatch(api_key) or api_key.startswith("replace_with_"):
        raise ValueError(
            f"{PII_ASSIST_API_KEY_ENV} must be 32-512 URL-safe random characters, the key the vLLM "
            "server was started with (vllm serve ... --api-key); generate one with 'openssl rand -hex 32'"
        )
    static = config.get("model_list") or []
    if any(isinstance(item, dict) and item.get("model_name") == PII_ASSIST_MODEL_NAME for item in static):
        raise ValueError(f"model name {PII_ASSIST_MODEL_NAME} is reserved for the PII assist model")
    config["model_list"] = [
        *static,
        {
            "model_name": PII_ASSIST_MODEL_NAME,
            "litellm_params": {
                "model": f"hosted_vllm/{model}",
                "api_base": api_base,
                # Resolved by LiteLLM at start-up, so the key is not written
                # into the runtime config file.
                "api_key": f"os.environ/{PII_ASSIST_API_KEY_ENV}",
            },
            "model_info": {
                "mode": "chat",
                "description": "Local language and personal-data detection for the PII guardrail",
            },
        },
    ]
    return model


ENTRA_JWT_TENANT_ENV = "ENTRA_JWT_TENANT_ID"
ENTRA_JWT_AUDIENCE_ENV = "ENTRA_JWT_AUDIENCE"
LICENSE_ENV = "LITELLM_LICENSE"
# LiteLLM reads its token checks from these; only this launcher sets them.
JWT_ENV = ("JWT_PUBLIC_KEY_URL", "JWT_ISSUER", "JWT_AUDIENCE")
GUID_RE = re.compile(r"[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}")
# Any personal Microsoft account can get a token from this tenant.
PERSONAL_ACCOUNTS_TENANT = "9188040d-6c67-4c5b-b112-36a304b66dad"


def with_entra_jwt(config: dict[str, Any], environ: MutableMapping[str, str]) -> bool:
    """Accept the Entra access tokens Open WebUI forwards; return whether that is on.

    Off while ENTRA_JWT_AUDIENCE is empty. The issuer and audience checks are
    always set together with the signing keys: without them LiteLLM would accept
    any token the tenant signs, including ones issued for other applications.

    The licence may be added last. Until then LiteLLM itself refuses every token
    with HTTP 403, while virtual keys keep working.
    """
    for name in JWT_ENV:
        environ.pop(name, None)
    if not environ.get(LICENSE_ENV, "").strip():
        environ.pop(LICENSE_ENV, None)
    audience = environ.get(ENTRA_JWT_AUDIENCE_ENV, "").strip().lower()
    if not audience:
        return False
    tenant = environ.get(ENTRA_JWT_TENANT_ENV, "").strip().lower()
    for name, value in (
        ("OPENWEBUI_LITELLM_API_CLIENT_ID", audience),
        ("OPENWEBUI_MICROSOFT_TENANT_ID", tenant),
    ):
        if not GUID_RE.fullmatch(value):
            raise ValueError(f"{name} must be an Entra GUID to accept Entra access tokens")
    if tenant == PERSONAL_ACCOUNTS_TENANT:
        raise ValueError("OPENWEBUI_MICROSOFT_TENANT_ID must not be the personal Microsoft accounts tenant")
    authority = f"https://login.microsoftonline.com/{tenant}"
    environ["JWT_PUBLIC_KEY_URL"] = f"{authority}/discovery/v2.0/keys"
    environ["JWT_ISSUER"] = f"{authority}/v2.0"
    environ["JWT_AUDIENCE"] = audience
    settings = general_settings(config)
    settings["enable_jwt_auth"] = True
    settings["litellm_jwtauth"] = {
        # The Entra object ID, which LiteLLM's own Entra sign-in uses as well.
        "user_id_jwt_field": "oid",
        "user_email_jwt_field": "email",
        # Entra only identifies people; LiteLLM alone decides their models. A
        # person's own virtual key, mapped to their email, comes first.
        "virtual_key_claim_field": "email",
        "unregistered_jwt_client_behavior": "fallback_team_mapping",
        # Everyone else gets the models of the teams they are in, as stored in
        # LiteLLM, and is refused without one. No *_jwt_field for teams, roles,
        # or scopes may be set here: it would let the token grant access.
        "fallback_to_db_teams": True,
        "enforce_team_based_model_access": True,
        # LiteLLM makes any token with this value in its "scope" claim a proxy
        # administrator, and the setting cannot be switched off. A value no
        # token can carry replaces the public default, litellm_proxy_admin.
        "admin_jwt_scope": secrets.token_urlsafe(32),
        # Adds people on first use, so administrators can put them in a team.
        "user_id_upsert": True,
    }
    _restrict_new_users(config)
    # LiteLLM reads an empty model list as every model. A team that group sync
    # creates must not grant any until an administrator chooses them.
    litellm_settings = config.setdefault("litellm_settings", {})
    litellm_settings["default_team_params"] = {
        **(litellm_settings.get("default_team_params") or {}), "models": ["no-default-models"],
    }
    # LiteLLM lets this header replace the user of an authenticated request, so
    # spend would go to Open WebUI's user ID instead of the key's owner.
    settings["user_header_mappings"] = [
        item for item in settings.get("user_header_mappings") or [] if item.get("litellm_user_role") != "internal_user"
    ]
    return True


SSO_ID_ENV = "MICROSOFT_CLIENT_ID"
SSO_SECRET_ENV = "MICROSOFT_CLIENT_SECRET"
SSO_TENANT_ENV = "MICROSOFT_TENANT"
SSO_EMAIL_ENV = "MICROSOFT_USER_EMAIL_ATTRIBUTE"
SSO_ENV = (SSO_ID_ENV, SSO_SECRET_ENV, SSO_TENANT_ENV, SSO_EMAIL_ENV)
SSO_SECRET_RE = re.compile(r"[A-Za-z0-9._~-]{1,512}")
SSO_EMAIL_ATTRIBUTES = ("userPrincipalName", "mail")


def _restrict_new_users(config: dict[str, Any]) -> None:
    """People from Entra start without models or the right to create keys."""
    settings = config.setdefault("litellm_settings", {})
    # This role reads its own keys and spend and may use its keys, no more.
    # LiteLLM reads an empty model list as every model, which its own Chat page
    # would offer to anyone who signs in. Team models are not affected.
    settings["default_internal_user_params"] = {
        **(settings.get("default_internal_user_params") or {}),
        "user_role": "internal_user_viewer",
        "models": ["no-default-models"],
    }
    # Holds for people whose role an administrator or an Entra app role raised.
    settings["key_generation_settings"] = {
        "team_key_generation": {"allowed_team_member_roles": []},
        "personal_key_generation": {"allowed_user_roles": ["proxy_admin"]},
    }


def with_entra_sso(config: dict[str, Any], environ: MutableMapping[str, str]) -> bool:
    """Let people sign in to LiteLLM's own pages with Entra; return whether that is on.

    People can see their keys and spend, but only administrators create keys.
    """
    values = {name: environ.pop(name, "").strip() for name in SSO_ENV}
    # LiteLLM counts even an empty client ID as configured, so off means absent.
    required = [values[name] for name in SSO_ENV[:3]]
    if not any(required):
        return False
    if not all(required):
        raise ValueError(
            "set all of LITELLM_MICROSOFT_CLIENT_ID, LITELLM_MICROSOFT_CLIENT_SECRET, and "
            "LITELLM_MICROSOFT_TENANT_ID, or none of them"
        )
    for label, name in (("CLIENT", SSO_ID_ENV), ("TENANT", SSO_TENANT_ENV)):
        if not GUID_RE.fullmatch(values[name]):
            raise ValueError(f"LITELLM_MICROSOFT_{label}_ID must be an Entra GUID")
    if values[SSO_TENANT_ENV].lower() == PERSONAL_ACCOUNTS_TENANT:
        raise ValueError("LITELLM_MICROSOFT_TENANT_ID must not be the personal Microsoft accounts tenant")
    if values[SSO_ID_ENV].lower() == environ.get(ENTRA_JWT_AUDIENCE_ENV, "").strip().lower():
        raise ValueError(
            "LITELLM_MICROSOFT_CLIENT_ID and OPENWEBUI_LITELLM_API_CLIENT_ID must be separate app registrations"
        )
    if not SSO_SECRET_RE.fullmatch(values[SSO_SECRET_ENV]):
        raise ValueError("LITELLM_MICROSOFT_CLIENT_SECRET must be the client secret's Value from Entra")
    values[SSO_EMAIL_ENV] = values[SSO_EMAIL_ENV] or SSO_EMAIL_ATTRIBUTES[0]
    if values[SSO_EMAIL_ENV] not in SSO_EMAIL_ATTRIBUTES:
        raise ValueError("LITELLM_MICROSOFT_EMAIL_ATTRIBUTE must be " + " or ".join(SSO_EMAIL_ATTRIBUTES))
    environ.update(values)
    _restrict_new_users(config)
    return True


def entra_jwt_status(enabled: bool, environ: Mapping[str, str]) -> str:
    if not enabled:
        return "not accepted"
    if LICENSE_ENV not in environ:
        return f"configured, but refused until {LICENSE_ENV} is set"
    return "accepted if the licence is valid"


def _enable_lens(config: dict[str, Any], environ: MutableMapping[str, str]) -> None:
    validate_lens_environment(environ)
    with_lens_tracing(config)


def _disable_lens(config: dict[str, Any], environ: MutableMapping[str, str]) -> None:
    without_lens_tracing(config)
    for name in LENS_ENV:
        environ.pop(name, None)


def browser_is_available() -> bool:
    return service_resolves(BROWSER_HOST, BROWSER_PORT)


def _enable_browser(config: dict[str, Any], environ: MutableMapping[str, str]) -> None:
    servers = config.setdefault("mcp_servers", {})
    if not isinstance(servers, dict):
        raise ValueError("mcp_servers must be a mapping")
    servers["browser"] = {
        "url": f"http://{BROWSER_HOST}:{BROWSER_PORT}/mcp",
        "transport": "http",
        "description": "Reads public web pages after running their JavaScript",
        "allowed_tools": ["read_page", "extract_links"],
    }


def _disable_browser(config: dict[str, Any], environ: MutableMapping[str, str]) -> None:
    servers = config.get("mcp_servers")
    if isinstance(servers, dict):
        servers.pop("browser", None)


# The detect callables look the functions up at call time, so tests can patch
# them on this module.
INTEGRATIONS = (
    Integration("Lens", "LITELLM_LENS", "lens", lambda: lens_is_available(),
                _enable_lens, _disable_lens),
    Integration("Browser", "LITELLM_BROWSER", "browser", lambda: browser_is_available(),
                _enable_browser, _disable_browser),
)


def _read_yaml(path: Path) -> Any:
    with path.open(encoding="utf-8") as stream:
        return yaml.safe_load(stream)


def prepare_config(
    source: Path,
    destination: Path,
    environ: MutableMapping[str, str] | None = None,
) -> bool:
    """Write the runtime config and return whether Lens is enabled.

    When ``environ`` is given, the Lens connection variables are removed from it
    while Lens is off, so a launched gateway cannot start its exporter.
    """
    current: MutableMapping[str, str] = dict(os.environ) if environ is None else environ
    layered_config = layered(source, _read_yaml)
    selected = selected_capabilities(declared_capabilities(layered_config), current)
    config, capabilities = with_capabilities(layered_config, source.parent, _read_yaml, selected)
    skipped = skipped_capabilities(capabilities, current, selected)
    if skipped:
        kept = [item["name"] for item in capabilities if item["name"] not in skipped]
        config, capabilities = with_capabilities(layered_config, source.parent, _read_yaml, kept)
    problems = missing_capability_environment(capabilities, current)
    if problems:
        raise ValueError("; ".join(problems))
    decider_enabled = validate_decider_endpoint(current)
    validate_bge_m3_endpoint(current)
    gpu_host_trusted = gpu_host_trust(current)
    if not decider_enabled:
        without_decider(config)
    region, models = with_sovereign_models(config, current)
    assist_model = with_pii_assist(config, current)
    entra_jwt = with_entra_jwt(config, current)
    entra_sso = with_entra_sso(config, current)
    states = {state.name: state for state in apply_integrations(INTEGRATIONS, config, current)}

    with destination.open("w", encoding="utf-8") as stream:
        yaml.safe_dump(config, stream, sort_keys=False)
    print("Traces: Loki through alloy")
    print(
        f"Data sovereignty region: {region}; provider models: "
        + (", ".join(models) if models else "none")
    )
    print(
        "PII assist model: "
        + (f"{PII_ASSIST_MODEL_NAME} (vLLM {assist_model})" if assist_model else "not configured; Presidio runs alone")
    )
    print("Capabilities: " + (", ".join(item["name"] for item in capabilities) or "none"))
    if skipped:
        print("Capabilities skipped until their BGE-M3 settings are set: " + ", ".join(skipped))
    print(
        "Strands Decider: "
        + (current[DECIDER_API_BASE_ENV].strip() if decider_enabled else "not configured; Claude routers classify locally")
        + "; GPU host CA bundle: "
        + ("trusted" if gpu_host_trusted else "not in use")
    )
    print("Entra sign-in to LiteLLM: " + ("on" if entra_sso else "off"))
    print("Entra access tokens: " + entra_jwt_status(entra_jwt, current))
    print("Integration switches: " + "; ".join(f"{state.name} ({state.reason})" for state in states.values()))
    return states["Lens"].enabled


def parse_arguments(arguments: Sequence[str]) -> tuple[Path, Path, list[str]] | None:
    if len(arguments) < 2:
        return None
    source, destination, *rest = arguments
    if not rest:
        return Path(source), Path(destination), []
    if rest[0] != "--" or len(rest) < 2:
        return None
    return Path(source), Path(destination), list(rest[1:])


def main(arguments: Sequence[str] | None = None) -> int:
    parsed = parse_arguments(sys.argv[1:] if arguments is None else arguments)
    if parsed is None:
        print(
            f"Usage: {Path(sys.argv[0]).name} SOURCE DESTINATION [-- COMMAND [ARGUMENT...]]",
            file=sys.stderr,
        )
        return 64

    source, destination, command = parsed
    environment = dict(os.environ)
    try:
        load_secret_files(environment)
        lens_enabled = prepare_config(source, destination, environment)
    except (OSError, ValueError, yaml.YAMLError) as error:
        print(f"Could not prepare LiteLLM runtime config: {error}", file=sys.stderr)
        return 1

    print(f"LiteLLM Lens tracing is {'enabled' if lens_enabled else 'disabled'}")
    if not command:
        return 0
    sys.stdout.flush()
    try:
        os.execvpe(command[0], command, environment)
    except OSError as error:
        print(f"Could not start {command[0]}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
