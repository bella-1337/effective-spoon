"""The stack's maintenance commands: the one table scripts/maintenance.py runs.

Run a command as ``./scripts/maintenance.py COMMAND [OPTIONS]`` or, inside a
group, ``./scripts/maintenance.py GROUP ACTION [OPTIONS]``. A command is
either a tool, one module of this package, or built into maintenance.py
itself. Every tool runs in maintenance.py's one uv environment, so its
dependencies are declared and locked once (scripts/maintenance.py.lock).

The names commands had before they were grouped stay as aliases (ALIASES),
hidden from help, because installed systemd timers, CI jobs, and runbooks in
released bundles call them. The old ``scripts/<name>.py`` paths are shims
that forward here (LEGACY_SCRIPTS).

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
class Group:
    name: str
    summary: str


@dataclass(frozen=True)
class Command:
    """One command. ``name`` is ``COMMAND`` or ``GROUP ACTION``.

    ``module`` names the tool module in this package; None means
    maintenance.py implements the command itself. ``description`` is the
    help text of a built-in command; a tool prints its own with --help.
    """

    name: str
    module: str | None
    summary: str
    synopsis: str = ""
    description: str = ""
    aliases: tuple[str, ...] = ()

    @property
    def group(self) -> str | None:
        return self.name.split(" ", 1)[0] if " " in self.name else None


GROUPS: tuple[Group, ...] = (
    Group("db", "Back up and restore the stack's databases."),
    Group("upgrade", "Check, prepare, verify, and roll back a LiteLLM image upgrade."),
    Group("security", "Scan running images, generate SBOMs, and schedule both."),
    Group("xberg", "Manage Xberg's outbound policy and deny lists."),
    Group("check", "Check one integration or readiness area end to end."),
    Group("generate", "Write generated files: dashboards, CA bundles, image registers, and guide data."),
)

COMMANDS: tuple[Command, ...] = (
    # Stack lifecycle.
    Command(
        "up",
        None,
        "Run doctor, then start the stack with `docker compose up`.",
        "[--profile NAME]... [UP_OPTIONS]",
        "Run doctor, then start the stack with `docker compose up`. Each\n"
        "--profile is passed to Compose; every other option goes to `up`\n"
        "unchanged, for example: up --profile prod -d --wait",
    ),
    Command(
        "stop",
        None,
        "Stop every container of the stack without removing anything.",
        "[STOP_OPTIONS]",
        "Stop every container of the stack, whichever profiles started it,\n"
        "without removing anything. Start again with `up`.",
    ),
    Command(
        "down",
        None,
        "Remove every container and network; --volumes also deletes the data.",
        "[DOWN_OPTIONS]",
        "Remove every container and network of the stack, whichever profiles\n"
        "started it. Named data volumes stay unless you pass --volumes, which\n"
        "deletes all of the stack's data.",
    ),
    Command(
        "status",
        None,
        "Show all Compose containers and their current state.",
        "",
        "Show all Compose containers and their current state.",
    ),
    Command(
        "doctor",
        None,
        "Validate scripts, Docker Compose, every profile, and the safety contracts.",
        "",
        "Validate required scripts, Python syntax, Docker Compose, and both profiles.",
    ),
    Command(
        "env",
        None,
        "Print the stack's public hostnames as shell exports.",
        "",
        "Print STACK_DOMAIN and every public *_HOST resolved from .env and\n"
        ".env.optional as shell exports, for example:\n"
        'eval "$(./scripts/maintenance.py env)"',
        aliases=("stack-env",),
    ),
    # Databases.
    Command(
        "db backup",
        "backup_databases",
        "Run the logical database backup.",
        aliases=("backup",),
    ),
    Command(
        "db restore",
        "restore_databases",
        "Restore a backup into stopped application services.",
        "--confirm-restore BACKUP_DIRECTORY",
        aliases=("restore",),
    ),
    # Upgrades.
    Command(
        "upgrade check",
        "check_litellm_upgrade_compatibility",
        "Validate a candidate LiteLLM image without touching live services.",
        "--candidate-image IMAGE_REF [--pull]",
        aliases=("upgrade-check",),
    ),
    Command(
        "upgrade prepare",
        "prepare_litellm_upgrade",
        "Capture rollback state and a backup before changing the image.",
        "[--skip-backup] [--services LIST]",
        aliases=("upgrade-prepare",),
    ),
    Command(
        "upgrade preflight",
        None,
        "Run upgrade check, then upgrade prepare, as one fail-fast workflow.",
        "--candidate-image IMAGE_REF [--pull] [--skip-backup] [--services LIST]",
        "Run `upgrade check` and then `upgrade prepare` as one fail-fast\n"
        "workflow.",
        aliases=("pre-upgrade",),
    ),
    Command(
        "upgrade verify",
        "verify_litellm_upgrade",
        "Run the post-upgrade regression suite.",
        "[--only LIST | --skip LIST | --list]",
        aliases=("upgrade-verify", "post-upgrade"),
    ),
    Command(
        "upgrade rollback",
        "rollback_litellm_upgrade",
        "Run the validated rollback workflow.",
        "--confirm-rollback --mode image-only|restore-db [OPTIONS]",
        aliases=("rollback",),
    ),
    # Image security.
    Command(
        "security scan",
        "monitor_image_vulnerabilities",
        "Scan running image digests with pinned Trivy and CISA KEV.",
        "[--all | --services LIST] [--enforce] [--project NAME]",
        aliases=("security-scan",),
    ),
    Command(
        "security sbom",
        "generate_image_sbom",
        "Generate CycloneDX SBOMs and licence evidence for running images.",
        "[--all | --services LIST] [--refresh] [--project NAME]",
        aliases=("sbom",),
    ),
    Command(
        "security schedule",
        "install_image_security_schedule",
        "Install, remove, or show the nightly scan's systemd timer.",
        "install|uninstall|status [OPTIONS]",
        aliases=("security-schedule",),
    ),
    Command(
        "security run-scheduler",
        "run_image_security_scheduler",
        "Run the scan and SBOM jobs on their schedule (the monitor container's job).",
        "[--all | --services LIST] [--enforce] [--project NAME]",
        aliases=("security-scheduler",),
    ),
    # Xberg egress.
    Command(
        "xberg policy",
        None,
        "Render, check, or apply the outbound policy.",
        "render|check|apply",
        "Manage Xberg's outbound policy (denylist or allowlist mode) from the\n"
        "single source security/xberg-destinations.toml. render rewrites the SSRF\n"
        "policy, resolver, and Squid files from it; check fails when they differ;\n"
        "apply renders, then recreates the running xberg-dns, xberg-egress-proxy,\n"
        "and xberg containers, which read their configuration only at startup.",
        aliases=("xberg-allowlist",),
    ),
    Command(
        "xberg denylist",
        None,
        "Download the deny lists, or show the lists in use.",
        "update|status",
        "update downloads the [[deny_list]] lists (adult content and computer\n"
        "gaming by default) over HTTPS, validates every entry, writes them to\n"
        "security/xberg-denylists/, and restarts a running xberg-dns. Run it\n"
        "before the first start in denylist mode and regularly afterwards.\n"
        "status shows the lists in use.",
        aliases=("xberg-denylist",),
    ),
    # Checks.
    Command(
        "check game-day",
        "game_day_preflight",
        "Validate every Compose profile and the game-day safety contracts.",
        "[--env-file FILE] [--optional-env-file FILE]",
        aliases=("game-day-preflight",),
    ),
    Command(
        "check gateway-modules",
        "check_gateway_modules",
        "Import the gateway modules in both pinned gateway images.",
        "[--pull]",
        aliases=("gateway-modules",),
    ),
    Command(
        "check pgvector",
        "verify_pgvector",
        "Check the development vector store end to end.",
        aliases=("verify-pgvector",),
    ),
    Command(
        "check semantic-cache",
        "verify_semantic_cache",
        "Check the development semantic cache end to end.",
        aliases=("verify-semantic-cache",),
    ),
    # Generated files.
    Command(
        "generate dashboards",
        "fetch_dashboards",
        "Fetch the pinned upstream Grafana dashboards into grafana/dashboards.",
        aliases=("fetch-dashboards",),
    ),
    Command(
        "generate image-registers",
        "sync_image_registers",
        "Update image tags in the licence register and version table from the pins.",
        "[--check]",
    ),
    Command(
        "generate visual-guides",
        "visual_guides",
        "Update the inference map's service list and check the visual guides' sources.",
        "[--check]",
    ),
    Command(
        "generate gpu-ca-bundle",
        "build_gpu_host_ca_bundle",
        "Build the CA bundle the gateways trust for the remote GPU host.",
        "--root-ca FILE [OPTIONS]",
        aliases=("gpu-host-ca-bundle",),
    ),
    # Profiles, documentation, and releases: these tools take their own action.
    Command(
        "secrets",
        "stack_secrets",
        "Keep the stack's credentials in a SOPS-encrypted file instead of .env.",
        "status|encrypt|edit|run [OPTIONS]",
    ),
    Command(
        "lens",
        "lens",
        "Operate the optional LiteLLM Lens profile.",
        "secrets|status|smoke [OPTIONS]",
    ),
    Command(
        "docs",
        "build_docs",
        "Preview, build, and stage the documentation site.",
        "build|serve|site|stage|versions|verify-private|human-status|human-stamp [OPTIONS]",
    ),
    Command(
        "release",
        "release",
        "Cut a release in a fixed order (docs/development-workflow.md).",
        "prepare|tag|verify-changelog [OPTIONS]",
    ),
    # Rarely used.
    Command(
        "coding-router-compare",
        "compare_coding_router_classifiers",
        "Compare claude-router classifiers on a labelled prompt set.",
        "--prompts FILE [OPTIONS]",
    ),
    Command(
        "migrate-layout",
        None,
        "Move runtime state left at the repository root into var/.",
        "",
        "Move runtime state left at the repository root by releases before\n"
        "var/ (logs, backups, upgrade-state, security-*) into var/. Stop\n"
        "node-exporter and image-security-monitor first, and reinstall the\n"
        "security schedule timer afterwards if one is installed.",
    ),
)
BY_NAME = {command.name: command for command in COMMANDS}
GROUP_NAMES = {group.name for group in GROUPS}
# Old command name -> command it now names.
ALIASES = {alias: command.name for command in COMMANDS for alias in command.aliases}

# Old script path (relative to scripts/) -> command it forwards to.
LEGACY_SCRIPTS: dict[str, str] = {
    "game-day-preflight.py": "check game-day",
    "monitor-image-vulnerabilities.py": "security scan",
    "generate-image-sbom.py": "security sbom",
    "install-image-security-schedule.py": "security schedule",
    "run-image-security-scheduler.py": "security run-scheduler",
    "backup-databases.py": "db backup",
    "restore-databases.py": "db restore",
    "check-litellm-upgrade-compatibility.py": "upgrade check",
    "prepare-litellm-upgrade.py": "upgrade prepare",
    "verify-litellm-upgrade.py": "upgrade verify",
    "rollback-litellm-upgrade.py": "upgrade rollback",
    "lens.py": "lens",
    "check-gateway-modules.py": "check gateway-modules",
    "verify-pgvector.py": "check pgvector",
    "verify-semantic-cache.py": "check semantic-cache",
    "compare-coding-router-classifiers.py": "coding-router-compare",
    "fetch-dashboards.py": "generate dashboards",
    "build-gpu-host-ca-bundle.py": "generate gpu-ca-bundle",
    "build-docs.py": "docs",
    "release.py": "release",
}


def forward(legacy_name: str) -> None:
    """Run the command an old script path stands for.

    With uv available, re-execute scripts/maintenance.py, whose uv shebang
    provides the locked environment. Without uv (a CI image that installs
    PyYAML from its distribution), run it in this interpreter.
    """
    command = LEGACY_SCRIPTS[legacy_name]
    maintenance = SCRIPTS_DIR / "maintenance.py"
    arguments = [*command.split(), *sys.argv[1:]]
    if shutil.which("uv") and os.environ.get(FORWARDED_ENV) != "1":
        os.environ[FORWARDED_ENV] = "1"
        os.execv(str(maintenance), [str(maintenance), *arguments])
    sys.path.insert(0, str(SCRIPTS_DIR))
    sys.argv = [str(maintenance), *arguments]
    import maintenance as dispatcher  # noqa: PLC0415 - imported after the path is set

    dispatcher.entry()
