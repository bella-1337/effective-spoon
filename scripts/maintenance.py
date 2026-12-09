#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml==6.0.3", "truststore==0.10.5"]
# ///
"""The one entry point for the stack's maintenance tools.

Each tool is a module in scripts/commands/ and runs as a subcommand here, in
this script's locked uv environment (scripts/maintenance.py.lock). The old
scripts/<name>.py paths forward here.
"""

from __future__ import annotations

import importlib
import json
import os
import sys
from pathlib import Path

from maintenance_common import (
    LOG,
    ROOT,
    SCRIPTS_DIR,
    compose,
    compose_capture,
    env_file_is_present,
    fail,
    require_docker,
    run_main,
    run_python_script,
    legacy_runtime_dirs,
    runtime_dir,
    service_is_running,
    stack_env_exports,
)
from maintenance_contracts import (
    load_compose_config,
    rendered_supply_chain_failures,
    validate_compose_contracts,
    validate_repository_contracts,
)
import xberg_allowlist as xberg_allowlist_module
from commands import BY_NAME, COMMANDS, LEGACY_SCRIPTS

USAGE = """Usage: scripts/maintenance.py COMMAND [OPTIONS]

Central maintenance entry point for the LiteLLM stack.

Commands:
  doctor
      Validate required scripts, Python syntax, Docker Compose, and both profiles.

  up [--profile NAME]... [UP_OPTIONS]
      Run doctor, then start the stack with `docker compose up`. Each
      --profile is passed to Compose; every other option goes to `up`
      unchanged, for example: up --profile prod -d --wait

  stop [STOP_OPTIONS]
      Stop every container of the stack, whichever profiles started it,
      without removing anything. Start again with `up`.

  down [DOWN_OPTIONS]
      Remove every container and network of the stack, whichever profiles
      started it. Named data volumes stay unless you pass --volumes, which
      deletes all of the stack's data.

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
      The explicit confirmation is enforced by the restore tool itself.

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

  security-scheduler [--all | --services LIST] [--enforce] [--project NAME]
      Run the scan and SBOM jobs on their schedule; the image-security
      monitor container runs this. The scope and --project apply to both
      jobs, --enforce to the scan only.

  gateway-modules [--pull]
      Import litellm/modules and resolve every configured modules.* reference
      in both pinned gateway images.

  verify-pgvector | verify-semantic-cache
      Check the development vector store or semantic cache end to end.

  coding-router-compare [OPTIONS]
      Compare claude-router classifiers on a labelled prompt set.

  fetch-dashboards
      Fetch the pinned upstream Grafana dashboards.

  gpu-host-ca-bundle [OPTIONS]
      Build the CA bundle the gateways trust for the remote GPU host.

  docs build|serve|site|stage|versions|verify-private|human-status|human-stamp [OPTIONS]
      Preview, build, and stage the documentation site.

  release prepare|tag|verify-changelog [OPTIONS]
      Cut a release in a fixed order (docs/development-workflow.md).

  migrate-layout
      Move runtime state left at the repository root by releases before
      var/ (logs, backups, upgrade-state, security-*) into var/. Stop
      node-exporter and image-security-monitor first, and reinstall the
      security-schedule timer afterwards if one is installed.

  help
      Show this help text. `COMMAND --help` shows a tool's own options.
"""

# The entry point and the old paths, which must stay executable; the command
# modules only need to compile.
SCRIPTS = ("maintenance.py", *LEGACY_SCRIPTS)


def usage(stream: object = sys.stdout) -> None:
    print(USAGE, file=stream, end="")


# The commands main() implements itself; the tools in scripts/commands/ parse
# their own options, --help included.
BUILTIN_COMMANDS = (
    "doctor",
    "up",
    "stop",
    "down",
    "status",
    "stack-env",
    "pre-upgrade",
    "xberg-allowlist",
    "xberg-denylist",
    "migrate-layout",
)
COMPOSE_PASSTHROUGH = {"up", "stop", "down"}


def command_help(command: str) -> str:
    """The USAGE entry for one built-in command, as that command's help."""
    for block in USAGE.partition("Commands:\n")[2].split("\n\n"):
        lines = block.strip("\n").splitlines()
        if not lines or lines[0].split()[0] != command:
            continue
        synopsis = [lines[0].strip()]
        rest = lines[1:]
        # A synopsis continues on lines indented past the description.
        while rest and rest[0].startswith("       "):
            synopsis.append(rest.pop(0).strip())
        text = f"Usage: scripts/maintenance.py {' '.join(synopsis)}\n\n"
        text += "\n".join(line.strip() for line in rest) + "\n"
        if command in COMPOSE_PASSTHROUGH:
            text += f"\nRun `docker compose {command} --help` for the Compose options it passes on.\n"
        return text
    raise KeyError(command)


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


def invoke(command: str, arguments: list[str]) -> None:
    """Run another subcommand in its own process, as one workflow step."""
    result = run_python_script(require_script("maintenance.py"), [command, *arguments], cwd=Path.cwd())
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
    for command in sorted({command.module for command in COMMANDS}):
        path = SCRIPTS_DIR / "commands" / f"{command}.py"
        if not path.is_file() or path.is_symlink():
            fail(f"command module is missing or unsafe: scripts/commands/{command}.py")
        try:
            compile(path.read_text(encoding="utf-8"), str(path), "exec")
        except SyntaxError:
            fail(f"scripts/commands/{command}.py has invalid Python syntax")
    LOG.info(f"PASS: all {len(COMMANDS)} subcommands have a valid command module")
    pending = legacy_runtime_dirs(ROOT)
    if pending:
        fail(
            "runtime state is still at the repository root ("
            + ", ".join(f"{name}/" for name in pending)
            + "); run ./scripts/maintenance.py migrate-layout to move it into var/"
        )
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


# Services that bind-mount runtime folders; they must be stopped while the
# folders move, then recreated to mount the new paths.
RUNTIME_MOUNTING_SERVICES = ("node-exporter", "image-security-monitor")
INSTALLED_SCAN_UNIT = Path("/etc/systemd/system/litellm-stack-image-security.service")


def migrate_layout(arguments: list[str]) -> None:
    if arguments:
        usage_error("migrate-layout accepts no arguments")
    pending = legacy_runtime_dirs(ROOT)
    if not pending:
        LOG.info("PASS: runtime state is already under var/")
        return
    require_docker()
    running = [service for service in RUNTIME_MOUNTING_SERVICES if service_is_running(service)]
    if running:
        fail(
            "stop the services that mount the runtime folders first: docker compose stop "
            + " ".join(running)
        )
    conflicts: list[str] = []
    for name in pending:
        new = runtime_dir(name)
        conflicts += [
            f"var/{name}/{entry.name}"
            for entry in (ROOT / name).iterdir()
            if entry.name != ".gitkeep" and (new / entry.name).exists()
        ]
    if conflicts:
        fail("both locations hold the same entries; move them by hand: " + ", ".join(sorted(conflicts)))
    for name in pending:
        old, new = ROOT / name, runtime_dir(name)
        new.mkdir(parents=True, exist_ok=True)
        for entry in old.iterdir():
            if entry.name == ".gitkeep":
                entry.unlink()
            else:
                entry.rename(new / entry.name)
        old.rmdir()
        LOG.info(f"Moved {name}/ to var/{name}/")
    if INSTALLED_SCAN_UNIT.is_file() and f"{ROOT}/security-" in INSTALLED_SCAN_UNIT.read_text(encoding="utf-8"):
        LOG.warning(
            "WARNING: the installed image-security timer still names the old folders; reinstall it: "
            "sudo ./scripts/maintenance.py security-schedule install"
        )
    LOG.info("NEXT: docker compose up -d " + " ".join(RUNTIME_MOUNTING_SERVICES) + " (with their profiles) to mount var/")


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


def parse_ps_json(output: str) -> list[dict[str, object]]:
    """`docker compose ps --format json`: one object per line, or one array."""
    text = output.strip()
    if not text:
        return []
    if text.startswith("["):
        rows = json.loads(text)
    else:
        rows = [json.loads(line) for line in text.splitlines() if line.strip()]
    return [row for row in rows if isinstance(row, dict)]


def only_finished_jobs_stopped(profiles: list[str]) -> list[str] | None:
    """The one-shot jobs that ended `up --wait`, or None if anything failed.

    `docker compose up --wait` fails when a container exits, even a one-shot
    job that finished successfully and that no service waits on, such as the
    demo-data seeders. Every other container must be running and, when it has
    a health check, healthy.
    """
    rows = parse_ps_json(compose_capture([*profiles, "ps", "--all", "--format", "json"], check=False))
    finished: list[str] = []
    for row in rows:
        state, health = str(row.get("State", "")), str(row.get("Health", ""))
        if state == "running" and health in {"", "healthy"}:
            continue
        if state == "exited" and str(row.get("ExitCode", "")) == "0":
            finished.append(str(row.get("Service", "")))
            continue
        return None
    return finished if rows else None


def up(arguments: list[str]) -> None:
    profiles, options = split_up_arguments(arguments)
    doctor()
    if any(name in {"prod", "dev"} for name in profiles[1::2]):
        require_xberg_denylists()
    LOG.info("\n== Starting the stack ==")
    result = compose([*profiles, "up", *options], check=False)
    if result.returncode:
        waited = any(option == "--wait" or option.startswith("--wait=") for option in options)
        finished = only_finished_jobs_stopped(profiles) if waited else None
        if finished is None:
            raise SystemExit(result.returncode)
        LOG.info("PASS: every service is running and healthy; finished one-shot jobs: " + ", ".join(sorted(finished)))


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
    invoke("upgrade-check", ["--candidate-image", candidate, *(["--pull"] if pull else [])])
    LOG.info("\n== Rollback-point preparation ==")
    invoke("upgrade-prepare",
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


def all_profiles() -> list[str]:
    """Compose options that enable every profile the stack defines."""
    names = compose_capture(["config", "--profiles"]).split()
    return [option for name in names for option in ("--profile", name)]


def stop_or_down(action: str, arguments: list[str]) -> None:
    """Run `stop` or `down` for every profile, with .env and .env.optional.

    Plain `docker compose stop` or `down` acts only on the profiles named on
    its command line and reads only .env, so containers of optional profiles
    are left behind and interpolation of their settings can fail.
    """
    for arg in arguments:
        name = arg.partition("=")[0]
        if name in {"--profile", "--env-file", "-f", "--file", "--project-directory"}:
            usage_error(f"{action} does not accept {name}; it acts on every profile with .env and .env.optional")
    require_docker()
    if action == "down" and any(arg in {"-v", "--volumes"} for arg in arguments):
        LOG.warning("WARNING: --volumes deletes every named data volume of the stack")
    result = compose([*all_profiles(), action, *arguments], check=False)
    if result.returncode:
        raise SystemExit(result.returncode)


def main() -> None:
    args = sys.argv[1:]
    command = args.pop(0) if args else "help"
    if command in {"help", "-h", "--help"}:
        if args:
            usage_error("help accepts no additional arguments")
        usage()
    elif command in BUILTIN_COMMANDS and any(arg in {"-h", "--help"} for arg in args):
        # Before anything else runs: `up --help` must not run doctor or Compose.
        sys.stdout.write(command_help(command))
    elif command == "doctor":
        if args:
            usage_error("doctor accepts no additional arguments")
        doctor()
    elif command == "up":
        up(args)
    elif command in {"stop", "down"}:
        stop_or_down(command, args)
    elif command == "status":
        if args:
            usage_error("status accepts no additional arguments")
        require_docker()
        compose(["ps", "--all"])
    elif command == "stack-env":
        if args:
            usage_error("stack-env accepts no additional arguments")
        sys.stdout.write(stack_env_exports())
    elif command == "pre-upgrade":
        pre_upgrade(args)
    elif command == "xberg-allowlist":
        xberg_allowlist(args)
    elif command == "xberg-denylist":
        xberg_denylist(args)
    elif command == "migrate-layout":
        migrate_layout(args)
    else:
        usage_error(f"unknown command: {command}")


def run_command(name: str, arguments: list[str]) -> None:
    """Run one tool from scripts/commands/ in this process.

    The tool sees `maintenance.py NAME` as its program name and its own
    options as sys.argv[1:], and logs to logs/<module>.log.
    """
    module = importlib.import_module(f"commands.{BY_NAME[name].module}")
    sys.argv = [f"{sys.argv[0]} {name}", *arguments]

    def tool() -> None:
        result = module.main()
        if isinstance(result, int) and result:
            raise SystemExit(result)

    run_main(tool, script=module.__file__)


def entry() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else "help"
    if command in BY_NAME:
        run_command(command, sys.argv[2:])
    else:
        run_main(main)


if __name__ == "__main__":
    entry()
