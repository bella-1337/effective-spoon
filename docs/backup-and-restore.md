# Back up and restore the databases

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

[← Back to the README](../README.md#documentation). Run all commands from the repository root.

`./scripts/maintenance.py db backup` and `db restore` back up and restore the
stack's PostgreSQL databases. Back up on a schedule, keep copies off the host,
and test a restore regularly.

## Take a backup

Run the repository-owned backup command while `postgres` is healthy (on a
[dev host](dev/backups.md), `vector-postgres` too):

```bash
./scripts/maintenance.py db backup
```

It creates PostgreSQL custom-format dumps for `litellm_prod` and
`litellm_dev`, plus `openwebui` with the `openwebui` profile and
`vector_store` on a dev host. It validates that each archive can be read by `pg_restore`, writes SHA-256 checksums, and
atomically publishes the completed directory under `var/backups/`. Backup
directories and files are private to the current operating system user.
Partial backups are removed on failure and are never published as complete.

### What a backup contains

| Database | Backed up when | Recorded as not deployed when |
| --- | --- | --- |
| `litellm_prod`, `litellm_dev` | Always | Never |
| <span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span> `openwebui` | The database exists in the shared `postgres`, which always runs, whether Open WebUI is running or not. If it does not exist but an `openwebui` container does, the backup is partial | The database does not exist and no `openwebui` container was ever created |

A database recorded under `databases_not_deployed` in `metadata.txt` does not
make the backup partial.

The dev-only `vector_store` is covered in
[Back up the dev databases](dev/backups.md).

### When a database is missing or unavailable

If a configured database service is unavailable or a database does not exist,
the script writes a warning, records the reason in `metadata.txt`, and continues
with the next database. A backup containing the remaining resources is still
published and its checksum manifest includes only files that were created, but
the command exits nonzero and does not prune older backups. This prevents a run
of partial backups from aging out the last complete recovery point. The script
fails without publishing an empty backup when no configured database is
available. Errors while dumping or validating an existing database remain fatal
so a corrupt archive is never reported as successful.

### The backup-age metric

After a complete backup, the script atomically publishes
`litellm_backup_last_success_timestamp_seconds` in
`var/security-metrics/litellm_backup.prom`. Node exporter exposes that value to
Prometheus. Partial and failed backups do not advance it, so the provisioned
backup-age alert detects a stale recovery point.

### Checksums are not signatures

`SHA256SUMS` detects accidental corruption but is not a cryptographic signature:
someone able to replace both a dump and its manifest can produce matching new
checksums. Use access-controlled backup storage and add signed manifests through
the organization's backup system when integrity against a malicious writer is
required.

## Choose where backups go and how long they stay

Choose a destination on encrypted storage and change the default 14-day
retention when needed:

```bash
BACKUP_DIR=/secure/litellm-backups \
BACKUP_RETENTION_DAYS=30 \
./scripts/maintenance.py db backup
```

Only directories created by the script with the expected name, metadata,
checksum manifest, and at least one known database dump are eligible for
retention cleanup. A directory containing an unexpected file, subdirectory, or
symbolic link is retained and produces a warning.

Replicate completed backups to access-controlled, encrypted off-host storage
and test restores regularly; a local backup alone does not protect against
host loss.

### Run it daily with cron

For a daily cron job at 02:15 UTC, use absolute repository and `uv` paths.
Find the latter with `command -v uv` in the account that owns the cron job:

```cron
CRON_TZ=UTC
PATH=/usr/local/bin:/usr/bin:/bin
15 2 * * * cd /absolute/path/to/litellm-stack && BACKUP_DIR=/secure/litellm-backups BACKUP_RETENTION_DAYS=30 /absolute/path/to/uv run --script ./scripts/maintenance.py db backup >>/var/log/litellm-backup.log 2>&1
```

With [encrypted secrets](encrypted-secrets.md), the backup also runs `sops`.
`PATH` must include its folder, and the account that owns the job must be able
to use the decryption key.

## What the backup leaves out

The script covers PostgreSQL only:

- <span class="profile profile-lens">lens</span> <span class="profile profile-openwebui">openwebui</span> **Optional profile state.** See
  [Back up and restore](lens.md#back-up-and-restore) in the LiteLLM Lens guide
  for the `lens-clickhouse-data` volume, and
  [Back up and restore](open-webui.md#back-up-and-restore) in the Open WebUI
  guide for its `openwebui-data` volume (uploads and the vector index).
- **Secrets.** The script intentionally does not copy `.env` or TLS private
  keys, nor `secrets.enc.env` and its decryption key. Keep secrets in their
  existing secret-management system.
- **Observability data.** The script does not copy live Grafana, Loki, and
  Prometheus volume files. Use storage-level snapshots designed for those
  volumes if their historical data must be retained.

## Restore into a new instance

To restore into a new instance, copy the complete timestamped backup directory
to the target host, configure its `.env`, and start only the database services:

```bash
docker compose up -d --wait postgres vector-postgres   # vector-postgres only if the backup has vector_store
docker compose --env-file .env --env-file .env.optional --profile openwebui \
  run --rm openwebui-db-init   # only if the backup has openwebui and the host never ran Open WebUI
./scripts/maintenance.py db restore \
  --confirm-restore \
  /secure/litellm-backups/<backup>
```

The confirmation flag is mandatory because each database found in the backup
replaces its current target. After a successful restore, start the application
services and rerun the
[stack verification checks](getting-started.md#8-verify-the-stack).

### Checks before anything changes

The restore script refuses to run while `litellm-prod`, `litellm-dev`,
`litellm-pgvector`, Grafana, the pgvector exporter, or `openwebui` is running.
It rejects symbolic links, unexpected files, unknown databases, malformed
metadata, unsafe checksum entries, and checksum mismatches before changing a
target database.

### How the restore protects the existing data

Full and fault-tolerant partial backups are supported. A database omitted from
the backup metadata is skipped. If a required target database service is
unavailable, the script records that restore as failed, continues with the
remaining databases, and exits nonzero after reporting all failures. Each
archive is restored with a single transaction into a staging database and
checked for restored tables before the existing target is replaced. An archive
error therefore leaves the existing target untouched. Before promotion, an
existing target is renamed to a process-specific `*_pre_restore_*` safety
database rather than dropped. The script terminates stale database sessions and
automatically restores that prior database if promotion or the post-promotion
connection check fails. After a successful application-level verification,
remove the preserved safety database explicitly to reclaim its storage.

### Restore the Open WebUI database

<span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span>

The `openwebui` database belongs to the `openwebui` role, not the PostgreSQL
superuser. The script restores its objects as that role, so Open WebUI can
still read and migrate them, and allows only that role to connect. If the role
does not exist, the script refuses that database; create it by running
`openwebui-db-init` as shown in
[Restore into a new instance](#restore-into-a-new-instance). Start Open WebUI
with the same `OPENWEBUI_SECRET_KEY` as the backed-up instance.

## Test the procedure

Test the procedure in a non-production instance regularly. For the quarterly
failure and recovery exercise, follow
[`OPERATIONS-GAME-DAY.md`](../OPERATIONS-GAME-DAY.md). Its non-disruptive
preflight checks the topology, alert, backup, restore, and rollback contracts
before any live drill begins:

```bash
./scripts/maintenance.py check game-day --env-file .env
```
