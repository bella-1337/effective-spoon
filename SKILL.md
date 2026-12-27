---
name: litellm-stack-maintenance
description: Maintain, troubleshoot, validate, and safely upgrade this Docker Compose LiteLLM, Prometheus, Grafana, Loki, and Grafana Alloy stack with its optional LiteLLM Lens and Open WebUI profiles.
---

# LiteLLM Stack Maintenance

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

Use this skill for any change to the stack's Compose services, LiteLLM
configuration, observability, TLS, runtime profiles, or dependency images.

## Guardrails

1. Read [ARCHITECTURE.md](ARCHITECTURE.md) and the affected Compose,
   service, and Grafana configuration before editing.
2. Preserve the `prod` and `dev` profiles, their separate databases, and the
   `postgres-init` one-shot dependency unless the task explicitly retires one.
3. Never commit `.env`, the Prometheus master-key file, or `mkcert` private
   material. Test archives must use placeholders, not live credentials.
4. Keep Alloy collection (`alloy`, which ships to Loki) limited to the
   stack's own Compose project on shared Docker hosts.
5. Keep Prometheus, Grafana, Loki, and the core `alloy` as the default
   observability set, with the gateways' OTLP spans going through `alloy` to
   Loki. Grafana is the dashboard UI, and `grafana/alerting/` holds the only
   alert rules.
6. <span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span> Keep Open WebUI inside the optional `openwebui` profile on `litellm-prod`.
   Every header a gateway config trusts for identity
   (`user_header_mappings`, `user_header_name`) must be removed from public
   requests by Traefik's `edge-strip-identity-headers` middleware.
7. <span class="profile profile-lens">lens</span> Keep LiteLLM Lens inside the optional `lens` profile, its ClickHouse alone on
   the internal `lens-storage` network, and both gateways starting through
   `prepare_runtime_config.py`, which enables the Lens connection only while
   Lens runs. Never give a gateway a hard dependency on Lens.
8. Do not remove services, exporters, databases, datasources, or volumes just
   because they have no recent activity. Trace their consumers first.
9. Keep the stack region-locked. Never list a cloud provider model in
   `litellm/config.*.yaml` (base or profile) or hard-code a provider credential: cloud models come
   only from the environment through `litellm/modules/sovereign_models.py`,
   which locks them to `DATA_SOVEREIGNTY_REGION`. Add a region or provider
   location only to `REGION_POLICIES`, after confirming that location in the
   provider's residency documentation, and keep
   [data-sovereignty.md](docs/data-sovereignty.md) in step.
10. For every feature request, first check how
   [BerriAI Inference Stack](https://github.com/BerriAI/inference-stack) does
   the same thing. Then present that approach, or say that it has none, with
   any better fit for this stack and a recommendation, and ask the user which
   approach to implement. Do not implement before the user chooses. Follow
   [Reference stack](docs/reference-inference-stack.md#feature-requests).

## Change Workflow

### 1. Assess impact

Map the change across these surfaces:

- `docker-compose.yml`, its included `compose.optional.yml`, and
  `compose.gateway.yml`, the shared `litellm-gateway` service that both
  gateways extend (a gateway sets only image, profile, config file, database,
  trace name, host, routes, and its own extra settings);
- `litellm/config.base.yaml`, the settings both gateways share, and the
  profile layers `litellm/config.prod.yaml` and `litellm/config.dev.yaml`,
  which extend it (`x-extends`) with only what differs; a shared setting goes
  in the base, never in both profile files;
- `litellm/prometheus.yml`;
- Grafana datasources, dashboard JSON, and `grafana/alerting/` (the single
  source of alert rules, which Grafana loads);
- `loki/config.yml` and `alloy/config.alloy` (`alloy`: container logs and
  OTLP spans to Loki);
- `.env.example`, `.env.optional.example`, `.gitignore`, `README.md`, and the
  guides under `docs/`;
- `gpu-host/` (the separate remote Strands Decider stack: `compose.yml`,
  `deploy.py`, the `decider/` image build and its locked requirements, and its
  Nginx configuration), whose image, package, and model pins the licence
  register must also cover;
- <span class="profile profile-dev">dev</span> <span class="profile profile-bge-m3">bge-m3</span> the optional on-host BGE-M3 (`bge-m3` profile in `compose.optional.yml`),
  whose TEI image and model revision the licence register must also cover;
- the Mermaid diagram sources in `diagrams/*.mmd`;
- the [visual guides](docs/visual-guides/maintaining.md#when-you-add-a-feature)
  when a change adds a service, profile, or request path, or changes what an end
  user sees or should watch out for;
- the dev-only guides in `docs/dev/` when a change affects only the `dev`
  profile or its sub-profiles; production guides stay free of dev-only
  content ([Dev environment pages](docs/documentation-site.md#dev-environment-pages));
- `mkdocs.yml` `nav:` when a Markdown file is added, moved, or removed, so the
  [documentation site](docs/documentation-site.md) strict build keeps passing;
- the reader version in `docs-site/human/` of a changed core guide (only the
  pages in `WITH_READER_VERSION` in `scripts/commands/build_docs.py` have one), stamped
  with `./scripts/maintenance.py docs human-stamp`,
  as described in
  [Reader versions](docs/documentation-site.md#reader-versions-and-copy-for-llm);
- <span class="profile profile-docs">docs</span> the optional `docs` profile (`docs-site/Dockerfile` and its
  `Dockerfile.dockerignore` allowlist), when the documentation build starts
  reading a new script or file type.

For every proposed removal, identify:

- its direct consumer;
- its persistent data volume or database;
- its Prometheus job, Grafana datasource, dashboard, alert rule, or Loki log
  label dependency;
- the validation that proves it is safe.

### 2. Implement coherently

Use stable, explicit configuration and update all connected surfaces.

Place a new core service in the matching section of `docker-compose.yml` and a
new optional service under its profile in `compose.optional.yml`. Give every
long-running service a resource tier (`deploy: *resources-...`). When editing a
shared fragment (`x-default-logging`, `x-own-image-labels`, `x-resources-*`),
change both files identically. Scripts that inspect service settings must
read the rendered model (`docker compose config --format json`); only
source-level contracts, such as hard-coded hostname fallbacks and fragment
sync, read the file text.

Repository contracts live in `scripts/stack_contracts/`, one module per area
(`compose`, `supply_chain`, `public_surface`, `operations`, `observability`,
`edge`, `gateway`); `scripts/maintenance_contracts.py` runs them all and
re-exports their names. A contract reads YAML through `scripts/stack_yaml.py`
and checks the parsed data, never the YAML text with a regular expression.
Add a new check to the module for its area.

An optional gateway integration belongs in `INTEGRATIONS` in
`litellm/modules/prepare_runtime_config.py` (see `gateway_features.py`), with
a `LITELLM_<NAME>` switch; never add another ad hoc service lookup to the
launcher. A development feature bundle belongs in a capability module under
`litellm/modules/capabilities/`, named after its dev-to-prod register entry
and listed in the profile config's `x-capabilities`.

A maintenance tool is a module in `scripts/commands/`, listed in `COMMANDS` in
`scripts/commands/__init__.py`, and runs as a subcommand of
`./scripts/maintenance.py`; document the subcommand, never a new
`scripts/<name>.py` path. Declare a new dependency only in the inline metadata
of `scripts/maintenance.py` and relock `scripts/maintenance.py.lock`. Runtime
state a tool writes goes under `var/` (`runtime_dir()` in
`scripts/maintenance_common.py`).

The exception is `tools/`: standalone scripts that configure client machines,
not the stack. They run with plain `python3` and the standard library, and
report on stderr. `tools/claude_code_managed_settings.py` is the only one; its
router names must match `ROUTERS` in `litellm/modules/sovereign_models.py`.

Maintenance tools report through `LOG` from `scripts/maintenance_common.py`,
not `print()`, so their output reaches both the console and the private
`var/logs/<module>.log` file; keep the existing `PASS:`/`WARNING:`/`ERROR:`/`FAIL:`
message prefixes. Help text and machine-readable output stay on stdout.

Example: changing a Presidio endpoint requires all of the following:

```yaml
# compose.gateway.yml, read by the presidio-pii guardrail and Xberg indexing
PRESIDIO_ANONYMIZER_API_BASE: http://presidio-anonymizer:3000

# Prometheus blackbox target
- http://presidio-anonymizer:3000/health
```

Do not probe `/` for Presidio: the health endpoint is `/health`.

### 3. Update the diagrams

Every change that adds, removes, renames, or reconnects a service, network,
profile, data store, external dependency, or flow step must update the
affected Mermaid sources in `diagrams/*.mmd` in the same change. Clients and
external services stay in their own subgraphs outside the stack. Use standard
Mermaid syntax; the documentation site draws the sources on
`diagrams/README.md`, where a new diagram also needs a section. Preview with:

```sh
./scripts/maintenance.py docs serve
```

See [diagrams/README.md](diagrams/README.md#updating-diagrams).

### 4. Validate static configuration

Run:

```sh
docker compose --env-file .env --env-file .env.optional \
  --profile prod --profile dev --profile lens \
  --profile openwebui --profile bge-m3 --profile docs --profile security \
  --profile agents --profile browser config --quiet
uv run --no-project --with-requirements scripts/requirements.txt python3 -m unittest discover -s scripts/tests
jq empty grafana/dashboards/litellm-stack/litellm-stack.json
jq empty grafana/dashboards/litellm-cost/litellm-cost.json
jq empty grafana/openwebui-dashboards/openwebui.json
jq empty grafana/openwebui-dashboards/openwebui-spend.json
```

Validate changed YAML with an installed YAML parser when available. When
Markdown files or `mkdocs.yml` change, also run the strict documentation build:

```sh
./scripts/maintenance.py docs build
```

### 5. Deploy and validate runtime behavior

Apply the smallest affected service set when possible:

```sh
docker compose up -d --force-recreate <affected-services>
```

For cross-stack changes:

```sh
./scripts/maintenance.py up --profile prod --profile dev -d --wait --wait-timeout 150
```

Use `./scripts/maintenance.py up`, `stop`, and `down` for whole-stack
lifecycle: they load `.env` and `.env.optional`, `up` runs `doctor` first and
accepts finished one-shot jobs under `--wait` (plain Compose reports the
`dev` demo-data seeder as a failure), and `stop` and `down` cover every
profile.

Verify public routes and active metrics targets:

```sh
eval "$(python3 scripts/maintenance.py env)"  # hostnames from .env
curl --fail "https://$LITELLM_PROD_HOST/health/liveliness"
curl --fail "https://$LITELLM_DEV_HOST/health/liveliness"
curl --fail "https://$GRAFANA_HOST/api/health"
docker compose exec -T prometheus wget -qO- \
  'http://localhost:9090/api/v1/targets?state=active'
```

### 6. Validate observability

Run the observability checks of the regression suite:

```sh
./scripts/maintenance.py upgrade verify --only observability,logs
```

In Grafana Explore, query Loki for a service's logs and for the gateways'
spans, which `alloy` writes as one log line per span:

```logql
{compose_project="litellm-stack", compose_service="litellm-prod"}
{job="traces"}
```

The gateways print `Traces: Loki through alloy` at start.

Do not interpret an empty panel or a quiet log stream as a broken pipeline
without checking active targets, Grafana alert state, and the workload
state.

## Upgrades

1. Pin or change one image family at a time. Update its row in
   [docs/component-versions.md](docs/component-versions.md) and
   [docs/third-party-licences.md](docs/third-party-licences.md) in the same
   change.
2. Read release notes for config-schema, metric-name, and database-migration
   changes.
3. Back up `pg-data`, `prometheus-data`, `grafana-data`, and `loki-data`,
   and, with the Lens profile, `lens-clickhouse-data`, before a destructive
   upgrade.
4. Upgrade in this order when dependencies require it:
   PostgreSQL compatibility, LiteLLM, Prometheus/Alloy/Loki/Grafana,
   Traefik/exporters.
5. Re-run the static and runtime validation steps above.
6. Open the Grafana dashboards in a browser. Confirm dashboard datasource
   requests do not return errors; `No data` is acceptable only when the
   corresponding workload has produced no telemetry.

## Known Constraints

- `mkcert` is local/private TLS only; do not use it for a public deployment.
- The LiteLLM metrics scrape uses a secret file, not a committed metric token.
- Failed unknown-model requests appear in `LiteLLM_SpendLogs` with
  `status = 'failure'`; `LiteLLM_ErrorLogs` can remain empty.
- Prometheus retains historical series after a target changes. Use active target
  health, not historical time series, to assess current configuration.
- Grafana Alloy is the supported Docker log collector. Keep its discovery rules
  scoped to the stack's Compose project.
