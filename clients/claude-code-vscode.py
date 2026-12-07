#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["keyring==25.6.0", "truststore==0.10.5"]
# ///
"""Connect Claude Code in VS Code to this stack's LiteLLM gateway, one folder at a time.

Run it on the developer's own computer (Windows, macOS, or Linux) with uv:

    uv run clients/claude-code-vscode.py setup C:\\code\\my-project --gateway https://litellm.ai.corp.example

Each project folder gets its own LiteLLM virtual key and its own Claude Code
settings in <folder>/.claude/settings.local.json, so spend, budgets, and logs
are kept apart per project. Claude Code's model sizes map to the stack's
routers:

    default and Haiku (background tasks) -> claude-router
    Sonnet                               -> claude-router-high-complexity
    Opus                                 -> claude-router-max-complexity

The key is kept in the operating system's credential store (Windows Credential
Manager, macOS Keychain, or the Linux Secret Service) and handed to Claude Code
by its apiKeyHelper setting, which runs the `key` command of this script. It is
never written to the project folder unless you choose --key-store file.

See docs/claude-code-vscode.md for the full guide.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

TOOL = "claude-code-vscode"
KEYRING_SERVICE = "litellm-claude-code"
SETTINGS_RELATIVE = Path(".claude") / "settings.local.json"
VSCODE_SETTINGS_RELATIVE = Path(".vscode") / "settings.json"
GIT_IGNORE_ENTRY = "/.claude/settings.local.json"

ROUTER = "claude-router"
ROUTER_HIGH = "claude-router-high-complexity"
ROUTER_MAX = "claude-router-max-complexity"
ROUTERS = (ROUTER, ROUTER_HIGH, ROUTER_MAX)
# Claude Code model size -> routers to use, best match first. When the gateway
# lacks the first router, the size falls back to the next one it serves.
ALIAS_PREFERENCES: dict[str, tuple[str, ...]] = {
    "default": (ROUTER, ROUTER_HIGH, ROUTER_MAX),
    "haiku": (ROUTER, ROUTER_HIGH, ROUTER_MAX),
    "sonnet": (ROUTER_HIGH, ROUTER, ROUTER_MAX),
    "opus": (ROUTER_MAX, ROUTER_HIGH, ROUTER),
}
ALIAS_ENV = {
    "haiku": "ANTHROPIC_DEFAULT_HAIKU_MODEL",
    "sonnet": "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "opus": "ANTHROPIC_DEFAULT_OPUS_MODEL",
}
# Every settings entry this tool writes. `remove` deletes exactly these, so
# anything else a person keeps in settings.local.json survives.
OWNED_ENV = (
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_AUTH_TOKEN",
    *ALIAS_ENV.values(),
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC",
    "CLAUDE_CODE_API_KEY_HELPER_TTL_MS",
    "NODE_EXTRA_CA_CERTS",
)
OWNED_TOP_LEVEL = ("model", "apiKeyHelper")
# Claude Code ignores apiKeyHelper when either of these is set.
OVERRIDING_ENV = ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY")
HELPER_TTL_MS = "3600000"
ACCOUNT_RE = re.compile(r"claude-code-[a-z0-9-]{1,40}-[0-9a-f]{12}")
DURATION_RE = re.compile(r"[1-9][0-9]{0,3}[smhd]")
# Characters a shell would expand inside double quotes (bash: $ ` \ ", cmd: % !).
UNSAFE_PATH_CHARS = set('"$`\\%!\n\r')
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
REQUEST_TIMEOUT = 30
TEST_TIMEOUT = 120


class SetupError(Exception):
    """A problem the person running the tool can fix; printed without a traceback."""


# --- Folder identity -------------------------------------------------------


def account_for(folder: Path) -> str:
    """Return the folder's stable credential-store account and key alias.

    The readable part is the folder name; the hash of the full path keeps two
    folders with the same name apart without sending the path (which holds the
    Windows user name) to the gateway.
    """
    name = re.sub(r"[^a-z0-9]+", "-", folder.name.lower()).strip("-")[:40] or "folder"
    digest = hashlib.sha256(str(folder).encode("utf-8")).hexdigest()[:12]
    return f"claude-code-{name}-{digest}"


def project_folder(raw: str) -> Path:
    folder = Path(raw).expanduser().resolve()
    if not folder.is_dir():
        raise SetupError(f"{folder} is not a folder")
    return folder


# --- Gateway URL and HTTP --------------------------------------------------


def gateway_url(raw: str, *, allow_http: bool) -> str:
    """Validate the gateway's base URL: HTTPS, no credentials, query, or fragment."""
    parts = urlsplit(raw.strip())
    if not parts.hostname:
        raise SetupError(f"--gateway needs a full URL such as https://litellm.example.com, not {raw!r}")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise SetupError("--gateway must not contain a user name, password, query, or fragment")
    if parts.scheme == "http":
        if not (allow_http and parts.hostname in LOCAL_HOSTS):
            raise SetupError("--gateway must use https:// (plain http is allowed only for localhost with --allow-http)")
    elif parts.scheme != "https":
        raise SetupError("--gateway must use https://")
    return f"{parts.scheme}://{parts.netloc}{parts.path.rstrip('/')}"


def ssl_context(ca_file: Path | None) -> ssl.SSLContext:
    """Verify TLS against the given CA file, or the operating system's trust store."""
    if ca_file:
        return ssl.create_default_context(cafile=str(ca_file))
    try:
        import truststore  # noqa: PLC0415 - optional outside uv

        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except ImportError:
        return ssl.create_default_context()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect: it would resend the Authorization header elsewhere."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        raise SetupError(f"the gateway redirected {req.full_url} to {newurl}; use the final URL as --gateway")


@dataclass
class Gateway:
    base: str
    context: ssl.SSLContext

    def request(
        self, method: str, path: str, key: str, body: dict[str, Any] | None = None, *, timeout: int = REQUEST_TIMEOUT
    ) -> Any:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(f"{self.base}{path}", data=data, method=method)
        request.add_header("Authorization", f"Bearer {key}")
        request.add_header("Accept", "application/json")
        if data is not None:
            request.add_header("Content-Type", "application/json")
        if path.startswith("/v1/messages"):
            request.add_header("anthropic-version", "2023-06-01")
        opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=self.context), _NoRedirect)
        try:
            with opener.open(request, timeout=timeout) as response:
                return json.loads(response.read() or b"null")
        except urllib.error.HTTPError as error:
            raise SetupError(f"{method} {path} failed: HTTP {error.code}: {error_message(error)}") from None
        except urllib.error.URLError as error:
            reason = error.reason
            if isinstance(reason, ssl.SSLCertVerificationError):
                raise SetupError(
                    f"the gateway's TLS certificate is not trusted ({reason.verify_message}). "
                    "Pass its CA certificate with --ca-file, for example the stack's mkcert rootCA.pem"
                ) from None
            raise SetupError(f"cannot reach {self.base}: {reason}") from None
        except TimeoutError:
            raise SetupError(f"{method} {path} timed out after {timeout} s") from None


def error_message(error: urllib.error.HTTPError) -> str:
    """Return LiteLLM's error text, short, without echoing the whole body."""
    try:
        payload = json.loads(error.read() or b"{}")
    except (ValueError, OSError):
        return error.reason or "no details"
    detail = payload.get("error") if isinstance(payload, dict) else None
    if isinstance(detail, dict):
        detail = detail.get("message")
    if not detail and isinstance(payload, dict):
        detail = payload.get("detail")
    return str(detail or error.reason or "no details")[:300]


def served_models(gateway: Gateway, key: str) -> set[str]:
    payload = gateway.request("GET", "/v1/models", key)
    return {item["id"] for item in (payload or {}).get("data", []) if isinstance(item, dict) and "id" in item}


def model_map(available: set[str]) -> dict[str, str]:
    """Map each Claude Code model size to the best router the key can use."""
    routers = [name for name in ROUTERS if name in available]
    if not routers:
        raise SetupError(
            "this key can use none of claude-router, claude-router-high-complexity, or "
            "claude-router-max-complexity. Ask the stack administrator to set CLAUDE_ROUTER_DEFAULT_MODEL "
            "(and the other routers' DEFAULT_MODEL) on the gateway and to allow the routers for your key"
        )
    return {alias: next(name for name in order if name in routers) for alias, order in ALIAS_PREFERENCES.items()}


# --- Keys ------------------------------------------------------------------


def read_secret(env_name: str, prompt: str) -> str:
    """Read a key from an environment variable or a hidden prompt, never from the command line."""
    value = os.environ.get(env_name, "").strip()
    if not value:
        if not sys.stdin.isatty():
            raise SetupError(f"set {env_name} or run this in a terminal so it can ask for the key")
        value = getpass.getpass(f"{prompt}: ").strip()
    if not value or any(ch.isspace() for ch in value):
        raise SetupError(f"the key from {env_name} or the prompt is empty or contains spaces")
    return value


def create_key(gateway: Gateway, account_key: str, account: str, folder: Path, args: argparse.Namespace) -> str:
    """Create a virtual key for this folder that can use only the Claude routers."""
    routers = sorted(served_models(gateway, account_key) & set(ROUTERS))
    if not routers:
        model_map(set())  # raises the explanation
    body: dict[str, Any] = {
        "key_alias": account,
        "models": routers,
        "max_budget": args.max_budget,
        "budget_duration": args.budget_duration,
        "metadata": {"created_by": TOOL, "folder": folder.name},
    }
    if args.team_id:
        body["team_id"] = args.team_id
    if args.user_id:
        body["user_id"] = args.user_id
    try:
        created = gateway.request("POST", "/key/generate", account_key, body)
    except SetupError as error:
        if "alias" in str(error).lower():
            raise SetupError(
                f"a key named {account} already exists for this folder. Run `remove --revoke` for the folder "
                "first, or run setup without --create-key and enter that key"
            ) from None
        raise
    key = (created or {}).get("key")
    if not isinstance(key, str) or not key:
        raise SetupError("the gateway created no key; check that your account key may create keys")
    print(f"Created virtual key {account} for {', '.join(routers)}, budget {args.max_budget} USD per {args.budget_duration}.")
    return key


def key_store_backend() -> Any | None:
    """Return the keyring module when a real credential store is available."""
    try:
        import keyring  # noqa: PLC0415 - only needed for the credential store
        from keyring.backends import fail  # noqa: PLC0415
    except ImportError:
        return None
    return None if isinstance(keyring.get_keyring(), fail.Keyring) else keyring


def store_name() -> str:
    return {"win32": "Windows Credential Manager", "darwin": "macOS Keychain"}.get(sys.platform, "the Secret Service")


# --- Helper command --------------------------------------------------------


def helper_home() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / KEYRING_SERVICE


def safe_for_shell(path: Path) -> str:
    text = path.as_posix()
    if UNSAFE_PATH_CHARS & set(text):
        raise SetupError(f"{text} contains a character a shell would expand; use --key-store file instead")
    return text


def install_helper() -> str:
    """Copy this script to a fixed per-user folder and return the apiKeyHelper command.

    The copy keeps the helper working when the repository clone moves or
    changes branch. Claude Code runs the command through a shell (Git Bash or
    cmd on Windows), so both paths are quoted and checked for characters a
    shell would expand.
    """
    uv = os.environ.get("UV") or shutil.which("uv")
    if not uv:
        raise SetupError("uv is not on PATH; install uv, or use --key-store file")
    home = helper_home()
    home.mkdir(parents=True, exist_ok=True)
    target = home / Path(__file__).name
    shutil.copyfile(Path(__file__).resolve(), target)
    lock = Path(__file__).resolve().with_name(Path(__file__).name + ".lock")
    if lock.is_file():
        shutil.copyfile(lock, target.with_name(target.name + ".lock"))
    return f'"{safe_for_shell(Path(uv))}" run --quiet --script "{safe_for_shell(target)}" key'


# --- Settings files --------------------------------------------------------


def read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8") or "{}")
    except ValueError as error:
        raise SetupError(f"{path} is not plain JSON ({error}); fix or remove it and run again") from None
    if not isinstance(data, dict):
        raise SetupError(f"{path} must hold a JSON object")
    return data


def write_json(path: Path, data: dict[str, Any], *, private: bool) -> None:
    """Write atomically; a private file is readable by its owner only (on POSIX)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        if private and os.name == "posix":
            os.fchmod(handle, 0o600)
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(data, stream, indent=2)
            stream.write("\n")
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def claude_settings(
    existing: dict[str, Any],
    *,
    base_url: str,
    models: dict[str, str],
    helper: str | None,
    key: str | None,
    ca_file: Path | None,
) -> dict[str, Any]:
    """Merge this tool's entries into a project's settings.local.json content."""
    settings = {name: value for name, value in existing.items() if name not in OWNED_TOP_LEVEL}
    env = {name: value for name, value in (existing.get("env") or {}).items() if name not in OWNED_ENV}
    env["ANTHROPIC_BASE_URL"] = base_url
    for alias, name in ALIAS_ENV.items():
        env[name] = models[alias]
    # Keeps Claude Code from calling Anthropic for telemetry, error reports,
    # and feature flags, so only the gateway sees this project's traffic.
    env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1"
    if ca_file:
        env["NODE_EXTRA_CA_CERTS"] = str(ca_file)
    if helper:
        settings["apiKeyHelper"] = helper
        env["CLAUDE_CODE_API_KEY_HELPER_TTL_MS"] = HELPER_TTL_MS
    else:
        env["ANTHROPIC_AUTH_TOKEN"] = key
    settings["env"] = env
    settings["model"] = models["default"]
    return settings


def without_owned(existing: dict[str, Any]) -> dict[str, Any]:
    settings = {name: value for name, value in existing.items() if name not in OWNED_TOP_LEVEL}
    env = {name: value for name, value in (existing.get("env") or {}).items() if name not in OWNED_ENV}
    if env:
        settings["env"] = env
    else:
        settings.pop("env", None)
    return settings


def update_vscode_settings(folder: Path) -> None:
    """Stop the extension asking for an Anthropic sign-in in this folder."""
    path = folder / VSCODE_SETTINGS_RELATIVE
    try:
        settings = read_json(path)
    except SetupError:
        print(f"Skipped {path}: it has comments or is not plain JSON. Add \"claudeCode.disableLoginPrompt\": true yourself.")
        return
    if settings.get("claudeCode.disableLoginPrompt") is True:
        return
    settings["claudeCode.disableLoginPrompt"] = True
    write_json(path, settings, private=False)
    print(f"Set claudeCode.disableLoginPrompt in {path}.")


def ignore_in_git(folder: Path) -> None:
    """Keep settings.local.json out of Git through the clone's own info/exclude."""
    git = shutil.which("git")
    if not git:
        return
    probe = subprocess.run(
        [git, "-C", str(folder), "check-ignore", "-q", str(SETTINGS_RELATIVE)], capture_output=True, check=False
    )
    if probe.returncode == 0:
        return
    if probe.returncode != 1:  # 128: not a Git working tree
        return
    found = subprocess.run(
        [git, "-C", str(folder), "rev-parse", "--path-format=absolute", "--git-path", "info/exclude"],
        capture_output=True, text=True, check=False,
    )
    if found.returncode != 0 or not found.stdout.strip():
        return
    exclude = Path(found.stdout.strip())
    prefix = subprocess.run(
        [git, "-C", str(folder), "rev-parse", "--show-prefix"], capture_output=True, text=True, check=False
    ).stdout.strip()
    entry = f"/{prefix}{SETTINGS_RELATIVE.as_posix()}" if prefix else GIT_IGNORE_ENTRY
    exclude.parent.mkdir(parents=True, exist_ok=True)
    current = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
    if entry not in current.splitlines():
        separator = "" if not current or current.endswith("\n") else "\n"
        exclude.write_text(f"{current}{separator}{entry}\n", encoding="utf-8")
        print(f"Git will ignore {SETTINGS_RELATIVE.as_posix()} (added to {exclude}).")


# --- Commands --------------------------------------------------------------


def test_request(gateway: Gateway, key: str, model: str) -> None:
    reply = gateway.request(
        "POST",
        "/v1/messages",
        key,
        {"model": model, "max_tokens": 16, "messages": [{"role": "user", "content": "Reply with the word ready."}]},
        timeout=TEST_TIMEOUT,
    )
    served_by = (reply or {}).get("model", "unknown model")
    print(f"Test request through {model} answered (served by {served_by}).")


def setup(args: argparse.Namespace) -> None:
    folder = project_folder(args.folder)
    account = account_for(folder)
    ca_file = Path(args.ca_file).expanduser().resolve() if args.ca_file else None
    if ca_file and not ca_file.is_file():
        raise SetupError(f"--ca-file {ca_file} does not exist")
    gateway = Gateway(gateway_url(args.gateway, allow_http=args.allow_http), ssl_context(ca_file))

    backend = None
    if args.key_store in ("auto", "credential-store"):
        backend = key_store_backend()
        if backend is None and args.key_store == "credential-store":
            raise SetupError("no credential store is available here; use --key-store file")
    if backend is None:
        print("No credential store in use: the key goes into settings.local.json, which only you should read.")

    if args.create_key:
        account_key = read_secret("LITELLM_ACCOUNT_KEY", "Your LiteLLM key that may create keys (input hidden)")
        key = create_key(gateway, account_key, account, folder, args)
    else:
        key = read_secret("LITELLM_VIRTUAL_KEY", f"Virtual key for {folder.name} (input hidden)")

    models = model_map(served_models(gateway, key))
    if not args.no_test:
        test_request(gateway, key, models["default"])

    helper = None
    if backend is not None:
        backend.set_password(KEYRING_SERVICE, account, key)
        helper = f"{install_helper()} {account}"
        print(f"Stored the key in {store_name()} as {KEYRING_SERVICE} / {account}.")

    path = folder / SETTINGS_RELATIVE
    settings = claude_settings(read_json(path), base_url=gateway.base, models=models, helper=helper, key=key, ca_file=ca_file)
    write_json(path, settings, private=True)
    ignore_in_git(folder)
    if not args.no_vscode_settings:
        update_vscode_settings(folder)

    print(f"\nWrote {path}.")
    print(f"  Default model and Haiku -> {models['default']}")
    print(f"  Sonnet                  -> {models['sonnet']}")
    print(f"  Opus                    -> {models['opus']}")
    overriding = [name for name in OVERRIDING_ENV if os.environ.get(name)]
    if overriding and helper:
        print(f"\nWARNING: {', '.join(overriding)} is set in your environment and overrides this folder's key. Remove it.")
    print("\nOpen the folder in VS Code (File > Open Folder), start Claude Code, and run /status to check.")


def print_key(args: argparse.Namespace) -> None:
    """apiKeyHelper: print only the key on stdout."""
    if not ACCOUNT_RE.fullmatch(args.account):
        raise SetupError("not an account this tool created")
    backend = key_store_backend()
    key = backend.get_password(KEYRING_SERVICE, args.account) if backend else None
    if not key:
        raise SetupError(f"no key stored for {args.account}; run setup again for this folder")
    sys.stdout.write(key)


def folder_key(folder: Path, settings: dict[str, Any]) -> str | None:
    env = settings.get("env") or {}
    if env.get("ANTHROPIC_AUTH_TOKEN"):
        return env["ANTHROPIC_AUTH_TOKEN"]
    backend = key_store_backend()
    return backend.get_password(KEYRING_SERVICE, account_for(folder)) if backend else None


def status(args: argparse.Namespace) -> None:
    folder = project_folder(args.folder)
    settings = read_json(folder / SETTINGS_RELATIVE)
    env = settings.get("env") or {}
    if not env.get("ANTHROPIC_BASE_URL"):
        raise SetupError(f"{folder} is not set up; run setup first")
    print(f"Folder:   {folder}")
    print(f"Gateway:  {env['ANTHROPIC_BASE_URL']}")
    print(f"Default:  {settings.get('model')}")
    for alias, name in ALIAS_ENV.items():
        print(f"{alias.capitalize() + ':':9} {env.get(name)}")
    stored_in = "settings.local.json" if env.get("ANTHROPIC_AUTH_TOKEN") else store_name()
    print(f"Key:      {account_for(folder)} in {stored_in}")
    key = folder_key(folder, settings)
    if not key:
        raise SetupError("the folder's key is missing from the credential store; run setup again")
    ca = env.get("NODE_EXTRA_CA_CERTS")
    gateway = Gateway(env["ANTHROPIC_BASE_URL"], ssl_context(Path(ca) if ca else None))
    routers = sorted(served_models(gateway, key) & set(ROUTERS))
    print(f"Routers:  {', '.join(routers) or 'none'}")
    info = (gateway.request("GET", "/key/info", key) or {}).get("info") or {}
    spend, budget = info.get("spend"), info.get("max_budget")
    if spend is not None:
        limit = f" of {budget} USD per {info.get('budget_duration') or 'key lifetime'}" if budget is not None else ""
        print(f"Spend:    {float(spend):.2f} USD{limit}")


def remove(args: argparse.Namespace) -> None:
    folder = project_folder(args.folder)
    account = account_for(folder)
    path = folder / SETTINGS_RELATIVE
    settings = read_json(path)
    key = folder_key(folder, settings)
    if args.revoke:
        if not key:
            raise SetupError("cannot revoke: the folder's key was not found; revoke it in the LiteLLM Admin UI")
        env = settings.get("env") or {}
        ca = env.get("NODE_EXTRA_CA_CERTS")
        gateway = Gateway(gateway_url(env.get("ANTHROPIC_BASE_URL", ""), allow_http=True), ssl_context(Path(ca) if ca else None))
        account_key = read_secret("LITELLM_ACCOUNT_KEY", "Your LiteLLM key that may delete keys (input hidden)")
        gateway.request("POST", "/key/delete", account_key, {"keys": [key]})
        print(f"Revoked the virtual key {account} on the gateway.")
    backend = key_store_backend()
    if backend is not None and backend.get_password(KEYRING_SERVICE, account):
        backend.delete_password(KEYRING_SERVICE, account)
        print(f"Deleted {KEYRING_SERVICE} / {account} from {store_name()}.")
    if path.exists():
        write_json(path, without_owned(settings), private=True)
        print(f"Removed the gateway settings from {path}.")


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog=TOOL, description=__doc__.split("\n\n")[0])
    commands = root.add_subparsers(dest="command", required=True)

    run = commands.add_parser("setup", help="Connect one folder to the gateway with its own virtual key.")
    run.add_argument("folder", help="Project folder you open in VS Code")
    run.add_argument("--gateway", required=True, help="Gateway URL, for example https://litellm.ai.corp.example")
    run.add_argument("--create-key", action="store_true",
                     help="Create the folder's key with your account key (LITELLM_ACCOUNT_KEY or a prompt)")
    run.add_argument("--max-budget", type=float, default=50.0, help="With --create-key: budget in USD (default 50)")
    run.add_argument("--budget-duration", default="30d", help="With --create-key: budget period, e.g. 30d (default)")
    run.add_argument("--team-id", help="With --create-key: LiteLLM team that owns the key")
    run.add_argument("--user-id", help="With --create-key and an admin key: LiteLLM user who owns the key")
    run.add_argument("--key-store", choices=("auto", "credential-store", "file"), default="auto",
                     help="Where the key is kept (default: the OS credential store when available)")
    run.add_argument("--ca-file", help="CA certificate the gateway's TLS chains to, e.g. mkcert's rootCA.pem")
    run.add_argument("--allow-http", action="store_true", help="Allow http:// for a gateway on localhost only")
    run.add_argument("--no-test", action="store_true", help="Skip the short test request")
    run.add_argument("--no-vscode-settings", action="store_true", help="Leave .vscode/settings.json alone")
    run.set_defaults(handler=setup)

    show = commands.add_parser("status", help="Show a folder's routers, key, and spend.")
    show.add_argument("folder")
    show.set_defaults(handler=status)

    drop = commands.add_parser("remove", help="Remove a folder's gateway settings and stored key.")
    drop.add_argument("folder")
    drop.add_argument("--revoke", action="store_true", help="Also delete the key on the gateway (LITELLM_ACCOUNT_KEY)")
    drop.set_defaults(handler=remove)

    key = commands.add_parser("key", help="Print a stored key (used by Claude Code's apiKeyHelper).")
    key.add_argument("account")
    key.set_defaults(handler=print_key)
    return root


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.command == "setup":
        if args.max_budget <= 0:
            print("ERROR: --max-budget must be greater than 0", file=sys.stderr)
            return 2
        if not DURATION_RE.fullmatch(args.budget_duration):
            print("ERROR: --budget-duration must look like 30d, 12h, or 90m", file=sys.stderr)
            return 2
    try:
        args.handler(args)
    except SetupError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
