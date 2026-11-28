# Observability

[← Back to the README](../README.md#documentation). Run all commands from the repository root.

Commands that use hostname variables such as `$LITELLM_PROD_HOST` expect them
to be loaded first with `eval "$(python3 scripts/maintenance.py stack-env)"`;
see [Public hostnames and `STACK_DOMAIN`](getting-started.md#public-hostnames-and-stack_domain).

Prometheus, Grafana, Loki, and Grafana Alloy are the default observability
set; they run without a profile. Prometheus holds metrics. Alloy sends
stdout/stderr from every Compose service to Loki, and receives the gateways'
standards-based OpenTelemetry spans on `alloy:4317` and writes each span to
Loki as one log line. Grafana shows all three and evaluates the alert rules.

The optional `opensearch` profile adds OpenSearch and OpenSearch Dashboards for
multi-user dashboards, with Data Prepper, the Prometheus and LiteLLM bridge,
and a second collector, `alloy-opensearch`. The default set keeps running
beside it. While the profile runs, the gateways send their spans to
`alloy-opensearch`, and so to OpenSearch Trace Analytics, instead of Loki.

| Telemetry | Default | With the `opensearch` profile |
| --- | --- | --- |
| Metrics | Prometheus, shown in Grafana | Also mirrored into OpenSearch by `opensearch-bridge` |
| Container logs | `alloy` → Loki | `alloy` → Loki, and `alloy-opensearch` → Data Prepper → OpenSearch |
| Gateway spans | `alloy` → Loki (`job="traces"`) | `alloy-opensearch` → Data Prepper → OpenSearch Trace Analytics only |
| On-host D3-mini spans (`d3` profile) | `alloy` → Loki (`job="traces"`) | `alloy` → Loki (`job="traces"`) |
| Alert rules (`grafana/alerting/`) | Grafana | Grafana, and OpenSearch monitors |

## Choose where gateway spans go

The gateways' Compose setting is `OTEL_ENDPOINT=http://alloy:4317`. When a
gateway starts, `litellm/modules/prepare_runtime_config.py` checks whether
`alloy-opensearch` resolves, that is, whether the `opensearch` profile is
running. If it does, the launcher sets `OTEL_ENDPOINT=http://alloy-opensearch:4317`
and prints `Traces: OpenSearch through alloy-opensearch`; otherwise it keeps
Alloy and prints `Traces: Loki through alloy`. The gateways depend on
`alloy-opensearch` with `required: false`, so they start after it when the
profile is enabled and without it otherwise.

The choice is made only at gateway start. After you start or stop the
`opensearch` profile, recreate the gateways so they pick the new collector:

```sh
docker compose --env-file .env --env-file .env.optional \
  --profile prod --profile dev up -d --force-recreate litellm-prod litellm-dev
docker compose logs litellm-prod litellm-dev | grep 'Traces:'
```

Spans go to one store at a time: while the profile runs, new gateway spans
reach OpenSearch only, not Loki. `LITELLM_OTEL_TRACE_EXPORTER` (default
`otlp_grpc`, in `.env`) selects the exporter; set it to `console` only for
debugging, which prints spans to stdout.

## Optional Langfuse profile

With the optional `langfuse` profile, LiteLLM additionally loads its
`langfuse_otel` integration. Open `https://$LANGFUSE_WEB_HOST`, sign in with
the initial administrator account, and select the pre-provisioned **LiteLLM**
project. Public sign-up is disabled (`AUTH_DISABLE_SIGNUP=true`), so only the
initial administrator account can sign in. Keep its credentials in the secrets
manager, and follow the
[Langfuse operator account runbook](environment-variables.md#langfuse-operator-accounts-and-lockout-recovery)
to add operators or recover access. Traces include model, provider, token, cost, timing, and error metadata.
Prompt and response content is deliberately excluded by both
`turn_off_message_logging: true` and
`OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=no_content`. Do not enable
the legacy `langfuse` callback alongside `langfuse_otel`, because doing so
duplicates traces.

When enabled, the callback is global in both LiteLLM profiles, so requests made
by every authenticated LiteLLM user or virtual key are traced to the
administrator project. The trusted pre-call hook replaces any caller-supplied
`trace_user_id`
with a stable HMAC pseudonym derived from the authenticated LiteLLM user ID (or
the authenticated key identity when no user owns the key). It also strips
caller-supplied `langfuse_*` headers and pseudonymizes a supplied `user` field.
The same hook maps the common agent identifiers `session_id`, `conversation_id`,
`thread_id`, and `run_id` from request metadata to Langfuse `session.id`.
LiteLLM's standard `x-litellm-session-id`, `x-session-id`, and
`x-<toolkit>-session-id` headers are also supported. Session identifiers are
validated, removed from exported metadata, and replaced with stable
principal-scoped HMAC identifiers, preventing two authenticated users or keys
from merging traces by supplying the same identifier.

For reliable multi-turn grouping, send one stable identifier on every request in
the logical conversation. The portable OpenAI-compatible form is:

```python
client.chat.completions.create(
    model="your-model",
    messages=[{"role": "user", "content": "Hello"}],
    extra_body={"metadata": {"session_id": conversation_id}},
)
```

When a toolkit supplies no session identifier, the hook uses its propagated OTel
trace ID. If neither exists, it creates a request-scoped fallback so the trace is
still visible in Langfuse Sessions. A request-scoped fallback cannot infer or
merge later turns; clients that need multi-turn sessions must send a stable
identifier or propagate one OTel trace across those calls.
The OTel v2 baggage allowlists are empty, so raw user IDs, key identities, and
client IP metadata are not copied to child spans, and FastAPI server spans are
excluded to prevent request URLs, query strings, user agents, or peer IPs from
reaching Langfuse. Team ID and alias remain on administrator-only generation
traces for team analytics. Rotate
`LANGFUSE_USER_ID_SALT` only when intentionally breaking historical user
correlation.

Per-LiteLLM-user Langfuse UI access is **not available in this OSS deployment**.
Langfuse does not treat `trace_user_id` as an authorization boundary, so a
project viewer can remove a user filter and see every trace in that project.
LiteLLM and Langfuse accounts are not synchronized, and project-level membership
is not available on the installed plan. Supported automated provisioning through
Langfuse organization/SCIM APIs requires Enterprise. Keep the shared Langfuse
project restricted to administrators and operators; do not present a saved user
filter as access isolation.

The production LiteLLM proxy does not require Xberg or an inactive Langfuse
profile to start. When Langfuse is explicitly enabled, LiteLLM waits for its web
service before retaining the optional callbacks in the runtime config. Later
Langfuse outages do not block model requests; their failures remain visible
through service health, callback logs in Loki, and the Prometheus checks shown
in Grafana.

## Optional LiteLLM Lens profile

The optional `lens` profile adds [LiteLLM Lens](lens.md), which reviews the
traces that your *agents* send it and groups recurring failures into findings.
It is not part of the gateway telemetry pipeline: agents upload their own OTLP
traces to `https://$LENS_HOST/v1/traces`, and the gateways only export
content-free spend records for cost matching. Administrators open it from the
LiteLLM dashboard under **Lens**. Lens logs reach Loki like every other
service (`{compose_service="lens"}`), and also OpenSearch while the `opensearch`
profile runs (`log.attributes.compose_service:"lens"`). Prometheus probes its
readiness as job `lens`, and the **LiteLLM Lens is not ready** alert fires when
a running Lens stays unready for five minutes.

## Coding router and on-host D3-mini

`coding-router` decisions travel on the gateways' request spans as
`litellm.routing.*` attributes: the tier, the deciding mechanism (`cause`), the
classifier model, its confidence, any failure reason, and the routed model.
The span log lines that Alloy writes to Loki keep the span name, trace ID,
duration, and status, and of the span attributes only the model, token, and
HTTP status attributes listed in `alloy/config.alloy`, so they do not carry the
`litellm.routing.*` attributes. To analyse routing decisions, run the
`opensearch` profile: the attributes then reach OpenSearch, and its
**Coding Router and D3-mini** dashboard shows them.

With the optional [`d3` profile](d3-mini-on-host.md#observe), Prometheus also
scrapes D3-mini's vLLM metrics (job `d3-mini`), vLLM sends one span per
decision to Alloy, which writes it to Loki (`job="traces"`), and the
**On-host D3-mini is unavailable** alert watches the scrape. D3-mini's spans go
to Loki even while the `opensearch` profile runs, so the OpenSearch dashboard's
span-timing panel for D3-mini stays empty; its metric panels come from
Prometheus through the bridge.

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
| `alloy` | Discovers the stack's own Compose containers through `alloy-docker-proxy` and sends their stdout/stderr to Loki with multi-line entries joined, a normalized `level` label, ANSI colours stripped, and search terms redacted; receives OTLP spans over gRPC on port 4317 and writes one log line per span to Loki with `job="traces"` (`alloy/config.alloy`) |
| `grafana-db-init` | Creates or updates the read-only `grafana_ro` PostgreSQL account for the LiteLLM databases |
| `grafana` | Dashboards, Explore over Prometheus and Loki, and alert evaluation |

To view logs in Grafana:

1. Open Grafana and select **Explore**.
2. Select the **Loki** data source.
3. Open the label browser, choose a label and value to identify a container,
   and run the query. You can add more labels to narrow the stream.

Grafana Alloy provides `compose_project`, `compose_service`, `container`,
`stream` (`stdout` or `stderr`), and `level` labels, plus `job="docker"`. The
OpenSearch log documents of the `opensearch` profile carry the same values
under `log.attributes.*`. For example, run any of these Loki label selectors to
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
waterfall or service map for them. For those, run the `opensearch` profile and
use **Observability → Trace Analytics**.

Grafana provisions five dashboards in the **LiteLLM** folder:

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

It is the only folder: the stack's Grafana alert rules, including the
image-security groups, live there too. `grafana/dashboards/dashboards.yml`
puts every dashboard into it with `foldersFromFilesStructure: false`, so the
one-subdirectory-per-dashboard layout under `grafana/dashboards/` does not
create folders, and the `maintenance.py doctor` contracts reject a second
folder for dashboards or alert groups.

Grafana sign-up (`GRAFANA_ALLOW_SIGN_UP=false`) and anonymous access remain
disabled. Grafana OSS cannot restrict data sources or dashboards per user, so
keep Grafana access limited to operators. When other people need dashboards,
enable the `opensearch` profile and give them OpenSearch Dashboards accounts
with the roles in [Users, roles, and tenants](#users-roles-and-tenants).

### Alerting

`grafana/alerting/` is the single source of the stack's alert rules. Grafana
provisions every rule from it and evaluates them against Prometheus. Rules
carry a `severity` label: `critical`, `warning`, or `info`.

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

With the `opensearch` profile, `opensearch-setup` also converts the same rules
into OpenSearch monitors; see
[OpenSearch alert monitors](#opensearch-alert-monitors). Change a rule only in
`grafana/alerting/`.

## Optional OpenSearch profile: multi-user dashboards

Enable the `opensearch` profile when people other than operators need
dashboards. Grafana OSS cannot restrict data sources or dashboards per user;
the OpenSearch security plugin provides internal users, role-based index and
document/field-level security, read-only users, Global/Private tenants, and an
audit log without a commercial license. Every OpenSearch transport and HTTP
connection uses TLS with a private CA created by `opensearch-certs`; only
Traefik exposes OpenSearch Dashboards.

Set the profile's values in `.env.optional` (`OPENSEARCH_DASHBOARDS_HOST`, the
OpenSearch passwords, `OPENSEARCH_DATASOURCES_MASTER_KEY`,
`OPENSEARCH_SESSION_ID_SALT`, and the sizing, retention, certificate, and
alert-channel settings); `OPENSEARCH_DATABASE_PASSWORD`, the bridge's read-only
LiteLLM database account, stays in `.env`. See
[Environment variables](environment-variables.md). Then start it with the other
profiles and recreate the gateways, as described in
[Choose where gateway spans go](#choose-where-gateway-spans-go):

```sh
docker compose --env-file .env --env-file .env.optional \
  --profile prod --profile dev --profile opensearch up -d
```

`opensearch-preflight` runs first. When a password is empty, the cookie
password is shorter than 32 characters, or the data-source master key is not
exactly 32 characters, it exits with code 64 and a message such as
`Set OPENSEARCH_ADMIN_PASSWORD in .env.optional to use the opensearch profile`,
and nothing else in the profile starts.

Stopping the profile stops its services; their volumes (`opensearch-data`, the
certificate volumes, and `alloy-opensearch-data`) remain until you remove them.

| Component | Role |
| --- | --- |
| `opensearch-preflight` | Checks the profile's secrets before anything else in it starts |
| `opensearch-certs` | Creates the private CA and renews node and admin certificates |
| `opensearch` | Single-node store with security, alerting, ISM, SQL/PPL, observability, and notifications plugins |
| `opensearch-dashboards` | Multi-user UI at `https://${OPENSEARCH_DASHBOARDS_HOST}` |
| `alloy-opensearch` → `data-prepper` | Container stdout/stderr over OTLP into `litellm-logs-*`, with multi-line entries joined, a normalized severity, ANSI colours stripped, search terms redacted, and Traefik access logs parsed into `http.*` fields (`alloy/opensearch.alloy`) |
| LiteLLM → `alloy-opensearch` → `data-prepper` | Content-free OpenTelemetry request, guardrail, model, and database spans into Trace Analytics (`otel-v1-apm-span-*`, `otel-v1-apm-service-map`) |
| `opensearch-bridge` | Prometheus expressions and raw series into `litellm-metrics-*`, alert-rule state into `litellm-alert-state-*`, non-content LiteLLM spend, provider-error, audit, user, team, and key data into `litellm-spend-*`, `litellm-provider-errors-*`, `litellm-audit-*`, and `litellm-entities` |
| `opensearch-setup` | Idempotent provisioning of users, roles, templates, lifecycle policies, the Prometheus direct-query data source, and alert monitors |
| `opensearch-dashboards-setup` | Imports index patterns, visualizations, saved searches, dashboards, and troubleshooting notebooks into the Global tenant |

`opensearch-setup`, `opensearch-dashboards-setup`, and `opensearch-bridge` log
one JSON object per line (`level`, `logger`, `message`, `time`, and `exc_info`
for tracebacks) through python-json-logger with orjson. A traceback therefore
stays in the same log entry as its error, and the level comes first so the
collectors' severity detection reads it. To change verbosity, set
`OPENSEARCH_TOOLS_LOG_LEVEL` (default `INFO`) in the service's environment, for
example in a `docker-compose.override.yml`.

Dashboards in the Global tenant (start at **LiteLLM Overview**):

- **LiteLLM Management Summary** – executive usage, model spend, reliability,
  user/team/key adoption, budget coverage, unassigned spend, administrative
  changes, provider errors, and a directional ROI indication. Request-level,
  distinct-session, realization, hourly-cost, and currency assumptions come
  from `.env`; raw session identifiers are pseudonymized before OpenSearch
  with `OPENSEARCH_SESSION_ID_SALT` (or `LANGFUSE_USER_ID_SALT` when it is
  empty).
- **LiteLLM Stack (dev/prod)** – every panel of the Grafana stack dashboard plus
  tokens, provider latency, time to first token, proxy overhead, proxy status
  codes and exceptions, deployment state, guardrail errors, cache hit ratio,
  and in-flight requests from the upstream LiteLLM dashboard.
- **LiteLLM Cost Attribution**, **LiteLLM Admin Overview**, and **LiteLLM Team
  Costing** – every panel of the matching Grafana SQL dashboards, with
  environment, model, and team filters.
- **Container Logs** – log volume by service and severity, error, warning, and
  stderr lines per Compose service, plus searchable log tables.
- **Traefik Access Logs** – every HTTPS request with router, status, method,
  path, and latency percentiles; error responses and slowest requests.
- **LiteLLM Request Traces** (operators) – requests by route, span latency by
  operation, model calls, guardrail outcomes, database latency by table, error
  spans, and the slowest spans. **Observability → Trace Analytics** adds trace
  waterfalls and the service map.
- **Coding Router and D3-mini** (operators) – `coding-router` decisions by tier
  and deciding mechanism, D3-mini answers versus heuristic fallbacks and their
  reasons, the models chosen, and, with the `d3` profile, D3-mini's request
  rate by HTTP status, latency, queue, and load. Its D3-mini span-timing panel
  stays empty, because D3-mini's spans go to Loki.
- **Infrastructure: Host & Containers**, **Infrastructure: PostgreSQL**, and
  **Infrastructure: Traefik, Probes & Targets** – the core Node Exporter Full,
  cAdvisor, PostgreSQL, Traefik, blackbox, TLS-expiry, and scrape-target panels.
- **Security, Backups & Alerts** – image-security metrics, backup age, and the
  latest state of every alert rule.
- **Metric Explorer** – any mirrored Prometheus metric by name and series.
- **OpenSearch Security Audit** – failed logins, privilege denials, and security
  configuration changes.

Troubleshooting notebooks under **Observability → Notebooks** turn the repository's
tested verification and recovery paths into a top-to-bottom, user-symptom workflow:

1. **Stack First Response** – unavailable UI/API, ingress status, scrape targets,
   service errors, and restarts.
2. **LiteLLM Requests and Integrations** – failed or slow requests, providers,
   routing, guardrails, pgvector, SearXNG, Xberg MCP, and Langfuse.
3. **Missing Logs, Metrics, Traces, or Alerts** – freshness and completeness at
   every producer, collector, bridge, Data Prepper, and OpenSearch layer.
4. **Data, Cost, Backup, and Upgrade Recovery** – PostgreSQL, spend freshness,
   backups, game-day preflight, and guarded rollback paths.
5. **Access, Authentication, and Audit** – 401/403 responses, Dashboards roles,
   tenants, failed logins, and missing privileges.

Each notebook starts with the user-visible symptom, narrows the failing layer with
live PPL, and ends with the smallest matching `verify-litellm-upgrade.py` or
recovery command. PPL cells use OpenSearch's native `QUERY` paragraph schema, so
they execute with the signed-in user's read permissions when the notebook opens;
running them does not require granting shared-dashboard write access. Index
authorization still applies: the first-response notebook needs
`litellm_ops_viewer` or broader, cost/recovery checks need `litellm_viewer` or
`litellm_operator`, and trace and security-audit queries remain operator-only even
though the shared notebook itself is visible in the Global tenant.

Beyond the dashboards, OpenSearch Dashboards provides **Discover** over every
index pattern, **Observability → Logs** (PPL, for example
``source = litellm-logs-* | where `log.attributes.stream` = 'stderr'``),
**Observability → Metrics** and PPL over every Prometheus series through the
registered `prometheus` data source (for example
`source = prometheus.query_range('rate(litellm_requests_metric_total[5m])', now() - 1h, now(), '1m')`),
**Query Workbench**, **Notebooks**, **Reporting**, **Anomaly Detection**, and
**Alerting**. The PromQL expressions and raw-series selectors stored in
OpenSearch are defined in `opensearch/tools/metrics.yml`.

### Users, roles, and tenants

Sign in as `admin` and create people under **Security → Internal users**, or
connect an external identity provider through the security plugin's
`config.yml`. Map users to the provisioned roles:

| Role | Grants |
| --- | --- |
| `litellm_viewer` | Read logs, metrics, alert state, spend, provider errors, and entities; Global tenant read-only |
| `litellm_ops_viewer` | Read logs, metrics, and alert state only (no cost or identity data) |
| `litellm_cost_viewer` | Read spend, provider errors, and entities only |
| `litellm_operator` | Read everything above plus LiteLLM request traces and the LiteLLM and OpenSearch audit trails; edit shared dashboards |
| `litellm_dashboards_read_only` | Hides editing UI in OpenSearch Dashboards |

Every human user also needs the built-in `kibana_user` role. Add the built-in
`alerting_read_access` or `alerting_full_access` roles for alert visibility or
management. For example, a read-only team lead:

```sh
curl --cacert ca.pem -u "admin:${OPENSEARCH_ADMIN_PASSWORD}" -X PUT \
  https://opensearch:9200/_plugins/_security/api/internalusers/alice \
  -H 'Content-Type: application/json' \
  -d '{"password":"<16+ chars>","opendistro_security_roles":["kibana_user","litellm_viewer","litellm_dashboards_read_only"]}'
```

The same call is easier through **Security → Internal users** in the UI. To
limit someone to one team's costs, create a role with document-level security,
for example index pattern `litellm-spend-*` with the DLS query
`{"term": {"team_id": "demo-team-atlas"}}`. The Admin Overview dashboard
exposes identities, budgets, key aliases, and audit activity; grant it only to
operators. Private tenants let each user build personal dashboards without
affecting the shared Global tenant.

### OpenSearch alert monitors

With the `opensearch` profile, `opensearch-setup` translates every rule in
`grafana/alerting/` into an OpenSearch Alerting monitor named
`[LiteLLM] <rule title>`, so the Grafana files remain the single source of
truth. A monitor fires only after its rule's condition held for the full
Grafana `for` duration, honoring the rule's `noDataState` and `execErrState`.
Four extra monitors fire when alert-rule evaluation, Prometheus metrics,
container logs, or LiteLLM trace spans stop reaching OpenSearch.

The repository contains no notification credentials. Create a channel under
**Notifications → Channels** (Slack, Microsoft Teams, Chime, email, SNS, or a
webhook), copy its ID into `OPENSEARCH_ALERT_CHANNEL_ID` in `.env.optional`,
and re-run `opensearch-setup` to attach it to every monitor with a one-hour
throttle:

```sh
docker compose --env-file .env --env-file .env.optional \
  --profile opensearch up -d opensearch-setup
```

Without a channel, alerts are visible under **Alerting** but notify no one.

### Rotation and recovery

`opensearch-setup` re-applies the service passwords from `.env.optional` on
every run using the private admin certificate, so rotate a service password by
updating `.env.optional` and running:

```sh
docker compose --env-file .env --env-file .env.optional --profile opensearch \
  up -d --force-recreate opensearch-setup
docker compose --env-file .env --env-file .env.optional --profile opensearch \
  up -d --force-recreate opensearch-dashboards data-prepper opensearch-bridge
```

Users created in the UI are not overwritten. `opensearch-certs` renews node and
admin certificates 30 days before expiry whenever it runs. OpenSearch volumes are
not part of the database backup; use OpenSearch snapshots if the observability
history itself must be recoverable. The LiteLLM usage indices can always be
rebuilt from PostgreSQL by deleting `litellm-bridge-state` and restarting
`opensearch-bridge`.

## Management views across the stack

Use the provisioned management summaries as the executive entry point, then
drill into each product's native view. This avoids duplicating sensitive trace
content or creating competing calculations:

| Tool | Management use | Scope and limitation |
| --- | --- | --- |
| Grafana | **LiteLLM Management Summary** in the **LiteLLM** folder | Default operator-only summary with request/session contribution breakdown and direct read-only PostgreSQL queries |
| OpenSearch Dashboards (`opensearch` profile) | **LiteLLM Management Summary** in the Global tenant | Multi-user summary with role-controlled usage, governance, reliability, and the environment-managed ROI scenario |
| LiteLLM Admin UI | Native Usage, Models, Teams, Users, Keys, and Budgets pages | System-of-record operational administration and entity-level drill-down; no separate provisioned dashboard is required |
| Langfuse | Native project dashboard, usage, latency, score, and trace analytics | Administrator/operator trace-quality and adoption drill-down; it is not an authorization-safe per-user management portal in this OSS deployment |
| LiteLLM Lens (`lens` profile) | Agent traces, investigations, findings, and datasets in the LiteLLM dashboard | Agent-quality review for the teams that instrument their agents; it sees only the traces agents upload, not every gateway request |
| Prometheus | Expression browser and source metrics for usage, reliability, and infrastructure | Diagnostic source of truth rather than a curated management dashboard; use Grafana or OpenSearch for reviewed summaries |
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
the read-only `LiteLLM_ManagementROIConfig` table. With the `opensearch`
profile, also recreate `opensearch-bridge` and rerun
`opensearch-dashboards-setup`.

## Demonstration data and telemetry stores

D3 classifier and dev BGE-M3 embedding calls flow through LiteLLM and therefore
use the normal LiteLLM request, failure, latency, spend-log, and trace surfaces.
The external GPU host is intentionally not scraped across the trust boundary by
this Compose stack; its owner must monitor GPU memory, utilization, temperature,
process readiness, and D3's TLS certificate expiry.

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
  span from the gateways and the on-host D3-mini (`job="traces"`), for 168
  hours.
- **OpenSearch** (optional `opensearch` profile) contains container logs, the
  gateways' spans while the profile runs, mirrored metrics, alert-rule state,
  non-content copies of LiteLLM usage data, and the OpenSearch security audit
  log.
- **Langfuse** contains content-redacted LiteLLM request traces.
- **LiteLLM Lens** (optional `lens` profile) contains the agent traces that
  agents upload, with their full content, for `LENS_TRACE_RETENTION_DAYS`.
- **Prometheus** contains every scraped time series and remains the metrics
  source of truth.
- **LiteLLM PostgreSQL** remains the system of record for spend and identity
  data; Grafana reads it through `grafana_ro`, and OpenSearch holds read-only
  copies.
