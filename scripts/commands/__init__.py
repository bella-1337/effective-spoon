"""The stack's maintenance tools, one module per subcommand of scripts/maintenance.py.

Run a tool as ``./scripts/maintenance.py COMMAND [OPTIONS]``. Every tool runs
in maintenance.py's one uv environment, so its dependencies are declared and
locked once (scripts/maintenance.py.lock). The old ``scripts/<name>.py``
paths are shims that forward here, so installed timers and runbooks keep
working; see LEGACY_SCRIPTS.

This module holds data and the shim forwarder only: importing it imports no
tool, so a shim or an image that ships a few tools does not need the others.
"""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
FORWARDED_ENV = "LITELLM_STACK_FORWARDED"


@dataclass(frozen=True)
class Command:
    name: str
    module: str
    summary: str


# Subcommand -> module in this package. Commands that maintenance.py
# implements itself (doctor, up, status, stack-env, pre-upgrade,
# xberg-allowlist, xberg-denylist, migrate-layout) are not listed here.
COMMANDS: tuple[Command, ...] = (
    Command("game-day-preflight", "game_day_preflight", "Validate every Compose profile and the static safety contracts."),
    Command("security-scan", "monitor_image_vulnerabilities", "Scan running image digests with pinned Trivy and CISA KEV."),
    Command("sbom", "generate_image_sbom", "Generate CycloneDX SBOMs and licence evidence for running images."),
    Command("security-schedule", "install_image_security_schedule", "Install, remove, or show the nightly scan's systemd timer."),
    Command("security-scheduler", "run_image_security_scheduler", "Run the scan and SBOM jobs on their schedule (the monitor container's job)."),
    Command("backup", "backup_databases", "Back up the LiteLLM and vector databases."),
    Command("restore", "restore_databases", "Restore a backup into stopped application services."),
    Command("upgrade-check", "check_litellm_upgrade_compatibility", "Validate a candidate LiteLLM image without touching live services."),
    Command("upgrade-prepare", "prepare_litellm_upgrade", "Capture rollback state and a backup before an image change."),
    Command("upgrade-verify", "verify_litellm_upgrade", "Run the post-upgrade regression suite."),
    Command("post-upgrade", "verify_litellm_upgrade", "Alias for upgrade-verify."),
    Command("rollback", "rollback_litellm_upgrade", "Run the validated rollback workflow."),
    Command("lens", "lens", "Operate the optional LiteLLM Lens profile."),
    Command("gateway-modules", "check_gateway_modules", "Import the gateway modules in both pinned gateway images."),
    Command("verify-pgvector", "verify_pgvector", "Verify the pgvector integration."),
    Command("verify-semantic-cache", "verify_semantic_cache", "Verify the development semantic cache."),
    Command("coding-router-compare", "compare_coding_router_classifiers", "Compare claude-router classifiers on labelled prompts."),
    Command("fetch-dashboards", "fetch_dashboards", "Fetch the pinned upstream Grafana dashboards."),
    Command("gpu-host-ca-bundle", "build_gpu_host_ca_bundle", "Build the CA bundle the gateways trust for the GPU host."),
    Command("docs", "build_docs", "Preview, build, and stage the documentation site."),
    Command("release", "release", "Prepare, tag, and verify releases."),
)
BY_NAME = {command.name: command for command in COMMANDS}

# Old script path (relative to scripts/) -> subcommand it forwards to.
LEGACY_SCRIPTS: dict[str, str] = {
    "game-day-preflight.py": "game-day-preflight",
    "monitor-image-vulnerabilities.py": "security-scan",
    "generate-image-sbom.py": "sbom",
    "install-image-security-schedule.py": "security-schedule",
    "run-image-security-scheduler.py": "security-scheduler",
    "backup-databases.py": "backup",
    "restore-databases.py": "restore",
    "check-litellm-upgrade-compatibility.py": "upgrade-check",
    "prepare-litellm-upgrade.py": "upgrade-prepare",
    "verify-litellm-upgrade.py": "upgrade-verify",
    "rollback-litellm-upgrade.py": "rollback",
    "lens.py": "lens",
    "check-gateway-modules.py": "gateway-modules",
    "verify-pgvector.py": "verify-pgvector",
    "verify-semantic-cache.py": "verify-semantic-cache",
    "compare-coding-router-classifiers.py": "coding-router-compare",
    "fetch-dashboards.py": "fetch-dashboards",
    "build-gpu-host-ca-bundle.py": "gpu-host-ca-bundle",
    "build-docs.py": "docs",
    "release.py": "release",
}


def forward(legacy_name: str) -> None:
    """Run the subcommand an old script path stands for.

    With uv available, re-execute scripts/maintenance.py, whose uv shebang
    provides the locked environment. Without uv (a CI image that installs
    PyYAML from its distribution), run it in this interpreter.
    """
    command = LEGACY_SCRIPTS[legacy_name]
    maintenance = SCRIPTS_DIR / "maintenance.py"
    arguments = [command, *sys.argv[1:]]
    if shutil.which("uv") and os.environ.get(FORWARDED_ENV) != "1":
        os.environ[FORWARDED_ENV] = "1"
        os.execv(str(maintenance), [str(maintenance), *arguments])
    sys.path.insert(0, str(SCRIPTS_DIR))
    sys.argv = [str(maintenance), *arguments]
    import maintenance as dispatcher  # noqa: PLC0415 - imported after the path is set

    dispatcher.entry()
