# Validate and roll back a LiteLLM image upgrade

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

[← Back to the README](../README.md#documentation). Run all commands from the repository root.

An image upgrade runs in four steps: check the candidate image, capture a
rollback point, upgrade and verify, and roll back if verification fails. Each
step is a `./scripts/maintenance.py upgrade` command with its own validation,
confirmation flags, and exit codes;
[Maintenance runtime](maintenance-runtime.md) describes the entry point and
lists every command.

## Before you start

- **Keep capability activation separate.** Image upgrades and capability
  activation are separate rollout steps. Before evaluating which
  development-only capabilities can move to production, review the versioned
  [development-to-production capability promotion register](dev-to-prod-promotion-register.md).
  For each new stable LiteLLM candidate, use the repository-owned
  [release-delta prompt](prompts/create-dev-to-prod-delta.md) to create a
  separate evidence-based delta.
- **Run `./scripts/maintenance.py doctor`.** It also enforces the dated
  runtime policy in `security/runtime-lifecycle.toml`. When a runtime review is
  due, complete the
  [runtime lifecycle upgrade](image-security.md#runtime-lifecycle-upgrades) in
  the same tested rollout; do not postpone it by changing only the review
  date.
- **Move old runtime state.** A checkout deployed before runtime state moved
  to `var/` must first run `./scripts/maintenance.py migrate-layout`, because
  `doctor` fails while the old folders at the repository root hold data;
  follow
  [Moving runtime state to var/](maintenance-runtime.md#moving-runtime-state-to-var).

## 1. Check the candidate image

Use an immutable candidate reference containing both a tag and digest. Run the
compatibility check before editing `docker-compose.yml`; `--pull` is required
only when the candidate is not already present locally:

```bash
CANDIDATE_IMAGE='ghcr.io/berriai/litellm-database:<version>@sha256:<digest>'

./scripts/maintenance.py upgrade check \
  --candidate-image "$CANDIDATE_IMAGE" \
  --pull
```

To run this check and [step 2](#2-capture-a-rollback-point) as one fail-fast
command, use `upgrade preflight` instead:

```bash
./scripts/maintenance.py upgrade preflight \
  --candidate-image "$CANDIDATE_IMAGE" \
  --pull
```

### What the compatibility check does

The compatibility check never reads `.env`, connects to the stack databases,
or changes running services. It performs static configuration checks, confirms
that the candidate image provides a launcher the gateway start commands use,
and runs the candidate's own configuration validator in network-isolated,
read-only, capability-dropped containers with placeholder credentials.

The validator starts the way the gateways do, through
`litellm/modules/prepare_runtime_config.py`, so it checks the generated runtime
config rather than the raw YAML. It makes `lens` resolve to an unreachable
loopback address, so the launcher adds Lens tracing: the fullest config a
gateway can run. Every other start only removes settings from it. The check
fails if the launcher does not report Lens as enabled.

## 2. Capture a rollback point

Immediately before changing the image digest, capture the deployed images,
configuration checksums, and a fresh database backup:

```bash
./scripts/maintenance.py upgrade prepare
```

The resulting private state is stored under ignored `var/upgrade-state/`. Do not
edit or move its files independently: the rollback command validates their
checksums and configuration drift. `--skip-backup` is available only when an
image-only rollback is sufficient and the database schema cannot become
incompatible.

## 3. Upgrade and verify

Update both LiteLLM image references in `docker-compose.yml` to the tested
digest, recreate the proxies, then run the complete regression suite:

```bash
./scripts/maintenance.py upgrade verify
```

List or select checks when diagnosing a failure:

```bash
./scripts/maintenance.py upgrade verify --list
./scripts/maintenance.py upgrade verify --only compose-health,prod-auth,logs
```

### What the regression suite checks

The suite checks Compose health and exposure, authentication, prod/dev
isolation, vLLM embeddings, vLLM Semantic Router routing, pgvector, Presidio
behavior, SearXNG, Xberg MCP extraction, Xberg MCP access, Prometheus
targets, the Grafana data sources, Loki log delivery, and gateway spans
reaching Loki through Alloy. `xberg-access` creates two production keys that
expire after 15 minutes, one with the `xberg` MCP grant and one without, and
deletes them when it ends. It calls every Xberg tool on `/xberg/mcp`, checks
that Traefik strips the Open WebUI identity headers and that a call on the
internal network records the forwarded user, and, with `VERIFY_CHAT_MODEL`,
runs a chat that calls an Xberg tool. A
missing optional prerequisite is reported as `SKIP`; once a prerequisite is
present, a failed assertion makes the command exit nonzero.

## Roll back

Rollback uses the state captured in
[step 2](#2-capture-a-rollback-point) and requires `--confirm-rollback`.

### Roll back the images only

If the prior image can read the current schema, roll back images only:

```bash
./scripts/maintenance.py upgrade rollback \
  --confirm-rollback \
  --mode image-only
```

### Roll back the images and the database

If the upgrade migrated the database incompatibly, restore the pre-upgrade
backup and images together:

```bash
./scripts/maintenance.py upgrade rollback \
  --confirm-rollback \
  --mode restore-db
```

### What rollback guarantees

Rollback refuses configuration drift by default, uses an exclusive lock,
validates immutable image references and state checksums, stops application
services before database restoration, checks proxy liveliness afterward, and
writes a private report. It leaves application services stopped when database
restoration fails.

### The rollback image override

The runtime rollback writes the validated image override to the ignored
`docker-compose.override.yml` file, which Docker Compose loads automatically.
The override remains active across ordinary `docker compose up` and maintenance
commands until the pinned image in `docker-compose.yml` is deliberately updated
and the override is removed. A copy is also retained with the rollback report.
