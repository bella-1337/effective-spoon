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
from typing import Callable

from maintenance_common import (
    LOG,
    ROOT,
    SCRIPTS_DIR,
    compose,
    compose_capture,
    env_file_is_present,
    env_or_dotenv,
    fail,
    require_docker,
    run_main,
    run_python_script,
    legacy_runtime_dirs,
    runtime_dir,
    service_is_running,
    stack_env_exports,
    unset_secret_variables,
)
from maintenance_contracts import (
    load_compose_config,
    rendered_observability_failures,
    rendered_supply_chain_failures,
    validate_compose_contracts,
    validate_repository_contracts,
)
import xberg_allowlist as xberg_allowlist_module
from commands import ALIASES, BY_NAME, COMMANDS, GROUP_NAMES, GROUPS, LEGACY_SCRIPTS, Command

HELP_FLAGS = {"-h", "--help"}
PROGRAM = "scripts/maintenance.py"
# Built-in commands that pass their other options to Compose.
COMPOSE_PASSTHROUGH = {"up", "stop", "down"}

# The entry point and the old paths, which must stay executable; the command
# modules only need to compile.
SCRIPTS = ("maintenance.py", *LEGACY_SCRIPTS)


def entry_lines(command: Command) -> list[str]:
    return [f"  {' '.join(filter(None, (command.name, command.synopsis)))}", f"      {command.summary}"]


def main_help() -> str:
    lines = [
        f"Usage: {PROGRAM} COMMAND [OPTIONS]",
        f"       {PROGRAM} GROUP ACTION [OPTIONS]",
        "",
        "Central maintenance entry point for the LiteLLM stack.",
        "",
        "Commands:",
    ]
    for command in COMMANDS:
        if command.group is None:
            lines += entry_lines(command)
    for group in GROUPS:
        lines += ["", f"{group.name}: {group.summary}"]
        for command in COMMANDS:
            if command.group == group.name:
                lines += entry_lines(command)
    lines += [
        "",
        "`COMMAND --help`, `GROUP --help`, or `help GROUP` shows more. The names",
        "commands had before they were grouped (backup, upgrade-check, ...) still work.",
        "",
    ]
    return "\n".join(lines)


def group_help(name: str) -> str:
    group = next(group for group in GROUPS if group.name == name)
    lines = [f"Usage: {PROGRAM} {name} ACTION [OPTIONS]", "", group.summary, "", "Actions:"]
    for command in COMMANDS:
        if command.group == name:
            lines += entry_lines(command)
    lines += ["", f"`{name} ACTION --help` shows an action's own options.", ""]
    return "\n".join(lines)


def command_help(command: Command) -> str:
    """The help of a built-in command; a tool prints its own."""
    text = f"Usage: {PROGRAM} {' '.join(filter(None, (command.name, command.synopsis)))}\n\n"
    text += (command.description or command.summary) + "\n"
    if command.name in COMPOSE_PASSTHROUGH:
        text += f"\nRun `docker compose {command.name} --help` for the Compose options it passes on.\n"
    return text


def usage(stream: object = sys.stdout) -> None:
    print(main_help(), file=stream, end="")


def usage_error(message: str, help_text: str | None = None) -> None:
    LOG.error(f"ERROR: {message}\n")
    print(help_text or main_help(), file=sys.stderr, end="")
    raise SystemExit(2)


def resolve(arguments: list[str]) -> tuple[Command | None, str | None, list[str]]:
    """Return (command, group, remaining arguments) for a command line.

    The group is set, and the command None, when the arguments name a group
    but none of its actions. An old command name resolves to the command it
    now names.
    """
    if not arguments:
        return None, None, []
    first, rest = arguments[0], arguments[1:]
    if first in GROUP_NAMES:
        if rest and f"{first} {rest[0]}" in BY_NAME:
            return BY_NAME[f"{first} {rest[0]}"], None, rest[1:]
        return None, first, rest
    command = BY_NAME.get(ALIASES.get(first, first))
    if command is None or (command.group is not None and first not in ALIASES):
        return None, None, arguments
    return command, None, rest


def require_script(name: str) -> Path:
    path = SCRIPTS_DIR / name
    if not path.is_file() or path.is_symlink():
        fail(f"required script is missing or unsafe: scripts/{name}")
    if not os.access(path, os.X_OK):
        fail(f"required script is not executable: scripts/{name}")
    return path


def invoke(command: str, arguments: list[str]) -> None:
    """Run another command in its own process, as one workflow step."""
    result = run_python_script(require_script("maintenance.py"), [*command.split(), *arguments], cwd=Path.cwd())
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
    tools = sorted({command.module for command in COMMANDS if command.module})
    for command in tools:
        path = SCRIPTS_DIR / "commands" / f"{command}.py"
        if not path.is_file() or path.is_symlink():
            fail(f"command module is missing or unsafe: scripts/commands/{command}.py")
        try:
            compile(path.read_text(encoding="utf-8"), str(path), "exec")
        except SyntaxError:
            fail(f"scripts/commands/{command}.py has invalid Python syntax")
    LOG.info(f"PASS: all {len(tools)} tool commands have a valid command module")
    pending = legacy_runtime_dirs(ROOT)
    if pending:
        fail(
            "runtime state is still at the repository root ("
            + ", ".join(f"{name}/" for name in pending)
            + "); run ./scripts/maintenance.py migrate-layout to move it into var/"
        )
    prometheus_key = SCRIPTS_DIR.parent / "litellm" / "secrets" / "litellm-master-key"
    if prometheus_key.is_file():
        LOG.warning(
            "WARNING: litellm/secrets/litellm-master-key is a plaintext copy of the master key that this release "
            "no longer reads; delete it unless you may roll back to an older release"
        )
    env_file = ROOT / ".env"
    if not env_file_is_present(env_file):
        fail(f"environment file is missing: {env_file}; copy .env.example to .env and set its values")
    config = load_compose_config(env_file)
    unset = unset_secret_variables(config)
    if unset:
        fail("add these lines from the .env examples, empty if unused: " + ", ".join(f"{name}=" for name in unset))
    failures = [
        *validate_compose_contracts(config),
        *validate_repository_contracts(),
        *rendered_supply_chain_failures(config),
        *rendered_observability_failures(config),
    ]
    if failures:
        fail("game-day safety contracts failed:\n- " + "\n- ".join(failures))
    LOG.info("PASS: all Compose profiles and game-day safety contracts are valid")
    from commands.build_docs import gateway_branding_drift

    drift = gateway_branding_drift(env_or_dotenv("BRAND_COMPANY_NAME", ""), env_or_dotenv("BRAND_ASSETS_DIR", ""))
    for difference in drift:
        LOG.warning(
            f"WARNING: {difference}; the documentation site (Pages and the docs image) "
            "keeps the committed branding, so the gateways and the site differ"
        )
    if not drift:
        LOG.info("PASS: the gateways and the documentation site carry the same brand")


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
            "sudo ./scripts/maintenance.py security schedule install"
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
            "run `./scripts/maintenance.py xberg denylist update` first"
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
            usage_error(f"unsupported upgrade preflight option: {arg}")
    if not candidate:
        usage_error("upgrade preflight requires --candidate-image")
    LOG.info("== Candidate compatibility ==")
    invoke("upgrade check", ["--candidate-image", candidate, *(["--pull"] if pull else [])])
    LOG.info("\n== Rollback-point preparation ==")
    invoke("upgrade prepare",
           [*(["--skip-backup"] if skip_backup else []), *(["--services", services] if services else [])])


def xberg_policy(arguments: list[str]) -> None:
    if len(arguments) != 1 or arguments[0] not in {"render", "check", "apply"}:
        usage_error("xberg policy requires exactly one of: render, check, apply")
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
        usage_error("xberg denylist requires exactly one of: update, status")
    try:
        policy = xberg_allowlist_module.load_policy(ROOT)
    except xberg_allowlist_module.DestinationError as error:
        fail(f"Xberg destinations are invalid: {error}")
    if arguments[0] == "status":
        status = xberg_allowlist_module.list_zone_status(ROOT)
        LOG.info(f"Xberg egress mode: {policy.mode}")
        if status is None:
            LOG.info("WARNING: no deny lists are downloaded; run `xberg denylist update`")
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


def no_arguments(name: str, action: Callable[[], None]) -> Callable[[list[str]], None]:
    def run(arguments: list[str]) -> None:
        if arguments:
            usage_error(f"{name} accepts no additional arguments")
        action()

    return run


def status() -> None:
    require_docker()
    compose(["ps", "--all"])


BUILTINS: dict[str, Callable[[list[str]], None]] = {
    "up": up,
    "stop": lambda arguments: stop_or_down("stop", arguments),
    "down": lambda arguments: stop_or_down("down", arguments),
    "status": no_arguments("status", status),
    "doctor": no_arguments("doctor", doctor),
    "env": no_arguments("env", lambda: sys.stdout.write(stack_env_exports())),
    "upgrade preflight": pre_upgrade,
    "xberg policy": xberg_policy,
    "xberg denylist": xberg_denylist,
    "migrate-layout": migrate_layout,
}


def show_help(topic: list[str]) -> None:
    """`help`, `help GROUP`, or `help COMMAND` for a built-in command."""
    if not topic:
        usage()
        return
    command, group, rest = resolve(topic)
    if group is not None and not rest:
        sys.stdout.write(group_help(group))
    elif command is not None and command.module is None and not rest:
        sys.stdout.write(command_help(command))
    else:
        usage_error(f"no help for: {' '.join(topic)}")


def main() -> None:
    args = sys.argv[1:]
    if not args or args[0] == "help" or args[0] in HELP_FLAGS:
        show_help(args[1:])
        return
    command, group, rest = resolve(args)
    if group is not None:
        if not rest or rest[0] in HELP_FLAGS:
            sys.stdout.write(group_help(group))
            return
        usage_error(f"unknown {group} action: {rest[0]}", group_help(group))
    if command is None:
        usage_error(f"unknown command: {args[0]}")
    assert command is not None
    if any(arg in HELP_FLAGS for arg in rest):
        # Before anything else runs: `up --help` must not run doctor or Compose.
        sys.stdout.write(command_help(command))
        return
    BUILTINS[command.name](rest)


def run_command(name: str, arguments: list[str]) -> None:
    """Run one tool from scripts/commands/ in this process.

    The tool sees `maintenance.py NAME` as its program name and its own
    options as sys.argv[1:], and logs to var/logs/<module>.log.
    """
    module = importlib.import_module(f"commands.{BY_NAME[name].module}")
    sys.argv = [f"{sys.argv[0]} {name}", *arguments]

    def tool() -> None:
        result = module.main()
        if isinstance(result, int) and result:
            raise SystemExit(result)

    run_main(tool, script=module.__file__)


def entry() -> None:
    args = sys.argv[1:]
    if len(args) > 1 and args[0] == "help":
        # `help TOOL` is the tool's own --help.
        command, _, rest = resolve(args[1:])
        if command is not None and command.module and not rest:
            run_command(command.name, ["--help"])
            return
    command, _, rest = resolve(args)
    if command is not None and command.module:
        run_command(command.name, rest)
    else:
        run_main(main)


if __name__ == "__main__":
    entry()
