"""Run the image-security monitor on a daily in-container schedule."""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from maintenance_common import LOG, fail, run_main

STOP_EVENT = threading.Event()
ACTIVE_PROCESS: subprocess.Popen[str] | None = None


def bounded_environment_integer(name: str, default: int, maximum: int) -> int:
    raw = os.environ.get(name)
    try:
        value = int(raw) if raw is not None else default
    except ValueError:
        fail(f"{name} must be an integer")
    if not 0 <= value <= maximum:
        fail(f"{name} must be between 0 and {maximum}")
    return value


def environment_boolean(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes"}:
        return True
    if normalized in {"0", "false", "no"}:
        return False
    fail(f"{name} must be true or false")


def local_timezone() -> ZoneInfo:
    configured = os.environ.get("TZ")
    if configured:
        try:
            return ZoneInfo(configured)
        except ZoneInfoNotFoundError:
            fail(f"TZ must be a valid IANA timezone: {configured}")

    localtime = Path("/etc/localtime")
    if not localtime.is_file():
        fail("TZ is unset and /etc/localtime must be a regular file")
    with localtime.open("rb") as source:
        return ZoneInfo.from_file(source)


def next_run(now: datetime, hour: int, minute: int) -> datetime:
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= now:
        candidate += timedelta(days=1)
    return candidate


def parse_args(arguments: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Run the image-security scan and then SBOM generation once a day at "
            "IMAGE_SECURITY_SCHEDULE_HOUR:IMAGE_SECURITY_SCHEDULE_MINUTE, and once at "
            "start unless IMAGE_SECURITY_RUN_ON_START is false. The image-security "
            "monitor container runs this. The scope and --project options apply to "
            "both jobs; --enforce applies to the scan only."
        )
    )
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--all", action="store_true", help="cover every running service in the Compose project")
    scope.add_argument(
        "--services",
        metavar="LIST",
        help="cover only a comma-separated service list (default: every running service)",
    )
    parser.add_argument(
        "--enforce",
        action="store_true",
        help="make the scan exit nonzero on an unexcepted fixable Critical or KEV finding",
    )
    parser.add_argument(
        "--project",
        help="Compose project label to inventory (default: COMPOSE_PROJECT_NAME, else litellm-stack)",
    )
    return parser.parse_args(arguments)


def job_arguments(options: argparse.Namespace) -> tuple[list[str], list[str]]:
    """Return (scan arguments, SBOM arguments) for one scheduled run."""
    shared: list[str] = []
    if options.all:
        shared.append("--all")
    elif options.services is not None:
        shared += ["--services", options.services]
    if options.project is not None:
        shared += ["--project", options.project]
    return [*shared, *(["--enforce"] if options.enforce else [])], shared


def handle_signal(_signum: int, _frame: object) -> None:
    STOP_EVENT.set()


def run_monitor(scanner: Path, arguments: list[str]) -> int:
    global ACTIVE_PROCESS
    # Run the tool as a module of the commands package, from the directory
    # that holds it, so its imports of the shared helpers resolve.
    ACTIVE_PROCESS = subprocess.Popen(
        [sys.executable, "-m", f"commands.{scanner.stem}", *arguments],
        cwd=scanner.parent.parent,
        shell=False,
        text=True,
    )
    try:
        while ACTIVE_PROCESS.poll() is None:
            if STOP_EVENT.wait(1):
                ACTIVE_PROCESS.terminate()
                try:
                    return ACTIVE_PROCESS.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    ACTIVE_PROCESS.kill()
                    return ACTIVE_PROCESS.wait()
        return ACTIVE_PROCESS.returncode or 0
    finally:
        ACTIVE_PROCESS = None


def run_scheduled_jobs(
    scanner: Path,
    scanner_arguments: list[str],
    sbom_generator: Path | None,
    sbom_arguments: list[str],
) -> None:
    result = run_monitor(scanner, scanner_arguments)
    if result:
        LOG.error(
            f"Image-security scan failed with exit code {result}",
        )
    if sbom_generator is None or STOP_EVENT.is_set():
        return
    result = run_monitor(sbom_generator, sbom_arguments)
    if result:
        LOG.error(
            f"Image SBOM generation failed with exit code {result}",
        )


def main() -> None:
    # Parse first: --help and a mistyped option must end here, before any
    # job runs, rather than fail every night.
    scanner_arguments, sbom_arguments = job_arguments(parse_args(sys.argv[1:]))
    hour = bounded_environment_integer("IMAGE_SECURITY_SCHEDULE_HOUR", 2, 23)
    minute = bounded_environment_integer("IMAGE_SECURITY_SCHEDULE_MINUTE", 45, 59)
    run_on_start = environment_boolean("IMAGE_SECURITY_RUN_ON_START", True)
    sbom_enabled = environment_boolean("IMAGE_SECURITY_SBOM_ENABLED", True)
    scanner = Path(__file__).resolve().with_name("monitor_image_vulnerabilities.py")
    if not scanner.is_file() or scanner.is_symlink():
        fail(f"image-security monitor is missing or unsafe: {scanner}")
    sbom_generator: Path | None = None
    if sbom_enabled:
        sbom_generator = scanner.with_name("generate_image_sbom.py")
        if not sbom_generator.is_file() or sbom_generator.is_symlink():
            fail(f"image SBOM generator is missing or unsafe: {sbom_generator}")

    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, handle_signal)

    timezone = local_timezone()
    if run_on_start:
        run_scheduled_jobs(scanner, scanner_arguments, sbom_generator, sbom_arguments)

    while not STOP_EVENT.is_set():
        now = datetime.now(timezone)
        scheduled = next_run(now, hour, minute)
        delay = max(0.0, scheduled.timestamp() - now.timestamp())
        LOG.info(
            f"Next image-security scan: {scheduled.isoformat()}",
        )
        if STOP_EVENT.wait(delay):
            break
        run_scheduled_jobs(scanner, scanner_arguments, sbom_generator, sbom_arguments)


if __name__ == "__main__":
    run_main(main)
