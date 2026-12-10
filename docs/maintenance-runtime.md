# Maintenance runtime

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

[← Back to the README](../README.md#documentation). Run all commands from the repository root.

Every maintenance tool runs through one entry point, `./scripts/maintenance.py`,
an executable [uv script](https://docs.astral.sh/uv/guides/scripts/). Install
`uv` using one of its
[documented installation methods](https://docs.astral.sh/uv/getting-started/installation/)
and make sure `uv` is on `PATH`:

```sh
uv --version
./scripts/maintenance.py help
```

Each tool is a command. Lifecycle commands sit at the top level, for example
`./scripts/maintenance.py up` or `./scripts/maintenance.py docs build`; the
rest are grouped by area as `GROUP ACTION`:

| Group | Actions |
| --- | --- |
| `db` | `backup`, `restore` |
| `upgrade` | `check`, `prepare`, `preflight`, `verify`, `rollback` |
| `security` | `scan`, `sbom`, `schedule`, `run-scheduler` |
| `xberg` | `policy`, `denylist` |
| `check` | `game-day`, `gateway-modules`, `pgvector`, `semantic-cache` |
| `generate` | `dashboards`, `gpu-ca-bundle` |

`./scripts/maintenance.py GROUP --help` lists a group's actions, and
`COMMAND --help` or `GROUP ACTION --help` shows a command's own options. The
tools live in `scripts/commands/`, one Python module per tool, and `COMMANDS`
in `scripts/commands/__init__.py` lists every command with its module. `up`,
`stop`, `down`, `status`, `doctor`, `env`, `upgrade preflight`, `xberg policy`,
`xberg denylist`, and `migrate-layout` are implemented in
`scripts/maintenance.py` itself.

The names commands had before they were grouped, such as `backup`,
`upgrade-check`, `post-upgrade`, `security-scan`, `xberg-allowlist`, and
`stack-env`, still run the same command with the same options, because
installed timers, CI jobs, and runbooks in released bundles call them. Help
does not list them; `aliases` in `COMMANDS` records each one. Use the grouped
names in new runbooks and schedules.

`scripts/maintenance.py` has a `uv run --script` shebang and PEP 723 inline
metadata, so it needs neither an activated virtual environment nor a separately
managed system Python. Its metadata declares the dependencies of every tool
once: `pyyaml==6.0.3`, because the repository contracts parse YAML
(`scripts/stack_yaml.py`), and `truststore==0.10.5`, so the HTTPS verification
tools validate certificates against the operating system's native trust store,
including mkcert roots installed there. The command modules declare no
dependencies of their own. The full upgrade suite also locates the standard or
`CAROOT`-configured mkcert root with Python for roots installed only in an
NSS/user store. One lock file, `scripts/maintenance.py.lock`, records the exact
resolution. `uv` enforces the declared Python version and can acquire a
matching interpreter when one is not installed.

The old per-tool paths, such as `scripts/backup-databases.py`, are shims that
forward to their command with the same arguments, so installed timers,
cron entries, and runbooks that still call them keep working.
`LEGACY_SCRIPTS` in `scripts/commands/__init__.py` lists them. Use the
grouped commands in new runbooks and schedules.

## Runtime state in var/

The tools keep the state they write in one ignored folder, `var/`, at the
repository root:

| Folder | Written by | Override |
| --- | --- | --- |
| `var/logs/` | Every maintenance command ([Script logs](#script-logs)) | `MAINTENANCE_LOG_DIR` |
| `var/backups/` | `db backup`, `upgrade prepare` | `BACKUP_DIR` |
| `var/upgrade-state/` | `upgrade prepare`, `upgrade rollback` | `UPGRADE_STATE_DIR` |
| `var/security-state/`, `var/security-reports/`, `var/security-metrics/` | `security scan`, `security sbom`, and the image-security monitor | `IMAGE_SECURITY_STATE_DIR`, `IMAGE_SECURITY_REPORT_DIR`, `IMAGE_SECURITY_METRICS_DIR` |

Compose bind-mounts `var/security-metrics/` into node-exporter and the three
`var/security-*` folders into the image-security monitor. The
[environment variable reference](environment-variables.md#maintenance-scripts)
describes the overrides.

### Moving runtime state to var/

A checkout deployed before `var/` keeps these folders at the repository root
(`logs/`, `backups/`, `upgrade-state/`, `security-state/`,
`security-reports/`, `security-metrics/`). `./scripts/maintenance.py doctor`,
and therefore `up`, fails while any of them still holds data. Move them once
after upgrading:

1. Stop the services that mount them:

   ```sh
   docker compose stop node-exporter image-security-monitor
   ```

2. Move the folders into `var/`:

   ```sh
   ./scripts/maintenance.py migrate-layout
   ```

   It refuses while node-exporter or image-security-monitor is running, and
   when an entry exists in both the old and the new folder; move such entries
   by hand, then run it again.
3. Start them again, so they mount the `var/` paths. node-exporter is a core
   service; start the monitor only if you run the `security` profile:

   ```sh
   docker compose up -d node-exporter
   docker compose --env-file .env --env-file .env.optional \
     --profile security up -d image-security-monitor
   ```

4. If the nightly image-security timer is installed, reinstall it, because its
   unit still names the old folders. Run `sudo ./scripts/maintenance.py
   security schedule install` with the same options as the original
   installation, as in
   [Install the nightly Linux host schedule](image-security.md#install-the-nightly-linux-host-schedule).
   The reinstalled unit runs
   `uv run --script scripts/maintenance.py security scan` and then
   `security sbom`.

## Script logs

Every maintenance command writes its output to two streams:

- **Console.** Unchanged: progress and `PASS:`/`NOTE:`/`SKIP:` lines go to
  stdout; `WARNING:`, `ERROR:`, and `FAIL:` lines go to stderr.
- **File.** The same lines, appended to `var/logs/<module>.log` for later
  review. The file is named after the command module, for example
  `var/logs/backup_databases.log` for `db backup`, and `var/logs/maintenance.log`
  for the commands `scripts/maintenance.py` implements itself. Each line starts
  with the local time, the level, and the module name:

  ```text
  2026-11-03 18:40:01 +0100 INFO    [backup_databases] Backing up litellm_prod from postgres...
  2026-11-03 18:40:09 +0100 WARNING [backup_databases] skipping litellm_dev because service postgres is unavailable
  2026-11-03 18:40:12 +0100 ERROR   [restore_databases] staged restore failed for litellm_prod
  ```

  An unexpected crash also records its full traceback there.

Review recent runs with `tail -n 50 var/logs/<module>.log` or search across
them with `grep -h ERROR var/logs/*.log`.

- **Private.** The directory is created `0700` and each file `0600`. The script
  never writes through a symbolic link. The files hold what the console shows:
  hostnames, paths, image digests, and error text, but no credentials. Treat
  them like the backup and upgrade-state directories.
- **Bounded.** Each file rotates at 5 MiB and keeps five old files
  (`<module>.log.1` to `.5`).
- **Under sudo.** A log the script creates while running as root through `sudo`
  belongs to the operator who invoked `sudo`, so later runs without `sudo` keep
  appending to it.
- **Best effort.** When the directory cannot be used, the script prints one
  `WARNING: file logging is disabled for this run` line and continues with
  console output only.
- **Not logged.** Help text and machine-readable output, such as
  `maintenance.py env`, stay on stdout only so callers can parse them.

Set `MAINTENANCE_LOG_DIR` to write the logs elsewhere, or
`MAINTENANCE_FILE_LOGGING=false` to turn file logging off (see the
[environment variable reference](environment-variables.md#maintenance-scripts)).
The scheduled image-security unit writes to `<state>/logs`, because the
repository is read-only for its service account. The `image-security`
container turns file logging off, because its output already reaches the log
collectors. `gpu-host/deploy.py` writes to `gpu-host/state/logs/deploy.log`.

## Why use Python and uv for these scripts?

For this repository, the practical advantages are:

- **Less shell parsing and platform branching.** HTTP, JSON, hashing, paths,
  permissions, temporary directories, timestamps, and retention traversal use
  typed Python APIs instead of pipelines of `curl`, `jq`, `grep`, `find`,
  `sha256sum`, and platform-specific alternatives.
- **Safer process boundaries.** The remaining external boundary is primarily
  Docker Compose. Commands are passed as argument arrays without a shell, which
  avoids quoting ambiguity and prevents command interpolation.
- **One declared runtime.** PEP 723 metadata in `scripts/maintenance.py`
  records the supported Python version and every tool's dependencies in one
  place. According to the uv script documentation, `uv`
  creates managed environments on demand, respects `requires-python`, and keeps
  script dependencies separate from project dependencies.
- **Reproducible growth.** If a future tool needs a third-party package, pin it
  in the inline metadata of `scripts/maintenance.py` and run
  `uv lock --script scripts/maintenance.py` to update
  `scripts/maintenance.py.lock`, instead of relying on whatever happens to be
  installed globally. `pyyaml` and `truststore` are declared this way.
- **Testable orchestration.** Parsing, validation, checksums, retention rules,
  HTTP handling, and workflow selection are regular Python functions rather than
  shell blocks that require process-level fixtures to exercise.

These are maintainability and correctness benefits, not proof that Python is
universally better than shell. A tiny command wrapper may start faster as shell,
and this approach adds `uv` as a host prerequisite. uv publishes substantial
package-management speedups, but these tools install only two small pinned
dependencies, and only when they are not cached.
Their wall-clock time is dominated by Docker, PostgreSQL, and network operations.
The migration therefore claims no meaningful workflow speedup. Its success
criterion is behavioral parity with a smaller dependence on host shell utilities.
