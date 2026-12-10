# Environment variable reference

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

This document is the operator reference for configuration accepted by the
LiteLLM stack. Copy `.env.example` to `.env` for the core stack. When enabling
LiteLLM Lens, Open WebUI, or the image-security monitor, also copy
`.env.optional.example` to `.env.optional`. Replace every required placeholder
and review every default before deployment.

## Conventions

| Term | Meaning |
| --- | --- |
| Required | Compose rejects the configuration when the value is absent. |
| Optional | The stack uses the documented default when the value is absent. |
| Secret | Confidential value. Store it in a secrets manager for production and never commit it. |
| Sensitive | Operationally sensitive value that is not an authentication secret. Restrict write access. |
| Recreate | Run `docker compose up -d --force-recreate` for affected services after changing the value. |

Values in `.env` and `.env.optional` are strings. Boolean values use `true` or
`false` unless a component explicitly requires the documented spelling. Byte
sizes use Docker/Prometheus units such as `512m`, `2g`, or `10GB`. Durations use
units such as `30s`, `15m`, or `15d`.

## Stack identity, routing, and shared defaults

| Variable | Requirement / default | Format | Description and guidance |
| --- | --- | --- | --- |
| `COMPOSE_PROJECT_NAME` | Optional: `litellm-stack` | Docker Compose project name | Prefixes containers, networks, and volumes and is used by image-security inventory. Changing it creates a logically separate stack and new named volumes. Use lowercase letters, digits, hyphens, and underscores. |
| <span class="profile profile-security">security</span> `STACK_TIMEZONE` | Optional: `Europe/Berlin` | IANA timezone | Central European local time with automatic CET/CEST daylight-saving transitions. Used by the image-security scheduler. Keep an IANA region name rather than fixed `CET`, which cannot represent all civil-time transitions safely. |
| `LOG_MAX_SIZE` | Optional: `10m` | Docker size | Maximum size of one container JSON log file before rotation. Lower values reduce disk spikes; higher values retain more local troubleshooting context. |
| `LOG_MAX_FILE` | Optional: `3` | Positive integer | Number of rotated JSON log files retained per container. Total upper bound is approximately `LOG_MAX_SIZE * LOG_MAX_FILE` per container. |
| `DOCKER_SOCKET_PROXY_LOG_LEVEL` | Optional: `warning` | `debug`, `info`, `warning`, `error`, or `critical` | Shared log level for the restricted Docker socket proxies. Avoid `debug` in routine production because it increases noise and may reveal operational metadata. |
| `TRAEFIK_TLS_CERT_FILE` | Optional: `./traefik/certs/litellm-stack.pem` | Host file path | Certificate chain delivered to the on-prem host. The file is bind-mounted read-only as `/certs/tls.crt`. Use an absolute path when the certificate delivery agent writes outside the repository. Include intermediates in server-first order when required by the issuing CA. |
| `TRAEFIK_TLS_KEY_FILE` | Optional: `./traefik/certs/litellm-stack-key.pem` | Host file path; secret | Private key matching the delivered certificate. Restrict host permissions to the deployment account and Docker daemon. Never commit or copy it into images. The file is bind-mounted read-only as `/certs/tls.key`. |
| `STACK_DOMAIN` | Required; example: `example.test` | DNS domain | Base domain of the deployment. Every public `*_HOST` example value is `<service>.${STACK_DOMAIN}`, so a new environment normally changes only this value. Docker Compose and the maintenance scripts expand the reference identically; Compose refuses to render without it. Use a domain you control and can issue certificates for; `.test` is reserved for local testing. Print every resolved hostname with `python3 scripts/maintenance.py env`. |
| <span class="profile profile-prod">prod</span> `LITELLM_PROD_HOST` | Required; example: `llm.${STACK_DOMAIN}` | DNS hostname or `${STACK_DOMAIN}` reference | Public Traefik hostname and advertised base URL for the production-profile LiteLLM proxy. It must be covered by the TLS certificate. Do not include a scheme or path. |
| <span class="profile profile-dev">dev</span> `LITELLM_DEV_HOST` | Required; example: `llm-dev.${STACK_DOMAIN}` | DNS hostname or `${STACK_DOMAIN}` reference | Public Traefik hostname and advertised base URL for the development-profile LiteLLM proxy. It must be covered by the TLS certificate. |
| `GRAFANA_HOST` | Required; example: `grafana.${STACK_DOMAIN}` | DNS hostname or `${STACK_DOMAIN}` reference | Public Traefik hostname and root URL of Grafana, the default dashboard and alerting UI. It must be covered by the TLS certificate. Changing it can invalidate generated links and browser sessions. |
| <span class="profile profile-docs">docs</span> `DOCS_HOST` | Optional: `gateway-deployment-docs.${STACK_DOMAIN}` | DNS hostname or `${STACK_DOMAIN}` reference | Used only by the optional `docs` profile: public Traefik hostname of the [documentation site](documentation-site.md#serve-the-site-from-the-stack) built into the `docs` image. It must be covered by the TLS certificate. The site has no sign-in, so anyone who can reach Traefik can read it. Export `STACK_REPOSITORY_REVISION` before building the image so the pages name the deployed commit; see [Documentation site](documentation-site.md#serve-the-site-from-the-stack). |
| <span class="profile profile-lens">lens</span> `LENS_HOST` | Optional: `lens.${STACK_DOMAIN}` | DNS hostname or `${STACK_DOMAIN}` reference | Used only by the optional `lens` profile: public Traefik hostname of LiteLLM Lens (`LENS_PUBLIC_URL`) and the trace upload address the gateways show to agent exporters (`LITELLM_LENS_PUBLIC_URL`). It must be covered by the TLS certificate and reachable by the agents that send traces. Changing it invalidates Lens browser sessions and the address in existing agent configurations. |
| <span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span> `OPENWEBUI_HOST` | Optional: `chat.${STACK_DOMAIN}` | DNS hostname or `${STACK_DOMAIN}` reference | Used only by the optional `openwebui` profile: public Traefik hostname of Open WebUI (`WEBUI_URL` and its CORS origin). It must be covered by the TLS certificate. Changing it signs users out, because Open WebUI's secure cookies belong to the old name. |

Public hostnames have no hard-coded fallback in the Compose files or scripts.
Keep the `${STACK_DOMAIN}` reference to follow the naming convention, or replace
an individual value with a full hostname (no scheme, port, or path) when a
service needs a name outside that domain. The optional-profile hostnames are
read from `.env.optional` and default to the `.env.optional.example` values, so
they also follow `STACK_DOMAIN` unless overridden. `check game-day` fails
when a rendered Traefik `Host()` rule is not a valid DNS hostname, for example
`llm.` from an empty `STACK_DOMAIN`.

Changing a hostname requires recreation of every service that consumes that
hostname, plus coordinated updates to DNS or local host resolution, TLS
certificates, firewall policy, and clients. Traefik watches Docker labels and
discovers recreated routed services automatically.

## Data sovereignty and provider models

`DATA_SOVEREIGNTY_REGION` locks the stack to one region. Every other variable in
this section is optional: a provider is enabled only when its model list is
set, and then all of that provider's variables marked "with models" are
required. `prepare_runtime_config.py` wires the models into both gateways and
refuses to start when a value is missing or a location falls outside the
region. Recreate `litellm-prod` and `litellm-dev` after any change. Allowed
locations, model-name aliases, and provider-side controls are in
[Data sovereignty and regional models](data-sovereignty.md).

| Variable | Requirement / default | Format | Description and guidance |
| --- | --- | --- | --- |
| `DATA_SOVEREIGNTY_REGION` | Required; example: `eu` | `eu` or `us` | Region every cloud model must stay in. Changing it changes which provider locations are accepted. |
| `BEDROCK_MODELS` | Optional: empty (Bedrock off) | Comma-separated Bedrock model IDs without a routing prefix, each optionally `name=ID` | Example: `anthropic.claude-sonnet-5-5`. The region's geographic inference profile (`eu.` or `us.`) is added for you. |
| `BEDROCK_AWS_REGION` | With models | AWS Region code | Source Region for the inference profile, for example `eu-central-1`. Only sources whose routing stays in the region are accepted. |
| `BEDROCK_ACCESS_KEY_ID`, `BEDROCK_SECRET_ACCESS_KEY` | With models; secret | AWS IAM access key pair | Credentials of a dedicated IAM user allowed only `bedrock:InvokeModel*` on the region's inference profiles. Rotate by creating a second key, recreating both gateways, then deleting the old key. |
| `AZURE_OPENAI_DEPLOYMENTS` | Optional: empty (Azure off) | Comma-separated deployment names, each optionally `name=deployment` | Deployments must be `DataZoneStandard` or `Standard`, never `GlobalStandard`. |
| `AZURE_OPENAI_REGION` | With deployments | Azure region name, for example `swedencentral` | Declared region of the Azure OpenAI resource, checked against the region table. Keep it accurate; the endpoint does not reveal the region. |
| `AZURE_OPENAI_API_BASE` | With deployments; sensitive | `https://<resource>.openai.azure.com` | Endpoint of that resource. |
| `AZURE_OPENAI_API_KEY` | With deployments; secret | Azure-issued key | Rotate by switching to the second key, recreating both gateways, then regenerating the first. |
| `AZURE_OPENAI_API_VERSION` | Optional: `2025-04-01-preview` | Azure OpenAI data-plane API version | Change only after checking it against the deployed models. |
| `VERTEX_MODELS` | Optional: empty (Vertex off) | Comma-separated Vertex AI model IDs, each optionally `name=ID` | Example: `gemini-3.5-flash`. |
| `VERTEX_LOCATION` | With models | `eu`, `us`, or a single region | Multi-region or single region inside the region; `global` is rejected. |
| `VERTEX_PROJECT` | With models; sensitive | Google Cloud project ID | Project billed for Vertex AI. Restrict its resource locations to the region with an organization policy. |
| `VERTEX_CREDENTIALS_FILE` | With models; secret | File name inside `PROVIDER_SECRETS_DIR` | Service-account key with only `roles/aiplatform.user`, readable by UID 65532 (`chown 65532:65532`, `chmod 0400`). The gateway fails to start if the file is missing. Rotate by replacing the file and recreating both gateways, then deleting the old key. |
| `PROVIDER_SECRETS_DIR` | Optional: `./litellm/provider-secrets` | Host directory path | Mounted read-only at `/app/secrets` in both gateways; ignored by Git. |
| `MODEL_EFFORT_VARIANTS` | Optional: empty | Comma-separated `variant-name=model-name:effort`; effort is `low`, `medium`, `high`, `xhigh`, or `max` | Adds a configured provider model again under a new name at a fixed reasoning effort (on Claude, the depth of adaptive thinking), for router tiers. Example: `sonnet-high=claude-sonnet-5-5:high`. |
| `CLAUDE_ROUTER_DEFAULT_MODEL` | Optional: empty (no `claude-router`) | Configured provider model or effort variant | Enables `claude-router` and fills every tier left empty. Its tier variables need it. |
| `CLAUDE_ROUTER_SIMPLE_MODEL`, `CLAUDE_ROUTER_MEDIUM_MODEL`, `CLAUDE_ROUTER_COMPLEX_MODEL`, `CLAUDE_ROUTER_REASONING_MODEL` | Optional: the default model | Comma-separated configured provider models or effort variants | Model, or pool of models, for each `claude-router` tier. |
| `CLAUDE_ROUTER_HIGH_COMPLEXITY_DEFAULT_MODEL`, `CLAUDE_ROUTER_MAX_COMPLEXITY_DEFAULT_MODEL` | Optional: empty (router off) | Configured provider model or effort variant | Enables `claude-router-high-complexity` or `claude-router-max-complexity` and fills its empty tiers. |
| `CLAUDE_ROUTER_HIGH_COMPLEXITY_<TIER>_MODEL`, `CLAUDE_ROUTER_MAX_COMPLEXITY_<TIER>_MODEL` | Optional: that router's default model | As for `claude-router` tiers; `<TIER>` is `SIMPLE`, `MEDIUM`, `COMPLEX`, or `REASONING` | Model, or pool of models, for each tier of that router. |
| `CLAUDE_ROUTER_CLASSIFIER` | Optional: `strands-decider` when `STRANDS_DECIDER_API_BASE` is set, otherwise `heuristic` | `strands-decider` or `heuristic` | `heuristic` classifies locally with no model call. `strands-decider` needs `STRANDS_DECIDER_API_BASE`. The removed value `d3-mini` stops the gateway with a message. Applies to every router, as do the settings below; they need at least one router. |
| `CLAUDE_ROUTER_CLASSIFIER_TIMEOUT_MS` | Optional: `3000` | 100 to 30000 | Strands Decider timeout; after it, the request is classified locally. Not allowed with `heuristic`. |
| `CLAUDE_ROUTER_SIMPLE_KEYWORDS`, `CLAUDE_ROUTER_MEDIUM_KEYWORDS`, `CLAUDE_ROUTER_COMPLEX_KEYWORDS`, `CLAUDE_ROUTER_REASONING_KEYWORDS` | Optional: empty | Up to 50 comma-separated words or phrases | A prompt containing one goes straight to that tier, before classification. If several tiers match, the highest wins. |
| `CLAUDE_ROUTER_ADAPTIVE` | Optional: `false` | `true` or `false` | Learns which model in a tier works best and stores what it learns in the gateway's PostgreSQL database. |
| `CLAUDE_ROUTER_SESSION_AFFINITY` | Optional: `false` | `true` or `false` | Keeps a conversation that sends a `session_id` on one model and deployment, so provider prompt caches are reused. |
| `CLAUDE_ROUTER_STALL_ESCALATION` | Optional: `false` | `true` or `false` | Moves an agent task up one tier when its recent tool calls repeat or fail. Cannot be combined with `CLAUDE_ROUTER_SESSION_AFFINITY`. |
| `CODING_ROUTER_DEFAULT_MODEL` | Must be empty | — | Renamed to `CLAUDE_ROUTER_DEFAULT_MODEL`. A value stops both gateways with a message to rename every `CODING_ROUTER_*` setting. |
| `VERIFY_CHAT_MODEL` | Optional: the first provider model | Configured model name | Model that `./scripts/maintenance.py upgrade verify` and `./scripts/maintenance.py check semantic-cache` send test prompts to. Read by those scripts only, not by the gateways. |

## Corporate branding

These are LiteLLM's own branding settings, passed through unchanged; the stack
adds no UI customisation of its own. See [`branding/README.md`](../branding/README.md)
for the asset contract. Recreate `litellm-prod` and `litellm-dev` after a change.

| Variable | Requirement / default | Format | Description and guidance |
| --- | --- | --- | --- |
| `BRAND_COMPANY_NAME` | Optional: `Foo-Bar` in the example; required for the `openwebui` profile | Text | Composes the text values below inside `.env`. The optional Open WebUI also shows it as `WEBUI_NAME` (`<name> AI Chat`, to which Open WebUI appends `(Open WebUI)`); see [Open WebUI branding](open-webui.md#branding). |
| `BRAND_ASSETS_DIR` | Optional: `./branding/foo-bar` | Host directory path | Mounted read-only at `/app/branding` in both LiteLLM containers. Keep only public brand images here. |
| `UI_LOGO_PATH` | Optional: `/app/branding/logo.png` | File under `/app/branding/` or `https://` URL | Admin UI sidebar logo. LiteLLM serves local PNG, JPEG, GIF, WEBP, or ICO files and redirects browsers to URLs; use a URL for SVG. Unsupported files fall back to the LiteLLM logo. |
| `UI_LOGO_PATH_DARK` | Optional: `/app/branding/logo-dark.png` | Same as `UI_LOGO_PATH` | Admin UI logo in dark mode. LiteLLM falls back to `UI_LOGO_PATH`. |
| `LITELLM_FAVICON_URL` | Optional: `/app/branding/favicon.png` | Same as `UI_LOGO_PATH` | Admin UI browser-tab icon. |
| `DOCS_TITLE`, `DOCS_DESCRIPTION` | Optional; LiteLLM Enterprise | Text | Title and Markdown description of the Swagger API docs. Ignored without an Enterprise licence. |
| `EMAIL_LOGO_URL` | Optional; LiteLLM Enterprise | `https://` URL | Logo in invitation and key emails. Use a PNG or JPEG that recipients' mail clients can fetch. |
| `EMAIL_SUPPORT_CONTACT` | Optional; LiteLLM Enterprise | Email address | Support contact shown in emails. |
| `EMAIL_SIGNATURE` | Optional; LiteLLM Enterprise | HTML | Email footer. Unset keeps LiteLLM's footer. |
| `EMAIL_SUBJECT_INVITATION`, `EMAIL_SUBJECT_KEY_CREATED`, `EMAIL_SUBJECT_KEY_ROTATED` | Optional; LiteLLM Enterprise | Text with `{event_message}` | Email subject templates. |

Compose passes the Enterprise variables only when they are present in `.env`.
Delete a line rather than leaving it empty: LiteLLM treats an empty value as
configured and would, for example, show an empty API docs title. The page title,
login heading, colours, and fonts have no LiteLLM setting and stay unchanged.
`check game-day` checks that the logo and favicon values are `https://` URLs
or files in the read-only `/app/branding` mount, and that the example files are
image formats LiteLLM can serve.

## Credentials and cryptographic material

All secret values in this section are required except the Lens and
Open WebUI values, which are required only when their optional profiles are
started. The
Grafana values are required in `.env`: Grafana is part of the default stack.
Preflight checks refuse to start an optional profile while a required value is
empty.
`GRAFANA_DATABASE_USER` has a fixed compatibility default. Recreate every
consumer after a rotation. For production, inject values from a secrets manager
rather than persisting them in developer-managed environment files. Write that
output to `.env` and `.env.optional` as private regular files, for example
`install -m 600 /run/secrets/litellm.env .env`. Do not symlink them: the
maintenance tooling (`scripts/maintenance.py`, backup, verify, upgrade, and
rollback) refuses symlinked or non-regular environment files. This prevents a
replaced link from redirecting which secrets are loaded and prevents silently
validating placeholder values.

| Variable | Classification / format | Description and rotation guidance |
| --- | --- | --- |
| `PG_USER` | Sensitive; optional default `litellm`; PostgreSQL identifier | Owner used by both LiteLLM databases. The initialization SQL and existing volumes assume the configured identity. Do not change it after first initialization without a database migration. |
| `PG_PASSWORD` | Secret; URL-safe random string | Password for `PG_USER`. It is embedded in PostgreSQL URLs, so use an unreserved value such as 32 or more random hexadecimal bytes. Rotate in PostgreSQL and all LiteLLM consumers together. |
| `GRAFANA_DATABASE_USER` | Sensitive; default `grafana_ro`; `.env` | Read-only role consumed by Grafana datasource provisioning. Keep `grafana_ro`; the initialization SQL creates that fixed least-privilege role. |
| `GRAFANA_DATABASE_PASSWORD` | Secret; URL-safe random string; `.env`, required | Password for Grafana's read-only LiteLLM database role. `grafana-db-init` creates or updates `grafana_ro`. Re-run that job and recreate Grafana when rotating the value. |
| `PG_EXPORTER_PASSWORD` | Secret; URL-safe random string | Password for the `litellm_exporter` monitoring role. Rotate through `postgres-init` and recreate `postgres-exporter`. |
| <span class="profile profile-dev">dev</span> `PG_VECTOR_PASSWORD` | Secret; URL-safe random string | Password for the isolated pgvector owner. Used by migrations, LiteLLM development, and the pgvector connector. Coordinate database-side and consumer changes. |
| <span class="profile profile-dev">dev</span> `PG_VECTOR_EXPORTER_PASSWORD` | Secret; URL-safe random string | Password for the read-only `vector_exporter` monitoring role. Rotate through `pgvector-access-init` and recreate `pgvector-exporter`. |
| <span class="profile profile-dev">dev</span> `PG_VECTOR_API_KEY` | Secret; at least 32 random bytes | Shared authentication key between LiteLLM development and the internal pgvector service. Rotate both services together. |
| <span class="profile profile-dev">dev</span> `QDRANT_API_KEY` | Secret; at least 32 random bytes | API key protecting the development Qdrant service. Rotate Qdrant and LiteLLM development together. |
| `LITELLM_MASTER_KEY` | Secret; `sk-` prefix recommended | Administrative and API authentication key for both LiteLLM profiles. It is also used by the internal pgvector connector. Rotate during a maintenance window and update clients. |
| `GRAFANA_ADMIN_PASSWORD` | Secret; strong random password; `.env`, required | Initial Grafana administrator password. Grafana persists credentials in its volume, so changing this value does not reset an already initialized administrator; use Grafana's supported reset workflow. |
| `GRAFANA_SECURITY_SECRET_KEY` | Secret; stable 32+ byte value; `.env`, required | Encrypts Grafana datasource and alerting credentials. Back it up securely. Changing it can make existing encrypted values unreadable. |
| `SEARXNG_SECRET` | Secret; 32+ random bytes | SearXNG signing secret. Rotation invalidates signed state and existing sessions. |
| <span class="profile profile-lens">lens</span> `LITELLM_LENS_SERVICE_TOKEN` | Secret; 32-512 characters; `.env`, required for `lens` profile | Authenticates the LiteLLM gateways' internal requests and spend export to Lens. Both gateways and Lens read it, so it lives in the core environment. Must differ from `LENS_GATEWAY_SECRET` and `LENS_ADMIN_TOKEN`. Rotate on Lens and both gateways together; until all three are recreated, the gateways cannot reach Lens. |
| <span class="profile profile-lens">lens</span> `LENS_GATEWAY_SECRET` | Secret; 32-512 characters; `.env`, required for `lens` profile | HMAC key with which the gateways sign each dashboard user's identity for Lens, and with which Lens signs its own analysis calls to the gateway. Anyone holding it can act as any gateway user in Lens. Rotate on Lens and both gateways together; rotation ends embedded Lens sessions. |
| <span class="profile profile-lens">lens</span> `LENS_ADMIN_TOKEN` | Secret; 32-512 characters; `lens` profile only | Administrator sign-in for the standalone Lens UI at `https://$LENS_HOST/ui/` and the Lens API. It grants access to every trace. Rotation signs out standalone sessions; agent tracing keys are unaffected. |
| <span class="profile profile-lens">lens</span> `LENS_CLICKHOUSE_PASSWORD` | Secret; 32-512 characters; `lens` profile only | Password of the `lens` user in the Lens ClickHouse store. ClickHouse stores it in its volume at first start, so rotate it inside ClickHouse (`ALTER USER lens IDENTIFIED BY ...`) and then recreate `lens-clickhouse` and `lens` with the new value. |
| <span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span> `OPENWEBUI_SECRET_KEY` | Secret; 32-512 characters; `openwebui` profile only | Signs Open WebUI sessions (`WEBUI_SECRET_KEY`). Must differ from `OPENWEBUI_DATABASE_PASSWORD`. Rotation signs every user out. |
| <span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span> `OPENWEBUI_DATABASE_PASSWORD` | Secret; 32-512 letters, digits, `_`, or `-`; `openwebui` profile only | Password of the `openwebui` PostgreSQL role, which owns only the `openwebui` database. It is part of Open WebUI's `DATABASE_URL`, hence the URL-safe characters. To rotate, change the value and recreate `openwebui-db-init` and `openwebui`: the init job resets the role's password on every run. |
| <span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span> `OPENWEBUI_LITELLM_API_KEY` | Secret; LiteLLM virtual key `sk-...`; `openwebui` profile only | Key Open WebUI uses on the production gateway for every user. Create it for Open WebUI alone, limited to the models it may offer, with a budget and rate limits sized for all its users; the preflight rejects `LITELLM_MASTER_KEY`. Grant it `object_permission.mcp_servers: ["xberg"]` for the extraction tool. Letters, digits, `_`, and `-` only. Open WebUI copies it into its database on the first start; to rotate, generate a new key, enter it in the Admin Panel under **Connections** and **Integrations → Tools**, then delete the old key. See [Open WebUI tools](open-webui.md#tools). |
| <span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span> `OPENWEBUI_ADMIN_EMAIL` | Sensitive; email address; `openwebui` profile only | First Open WebUI administrator, created only while the Open WebUI database has no users. Later changes do not rename or add an account. |
| <span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span> `OPENWEBUI_ADMIN_PASSWORD` | Secret; 16-512 characters; `openwebui` profile only | Password of the first administrator, used only when that account is created. Change it in Open WebUI after the first sign-in; Open WebUI never resets an existing password from this value. |

Recommended generation commands:

```sh
# URL-safe passwords and generic 256-bit secrets
openssl rand -hex 32

# Every empty LiteLLM Lens secret, written into .env and .env.optional
./scripts/maintenance.py lens secrets
```

## LiteLLM and observability

| Variable | Default / format | Description and guidance |
| --- | --- | --- |
| `LITELLM_STORE_MODEL_IN_DB` | `True`; LiteLLM boolean | Enables database-backed model storage for both profiles. Keep enabled when models are managed through the LiteLLM UI/API. |
| `LITELLM_USE_V2_MIGRATION_RESOLVER` | `false`; boolean | Uses LiteLLM's documented legacy migration fallback. LiteLLM 1.108.x cannot verify and baseline this stack's fresh Wolfi-backed PostgreSQL databases with the default v2 resolver. Keep `false` until an upstream image passes both fresh-database startup and upgrade verification with the v2 resolver. |
| `LITELLM_OTEL_V2` | `true`; boolean | Enables LiteLLM OpenTelemetry v2 behavior. Disable only after validating trace compatibility and accepting reduced observability. |
| `LITELLM_FORWARDED_ALLOW_IPS` | `*`; comma-separated IPs or networks | Controls which forwarding proxies LiteLLM trusts for `X-Forwarded-For`. With the wildcard default, any container that reaches LiteLLM directly can choose the client address recorded in spend logs and checked by per-key `allowed_ips`; the 2026-11 probe confirmed this from the Xberg sandbox. Traefik itself discards client-supplied forwarding headers. Do not rely on per-key `allowed_ips` while the wildcard is set; set the `edge` network subnet (or a pinned Traefik address) when you need trustworthy client addresses. Never expose LiteLLM directly with wildcard trust. |
| `LITELLM_OTEL_TRACE_EXPORTER` | `otlp_grpc` | Where LiteLLM sends its OpenTelemetry spans. `otlp_grpc` delivers them to the core `alloy`, which writes one log line per span to Loki (`job="traces"`). `console` prints every span as multi-line JSON to stdout and should be used only for short debugging sessions. |
| `LITELLM_LENS` | `auto`; `auto`, `on`, or `off` | Lens integration switch for both gateways. `auto` enables Lens while the `lens` service resolves when the gateway starts; `on` refuses to start the gateway unless it does; `off` never enables it. Recreate the gateways after changing it. With `off` or a stopped profile, the launcher removes the Lens connection variables before LiteLLM starts. |
| <span class="profile profile-dev">dev</span> `LITELLM_DEV_CAPABILITIES` | empty; comma-separated capability names, or `none` | Narrows the development gateway's capabilities (`x-capabilities` in `litellm/config.dev.yaml`) for a run, for example `embeddings,semantic-cache`. Empty keeps them all. A name the config does not list is refused, so it cannot enable a capability. |
| `OTEL_GENAI_CAPTURE_MESSAGE_CONTENT` | `no_content`; enum supported by the installed OpenTelemetry instrumentation | Controls whether prompt and response content is captured in telemetry. Keep `no_content` to avoid recording credentials, personal data, or proprietary prompts. |
| `OTEL_PYTHON_FASTAPI_EXCLUDED_URLS` | `.*`; regular expression | Excludes matching FastAPI URLs from automatic tracing. The default excludes all auto-instrumented routes because stack-owned callbacks provide controlled telemetry. Test regex changes to avoid sensitive or high-cardinality trace data. |
| `GRAFANA_ALLOW_SIGN_UP` | `false`; boolean | Enables self-service Grafana registration. Keep disabled; provision users through administrator-controlled workflows. |
| `GRAFANA_TEAMS_WEBHOOK_URL` | empty; `https://` URL, secret | Microsoft Teams Workflows URL. When set, Grafana sends every `severity=critical` alert to that Teams channel; empty means no notification channel. Grafana refuses to start on a non-`https://` URL. See [Microsoft Teams notifications](observability.md#microsoft-teams-notifications). |
| `ROI_MINUTES_SAVED_PER_REQUEST` | `15`; 0-1440 | Scenario minutes attributed to each successful request. Replace the default with locally measured evidence; set to `0` when session-level value captures the same work. |
| `ROI_MINUTES_SAVED_PER_SESSION` | `0`; 0-10080 | Scenario minutes attributed once to each distinct successful `session_id`. The zero default prevents unsupported value and double counting until local session evidence exists. |
| `ROI_LOADED_HOURLY_COST` | `75`; 0-10000 | Fully loaded hourly labor cost used by the scenario. Use a finance-approved regional value in the same currency as model spend. |
| `ROI_VALUE_REALIZATION_FACTOR` | `0.25`; 0-1 | Portion of theoretical time savings expected to become usable value. Validate through local workflow sampling. |
| `ROI_CURRENCY` | `USD`; three-letter uppercase ISO 4217 code | Display currency for the scenario. LiteLLM model spend and loaded hourly cost must use this same currency before net value is meaningful. |
| `PROMETHEUS_RETENTION_TIME` | `15d`; Prometheus duration | Maximum age of Prometheus samples. Size retention can evict data earlier. Plan storage before increasing it. |
| `PROMETHEUS_RETENTION_SIZE` | `10GB`; Prometheus size | Maximum Prometheus TSDB size. Keep headroom on the Docker volume filesystem; Prometheus treats this as an upper retention target, not a disk quota. |

All variables in this section require recreation of their consuming service.
ROI changes additionally require rerunning `postgres-init`.
Retention changes do not recover data already deleted.

## Resource limits

Docker CPU and memory caps per host. They are limits, not reservations: an idle
service does not hold its cap, and a service that exceeds its memory cap is
OOM-killed and restarted. Memory caps include the page cache the container
uses, so a tight database cap mainly costs cache hits. Every long-running
service without its own sizing variable belongs to one tier. One-shot setup
jobs are not capped. The defaults suit the dev host; the hardware sizing guide
lists the [prod host values](hardware-sizing.md#resource-limits).

| Variable | Default / format | Description and guidance |
| --- | --- | --- |
| `RESOURCE_TINY_CPU_LIMIT` | `0.5`; positive decimal CPUs | Socket proxies, PostgreSQL and pgvector exporters, node-exporter, and blackbox. |
| `RESOURCE_TINY_MEMORY_LIMIT` | `256m`; Docker size | Memory cap for the tiny tier. These services idle below 50 MiB. |
| `RESOURCE_SMALL_CPU_LIMIT` | `1`; positive decimal CPUs | Traefik, Presidio Anonymizer, SearXNG, the Xberg egress proxy, cAdvisor, `litellm-pgvector`, and Grafana. Raise for Traefik when TLS handshakes throttle at peak. |
| `RESOURCE_SMALL_MEMORY_LIMIT` | `1g`; Docker size | Memory cap for the small tier. Raise with `PRESIDIO_ANONYMIZER_WORKERS` (about 80 MiB each). |
| `RESOURCE_MEDIUM_CPU_LIMIT` | `2`; positive decimal CPUs | Prometheus, Loki, and `alloy`. |
| `RESOURCE_MEDIUM_MEMORY_LIMIT` | `2g`; Docker size | Memory cap for the medium tier. Prometheus memory grows with active series; Alloy idles at about 0.5 GiB. |
| `RESOURCE_DATABASE_CPU_LIMIT` | `2`; positive decimal CPUs | PostgreSQL, vector-postgres, and Lens ClickHouse. |
| `RESOURCE_DATABASE_MEMORY_LIMIT` | `4g`; Docker size | Memory cap for each database in the tier. ClickHouse sizes its own memory and caches from this cap. Larger values let the databases keep more data in cache. |
| `LITELLM_CPU_LIMIT` | `2`; positive decimal CPUs | Cap for each LiteLLM proxy (`litellm-prod` and `litellm-dev`). LiteLLM recommends 1 CPU per worker; the proxy runs one worker. |
| `LITELLM_MEMORY_LIMIT` | `4g`; Docker size | Memory cap for each LiteLLM proxy. LiteLLM recommends at least 4 GiB per worker: the Prisma query engine keeps its largest-ever allocation, and the 2026-11 probe grew the proxy to 2.6 GiB with four large unauthenticated bodies. |

Recreate the affected services after changing a value. Check `docker stats`
after a change and leave headroom above observed peaks.

## Optional LiteLLM Lens profile behavior and sizing

<span class="profile profile-lens">lens</span>

| Variable | Default / format | Description and guidance |
| --- | --- | --- |
| `LENS_TRACE_RETENTION_DAYS` | `14`; positive integer days | Days Lens keeps agent traces (`AGENT_TRACING_RETENTION_DAYS`). Traces contain the full inputs, outputs, and tool calls that agents send; keep the value no longer than your data-protection policy allows. |
| `LENS_GATEWAY_API_BASE` | Empty; URL without `/v1`, for example `http://litellm-prod:4000` | Optional LiteLLM gateway for Lens investigation and signal models. Set it together with `LENS_GATEWAY_API_KEY`, or leave both empty to record and inspect traces only. Calls to this origin carry a signed Lens identity (`LENS_GATEWAY_URL` is set to the same value) so the gateway keeps their content out of its logs and out of Lens. |
| `LENS_GATEWAY_API_KEY` | Empty; LiteLLM virtual key; secret | Virtual key Lens uses for analysis models. Create a dedicated key limited to the models Lens may use and with a budget; Lens lists only the models this key can access. Investigations send selected trace content to those models. |
| `LENS_CPU_LIMIT` | `2`; positive decimal CPUs | CPU cap of the Lens service (UI, API, ingestion, and investigation workers). |
| `LENS_MEMORY_LIMIT` | `2g`; Docker size | Memory cap of the Lens service, the upstream default. Raise it for large traces or several concurrent investigations. |
| `LENS_PIDS_LIMIT` | `128`; positive integer | Process limit for the Lens service and its investigation sandboxes, the upstream default. |
| `LENS_TMP_SIZE` | `1g`; Docker size | Size of the `noexec` tmpfs at `/tmp`, the only writable path in the read-only Lens container. |

See [LiteLLM Lens](lens.md) for the operating guide.

## Optional Open WebUI profile sizing

<span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span>

| Variable | Default / format | Description and guidance |
| --- | --- | --- |
| `OPENWEBUI_ADMIN_NAME` | `Admin`; display name | Display name of the first administrator, used only when that account is created. |
| `OPENWEBUI_CPU_LIMIT` | `2`; positive decimal CPUs | CPU cap of Open WebUI. Document uploads embed text on the CPU with the bundled model. |
| `OPENWEBUI_MEMORY_LIMIT` | `4g`; Docker size | Memory cap of Open WebUI, which loads its embedding and speech-to-text models into memory. |
| `OPENWEBUI_PIDS_LIMIT` | `512`; positive integer | Process and thread limit of Open WebUI. |
| `OPENWEBUI_TMP_SIZE` | `1g`; Docker size | Size of the `noexec` tmpfs at `/tmp`, used for uploads in progress. |

See [Open WebUI](open-webui.md) for the operating guide.

## Optional on-host BGE-M3 profile

<span class="profile profile-dev">dev</span> <span class="profile profile-bge-m3">bge-m3</span>

Used only by the optional `bge-m3` profile, which runs BGE-M3 for
`litellm-dev` on this host's NVIDIA GPU. Set them in `.env.optional`; the
endpoint and key are `BGE_M3_API_BASE` and `BGE_M3_API_KEY` in `.env` (see
[On-host BGE-M3 embeddings](#on-host-bge-m3-embeddings)). `bge-m3-preflight`
refuses to start the profile when `BGE_M3_API_BASE` is not
`http://bge-m3:8080/v1`, the key is not 32 to 512 URL-safe characters, or the
device id is invalid.

| Variable | Default / format | Description and guidance |
| --- | --- | --- |
| `BGE_M3_GPU_DEVICE_ID` | `0`; one `nvidia-smi` index or GPU UUID | The GPU that Docker passes to `bge-m3`. |
| `BGE_M3_MAX_BATCH_TOKENS` | `16384`; whole number | Tokens Text Embeddings Inference batches at once. GPU memory grows roughly in proportion; 16384 peaks near 4 GiB. |
| `BGE_M3_MAX_CLIENT_BATCH_SIZE` | `64`; whole number | Most inputs one embedding request may carry. |
| `BGE_M3_CPU_LIMIT` | `2`; positive decimal CPUs | CPU cap of `bge-m3`. |
| `BGE_M3_MEMORY_LIMIT` | `8g`; Docker size | Host memory cap of `bge-m3`. |

See [On-host BGE-M3](bge-m3-on-host.md) for the operating guide.

## Development model and data services

These variables primarily affect the `dev` profile. Embedding model and dimension
changes must be validated together with the on-host BGE-M3 deployment;
incompatible values can cause startup failures or corrupt semantic-cache
expectations.

### On-host BGE-M3 embeddings

<span class="profile profile-dev">dev</span> <span class="profile profile-bge-m3">bge-m3</span>

BGE-M3 runs on this host in the optional `bge-m3` profile. Its revision is
pinned in `compose.optional.yml` and its sizing is in
[the profile's settings](#optional-on-host-bge-m3-profile); see
[On-host BGE-M3](bge-m3-on-host.md).

| Variable | Default / format | Description and guidance |
| --- | --- | --- |
| `BGE_M3_API_BASE` | Optional: empty (BGE-M3 off); exactly `http://bge-m3:8080/v1` | On-host BGE-M3 endpoint, used by LiteLLM development and Xberg auto-indexing, reachable only on the internal `bge-m3-local` network. LiteLLM appends `/embeddings`. Prod never calls it. The gateway refuses to start with any other non-empty value. Empty: the development gateway skips the `embeddings` capability and the ones built on it (semantic cache, vector store, MCP tool filter, Xberg indexing) unless `LITELLM_DEV_CAPABILITIES` names them. |
| `BGE_M3_API_KEY` | With `BGE_M3_API_BASE`; secret; 32 to 512 URL-safe random characters | Bearer key Text Embeddings Inference requires on every model route. Rotate it by recreating `bge-m3` and then `litellm-dev`. |

### Qdrant and semantic router

| Variable | Default / format | Description and guidance |
| --- | --- | --- |
| <span class="profile profile-dev">dev</span> `QDRANT_STORAGE_SIZE` | `1g`; Docker tmpfs size | Volatile Qdrant storage limit. The bundled development cache is intentionally non-persistent; all contents disappear on recreation. |
| <span class="profile profile-dev">dev</span> `QDRANT_CPU_LIMIT` | `1`; positive decimal CPUs | CPU limit for Qdrant. |
| <span class="profile profile-dev">dev</span> `QDRANT_MEMORY_LIMIT` | `2g`; Docker size | Memory limit for Qdrant. Keep enough headroom for indexes and query peaks. |
| `STRANDS_DECIDER_API_BASE` | Optional: empty (no Decider; the Claude routers use the local heuristic); HTTPS base URL without a path; example: `https://decider.${STACK_DOMAIN}:8443` | Strands Decider endpoint on the [remote GPU host](../gpu-host/README.md) for `claude-router`, without `/v1/systemone`. LiteLLM appends the path. Allowlist it in network policy; the certificate is checked against `GPU_HOST_CA_BUNDLE`. The gateways refuse to start with a plain-HTTP, credential-bearing, or path-bearing value. Replaces `D3_DECISION_API_BASE`; a leftover `D3_DECISION_API_BASE` stops the gateways with a message. |
| `STRANDS_DECIDER_API_KEY` | Required with `STRANDS_DECIDER_API_BASE`; secret, the GPU host's `DECIDER_API_KEY` | Bearer credential shared only by LiteLLM and the GPU host's TLS proxy, which checks it because the Decider server has no authentication. Rotate it on the GPU host and on both LiteLLM hosts together. Replaces `D3_DECISION_API_KEY`. |
| `GPU_HOST_CA_BUNDLE` | Required whenever `STRANDS_DECIDER_API_BASE` is set, otherwise optional: empty; host path to a PEM bundle; example: `./traefik/certs/gpu-host-ca-bundle.pem` | Bundle mounted into both LiteLLM containers as `SSL_CERT_FILE`. Empty: a certificate-free placeholder is mounted and the gateways use their image's public roots. Build it with `./scripts/maintenance.py generate gpu-ca-bundle --root-ca rootCA.pem` from the GPU host's mkcert CA. It must hold that CA **and** the normal public roots needed by completion providers; a private CA alone would break those providers. Rebuild it and recreate both proxies when the GPU host's CA changes. Replaces `D3_DECISION_CA_BUNDLE`. |

### Presidio, Xberg, and pgvector connector

| Variable | Default / format | Description and guidance |
| --- | --- | --- |
| `PRESIDIO_NLP_ENGINE` | `spacy`; Presidio engine name | NLP engine used by Presidio Analyzer. A different engine requires compatible analyzer configuration and image support. |
| `PRESIDIO_ANALYZER_CPU_LIMIT` | `2`; positive decimal CPUs | CPU limit for Presidio Analyzer, which scans every guarded prompt. Keep it at least equal to `PRESIDIO_ANALYZER_WORKERS`. |
| `PRESIDIO_ANALYZER_MEMORY_LIMIT` | `4g`; Docker size | Memory limit for Presidio Analyzer. The English, German, and French pipelines take about 2.4 GiB and are preloaded, so workers share them: about 2.7 GiB with two workers and 2.9 GiB with four. Keep at least 4g; 2g, the default before German and French, gets the analyzer killed and stops masking. |
| `PRESIDIO_ANALYZER_WORKERS` | `2`; integer >= 2 | Synchronous gunicorn workers for Presidio Analyzer. One worker lets a single large prompt stall PII masking for every caller. Workers share the preloaded spaCy pipelines, so each extra worker adds only about 0.1 GiB. See [Edge and abuse protection](edge-and-abuse-protection.md). |
| `PRESIDIO_ANONYMIZER_WORKERS` | `2`; integer >= 2 | Synchronous gunicorn workers for Presidio Anonymizer (about 80 MiB each). Keep at least two so an oversized request cannot block masking until gunicorn's 30-second worker timeout. |
| `PII_ASSIST_API_BASE` | Empty; `http(s)` base URL of your vLLM server on `host.docker.internal`, a Compose service, or a private address, optionally ending in `/v1`; example: `http://host.docker.internal:8000` | Enables the `pii-assist` guardrail: before Presidio, a model served by your own vLLM server detects each prompt's language (en, de, fr) and the personal data in it. Prompts reach this model **unmasked**, so the gateways refuse a public address or any other path. `/v1` is added. Empty: Presidio alone, in English. See [Presidio guardrails](presidio-guardrails.md#local-model-assist). |
| `PII_ASSIST_API_KEY` | Empty; required when `PII_ASSIST_API_BASE` is set: 32-512 URL-safe characters, for example `openssl rand -hex 32` | The key the vLLM server was started with (`vllm serve ... --api-key`). The gateways refuse to start without it, because the model reads prompts unmasked. It is read from the environment and not written into the runtime config. |
| `PII_ASSIST_VLLM_MODEL` | `gemma4`; the served model name | The name the vLLM server serves the model under (`--served-model-name`, or the repository id without that flag); the `pii-assist` entry uses `hosted_vllm/<name>`. Check the model's licence and test its detection before switching. |
| `PII_ASSIST_MAX_CHUNK_CHARS` | `4000`; 500-16000 | Characters sent to the model per call. |
| `PII_ASSIST_MAX_CALLS` | `3`; 0-10 | Model calls per request for text not seen before (newest text first). Results are cached per text, so a conversation's history is not analysed again; text beyond the budget is masked by Presidio alone. Measure a call's duration on your vLLM host. |
| `PII_REVERSIBLE_MASKING` | `false`; boolean | `true`: personal data goes to the provider as numbered tokens such as `<PERSON_1>`, and the gateway restores the original values in the response (chat completions, streamed or not). The originals are kept AES-256-GCM encrypted in the request, with a key that exists only in the gateway process. Personal data the model produces itself is still masked. See [Presidio guardrails](presidio-guardrails.md#reversible-masking). |
| `PII_ASSIST_TIMEOUT_SECONDS` | `20`; 1-120 | Timeout of one model call. On timeout or error the request continues with Presidio alone. |
| <span class="profile profile-dev">dev</span> `XBERG_AUTO_INDEX_ENABLED` | `false`; boolean | Explicit opt-in for automatic development extraction indexing. Enabling it sends eligible content through Xberg, Presidio, the embedding service, and pgvector; complete a data-handling review first. |
| <span class="profile profile-dev">dev</span> `XBERG_INDEX_EMBEDDING_MODEL` | `hosted_vllm/bge-m3`; LiteLLM model alias | Embedding model used by automatic indexing. Keep compatible with the configured vector dimensions. |
| `XBERG_LOG_LEVEL` | `info`; Rust log filter | Xberg logging verbosity. Avoid verbose logging for sensitive document workloads. |
| `XBERG_MAX_REQUEST_BODY_BYTES` | `10485760`; positive integer bytes | Maximum HTTP request body accepted by Xberg; default is 10 MiB. Keep bounded to reduce denial-of-service risk. Also applies to `openwebui-xberg`, where it is the largest Open WebUI upload that can be extracted. |
| `XBERG_MAX_MULTIPART_FIELD_BYTES` | `10485760`; positive integer bytes | Maximum multipart field size accepted by Xberg; default is 10 MiB. It should not exceed the request body limit without a documented reason. |
| `XBERG_CPU_LIMIT` | `1`; positive decimal CPUs | CPU limit for each Xberg container (`xberg`, and `openwebui-xberg` with the `openwebui` profile). |
| `XBERG_MEMORY_LIMIT` | `1g`; Docker size | Memory limit for each Xberg container (`xberg`, and `openwebui-xberg` with the `openwebui` profile). Consider request-size limits when tuning it. |
| `XBERG_SANDBOX_SUBNET` | `172.29.0.0/24`; private IPv4 CIDR | Dedicated internal subnet for Xberg and its restricted egress helpers. Change it if the default overlaps another Docker or host network. |
| `XBERG_HEALTHCHECK_DOMAIN` | `docs.xberg.io`; DNS name | Name the Xberg healthcheck resolves through the sandbox resolver, so it must resolve in the current egress mode and, in denylist mode, must not be denied. While `security/xberg-destinations.toml` lists any `[[destination]]`, `python3 scripts/maintenance.py doctor` rejects a name that is not one of them, so change it when you remove `docs.xberg.io` from that list. See [The healthcheck domain](xberg-egress-policy.md#the-healthcheck-domain). |
| `XBERG_DNS_IP` | `172.29.0.53`; IPv4 address within `XBERG_SANDBOX_SUBNET` | Fixed address of the sandbox resolver, `xberg-dns`, which Xberg and the Squid egress proxy both resolve names through, so neither reaches a name the resolver denies. It applies the egress policy to DNS: in denylist mode it answers `NXDOMAIN` for denied names, in allowlist mode for every name that is not a destination. Xberg gets no direct Internet access. |
| `XBERG_DNS_MEMORY_LIMIT` | `512m`; Docker size | Memory limit for `xberg-dns`. In denylist mode the downloaded deny lists (about 133,000 names) are held in memory; the resolver used about 262 MB with the default lists. Raise it when you add `[[deny_list]]` lists. |
| <span class="profile profile-dev">dev</span> `PGVECTOR_EMBEDDING_MODEL` | `openai/bge-m3`; connector model identifier | Model the pgvector connector requests from LiteLLM development. Keep aligned with LiteLLM model configuration. |
| <span class="profile profile-dev">dev</span> `PGVECTOR_EMBEDDING_DIMENSIONS` | `1024`; positive integer | Stored vector width. It must match model output and the database schema. Changing it requires a planned schema migration and re-index. |

## Image-security monitor

The Compose scheduler variables in this table live in `.env.optional`.

| Variable | Default / format | Description and guidance |
| --- | --- | --- |
| <span class="profile profile-security">security</span> `IMAGE_SECURITY_UID` | `1000`; Linux UID | Runtime UID for the monitor container. It must own or be able to write `var/security-state/`, `var/security-reports/`, and `var/security-metrics/`. |
| <span class="profile profile-security">security</span> `IMAGE_SECURITY_GID` | `1000`; Linux GID | Runtime GID for the monitor container and writable security directories. |
| <span class="profile profile-security">security</span> `IMAGE_SECURITY_SCHEDULE_HOUR` | `2`; integer `0-23` | Local-time hour for the daily scan in `STACK_TIMEZONE`. |
| <span class="profile profile-security">security</span> `IMAGE_SECURITY_SCHEDULE_MINUTE` | `45`; integer `0-59` | Local-time minute for the daily scan. |
| <span class="profile profile-security">security</span> `IMAGE_SECURITY_RUN_ON_START` | `true`; boolean | Runs one scan when the scheduler starts. Keep enabled to avoid waiting for the first scheduled result. |
| <span class="profile profile-security">security</span> `IMAGE_SECURITY_SBOM_ENABLED` | `true`; boolean | Generates CycloneDX SBOMs for new running image digests after each scheduled scan. Existing digests are not regenerated. |
| <span class="profile profile-security">security</span> `IMAGE_SECURITY_SBOM_LICENCE_SCAN` | `true`; boolean | Adds a one-time Trivy full licence scan per new digest as raw licence evidence. Disable only if the scan time for very large images is unacceptable; the curated register in `docs/third-party-licences.md` remains authoritative. |
| <span class="profile profile-security">security</span> `IMAGE_SECURITY_SBOM_RETENTION_DAYS` | `400`; non-negative integer | Retention for stack SBOM runs and image SBOMs no retained run references. The newest run is always kept; `0` disables pruning. Align with the audit retention period. |
| <span class="profile profile-security">security</span> `IMAGE_SECURITY_CPU_LIMIT` | `2`; positive decimal CPUs | CPU limit for image scanning. Scans are CPU intensive; reduce only if longer scan times are acceptable. |
| <span class="profile profile-security">security</span> `IMAGE_SECURITY_MEMORY_LIMIT` | `2500m`; Docker size | Memory limit for image scanning. Too small a value can terminate scans of large images. |
| <span class="profile profile-security">security</span> `IMAGE_SECURITY_PIDS_LIMIT` | `256`; positive integer | Maximum process count for the monitor container. Keep bounded as a defense-in-depth control. |
| <span class="profile profile-security">security</span> `IMAGE_SECURITY_RESTART_POLICY` | `on-failure:5`; Compose restart policy | Restarts the monitor after failures, up to five times. Avoid `always` when persistent configuration errors should remain visible. |

The following variables configure direct host execution of the image-security
scripts and system service installer. They are not Compose substitutions and are
therefore not included in either environment template. Export them in the
invoking shell or the generated service definition.

| Variable | Default | Description and guidance |
| --- | --- | --- |
| `IMAGE_SECURITY_STATE_DIR` | `./var/security-state` | Absolute or repository-relative private state directory. Must not be `/` or a symbolic link. |
| `IMAGE_SECURITY_REPORT_DIR` | `./var/security-reports` | Private report output directory. Reports can disclose image inventory and vulnerability details. |
| `IMAGE_SECURITY_METRICS_DIR` | `./var/security-metrics` | Directory for node-exporter textfile metrics. Must not be `/` or a symbolic link. |
| `IMAGE_SECURITY_EXCEPTIONS_FILE` | `./security/exceptions.toml` | Reviewed vulnerability exception policy. Restrict write access and require change review. |
| `IMAGE_SECURITY_TRIVY_EXECUTABLE` | Auto-detected | Optional absolute path to an executable Trivy binary. Do not point it to a user-writable or untrusted binary. |
| `IMAGE_SECURITY_COMMAND_TIMEOUT_SECONDS` | `900` | Positive integer command timeout. Keep finite so stalled scans fail visibly. |
| `IMAGE_SECURITY_RETENTION_DAYS` | `30` | Non-negative integer report retention. `0` removes completed reports immediately; ensure this satisfies audit requirements. |
| `IMAGE_SECURITY_SBOM_LICENCE_SCAN`, `IMAGE_SECURITY_SBOM_RETENTION_DAYS` | As above | Also honoured by `./scripts/maintenance.py security sbom`. `IMAGE_SECURITY_SBOM_ENABLED` applies only to scheduled runs; the systemd timer accepts `--no-sbom` instead. |
| `STACK_REPOSITORY_REVISION` | Git `HEAD` for SBOMs; `unknown` for image labels | Repository commit recorded in the stack SBOM when the checkout has no Git metadata, and in the `org.opencontainers.image.revision` label of images this repository builds. Export it, for example `export STACK_REPOSITORY_REVISION="$(git rev-parse HEAD)"`, before `docker compose build`. |
| `STACK_REPOSITORY_URL` | Empty | Optional URL of this repository, recorded in the `org.opencontainers.image.source` and `org.opencontainers.image.url` labels of images this repository builds. Export it before `docker compose build`; leave it empty rather than pointing to a URL the organisation does not control. |

## Maintenance scripts

These variables are read by host-side maintenance scripts, not by Compose.
Export them in the shell, scheduler, or service that invokes the script.

| Variable | Default / format | Description and guidance |
| --- | --- | --- |
| `BACKUP_DIR` | `./var/backups`; private directory path | Root for database backup sets. Prefer an absolute path on encrypted storage outside the repository. The script rejects unsafe roots and symbolic-link traversal. |
| `BACKUP_RETENTION_DAYS` | `14`; non-negative integer | Age after which complete backup sets are removed. Set from recovery objectives and compliance policy; verify off-host copies before reducing retention. |
| `UPGRADE_STATE_DIR` | `./var/upgrade-state`; private directory path | Stores upgrade preparation and rollback state. Protect it with the same controls as backups because it contains operational metadata and database backup material. |
| `MAINTENANCE_LOG_DIR` | `./var/logs`; private directory path | Where every maintenance command also writes its output, one human-readable `<module>.log` per command module, for example `backup_databases.log`. Relative paths resolve against the repository root. The scheduled image-security unit sets it to `<state>/logs`. See [Script logs](maintenance-runtime.md#script-logs). |
| `MAINTENANCE_FILE_LOGGING` | `true`; `true` or `false` | Set `false` to keep script output on the console only. The `image-security` container sets it, because its output already reaches the log collectors and its root filesystem is read-only. `gpu-host/deploy.py` honours it too. |

Standard operating-system variables such as `SUDO_USER`, `CAROOT`,
`LOCALAPPDATA`, and `XDG_DATA_HOME` may be consulted by specific tools for
platform integration. They are not stack configuration and should not be added
to `.env` or `.env.optional`.

## Operating guidelines

### Initial setup

1. Copy the template with `cp .env.example .env`.
2. Replace every `replace_with_...` placeholder and every example identity.
3. Set file permissions with `chmod 600 .env`.
4. Validate interpolation with `docker compose config --quiet`.
5. Review the fully rendered configuration with `docker compose config`; store
   rendered output only in a protected temporary location because it contains
   secrets.
6. Start only the intended profiles.

For an optional profile, additionally run
`cp .env.optional.example .env.optional`, set mode `0600`, populate that
profile's values, and use
`docker compose --env-file .env --env-file .env.optional ...`.

Compose reads environment files for interpolation but does not execute shell
expressions. Generate values first and paste literal output. Do not use command
substitutions such as `$(openssl rand ...)` in either environment file.

### Precedence

Shell environment values take precedence over values loaded from an environment
file. When `--env-file` is supplied, Compose uses that selected file instead of
the project `.env`; otherwise it discovers the default `.env`. Multiple
`--env-file` options are layered in command-line order, with later files
overriding earlier files. Defaults declared in `docker-compose.yml` apply only
when the selected inputs do not set a value. The `-p` command option has
precedence over `COMPOSE_PROJECT_NAME`.

Use one controlled source per environment. The committed optional Compose module
uses `.env.optional.example` only for safe interpolation defaults; explicit
`.env.optional` values take precedence when it is loaded after `.env`. Avoid
casually exporting variables in interactive shells because they can silently
override reviewed values.

### Change management

- Treat `.env.example`, `.env.optional.example`, and this document as the schema.
  Update the applicable template whenever an operator-facing variable is added,
  renamed, or removed.
- Review configuration changes through source control, but keep real secret
  values out of source control, issue trackers, logs, and rendered artifacts.
- Test with `docker compose config --quiet` before every deployment.
- Recreate affected containers after changes; a restart does not replace a
  container's environment.
- Back up stateful services before changing identities, encryption keys, database
  settings, embedding dimensions, or project names.
- Record the owner, reason, approval, deployment date, and rollback value for
  production changes.

### Secret lifecycle

- Generate at least 256 bits of entropy for local random secrets.
- Use separate values for every variable and every environment.
- Store production secrets in a managed secrets service with audit logging and
  least-privilege access.
- Rotate provider tokens and authentication secrets on a schedule and
  immediately after suspected exposure.
- Coordinate producer and consumer updates; do not rotate one side of a shared
  credential independently.
- Never print `docker compose config` into CI logs. It renders secret values.
- If a secret was committed, rotate it immediately and remove it from history
  using the organization's incident process; deleting the current line is not
  sufficient.

### Values intentionally kept out of environment files

Container image references and digests, network topology, internal service names,
mount paths, least-privilege flags, and security options remain in
`docker-compose.yml` or `compose.optional.yml`. They are version-controlled
integrity and architecture controls, not routine operator knobs. Change them
through reviewed Compose changes rather than untracked environment overrides.
