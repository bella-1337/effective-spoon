# Diagrams

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

[← Back to the README](../README.md#documentation)

Diagrams of the stack's components and flows. Each diagram is one Mermaid
source, `NN-name.mmd`, in this directory: the source is the file you edit. The
documentation site draws every diagram on this page with Mermaid.js, which it
serves itself from `diagrams/assets/` (MIT,
[mermaid-js/mermaid](https://github.com/mermaid-js/mermaid)), so the page makes
no third-party requests. GitHub and most editors also draw a `.mmd` file or a
`mermaid` code block directly.

## Conventions

In the architecture diagrams, clients and external services sit in their own
subgraphs outside the **LiteLLM stack — Docker Compose host** subgraph, and
subgraphs inside the host mark networks or optional Compose profiles. Solid
arrows (`-->`, `==>` for the main request path) are synchronous requests;
dotted arrows (`-.->`) are asynchronous telemetry or background work; a line
without an arrow is a denied or static relationship. Node colours come from
the `classDef` lines at the end of each source: backend, bus, cloud, database,
external, frontend, and security.

The flows are Mermaid sequence diagrams: participants with lifelines, time
running from top to bottom, and `alt`/`else`, `opt`, `loop`, and `par`/`and`
frames.

## Architecture

### System context

Clients, the services inside the stack, and the external providers, search engines, and websites it calls.

Who calls the stack, what runs inside the Docker host, and which services live outside it.

**Clients**

- Browsers, SDKs, and agents reach the stack only through Traefik over HTTPS
- API clients authenticate to LiteLLM with a virtual key or the master key
- Operators use Grafana, plus Lens or the documentation site when enabled; people chat through Open WebUI when its profile runs

**Inside the stack**

- LiteLLM is the single gateway for models, search, MCP tools, and guardrails
- Presidio, SearXNG, Xberg, PostgreSQL, and telemetry stay on internal networks
- Metrics land in Prometheus and container logs and traces in Loki by default

**Outside the stack**

- Only the models named in .env serve completions, each from a Bedrock, Azure OpenAI, or Vertex AI location inside DATA_SOVEREIGNTY_REGION; a separate GPU host runs the Strands Decider classifier behind a TLS proxy trusted through its mkcert CA
- SearXNG scrapes public engines — review their terms of use
- Xberg reaches public HTTPS sites through the Squid egress proxy, minus the adult-content and gaming deny lists, or only listed sites in allowlist mode

```mermaid
--8<-- "diagrams/01-system-context.mmd"
```

Source: [`01-system-context.mmd`](01-system-context.mmd)

### Network boundaries

The `edge`, `internal`, `lens-storage`, `xberg-sandbox`, `egress`, and Docker-monitor networks, and what each one can reach.

Each Compose network is a trust zone; only Traefik publishes host ports.

**Ingress**

- Only Traefik publishes host ports 80 and 443
- edge members are reachable only through a Traefik host rule
- SearXNG, databases, and telemetry have no route from clients

**Isolation**

- Xberg sits on xberg-sandbox with LiteLLM and its proxies, plus the optional Open WebUI and its upload extractor
- Its outbound HTTPS goes through Squid and its DNS through a filtering resolver, which Squid also uses
- The optional browser-mcp (dev only) uses the same Squid from its own browser-sandbox network, so it cannot reach Xberg
- <span class="profile profile-lens">lens</span> <span class="profile profile-openwebui">openwebui</span> lens-preflight and openwebui-preflight (optional profiles) run with no network at all
- <span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span> Traefik strips X-OpenWebUI-* identity headers, so only Open WebUI on the internal network can name a user to litellm-prod

**Docker socket**

- Traefik, Alloy, and the image scanner never mount the socket
- Each reaches Docker through its own socket proxy on a dedicated network
- The proxies allow read-only GET calls; POST is disabled

```mermaid
--8<-- "diagrams/02-network-boundaries.mmd"
```

Source: [`02-network-boundaries.mmd`](02-network-boundaries.mmd)

### Observability pipeline

How metrics reach Prometheus and logs and traces reach Loki through Alloy, how Grafana reads them, and how alerts leave the stack.

Metrics go to Prometheus, logs and spans to Loki through Alloy; operators read them in Grafana.

**Ingest paths**

- Alloy ships container logs to Loki and joins multi-line entries
- litellm-prod sends content-free OTLP spans to Alloy, which writes one Loki line per span with job="traces"
- Prometheus scrapes litellm-prod and the exporters directly
- <span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span> Open WebUI pushes OTLP metrics to Alloy, which remote-writes them to Prometheus; only its server spans reach Loki
- <span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span> Grafana keeps Open WebUI's dashboard and alert in their own Open WebUI folder

**Stores**

- Prometheus: metrics source of truth
- Loki: container logs and span lines
- LiteLLM PostgreSQL stays the system of record for spend and identity; Grafana reads it through grafana_ro

**Access and alerts**

- Grafana OSS cannot restrict data sources per user, so only operators get access
- grafana/alerting is the single source of alert rules
- Configure a Grafana contact point or alerts cannot notify anyone

```mermaid
--8<-- "diagrams/03-observability-pipeline.mmd"
```

Source: [`03-observability-pipeline.mmd`](03-observability-pipeline.mmd)

### LiteLLM Lens profile

<span class="profile profile-lens">lens</span>

The optional Lens service, its private ClickHouse store, agent trace uploads, and the gateway connection.

AI review of agent traces, embedded in the LiteLLM dashboard and built from a pinned Lens commit.

**Trace path**

- Agents upload OTLP traces to LENS_HOST/v1/traces with a tracing key
- The production gateway exports content-free spend records for cost matching
- Lens keeps traces for LENS_TRACE_RETENTION_DAYS

**Isolation**

- ClickHouse and its Keeper sit alone with Lens on lens-storage
- The production gateway enables Lens only while the lens service resolves
- lens-preflight rejects missing or reused secrets

**Access**

- Gateway admins open Lens in the dashboard with their session
- The standalone UI needs LENS_ADMIN_TOKEN
- Analysis models run only through a dedicated gateway key

```mermaid
--8<-- "diagrams/26-lens-profile.mmd"
```

Source: [`26-lens-profile.mmd`](26-lens-profile.mmd)

### Open WebUI profile

<span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span>

The optional Open WebUI chat interface, its database in the shared PostgreSQL, its optional Microsoft Entra ID sign-in, and how it forwards each signed-in user to the production gateway.

A chat interface on litellm-prod whose requests are billed and logged to the person, not to its shared key.

**User forwarding**

- Open WebUI calls litellm-prod on the internal network with its own virtual key
- It adds X-OpenWebUI-User-Id and X-OpenWebUI-User-Email to every model request
- litellm-prod records the Id as the request's user and the Email as its customer
- Grafana's Open WebUI Spend per Person dashboard reads each person's spend from litellm_prod

**Trust boundary**

- Traefik removes every X-OpenWebUI-* identity header from public requests
- The contracts fail if a gateway trusts a header that Traefik does not remove
- LiteLLM alone decides who may use which model; Open WebUI's own model permissions are off

**Accounts and data**

- The first administrator comes from .env.optional; new sign-ups wait as pending
- The openwebui role owns only the openwebui database
- OFFLINE_MODE: bundled embedding and speech models, no downloads or update checks

**Tools**

- Web search queries SearXNG directly on the internal network, bypassing LiteLLM
- Pages the model reads with fetch_url, # URLs, and Attach Webpage go through Xberg's egress proxy and deny lists; the stack services Open WebUI calls directly are refused as pages
- Xberg extraction goes through litellm-prod's /xberg/mcp with the same credential as models, the shared key or the person's Entra token, and user headers
- The shared key needs the xberg MCP grant, and then every approved user may use both tools, web search and Xberg extraction; with forwarded tokens, each person's team or own key needs the grant
- Xberg tool calls record the user's email as end_user, not the user ID
- Uploaded files are extracted by openwebui-xberg, an Xberg REST API on the xberg-sandbox network that Open WebUI joins
- Open WebUI's OTLP metrics and request spans go through Alloy to Prometheus and Loki, shown in Grafana's Open WebUI folder

```mermaid
--8<-- "diagrams/29-openwebui-profile.mmd"
```

Source: [`29-openwebui-profile.mmd`](29-openwebui-profile.mmd)

### Documentation site profile

<span class="profile profile-docs">docs</span>

The optional `docs` profile: the versioned site, the newest releases (`DOCS_RELEASES`, default 5) plus the deployed revision as `dev`, behind Traefik at `DOCS_HOST`, and how its image is built.

The same site as docs serve --all-versions, built into the image and served as static files.

**Every version**

- Every release from the Git history, latest, and the checked-out tree as dev, with the version selector
- The dev banner names the commit
- Rebuild the image after each upgrade and each release

**Build**

- The build stage runs docs site --working-tree with the Git history as a read-only build context
- Each version is built in strict mode with its own pinned toolchain, so a broken link fails the image
- Git, Graphviz, the toolchains, and the history stay in the build stage
- Dockerfile.dockerignore keeps .env and runtime state out of the context
- docs-site/branding.toml, the same file GitHub and GitLab Pages read, puts the company name, logo, theme.css, and colour preset into every version; .env does not change the site

**Serving**

- The Python standard-library server: no directory listings, no hidden paths
- Non-root, read-only root, no capabilities, and tmpfs only for /tmp
- Traefik answers only GET and HEAD and adds the CSP and frame headers
- No sign-in, so DOCS_HOST stays on the private network

```mermaid
--8<-- "diagrams/28-docs-profile.mmd"
```

Source: [`28-docs-profile.mmd`](28-docs-profile.mmd)

### Xberg MCP sandbox

MCP extraction through LiteLLM, the sandbox network, and filtered egress: deny lists by default, or an allowlist.

LiteLLM is the authentication boundary; Xberg fetches remote documents only through a filtering resolver and proxy.

**Request path**

- Clients call /mcp or /mcp-rest/tools/call on LiteLLM, never Xberg directly
- On production, people sign in with Entra from their MCP client; scripts use a virtual key. Either way the LiteLLM grant decides
- Only extract, detect_mime_type, get_version, and list_formats are exposed
- Explicit injection phrases in tool results are redacted before return

**Sandbox**

- Xberg has no route to the internal network or the Internet
- Local paths and file:// URIs are disabled; only uploads and https:// URLs
- <span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span> With the openwebui profile, openwebui-xberg runs the Xberg REST API in the same sandbox for Open WebUI's uploads; only services on xberg-sandbox reach it, and it requires the same token
- Both Xberg processes refuse callers without XBERG_API_TOKEN; the gateways and Open WebUI send it

**Egress control**

- Default denylist mode: any public HTTPS host except the adult-content and gaming lists and manual deny entries
- xberg-dns answers NXDOMAIN for denied names; Squid resolves through it and denies private ranges and IP addresses
- Allowlist mode allows only listed hosts; all files are generated from security/xberg-destinations.toml
- <span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span> Open WebUI's own page fetches (fetch_url, # URLs, Attach Webpage) use the same proxy and deny lists

```mermaid
--8<-- "diagrams/06-xberg-mcp-sandbox.mmd"
```

Source: [`06-xberg-mcp-sandbox.mmd`](06-xberg-mcp-sandbox.mmd)

### Image-security monitor

Trivy and CISA KEV scanning, private evidence, and the alert path.

Scheduled Trivy and CISA KEV scanning of the digests actually running, with private reports and Prometheus alerts.

**Scan scope**

- Every running service, using the platform-specific digest
- Registry images are scanned remotely without the Docker socket
- Local or mutable images are reported unknown, not clean

**Evidence**

- Private Trivy JSON and KEV evidence (0700 / 0600)
- One aggregate textfile with no CVE IDs or secrets
- SBOMs and licence evidence are generated after each scan

**Policy**

- Scheduled mode fails only on operational errors
- --enforce also fails on an unexcepted KEV or fixable Critical
- Exceptions are time-limited and alert before expiry

```mermaid
--8<-- "diagrams/08-image-security.mmd"
```

Source: [`08-image-security.mmd`](08-image-security.mmd)

### Data layer and backups

Database owners, read-only readers, and the backup path to off-host storage.

Which service owns each database, who reads it with which role, and where backups go.

**Owners**

- litellm-prod owns litellm_prod on the shared PostgreSQL, which also holds litellm_dev
- postgres-init creates litellm_dev on a fresh volume

**Readers**

- Grafana reads with the read-only grafana_ro role
- postgres-exporter exposes database health to Prometheus

**Backups**

- Custom-format dumps validated by pg_restore
- Partial backups never advance the last-success metric
- Replicate off-host; a local backup does not survive host loss

```mermaid
--8<-- "diagrams/09-data-layer.mmd"
```

Source: [`09-data-layer.mmd`](09-data-layer.mmd)

### Production profile

<span class="profile profile-prod">prod</span>

Everything the `prod` profile runs, with its clients and external providers.

Stable production serving with isolated state, the region-locked providers, tools, and default observability.

**Request path**

- Clients reach litellm-prod only through Traefik on the production hostname
- No PII policy is attached: prompts reach the providers unmasked unless a request names the presidio-pii guardrail
- The Claude routers ask the Strands Decider on the remote GPU host for a tier, then call that router's tier model from .env

**State and telemetry**

- litellm_prod keeps keys, budgets, and spend without prompt content
- Prometheus scrapes metrics; Loki stores container logs and traces through Alloy
- Lens is an optional profile, not part of the default path

**Production limits**

- No Qdrant cache, pgvector store, or BGE-M3 embeddings in production
- Xberg reaches the Internet only through the Squid proxy and its filtering resolver
- The Chat UI is disabled; the demo profile seeds data only when explicitly enabled

```mermaid
--8<-- "diagrams/21-prod-profile.mmd"
```

Source: [`21-prod-profile.mmd`](21-prod-profile.mmd)

### Coding request path

The components a request to `claude-router`, `claude-router-high-complexity`, or `claude-router-max-complexity` passes through.

A coding prompt is classified by the Strands Decider and completed by the model assigned to its tier.

**Request path**

- The client calls one of the three router models through Traefik, choosing how much capability and cost the task may use
- LiteLLM authenticates, applies budgets and guardrails, then hands off to the Auto Router
- The response returns in the format the client called: OpenAI chat completions, or the Anthropic Messages API that Claude Code uses ([Claude Code in VS Code](../docs/claude-code-vscode.md))

**Decision**

- Only the classification request goes to the Strands Decider
- Each tier maps to that router's tier model from .env (CLAUDE_ROUTER_<TIER>_MODEL, CLAUDE_ROUTER_HIGH_COMPLEXITY_<TIER>_MODEL, or CLAUDE_ROUTER_MAX_COMPLEXITY_<TIER>_MODEL)
- A tier model can be a MODEL_EFFORT_VARIANTS entry: Sonnet or Opus at a fixed thinking effort
- A slow or failed classification is scored locally by LiteLLM, as is every request when no GPU host (STRANDS_DECIDER_API_BASE) is configured

**Telemetry**

- Classifier and completion calls are both traced
- Spans and metrics carry no prompt content
- Validate tier accuracy on representative prompts before relying on savings

```mermaid
--8<-- "diagrams/23-coding-request-path.mmd"
```

Source: [`23-coding-request-path.mmd`](23-coding-request-path.mmd)

## Flows

### Chat completion request

Authentication, opt-in Presidio masking, routing, provider call, and telemetry for one request.

From the client's HTTPS call to the response, through edge limits, authentication, PII masking when the request selects the presidio-pii guardrail, routing, and telemetry.

```mermaid
--8<-- "diagrams/10-chat-request-flow.mmd"
```

Source: [`10-chat-request-flow.mmd`](10-chat-request-flow.mmd)

### Claude router tier selection

Strands Decider classification, environment-configured tier mapping, and the default-model fallback.

Keywords or the Strands Decider pick the tier; only the classification request goes to the Decider, on the remote GPU host.

```mermaid
--8<-- "diagrams/11-coding-router-flow.mmd"
```

Source: [`11-coding-router-flow.mmd`](11-coding-router-flow.mmd)

### Prompt that triggers an Xberg tool call

From the user's prompt: the app offers the xberg tools, the model decides to call `extract`, and LiteLLM runs it through the egress filter and asks the model again.

The user only writes a prompt; the chat app offers the xberg tools, the model decides to call extract, and LiteLLM runs the call and asks the model again in the same request.

```mermaid
--8<-- "diagrams/24-xberg-tool-call-flow.mmd"
```

Source: [`24-xberg-tool-call-flow.mmd`](24-xberg-tool-call-flow.mmd)

### Prompt that triggers a search tool call

From the user's prompt: the model decides to search, the agent runs `/v1/search/searxng-search`, and the model answers from the results.

The user only writes a prompt; the model decides to search, and because web search interception is off, the agent runs searxng-search and asks the model again.

```mermaid
--8<-- "diagrams/25-search-tool-call-flow.mmd"
```

Source: [`25-search-tool-call-flow.mmd`](25-search-tool-call-flow.mmd)

### Stack start-up order

One-shot init jobs and health-check dependencies when a profile starts.

One-shot init jobs and health checks that run when a profile starts, in Compose dependency order.

```mermaid
--8<-- "diagrams/14-stack-startup-flow.mmd"
```

Source: [`14-stack-startup-flow.mmd`](14-stack-startup-flow.mmd)

### Alerting

Grafana rule evaluation and notification routing.

Grafana rule files stay the single source; Grafana evaluates PromQL rules against Prometheus and LogQL rules (error lines per service) against Loki, shows firing alerts on the Stack health home dashboard, and sends critical alerts to Microsoft Teams when GRAFANA_TEAMS_WEBHOOK_URL is set.

```mermaid
--8<-- "diagrams/15-alerting-flow.mmd"
```

Source: [`15-alerting-flow.mmd`](15-alerting-flow.mmd)

### Image-security scan

One scanner run, from the lock to SBOM generation and the release gate.

One scheduled or manual run of the fail-closed image scanner.

```mermaid
--8<-- "diagrams/16-image-scan-flow.mmd"
```

Source: [`16-image-scan-flow.mmd`](16-image-scan-flow.mmd)

### Upgrade and rollback

Compatibility check, rollback point, regression suite, and both rollback modes.

Compatibility check, rollback point, regression suite, and the two rollback modes.

```mermaid
--8<-- "diagrams/17-upgrade-rollback-flow.mmd"
```

Source: [`17-upgrade-rollback-flow.mmd`](17-upgrade-rollback-flow.mmd)

### Backup and restore

Validated backups and the staging-database restore.

Validated, checksummed backups and a restore that never drops the existing database first.

```mermaid
--8<-- "diagrams/18-backup-restore-flow.mmd"
```

Source: [`18-backup-restore-flow.mmd`](18-backup-restore-flow.mmd)

### First deployment

The getting-started steps, including the TLS choice.

The getting-started steps, including the on-prem versus local-development TLS choice.

```mermaid
--8<-- "diagrams/19-first-deployment-flow.mmd"
```

Source: [`19-first-deployment-flow.mmd`](19-first-deployment-flow.mmd)

### CI and release

GitHub Actions and GitLab CI checks, tagged releases, publishing of the documentation site, and the manual on-prem deployment.

Identical GitHub Actions and GitLab CI pipelines, GitHub code scanning, the documentation site, and where a human still deploys.

```mermaid
--8<-- "diagrams/20-ci-release-flow.mmd"
```

Source: [`20-ci-release-flow.mmd`](20-ci-release-flow.mmd)

## Updating diagrams

Keep the diagrams in step with the stack. Whenever a change adds, removes,
renames, or reconnects a service, network, profile, data store, external
dependency, or flow step, update every affected `.mmd` file in the same change.
A new diagram also needs a section on this page, or on
[Dev diagrams](../docs/dev/diagrams.md) when it shows only the development
profile, with a `mermaid` fence that includes its source:

````markdown
```mermaid
;--8<-- "diagrams/NN-name.mmd"
```
````

(Without the leading `;`, which keeps this example from being included.)

Preview with `./scripts/maintenance.py docs serve`, or paste the source into any
Mermaid editor. Use standard Mermaid syntax only (`flowchart` or
`sequenceDiagram`, `subgraph`, `classDef`); there is no separate renderer or
build step, so a source that Mermaid cannot parse shows its error on the
page.
