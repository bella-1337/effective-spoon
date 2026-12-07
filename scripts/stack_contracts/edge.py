"""Traefik edge hardening, abuse limits, and the Xberg sandbox policy."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any, Mapping

import stack_yaml
import xberg_allowlist


def _mentions(value: Any, needle: str) -> bool:
    if isinstance(value, str):
        return needle in value.lower()
    if isinstance(value, dict):
        return any(_mentions(key, needle) or _mentions(item, needle) for key, item in value.items())
    if isinstance(value, list):
        return any(_mentions(item, needle) for item in value)
    return False


def traefik_dynamic_config_failures(source: str) -> list[str]:
    """Reject Traefik file-provider config that could route to SearXNG."""
    if _mentions(stack_yaml.loads(source), "searxng"):
        return ["Traefik dynamic configuration must not route to internal-only SearXNG"]
    return []


EDGE_MIDDLEWARES = (
    "edge-security-headers",
    "edge-strip-identity-headers",
    "edge-rate-limit",
    "edge-in-flight",
)


IDENTITY_STRIP_MIDDLEWARE = "edge-strip-identity-headers"


def gateway_identity_headers(gateway_config_source: str) -> set[str]:
    """Header names a LiteLLM config trusts for the request's user or customer."""
    settings = stack_yaml.mapping(
        stack_yaml.mapping(stack_yaml.loads(gateway_config_source)).get("general_settings")
    )
    headers = {
        str(stack_yaml.mapping(entry).get("header_name"))
        for entry in stack_yaml.sequence(settings.get("user_header_mappings"))
        if stack_yaml.mapping(entry).get("header_name")
    }
    legacy = settings.get("user_header_name")
    if isinstance(legacy, str) and legacy.strip():
        headers.add(legacy.strip())
    return headers


def identity_header_strip_failures(
    traefik_source: str, gateway_config_sources: Mapping[str, str]
) -> list[str]:
    """Require Traefik to remove every header a gateway trusts for identity.

    A gateway that maps a request header to its LiteLLM user or customer would
    otherwise let any public client with a key bill or log as another person.
    """
    middlewares = stack_yaml.mapping(
        stack_yaml.mapping(stack_yaml.mapping(stack_yaml.loads(traefik_source)).get("http")).get(
            "middlewares"
        )
    )
    custom = stack_yaml.mapping(
        stack_yaml.mapping(middlewares.get(IDENTITY_STRIP_MIDDLEWARE).get("headers"))
        if isinstance(middlewares.get(IDENTITY_STRIP_MIDDLEWARE), dict)
        else {}
    ).get("customRequestHeaders")
    stripped = {
        str(name).lower()
        for name, value in stack_yaml.mapping(custom).items()
        if value == ""
    }
    failures: list[str] = []
    for config_name, source in sorted(gateway_config_sources.items()):
        for header in sorted(gateway_identity_headers(source)):
            if header.lower() not in stripped:
                failures.append(
                    f"{config_name} trusts identity header {header}, which Traefik "
                    f"{IDENTITY_STRIP_MIDDLEWARE} does not remove from public requests"
                )
    return failures


WEAK_TLS12_CIPHER_RE = re.compile(r"_CBC_|_SHA$|_RC4_|_3DES_")


def traefik_edge_hardening_failures(source: str) -> list[str]:
    """Require the edge TLS policy, security headers, and abuse limits."""
    config = stack_yaml.mapping(stack_yaml.loads(source))
    failures: list[str] = []
    default_tls = stack_yaml.mapping(
        stack_yaml.mapping(stack_yaml.mapping(config.get("tls")).get("options")).get("default")
    )
    if default_tls.get("minVersion") not in {"VersionTLS12", "VersionTLS13"}:
        failures.append("Traefik default TLS options must require TLS 1.2 or newer")
    ciphers = stack_yaml.sequence(default_tls.get("cipherSuites"))
    if not ciphers or any(WEAK_TLS12_CIPHER_RE.search(str(cipher)) for cipher in ciphers):
        failures.append("Traefik TLS 1.2 cipher suites must be an explicit AEAD-only list")
    middlewares = stack_yaml.mapping(stack_yaml.mapping(config.get("http")).get("middlewares"))
    sts = stack_yaml.mapping(
        stack_yaml.mapping(middlewares.get("edge-security-headers")).get("headers")
    ).get("stsSeconds")
    if not isinstance(sts, int) or isinstance(sts, bool) or sts < 1:
        failures.append("Traefik must send an HSTS header")
    for name in EDGE_MIDDLEWARES:
        if not isinstance(middlewares.get(name), dict):
            failures.append(f"Traefik dynamic configuration is missing middleware {name}")
    return failures


def edge_and_abuse_compose_failures(services: Mapping[str, Any]) -> list[str]:
    """Reject Compose drift that would undo the DDoS and MITM protections."""
    failures: list[str] = []
    traefik = services.get("traefik")
    if isinstance(traefik, dict):
        command = traefik.get("command", []) or []
        entrypoint_middlewares = next(
            (
                str(argument).partition("=")[2]
                for argument in command
                if str(argument).startswith("--entrypoints.websecure.http.middlewares=")
            ),
            "",
        )
        attached = {name.partition("@")[0] for name in entrypoint_middlewares.split(",")}
        missing = [name for name in EDGE_MIDDLEWARES if name not in attached]
        if missing:
            failures.append(
                "Traefik websecure entrypoint lacks edge middlewares: " + ", ".join(missing)
            )
        if any(
            str(argument).startswith("--entrypoints.websecure.forwardedheaders")
            for argument in command
        ):
            failures.append("Traefik must not trust client-supplied forwarded headers")
        # Without it, a second copy of the stack on the same Docker host joins
        # this Traefik's routers and receives part of its traffic.
        if not any(
            str(argument).startswith("--providers.docker.constraints=Label(`com.docker.compose.project`,")
            for argument in command
        ):
            failures.append("Traefik must route only its own Compose project (providers.docker.constraints)")

    for name in ("traefik", "litellm-prod", "litellm-dev", "blackbox", "xberg-egress-proxy"):
        service = services.get(name)
        if not isinstance(service, dict):
            continue
        cap_drop = {str(cap).upper() for cap in service.get("cap_drop", []) or []}
        if not cap_drop & {"NET_RAW", "ALL"}:
            failures.append(f"{name} must drop NET_RAW to prevent ARP spoofing")

    for name in ("presidio-analyzer", "presidio-anonymizer"):
        service = services.get(name)
        if not isinstance(service, dict):
            continue
        environment = service.get("environment", {})
        workers = str(environment.get("WORKERS", "")) if isinstance(environment, dict) else ""
        if not workers.isdigit() or int(workers) < 2:
            failures.append(f"{name} needs at least two workers so one prompt cannot stall masking")
    # The analyzer holds English, German, and French spaCy pipelines (about
    # 2.4 GiB); without preloading, every worker loads its own copy.
    for name in ("presidio-analyzer",):
        service = services.get(name)
        environment = service.get("environment", {}) if isinstance(service, dict) else {}
        if isinstance(service, dict) and "--preload" not in str(
            (environment if isinstance(environment, dict) else {}).get("GUNICORN_CMD_ARGS", "")
        ):
            failures.append(f"{name} must preload its models (GUNICORN_CMD_ARGS=--preload) so workers share them")
    return failures


def xberg_sandbox_policy_failures(root: Path) -> list[str]:
    """Keep Xberg local-file access, plaintext egress, and DNS exfiltration closed."""
    failures: list[str] = []
    security = root / "security"
    with (security / "xberg-config.toml").open("rb") as handle:
        url_config = tomllib.load(handle).get("url", {})
    if url_config.get("allow_local_file_inputs") is not False or url_config.get(
        "allow_file_uris"
    ) is not False:
        failures.append("Xberg must disable local path and file:// inputs")

    squid = [
        line.strip()
        for line in (security / "xberg-egress-squid.conf").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    access = [line for line in squid if line.startswith("http_access ")]
    if "http_access deny !CONNECT" not in access:
        failures.append("Xberg egress proxy must allow only HTTPS CONNECT tunnels")
    if any(re.fullmatch(r"acl Safe_ports port 80", line) for line in squid):
        failures.append("Xberg egress proxy must not allow plaintext port 80")
    # The mode's name-only rules (generated) must run before the dst ACLs,
    # which resolve DNS.
    try:
        policy_index = squid.index("include /etc/squid/xberg-egress-policy.conf")
        dst_index = min(index for index, line in enumerate(squid) if line.startswith("http_access") and "blocked_ipv" in line)
    except ValueError:
        failures.append("Xberg egress proxy must apply its name policy before resolving names")
    else:
        if policy_index > dst_index:
            failures.append("Xberg egress proxy must apply its name policy before resolving names")
    if "pinger_enable off" not in squid:
        failures.append("Xberg egress proxy must disable the raw-socket ICMP pinger")

    try:
        policy = xberg_allowlist.load_policy(root)
    except xberg_allowlist.DestinationError as error:
        failures.append(f"Xberg destinations are invalid: {error}")
        return failures
    proxy_policy = (security / "xberg-egress-policy.conf").read_text(encoding="utf-8") if (security / "xberg-egress-policy.conf").is_file() else ""
    zones_source = (security / "xberg-dns-zones.conf").read_text(encoding="utf-8")
    options_source = (security / "xberg-dns.conf").read_text(encoding="utf-8")
    compose = stack_yaml.mapping(stack_yaml.load(root / "docker-compose.yml"))
    proxy = stack_yaml.mapping(stack_yaml.mapping(compose.get("services")).get("xberg-egress-proxy"))
    proxy_dns = [str(entry) for entry in stack_yaml.sequence(proxy.get("dns"))]
    if len(proxy_dns) != 1 or not proxy_dns[0].startswith("${XBERG_DNS_IP"):
        failures.append("Xberg egress proxy must resolve names through the sandbox resolver (dns: XBERG_DNS_IP)")

    if policy.mode == "allowlist":
        if "http_access deny !xberg_allowed" not in proxy_policy:
            failures.append("Xberg egress proxy must deny unlisted names in allowlist mode")
        root_zone = (security / "xberg-dns-deny-root.zone").read_text(encoding="utf-8")
        if not re.search(r'zone\s+"\."\s*\{[^}]*type\s+primary;', zones_source):
            failures.append("Xberg DNS relay must serve an authoritative empty root in allowlist mode")
        forward_zones = set(
            re.findall(r'zone\s+"([^"]+)"\s*\{[^}]*type\s+forward;', zones_source)
        )
        delegated = {
            name.rstrip(".")
            for name in re.findall(r"^(\S+)\s+IN\s+NS\s+", root_zone, re.MULTILINE)
            if name not in {"@", "."}
        }
        if forward_zones != delegated:
            failures.append("Xberg DNS forward zones and root delegations are not aligned")
    else:
        for rule, message in (
            ("http_access deny xberg_denied", "deny the manual [[deny]] names"),
            ("http_access deny xberg_ip_literal", "refuse IP-literal destinations"),
        ):
            if rule not in proxy_policy:
                failures.append(f"Xberg egress proxy must {message} in denylist mode")
        if not re.search(r'response-policy\s*\{[^}]*"xberg-deny-manual";[^}]*"xberg-deny-lists";', options_source):
            failures.append("Xberg DNS relay must apply both deny response-policy zones in denylist mode")
        # A missing include stops named, so the resolver never runs without the lists.
        if 'include "/etc/bind/denylists/lists.conf";' not in zones_source:
            failures.append("Xberg DNS relay must refuse to start without the downloaded deny lists")
        with (security / "xberg-config.toml").open("rb") as handle:
            ssrf = tomllib.load(handle).get("url", {}).get("crawl", {}).get("ssrf", {})
        if ssrf.get("scheme_allowlist") != ["https"]:
            failures.append("Xberg must accept only https:// URLs in denylist mode")
        if not policy.deny_lists:
            failures.append("Xberg denylist mode needs at least one [[deny_list]]")
    # The SSRF policy, both DNS files, and the Squid allowlist are generated
    # from one source; comparing the rendered text also catches mismatched
    # exact/subdomain semantics, which a name-only comparison cannot.
    failures.extend(xberg_allowlist.drift_failures(root))
    return failures
