<!-- human-version-of: docs/observability.md sha256: 94343993af9e0326301235ba712cbd6897a6bf7535dbec3957c55ea6d104ba83 -->

# Observability

[← Back to the README](../README.md#documentation). Run all commands from the repository root.

This page explains where the stack's logs, metrics, and traces go, which UI
shows them, and who may see what. Read it when you look for telemetry, give
someone access to dashboards, set up alert notifications, or enable the
optional Langfuse or Lens profiles.

Commands that use hostname variables such as `$LITELLM_PROD_HOST` expect them
to be loaded first with `eval "$(python3 scripts/maintenance.py stack-env)"`;
see [Public hostnames and `STACK_DOMAIN`](getting-started.md#public-hostnames-and-stack_domain).

At a glance:

- Prometheus, Grafana, Loki, and Grafana Alloy are the default observability
  set. They run without a profile.
- Prometheus holds the metrics.
- Alloy sends stdout/stderr from every Compose service to Loki.
- Alloy also receives the gateways' OpenTelemetry spans on `alloy:4317` and
  writes each span to Loki as one log line.
- Grafana shows all three and evaluates the alert rules.
- Grafana is the stack's dashboard UI.

| Telemetry | Where it goes |
| --- | --- |
| Metrics | Prometheus, shown in Grafana |
| Container logs | `alloy` → Loki |
| Gateway spans | `alloy` → Loki (`job="traces"`) |
| On-host D3-mini spans (`d3` profile) | `alloy` → Loki (`job="traces"`) |
| Alert rules (`grafana/alerting/`) | Grafana |

## Choose where gateway spans go

In Compose, the gateways' setting is `OTEL_ENDPOINT=http://alloy:4317`. Both
gateways always send their spans to Alloy, which writes them to Loki
(`job="traces"`).

`LITELLM_OTEL_TRACE_EXPORTER` (default `otlp_grpc`, in `.env`) selects the
exporter. Set it to `console` only for debugging; it then prints spans to
stdout instead. Recreate the gateways after you change it.

## Optional Langfuse profile

With the optional `langfuse` profile, LiteLLM also loads its
`langfuse_otel` integration.

### Sign in

1. Open `https://$LANGFUSE_WEB_HOST`.
2. Sign in with the initial administrator account.
3. Select the pre-provisioned **LiteLLM** project.

Public sign-up is disabled (`AUTH_DISABLE_SIGNUP=true`), so only the initial
administrator account can sign in. Keep its credentials in the secrets manager.
To add operators or recover access, follow the
[Langfuse operator account runbook](environment-variables.md#langfuse-operator-accounts-and-lockout-recovery).

### What traces contain

Traces include model, provider, token, cost, timing, and error metadata.
Prompt and response content is deliberately excluded by both
`turn_off_message_logging: true` and
`OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=no_content`.

!!! warning
    Do not enable the legacy `langfuse` callback alongside `langfuse_otel`:
    doing so duplicates traces.

### How users and sessions are pseudonymized

When enabled, the callback is global in both LiteLLM profiles. Requests made by
every authenticated LiteLLM user or virtual key are traced to the administrator
project.

The trusted pre-call hook:

- replaces any caller-supplied `trace_user_id` with a stable HMAC pseudonym
  derived from the authenticated LiteLLM user ID (or the authenticated key
  identity when no user owns the key);
- strips caller-supplied `langfuse_*` headers;
- pseudonymizes a supplied `user` field; and
- maps the common agent identifiers `session_id`, `conversation_id`,
  `thread_id`, and `run_id` from request metadata to Langfuse `session.id`.

LiteLLM's standard `x-litellm-session-id`, `x-session-id`, and
`x-<toolkit>-session-id` headers are also supported.

Session identifiers are validated, removed from exported metadata, and replaced
with stable principal-scoped HMAC identifiers. That stops two authenticated
users or keys from merging traces by supplying the same identifier.

### Group multi-turn conversations

For reliable multi-turn grouping, send one stable identifier on every request
in the logical conversation. The portable OpenAI-compatible form is:

```python
client.chat.completions.create(
    model="your-model",
    messages=[{"role": "user", "content": "Hello"}],
    extra_body={"metadata": {"session_id": conversation_id}},
)
```

When a request has no session identifier:

1. If a toolkit supplies none, the hook uses its propagated OTel trace ID.
2. If neither exists, the hook creates a request-scoped fallback, so the trace
   is still visible in Langfuse Sessions.

A request-scoped fallback cannot infer or merge later turns. Clients that need
multi-turn sessions must send a stable identifier, or propagate one OTel trace
across those calls.

### What stays out of Langfuse

- The OTel v2 baggage allowlists are empty, so raw user IDs, key identities,
  and client IP metadata are not copied to child spans.
- FastAPI server spans are excluded, so request URLs, query strings, user
  agents, or peer IPs do not reach Langfuse.

Team ID and alias remain on administrator-only generation traces for team
analytics.

Rotate `LANGFUSE_USER_ID_SALT` only when you intend to break historical user
correlation.

### No per-user access in Langfuse

Per-LiteLLM-user Langfuse UI access is **not available in this OSS
deployment**:

- Langfuse does not treat `trace_user_id` as an authorization boundary, so a
  project viewer can remove a user filter and see every trace in that project.
- LiteLLM and Langfuse accounts are not synchronized.
- Project-level membership is not available on the installed plan.
- Supported automated provisioning through Langfuse organization/SCIM APIs
  requires Enterprise.

Keep the shared Langfuse project restricted to administrators and operators. Do
not present a saved user filter as access isolation.

### Startup and outages

The production LiteLLM proxy does not require Xberg or an inactive Langfuse
profile to start. When Langfuse is explicitly enabled, LiteLLM waits for its
web service before it keeps the optional callbacks in the runtime config.

Later Langfuse outages do not block model requests. Their failures stay visible
through service health, callback logs in Loki, and the Prometheus checks shown
in Grafana.

## Optional LiteLLM Lens profile

The optional `lens` profile adds [LiteLLM Lens](lens.md), which reviews the
traces that your *agents* send it and groups recurring failures into findings.

Lens is not part of the gateway telemetry pipeline:

- Agents upload their own OTLP traces to `https://$LENS_HOST/v1/traces`.
- The gateways only export content-free spend records for cost matching.

Administrators open it from the LiteLLM dashboard under **Lens**. It is
monitored like the other services:

- Lens logs reach Loki like every other service (`{compose_service="lens"}`).
- Prometheus probes its readiness as job `lens`.
- The **LiteLLM Lens is not ready** alert fires when a running Lens stays
  unready for five minutes.

## Coding router and on-host D3-mini

`coding-router` decisions travel on the gateways' request spans as
`litellm.routing.*` attributes:

- the tier;
- the deciding mechanism (`cause`);
- the classifier model;
- its confidence;
- any failure reason; and
- the routed model.

!!! note "Loki span lines leave out the routing details"
    The span log lines that Alloy writes to Loki keep the span name, trace ID,
    duration, and status. Of the span attributes, they keep only the model,
    token, and HTTP status attributes listed in `alloy/config.alloy`. So they
    do not carry the `litellm.routing.*` attributes.

With the optional [`d3` profile](d3-mini-on-host.md#observe):

- Prometheus also scrapes D3-mini's vLLM metrics (job `d3-mini`);
- vLLM sends one span per decision to Alloy, which writes it to Loki
  (`job="traces"`); and
- the **On-host D3-mini is unavailable** alert watches the scrape.

## Grafana, Loki, and Alloy: the default observability platform

Grafana, Loki, Alloy, and Prometheus start with every deployment.

- Grafana is at `https://${GRAFANA_HOST}` (default `grafana.${STACK_DOMAIN}`,
  set in `.env`), behind Traefik.
- It provisions the data sources in `grafana/datasources/`: Prometheus, Loki,
  and read-only PostgreSQL for production and development. PostgreSQL is read
  through the `grafana_ro` account that `grafana-db-init` creates.
- It provisions the dashboards in `grafana/dashboards/` and the alert rules in
  `grafana/alerting/`.
- Its settings live in `.env`: `GRAFANA_ADMIN_PASSWORD`,
  `GRAFANA_SECURITY_SECRET_KEY`, `GRAFANA_DATABASE_USER`,
  `GRAFANA_DATABASE_PASSWORD`, and `GRAFANA_ALLOW_SIGN_UP`. See
  [Environment variables](environment-variables.md).

### Default components

| Component | Role |
| --- | --- |
| `prometheus` | Scrapes the gateways, exporters, cAdvisor, Node Exporter, and blackbox probes; the metrics source of truth |
| `loki` | Stores container log lines and span log lines; retention is 168 hours (`loki/config.yml`) |
| `alloy` | Discovers the stack's own Compose containers through `alloy-docker-proxy` and sends their stdout/stderr to Loki with multi-line entries joined, a normalized `level` label, ANSI colours stripped, and search terms redacted; receives OTLP spans over gRPC on port 4317 and writes one log line per span to Loki with `job="traces"` (`alloy/config.alloy`) |
| `grafana-db-init` | Creates or updates the read-only `grafana_ro` PostgreSQL account for the LiteLLM databases |
| `grafana` | Dashboards, Explore over Prometheus and Loki, and alert evaluation |

### View logs in Grafana

1. Open Grafana and select **Explore**.
2. Select the **Loki** data source.
3. Open the label browser, choose a label and value to identify a container,
   and run the query. You can add more labels to narrow the stream.

Grafana Alloy provides `compose_project`, `compose_service`, `container`,
`stream` (`stdout` or `stderr`), and `level` labels, plus `job="docker"`.

For example, run any of these Loki label selectors to show all discovered
container streams, one Compose service, or one service's stderr:

```logql
{compose_service=~".+"}
{compose_project="litellm-stack", compose_service="litellm-prod"}
{compose_service="litellm-prod", stream="stderr"}
```

Append a line filter when useful, for example
`{compose_service="litellm-prod"} |= "error"`.

Label values reflect the currently running profile and services. Use the label
browser rather than assuming that every example value is present.

### View spans in Grafana

Spans are under `job="traces"`. Each line holds the span name, trace ID,
duration, and status. When the span has them, it also holds
`gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.usage.input_tokens`,
`gen_ai.usage.output_tokens`, and `http.response.status_code`.

LiteLLM sends no prompt or response text
(`OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=no_content`).

For example, show all span lines, or the spans of one trace:

```logql
{job="traces"}
{job="traces"} |= "<trace ID>"
```

These span lines are searchable logs, not a trace store. Grafana shows no trace
waterfall or service map for them.

### Grafana dashboards

Grafana provisions five dashboards in the **LiteLLM** folder:

| Dashboard | What it is for |
| --- | --- |
| **LiteLLM Management Summary** | Executive usage, cost, reliability, governance, and directional ROI. It displays both successful-request and distinct-successful-session contributions plus the active `.env` assumptions. |
| **LiteLLM Stack (dev/prod)** | Request, latency, failure, spend, deployment, and guardrail metrics. |
| **LiteLLM Cost Attribution** | Model, key, token, and request-level cost. |
| **LiteLLM Admin Overview** | Users, usable keys, teams, budgets, spend by user/team, provider errors, and audit changes. Its database selector switches between production and development. |
| **LiteLLM Team Costing** | Per-team spend, requests, tokens, models, member attribution, and expensive requests. Select any current team; new teams appear automatically. |

That's the only folder. The stack's alert rules, including the image-security
ones, are in it too. Every dashboard file sits in its own subdirectory under
`grafana/dashboards/`, but those subdirectories don't become folders, and
`maintenance.py doctor` fails if a second folder appears.

!!! warning "Keep Grafana for operators"
    Grafana is the stack's dashboard UI. Grafana sign-up
    (`GRAFANA_ALLOW_SIGN_UP=false`) and anonymous access remain disabled.
    Grafana OSS cannot restrict data sources or dashboards per user, so keep
    Grafana access limited to operators.

### Alerting

`grafana/alerting/` is the single source of the stack's alert rules. Grafana
provisions every rule from it and evaluates them against Prometheus. Grafana is
the only place the rules are evaluated, so change a rule only in
`grafana/alerting/`. Each rule has a `severity` label: `critical`, `warning`,
or `info`.

### Microsoft Teams notifications

To get **critical** alerts in a Microsoft Teams channel:

1. In Teams, add the workflow **Post to a channel when a webhook request is
   received** to the channel and copy the URL it gives you.
2. Put it in `.env` as `GRAFANA_TEAMS_WEBHOOK_URL`. Treat it as a secret.
3. Recreate Grafana: `docker compose up -d --force-recreate grafana`.

| `GRAFANA_TEAMS_WEBHOOK_URL` | What happens |
| --- | --- |
| Set (`https://` only) | Grafana creates a **Microsoft Teams** contact point and sends every critical alert there, when it fires and when it clears. Warning and info alerts only show in Grafana. |
| Empty (the default) | No notifications. Alerts only show in Grafana. |
| Removed after it was set | On the next start, Grafana deletes the Teams contact point and stops notifying the channel. |

If the URL isn't `https://`, or has spaces, quotes, `$`, backquotes, or
backslashes, Grafana won't start and says why in its log.

While the URL is set, the notification policy comes from the repository and
can't be edited in the Grafana UI. To send alerts somewhere else instead,
leave the variable empty and set up your own contact point and policy in
Grafana.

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

### Configure the ROI estimate

The ROI panels are **indications, not booked savings**. Configure these in
`.env`:

- `ROI_MINUTES_SAVED_PER_REQUEST`
- `ROI_MINUTES_SAVED_PER_SESSION`
- `ROI_VALUE_REALIZATION_FACTOR`
- `ROI_LOADED_HOURLY_COST`
- `ROI_CURRENCY`

How the estimate works:

- The formula adds the successful-request and distinct-successful-session
  contributions. Set either minutes value to zero when both represent the same
  saved work, or the estimate will double count it.
- The default session value is zero until a local session-level measurement
  exists.
- The loaded hourly cost and LiteLLM model spend must be expressed in the same
  configured currency.
- The calculation subtracts direct model spend, but does not include platform
  labor, hardware, licensing, change-management, review time, or the cost of
  incorrect output.

Validate both minutes values and realization through sampled local workflows
(particularly for regional labor costs). Compare the result with
finance-approved costs before you use it in a business case.

Changes take effect after you rerun `postgres-init`. Grafana reads the applied
values from the read-only `LiteLLM_ManagementROIConfig` table.

## Demonstration data and telemetry stores

D3 classifier and dev BGE-M3 embedding calls flow through LiteLLM. They
therefore use the normal LiteLLM request, failure, latency, spend-log, and
trace surfaces.

!!! note "The external GPU host is not monitored here"
    The external GPU host is intentionally not scraped across the trust
    boundary by this Compose stack. Its owner must monitor GPU memory,
    utilization, temperature, process readiness, and D3's TLS certificate
    expiry.

### Demonstration teams and users

The development profile automatically seeds two persistent demonstration teams
and four users after its database schema is ready. Production seeds the same
data only when the explicit `demo` profile is enabled:

- **Demo Team Atlas**: Demo Alice and Demo Bob
- **Demo Team Orion**: Demo Carol and Demo Dave

The seed also adds blocked, non-authenticating placeholder key records and
twelve content-free spend rows. The admin and team dashboards then render
useful test data without exposing a usable credential.

The seed is idempotent:

- Development refreshes it when that profile starts.
- Production refreshes it only when the `demo` profile is explicitly started.
- Existing seeded rows remain in the persistent database until they are
  intentionally removed or expire.

### Which store holds what

Use each observability store for its intended telemetry:

| Store | Contents |
| --- | --- |
| **Loki** | Raw container log lines, and one content-free log line per span from the gateways and the on-host D3-mini (`job="traces"`), for 168 hours. |
| **Langfuse** | Content-redacted LiteLLM request traces. |
| **LiteLLM Lens** (optional `lens` profile) | The agent traces that agents upload, with their full content, for `LENS_TRACE_RETENTION_DAYS`. |
| **Prometheus** | Every scraped time series; it remains the metrics source of truth. |
| **LiteLLM PostgreSQL** | It remains the system of record for spend and identity data; Grafana reads it through `grafana_ro`. |
