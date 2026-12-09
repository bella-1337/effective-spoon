#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Deploy Strands Decider v2 (E4B) on the remote GPU host.

Reads gpu-host/.env, renders the secrets the containers need under
gpu-host/state/ (private to the deploying user), issues the TLS certificate
from a dedicated mkcert CA in state/mkcert/, builds the pinned image, starts
the Compose project, and reports success only after the endpoint answers a
real decision over verified TLS and refuses unauthenticated requests.

Usage:
  ./deploy.py                 validate, render, build, start, and probe
  ./deploy.py --render-only   validate and render without building or starting
  uv run deploy.py [...]      the same, without the executable bit
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import logging
import logging.handlers
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator

HERE = Path(__file__).resolve().parent
COMPOSE_FILE = HERE / "compose.yml"
DEFAULT_ENV_FILE = HERE / ".env"
STATE = HERE / "state"

# Must match the decider and decider-download services in compose.yml.
DECIDER_REPOSITORY = "StrandsAgents/strands-decider-E4B-gemma4-v2-2611"
DECIDER_MODEL_NAME = "strands-decider-E4B-gemma4-v2-2611"

ENV_LINE_RE = re.compile(r"([A-Z][A-Z0-9_]*)=(.*)")
API_KEY_RE = re.compile(r"[A-Za-z0-9._~-]{32,}")
COMMIT_RE = re.compile(r"[0-9a-f]{40}")
HF_TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{8,}")
HOST_LABEL_RE = re.compile(r"(?!-)[A-Za-z0-9-]{1,63}(?<!-)")
DOCKER_SIZE_RE = re.compile(r"[0-9]+(?:[kKmMgG][bB]?|[bB])?")
GPU_DEVICE_RE = re.compile(r"[0-9]+|GPU-[0-9a-fA-F-]{8,}")

REQUIRED = (
    "DECIDER_SERVER_NAME",
    "DECIDER_API_KEY",
    "DECIDER_MODEL_REVISION",
)
DEFAULTS = {
    "DECIDER_BIND_ADDRESS": "0.0.0.0",
    "DECIDER_PUBLIC_PORT": "8443",
    "DECIDER_MAX_CONCURRENCY": "1",
    "DECIDER_QUEUE_TIMEOUT": "10",
    "DECIDER_MEMORY_LIMIT": "40g",
    "GPU_DEVICE_ID": "0",
    "HF_TOKEN": "",
    "STARTUP_TIMEOUT": "1800",
    "TLS_EXTRA_NAMES": "",
    "TLS_RENEW_BEFORE_DAYS": "30",
}
# Settings and state of the D3-mini and BGE-M3 services this host used to run.
OBSOLETE_SETTING_PREFIXES = ("D3_", "BGE_M3_")
OBSOLETE_STATE = ("d3", "bge-m3", "d3.header", "bge-m3.env", "bge-m3.header")


class DeployError(Exception):
    pass


# Operator output goes to the console and to a private, human-readable
# state/logs/deploy.log for later review. Same format as the main stack's
# scripts/maintenance_common.py; this host has no copy of that module.
LOG = logging.getLogger("gpu_host.deploy")
FILE_LOGGING_VARIABLE = "MAINTENANCE_FILE_LOGGING"
LOG_FILE_MAX_BYTES = 5 * 1024 * 1024
LOG_FILE_BACKUPS = 5


class _ConsoleHandler(logging.Handler):
    """Write INFO to stdout and WARNING and above to stderr."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            stream = sys.stderr if record.levelno >= logging.WARNING else sys.stdout
            stream.write(self.format(record) + "\n")
            stream.flush()
        except Exception:  # noqa: BLE001 - logging must never break the deployment
            self.handleError(record)


class _ReadableFileFormatter(logging.Formatter):
    """Prefix every line with local time, level, and script for later review."""

    def __init__(self) -> None:
        super().__init__(datefmt="%Y-%m-%d %H:%M:%S %z")

    def format(self, record: logging.LogRecord) -> str:
        message = record.getMessage()
        redundant = f"{record.levelname}: "
        if message.startswith(redundant):
            message = message[len(redundant):]
        if record.exc_info:
            message = f"{message}\n{self.formatException(record.exc_info)}"
        header = f"{self.formatTime(record, self.datefmt)} {record.levelname:<7} [deploy]"
        lines = message.strip("\n").splitlines() or [""]
        return "\n".join(f"{header} {line}".rstrip() for line in lines)


class _PrivateRotatingFileHandler(logging.handlers.RotatingFileHandler):
    """Rotating file handler that never follows symlinks and keeps files 0600."""

    def _open(self):  # type: ignore[override]
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(self.baseFilename, flags, 0o600)
        try:
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                raise OSError(f"log file is not a regular file: {self.baseFilename}")
            os.fchmod(descriptor, 0o600)
            return os.fdopen(descriptor, self.mode, encoding=self.encoding, errors=self.errors)
        except BaseException:
            os.close(descriptor)
            raise


if not LOG.handlers:
    LOG.setLevel(logging.INFO)
    LOG.propagate = False
    LOG.addHandler(_ConsoleHandler())


@contextmanager
def file_logging(state: Path = STATE) -> Iterator[Path | None]:
    """Also write this run's output to state/logs/deploy.log (best effort)."""
    if os.environ.get(FILE_LOGGING_VARIABLE, "true").strip().lower() in {"0", "false", "no", "off"}:
        yield None
        return
    directory = state / "logs"
    path: Path | None = directory / "deploy.log"
    handler: logging.Handler | None = None
    try:
        for candidate in (state, directory):
            if candidate.is_symlink():
                raise OSError(f"log directory must not be a symbolic link: {candidate}")
            candidate.mkdir(mode=0o700, exist_ok=True)
        handler = _PrivateRotatingFileHandler(
            path, maxBytes=LOG_FILE_MAX_BYTES, backupCount=LOG_FILE_BACKUPS, encoding="utf-8"
        )
    except OSError as error:
        LOG.warning(f"WARNING: file logging is disabled for this run: {error}")
        path = None
    else:
        handler.setFormatter(_ReadableFileFormatter())
        handler.addFilter(lambda record: bool(record.getMessage().strip()))
        LOG.addHandler(handler)
    try:
        yield path
    finally:
        if handler is not None:
            LOG.removeHandler(handler)
            handler.close()


def parse_env_file(path: Path) -> dict[str, str]:
    """Parse KEY=VALUE lines without shell evaluation."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        raise DeployError(f"{path} is missing; copy .env.example with install -m 600") from None
    if not stat.S_ISREG(info.st_mode):
        raise DeployError(f"{path} must be a regular file, not a symbolic link")
    if info.st_mode & 0o077:
        raise DeployError(f"{path} holds secrets and must not be group- or world-accessible; run chmod 600")
    values: dict[str, str] = {}
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = ENV_LINE_RE.fullmatch(line)
        if not match:
            raise DeployError(f"{path}:{number}: expected KEY=VALUE")
        key, value = match.groups()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key] = value
    return values


def _is_hostname(value: str) -> bool:
    return 0 < len(value) <= 253 and all(HOST_LABEL_RE.fullmatch(label) for label in value.split("."))


def _port(settings: dict[str, str], key: str) -> int:
    value = settings[key]
    if not value.isdigit() or not 1 <= int(value) <= 65535:
        raise DeployError(f"{key} must be a port between 1 and 65535")
    return int(value)


def _positive_int(settings: dict[str, str], key: str) -> int:
    value = settings[key]
    if not value.isdigit() or int(value) < 1:
        raise DeployError(f"{key} must be a positive integer")
    return int(value)


def _is_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True


def _split_names(value: str) -> list[str]:
    return [name.strip() for name in value.split(",") if name.strip()]


def certificate_names(settings: dict[str, str]) -> list[str]:
    names = [settings["DECIDER_SERVER_NAME"], *_split_names(settings["TLS_EXTRA_NAMES"])]
    return list(dict.fromkeys(names))


def validate(values: dict[str, str]) -> dict[str, str]:
    settings = {**DEFAULTS, **{key: value for key, value in values.items() if value != ""}}
    missing = [key for key in REQUIRED if not settings.get(key)]
    if missing:
        raise DeployError("required settings are missing: " + ", ".join(missing))
    key = settings["DECIDER_API_KEY"]
    if not API_KEY_RE.fullmatch(key) or key.startswith("replace_with_"):
        raise DeployError("DECIDER_API_KEY must be a random secret of at least 32 URL-safe characters ([A-Za-z0-9._~-])")
    if not COMMIT_RE.fullmatch(settings["DECIDER_MODEL_REVISION"]):
        raise DeployError(
            "DECIDER_MODEL_REVISION must be the full 40-character lowercase commit hash of "
            f"{DECIDER_REPOSITORY}, not a branch or tag"
        )
    if settings["HF_TOKEN"] and not HF_TOKEN_RE.fullmatch(settings["HF_TOKEN"]):
        raise DeployError("HF_TOKEN must be a Hugging Face access token ([A-Za-z0-9_-]) or empty")
    if not _is_hostname(settings["DECIDER_SERVER_NAME"]):
        raise DeployError("DECIDER_SERVER_NAME must be a DNS hostname")
    for name in _split_names(settings["TLS_EXTRA_NAMES"]):
        if not _is_hostname(name) and not _is_ip(name):
            raise DeployError("TLS_EXTRA_NAMES must be a comma-separated list of hostnames or IP addresses")
    if not _is_ip(settings["DECIDER_BIND_ADDRESS"]):
        raise DeployError("DECIDER_BIND_ADDRESS must be an IP address")
    _port(settings, "DECIDER_PUBLIC_PORT")
    if not DOCKER_SIZE_RE.fullmatch(settings["DECIDER_MEMORY_LIMIT"]):
        raise DeployError("DECIDER_MEMORY_LIMIT must be a Docker size such as 40g")
    for key in ("DECIDER_MAX_CONCURRENCY", "DECIDER_QUEUE_TIMEOUT", "STARTUP_TIMEOUT", "TLS_RENEW_BEFORE_DAYS"):
        _positive_int(settings, key)
    if not GPU_DEVICE_RE.fullmatch(settings["GPU_DEVICE_ID"]):
        raise DeployError("GPU_DEVICE_ID must be an nvidia-smi index or GPU UUID")
    return settings


def obsolete_settings(values: dict[str, str]) -> list[str]:
    """Settings of the removed D3-mini and BGE-M3 services still present in .env."""
    return sorted(key for key in values if key.startswith(OBSOLETE_SETTING_PREFIXES))


def obsolete_state(state: Path = STATE) -> list[Path]:
    """Rendered secrets and model caches of the removed services, left for the operator to delete."""
    return [state / name for name in OBSOLETE_STATE if (state / name).exists() or (state / name).is_symlink()]


def render_auth_config(api_key: str) -> str:
    """The proxy's bearer check. A regular expression keeps the comparison
    case-sensitive (nginx lowercases plain map keys); the key holds only
    [A-Za-z0-9._~-], of which only the dot needs escaping."""
    pattern = "^Bearer " + api_key.replace(".", "[.]") + "$"
    return (
        "# Rendered by deploy.py from DECIDER_API_KEY. Private; never commit or copy.\n"
        "map $http_authorization $decider_authorized {\n"
        "  default 0;\n"
        f'  "~{pattern}" 1;\n'
        "}\n"
    )


def write_private(path: Path, content: str | bytes) -> bool:
    """Write a 0600 file; return True when its content changed."""
    data = content.encode("utf-8") if isinstance(content, str) else content
    if path.is_symlink():
        raise DeployError(f"refusing to write through a symbolic link: {path}")
    changed = not path.is_file() or path.read_bytes() != data
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "wb") as target:
        target.write(data)
    os.chmod(path, 0o600)
    return changed


def prepare_state(settings: dict[str, str], state: Path = STATE) -> bool:
    """Render state/; return True when the proxy's key check changed."""
    for directory in (
        state,
        state / "mkcert",
        state / "tls",
        state / "nginx",
        state / "decider",
        state / "decider" / "hf",
    ):
        if directory.is_symlink():
            raise DeployError(f"state directory must not be a symbolic link: {directory}")
        directory.mkdir(mode=0o700, exist_ok=True)
        os.chmod(directory, 0o700)
    auth_changed = write_private(state / "nginx" / "auth.conf", render_auth_config(settings["DECIDER_API_KEY"]))
    token = settings["HF_TOKEN"]
    write_private(state / "decider-download.env", f"HF_TOKEN={token}\n" if token else "")
    write_private(state / "decider.header", f"Authorization: Bearer {settings['DECIDER_API_KEY']}\n")
    write_private(state / "compose.env", f"HOST_UID={os.getuid()}\nHOST_GID={os.getgid()}\n")
    return auth_changed


def certificate_is_current(state: Path, names: list[str], renew_before_days: int) -> bool:
    certificate, root = state / "tls" / "tls.crt", state / "mkcert" / "rootCA.pem"
    recorded = state / "tls" / "names.txt"
    if not (certificate.is_file() and (state / "tls" / "tls.key").is_file() and root.is_file() and recorded.is_file()):
        return False
    if recorded.read_text(encoding="utf-8").split() != names:
        return False
    checks = (
        ["openssl", "x509", "-noout", "-checkend", str(renew_before_days * 86400), "-in", str(certificate)],
        ["openssl", "verify", "-CAfile", str(root), str(certificate)],
    )
    return all(subprocess.run(check, capture_output=True, check=False).returncode == 0 for check in checks)


def ensure_certificate(settings: dict[str, str], state: Path = STATE) -> bool:
    """Issue the TLS certificate from the dedicated mkcert CA; return True when it changed."""
    names = certificate_names(settings)
    if certificate_is_current(state, names, int(settings["TLS_RENEW_BEFORE_DAYS"])):
        return False
    # A dedicated CAROOT keeps this CA separate from any personal mkcert CA and
    # out of the host trust store; mkcert creates it on first use.
    result = subprocess.run(
        ["mkcert", "-cert-file", str(state / "tls" / "tls.crt"), "-key-file", str(state / "tls" / "tls.key"), *names],
        env={**os.environ, "CAROOT": str(state / "mkcert")},
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        raise DeployError("mkcert could not issue the certificate: " + result.stderr.strip())
    for path in (state / "tls" / "tls.crt", state / "tls" / "tls.key"):
        os.chmod(path, 0o600)
    write_private(state / "tls" / "names.txt", "\n".join(names) + "\n")
    if not certificate_is_current(state, names, int(settings["TLS_RENEW_BEFORE_DAYS"])):
        raise DeployError("the issued certificate does not verify against the mkcert root CA")
    return True


def compose(env_file: Path, *arguments: str) -> None:
    command = [
        "docker", "compose",
        "--project-directory", str(HERE),
        "-f", str(COMPOSE_FILE),
        "--env-file", str(env_file),
        "--env-file", str(STATE / "compose.env"),
        *arguments,
    ]
    if subprocess.run(command, check=False).returncode:
        raise DeployError("docker compose " + " ".join(arguments) + " failed")


def curl(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["curl", "--silent", "--show-error", "--max-time", "120", *arguments],
        capture_output=True,
        text=True,
        check=False,
    )


def probe_address(bind_address: str) -> str:
    address = ipaddress.ip_address(bind_address)
    if address.is_unspecified:
        return "127.0.0.1" if address.version == 4 else "::1"
    return bind_address


def wait_until(description: str, check: Callable[[], bool], deadline: float) -> None:
    while not check():
        if time.monotonic() >= deadline:
            raise DeployError(f"{description} did not succeed before STARTUP_TIMEOUT")
        time.sleep(10)


def _json(result: subprocess.CompletedProcess[str]) -> object:
    if result.returncode:
        return None
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return None


def _status(result: subprocess.CompletedProcess[str]) -> str:
    return result.stdout.strip() if result.returncode == 0 else f"none ({result.stderr.strip()})"


def probe_decider(settings: dict[str, str], deadline: float) -> None:
    name, port = settings["DECIDER_SERVER_NAME"], settings["DECIDER_PUBLIC_PORT"]
    base = f"https://{name}:{port}"
    tls = [
        "--cacert", str(STATE / "mkcert" / "rootCA.pem"),
        "--resolve", f"{name}:{port}:{probe_address(settings['DECIDER_BIND_ADDRESS'])}",
    ]
    header = ["-H", f"@{STATE / 'decider.header'}"]
    code = ["--output", "/dev/null", "--write-out", "%{http_code}"]

    def ready() -> bool:
        data = _json(curl("--fail", *tls, f"{base}/health", *header))
        return isinstance(data, dict) and data.get("model") == DECIDER_MODEL_NAME

    wait_until("Strands Decider readiness", ready, deadline)
    question = {
        "model": DECIDER_MODEL_NAME,
        "state": "Rename one local variable in a single Python function.",
        "questions": {"probe": {"type": "noul", "instructions": "Is this a small, local code change?"}},
    }
    body = ["-H", "Content-Type: application/json", "--data", json.dumps(question)]
    for description, arguments in (
        ("an unauthenticated decision", [*code, *tls, f"{base}/v1/systemone", *body]),
        ("a decision with a wrong key", [*code, *tls, f"{base}/v1/systemone", *body,
                                         "-H", "Authorization: Bearer not-the-configured-key-0123456789abcdef"]),
        ("an unauthenticated health check", [*code, *tls, f"{base}/health"]),
    ):
        status = _status(curl(*arguments))
        if status != "401":
            raise DeployError(f"the proxy answered {description} with HTTP {status}; expected 401")
    status = _status(curl(*code, *tls, f"{base}/invocations", *header, *body))
    if status != "404":
        raise DeployError(f"the proxy published /invocations (HTTP {status}); expected 404")
    data = _json(curl("--fail", *tls, f"{base}/v1/systemone", *header, *body))
    answer = data.get("answers", {}).get("probe", {}) if isinstance(data, dict) else {}
    probability = answer.get("noul") if isinstance(answer, dict) else None
    if not isinstance(probability, (int, float)) or not 0 <= probability <= 1:
        raise DeployError("the Strands Decider probe did not return a probability for its yes-or-no question")
    if data.get("model") != DECIDER_MODEL_NAME:
        raise DeployError(f"the Strands Decider answered as {data.get('model')!r}, not {DECIDER_MODEL_NAME}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--render-only", action="store_true", help="validate and render state/ without building or starting containers")
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV_FILE, help="settings file (default: gpu-host/.env)")
    arguments = parser.parse_args(argv)
    try:
        for tool in ("docker", "curl", "mkcert", "openssl"):
            if shutil.which(tool) is None:
                raise DeployError(f"{tool} is required")
        os.umask(0o077)
        env_file = arguments.env_file.resolve()
        values = parse_env_file(env_file)
        settings = validate(values)
        if obsolete := obsolete_settings(values):
            LOG.warning("WARNING: .env still sets settings of the removed D3-mini and BGE-M3 services; "
                        "they are ignored and can be deleted: " + ", ".join(obsolete))
        auth_changed = prepare_state(settings)
        renewed = ensure_certificate(settings)
        compose(env_file, "config", "--quiet")
        if arguments.render_only:
            LOG.info(f"Validated the GPU host deployment and rendered {STATE}")
            return 0
        compose(env_file, "build", "--pull", "decider")
        # Downloads the checkpoint first (decider waits for decider-download), and
        # removes the containers of services this file no longer defines.
        compose(env_file, "up", "-d", "--remove-orphans")
        if renewed or auth_changed:
            # Bind-mounted files changed under a running proxy; reload them.
            compose(env_file, "restart", "tls")
        deadline = time.monotonic() + int(settings["STARTUP_TIMEOUT"])
        probe_decider(settings, deadline)
    except DeployError as error:
        LOG.error(f"ERROR: {error}")
        return 1
    if leftovers := obsolete_state():
        LOG.warning("WARNING: state/ still holds the keys and model caches of the removed D3-mini and BGE-M3")
        LOG.warning("services. Nothing uses them; delete them when you no longer need to roll back:")
        LOG.warning("  rm -rf " + " ".join(str(path) for path in leftovers))
    LOG.info("Strands Decider is ready over TLS. On the LiteLLM hosts:")
    LOG.info(f"  1. Copy {STATE / 'mkcert' / 'rootCA.pem'} (the public CA certificate only;")
    LOG.info("     never rootCA-key.pem) and run:")
    LOG.info("     ./scripts/maintenance.py generate gpu-ca-bundle --root-ca /path/to/rootCA.pem")
    LOG.info(f"  2. Set STRANDS_DECIDER_API_BASE=https://{settings['DECIDER_SERVER_NAME']}:{settings['DECIDER_PUBLIC_PORT']}")
    LOG.info("  3. Copy DECIDER_API_KEY to STRANDS_DECIDER_API_KEY unchanged.")
    return 0


if __name__ == "__main__":
    with file_logging():
        exit_code = main()
    sys.exit(exit_code)
