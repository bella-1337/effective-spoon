<!-- human-version-of: OPERATIONS-GAME-DAY.md sha256: 4e3b43dfdfcac1065989390164e93518d45b7f2fc58b897847f3f64eefe4af08 -->

# LiteLLM Operations Game Day

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

Use this runbook to verify that the stack fails predictably and can be
recovered. Run it at least quarterly, and after material changes to
persistence, alerting, observability, or LiteLLM images.

!!! warning "Isolation and maintenance windows"
    - The database restore drill must use an isolated Compose project and
      isolated volumes.
    - The live outage and alert drills intentionally interrupt services.
      Schedule them in an approved maintenance window.

The runbook has seven parts: record the exercise, run a non-disruptive
preflight, then four drills (Lens outage, restore, alert delivery, rollback
persistence), and close out.

## 1. Record the exercise

Before you change anything, record:

- incident commander and observers;
- maintenance-window start and end;
- target recovery time objective and recovery point objective;
- current Git commit and rendered image references;
- the backup selected for restore;
- where screenshots, command output, alert timestamps, and follow-up actions
  will be stored.

!!! warning
    Never copy `.env`, API keys, database passwords, backup contents, or raw
    request payloads into game-day evidence.

## 2. Run the non-disruptive preflight

From the repository root:

```bash
./scripts/maintenance.py check game-day --env-file .env
uv run --no-project --with-requirements scripts/requirements.txt python3 -m unittest discover -s scripts/tests -v
```

The preflight renders every Compose profile and verifies the contracts the
drills need:

- <span class="profile profile-lens">lens</span> optional LiteLLM Lens wiring;
- <span class="profile profile-prod">prod</span> production independence from Lens and Xberg;
- required alert definitions;
- complete-backup freshness metrics;
- rename-aside restore safety; and
- persistent rollback overrides.

Stop if either command fails.

Also confirm that the most recent complete backup is replicated to encrypted,
access-controlled off-host storage, and that its `SHA256SUMS` verifies.

## 3. LiteLLM Lens outage isolation

<span class="profile profile-prod">prod</span> <span class="profile profile-lens">lens</span>

This drill applies only when the optional `lens` profile is enabled. It
proves that the production proxy stays available when Lens is unavailable.
Request traces keep going through Alloy to Loki.

1. Send a known, non-sensitive completion through the production proxy and
   record the response status and latency.
2. Stop only Lens:

   ```bash
   docker compose --env-file .env --env-file .env.optional \
     --profile lens stop lens
   ```

3. Wait two normal request intervals. Then repeat the same production
   completion, and query the LiteLLM liveness endpoint through its normal HTTPS
   route.
4. Confirm the production response succeeds. Confirm the gateway logs Lens
   export failures without request bodies, credentials, or raw PII.
5. Start Lens and wait for health:

   ```bash
   docker compose --env-file .env --env-file .env.optional \
     --profile lens up -d --wait lens
   ```

6. Confirm `./scripts/maintenance.py lens status` reports both gateways
   connected.

A gateway keeps its Lens connection across a Lens restart; it does not need to
be recreated.

Record whether production stayed within its availability and latency targets.

## 4. Backup and restore recovery

!!! warning
    Do not run this drill against production volumes.

1. Create a fresh, isolated checkout or host with a unique Compose project name
   and empty database volumes.
2. Copy one complete timestamped backup directory into that environment. Do not
   copy production secrets; configure separate drill credentials.
3. Start only the database services:

   ```bash
   docker compose up -d --wait postgres vector-postgres
   ```

4. Restore the backup:

   ```bash
   ./scripts/maintenance.py db restore \
     --confirm-restore \
     /path/to/isolated-backup
   ```

5. Confirm the restored databases contain expected schema objects and a
   pre-agreed, non-sensitive canary record.
6. Confirm any prior target was retained as `*_pre_restore_*`.
7. Start the selected LiteLLM profile and execute a completion plus a
   pgvector retrieval. Measure the time from restore start to successful
   checks.
8. After verification, remove only the process-specific safety databases
   created by this drill, and destroy the isolated project volumes.

The exercise fails if any of these happens:

- checksum validation can be bypassed;
- a live database client is allowed during promotion;
- automatic recovery loses the prior target; or
- the measured recovery time exceeds the objective.

## 5. Alert delivery

Coordinate with the notification recipient before you trigger alerts.

1. Confirm these provisioned rules are healthy in Grafana (**Alerting → Alert
   rules**):
   - <span class="profile profile-prod">prod</span> Production LiteLLM is unavailable
   - LiteLLM PostgreSQL is unavailable
   - LiteLLM host disk space is low
   - Complete database backup is stale
   - <span class="profile profile-prod">prod</span> Production provider error rate is high
   - Service is logging errors
2. <span class="profile profile-prod">prod</span> Stop `litellm-prod`, wait beyond the rule's five-minute `for` duration, and
   confirm the production-unavailable notification is delivered:

   ```bash
   docker compose stop litellm-prod
   ```

3. <span class="profile profile-prod">prod</span> Restore production and confirm the alert resolves:

   ```bash
   docker compose --profile prod up -d --wait litellm-prod
   ```

4. Validate the backup-stale rule in a non-production Prometheus and Grafana
   pair: withhold the complete-backup metric beyond its threshold. A partial
   backup must not advance the metric.
5. Review the disk and PostgreSQL rules in Grafana's expression preview.
   Trigger them only in an isolated project; do not fill a production disk or stop the
   production database for this exercise.

Record the pending, firing, delivered, acknowledged, and resolved timestamps.

## 6. Rollback persistence

Use a planned test upgrade, or an isolated project with representative data.

1. Run the documented upgrade preparation, and keep its state directory and
   complete backup.
2. Deploy the candidate image and execute the normal verification checks.
3. Invoke image-only rollback:

   ```bash
   ./scripts/maintenance.py upgrade rollback \
     --confirm-rollback \
     --mode image-only
   ```

4. Confirm `docker-compose.override.yml` exists at the repository root,
   contains `x-litellm-stack-active-rollback: true`, and renders the captured
   prior image:

   ```bash
   docker compose config --images
   ```

5. Run an ordinary `docker compose up -d` without extra `-f` flags, and confirm
   the prior image remains selected after container recreation.
6. If database compatibility is part of the exercise, repeat in the isolated
   project with `--mode restore-db`, and rerun the restore checks from
   section 4.

Do not delete the override until the incident commander approves returning to
the version declared in the main Compose file.

## 7. Closeout

- [ ] Restore every intentionally stopped service and confirm Compose health.
- [ ] Confirm production completions, tracing, metrics, logs, and dashboards.
- [ ] Verify no drill containers, safety databases, temporary overrides, or
  isolated volumes remain.
- [ ] Compare measured recovery and alert times with the objectives.
- [ ] Create tracked follow-up work for every failed or ambiguous check, with
  an owner and due date.
