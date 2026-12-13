# Observability

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

[← Back to the README](../README.md#documentation). Run all commands from the repository root.

Commands that use hostname variables such as `$LITELLM_PROD_HOST` expect them
to be loaded first with `eval "$(python3 scripts/maintenance.py env)"`;
see [Public hostnames and `STACK_DOMAIN`](getting-started.md#public-hostnames-and-stack_domain).

Prometheus, Grafana, Loki, and Grafana Alloy are the default observability
set; they run without a profile. Prometheus holds metrics. Alloy sends
stdout/stderr from every Compose service to Loki, and receives the gateways'
standards-based OpenTelemetry spans on `alloy:4317` and writes each span to
Loki as one log line. Grafana shows all three and evaluates the alert rules.
Grafana is the stack's dashboard UI; its home page is the
[Stack health](#stack-health-home-dashboard) dashboard.

| Telemetry | Where it goes |
| --- | --- |
| Metrics | Prometheus, shown in Grafana |
| Container logs | `alloy` → Loki |
| Gateway spans | `alloy` → Loki (`job="traces"`) |
| <span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span> Open WebUI request spans (`openwebui` profile) | `alloy` → Loki (`job="traces"`, `svc=open-webui`) |
| <span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span> Open WebUI metrics (`openwebui` profile) | OTLP → `alloy` → Prometheus remote write (`job="open-webui"`) |
| Alert rules (`grafana/alerting/`) | Grafana |

## Choose where gateway spans go

The gateways' Compose setting is `OTEL_ENDPOINT=http://alloy:4317`, so both
gateways always send their spans to Alloy, which writes them to Loki
(`job="traces"`). `LITELLM_OTEL_TRACE_EXPORTER` (default `otlp_grpc`, in
`.env`) selects the exporter; set it to `console` only for debugging, which
prints spans to stdout instead. Recreate the gateways after changing it.

## Span privacy

Gateway spans carry model, provider, token, cost, timing, and error metadata.
Prompt and response content is excluded by both
`turn_off_message_logging: true` and
`OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=no_content`. The OTel v2
baggage allowlists are empty, so raw user IDs, key identities, and client IP
metadata are not copied to child spans. FastAPI server spans are excluded
(`OTEL_PYTHON_FASTAPI_EXCLUDED_URLS=.*`), so request URLs, query strings, user
agents, and peer IPs never reach Loki. The `observability` check of
`./scripts/maintenance.py upgrade verify` confirms these settings on the
running gateways.

The production LiteLLM proxy does not require Xberg to start, and it does not
wait for Alloy: spans are dropped while Alloy is unavailable, and model
requests continue.

## Optional LiteLLM Lens profile

<span class="profile profile-lens">lens</span>

The optional `lens` profile adds [LiteLLM Lens](lens.md), which reviews the
traces that your *agents* send it and groups recurring failures into findings.
It is not part of the gateway telemetry pipeline: agents upload their own OTLP
traces to `https://$LENS_HOST/v1/traces`, and the gateways only export
content-free spend records for cost matching. Administrators open it from the
LiteLLM dashboard under **Lens**. Lens logs reach Loki like every other
service (`{compose_service="lens"}`). Prometheus probes its
readiness as job `lens`, and the **LiteLLM Lens is not ready** alert fires when
a running Lens stays unready for five minutes.

## Optional Open WebUI profile

<span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span>

The optional `openwebui` profile adds [Open WebUI](open-webui.md). Its requests
reach `litellm-prod` like any other client's, so they appear in the gateway
spans and LiteLLM metrics, with each request's `end_user` set to the signed-in
user's email. Prometheus probes Open WebUI's `/health` as job `openwebui`, and
the **Open WebUI is not ready** alert fires when a running Open WebUI stays
unhealthy for five minutes. Its logs are in Loki under
`{compose_service="openwebui"}`.

Open WebUI also sends OpenTelemetry to Alloy (`alloy:4317`):

- **Metrics** every 15 seconds: requests and latency by route and status
  (`http_server_requests_total`, `http_server_duration_milliseconds`),
  in-flight requests, registered and active users (`webui_users_total`,
  `webui_users_active`, `webui_users_active_today`), database connections, and
  process and host resources. Alloy keeps only metrics whose service is
  `open-webui` and remote-writes them to Prometheus, where they carry
  `job="open-webui"`. Prometheus runs with `--web.enable-remote-write-receiver`
  for this; it publishes no port and is on internal networks only, but any
  container on those networks can now write series into it.
- **Spans**: Alloy keeps only Open WebUI's inbound server spans, which FastAPI
  names by route template (`POST /api/chat/completions`), and writes them to
  Loki like the gateways' spans. It drops Open WebUI's client and database
  spans, because Open WebUI names outbound HTTP spans by their full URL, query
  string included, which would put web search queries in Loki. A contract
  keeps that filter. Health and static-file requests are not traced.
- **Logs** stay container logs; OTel logs are off so lines are not stored
  twice.

Grafana shows these in the **Open WebUI** folder: the **Open WebUI** dashboard
(health, users, request rate, 5xx share, latency, in-flight requests, memory,
CPU, database connections, request spans, and warnings from `openwebui` and
`openwebui-xberg`), the **Open WebUI Spend per Person** dashboard, and the
**Open WebUI is not ready** alert. Each dashboard links to the other.

**Open WebUI Spend per Person**
(`grafana/openwebui-dashboards/openwebui-spend.json`, UID `openwebui-spend`,
last 7 days by default) reads `LiteLLM_SpendLogs` on the **LiteLLM PG (prod)**
data source and groups gateway spend, requests, and tokens by `end_user`, the
signed-in user's email: totals, the top ten people's spend over time, and a
table of each person. People need no LiteLLM account to appear there. It
counts every request that names a LiteLLM customer, so a client that sets one
some other way appears there too.

## Claude routers and on-host BGE-M3

Decisions of `claude-router` and its high- and max-complexity versions travel
on the gateways' request spans as
`litellm.routing.*` attributes: the tier, the deciding mechanism (`cause`), the
classifier model, its confidence, any failure reason, and the routed model.
The span log lines that Alloy writes to Loki keep the span name, trace ID,
duration, and status, and of the span attributes only the model, token, and
HTTP status attributes listed in `alloy/config.alloy`, so they do not carry the
`litellm.routing.*` attributes.

The Strands Decider runs on the separate GPU host, which this stack does not
scrape; its calls appear only on the gateways' spans and metrics.

With the optional [`bge-m3` profile](dev/bge-m3-on-host.md), Prometheus also
scrapes Text Embeddings Inference's `/metrics` (job `bge-m3`) on the internal
`bge-m3-local` network, and the **On-host BGE-M3 is unavailable** alert fires
when a running `bge-m3` stops answering for 20 minutes. BGE-M3 sends no spans;
its calls appear on `litellm-dev`'s spans.

## Grafana, Loki, and Alloy: the default observability platform

Grafana, Loki, Alloy, and Prometheus start with every deployment. Grafana is at
`https://${GRAFANA_HOST}` (default `grafana.${STACK_DOMAIN}`, set in `.env`),
behind Traefik. It provisions the data sources in `grafana/datasources/`
(Prometheus, Loki, and read-only PostgreSQL for production and development
through the `grafana_ro` account that `grafana-db-init` creates), the dashboards
in `grafana/dashboards/`, and the alert rules in `grafana/alerting/`. Its
settings are `GRAFANA_ADMIN_PASSWORD`, `GRAFANA_SECURITY_SECRET_KEY`,
`GRAFANA_DATABASE_USER`, `GRAFANA_DATABASE_PASSWORD`, and
`GRAFANA_ALLOW_SIGN_UP` in `.env`; see
[Environment variables](environment-variables.md).

| Component | Role |
| --- | --- |
| `prometheus` | Scrapes the gateways, exporters, cAdvisor, Node Exporter, and blackbox probes; the metrics source of truth |
| `loki` | Stores container log lines and span log lines; retention is 168 hours (`loki/config.yml`) |
| `cadvisor` | Container CPU, memory, and network metrics, plus each container's Compose service, project, and Docker health state; reads Docker metadata through `alloy-docker-proxy` (`--docker=tcp://alloy-docker-proxy:2375`), which therefore allows the read-only `/info` endpoint (`INFO=1`) |
| `alloy` | Discovers the stack's own Compose containers through `alloy-docker-proxy` and sends their stdout/stderr to Loki with multi-line entries joined, a normalized `level` label, ANSI colours stripped, and search terms redacted; receives OTLP spans over gRPC on port 4317 and writes one log line per span to Loki with `job="traces"` (`alloy/config.alloy`) |
| `grafana-db-init` | Creates or updates the read-only `grafana_ro` PostgreSQL account for the LiteLLM databases |
| `grafana` | Dashboards, Explore over Prometheus and Loki, and alert evaluation |

To view logs in Grafana:

1. Open Grafana and select **Explore**.
2. Select the **Loki** data source.
3. Open the label browser, choose a label and value to identify a container,
   and run the query. You can add more labels to narrow the stream.

Grafana Alloy provides `compose_project`, `compose_service`, `container`,
`stream` (`stdout` or `stderr`), and `level` labels, plus `job="docker"`. For
example, run any of these Loki label selectors to
show all discovered container streams, one Compose service, or one service's
stderr:

```logql
{compose_service=~".+"}
{compose_project="litellm-stack", compose_service="litellm-prod"}
{compose_service="litellm-prod", stream="stderr"}
```

Append a line filter when useful, for example
`{compose_service="litellm-prod"} |= "error"`. Label values reflect the
currently running profile and services; use the label browser rather than
assuming that every example value is present.

Spans are under `job="traces"`. Each line holds the span name, trace ID,
duration, and status, plus `gen_ai.request.model`, `gen_ai.response.model`,
`gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, and
`http.response.status_code` when the span has them. LiteLLM sends no prompt or
response text (`OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=no_content`).
For example, show all span lines, or the spans of one trace:

```logql
{job="traces"}
{job="traces"} |= "<trace ID>"
```

These span lines are searchable logs, not a trace store: Grafana shows no trace
waterfall or service map for them.

Grafana provisions six dashboards in the **LiteLLM** folder, and two in the
**Open WebUI** folder (see [Optional Open WebUI profile](#optional-open-webui-profile)):

- **Stack health**, Grafana's home page; see
  [Stack health home dashboard](#stack-health-home-dashboard).
- **LiteLLM Management Summary** for executive usage, cost, reliability,
  governance, and directional ROI. It displays both successful-request and
  distinct-successful-session contributions plus the active `.env` assumptions.
- **LiteLLM Stack (dev/prod)** for request, latency, failure, spend, deployment,
  and guardrail metrics.
- **LiteLLM Cost Attribution** for model, key, token, and request-level cost.
- **LiteLLM Admin Overview** for users, usable keys, teams, budgets, spend by
  user/team, provider errors, and audit changes. Its database selector switches
  between production and development.
- **LiteLLM Team Costing** for per-team spend, requests, tokens, models, member
  attribution, and expensive requests. Select any current team; new teams appear
  automatically.

The stack's other Grafana alert rules, including the image-security groups,
live in the **LiteLLM** folder too. `grafana/dashboards/dashboards.yml` has two
providers, both with `foldersFromFilesStructure: false`: one puts every
dashboard under `grafana/dashboards/` into **LiteLLM**, so the
one-subdirectory-per-dashboard layout does not create folders; the other loads
`grafana/openwebui-dashboards/`, mounted at `/etc/grafana/dashboards/openwebui`
outside the first provider's path, into **Open WebUI**. Open WebUI's alert
group is in `grafana/alerting/openwebui.yml`. The `maintenance.py doctor`
contracts reject any other folder for dashboards or alert groups.

Grafana is the stack's dashboard UI. Grafana sign-up
(`GRAFANA_ALLOW_SIGN_UP=false`) and anonymous access remain disabled. Grafana
OSS cannot restrict data sources or dashboards per user, so keep Grafana access
limited to operators.

### Stack health home dashboard

**Stack health** (`grafana/dashboards/stack-health/stack-health.json`, UID
`stack-health`) is the page Grafana opens first
(`GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH`; a user's own home-dashboard
preference still wins). It answers *is anything broken right now*, and links
to the detailed dashboards for the next question. It follows Grafana's
[dashboard best practices](https://grafana.com/docs/grafana/latest/dashboards/build-dashboards/best-practices/):
an overview first, with drill-down links.

The page has three sections. **User health** asks whether people can use the
gateway and its tools; **Admin health** asks whether the platform behind it is
OK; **Log details** is collapsed until you open it.

| Section | Panel | Shows |
| --- | --- | --- |
| User health | Gateway requests / min, Provider error rate (10m), Latency p95 | Request rate, provider error share, and 95th percentile latency per gateway |
| User health | Service status: Gateways, chat, and docs; Guardrails and tools; Data stores | One tile per service the users depend on |
| Admin health | Services down | Scrape targets and blackbox probes failing now that answered in the last 24 hours, so a profile that is not running does not count |
| Admin health | Error log lines, Critical or fatal log lines | Container log lines at those levels in the selected time range |
| Admin health | Service status: Monitoring and operations | One tile per monitoring, proxy, and Lens service |
| Admin health | Firing and pending alerts | Every alert rule that is firing, pending, or failing to evaluate |
| Admin health | Error log lines by service | Error lines per Compose service; click a service to open its error lines in Explore |
| Admin health | Where to look next | Which dashboard answers which question, including the host dashboard (Node Exporter Full) |
| Log details | Error log lines over time, Latest error lines | When each service logged errors, and the newest lines prefixed with their service, repeated lines folded |

Each service-status tile shows one of four states for a long-running Compose
service of the project chosen in **Compose project**:

| State | Colour | Meaning |
| --- | --- | --- |
| Healthy | Green | Its Docker health check passes, or Prometheus scrapes or probes it successfully |
| Running | Blue | The container is up, with no health signal |
| Unhealthy | Red | Running, but its health check, scrape, or probe fails |
| Not deployed | Grey | Not running: its profile is off, or it stopped |

Container state comes from cAdvisor's `container_last_seen` and
`container_health_state` metrics. The panels list every Compose service with
`restart: unless-stopped` or `always` exactly once; the repository contracts
fail when a service is added to Compose but not to a panel. One-shot jobs such
as `grafana-db-init` are not shown.

The log panels leave out the same known-benign lines as the log alerts (see
[Alerting](#alerting)).

### Alerting

`grafana/alerting/` is the single source of the stack's alert rules. Grafana
provisions every rule from it and evaluates PromQL rules against Prometheus
and LogQL rules against Loki; Grafana is the only place the rules are
evaluated. Change a rule only in `grafana/alerting/`. Rules carry a `severity`
label: `critical`, `warning`, or `info`. The rules in the table below link to
their panel on the Stack health dashboard.

Errors that appear only in a container log are covered by the log rules in
`grafana/alerting/stack-logs.yml` (group `litellm-stack-logs`). They count
lines by Alloy's `level` label:

| Rule | Fires when | Severity |
| --- | --- | --- |
| Service is logging errors | A Compose service logs more than four lines at level `ERROR` or above in 10 minutes, and keeps doing so for 5 minutes | `warning` |
| Service logged a critical or fatal error | Any line at level `CRITICAL`, `FATAL`, `PANIC`, or `EMERG` in the last 5 minutes | `warning` |
| Production provider error rate is high (`stack-production.yml`) | More than 5% of model provider calls through `litellm-prod` fail over 10 minutes, with at least 20 calls, for 10 minutes | `critical` |

The log rules are warnings: they are visible in Grafana and on the home
dashboard, and do not notify Teams. Log errors are causes; the provider error
rate is the user-facing symptom, so it is the critical one, following the
[Google SRE guidance](https://sre.google/sre-book/monitoring-distributed-systems/)
to page on symptoms. A single error line raises no alert, but it shows on the
home dashboard. PostgreSQL also logs `FATAL` for a refused login and while it
restarts.

The log rules and the home dashboard's log panels leave out two known-benign
line types; keep the lists in `stack-logs.yml` and the dashboard the same:

- `error:transaction-end-before-headers` from `xberg-egress-proxy` (Squid),
  logged for each TCP health probe, every 10 seconds;
- glog `INFO` and `WARNING` lines (cAdvisor), which start with `I` or `W` and
  the date (`I1213 `), and which Alloy reads as `ERROR` when their text
  contains "Error".

The lines stay in Loki. Fixing them at the source is a
[planned improvement](#planned-improvements).

### Microsoft Teams notifications

Set `GRAFANA_TEAMS_WEBHOOK_URL` in `.env` to notify a Microsoft Teams channel
of **critical** alerts, then recreate `grafana`:

```sh
docker compose up -d --force-recreate grafana
```

The URL is a Teams **Workflows** URL: in Teams, add the workflow **Post to a
channel when a webhook request is received** to the channel and copy the URL
it shows. Treat it as a secret; it stays in `.env` and is never written to the
repository.

| `GRAFANA_TEAMS_WEBHOOK_URL` | What Grafana does |
| --- | --- |
| Set (`https://` only) | `grafana/start.sh` provisions the **Microsoft Teams** contact point (`grafana/notifications/teams.yml`) and a notification policy that routes `severity=critical` alerts to it. Warning and info alerts stay on Grafana's built-in `empty` receiver: visible in Grafana, no notification. Teams gets a message when an alert fires and when it resolves. |
| Empty (default) | No notification channel: alerts are visible in Grafana only. |
| Removed after it was set | On the next start, Grafana deletes the Teams contact point and resets the notification policy (`grafana/notifications/teams-removed.yml`), so it stops notifying the channel. |

Grafana refuses to start, with exit code 64 and a message in its log, when the
URL is not `https://` or contains whitespace, quotes, `$`, backquotes, or
backslashes. `grafana/start.sh` assembles the provisioning at each start, so
the rules and the Teams channel come only from the repository and `.env`.

While the URL is set, the provisioned notification policy replaces the whole
policy tree and cannot be edited in the Grafana UI. To route alerts
elsewhere, leave `GRAFANA_TEAMS_WEBHOOK_URL` empty and add a contact point and
policy under **Alerting → Contact points** and **Notification policies**.

## Management views across the stack

Use the provisioned management summaries as the executive entry point, then
drill into each product's native view. This avoids duplicating sensitive trace
content or creating competing calculations:

| Tool | Management use | Scope and limitation |
| --- | --- | --- |
| Grafana | **LiteLLM Management Summary** in the **LiteLLM** folder | Default operator-only summary with request/session contribution breakdown and direct read-only PostgreSQL queries |
| LiteLLM Admin UI | Native Usage, Models, Teams, Users, Keys, and Budgets pages | System-of-record operational administration and entity-level drill-down; no separate provisioned dashboard is required |
| <span class="profile profile-lens">lens</span> LiteLLM Lens (`lens` profile) | Agent traces, investigations, findings, and datasets in the LiteLLM dashboard | Agent-quality review for the teams that instrument their agents; it sees only the traces agents upload, not every gateway request |
| Prometheus | Expression browser and source metrics for usage, reliability, and infrastructure | Diagnostic source of truth rather than a curated management dashboard; use Grafana for reviewed summaries |
| Loki | Explore container logs and span log lines through Grafana | Operational drill-down only; it has no independent management dashboard UI |

The ROI panels are **indications, not booked savings**. Configure
`ROI_MINUTES_SAVED_PER_REQUEST`, `ROI_MINUTES_SAVED_PER_SESSION`,
`ROI_VALUE_REALIZATION_FACTOR`, `ROI_LOADED_HOURLY_COST`, and `ROI_CURRENCY` in
`.env`. The formula adds the successful-request and distinct-successful-session
contributions. Set either minutes value to zero when both represent the same
saved work, or the estimate will double count it. The default session value is
zero until a local session-level measurement exists. The loaded hourly cost and
LiteLLM model spend must be expressed in the same configured currency.

The calculation subtracts direct model spend but does not include platform
labor, hardware, licensing, change-management, review time, or the cost of
incorrect output. Validate both minutes values and realization through sampled
local workflows—particularly for regional labor costs—and compare the result
with finance-approved costs before using it in a business case. Changes take
effect after rerunning `postgres-init`; Grafana reads the applied values from
the read-only `LiteLLM_ManagementROIConfig` table.

## Demonstration data and telemetry stores

Strands Decider classifier and dev BGE-M3 embedding calls flow through LiteLLM
and therefore use the normal LiteLLM request, failure, latency, spend-log, and
trace surfaces. The external GPU host is intentionally not scraped across the
trust boundary by this Compose stack; its owner must monitor GPU memory,
utilization, temperature, process readiness, and the Decider's TLS certificate
expiry.

The development profile automatically seeds two persistent demonstration teams
and four users after its database schema is ready. Production seeds the same
data only when the explicit `demo` profile is enabled:

- **Demo Team Atlas**: Demo Alice and Demo Bob
- **Demo Team Orion**: Demo Carol and Demo Dave

The seed also adds blocked, non-authenticating placeholder key records and
twelve content-free spend rows so the admin and team dashboards render useful
test data without exposing a usable credential. The seed is idempotent.
Development refreshes it when that profile starts; production refreshes it only
when the `demo` profile is explicitly started. Existing seeded rows remain in
the persistent database until they are intentionally removed or expire.

Use each observability store for its intended telemetry:

- **Loki** contains raw container log lines and one content-free log line per
  span from the gateways and the optional Open WebUI (`job="traces"`), for 168
  hours.
- <span class="profile profile-lens">lens</span> **LiteLLM Lens** (optional `lens` profile) contains the agent traces that
  agents upload, with their full content, for `LENS_TRACE_RETENTION_DAYS`.
- **Prometheus** contains every scraped time series and remains the metrics
  source of truth.
- **LiteLLM PostgreSQL** remains the system of record for spend and identity
  data; Grafana reads it through `grafana_ro`.

## Planned improvements

These observability changes are proposed but not yet implemented:

- **Cut log noise at the source.** Once the log alerts have run for a while,
  fix or reclassify the lines they show to be harmless, then remove their
  exclusions from `grafana/alerting/stack-logs.yml` and the Stack health
  dashboard. Known today: give `xberg-egress-proxy` a health check that sends a
  complete request, so Squid stops logging
  `error:transaction-end-before-headers`, and parse the glog severity prefix
  (`I`, `W`, `E`, `F` and the date) in `alloy/config.alloy` before the generic
  level match, so cAdvisor's INFO lines keep level `INFO`. Drop or downgrade a
  line in Alloy only when it is understood: a dropped line cannot be searched
  later.
