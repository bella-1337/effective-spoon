# LiteLLM Stack Architecture

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

## Purpose

This repository deploys the Sovereign LLM Gateway: a Docker Compose-based
LiteLLM platform locked to one data-sovereignty region. `DATA_SOVEREIGNTY_REGION`
selects the region, and only the cloud models named in the environment are
wired into LiteLLM at startup, each through a provider location inside that
region (see [Data sovereignty and regional models](docs/data-sovereignty.md)).
It provides:

- region-locked, environment-configured models from Amazon Bedrock, Azure
  OpenAI, and Google Vertex AI, with none required;
- locally trusted HTTPS termination;
- separate production and development LiteLLM profiles;
- <span class="profile profile-dev">dev</span> PII masking through Microsoft Presidio in English, German, and French, with
  optional language and personal-data detection by a local model, applied to
  every request in the development gateway only (production attaches no
  masking policy);
- PostgreSQL-backed LiteLLM state and spend records;
- Strands Decider-assisted coding routing, Qdrant-backed semantic caching, and
  pgvector-backed shared RAG;
- Xberg MCP document extraction through an egress proxy and a filtering
  resolver, denying listed sites by default or allowing only listed ones;
- default observability: metrics scraped by Prometheus, container logs and
  request traces collected by Grafana Alloy into Loki, and Grafana for
  dashboards, Explore, and alert rules;
- <span class="profile profile-lens">lens</span> optional LiteLLM Lens (`lens` profile), embedded in the LiteLLM dashboard,
  for AI review of agent traces, backed by its own ClickHouse;
- <span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span> optional Open WebUI (`openwebui` profile) at `OPENWEBUI_HOST`, a chat
  interface on the production gateway that forwards each signed-in user to
  LiteLLM;
- <span class="profile profile-dev">dev</span> <span class="profile profile-bge-m3">bge-m3</span> optional on-host BGE-M3 (`bge-m3` profile) on the stack host's NVIDIA GPU,
  for the development gateway's embeddings;
- <span class="profile profile-docs">docs</span> an optional documentation site (`docs` profile) at `DOCS_HOST`
  (`gateway-deployment-docs.${STACK_DOMAIN}`), served by `zensical serve` from
  the deployed revision.

The bundled `mkcert` configuration is for a trusted local workstation or
private network. It is not a public Internet TLS solution.

## Topology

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

Grafana also queries both LiteLLM databases through the read-only `grafana_ro`
PostgreSQL role.

## Network Boundaries

Dedicated Docker networks separate external routing, internal service traffic,
Docker metadata access, image-security monitoring, and untrusted fetch egress.

| Network | Members | Purpose |
| --- | --- | --- |
| `edge` | Traefik, Grafana, optional Lens, Open WebUI, and the documentation site, LiteLLM prod/dev | Services reachable through Traefik routes |
| `internal` | Trusted application, data, and observability services, including SearXNG | Databases, telemetry, Presidio, SearXNG (internal-only, reached through LiteLLM and by the optional Open WebUI's web search), and service-to-service calls |
| `xberg-sandbox` | Xberg, its DNS and egress proxies, LiteLLM prod/dev; with the `openwebui` profile, Open WebUI and `openwebui-xberg` | Internal-only MCP and upload-extraction traffic; Xberg has no direct route to `internal` or the Internet |
| <span class="profile profile-lens">lens</span> `lens-storage` | Optional Lens and its ClickHouse store | Internal-only trace storage; no other service, including Prometheus, can reach Lens ClickHouse |
| `egress` | Xberg DNS and egress proxies | Internet route available only to the filtering DNS resolver (deny lists by default, or an allowlist) and the HTTPS-only destination-filtering proxy |
| `traefik-monitor` | Traefik and its Docker socket proxy | Read-only Docker routing metadata |
| `alloy-monitor` | Alloy and its Docker socket proxy | Read-only Docker discovery and log metadata |
| <span class="profile profile-security">security</span> `security-monitor` | Image scanner and its Docker socket proxy | Isolated image and container inventory |

Only Traefik publishes host ports `80` and `443`. Prometheus, Loki, Alloy,
PostgreSQL, exporters, socket proxies, and the Xberg egress proxy remain
internal-only. `lens-preflight` and `openwebui-preflight` run without any network.

## Runtime Profiles

Shared services, including Prometheus, Loki, Alloy, and Grafana, run without a
profile. Select one or both LiteLLM proxies:

```sh
docker compose --profile prod up -d
docker compose --profile dev up -d
docker compose --profile prod --profile dev up -d
```

Optional profiles take their settings from `.env.optional`; pass it after
`.env`, for example:

```sh
docker compose --env-file .env --env-file .env.optional \
  --profile prod --profile dev --profile lens up -d
```

The root `docker-compose.yml` includes `compose.optional.yml`, which owns
Lens, Open WebUI, on-host BGE-M3, documentation site, and image-security services and state. The core file
groups its services along the request path (edge, LiteLLM, guardrails and
tools, data stores, the dev model plane, observability); the optional file
groups them by profile. YAML anchors cannot cross the include boundary, so the
logging, image-label, and resource-tier fragments are duplicated, and the
maintenance contracts fail if the copies drift. Profiles remain
the runtime gate. The included module declares the three networks shared across
the file boundary once, because Compose include resources cannot be redeclared
by the parent. Optional services load operator values from `.env.optional` when
commands pass it after `.env`.

| Profile | Proxy | Database | Intended use |
| --- | --- | --- | --- |
| <span class="profile profile-prod">prod</span> `prod` | `litellm-prod` | `litellm_prod` | Normal proxy configuration with Presidio PII guardrail |
| <span class="profile profile-dev">dev</span> `dev` | `litellm-dev` | `litellm_dev` | Debug-oriented proxy configuration |
| <span class="profile profile-lens">lens</span> `lens` | `lens`, `lens-clickhouse`, `lens-preflight` | Lens ClickHouse (`lens-clickhouse-data`) | Optional AI review of agent traces, findings, and datasets inside the LiteLLM dashboard; see [LiteLLM Lens](docs/lens.md) |
| <span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span> `openwebui` | `openwebui`, `openwebui-xberg`, `openwebui-db-init`, `openwebui-preflight` | `openwebui` database in the shared PostgreSQL; uploads in `openwebui-data` | Optional chat interface at `OPENWEBUI_HOST` on `litellm-prod`, which takes each request's LiteLLM user and customer from Open WebUI's forwarded headers; Traefik strips those headers from public requests; offers web search on SearXNG and Xberg extraction through the gateway's MCP endpoint to approved users; extracts uploaded files with `openwebui-xberg`, an Xberg REST API in the Xberg sandbox; see [Open WebUI](docs/open-webui.md) |
| <span class="profile profile-dev">dev</span> <span class="profile profile-bge-m3">bge-m3</span> `bge-m3` | `bge-m3`, `bge-m3-download`, `bge-m3-preflight` | Model weights (`bge-m3-models`) | Optional BGE-M3 on Text Embeddings Inference on this host's NVIDIA GPU, reached only by `litellm-dev` (and scraped by Prometheus) on the internal `bge-m3-local` network; see [On-host BGE-M3](docs/bge-m3-on-host.md) |
| <span class="profile profile-docs">docs</span> `docs` | `docs` | None; the sources are built into the image | Optional documentation site at `DOCS_HOST`: `zensical serve` on the deployed revision, non-root and read-only on the `edge` network only, behind Traefik's GET/HEAD-only route and `docs-headers` middleware, without sign-in; see [Documentation site](docs/documentation-site.md#serve-the-site-from-the-stack) |
| <span class="profile profile-security">security</span> `security` | Image scanner and read-only Docker socket proxy | Bind-mounted reports and state | Optional scheduled image inventory and vulnerability policy |

`postgres-init` is a required one-shot service, not redundant: it creates the
two LiteLLM databases on a fresh PostgreSQL volume. The `grafana-db-init` job
separately creates Grafana's read-only `grafana_ro` role.

Both LiteLLM proxies start through `litellm/modules/prepare_runtime_config.py`.
It first adds the cloud models named in the environment, built by
`litellm/modules/sovereign_models.py` and locked to `DATA_SOVEREIGNTY_REGION`,
to the static model list. It refuses to start the proxy when a configured
provider lacks a credential or its location falls outside the region. It keeps every optional integration off unless its profile's service resolves
on the Compose network, such as the LiteLLM Lens connection,
whose `LITELLM_LENS_*` variables it removes from the proxy process when Lens is
not running. An enabled integration with missing credentials fails closed.
It also refuses a `STRANDS_DECIDER_API_BASE` that is not an HTTPS base URL, a
`BGE_M3_API_BASE` other than `http://bge-m3:8080/v1` (the on-host `bge-m3`
profile), and a leftover `D3_DECISION_API_BASE` from the removed D3-mini. The
remote GPU host is optional: with `STRANDS_DECIDER_API_BASE` empty it removes
the `strands-decider` model and the Claude routers use LiteLLM's local
heuristic. With `BGE_M3_API_BASE` empty the development gateway skips the
`embeddings` capability and every capability that requires it (`skip_without`
in the capability module).

## Gateway Configuration

Both LiteLLM gateways are layers on one shared definition, so a setting they
share exists once:

- `compose.gateway.yml` defines the `litellm-gateway` service: launcher
  command, shared mounts and environment, dependencies, networks, healthcheck,
  and hardening. `litellm-prod` and `litellm-dev` in `docker-compose.yml`
  extend it and set only their image, profile, config file, database, trace
  name, public host, Traefik routes, and dev's feature settings. Compose
  merges `environment`, `depends_on`, `volumes`, `labels`, and `networks`
  across `extends`; `litellm-dev` adds only `bge-m3-local` to the shared
  networks. A contract rejects a gateway that redefines any other key.
- `litellm/config.base.yaml` holds the LiteLLM settings both gateways share:
  module includes, the Strands Decider model, the Xberg MCP server, privacy, key,
  team, and user defaults, callbacks, and retention. `config.prod.yaml` and
  `config.dev.yaml` start with `x-extends: config.base.yaml` and add only what
  differs. `prepare_runtime_config.py` merges them at start with
  `litellm/modules/config_layers.py`: mappings merge, lists extend, and other
  values in the profile replace the base value. The contracts and
  `./scripts/maintenance.py upgrade check` build the same effective config.
- <span class="profile profile-dev">dev</span> Each development feature bundle is a capability module in
  `litellm/modules/capabilities/` (`embeddings`, `semantic-cache`,
  `vector-store`, `mcp-tool-filter`, `xberg-index`), one per dev-to-prod
  register entry. A module names its register entry, the capabilities it
  requires, and the environment it needs, and holds its LiteLLM settings.
  `config.dev.yaml` lists them in `x-capabilities`; `config.prod.yaml` lists
  none. The launcher merges them after the profile config and refuses to start
  when a listed capability's environment is missing. `LITELLM_DEV_CAPABILITIES`
  narrows the dev list for a run but cannot extend it. The capability services
  carry a capability profile beside `dev` (`semantic-cache`, `vector-store`).
- `litellm/modules/gateway_features.py` lists the optional integrations,
  currently Lens. Each has a switch, such as `LITELLM_LENS`:
  `auto` (default) enables it while its profile's service resolves at gateway
  start, `on` refuses to start without it, and `off` never enables it.
  Adding an integration or a capability adds an entry or a module; the launcher
  does not change.

## Request and PII Flow

1. A client connects to a configured hostname over HTTPS.
2. Traefik selects the matching LiteLLM, Grafana, or optional Lens,
   Open WebUI, or documentation route, after removing any client-supplied
   `X-OpenWebUI-*` identity header (`edge-strip-identity-headers`). SearXNG has
   no route; it is reachable through LiteLLM's authenticated
   `searxng-search` tool and, on the internal network, by the optional Open
   WebUI's web search. Open WebUI itself calls `litellm-prod` on the
   internal network, adding the signed-in user's ID and email, which the
   production gateway records as the request's user and customer. Its Xberg
   extraction tool uses the same key and headers on `/xberg/mcp`.
3. LiteLLM authenticates API requests with `LITELLM_MASTER_KEY`.
4. Requests for `claude-router`, `claude-router-high-complexity`, or
   `claude-router-max-complexity` are classified by the authenticated Strands
   Decider v2 E4B on the remote GPU host, or by LiteLLM's local heuristic when
   `CLAUDE_ROUTER_CLASSIFIER=heuristic`. LiteLLM selects a model from that
   router's tier list (`CLAUDE_ROUTER_<TIER>_MODEL`,
   `CLAUDE_ROUTER_HIGH_COMPLEXITY_<TIER>_MODEL`, or
   `CLAUDE_ROUTER_MAX_COMPLEXITY_<TIER>_MODEL`), which may name a
   `MODEL_EFFORT_VARIANTS` entry, and scores the request locally if the Decider
   fails or times out. Each router exists only when its `DEFAULT_MODEL` is
   set.
5. <span class="profile profile-dev">dev</span> In the development gateway, the `eu-data-protection` policy (the
   `pii-policy` capability) runs two guardrails. The production gateway
   attaches no policy, so its prompts skip this step and reach the provider
   unmasked unless a request names the guardrails. When
   `PII_ASSIST_API_BASE` is set, `pii-assist` first asks the local
   `pii-assist` model (served by your own vLLM server on the Docker host or a
   private network, never a cloud API) for the prompt's language and personal
   data and masks what it finds.
   `presidio-pii` then calls the Presidio analyzer, in English, German, or
   French, and the anonymizer. With `PII_REVERSIBLE_MASKING=true`, both send
   numbered tokens such as `<PERSON_1>` to the provider instead of
   placeholders, and `pii-restore` puts the request's own values back into the
   response after `presidio-pii` has masked it.
6. LiteLLM stores request/spend telemetry in its profile-specific PostgreSQL
   database and emits Prometheus metrics.

Presidio uses internal service addresses:

```text
http://presidio-analyzer:3000
http://presidio-anonymizer:3000
```

Keep those addresses aligned with both the LiteLLM configuration and Prometheus
blackbox `/health` probes.

## Persistence

| Volume | Owner | Contents |
| --- | --- | --- |
| `pg-data` | PostgreSQL | LiteLLM production/development state and spend logs |
| <span class="profile profile-dev">dev</span> `pgvector-data` | PostgreSQL + pgvector | Development shared knowledge chunks and embeddings |
| <span class="profile profile-dev">dev</span> Qdrant tmpfs | Qdrant | Ephemeral development semantic-cache entries, capped at 1 GiB |
| `alloy-data` | Alloy | Docker log read positions and queues |
| `grafana-data` | Grafana | Users, sessions, and provisioned dashboard state |
| `prometheus-data` | Prometheus | Metrics time series |
| `prometheus-secrets` | Prometheus | Non-root-readable copy of the LiteLLM metrics credential |
| `loki-data` | Loki | Project-scoped Docker log history and request spans (`job="traces"`) |
| <span class="profile profile-lens">lens</span> `lens-clickhouse-data` | Lens ClickHouse (optional) | Lens agent traces, investigations, findings, datasets, sessions, recorded gateway costs, and Keeper coordination state |
| <span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span> `openwebui-data` | Open WebUI (optional) | Uploaded files, their Chroma vector index, and the bundled embedding and speech models; accounts and chats are in the `openwebui` database in `pg-data` |

The Strands Decider model and its cache live on a separate GPU host, deployed by
the separate [`gpu-host/`](gpu-host/README.md) Compose project, and are not part
of this Compose project's persistence. That project builds the Decider image on
a digest-pinned base with a hash-locked `strands-decider` package, downloads
the weights once at a pinned revision, and serves them offline. The Decider
server has no authentication, so the host's Nginx proxy publishes only
`POST /v1/systemone` and `GET /health` over verified TLS and requires the bearer
key; firewall it to the LiteLLM hosts.
Both LiteLLM containers mount `GPU_HOST_CA_BUNDLE`, the standard public roots plus
the GPU host's dedicated mkcert CA, as `SSL_CERT_FILE`, so private-PKI trust does
not break provider TLS. `./scripts/maintenance.py generate gpu-ca-bundle` builds it.
With `GPU_HOST_CA_BUNDLE` empty, Compose mounts the certificate-free
`litellm/no-gpu-host-ca-bundle.pem` instead, and the launcher removes
`SSL_CERT_FILE` so the image's public roots apply; it refuses to start when an
`https://` Strands Decider URL is set without a bundle that holds
certificates.

The development BGE-M3 embedding model runs on this host in the optional
`bge-m3` profile, served by Text Embeddings Inference on the host's GPU with
its weights in the `bge-m3-models` volume. TEI's API key guards every model
route, and only `litellm-dev` calls it, on the internal `bge-m3-local` network.
See [On-host BGE-M3 embeddings](docs/search-extraction-and-caching.md#on-host-bge-m3-embeddings).

The PostgreSQL default database is `litellm_prod`; `postgres-init` creates
`litellm_dev`. Do not reintroduce an unused default `litellm` database.

## Observability Data Flow

Prometheus, Loki, Grafana Alloy, and Grafana are the default observability set
and run without a profile. Grafana provisions its data sources (Prometheus,
Loki, and the read-only `LiteLLM PG (prod)` and `LiteLLM PG (dev)` PostgreSQL
sources), dashboards, and alert rules from `grafana/`.

Grafana is the dashboard UI for metrics, logs, request traces, and alerts.

### Metrics

Prometheus scrapes:

- LiteLLM prod and dev metrics using the master-key credential file;
- Traefik, PostgreSQL exporter, node exporter, and cAdvisor;
- Blackbox `/health` probes for Presidio and SearXNG;
- <span class="profile profile-lens">lens</span> with the `lens` profile, a blackbox `/health/ready` probe of Lens (job
  `lens`), discovered through DNS so it disappears with the profile;
- <span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span> with the `openwebui` profile, a blackbox `/health` probe of Open WebUI (job
  `openwebui`), discovered the same way. Open WebUI's own OpenTelemetry
  metrics are not scraped: Alloy receives them over OTLP and remote-writes them
  to Prometheus (job `open-webui`), and its request spans join the gateways'
  in Loki. Its dashboard and alert are in Grafana's **Open WebUI** folder.

Grafana's dashboards query Prometheus directly, and every series stays
queryable in Grafana Explore. Do not remove exporters merely because a panel is
currently empty.

### Request traces

LiteLLM's OpenTelemetry v2 integration exports request, guardrail, model-call,
and database spans over OTLP/gRPC to Alloy (`alloy:4317`). Alloy turns each span
into one log line (trace ID, span name, duration, status, and the
`gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.usage.input_tokens`,
`gen_ai.usage.output_tokens`, and `http.response.status_code` attributes) and
writes it to Loki with the label `job="traces"`, searchable in Grafana Explore:

```logql
{job="traces"}
```

Request spans carry the `claude-router` decision as `litellm.routing.*`
attributes. Message content capture stays disabled
(`OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT` defaults to
`no_content`), so spans carry no prompt or response text. The proxies do not depend on the
collector at startup; spans are dropped while it is unavailable.

With the `bge-m3` profile, Prometheus also scrapes Text Embeddings
Inference's `/metrics` (job `bge-m3`) on the internal `bge-m3-local` network.

LiteLLM Lens is not part of this pipeline. With the `lens` profile, agents send
their own OTLP traces directly to Lens over HTTPS, and the proxies export only
content-free spend records to Lens for cost matching.

### Alerting

The Grafana provisioning files under `grafana/alerting/` are the single source
of alert rules, and Grafana loads them at start and evaluates them.

### Database telemetry

Grafana queries PostgreSQL directly through `litellm-pg` and `litellm-pg-dev`,
as the read-only `grafana_ro` role.

Failed unknown-model requests are recorded in `LiteLLM_SpendLogs` with
`status = 'failure'`; they are not necessarily written to `LiteLLM_ErrorLogs`.

### Container logs

Grafana Alloy discovers Docker containers through the Docker API, keeps only the
current Compose project, joins multi-line entries (stack traces, pretty-printed
JSON), strips ANSI colours, redacts `q=`/`query=` URL parameters, attaches a
normalized `level`, and writes stdout/stderr to Loki. Query logs in Grafana
Explore by label:

```logql
{compose_project="litellm-stack", compose_service="litellm-prod"}
```

Alloy reaches Docker through the POST-disabled `alloy-docker-proxy`.

The project filter is a security boundary on shared Docker hosts. Do not remove
it or collect every Docker project.

## TLS and Secrets

Runtime secrets are intentionally ignored by Git:

- `.env`;
- the certificate and private-key paths configured by `TRAEFIK_TLS_CERT_FILE`
  and `TRAEFIK_TLS_KEY_FILE`;
- `litellm/secrets/litellm-master-key`.

The on-prem certificate delivery process owns the host-side TLS files. Keep the
hostnames in the delivered certificate, `.env`, DNS, and local name resolution
consistent. `mkcert` is only a local-development fallback. The Prometheus
credential file must contain only `LITELLM_MASTER_KEY`.

## Operational Checks

Before declaring a change complete:

```sh
docker compose --profile prod --profile dev config --quiet
docker compose --env-file .env --env-file .env.optional \
  --profile prod --profile lens config --quiet
docker compose --env-file .env --env-file .env.optional \
  --profile prod --profile openwebui config --quiet
docker compose --env-file .env --env-file .env.optional \
  --profile dev --profile bge-m3 config --quiet
docker compose --env-file .env --env-file .env.optional \
  --profile prod --profile docs config --quiet
docker compose --profile prod --profile dev up -d --wait --wait-timeout 150
```

Then verify:

```sh
eval "$(python3 scripts/maintenance.py env)"  # hostnames from .env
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

Historical series remain until retention expires after a target is renamed or
removed. They do not imply an active configuration problem.
