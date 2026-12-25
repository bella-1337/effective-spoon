#!/usr/bin/env python3
"""Create Claude Code settings that point at this stack's Claude routers.

A standalone script: Python 3.11 or later and the standard library, no uv and
no packages. It never contacts the gateway or handles a key. Two files:

    # Machine: managed-settings.json with the gateway and routers, and no key.
    # Written where Claude Code reads it, which needs administrator rights;
    # --output writes it elsewhere.
    python3 tools/claude_code_managed_settings.py --output managed-settings.json

    # Folder: .claude/settings.local.json with the command that fetches that
    # folder's key, on Windows from KeePass.
    python3 tools/claude_code_managed_settings.py --folder PATH

The gateway hostname and the enabled routers come from this checkout's .env.
Give both --gateway-url and --routers to run it without one. See
docs/claude-code-managed-settings.md.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
# (gateway model, prefix of its .env settings, picker label, picker description),
# cheapest first. Names and prefixes match ROUTERS in
# litellm/modules/sovereign_models.py; a test keeps them in step.
ROUTERS = (
    ("claude-router", "CLAUDE_ROUTER", "Claude router", "Everyday coding, lowest cost"),
    ("claude-router-high-complexity", "CLAUDE_ROUTER_HIGH_COMPLEXITY",
     "Claude router, high complexity", "Larger changes, deeper thinking"),
    ("claude-router-max-complexity", "CLAUDE_ROUTER_MAX_COMPLEXITY",
     "Claude router, max complexity", "Hardest work, uses Opus"),
)
ROUTER_NAMES = tuple(router[0] for router in ROUTERS)
# The Claude Code alias each router stands in for, in the order of ROUTERS.
ALIASES = ("HAIKU", "SONNET", "OPUS")
HOST_VARIABLES = {"prod": "LITELLM_PROD_HOST", "dev": "LITELLM_DEV_HOST"}
# The first version that enforces every setting below, the newest being
# blockWritesOutsideWorkingDirectories; allowedProviders needs 2.1.285. An
# older one would ignore them, so requiredMinimumVersion refuses to start it.
MINIMUM_VERSION = "2.1.314"
TRANSCRIPT_DAYS = 14
# LiteLLM serves the plugins and skills its administrators register here.
GATEWAY_MARKETPLACE = ("litellm", "/claude-code/marketplace.json")
MARKETPLACE_NAME = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*")
# Files Claude's file tools may not read or change, anywhere on the machine.
# Templates such as .env.example stay readable.
SECRET_FILES = (
    "//**/.env", "//**/.env.local", "//**/.env.*.local", "//**/.env.development", "//**/.env.staging",
    "//**/.env.production", "//**/*.pem", "//**/*.key", "//**/*.pfx", "//**/*.p12", "//**/*.kdbx",
    "//**/id_rsa", "//**/id_ecdsa", "//**/id_ed25519",
    "~/.ssh/**", "~/.aws/**", "~/.azure/**", "~/.config/gcloud/**", "~/.kube/**", "~/.gnupg/**",
    "~/.docker/config.json", "~/.netrc", "~/.npmrc", "~/.pypirc", "~/.git-credentials",
)
# Actions that leave the machine or are hard to undo need a person's yes.
CONFIRMED_COMMANDS = (
    "git push *", "git reset --hard *", "git clean *", "npm publish *", "docker push *",
    "terraform apply *", "terraform destroy *", "kubectl delete *",
)
HOSTNAME = re.compile(r"(?=.{1,253}\Z)(?:(?!-)[A-Za-z0-9-]{1,63}(?<!-)\.)*(?!-)[A-Za-z0-9-]{1,63}(?<!-)")
# LiteLLM virtual keys and Anthropic keys both start with "sk-".
LITERAL_KEY = re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{8,}")

OPERATING_SYSTEMS = {"win32": "windows", "darwin": "macos", "linux": "linux"}
KEEPASS_TITLE_PREFIX = "litellm-claude-code-"
# The title goes into a shell command, so allow no quotes or shell characters.
KEEPASS_TITLE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9 ._-]{0,126}[A-Za-z0-9._-])?")
# Credentials Claude Code uses before an apiKeyHelper.
STATIC_CREDENTIALS = ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY")
# Where Claude Code reads managed settings on each system (Linux includes WSL).
DEFAULT_OUTPUTS = {
    "windows": r"C:\Program Files\ClaudeCode\managed-settings.json",
    "macos": "/Library/Application Support/ClaudeCode/managed-settings.json",
    "linux": "/etc/claude-code/managed-settings.json",
}


def checked_gateway_url(value: str) -> str:
    """Return the gateway's HTTPS origin, or raise ValueError."""
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise ValueError("the gateway URL is not a valid URL") from None
    # Do not print the value: a rejected URL can hold a credential.
    if parts.scheme != "https":
        raise ValueError("the gateway URL must start with https://")
    if parts.username is not None or parts.password is not None:
        raise ValueError("the gateway URL must not contain a user name or password")
    if parts.path not in ("", "/") or "?" in value or "#" in value:
        raise ValueError("the gateway URL must be the host only, such as https://llm.example.test")
    host = parts.hostname or ""
    if not HOSTNAME.fullmatch(host):
        raise ValueError("the gateway URL does not contain a valid hostname")
    return f"https://{host}" + (f":{port}" if port is not None else "")


def checked_helper(value: str) -> str:
    """Return the apiKeyHelper command, or raise ValueError."""
    command = value.strip()
    if not command or not command.isprintable():
        raise ValueError("--api-key-helper must be one non-empty line")
    if LITERAL_KEY.search(command):
        raise ValueError(
            "--api-key-helper contains what looks like a key; every user of the machine can read "
            "managed settings, so give a command that fetches the user's own key"
        )
    return command


def keepass_helper(title: str) -> str:
    """Return the Windows command that prints one KeePass entry's password.

    KeePass 2.x is read through its KPScript plugin. The database is opened
    with the Windows user account, so nothing prompts and no password is on the
    command line. KPScript prints a status line after the value, and Claude
    Code accepts only the key, so print the "sk-" line alone. Claude Code runs
    this through cmd: use no double quotes inside -Command.
    """
    if not KEEPASS_TITLE.fullmatch(title):
        raise ValueError(
            f"{title!r} cannot be a KeePass entry title here; use --keepass-entry with letters, digits, "
            "spaces, dots, hyphens, and underscores"
        )
    return (
        'powershell -NoProfile -NonInteractive -Command "'
        "$k = & (Join-Path $env:ProgramFiles 'KeePass Password Safe 2\\KPScript.exe') "
        "'-c:GetEntryString' (Join-Path $env:USERPROFILE 'litellm-claude-code.kdbx') "
        f"'-useraccount' '-Field:Password' '-ref-Title:{title}' "
        "| Where-Object { $_ -like 'sk-*' } | Select-Object -First 1; "
        'if (-not $k) { exit 1 }; $k"'
    )


def checked_marketplace(value: str | None, gateway_url: str) -> tuple[str, dict[str, str]] | None:
    """Return the marketplace's name and source; None is the gateway's, "none" is no marketplace."""
    if value == "none":
        return None
    if value is None:
        name, path = GATEWAY_MARKETPLACE
        return name, {"source": "url", "url": f"{checked_gateway_url(gateway_url)}{path}"}
    name, separator, url = value.partition("=")
    if not separator or not MARKETPLACE_NAME.fullmatch(name):
        raise ValueError("--marketplace must be NAME=URL, with the name in the marketplace's own file, or none")
    # Do not print the URL: a rejected one can hold a credential.
    if not url.isprintable() or " " in url or "?" in url or "#" in url:
        raise ValueError("the marketplace URL must not contain a query, a fragment, or spaces")
    parts = urlsplit(url)
    checked_gateway_url(f"{parts.scheme}://{parts.netloc}")
    if parts.path.endswith(".json"):
        return name, {"source": "url", "url": url}
    if parts.path.endswith(".git"):
        return name, {"source": "git", "url": url}
    raise ValueError("the marketplace URL must end in .json (a marketplace file) or .git (a repository)")


def hardening(target_os: str, *, strict: bool) -> dict[str, Any]:
    """Return the security settings; the guide gives the reason for each."""
    shells = ("Bash", "PowerShell")
    settings: dict[str, Any] = {
        "permissions": {
            "deny": [
                *(f"Read({path})" for path in SECRET_FILES),
                # KPScript opens the Claude Code key database without a prompt.
                *(f"{shell}(*KPScript*)" for shell in shells),
            ],
            "ask": [f"{shell}({command})" for shell in shells for command in CONFIRMED_COMMANDS],
            "disableBypassPermissionsMode": "disable",
            "blockWritesOutsideWorkingDirectories": True,
        },
        "enableAllProjectMcpServers": False,
        "disableSideloadFlags": True,
        "disableCommandPluginSources": True,
        # Keep code and prompts on the gateway path, away from claude.ai.
        "disableRemoteControl": True,
        "disableClaudeAiConnectors": True,
        "enableArtifact": False,
        "syncClaudeAiSkills": False,
        "syncClaudeAiPlugins": False,
        "cleanupPeriodDays": TRANSCRIPT_DAYS,
    }
    # Claude Code has no sandbox on native Windows, and would not start there
    # with failIfUnavailable.
    if target_os != "windows":
        settings["sandbox"] = {"enabled": True}
    if strict:
        settings |= {
            "disableAutoMode": "disable",
            "allowManagedPermissionRulesOnly": True,
            "allowManagedHooksOnly": True,
            "allowManagedMcpServersOnly": True,
            "allowedMcpServers": [],  # empty: every server a user adds is blocked
            "strictKnownMarketplaces": [],  # managed_settings() adds the registered one
            "disableSkillShellExecution": True,
        }
        if target_os != "windows":
            settings["sandbox"] |= {"failIfUnavailable": True, "allowUnsandboxedCommands": False}
    return settings


def managed_settings(
    gateway_url: str, routers: Sequence[str], api_key_helper: str | None = None, *, target_os: str,
    strict: bool = False, marketplace: str | None = None,
) -> dict[str, Any]:
    """Build the settings for the enabled routers."""
    unknown = sorted(set(routers) - set(ROUTER_NAMES))
    if unknown:
        raise ValueError(f"unknown router: {', '.join(unknown)}; choose from {', '.join(ROUTER_NAMES)}")
    enabled = [router for router in ROUTERS if router[0] in routers]
    if not enabled:
        raise ValueError("no Claude router is enabled; set CLAUDE_ROUTER_DEFAULT_MODEL in .env")

    env = {"ANTHROPIC_BASE_URL": checked_gateway_url(gateway_url)}
    for index, alias in enumerate(ALIASES):
        # Claude Code uses the aliases itself (Haiku for background tasks), so
        # each one needs a model the gateway serves. An alias whose own router
        # is off gets the next cheaper enabled router, or else the cheapest.
        own = [router for router in ROUTERS[: index + 1] if router in enabled]
        name, _, label, description = own[-1] if own else enabled[0]
        prefix = f"ANTHROPIC_DEFAULT_{alias}_MODEL"
        env[prefix] = name
        env[f"{prefix}_NAME"] = label
        env[f"{prefix}_DESCRIPTION"] = description
    env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1"

    settings: dict[str, Any] = {
        "requiredMinimumVersion": MINIMUM_VERSION,
        # customEndpoint admits only the ANTHROPIC_BASE_URL set in env below.
        "allowedProviders": ["customEndpoint"],
        "model": enabled[0][0],
        "availableModels": [router[0] for router in enabled],
        # By prefix, claude-router would also permit the two longer names.
        "availableModelsMatch": "exact",
        "enforceAvailableModels": True,
        "env": env,
        **hardening(target_os, strict=strict),
    }
    registered = checked_marketplace(marketplace, gateway_url)
    if registered is not None:
        name, source = registered
        settings["extraKnownMarketplaces"] = {name: {"source": source}}
        settings["pluginSuggestionMarketplaces"] = [name]
        if strict:
            settings["strictKnownMarketplaces"] = [source]
    if api_key_helper is not None:
        settings["apiKeyHelper"] = checked_helper(api_key_helper)
    return settings


def folder_settings(path: Path, api_key_helper: str, *, force: bool) -> dict[str, Any]:
    """Return the folder's settings.local.json with its key helper set, the rest kept."""
    settings: Any = {}
    if path.exists():
        try:
            settings = json.loads(path.read_text(encoding="utf-8-sig"))
        except ValueError:
            raise ValueError(f"{path} is not valid JSON; correct it first") from None
        if not isinstance(settings, dict):
            raise ValueError(f"{path} does not hold a JSON object; correct it first")
    env = settings.get("env")
    static = [name for name in STATIC_CREDENTIALS if isinstance(env, dict) and env.get(name)]
    if static:
        raise ValueError(
            f"{path} sets {' and '.join(static)}, which Claude Code uses before the key helper; remove it first"
        )
    helper = checked_helper(api_key_helper)
    if settings.get("apiKeyHelper") not in (None, helper) and not force:
        raise ValueError(f"{path} already has another apiKeyHelper; use --force to replace it")
    return {**settings, "apiKeyHelper": helper}


def stack_value(name: str) -> str:
    """Read one setting from the environment or .env, expanded as Compose does."""
    scripts = str(ROOT / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    # An administrator run must not leave root-owned caches in the checkout.
    sys.dont_write_bytecode = True
    from maintenance_common import ScriptError, env_or_dotenv

    try:
        return env_or_dotenv(name, "").strip()
    except ScriptError as error:
        raise ValueError(str(error)) from None


def default_output(target_os: str | None) -> Path:
    """Return this system's managed settings path, creating its folder."""
    if target_os not in DEFAULT_OUTPUTS or target_os != OPERATING_SYSTEMS.get(sys.platform):
        raise ValueError("--output is required when the file is for another system; use - for standard output")
    path = Path(DEFAULT_OUTPUTS[target_os])
    if not path.parent.exists():
        path.parent.mkdir()
        os.chmod(path.parent, 0o755)  # every user must be able to read the settings
    return path


def write_settings(path: Path, content: str, *, force: bool, mode: int = 0o644) -> None:
    """Write the file in one step, so a reader never sees half of it."""
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"{path} is not a regular file")
    if path.exists() and not force:
        raise ValueError(f"{path} already exists; use --force to replace it, or see the guide to add to it")
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            output.write(content)
        # Managed settings hold no secret, and every user must read them.
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def write_folder_settings(args: argparse.Namespace) -> None:
    folder = args.folder.resolve()
    if not folder.is_dir():
        raise ValueError(f"{args.folder} is not a folder")
    helper, title = args.api_key_helper, None
    if helper is None:
        if args.target_os != "windows":
            raise ValueError("--api-key-helper is required with --folder, except on Windows, which uses KeePass")
        title = args.keepass_entry or f"{KEEPASS_TITLE_PREFIX}{folder.name}"
        helper = keepass_helper(title)
    path = folder / ".claude" / "settings.local.json"
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError(f"{path} is a symbolic link")
    content = json.dumps(folder_settings(path, helper, force=args.force), indent=2, ensure_ascii=False) + "\n"
    path.parent.mkdir(exist_ok=True)
    # The other settings in the file are kept, so replacing it is safe.
    write_settings(path, content, force=True, mode=0o600)
    print(f"Wrote {path}", file=sys.stderr)
    if title is not None:
        print(f"Store this folder's key in the KeePass entry titled: {title}", file=sys.stderr)


def write_managed_settings(args: argparse.Namespace) -> None:
    if args.gateway_url is not None:
        gateway_url = args.gateway_url
    else:
        variable = HOST_VARIABLES[args.profile]
        host = stack_value(variable)
        if not HOSTNAME.fullmatch(host):
            raise ValueError(f"{variable} is not set to a hostname in .env; set it or use --gateway-url")
        gateway_url = f"https://{host}"
    if args.routers is not None:
        routers = [name.strip() for name in args.routers.split(",") if name.strip()]
    else:
        routers = [name for name, prefix, _, _ in ROUTERS if stack_value(f"{prefix}_DEFAULT_MODEL")]
    if args.target_os is None:
        raise ValueError("--target-os is required on this system")
    settings = managed_settings(
        gateway_url, routers, args.api_key_helper, target_os=args.target_os, strict=args.strict,
        marketplace=args.marketplace,
    )
    content = json.dumps(settings, indent=2) + "\n"
    if args.output == "-":
        sys.stdout.write(content)
        return
    output = default_output(args.target_os) if args.output is None else Path(args.output)
    write_settings(output, content, force=args.force)
    print(f"Wrote {output}", file=sys.stderr)


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Create a Claude Code managed-settings.json that points at this stack's Claude routers, "
                    "or, with --folder, set up one project folder's own key.",
        epilog="Guide: docs/claude-code-managed-settings.md",
    )
    parser.add_argument(
        "--folder", type=Path, metavar="PATH",
        help="write PATH/.claude/settings.local.json with the command that fetches this folder's key, "
             "instead of managed settings",
    )
    parser.add_argument(
        "--keepass-entry", metavar="TITLE",
        help=f"with --folder: KeePass entry that holds the key (default: {KEEPASS_TITLE_PREFIX}<folder name>)",
    )
    parser.add_argument(
        "--api-key-helper", metavar="COMMAND",
        help="command that prints the LiteLLM virtual key. With --folder, replaces the KeePass default of "
             "Windows and is required elsewhere. Without it, managed settings hold no key command",
    )
    parser.add_argument(
        "--target-os", choices=tuple(OPERATING_SYSTEMS.values()), default=OPERATING_SYSTEMS.get(sys.platform),
        help="system the file is for (default: this one)",
    )
    parser.add_argument(
        "--profile", choices=tuple(HOST_VARIABLES), default="prod",
        help="gateway whose hostname to read from .env (default: prod)",
    )
    parser.add_argument("--gateway-url", metavar="URL", help="gateway URL to use instead of the .env hostname")
    parser.add_argument(
        "--routers", metavar="NAME[,NAME...]",
        help="routers to offer (default: the ones .env enables)",
    )
    parser.add_argument(
        "--marketplace", metavar="NAME=URL",
        help="plugin and skill marketplace to register, or none (default: the gateway's own, "
             f"{GATEWAY_MARKETPLACE[0]}=<gateway>{GATEWAY_MARKETPLACE[1]})",
    )
    parser.add_argument(
        "--strict", action="store_true",
        help="also allow only the hooks, permission rules, MCP servers, and plugin marketplaces an "
             "administrator adds to managed settings, and require the sandbox where there is one",
    )
    parser.add_argument(
        "--output", metavar="FILE",
        help="file to write, or - for standard output (default: this system's managed settings path)",
    )
    parser.add_argument("--force", action="store_true", help="replace existing managed settings, or a folder's other key helper")
    args = parser.parse_args(argv)
    if args.folder is not None:
        for option in ("gateway_url", "routers", "marketplace", "output"):
            if getattr(args, option) is not None:
                parser.error(f"--{option.replace('_', '-')} is for managed settings, not --folder")
        if args.strict:
            parser.error("--strict is for managed settings, not --folder")
        if args.keepass_entry is not None and args.api_key_helper is not None:
            parser.error("give --keepass-entry or --api-key-helper, not both")
    elif args.keepass_entry is not None:
        parser.error("--keepass-entry needs --folder")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.folder is not None:
            write_folder_settings(args)
        else:
            write_managed_settings(args)
    except PermissionError as error:
        print(
            f"ERROR: no permission to write {error.filename}; run as an administrator (sudo on macOS and "
            "Linux), or use --output",
            file=sys.stderr,
        )
        return 1
    except (OSError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
