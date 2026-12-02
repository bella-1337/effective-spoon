<!-- human-version-of: ARCHITECTURE.md sha256: 6bfa7cd18bede9fc87da41dc0539fb521a513747212564f5a46d6b96dda7200a -->

# LiteLLM Stack Architecture

This page describes the parts of the stack and how they connect: networks,
profiles, the request path, storage, and telemetry. Read it before you change
a service, or when you need to know where a request or a log line goes.

## Purpose

This repository deploys the Sovereign LLM Gateway: a Docker Compose-based
LiteLLM platform locked to one data-sovereignty region.

- `DATA_SOVEREIGNTY_REGION` selects the region.
- At startup, only the cloud models named in the environment are wired into
  LiteLLM, each through a provider location inside that region. See
  [Data sovereignty and regional models](docs/data-sovereignty.md).

The stack always provides:

- region-locked, environment-configured models from Amazon Bedrock, Azure
  OpenAI, and Google Vertex AI, with none required;
- locally trusted HTTPS termination;
- separate production and development LiteLLM profiles;
- PII masking through Microsoft Presidio in English, German, and French, with
  optional language and personal-data detection by a local model;
- PostgreSQL-backed LiteLLM state and spend records;
- D3-assisted coding routing, Qdrant-backed semantic caching, and
  pgvector-backed shared RAG;
- Xberg MCP document extraction through an egress proxy and a filtering
  resolver, denying listed sites by default or allowing only listed ones;
- default observability: Prometheus scrapes metrics, Grafana Alloy collects
  container logs and request traces into Loki, and Grafana shows dashboards,
  Explore, and alert rules.

Optional profiles add:

- `langfuse`: Langfuse tracing backed by PostgreSQL, ClickHouse, Redis, and
  MinIO, for LLM-specific tracing workflows beyond the default request traces
  in Loki;
- `lens`: LiteLLM Lens, embedded in the LiteLLM dashboard, for AI review of
  agent traces, backed by its own ClickHouse;
- `d3`: on-host D3-mini on the stack host's NVIDIA GPU, in place of the remote
  GPU host, for `coding-router` decisions;
- `docs`: a documentation site at `DOCS_HOST`
  (`gateway-deployment-docs.${STACK_DOMAIN}`), served by `zensical serve` from
  the deployed revision.

!!! warning
    The bundled `mkcert` configuration is for a trusted local workstation or
    private network. It is not a public Internet TLS solution.

## Topology

Clients connect to Traefik over HTTPS on port 443. Traefik routes them to
LiteLLM or Grafana. The lower half of the diagram shows how metrics, logs, and
traces reach Prometheus and Loki.

```text
                          +--------------------------+
                          | Browser / API client     |
                          +------------+-------------+
                                       | HTTPS :443
                          +------------v-------------+
                          | Traefik (TLS / routing)  |
                          +--+-----------+-----------+
                             |           |
        +--------------------+           |
        |                                |
+-------v-------------+   +--------------v------------+
| LiteLLM prod / dev  |   | Grafana                   |
| profile-selected    |   | dashboards, Explore,      |
|                     |   | alert rules               |
+--+------+------+----+   +----+-------------+--------+
   |      |      |             | PromQL      | LogQL
   |  Presidio   | OTLP   +----v--------+  +-v--------+
   |             | spans  | Prometheus  |  | Loki     |
+--v----------+  |        | (all jobs)  |  +----^-----+
| PostgreSQL  |  |        +----^--------+       |
| prod + dev  |  |             |                |
+-------------+  |   exporters, cAdvisor,  +----+-----------+
                 |   blackbox, /metrics    | Alloy          |
                 +------------------------>| Docker logs,   |
                                           | spans as logs  |
                                           +----------------+
```

Grafana also reads both LiteLLM databases through the read-only `grafana_ro`
PostgreSQL role.

## Network Boundaries

Dedicated Docker networks separate external routing, internal service traffic,
Docker metadata access, image-security monitoring, and untrusted fetch egress.

| Network | Members | Purpose |
| --- | --- | --- |
| `edge` | Traefik, Grafana, optional Langfuse web/MinIO, Lens, and the documentation site, LiteLLM prod/dev | Services reachable through Traefik routes |
| `internal` | Trusted application, data, and observability services, including SearXNG | Databases, telemetry, Presidio, SearXNG (internal-only, reached through LiteLLM), and service-to-service calls |
| `xberg-sandbox` | Xberg, its DNS and egress proxies, LiteLLM prod/dev | Internal-only MCP traffic; Xberg has no direct route to `internal` or the Internet |
| `lens-storage` | Optional Lens and its ClickHouse store | Internal-only trace storage; no other service, including Prometheus, can reach Lens ClickHouse |
| `egress` | Xberg DNS and egress proxies | Internet route available only to the filtering DNS resolver (deny lists by default, or an allowlist) and the HTTPS-only destination-filtering proxy |
| `traefik-monitor` | Traefik and its Docker socket proxy | Read-only Docker routing metadata |
| `alloy-monitor` | Alloy and its Docker socket proxy | Read-only Docker discovery and log metadata |
| `security-monitor` | Image scanner and its Docker socket proxy | Isolated image and container inventory |

What is exposed on the host:

- Only Traefik publishes host ports, `80` and `443`.
- Prometheus, Loki, Alloy, PostgreSQL, exporters, socket proxies, and the
  Xberg egress proxy remain internal-only.
- `lens-preflight` runs without any network.

## Runtime Profiles

Shared services run without a profile, including Prometheus, Loki, Alloy, and
Grafana. Select one or both LiteLLM proxies:

```sh
docker compose --profile prod up -d
docker compose --profile dev up -d
docker compose --profile prod --profile dev up -d
```

Optional profiles take their settings from `.env.optional`. Pass it after
`.env`, for example:

```sh
docker compose --env-file .env --env-file .env.optional \
  --profile prod --profile dev --profile langfuse up -d
```

### How the Compose files are split

The root `docker-compose.yml` includes `compose.optional.yml`. The optional
file owns the services and state of Langfuse, Lens, on-host
D3-mini, the documentation site, and image security.

- The core file groups its services along the request path: edge, LiteLLM,
  guardrails and tools, data stores, the dev model plane, observability.
- The optional file groups its services by profile.
- YAML anchors cannot cross the include boundary. So the logging, image-label,
  and resource-tier fragments are duplicated, and the maintenance contracts
  fail if the copies drift.
- Profiles remain the runtime gate.
- The included module declares the three networks shared across the file
  boundary once, because the parent cannot redeclare Compose include
  resources.
- Optional services load operator values from `.env.optional` when commands
  pass it after `.env`.

| Profile | Proxy | Database | Intended use |
| --- | --- | --- | --- |
| `prod` | `litellm-prod` | `litellm_prod` | Normal proxy configuration with Presidio PII guardrail |
| `dev` | `litellm-dev` | `litellm_dev` | Debug-oriented proxy configuration |
| `langfuse` | Langfuse web/worker, PostgreSQL, ClickHouse, Redis, MinIO | Langfuse-specific stores | Optional LLM trace UI, datasets, prompt management, and evaluations |
| `lens` | `lens`, `lens-clickhouse`, `lens-preflight` | Lens ClickHouse (`lens-clickhouse-data`) | Optional AI review of agent traces, findings, and datasets inside the LiteLLM dashboard; see [LiteLLM Lens](docs/lens.md) |
| `d3` | `d3-mini`, `d3-mini-download`, `d3-mini-preflight` | Model weights (`d3-mini-models`) | Optional D3-mini on this host's NVIDIA GPU, reached by both gateways on the internal `d3-local` network; see [On-host D3-mini](docs/d3-mini-on-host.md) |
| `docs` | `docs` | None; the sources are built into the image | Optional documentation site at `DOCS_HOST`: `zensical serve` on the deployed revision, non-root and read-only on the `edge` network only, behind Traefik's GET/HEAD-only route and `docs-headers` middleware, without sign-in; see [Documentation site](docs/documentation-site.md#serve-the-site-from-the-stack) |
| `security` | Image scanner and read-only Docker socket proxy | Bind-mounted reports and state | Optional scheduled image inventory and vulnerability policy |

`postgres-init` is a required one-shot service, not a redundant one: it creates
the two LiteLLM databases on a fresh PostgreSQL volume. The `grafana-db-init`
job separately creates Grafana's read-only `grafana_ro` role.

### What happens when a proxy starts

Both LiteLLM proxies start through `litellm/modules/prepare_runtime_config.py`.
It does the following:

1. It adds the cloud models named in the environment to the static model list.
   `litellm/modules/sovereign_models.py` builds them, locked to
   `DATA_SOVEREIGNTY_REGION`.
2. It refuses to start the proxy when a configured provider lacks a credential
   or its location falls outside the region.
3. It keeps every optional integration off unless its profile's service
   resolves on the Compose network. This covers:
    - the Langfuse callbacks;
    - the LiteLLM Lens connection. When Lens is not running, it removes the
      `LITELLM_LENS_*` variables from the proxy process.

    An enabled integration with missing credentials fails closed.
4. It refuses a `D3_DECISION_API_BASE` that is not an HTTPS base URL, except
   `http://d3-mini:8000` for the on-host `d3` profile.

## Gateway Configuration

Both LiteLLM gateways are built from one shared definition, so each setting
they share exists in one place:

- `compose.gateway.yml` defines the `litellm-gateway` service. It holds the
  launcher command, the shared mounts and environment, the dependencies, the
  networks, the healthcheck, and the hardening.
    - `litellm-prod` and `litellm-dev` in `docker-compose.yml` extend it. Each
      sets only its image, profile, config file, database, trace name, public
      host, and Traefik routes; dev also adds its feature settings.
    - A contract rejects a gateway that redefines anything else.
- `litellm/config.base.yaml` holds the LiteLLM settings both gateways share:
  module includes, the D3-mini model, the Xberg MCP server, privacy settings,
  key, team, and user defaults, callbacks, and retention.
    - `config.prod.yaml` and `config.dev.yaml` start with
      `x-extends: config.base.yaml` and add only what differs.
    - At start, `prepare_runtime_config.py` merges them with
      `litellm/modules/config_layers.py`. Mappings merge, lists extend, and any
      other value in the profile config replaces the base value.
    - The contracts and the upgrade compatibility check build the same merged
      config.
- Each development feature bundle is a capability module in
  `litellm/modules/capabilities/`: `embeddings`, `semantic-cache`,
  `vector-store`, `mcp-tool-filter`, and `xberg-index`, one per dev-to-prod
  register entry.
    - A module names its register entry, the capabilities it needs, and the
      environment variables it needs, and holds its LiteLLM settings.
    - `config.dev.yaml` lists them in `x-capabilities`; `config.prod.yaml`
      lists none.
    - The gateway refuses to start when a listed capability's variables are
      missing. `LITELLM_DEV_CAPABILITIES` can narrow the dev list for a run,
      but not extend it.
    - Their services carry a capability profile beside `dev`
      (`semantic-cache`, `vector-store`).
- `litellm/modules/gateway_features.py` lists the optional integrations,
  Langfuse and Lens. Each has a switch, `LITELLM_LANGFUSE` or `LITELLM_LENS`:
    - `auto`, the default, enables it while its profile runs when the gateway
      starts;
    - `on` refuses to start the gateway without it;
    - `off` never enables it.
- Adding an integration or a capability means adding an entry or a module;
  the launcher itself does not change.

## Request and PII Flow

1. A client connects to a configured hostname over HTTPS.
2. Traefik selects the matching route: LiteLLM, Grafana, or the optional
   Langfuse, Lens, or documentation route. SearXNG has no route; it is reachable only through LiteLLM's authenticated
   `searxng-search` tool.
3. LiteLLM authenticates API requests with `LITELLM_MASTER_KEY`.
4. Requests for `coding-router` are classified, then routed:
    - The classifier is the authenticated D3-mini Decisions endpoint (on the
      remote GPU host, or on this host with the `d3` profile). With
      `CODING_ROUTER_CLASSIFIER=heuristic`, LiteLLM's local heuristic
      classifies instead.
    - LiteLLM selects a model from the tier's `CODING_ROUTER_*_MODEL` list.
    - If D3-mini fails or times out, LiteLLM scores the request locally.
    - The router exists only when `CODING_ROUTER_DEFAULT_MODEL` is set.
5. The `eu-data-protection` policy runs two guardrails:
    - When `PII_ASSIST_API_BASE` is set, `pii-assist` runs first. It asks the
      local `pii-assist` model for the prompt's language and personal data,
      and masks what it finds. That model is served by your own vLLM server on
      the Docker host or a private network, never a cloud API.
    - `presidio-pii` then calls the Presidio analyzer, in English, German, or
      French, and the anonymizer.
    - With `PII_REVERSIBLE_MASKING=true`, both send numbered tokens such as
      `<PERSON_1>` to the provider instead of placeholders. `pii-restore` then
      puts the request's own values back into the response, after
      `presidio-pii` has masked it.
6. LiteLLM stores request/spend telemetry in its profile-specific PostgreSQL
   database and emits Prometheus metrics.

Presidio uses internal service addresses:

```text
http://presidio-analyzer:3000
http://presidio-anonymizer:3000
```

Keep those addresses aligned with both the LiteLLM configuration and the
Prometheus blackbox `/health` probes.

## Persistence

| Volume | Owner | Contents |
| --- | --- | --- |
| `pg-data` | PostgreSQL | LiteLLM production/development state and spend logs |
| `pgvector-data` | PostgreSQL + pgvector | Development shared knowledge chunks and embeddings |
| Qdrant tmpfs | Qdrant | Ephemeral development semantic-cache entries, capped at 1 GiB |
| `alloy-data` | Alloy | Docker log read positions and queues |
| `grafana-data` | Grafana | Users, sessions, and provisioned dashboard state |
| `prometheus-data` | Prometheus | Metrics time series |
| `prometheus-secrets` | Prometheus | Non-root-readable copy of the LiteLLM metrics credential |
| `loki-data` | Loki | Project-scoped Docker log history and request spans (`job="traces"`) |
| `langfuse-postgres-data` | Langfuse PostgreSQL (optional) | Langfuse relational state |
| `langfuse-clickhouse-data` | ClickHouse (optional) | Langfuse trace and analytics data plus bounded 7/30-day incident diagnostics |
| `langfuse-clickhouse-logs` | ClickHouse (optional) | Warning-or-higher ClickHouse logs, rotated at 100 MB with three files per channel |
| `langfuse-minio-data` | MinIO (optional) | Langfuse events and media objects |
| `langfuse-redis-data` | Redis (optional) | Langfuse queues |
| `lens-clickhouse-data` | Lens ClickHouse (optional) | Lens agent traces, investigations, findings, datasets, sessions, recorded gateway costs, and Keeper coordination state |

### Data on the remote GPU host

The D3-mini model and its cache live on a separate GPU host, deployed by the
separate [`gpu-host/`](gpu-host/README.md) Compose project. They are not part
of this Compose project's persistence.

- That host must expose only authenticated Decisions routes over verified TLS,
  and should firewall access to the LiteLLM host.
- Both LiteLLM containers mount `GPU_HOST_CA_BUNDLE` as `SSL_CERT_FILE`. The
  bundle is the standard public roots plus the GPU host's dedicated mkcert CA,
  so private-PKI trust does not break provider TLS.
  `scripts/build-gpu-host-ca-bundle.py` builds it.

The development BGE-M3 embedding model and its cache live on the same remote
GPU host. Text Embeddings Inference (TEI) serves it from the same `gpu-host/`
project, behind the same TLS proxy.

- TEI's API key guards every compute route.
- Only `litellm-dev` calls it.
- Keep the link on a private network and firewall it to the LiteLLM dev host.

See
[Remote BGE-M3 embeddings](docs/search-extraction-and-caching.md#remote-bge-m3-embeddings).

### PostgreSQL databases

The PostgreSQL default database is `litellm_prod`; `postgres-init` creates
`litellm_dev`. Do not reintroduce an unused default `litellm` database.

## Observability Data Flow

Prometheus, Loki, Grafana Alloy, and Grafana are the default observability set.
They run without a profile. Grafana provisions everything from `grafana/`:

- its data sources: Prometheus, Loki, and the read-only `LiteLLM PG (prod)`
  and `LiteLLM PG (dev)` PostgreSQL sources;
- its dashboards;
- its alert rules.

Grafana is the dashboard UI for metrics, logs, request traces, and alerts.

### Metrics

Prometheus scrapes:

- LiteLLM prod and dev metrics, using the master-key credential file;
- Traefik, PostgreSQL exporter, node exporter, and cAdvisor;
- Blackbox `/health` probes for Presidio and SearXNG;
- with the `lens` profile, a blackbox `/health/ready` probe of Lens (job
  `lens`), discovered through DNS so it disappears with the profile.

Grafana's dashboards query Prometheus directly, and every series stays
queryable in Grafana Explore. Do not remove exporters merely because a panel is
currently empty.

### Request traces

LiteLLM's OpenTelemetry v2 integration exports request, guardrail, model-call,
and database spans:

- They go over OTLP/gRPC to Alloy (`alloy:4317`).
- Alloy turns each span into one log line and writes it to Loki with the label
  `job="traces"`. The line holds the trace ID, span name, duration, status, and
  the `gen_ai.request.model`, `gen_ai.response.model`,
  `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, and
  `http.response.status_code` attributes.
- Request spans carry the `coding-router` decision as `litellm.routing.*`
  attributes.

Search them in Grafana Explore:

```logql
{job="traces"}
```

With the `d3` profile, D3-mini's vLLM also sends one span per decision, as
service `d3-mini`, to Alloy, and Prometheus scrapes its `/metrics` (job
`d3-mini`). Both reach it on the internal `d3-local` network.

With the `langfuse` profile, Langfuse receives an additional copy of the
gateway traces through the `langfuse_otel` callback. Without it, the runtime
config removes that callback and its attribution hook.

Data protection and availability:

- Message content capture stays disabled:
  `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT` defaults to
  `no_content`, so spans carry no prompt or response text.
- The proxies do not depend on the collector at startup. Spans are dropped
  while it is unavailable.

LiteLLM Lens is not part of this pipeline. With the `lens` profile, agents send
their own OTLP traces directly to Lens over HTTPS, and the proxies export only
content-free spend records to Lens for cost matching.

### Alerting

The Grafana provisioning files under `grafana/alerting/` are the single source
of alert rules. Grafana loads them at start and evaluates them.

### Database telemetry

Grafana queries PostgreSQL directly through `litellm-pg` and `litellm-pg-dev`,
as the read-only `grafana_ro` role.

Failed unknown-model requests are recorded in `LiteLLM_SpendLogs` with
`status = 'failure'`; they are not necessarily written to `LiteLLM_ErrorLogs`.

### Container logs

Grafana Alloy discovers Docker containers through the Docker API. Before it
ships anything, it:

1. keeps only the current Compose project;
2. joins multi-line entries (stack traces, pretty-printed JSON);
3. strips ANSI colours;
4. redacts `q=`/`query=` URL parameters;
5. attaches a normalized `level`.

It writes stdout/stderr to Loki. Query logs in Grafana Explore by label:

```logql
{compose_project="litellm-stack", compose_service="litellm-prod"}
```

Alloy reaches Docker through the POST-disabled `alloy-docker-proxy`.

!!! warning
    The project filter is a security boundary on shared Docker hosts. Do not
    remove it or collect every Docker project.

## TLS and Secrets

Runtime secrets are intentionally ignored by Git:

- `.env`;
- the certificate and private-key paths configured by `TRAEFIK_TLS_CERT_FILE`
  and `TRAEFIK_TLS_KEY_FILE`;
- `litellm/secrets/litellm-master-key`.

The on-prem certificate delivery process owns the host-side TLS files.

- Keep the hostnames in the delivered certificate, `.env`, DNS, and local name
  resolution consistent.
- `mkcert` is only a local-development fallback.
- The Prometheus credential file must contain only `LITELLM_MASTER_KEY`.

## Operational Checks

Before declaring a change complete, render the configurations and start the
stack:

```sh
docker compose --profile prod --profile dev config --quiet
docker compose --env-file .env --env-file .env.optional \
  --profile prod --profile langfuse config --quiet
docker compose --env-file .env --env-file .env.optional \
  --profile prod --profile lens config --quiet
docker compose --env-file .env --env-file .env.optional \
  --profile prod --profile d3 config --quiet
docker compose --env-file .env --env-file .env.optional \
  --profile prod --profile docs config --quiet
docker compose --profile prod --profile dev up -d --wait --wait-timeout 150
```

Then verify:

```sh
eval "$(python3 scripts/maintenance.py stack-env)"  # hostnames from .env
curl --fail "https://$LITELLM_PROD_HOST/health/liveliness"
curl --fail "https://$LITELLM_DEV_HOST/health/liveliness"
curl --fail "https://$GRAFANA_HOST/api/health"
curl --silent --output /dev/null --write-out '%{http_code}\n' \
  -H "Host: search.$STACK_DOMAIN" "https://$LITELLM_PROD_HOST/"   # expect 404: SearXNG is internal-only
```

Check active Prometheus targets rather than historical series:

```sh
docker compose exec -T prometheus wget -qO- \
  'http://localhost:9090/api/v1/targets?state=active'
```

After a target is renamed or removed, its historical series remain until
retention expires. They do not imply an active configuration problem.
