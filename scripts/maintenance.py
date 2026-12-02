#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml==6.0.3"]
# ///
"""Central maintenance command dispatcher."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from maintenance_common import (
    LOG,
    ROOT,
    SCRIPTS_DIR,
    compose,
    env_file_is_present,
    fail,
    require_docker,
    run,
    run_main,
    run_python_script,
    stack_env_exports,
)
from maintenance_contracts import (
    load_compose_config,
    rendered_supply_chain_failures,
    validate_compose_contracts,
    validate_repository_contracts,
)
import xberg_allowlist as xberg_allowlist_module

USAGE = """Usage: scripts/maintenance.py COMMAND [OPTIONS]

Central maintenance entry point for the LiteLLM stack.

Commands:
  doctor
      Validate required scripts, Python syntax, Docker Compose, and both profiles.

  up [--profile NAME]... [UP_OPTIONS]
      Run doctor, then start the stack with `docker compose up`. Each
      --profile is passed to Compose; every other option goes to `up`
      unchanged, for example: up --profile prod -d --wait

  status
      Show all Compose containers and their current state.

  stack-env
      Print STACK_DOMAIN and every public *_HOST resolved from .env and
      .env.optional as shell exports, for example:
      eval "$(./scripts/maintenance.py stack-env)"

  game-day-preflight [--env-file FILE] [--optional-env-file FILE]
      Validate all Compose profiles and the static safety contracts required
      before executing the operations game-day drills.

  security-scan [--all | --services LIST] [--enforce] [--project NAME]
      Scan running image digests with pinned Trivy, correlate CISA KEV, retain
      private reports, and publish aggregate node-exporter textfile metrics.

  sbom [--all | --services LIST] [--refresh] [--project NAME]
      Generate private CycloneDX SBOMs and licence evidence for new running
      image digests (registry and locally built), plus a stack-level SBOM that
      links them. Existing digests are reused unless --refresh is given.

  security-schedule install|uninstall|status [OPTIONS]
      Manage the Linux systemd timer for the nightly scan. Installation and
      removal require root; the scanner itself runs as a non-root account.

  backup
      Run the logical database backup. Partial backups are published for
      recovery but exit nonzero and never trigger retention pruning.
      Configure BACKUP_DIR and BACKUP_RETENTION_DAYS through the environment.

  restore --confirm-restore BACKUP_DIRECTORY
      Restore a complete or partial backup into stopped application services.
      The explicit confirmation is enforced by restore-databases.py.

  upgrade-check --candidate-image IMAGE_REF [--pull]
      Validate an immutable candidate image without touching live services.

  upgrade-prepare [--skip-backup] [--services LIST]
      Capture current image/config rollback state and, by default, a database
      backup immediately before changing the pinned LiteLLM image.

  pre-upgrade --candidate-image IMAGE_REF [--pull] [--skip-backup]
              [--services LIST]
      Run upgrade-check and then upgrade-prepare as one fail-fast workflow.

  upgrade-verify [--only LIST | --skip LIST | --list]
      Run the post-upgrade regression suite.

  post-upgrade [--only LIST | --skip LIST]
      Alias for upgrade-verify, intended for the deployment runbook.

  rollback --confirm-rollback --mode image-only|restore-db [OPTIONS]
      Run the validated rollback workflow. All confirmation, state, backup,
      drift, and service-selection options are delegated unchanged.

  xberg-allowlist render|check|apply
      Manage Xberg's outbound policy (denylist or allowlist mode) from the
      single source security/xberg-destinations.toml. render rewrites the SSRF
      policy, resolver, and Squid files from it; check fails when they differ;
      apply renders, then recreates the running xberg-dns, xberg-egress-proxy,
      and xberg containers, which read their configuration only at startup.

  xberg-denylist update|status
      update downloads the [[deny_list]] lists (adult content and computer
      gaming by default) over HTTPS, validates every entry, writes them to
      security/xberg-denylists/, and restarts a running xberg-dns. Run it
      before the first start in denylist mode and regularly afterwards.
      status shows the lists in use.

  lens secrets|status|smoke [OPTIONS]
      Operate the optional LiteLLM Lens profile: generate missing secrets,
      check Lens and the gateway connection, or send and read back one trace.

  help
      Show this help text.
"""

SCRIPTS = (
    "maintenance.py", "game-day-preflight.py", "backup-databases.py",
    "restore-databases.py", "verify-pgvector.py",
    "check-litellm-upgrade-compatibility.py", "prepare-litellm-upgrade.py",
    "verify-litellm-upgrade.py", "rollback-litellm-upgrade.py",
    "monitor-image-vulnerabilities.py", "generate-image-sbom.py",
    "install-image-security-schedule.py",
    "run-image-security-scheduler.py", "lens.py",
    "compare-coding-router-classifiers.py",
)


def usage(stream: object = sys.stdout) -> None:
    print(USAGE, file=stream, end="")


def usage_error(message: str) -> None:
    LOG.error(f"ERROR: {message}\n")
    usage(sys.stderr)
    raise SystemExit(2)


def require_script(name: str) -> Path:
    path = SCRIPTS_DIR / name
    if not path.is_file() or path.is_symlink():
        fail(f"required script is missing or unsafe: scripts/{name}")
    if not os.access(path, os.X_OK):
        fail(f"required script is not executable: scripts/{name}")
    return path


def invoke(script: str, arguments: list[str]) -> None:
    path = require_script(script)
    result = run_python_script(path, arguments, cwd=Path.cwd())
    if result.returncode:
        raise SystemExit(result.returncode)


def invoke_with_current_python(script: str, arguments: list[str]) -> None:
    path = require_script(script)
    result = run([sys.executable, path, *arguments], check=False)
    if result.returncode:
        raise SystemExit(result.returncode)


def doctor() -> None:
    require_docker()
    for script in SCRIPTS:
        path = require_script(script)
        try:
            compile(path.read_text(encoding="utf-8"), str(path), "exec")
        except SyntaxError:
            fail(f"scripts/{script} has invalid Python syntax")
        LOG.info(f"PASS: scripts/{script} is executable and has valid Python syntax")
    prometheus_key = SCRIPTS_DIR.parent / "litellm" / "secrets" / "litellm-master-key"
    if not prometheus_key.is_file() or prometheus_key.is_symlink():
        fail("litellm/secrets/litellm-master-key is missing or unsafe")
    if prometheus_key.stat().st_mode & 0o077:
        fail("litellm/secrets/litellm-master-key must not be accessible to group or other users")
    LOG.info("PASS: Prometheus credential source exists with private permissions")
    env_file = ROOT / ".env"
    if not env_file_is_present(env_file):
        fail(f"environment file is missing: {env_file}; copy .env.example to .env and set its values")
    config = load_compose_config(env_file)
    failures = [
        *validate_compose_contracts(config),
        *validate_repository_contracts(),
        *rendered_supply_chain_failures(config),
    ]
    if failures:
        fail("game-day safety contracts failed:\n- " + "\n- ".join(failures))
    LOG.info("PASS: all Compose profiles and game-day safety contracts are valid")


def split_up_arguments(arguments: list[str]) -> tuple[list[str], list[str]]:
    """Return (Compose global options, `up` options) for the up command."""
    profiles: list[str] = []
    options: list[str] = []
    index = 0
    while index < len(arguments):
        arg = arguments[index]
        if arg == "--profile":
            if index + 1 >= len(arguments) or not arguments[index + 1] or arguments[index + 1].startswith("-"):
                usage_error("--profile requires a profile name")
            profiles.extend(("--profile", arguments[index + 1]))
            index += 2
            continue
        if arg.startswith("--profile="):
            name = arg.partition("=")[2]
            if not name:
                usage_error("--profile requires a profile name")
            profiles.extend(("--profile", name))
        elif arg in {"--env-file", "-f", "--file", "--project-directory"} or arg.startswith(
            ("--env-file=", "--file=", "--project-directory=")
        ):
            # doctor validates .env and .env.optional; starting with other
            # files would deploy something it never checked.
            usage_error(f"up does not accept {arg.partition('=')[0]}; doctor validates only .env and .env.optional")
        else:
            options.append(arg)
        index += 1
    return profiles, options


def require_xberg_denylists() -> None:
    """In denylist mode, Xberg's resolver needs the downloaded lists to start."""
    try:
        policy = xberg_allowlist_module.load_policy(ROOT)
    except xberg_allowlist_module.DestinationError as error:
        fail(f"Xberg destinations are invalid: {error}")
    if policy.mode != "denylist":
        return
    if xberg_allowlist_module.list_zone_status(ROOT) is None:
        fail(
            "Xberg runs in denylist mode but its deny lists are not downloaded; "
            "run `python3 scripts/maintenance.py xberg-denylist update` first"
        )


def up(arguments: list[str]) -> None:
    profiles, options = split_up_arguments(arguments)
    doctor()
    if any(name in {"prod", "dev"} for name in profiles[1::2]):
        require_xberg_denylists()
    LOG.info("\n== Starting the stack ==")
    result = compose([*profiles, "up", *options], check=False)
    if result.returncode:
        raise SystemExit(result.returncode)


def pre_upgrade(arguments: list[str]) -> None:
    candidate = ""
    pull = False
    skip_backup = False
    services = ""
    index = 0
    while index < len(arguments):
        arg = arguments[index]
        if arg == "--candidate-image":
            if index + 1 >= len(arguments) or not arguments[index + 1]:
                usage_error("--candidate-image requires a non-empty value")
            candidate = arguments[index + 1]
            index += 2
        elif arg.startswith("--candidate-image="):
            candidate = arg.partition("=")[2]
            if not candidate:
                usage_error("--candidate-image requires a non-empty value")
            index += 1
        elif arg == "--pull":
            pull = True
            index += 1
        elif arg == "--skip-backup":
            skip_backup = True
            index += 1
        elif arg == "--services":
            if index + 1 >= len(arguments) or not arguments[index + 1]:
                usage_error("--services requires a non-empty value")
            services = arguments[index + 1]
            index += 2
        else:
            usage_error(f"unsupported pre-upgrade option: {arg}")
    if not candidate:
        usage_error("pre-upgrade requires --candidate-image")
    LOG.info("== Candidate compatibility ==")
    invoke("check-litellm-upgrade-compatibility.py",
           ["--candidate-image", candidate, *(["--pull"] if pull else [])])
    LOG.info("\n== Rollback-point preparation ==")
    invoke("prepare-litellm-upgrade.py",
           [*(["--skip-backup"] if skip_backup else []), *(["--services", services] if services else [])])


def xberg_allowlist(arguments: list[str]) -> None:
    if len(arguments) != 1 or arguments[0] not in {"render", "check", "apply"}:
        usage_error("xberg-allowlist requires exactly one of: render, check, apply")
    action = arguments[0]
    if action == "check":
        failures = xberg_allowlist_module.drift_failures(ROOT)
        if failures:
            fail("\n".join(failures))
        LOG.info("PASS: Xberg allowlists match security/xberg-destinations.toml")
        return
    try:
        changed = xberg_allowlist_module.write_rendered(ROOT)
    except xberg_allowlist_module.DestinationError as error:
        fail(f"Xberg destinations are invalid: {error}")
    for relative in changed:
        LOG.info(f"Rendered {relative}")
    if not changed:
        LOG.info("PASS: Xberg allowlists were already up to date")
    if action == "render":
        return
    require_docker()
    running = compose(["ps", "--services", "--status", "running"], capture_output=True)
    assert isinstance(running.stdout, str)
    active = set(running.stdout.splitlines())
    services = [name for name in xberg_allowlist_module.SANDBOX_SERVICES if name in active]
    if not services:
        LOG.info("No Xberg sandbox service is running; the next start uses the new allowlists")
        return
    # A changed bind-mounted file does not change the Compose model, so a plain
    # `up -d` would keep the old containers and their startup-time config.
    compose(["up", "-d", "--no-deps", "--force-recreate", "--wait", "--wait-timeout", "150", *services])
    LOG.info("PASS: recreated " + ", ".join(services) + " with the new Xberg allowlists")


def xberg_denylist(arguments: list[str]) -> None:
    if len(arguments) != 1 or arguments[0] not in {"update", "status"}:
        usage_error("xberg-denylist requires exactly one of: update, status")
    try:
        policy = xberg_allowlist_module.load_policy(ROOT)
    except xberg_allowlist_module.DestinationError as error:
        fail(f"Xberg destinations are invalid: {error}")
    if arguments[0] == "status":
        status = xberg_allowlist_module.list_zone_status(ROOT)
        LOG.info(f"Xberg egress mode: {policy.mode}")
        if status is None:
            LOG.info("WARNING: no deny lists are downloaded; run `xberg-denylist update`")
            return
        LOG.info(f"Deny lists built {status.get('generated')}: {status.get('entries')} names")
        for item in status.get("lists", []):
            LOG.info(
                f"  {item.get('name')} ({item.get('category')}, {item.get('licence')}): "
                f"{item.get('entries')} entries, {item.get('rejected')} rejected"
            )
        return
    LOG.info("Downloading Xberg deny lists: " + ", ".join(item.name for item in policy.deny_lists))
    try:
        zone, manifest = xberg_allowlist_module.build_list_zone(policy)
        xberg_allowlist_module.write_list_zone(ROOT, zone, manifest)
    except xberg_allowlist_module.DestinationError as error:
        fail(f"Xberg deny lists were not updated; the previous lists stay in use: {error}")
    for item in manifest["lists"]:
        LOG.info(
            f"PASS: {item['name']} ({item['category']}, {item['licence']}): "
            f"{item['entries']} entries, {item['rejected']} rejected"
        )
    LOG.info(f"PASS: wrote {manifest['entries']} denied names to {xberg_allowlist_module.DENYLIST_ZONE}")
    if policy.mode != "denylist":
        LOG.info("Xberg runs in allowlist mode; the lists take effect in denylist mode")
        return
    require_docker()
    running = compose(["ps", "--services", "--status", "running"], capture_output=True)
    assert isinstance(running.stdout, str)
    if "xberg-dns" not in set(running.stdout.splitlines()):
        LOG.info("xberg-dns is not running; the next start uses the new lists")
        return
    compose(["restart", "xberg-dns"])
    LOG.info("PASS: restarted xberg-dns with the new deny lists")


def main() -> None:
    args = sys.argv[1:]
    command = args.pop(0) if args else "help"
    if command in {"help", "-h", "--help"}:
        if args:
            usage_error("help accepts no additional arguments")
        usage()
    elif command == "doctor":
        if args:
            usage_error("doctor accepts no additional arguments")
        doctor()
    elif command == "up":
        up(args)
    elif command == "status":
        if args:
            usage_error("status accepts no additional arguments")
        require_docker()
        compose(["ps", "--all"])
    elif command == "stack-env":
        if args:
            usage_error("stack-env accepts no additional arguments")
        sys.stdout.write(stack_env_exports())
    elif command == "game-day-preflight":
        invoke("game-day-preflight.py", args)
    elif command == "security-scan":
        invoke("monitor-image-vulnerabilities.py", args)
    elif command == "sbom":
        invoke("generate-image-sbom.py", args)
    elif command == "security-schedule":
        invoke_with_current_python("install-image-security-schedule.py", args)
    elif command == "backup":
        if args:
            usage_error("backup accepts no command-line arguments")
        invoke("backup-databases.py", [])
    elif command == "restore":
        invoke("restore-databases.py", args)
    elif command == "upgrade-check":
        invoke("check-litellm-upgrade-compatibility.py", args)
    elif command == "upgrade-prepare":
        invoke("prepare-litellm-upgrade.py", args)
    elif command == "pre-upgrade":
        pre_upgrade(args)
    elif command in {"upgrade-verify", "post-upgrade"}:
        invoke("verify-litellm-upgrade.py", args)
    elif command == "rollback":
        invoke("rollback-litellm-upgrade.py", args)
    elif command == "lens":
        invoke("lens.py", args)
    elif command == "xberg-allowlist":
        xberg_allowlist(args)
    elif command == "xberg-denylist":
        xberg_denylist(args)
    else:
        usage_error(f"unknown command: {command}")


if __name__ == "__main__":
    run_main(main)
