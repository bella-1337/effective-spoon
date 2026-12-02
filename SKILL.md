---
name: litellm-stack-maintenance
description: Maintain, troubleshoot, validate, and safely upgrade this Docker Compose LiteLLM, Prometheus, Grafana, Loki, and Grafana Alloy stack with its optional OpenSearch, Langfuse, and LiteLLM Lens profiles.
---

# LiteLLM Stack Maintenance

Use this skill for any change to the stack's Compose services, LiteLLM
configuration, observability, TLS, runtime profiles, or dependency images.

## Guardrails

1. Read [ARCHITECTURE.md](ARCHITECTURE.md) and the affected Compose,
   service, OpenSearch, and Grafana configuration before editing.
2. Preserve the `prod` and `dev` profiles, their separate databases, and the
   `postgres-init` one-shot dependency unless the task explicitly retires one.
3. Never commit `.env`, the Prometheus master-key file, or `mkcert` private
   material. Test archives must use placeholders, not live credentials.
4. Keep Alloy collection (the core `alloy` for Loki and, with the
   `opensearch` profile, `alloy-opensearch`) limited to the stack's own
   Compose project on shared Docker hosts.
5. Keep Prometheus, Grafana, Loki, and the core `alloy` as the default
   observability set, with the gateways' OTLP spans going through `alloy` to
   Loki. Keep OpenSearch, OpenSearch Dashboards, Data Prepper, the bridge, and
   `alloy-opensearch` inside the optional `opensearch` profile, for multi-user
   dashboards; the gateways send their spans to `alloy-opensearch` only while
   it runs, through `prepare_runtime_config.py`, and must never get a hard
   dependency on it. When the profile is used, never disable OpenSearch TLS,
   certificate verification, or the security plugin.
6. Keep LiteLLM Lens inside the optional `lens` profile, its ClickHouse alone on
   the internal `lens-storage` network, and both gateways starting through
   `prepare_runtime_config.py`, which enables the Lens connection only while
   Lens runs. Never give a gateway a hard dependency on Lens.
7. Do not remove services, exporters, databases, datasources, or volumes just
   because they have no recent activity. Trace their consumers first.
8. Keep the stack region-locked. Never list a cloud provider model in
   `litellm/config.*.yaml` (base or profile) or hard-code a provider credential: cloud models come
   only from the environment through `litellm/modules/sovereign_models.py`,
   which locks them to `DATA_SOVEREIGNTY_REGION`. Add a region or provider
   location only to `REGION_POLICIES`, after confirming that location in the
   provider's residency documentation, and keep
   [data-sovereignty.md](docs/data-sovereignty.md) in step.
9. For every feature request, first check how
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
- `opensearch/` (cluster, security, Dashboards, Data Prepper, and the
  `opensearch/tools` setup/bridge package, metric catalog, and saved objects);
- Grafana datasources, dashboard JSON, and `grafana/alerting/` (the single
  source of alert rules: Grafana loads it, and with the `opensearch` profile
  `opensearch-setup` turns it into OpenSearch monitors);
- `loki/config.yml`, `alloy/config.alloy` (core `alloy`: container logs and
  OTLP spans to Loki), and `alloy/opensearch.alloy` (`alloy-opensearch`, in
  the `opensearch` profile: container logs and gateway spans to Data Prepper);
- `.env.example`, `.env.optional.example`, `.gitignore`, `README.md`, and the
  guides under `docs/`;
- `gpu-host/` (the separate remote D3-mini and BGE-M3 stack: `compose.yml`,
  `deploy.py`, and its Nginx configuration), whose image and model pins the
  licence register must also cover;
- the optional on-host D3-mini (`d3` profile in `compose.optional.yml`), whose
  model revision must stay in step with `gpu-host/deploy.py`;
- the Mermaid diagram sources in `diagrams/*.mmd`;
- `mkdocs.yml` `nav:` when a Markdown file is added, moved, or removed, so the
  [documentation site](docs/documentation-site.md) strict build keeps passing;
- the reader version in `docs-site/human/` of every added or changed guide
  (every guide has one, except the pages in `WITHOUT_READER_VERSION` in
  `scripts/build-docs.py`), stamped with `./scripts/build-docs.py human-stamp`,
  as described in
  [Reader versions](docs/documentation-site.md#reader-versions-and-copy-for-llm);
- the optional `docs` profile (`docs-site/Dockerfile` and its
  `Dockerfile.dockerignore` allowlist), when the documentation build starts
  reading a new script or file type.

For every proposed removal, identify:

- its direct consumer;
- its persistent data volume or database;
- its Prometheus job, Grafana datasource, dashboard, alert rule, or Loki log
  label dependency, and, for the `opensearch` profile, its `metrics.yml`
  expression or OpenSearch saved object;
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

Maintenance scripts report through `LOG` from `scripts/maintenance_common.py`,
not `print()`, so their output reaches both the console and the private
`logs/<script>.log` file; keep the existing `PASS:`/`WARNING:`/`ERROR:`/`FAIL:`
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
external services stay in their own boundaries outside the stack. Commit only
the `.mmd` files: the animated HTML is generated, ignored by Git, and rendered
by the documentation build in CI, which fails when a source does not render.
Render locally to check and preview a change:

```sh
./scripts/render-diagrams.py
```

Rendering needs Graphviz (`dot`) and downloads the pinned dashmotion renderer
once (set `DASHMOTION_SKILL_DIR` to a local copy when offline). If Graphviz is
unavailable, commit the Mermaid sources and say that they were not rendered
locally; CI renders them. The syntax and directives are documented in
[diagrams/README.md](diagrams/README.md#updating-diagrams).

### 4. Validate static configuration

Run:

```sh
docker compose --env-file .env --env-file .env.optional \
  --profile prod --profile dev --profile opensearch --profile langfuse --profile lens \
  --profile d3 --profile docs --profile security config --quiet
uv run --no-project --with-requirements scripts/requirements.txt python3 -m unittest discover -s scripts/tests
jq empty grafana/dashboards/litellm-stack/litellm-stack.json
jq empty grafana/dashboards/litellm-cost/litellm-cost.json
```

Validate changed YAML with an installed YAML parser when available. When
Markdown files or `mkdocs.yml` change, also run the strict documentation build:

```sh
./scripts/build-docs.py build
```

### 5. Deploy and validate runtime behavior

Apply the smallest affected service set when possible:

```sh
docker compose up -d --force-recreate <affected-services>
```

For cross-stack changes:

```sh
docker compose --profile prod --profile dev up -d --wait --wait-timeout 150
```

After starting or stopping the `opensearch` profile, recreate both gateways,
because the launcher chooses their trace collector only at start:

```sh
docker compose --env-file .env --env-file .env.optional \
  --profile prod --profile dev up -d --force-recreate litellm-prod litellm-dev
```

Verify public routes and active metrics targets:

```sh
eval "$(python3 scripts/maintenance.py stack-env)"  # hostnames from .env
curl --fail "https://$LITELLM_PROD_HOST/health/liveliness"
curl --fail "https://$LITELLM_DEV_HOST/health/liveliness"
curl --fail "https://$GRAFANA_HOST/api/health"
# With the opensearch profile only:
curl --silent --output /dev/null --write-out '%{http_code}\n' \
  "https://$OPENSEARCH_DASHBOARDS_HOST/api/status"   # expect 401
docker compose exec -T prometheus wget -qO- \
  'http://localhost:9090/api/v1/targets?state=active'
```

### 6. Validate observability

Run the observability checks of the regression suite, adding the OpenSearch
checks while the `opensearch` profile runs:

```sh
./scripts/verify-litellm-upgrade.py --only observability,logs
./scripts/verify-litellm-upgrade.py --only opensearch,opensearch-logs   # opensearch profile
```

In Grafana Explore, query Loki for a service's logs and for the gateways'
spans, which `alloy` writes as one log line per span:

```logql
{compose_project="litellm-stack", compose_service="litellm-prod"}
{job="traces"}
```

The gateways print `Traces: Loki through alloy` at start, or `Traces:
OpenSearch through alloy-opensearch` while the `opensearch` profile runs; in
that case their spans go to OpenSearch only. With the profile, the OpenSearch
Dashboards **Container Logs** dashboard or Discover query
`log.attributes.compose_service:"litellm-prod"` also shows a service's logs.

Do not interpret an empty panel or a quiet log stream as a broken pipeline
without checking active targets, Grafana alert state (and, with the
`opensearch` profile, the `[LiteLLM] ... not reaching OpenSearch` monitors),
and the workload state.

## Upgrades

1. Pin or change one image family at a time. Update its row in
   [docs/component-versions.md](docs/component-versions.md) and
   [docs/third-party-licences.md](docs/third-party-licences.md) in the same
   change.
2. Read release notes for config-schema, metric-name, and database-migration
   changes.
3. Back up `pg-data`, `prometheus-data`, `grafana-data`, and `loki-data`,
   and, with the `opensearch` profile, `opensearch-data` (snapshot), and with
   the Lens profile, `lens-clickhouse-data`, before a destructive upgrade.
   Upgrade OpenSearch and OpenSearch Dashboards together to the same version.
4. Upgrade in this order when dependencies require it:
   PostgreSQL compatibility, LiteLLM, Prometheus/Alloy/Loki/Grafana,
   optional Data Prepper and OpenSearch with Dashboards, Traefik/exporters.
5. Re-run the static and runtime validation steps above.
6. Open the Grafana dashboards (and the OpenSearch dashboards, with the
   `opensearch` profile) in a browser. Confirm dashboard datasource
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
- With the `opensearch` profile, OpenSearch Dashboards index patterns carry
  explicit field lists. When a new
  field must be filterable, add it to the index template in
  `opensearch/tools/litellm_opensearch/setup.py` and re-run
  `opensearch-setup` and `opensearch-dashboards-setup`.
