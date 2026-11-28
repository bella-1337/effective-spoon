"""Render Xberg's egress policy from security/xberg-destinations.toml.

Xberg's SSRF policy, its sandbox DNS resolver, and its Squid egress proxy each
need the same policy in a different format and with different matching rules.
Keeping hand-edited copies in step failed in practice, so this module owns
them: it validates the single source and generates every file, and the doctor
contract rejects any drift.

The source picks one of two modes:

- ``denylist`` (default): Xberg may fetch any public HTTPS host except the
  manual ``[[deny]]`` entries and the downloaded ``[[deny_list]]`` lists
  (adult content and computer gaming by default). The resolver answers
  NXDOMAIN for every denied name through BIND response-policy zones, and the
  proxy resolves through it, so neither Xberg nor the proxy can reach them.
- ``allowlist``: Xberg may fetch only the ``[[destination]]`` hosts. The
  resolver answers NXDOMAIN for every other name without querying upstream.

Both modes keep HTTPS only, no local files, and no private addresses.

Hostnames end up inside BIND and Squid configuration, so every name, whether
from the source file or a downloaded list, is validated strictly before
anything is rendered; a quote, semicolon, or newline in a name would
otherwise inject configuration.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import tomllib
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

SOURCE = Path("security/xberg-destinations.toml")
SSRF_CONFIG = Path("security/xberg-config.toml")
PROXY_ALLOWLIST = Path("security/xberg-egress-allowlist.txt")
PROXY_DENYLIST = Path("security/xberg-egress-denylist.txt")
PROXY_POLICY = Path("security/xberg-egress-policy.conf")
DNS_OPTIONS = Path("security/xberg-dns.conf")
DNS_ZONES = Path("security/xberg-dns-zones.conf")
DNS_ROOT_ZONE = Path("security/xberg-dns-deny-root.zone")
DNS_DENY_MANUAL = Path("security/xberg-dns-deny-manual.rpz")
GENERATED_FILES = (
    SSRF_CONFIG,
    PROXY_ALLOWLIST,
    PROXY_DENYLIST,
    PROXY_POLICY,
    DNS_OPTIONS,
    DNS_ZONES,
    DNS_ROOT_ZONE,
    DNS_DENY_MANUAL,
)
# Downloaded deny lists: local state, never committed (see .gitignore).
DENYLIST_DIR = Path("security/xberg-denylists")
DENYLIST_ZONE = DENYLIST_DIR / "lists.rpz"
# Declares the downloaded zone. The resolver config includes it, and a missing
# include stops named from starting, so the resolver never runs unfiltered
# (a missing zone file alone would only disable that zone).
DENYLIST_ZONE_CONF = DENYLIST_DIR / "lists.conf"
DENYLIST_MANIFEST = DENYLIST_DIR / "manifest.json"
LIST_ZONE_CONF = (
    "// Written by `python3 scripts/maintenance.py xberg-denylist update`. Local\n"
    "// state: never edit or commit.\n"
    'zone "xberg-deny-lists" {\n'
    "    type primary;\n"
    '    file "/etc/bind/denylists/lists.rpz";\n'
    "};\n"
)

# Services that read the generated files, in restart order: Xberg depends on
# the resolver and the proxy.
SANDBOX_SERVICES = ("xberg-dns", "xberg-egress-proxy", "xberg")

MODES = ("denylist", "allowlist")
LIST_FORMATS = ("rpz", "domains")
MAX_LIST_BYTES = 64 * 1024 * 1024
DOWNLOAD_TIMEOUT_SECONDS = 120

_LABEL = r"(?!-)[a-z0-9-]{1,63}(?<!-)"
# At least two labels and an alphabetic top-level label, so IP literals,
# single-label names, wildcards, and uppercase spellings are all rejected.
_HOST_RE = re.compile(rf"(?=.{{1,253}}\Z)(?:{_LABEL}\.)+(?=[a-z0-9-]*[a-z])(?!-)[a-z0-9-]{{2,63}}(?<!-)")
_LIST_NAME_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
# RPZ list lines: "name CNAME ." or "*.name CNAME .", optionally with a TTL
# and class. Anything else (SOA, NS, comments, other actions) is skipped.
_RPZ_LINE_RE = re.compile(r"^(\*\.)?(\S+?)\.?\s+(?:\d+\s+)?(?:IN\s+)?CNAME\s+\.\s*(?:;.*)?$", re.IGNORECASE)
_DESTINATION_KEYS = {"host", "subdomains", "dns_aliases"}
_DENY_KEYS = {"host", "reason"}
_DENY_LIST_KEYS = {"name", "category", "url", "format", "licence", "min_entries"}

GENERATED_NOTICE = (
    "GENERATED from security/xberg-destinations.toml by\n"
    "`python3 scripts/maintenance.py xberg-allowlist render`. Do not edit:\n"
    "change the source file and run `xberg-allowlist apply`."
)


class DestinationError(ValueError):
    """The destination source is invalid; the message lists every problem."""


@dataclass(frozen=True)
class Destination:
    host: str
    subdomains: bool
    dns_aliases: tuple[str, ...]


@dataclass(frozen=True)
class DenyList:
    name: str
    category: str
    url: str
    format: str
    licence: str
    min_entries: int


@dataclass(frozen=True)
class Policy:
    mode: str
    destinations: tuple[Destination, ...]
    # Manual deny entries; each also denies every name below it.
    deny: tuple[str, ...]
    deny_lists: tuple[DenyList, ...]


def _covers(zone: str, name: str) -> bool:
    """Whether DNS name `name` is `zone` or lies below it."""
    return name == zone or name.endswith("." + zone)


def _parse_destination_entries(entries: Any, required: bool, problems: list[str]) -> tuple[Destination, ...]:
    if not isinstance(entries, list) or (required and not entries):
        problems.append("define at least one [[destination]]")
        entries = []

    destinations: list[Destination] = []
    for index, entry in enumerate(entries, start=1):
        label = f"destination {index}"
        if not isinstance(entry, dict):
            problems.append(f"{label} must be a table")
            continue
        extra = set(entry) - _DESTINATION_KEYS
        if extra:
            problems.append(f"{label} has unknown keys: " + ", ".join(sorted(extra)))
        host = entry.get("host")
        if not isinstance(host, str) or not _HOST_RE.fullmatch(host):
            problems.append(
                f"{label} host {host!r} is not a lowercase DNS name "
                "(no scheme, port, path, wildcard, or IP address)"
            )
            continue
        label = f"destination {host}"
        subdomains = entry.get("subdomains", False)
        if not isinstance(subdomains, bool):
            problems.append(f"{label}: subdomains must be true or false")
            subdomains = False
        aliases = entry.get("dns_aliases", [])
        if not isinstance(aliases, list):
            problems.append(f"{label}: dns_aliases must be a list")
            aliases = []
        valid_aliases: list[str] = []
        for alias in aliases:
            if not isinstance(alias, str) or not _HOST_RE.fullmatch(alias):
                problems.append(f"{label}: dns_aliases entry {alias!r} is not a lowercase DNS name")
            elif alias in valid_aliases or alias == host:
                problems.append(f"{label}: dns_aliases repeats {alias}")
            else:
                valid_aliases.append(alias)
        destinations.append(Destination(host, subdomains, tuple(valid_aliases)))

    seen: set[str] = set()
    for destination in destinations:
        if destination.host in seen:
            problems.append(f"destination {destination.host} is listed twice")
        seen.add(destination.host)
    # Squid rejects overlapping dstdomain entries, and an overlap means one
    # entry is redundant or broader than intended.
    for destination in destinations:
        for other in destinations:
            if (
                other is not destination
                and other.subdomains
                and other.host != destination.host
                and _covers(other.host, destination.host)
            ):
                problems.append(
                    f"destination {destination.host} is already covered by "
                    f"{other.host} with subdomains = true"
                )
    return tuple(destinations)


def _parse_deny_entries(entries: Any, problems: list[str]) -> tuple[str, ...]:
    if not isinstance(entries, list):
        problems.append("[[deny]] must be a list of tables")
        return ()
    hosts: list[str] = []
    for index, entry in enumerate(entries, start=1):
        label = f"deny {index}"
        if not isinstance(entry, dict):
            problems.append(f"{label} must be a table")
            continue
        extra = set(entry) - _DENY_KEYS
        if extra:
            problems.append(f"{label} has unknown keys: " + ", ".join(sorted(extra)))
        host = entry.get("host")
        if not isinstance(host, str) or not _HOST_RE.fullmatch(host):
            problems.append(
                f"{label} host {host!r} is not a lowercase DNS name "
                "(no scheme, port, path, wildcard, or IP address)"
            )
            continue
        if "reason" in entry and not isinstance(entry["reason"], str):
            problems.append(f"deny {host}: reason must be text")
        if host in hosts:
            problems.append(f"deny {host} is listed twice")
            continue
        hosts.append(host)
    # A deny entry always covers its subdomains, so a name below another
    # entry is redundant (and Squid rejects the overlap).
    for host in hosts:
        for other in hosts:
            if other != host and _covers(other, host):
                problems.append(f"deny {host} is already covered by deny {other}")
    return tuple(hosts)


def _parse_deny_lists(entries: Any, problems: list[str]) -> tuple[DenyList, ...]:
    if not isinstance(entries, list):
        problems.append("[[deny_list]] must be a list of tables")
        return ()
    lists: list[DenyList] = []
    for index, entry in enumerate(entries, start=1):
        label = f"deny_list {index}"
        if not isinstance(entry, dict):
            problems.append(f"{label} must be a table")
            continue
        extra = set(entry) - _DENY_LIST_KEYS
        missing = _DENY_LIST_KEYS - set(entry)
        if extra:
            problems.append(f"{label} has unknown keys: " + ", ".join(sorted(extra)))
        if missing:
            problems.append(f"{label} is missing: " + ", ".join(sorted(missing)))
            continue
        name = entry["name"]
        if not isinstance(name, str) or not _LIST_NAME_RE.fullmatch(name):
            problems.append(f"{label} name {name!r} must be lowercase letters, digits, and hyphens")
            continue
        label = f"deny_list {name}"
        url = entry["url"]
        if not isinstance(url, str) or not re.fullmatch(r"https://[^\s\"'<>]+", url):
            problems.append(f"{label}: url must be an https:// URL")
        if entry["format"] not in LIST_FORMATS:
            problems.append(f"{label}: format must be one of " + ", ".join(LIST_FORMATS))
        for key in ("category", "licence"):
            if not isinstance(entry[key], str) or not entry[key].strip():
                problems.append(f"{label}: {key} must be non-empty text")
        minimum = entry["min_entries"]
        if not isinstance(minimum, int) or isinstance(minimum, bool) or minimum < 1:
            problems.append(f"{label}: min_entries must be a positive integer")
            minimum = 1
        if any(item.name == name for item in lists):
            problems.append(f"{label} is listed twice")
            continue
        lists.append(DenyList(name, str(entry["category"]), str(url), str(entry["format"]), str(entry["licence"]), minimum))
    return tuple(lists)


def parse_policy(data: Mapping[str, Any]) -> Policy:
    problems: list[str] = []
    unknown = set(data) - {"mode", "destination", "deny", "deny_list"}
    if unknown:
        problems.append("unknown top-level keys: " + ", ".join(sorted(unknown)))
    mode = data.get("mode", "denylist")
    if mode not in MODES:
        problems.append(f"mode must be one of {', '.join(MODES)}, not {mode!r}")
        mode = "denylist"
    destinations = _parse_destination_entries(data.get("destination", []), mode == "allowlist", problems)
    deny = _parse_deny_entries(data.get("deny", []), problems)
    deny_lists = _parse_deny_lists(data.get("deny_list", []), problems)
    if problems:
        raise DestinationError("; ".join(problems))
    return Policy(mode, destinations, deny, deny_lists)


def parse_destinations(data: Mapping[str, Any]) -> tuple[Destination, ...]:
    """The [[destination]] entries alone, validated as in allowlist mode."""
    problems: list[str] = []
    unknown = set(data) - {"destination"}
    if unknown:
        problems.append("unknown top-level keys: " + ", ".join(sorted(unknown)))
    destinations = _parse_destination_entries(data.get("destination", []), True, problems)
    if problems:
        raise DestinationError("; ".join(problems))
    return destinations


def load_policy(root: Path) -> Policy:
    path = root / SOURCE
    if not path.is_file() or path.is_symlink():
        raise DestinationError(f"{SOURCE} is missing or unsafe")
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except tomllib.TOMLDecodeError as error:
        raise DestinationError(f"{SOURCE} is not valid TOML: {error}") from None
    return parse_policy(data)


def load_destinations(root: Path) -> tuple[Destination, ...]:
    return load_policy(root).destinations


def host_allowed(policy: Policy | tuple[Destination, ...], host: str) -> bool:
    """Whether the committed policy lets Xberg fetch `host`.

    In denylist mode this checks only the manual [[deny]] entries; the
    downloaded lists are local state and checked by the resolver.
    """
    if isinstance(policy, tuple):
        policy = Policy("allowlist", policy, (), ())
    if policy.mode == "denylist":
        return not any(_covers(entry, host) for entry in policy.deny)
    return any(
        host == item.host or (item.subdomains and _covers(item.host, host))
        for item in policy.destinations
    )


def _dns_zones(destinations: tuple[Destination, ...]) -> list[tuple[str, str]]:
    """Forward zones as (name, comment), without names a broader zone covers."""
    candidates: list[tuple[str, str]] = []
    for item in destinations:
        candidates.append((item.host, "Allowlisted destination." if not item.subdomains else "Allowlisted destination and its subdomains."))
        candidates.extend((alias, f"CNAME target of {item.host}.") for alias in item.dns_aliases)
    zones: list[tuple[str, str]] = []
    for name, comment in candidates:
        if any(_covers(other, name) and other != name for other, _ in candidates):
            continue
        if name not in {zone for zone, _ in zones}:
            zones.append((name, comment))
    return zones


def _comment(prefix: str, text: str) -> str:
    return "\n".join(f"{prefix} {line}".rstrip() for line in text.splitlines()) + "\n"


RPZ_HEADER = (
    "$TTL 300\n"
    "@  IN SOA  localhost. nobody.invalid. ( 1 3600 600 86400 300 )\n"
    "@  IN NS   localhost.\n"
)


def rpz_records(names: list[str] | tuple[str, ...]) -> str:
    """NXDOMAIN for each name and every name below it."""
    return "".join(f"{name} CNAME .\n*.{name} CNAME .\n" for name in names)


def render(policy: Policy | tuple[Destination, ...]) -> dict[Path, str]:
    """Return the content of every generated file, keyed by repo-relative path."""
    if isinstance(policy, tuple):
        policy = Policy("allowlist", policy, (), ())
    denylist = policy.mode == "denylist"
    destinations = policy.destinations

    matchers = "".join(
        f'  {{ type = "suffix", value = ".{item.host}" }},\n'
        if item.subdomains
        else f'  {{ type = "exact", value = "{item.host}" }},\n'
        for item in destinations
    )
    ssrf_head = (
        _comment("#", GENERATED_NOTICE)
        + "#\n"
        "# Xberg extracts untrusted, caller-chosen inputs. Local paths and file:// URIs\n"
        "# would expose the container filesystem to any MCP caller or injected prompt,\n"
        "# so only uploaded bytes and remote URLs are accepted.\n"
        "#\n"
    )
    if denylist:
        ssrf = (
            ssrf_head
            + "# Denylist mode. Every request goes through the Squid egress proxy, which\n"
            "# performs the connection lookup, so Xberg cannot bind its own address check\n"
            "# to the real destination: with that check on, Xberg refuses every hostname\n"
            "# that is not allowlisted. It is therefore off here, and the layers that see\n"
            "# the real destination enforce the policy instead:\n"
            "#   - the sandbox resolver answers NXDOMAIN for every denied name;\n"
            "#   - Squid allows only HTTPS CONNECT to port 443, refuses IP-literal\n"
            "#     destinations, and refuses private, loopback, link-local (cloud\n"
            "#     metadata), and multicast addresses after resolving the name;\n"
            "#   - the xberg-sandbox network is internal: the proxy and the resolver\n"
            "#     are Xberg's only routes out.\n"
            "# Xberg itself still refuses non-HTTPS schemes and local files.\n"
            "[url]\n"
            "allow_local_file_inputs = false\n"
            "allow_file_uris = false\n"
            "\n"
            "[url.crawl]\n"
            "ssrf_deny_private_explicit = false\n"
            "\n"
            "[url.crawl.ssrf]\n"
            "deny_private = false\n"
            'scheme_allowlist = ["https"]\n'
        )
    else:
        ssrf = (
            ssrf_head
            + "# Xberg permits an allowlisted hostname before its built-in private-range\n"
            "# check, so the Squid proxy's destination-address ACLs are what keep an\n"
            "# allowlisted name from reaching a private address.\n"
            "[url]\n"
            "allow_local_file_inputs = false\n"
            "allow_file_uris = false\n"
            "\n"
            "[url.crawl.ssrf]\n"
            "# exact: only that host. suffix \".host\": the host and its subdomains.\n"
            f"allowlist = [\n{matchers}]\n"
        )

    proxy_allow = (
        _comment("#", GENERATED_NOTICE)
        + "#\n"
        "# Squid dstdomain entries for allowlist mode: \"host\" matches only that\n"
        "# host; \".host\" also matches its subdomains.\n"
        + "".join(f"{'.' if item.subdomains else ''}{item.host}\n" for item in destinations)
    )
    proxy_deny = (
        _comment("#", GENERATED_NOTICE)
        + "#\n"
        "# Squid dstdomain entries for denylist mode: the manual [[deny]] entries, each\n"
        "# with its subdomains. The downloaded deny lists are enforced by the sandbox\n"
        "# resolver, which this proxy also resolves through.\n"
        + "".join(f".{host}\n" for host in policy.deny)
    )
    policy_lines = (
        "acl xberg_denied dstdomain -n \"/etc/squid/xberg-egress-denylist.txt\"\n"
        "# IP-literal destinations would skip the resolver's deny lists.\n"
        "acl xberg_ip_literal dstdom_regex -n ^[0-9.]+$ :\n"
        "http_access deny xberg_denied\n"
        "http_access deny xberg_ip_literal\n"
        if denylist
        else
        "acl xberg_allowed dstdomain -n \"/etc/squid/xberg-egress-allowlist.txt\"\n"
        "# Name-only check before the address ACLs, so unlisted names are never\n"
        "# looked up.\n"
        "http_access deny !xberg_allowed\n"
    )
    proxy_policy = (
        _comment("#", GENERATED_NOTICE)
        + "#\n"
        f"# Mode: {policy.mode}. Included by xberg-egress-squid.conf after the HTTPS-only\n"
        "# rules and before the private-address rules.\n"
        + policy_lines
    )

    response_policy = (
        "    # Denylist mode: NXDOMAIN for the manual entries and the downloaded lists.\n"
        "    response-policy {\n"
        '        zone "xberg-deny-manual";\n'
        '        zone "xberg-deny-lists";\n'
        "    } qname-wait-recurse no;\n"
        if denylist
        else ""
    )
    dns_options = (
        _comment("//", GENERATED_NOTICE)
        + "options {\n"
        '    directory "/var/cache/bind";\n'
        "    recursion yes;\n"
        "    allow-query { localnets; };\n"
        "    forwarders { 127.0.0.11; };\n"
        "    forward only;\n"
        "    max-cache-size 32m;\n"
        "    // Docker's embedded forwarder does not expose the records required for validation.\n"
        "    dnssec-validation no;\n"
        "    listen-on { any; };\n"
        "    listen-on-v6 { any; };\n"
        + response_policy
        + "};\n"
    )

    zones = _dns_zones(destinations)
    if denylist:
        dns_zones = (
            _comment("//", GENERATED_NOTICE)
            + "//\n"
            "// Xberg sandbox resolver, denylist mode: every name is forwarded upstream\n"
            "// except the denied ones, which the response-policy zones below answer with\n"
            "// NXDOMAIN, so a denied name is never looked up.\n"
            'include "/etc/bind/named.conf.options";\n'
            "\n"
            'zone "xberg-deny-manual" {\n'
            "    type primary;\n"
            '    file "/etc/bind/xberg-deny-manual.rpz";\n'
            "};\n"
            "\n"
            "// The downloaded lists, declared by `maintenance.py xberg-denylist update`.\n"
            "// Without that file named refuses to start, so the resolver never runs\n"
            "// without the deny lists.\n"
            'include "/etc/bind/denylists/lists.conf";\n'
        )
    else:
        forward = "".join(
            f"\n// {comment}\n"
            f'zone "{name}" {{\n'
            "    type forward;\n"
            "    forward only;\n"
            "    forwarders { 127.0.0.11; };\n"
            "};\n"
            for name, comment in zones
        )
        dns_zones = (
            _comment("//", GENERATED_NOTICE)
            + "//\n"
            "// Xberg sandbox resolver, allowlist mode: deny by default.\n"
            "//\n"
            "// The authoritative empty root answers NXDOMAIN locally for every name, so a\n"
            "// lookup for an attacker-controlled hostname never leaves the sandbox. Each\n"
            "// allowlisted name is delegated in xberg-dns-deny-root.zone, without which\n"
            "// the root would still answer NXDOMAIN, and forwarded upstream here.\n"
            'include "/etc/bind/named.conf.options";\n'
            "\n"
            'zone "." {\n'
            "    type primary;\n"
            '    file "/etc/bind/xberg-deny-root.zone";\n'
            "};\n"
            + forward
        )

    width = max([len("localhost."), *(len(name) + 1 for name, _ in zones)]) + 2
    root_zone = (
        _comment(";", GENERATED_NOTICE)
        + ";\n"
        "; Empty authoritative root for the Xberg sandbox resolver in allowlist mode.\n"
        "; Only the delegated names below are resolved, through the forward zones in\n"
        "; xberg-dns-zones.conf.\n"
        "$TTL 300\n"
        f"{'@':<{width}}IN SOA  localhost. nobody.invalid. ( 1 3600 600 86400 300 )\n"
        f"{'@':<{width}}IN NS   localhost.\n"
        f"{'localhost.':<{width}}IN A    127.0.0.1\n"
        "\n"
        + "".join(f"{name + '.':<{width}}IN NS   localhost.\n" for name, _ in zones)
    )
    manual_rpz = (
        _comment(";", GENERATED_NOTICE)
        + ";\n"
        "; Response-policy zone for the manual [[deny]] entries (denylist mode): each\n"
        "; name and every name below it answer NXDOMAIN.\n"
        + RPZ_HEADER
        + rpz_records(policy.deny)
    )

    return {
        SSRF_CONFIG: ssrf,
        PROXY_ALLOWLIST: proxy_allow,
        PROXY_DENYLIST: proxy_deny,
        PROXY_POLICY: proxy_policy,
        DNS_OPTIONS: dns_options,
        DNS_ZONES: dns_zones,
        DNS_ROOT_ZONE: root_zone,
        DNS_DENY_MANUAL: manual_rpz,
    }


def drift_failures(root: Path) -> list[str]:
    """Doctor contract: the source is valid and every generated file matches it."""
    try:
        expected = render(load_policy(root))
    except DestinationError as error:
        return [f"Xberg destinations are invalid: {error}"]
    stale = [
        str(relative)
        for relative, content in expected.items()
        if not (root / relative).is_file()
        or (root / relative).read_text(encoding="utf-8") != content
    ]
    if stale:
        return [
            "Xberg egress files differ from security/xberg-destinations.toml "
            "(run `python3 scripts/maintenance.py xberg-allowlist render`): "
            + ", ".join(stale)
        ]
    return []


def write_rendered(root: Path) -> list[Path]:
    """Write the generated files; return the ones whose content changed."""
    changed: list[Path] = []
    for relative, content in render(load_policy(root)).items():
        path = root / relative
        if path.is_symlink():
            raise DestinationError(f"{relative} is a symlink; refusing to overwrite it")
        if path.is_file() and path.read_text(encoding="utf-8") == content:
            continue
        # Rewrite in place so a running container's single-file bind mount
        # keeps pointing at the same inode.
        with path.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        changed.append(relative)
    return changed


# -- downloaded deny lists ------------------------------------------------------


def parse_list(text: str, list_format: str) -> tuple[list[str], int]:
    """Valid names from a downloaded list, and how many entries were rejected.

    Every name is lowercased and validated like a source entry, so nothing a
    list publisher writes reaches BIND or Squid configuration unchecked.
    """
    names: list[str] = []
    seen: set[str] = set()
    rejected = 0
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";", "!", "$", "@")):
            continue
        if list_format == "rpz":
            match = _RPZ_LINE_RE.match(line)
            if match is None:
                if re.search(r"\bCNAME\b", line, re.IGNORECASE):
                    rejected += 1
                continue
            name = match.group(2)
        else:
            name = line.split()[0]
        name = name.lower().rstrip(".")
        if not _HOST_RE.fullmatch(name):
            rejected += 1
            continue
        if name not in seen:
            seen.add(name)
            names.append(name)
    return names, rejected


def _without_covered(names: list[str]) -> list[str]:
    """Drop names that a shorter entry already denies with its subdomains."""
    kept: set[str] = set()
    result: list[str] = []
    for name in sorted(set(names), key=lambda item: (item.count("."), item)):
        labels = name.split(".")
        if any(".".join(labels[index:]) in kept for index in range(1, len(labels) - 1)):
            continue
        kept.add(name)
        result.append(name)
    return sorted(result)


Fetcher = Callable[[str], bytes]


def download(url: str) -> bytes:
    """Fetch a list over verified HTTPS, refusing anything larger than the cap."""
    if not url.startswith("https://"):
        raise DestinationError(f"refusing to download {url}: only https:// is allowed")
    request = urllib.request.Request(url, headers={"User-Agent": "litellm-stack-xberg-denylist/1"})
    with urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT_SECONDS) as response:
        data = response.read(MAX_LIST_BYTES + 1)
    if len(data) > MAX_LIST_BYTES:
        raise DestinationError(f"{url} is larger than {MAX_LIST_BYTES} bytes")
    return data


def build_list_zone(policy: Policy, fetch: Fetcher = download) -> tuple[str, dict[str, Any]]:
    """Download every [[deny_list]] and return the RPZ zone text and a manifest."""
    if not policy.deny_lists:
        raise DestinationError("no [[deny_list]] is configured")
    all_names: list[str] = []
    lists: list[dict[str, Any]] = []
    problems: list[str] = []
    for item in policy.deny_lists:
        try:
            data = fetch(item.url)
        except DestinationError as error:
            problems.append(f"{item.name}: {error}")
            continue
        except OSError as error:
            problems.append(f"{item.name}: download failed ({type(error).__name__}: {error})")
            continue
        names, rejected = parse_list(data.decode("utf-8", errors="replace"), item.format)
        if len(names) < item.min_entries:
            problems.append(
                f"{item.name}: only {len(names)} valid entries, fewer than min_entries "
                f"({item.min_entries}); refusing a truncated or changed list"
            )
            continue
        all_names.extend(names)
        lists.append({
            "name": item.name,
            "category": item.category,
            "url": item.url,
            "licence": item.licence,
            "entries": len(names),
            "rejected": rejected,
            "sha256": hashlib.sha256(data).hexdigest(),
            "sample": names[0],
        })
    if problems:
        raise DestinationError("; ".join(problems))
    names = _without_covered(all_names)
    generated = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    header = (
        f"; Downloaded deny lists for the Xberg sandbox resolver, built {generated} by\n"
        "; `python3 scripts/maintenance.py xberg-denylist update`. Local state: never\n"
        "; edit or commit. Every name below and its subdomains answer NXDOMAIN.\n"
        + "".join(
            f"; {entry['name']} ({entry['category']}, {entry['licence']}): {entry['entries']} entries from {entry['url']}\n"
            for entry in lists
        )
    )
    manifest = {"generated": generated, "entries": len(names), "lists": lists}
    return header + RPZ_HEADER + rpz_records(names), manifest


def write_list_zone(root: Path, zone: str, manifest: Mapping[str, Any]) -> None:
    """Replace the downloaded zone and its manifest atomically."""
    directory = root / DENYLIST_DIR
    if directory.is_symlink():
        raise DestinationError(f"{DENYLIST_DIR} is a symlink; refusing to write into it")
    directory.mkdir(mode=0o755, exist_ok=True)
    # The zone first and its declaration last, so a partial update never
    # declares a zone file that is not there yet.
    for relative, content in (
        (DENYLIST_ZONE, zone),
        (DENYLIST_MANIFEST, json.dumps(manifest, indent=2) + "\n"),
        (DENYLIST_ZONE_CONF, LIST_ZONE_CONF),
    ):
        target = root / relative
        if target.is_symlink():
            raise DestinationError(f"{relative} is a symlink; refusing to overwrite it")
        fd, temporary = tempfile.mkstemp(dir=directory, prefix=".tmp-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(content)
            # The resolver runs as a non-root user and reads it through a
            # read-only bind mount.
            os.chmod(temporary, 0o644)
            os.replace(temporary, target)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise


def list_zone_status(root: Path) -> dict[str, Any] | None:
    """The manifest of the downloaded lists, or None when they are missing."""
    zone = root / DENYLIST_ZONE
    manifest = root / DENYLIST_MANIFEST
    declaration = root / DENYLIST_ZONE_CONF
    if any(not path.is_file() or path.is_symlink() for path in (zone, manifest, declaration)):
        return None
    try:
        return json.loads(manifest.read_text(encoding="utf-8"))
    except ValueError:
        return None
