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
Grafana is the stack's dashboard UI.

| Telemetry | Where it goes |
| --- | --- |
| Metrics | Prometheus, shown in Grafana |
| Container logs | `alloy` → Loki |
| Gateway spans | `alloy` → Loki (`job="traces"`) |
| On-host D3-mini spans (`d3` profile) | `alloy` → Loki (`job="traces"`) |
| Open WebUI request spans (`openwebui` profile) | `alloy` → Loki (`job="traces"`, `svc=open-webui`) |
| Open WebUI metrics (`openwebui` profile) | OTLP → `alloy` → Prometheus remote write (`job="open-webui"`) |
| Alert rules (`grafana/alerting/`) | Grafana |

## Choose where gateway spans go

The gateways' Compose setting is `OTEL_ENDPOINT=http://alloy:4317`, so both
gateways always send their spans to Alloy, which writes them to Loki
(`job="traces"`). `LITELLM_OTEL_TRACE_EXPORTER` (default `otlp_grpc`, in
`.env`) selects the exporter; set it to `console` only for debugging, which
prints spans to stdout instead. Recreate the gateways after changing it.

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
service (`{compose_service="lens"}`). Prometheus probes its
readiness as job `lens`, and the **LiteLLM Lens is not ready** alert fires when
a running Lens stays unready for five minutes.

## Optional Open WebUI profile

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
`openwebui-xberg`) and the **Open WebUI is not ready** alert.

## Claude routers and on-host D3-mini

Decisions of `claude-router` and its high- and max-complexity versions travel
on the gateways' request spans as
`litellm.routing.*` attributes: the tier, the deciding mechanism (`cause`), the
classifier model, its confidence, any failure reason, and the routed model.
The span log lines that Alloy writes to Loki keep the span name, trace ID,
duration, and status, and of the span attributes only the model, token, and
HTTP status attributes listed in `alloy/config.alloy`, so they do not carry the
`litellm.routing.*` attributes.

With the optional [`d3` profile](d3-mini-on-host.md#observe), Prometheus also
scrapes D3-mini's vLLM metrics (job `d3-mini`), vLLM sends one span per
decision to Alloy, which writes it to Loki (`job="traces"`), and the
**On-host D3-mini is unavailable** alert watches the scrape.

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

Grafana provisions five dashboards in the **LiteLLM** folder, and one in the
**Open WebUI** folder (see [Optional Open WebUI profile](#optional-open-webui-profile)):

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

### Alerting

`grafana/alerting/` is the single source of the stack's alert rules. Grafana
provisions every rule from it and evaluates them against Prometheus; Grafana
is the only place the rules are evaluated. Change a rule only in
`grafana/alerting/`. Rules carry a `severity` label: `critical`, `warning`, or
`info`.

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
| Langfuse | Native project dashboard, usage, latency, score, and trace analytics | Administrator/operator trace-quality and adoption drill-down; it is not an authorization-safe per-user management portal in this OSS deployment |
| LiteLLM Lens (`lens` profile) | Agent traces, investigations, findings, and datasets in the LiteLLM dashboard | Agent-quality review for the teams that instrument their agents; it sees only the traces agents upload, not every gateway request |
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
- **Langfuse** contains content-redacted LiteLLM request traces.
- **LiteLLM Lens** (optional `lens` profile) contains the agent traces that
  agents upload, with their full content, for `LENS_TRACE_RETENTION_DAYS`.
- **Prometheus** contains every scraped time series and remains the metrics
  source of truth.
- **LiteLLM PostgreSQL** remains the system of record for spend and identity
  data; Grafana reads it through `grafana_ro`.
