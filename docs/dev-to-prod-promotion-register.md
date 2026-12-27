# Development-to-production capability promotion register

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

This register tracks behavior that exists in the development profile but is not
enabled in production. It is intended to survive repeated LiteLLM upgrades:
promote one capability bundle at a time instead of copying the complete
development configuration into production.

## Register version

| Field | Value |
| --- | --- |
| Register tag | `dev-to-prod-register/v1.3.0` |
| Snapshot date | `2026-12-27` |
| Repository baseline | `9fac170` |
| Production LiteLLM image | `v1.108.35@sha256:131a01b2ca3ae85d279c5d99b5e97de4aceaee3167d15de8fd344baef80d3556` |
| Development LiteLLM image | `v1.116.0-rc.1@sha256:08554e79785746ff0f35963caa1d0ec3e9b400cdef0b09c9976de8a3dd2b3e5d` (release candidate) |

Increment the register tag when the inventory, status model, or promotion
requirements change:

- patch: wording, evidence, or verification corrections;
- minor: add a capability or materially extend its promotion requirements;
- major: change the status model or promotion process.

The register version is independent of LiteLLM versions. A future release delta
must record its own source production version, source development version, and
candidate stable version.

## Status and version tags

Each capability has stable tags:

- `id`: permanent identifier used by release deltas and tests;
- `register-added`: first register version containing the capability;
- `state`: current lifecycle state;
- `stable-support`: first verified stable LiteLLM version, or `unverified`;
- `activation`: expected production activation method.

Allowed states are:

1. `dev-only`
2. `stable-supported`
3. `prod-disabled`
4. `prod-canary`
5. `prod-enabled`
6. `retired`
7. `never-promote`

`stable-supported` requires evidence from the candidate image's own validation
and the repository regression checks. Release notes alone are not sufficient.

## Capability modules

The gateway side of several entries is a capability module in
`litellm/modules/capabilities/`: `D2P-005` `mcp-tool-filter`, `D2P-006`
`semantic-cache`, `D2P-008` `embeddings`, `D2P-009` `vector-store`, and
`D2P-012` `xberg-index`, and `D2P-023` `pii-policy`. Each module names its entry (`register:`), the
capabilities it requires, and the environment it needs. `config.dev.yaml`
lists them in `x-capabilities`. Promoting one means listing it in
`config.prod.yaml`'s `x-capabilities` in a reviewed change, providing its
environment to the production gateway, and starting its services with its
capability profile (`semantic-cache` or `vector-store`), after the entry's
promotion plan is complete. The `capability_failures` contract rejects a
module without a register entry and a config that lists an unknown module.

## Promotion rules

1. Promote a capability bundle: image support, configuration, dependencies,
   secrets, storage, health checks, monitoring, backup, verification, and
   rollback.
2. Deploy the new stable LiteLLM image with existing production behavior before
   activating newly supported capabilities.
3. Keep development and production hostnames, databases, credentials, caches,
   vector stores, and test data isolated.
4. Give every promoted capability an independent off switch.
5. Pin every image and model artifact used by production to a reviewed immutable
   reference.
6. Do not mark a capability `prod-enabled` until production verification and its
   rollback procedure have both been exercised.

## Current delta summary

| ID | Capability | State | Stable support | Activation |
| --- | --- | --- | --- | --- |
| <span class="profile profile-dev">dev</span> `D2P-001` | LiteLLM candidate image | `dev-only` | `unverified` | image digest |
| `D2P-002` | Development model entries | mixed | `unverified` | config |
| <span class="profile profile-dev">dev</span> `D2P-003` | 60-second request timeout | `dev-only` | not version-gated | config |
| `D2P-004` | LiteLLM Chat UI | `prod-canary` | `v1.108.2` | config |
| <span class="profile profile-dev">dev</span> `D2P-005` | Semantic MCP tool filtering | `dev-only` | `unverified` | config |
| <span class="profile profile-dev">dev</span> `D2P-006` | Semantic response cache | `dev-only` | `unverified` | request opt-in |
| <span class="profile profile-dev">dev</span> `D2P-007` | Qdrant cache service | `dev-only` | not LiteLLM-only | service |
| <span class="profile profile-dev">dev</span> <span class="profile profile-bge-m3">bge-m3</span> `D2P-008` | BGE-M3 embedding service | `dev-only` | not LiteLLM-only | service |
| <span class="profile profile-dev">dev</span> `D2P-009` | Vector-store registry | `dev-only` | `unverified` | config |
| <span class="profile profile-dev">dev</span> `D2P-010` | pgvector storage and migration | `dev-only` function | not LiteLLM-only | service |
| <span class="profile profile-dev">dev</span> `D2P-011` | LiteLLM pgvector connector | `dev-only` | `unverified` | service |
| <span class="profile profile-dev">dev</span> `D2P-012` | Xberg automatic indexing | `dev-only` | `unverified` | callback |
| <span class="profile profile-dev">dev</span> `D2P-013` | Feature environment and secrets | `dev-only` | not version-gated | service |
| `D2P-014` | Remote Strands Decider decision model | shared | `unverified` | service |
| `D2P-015` | LiteLLM coding Auto Router | shared | `unverified` | config |
| `D2P-016` | Decider DNS, TLS, and network policy | shared | not version-gated | infrastructure |
| <span class="profile profile-dev">dev</span> `D2P-017` | Automatic demo-data seeding | `never-promote` | not applicable | profile |
| <span class="profile profile-dev">dev</span> `D2P-018` | Dev database, hostname, and route | `never-promote` | not applicable | isolation |
| <span class="profile profile-dev">dev</span> `D2P-019` | Feature monitoring and dashboards | `dev-only` | not version-gated | observability |
| <span class="profile profile-dev">dev</span> `D2P-020` | Feature verification scripts | `dev-only` | not version-gated | tooling |
| `D2P-021` | Upgrade compatibility assertions | `dev-only` | not version-gated | tooling |
| `D2P-022` | Multi-service rollback coverage | `dev-only` | not version-gated | tooling |
| <span class="profile profile-dev">dev</span> `D2P-023` | PII masking policy | `dev-only` | not version-gated | config |
| <span class="profile profile-dev">dev</span> <span class="profile profile-agents">agents</span> `D2P-024` | A2A agents behind the agent gateway | `dev-only` | `unverified` | service |
| <span class="profile profile-dev">dev</span> <span class="profile profile-browser">browser</span> `D2P-025` | Shared web browser | `dev-only` | `unverified` | service |

## Capability plans

### D2P-001 - LiteLLM candidate image

<span class="profile profile-dev">dev</span>

Tags: `register-added:v1.0.0`, `state:dev-only`,
`stable-support:unverified`, `activation:image-digest`.

Dev uses a prerelease image while prod uses an older stable image.

Promotion plan:

1. Select a stable tag and digest.
2. Run `./scripts/maintenance.py upgrade check` before editing Compose.
3. Run dev on that exact stable digest and complete the regression suite.
4. Prepare a rollback point and database backup.
5. Deploy the stable image to prod without enabling new capabilities.
6. Verify schema, authentication, health, guardrails, logging, and metrics.
7. Activate eligible capabilities separately.

### D2P-002 - Development model entries

Tags: `register-added:v1.0.0`, `state:mixed`,
`stable-support:unverified`, `activation:config`.

Dev adds `test-model` and `bge-m3`. Both profiles expose `strands-decider` for direct
Decisions calls and, when their `DEFAULT_MODEL` settings are set,
`claude-router`, `claude-router-high-complexity`, and
`claude-router-max-complexity` for four-tier coding classification.

Promotion plan:

- <span class="profile profile-dev">dev</span> `test-model`: tag `state:never-promote`; keep a regression assertion that it is
  absent from production.
- `strands-decider` and `claude-router`: validate with `D2P-014` and `D2P-015`; assign
  budgets, rate limits, tier models, and fallback behavior before broad access.
- <span class="profile profile-dev">dev</span> <span class="profile profile-bge-m3">bge-m3</span> `bge-m3`: promote with `D2P-008`; do not expose it before production embedding
  capacity and access policy are defined.

### D2P-003 - Request timeout

<span class="profile profile-dev">dev</span>

Tags: `register-added:v1.0.0`, `state:dev-only`,
`stable-support:not-version-gated`, `activation:config`.

Dev uses 60 seconds and prod uses 120 seconds.

Promotion plan:

1. Measure production provider latency and timeout percentiles.
2. Confirm the target SLO and retry behavior.
3. Test long-running supported requests against the candidate value.
4. Change prod only when the measured SLO supports it.

This difference may remain environment-specific.

### D2P-004 - LiteLLM Chat UI

Tags: `register-added:v1.0.0`, `state:prod-canary`,
`stable-support:v1.108.2`, `activation:config`.

Production enables `enable_chat_ui: true` on the `v1.108.2` LTS image, which
recognizes the setting, and accepts master-key sign-in to the UI
(`disable_env_credential_login: false`). Steps 2 to 4 below are still open, so
the capability stays `prod-canary` rather than `prod-enabled`.

Promotion plan:

1. Validate the candidate stable image recognizes `enable_chat_ui`.
2. Review login, session, CSRF, model authorization, and public-route behavior.
3. Restrict the initial rollout to approved users and models.
4. Add an authenticated UI smoke test and operator ownership.
5. Keep a config-only off switch.

### D2P-005 - Semantic MCP tool filtering

<span class="profile profile-dev">dev</span>

Tags: `register-added:v1.0.0`, `state:dev-only`,
`stable-support:unverified`, `activation:config`.

Dev uses BGE-M3 with `top_k: 3` and a `0.3` similarity threshold.

Promotion plan:

1. Promote `D2P-008` first.
2. Evaluate representative multilingual tool descriptions and false exclusions.
3. Verify semantic selection can only reduce the authoritative MCP allowlist and
   can never grant a tool.
4. Define fail-closed or unfiltered fallback behavior explicitly.
5. Canary by team or key and monitor selection latency and errors.

### D2P-006 - Semantic response cache

<span class="profile profile-dev">dev</span>

Tags: `register-added:v1.0.0`, `state:dev-only`,
`stable-support:unverified`, `activation:request-opt-in`.

Dev uses authenticated Qdrant caching with `mode: default_off`, asynchronous chat
completions, end-user scoping, a `0.92` threshold, and BGE-M3 embeddings.

Promotion plan:

1. Promote `D2P-007` and `D2P-008`.
2. Use a distinct production collection and credential.
3. Keep `mode: default_off` for the initial production release.
4. Restrict use to approved single-turn, non-sensitive workloads.
5. Define TTL, invalidation, erasure, purge, storage limits, and false-hit
   monitoring.
6. Test tenant, organization, team, key, and end-user isolation.
7. Prevent opt-in for tool calls, RAG, personalized, permission-sensitive, and
   time-sensitive workflows unless separately approved.
8. Provide a config-only emergency disable path.

### D2P-007 - Qdrant cache service

<span class="profile profile-dev">dev</span>

Tags: `register-added:v1.0.0`, `state:dev-only`,
`stable-support:not-litellm-only`, `activation:service`.

The current dev service stores data in a bounded 1 GB `tmpfs`.

Promotion plan:

1. Create a separate `qdrant-prod` service; do not reuse the dev instance.
2. Use a persistent encrypted volume and a prod-only credential.
3. Define resource limits, retention, snapshots, restore tests, and capacity
   alerts.
4. Keep the service internal and authenticated.
5. Verify restart, corruption recovery, and cache purge procedures.

### D2P-008 - BGE-M3 embedding service

<span class="profile profile-dev">dev</span> <span class="profile profile-bge-m3">bge-m3</span>

Tags: `register-added:v1.0.0`, `state:dev-only`,
`stable-support:not-litellm-only`, `activation:service`.

Dev calls BGE-M3 in the optional on-host `bge-m3` profile, served by Text
Embeddings Inference on the stack host's GPU, on the internal `bge-m3-local`
network with an API key. The image and model revision are pinned in
`compose.optional.yml`.

Promotion plan:

1. Select a production embedding service: a separate instance of the on-host
   profile or a managed service. Do not share the dev instance.
2. Keep the network internal and use a production-only API key; add verified
   TLS if the service ever leaves the stack host.
3. Review the pinned image and model artifact provenance and license.
4. Validate 1,024-dimensional output compatibility and multilingual quality.
5. Capacity-test GPU memory, concurrency, cold starts, and request limits.
6. Define availability and failure behavior for cache, vector search, and MCP
   filtering.
7. Add readiness, latency, GPU, saturation, and error alerts.

### D2P-009 - Vector-store registry

<span class="profile profile-dev">dev</span>

Tags: `register-added:v1.0.0`, `state:dev-only`,
`stable-support:unverified`, `activation:config`.

Dev registers the `sme-knowledge` pgvector store.

Promotion plan:

1. Create a production store identifier and credential.
2. Define document, team, and tenant authorization.
3. Document data classification, residency, retention, export, erasure, and
   restore behavior.
4. Validate the candidate image's registry and search behavior.
5. Expose the store only after `D2P-010` and `D2P-011` pass production checks.

### D2P-010 - pgvector storage and migration

<span class="profile profile-dev">dev</span>

Tags: `register-added:v1.0.0`, `state:dev-only-function`,
`stable-support:not-litellm-only`, `activation:service`.

`vector-postgres`, its migration and access jobs, and its exporter run with the
`dev` profile only, as does the `litellm-pgvector` connector. Production-only
deployments do not start them, and the backup records `vector_store` as not
deployed there.

Promotion plan:

1. Prefer separate dev and prod databases, users, volumes, and backup sets.
2. Apply least-privilege database roles.
3. Version schema migrations and validate forward and rollback compatibility.
4. Add storage and index-growth alerts.
5. Extend database backup and restore scripts to the final topology.
6. Exercise restore before production activation.

### D2P-011 - LiteLLM pgvector connector

<span class="profile profile-dev">dev</span>

Tags: `register-added:v1.0.0`, `state:dev-only`,
`stable-support:unverified`, `activation:service`.

The current connector is built from a fixed upstream commit and calls
`litellm-dev` for embeddings.

Promotion plan:

1. Create a prod connector with a reviewed release or commit and immutable image
   digest.
2. Point it only at the prod vector database and prod embedding endpoint.
3. Use a separate API key and resource limits.
4. Validate unauthenticated rejection, invalid dimensions, unknown stores,
   malformed content, health, and restart behavior.

### D2P-012 - Xberg automatic indexing

<span class="profile profile-dev">dev</span>

Tags: `register-added:v1.0.0`, `state:dev-only`,
`stable-support:unverified`, `activation:callback`.

The dev callback indexes successful Xberg extraction results as a bounded,
best-effort background task.

Promotion plan:

1. Define user/team/tenant/store authorization for ingestion.
2. Treat extracted documents as untrusted content and define prompt-injection
   handling.
3. Add durable job state, idempotency, bounded retry, backpressure, and audit
   events.
4. Support complete source update and erasure.
5. Decide and document whether indexing failure affects extraction success.
6. Keep the callback independently disableable.

### D2P-013 - Feature environment and secrets

<span class="profile profile-dev">dev</span>

Tags: `register-added:v1.0.0`, `state:dev-only`,
`stable-support:not-version-gated`, `activation:service`.

Dev receives pgvector, Qdrant, vector database, and embedding endpoint settings.

Promotion plan:

1. Create distinct production endpoints and secrets.
2. Source them from the production secret-management mechanism.
3. Fail startup when required values are missing.
4. Never reuse dev credentials or publish resolved Compose output.
5. Add rotation and revocation procedures.

### D2P-014 - Remote Strands Decider decision model

Tags: `register-added:v1.0.0`, `state:shared`,
`stable-support:unverified`, `activation:service`.

Promotion plan:

1. Build the Strands Decider image and deploy it with the pinned model revision
   on the separate GPU host with the `gpu-host/` stack (`gpu-host/deploy.py`).
2. Benchmark memory, latency, throughput, and thermal stability on the actual
   GPU, chosen by the
   [GPU recommendations](hardware-sizing.md#gpu-recommendations).
3. Evaluate the four coding tiers on a representative, labeled prompt set with
   `./scripts/maintenance.py coding-router-compare`.
4. Test malformed requests, oversized input, concurrency, and model unavailability.
5. Keep the Decider credential independent from LiteLLM client credentials and rotate it.
6. Try a smaller Strands Decider v2 checkpoint if E4B lacks safe memory headroom.

### D2P-015 - LiteLLM coding Auto Router

Tags: `register-added:v1.0.0`, `state:shared`,
`stable-support:unverified`, `activation:config`.

Promotion plan:

1. Keep `strands-decider` registered as a Decisions deployment in both profiles.
2. Keep clients on the normal LiteLLM authentication and policy boundary.
3. Review SIMPLE, MEDIUM, COMPLEX, and REASONING model assignments.
4. Review `CLAUDE_ROUTER_CLASSIFIER_TIMEOUT_MS` (default 3 seconds) and keep the local heuristic fallback.
5. Verify the classifier response header so fallback cannot masquerade as success.
6. Monitor classifier latency, errors, tier distribution, and fallback rate.

### D2P-016 - Decider DNS, TLS, and network policy

Tags: `register-added:v1.0.0`, `state:shared`,
`stable-support:not-version-gated`, `activation:infrastructure`.

Promotion plan:

1. Allocate an internal DNS name covered by an operator-managed certificate.
2. Restrict the Decider port at the firewall to LiteLLM hosts.
3. Enforce TLS 1.2+ and certificate verification; never add an insecure mode.
4. Expose only `POST /v1/systemone` and `GET /health`, with the bearer key
   enforced by the proxy, because the Decider server has no authentication.
5. Define credential and certificate rotation plus rollback procedures.

### D2P-017 - Automatic demo-data seeding

<span class="profile profile-dev">dev</span>

Tags: `register-added:v1.0.0`, `state:never-promote`,
`stable-support:not-applicable`, `activation:profile`.

Dev automatically seeds synthetic teams, users, keys, and spend rows.

Permanent plan:

- Never run automatic demo seeding during normal production startup.
- Retain the explicit production `demo` profile only for disposable
  demonstrations.
- Keep a regression check that normal prod startup creates no demo records.

### D2P-018 - Dev database, hostname, and route

<span class="profile profile-dev">dev</span>

Tags: `register-added:v1.0.0`, `state:never-promote`,
`stable-support:not-applicable`, `activation:isolation`.

Permanent plan:

- Keep `litellm_dev`, `LITELLM_DEV_HOST`, its Traefik router, credentials, users,
  keys, spend logs, and test data separate from production.
- Promote reviewed repository configuration and explicit data migrations, not
  the dev database.

### D2P-019 - Feature monitoring and dashboards

<span class="profile profile-dev">dev</span>

Tags: `register-added:v1.0.0`, `state:dev-only`,
`stable-support:not-version-gated`, `activation:observability`.

Feature monitoring includes LiteLLM classifier metrics and logs, pgvector
dashboards, alerts, and the development PostgreSQL Grafana datasource. The
separate GPU host must be monitored by its infrastructure owner.

Promotion plan:

1. Parameterize dashboards and alerts by environment or service.
2. Add prod scrape targets without removing dev coverage.
3. Monitor cache hits and false-hit indicators, vector growth, embedding latency,
   indexing failures, routing decisions, fallback rates, and feature SLOs.
4. Configure production contact points and notification policies.
5. Test alerts during the canary.

### D2P-020 - Feature verification scripts

<span class="profile profile-dev">dev</span>

Tags: `register-added:v1.0.0`, `state:dev-only`,
`stable-support:not-version-gated`, `activation:tooling`.

The semantic-cache and pgvector verification scripts hardcode dev service,
hostname, store, and collection names.

Promotion plan:

1. Parameterize the scripts by environment or explicit service/host/store
   arguments.
2. Preserve safe defaults that target dev.
3. Use a dedicated production smoke-test tenant and store.
4. Ensure production checks clean up only the records they created.
5. Run dev checks before promotion and prod checks immediately afterward.

### D2P-021 - Upgrade compatibility assertions

Tags: `register-added:v1.0.0`, `state:dev-only`,
`stable-support:not-version-gated`, `activation:tooling`.

The current compatibility script explicitly requires vector storage, semantic
cache, semantic aliases, BGE-M3, and `test-model` to be absent from prod.

Promotion plan:

1. Replace feature-specific absence assertions with expectations derived from a
   capability manifest or this register's release delta.
2. Keep permanent prod prohibitions, such as `test-model`, explicit.
3. Validate `prod-disabled`, `prod-canary`, and `prod-enabled` states separately.
4. Require candidate-image validation for every promoted configuration.

### D2P-022 - Multi-service rollback coverage

Tags: `register-added:v1.0.0`, `state:dev-only`,
`stable-support:not-version-gated`, `activation:tooling`.

Current upgrade state focuses on the two LiteLLM proxy images and their
configuration. Promoted capabilities introduce more images, migrations, and
persistent data.

Promotion plan:

1. Capture every promoted companion image digest and config checksum.
2. Record schema/migration versions, activation state, and backup or snapshot
   identifiers.
3. Define rollback order: disable feature, stop ingestion/workers, restore
   compatible configuration and images, then restore data only if required.
4. Test image-only and data-restoring rollback paths.

### D2P-023 - PII masking policy

<span class="profile profile-dev">dev</span>

Tags: `register-added:v1.1.0`, `state:dev-only`,
`stable-support:not-version-gated`, `activation:config`.

The `pii-policy` capability attaches the `eu-data-protection` policy
(`litellm/modules/policies/eu-data-protection.yaml`) in dev only: Presidio
masks personal data before and after every model call, with `pii-assist`
before it and `pii-restore` after it, and the local `pii-assist` model is
exempt. Prod defines the same guardrails but attaches no policy, so
production prompts reach the region-locked providers unmasked unless a caller
names the guardrails in its request.

Promotion plan:

1. Confirm that production needs masking before the provider call, for
   example from a data protection impact assessment.
2. Check Presidio capacity and latency for production traffic, including the
   German and French pipelines.
3. List `pii-policy` in `config.prod.yaml`'s `x-capabilities` and recreate
   `litellm-prod`.
4. Run `./scripts/maintenance.py upgrade verify --only presidio`, with its
   expected prod result changed to the three guardrails.

### D2P-024 - A2A agents behind the agent gateway

<span class="profile profile-dev">dev</span> <span class="profile profile-agents">agents</span>

Tags: `register-added:v1.2.0`, `state:dev-only`,
`stable-support:unverified`, `activation:service`.

The optional `agents` profile runs the example `weather-agent`, registered on
`litellm-dev` through `/v1/agents` and reached only through the gateway. The
agent calls models with its own key and copies the caller's trace ID and
email header, so both spend log rows carry the same person and trace on the
`/a2a` route. Verified on `v1.114.0-dev.2`:

- The agent grant (`object_permission.agents`) applies on both the `/a2a`
  and the model route. An empty list allows every agent.
- `presidio-pii` runs on every user request. The `agent-pii-exempt` policy
  skips it for calls into the agent (matched by model name) and for the
  agent's own model calls (matched by tag together with the agent's exact key
  alias; callers can set tags, so a tag alone never matches).
- The model route (`a2a/<agent>` on `/v1/chat/completions`) sends the agent
  no trace ID, no agent ID, and no `extra_headers`, and no `static_headers`
  either; `litellm_params.api_key` reaches the agent on both routes.
- The `/a2a` caller's own spend log row (`asend_message`) was sometimes
  missing, with no logged error; the agent's rows were unaffected.
- Open WebUI reaches agents on `/a2a` through the Pipe function
  `agents/openwebui/a2a_agents_pipe.py`; the caller row and the agent's rows
  share the Open WebUI user, the email, and the trace.

Promotion plan:

1. Confirm that the production LiteLLM image has the agent gateway, the agent
   grant, and the `/a2a` header forwarding listed above, and record the
   stable version that has them.
2. Install the [A2A agents pipe](dev/add-an-agent.md#install-the-a2a-agents-pipe)
   on production Open WebUI against `litellm-prod`, and verify that both
   spend log rows show the person.
3. Review which agents may receive unmasked text in production (see
   [Decide on personal data](dev/add-an-agent.md#decide-on-personal-data)).
4. Route agent egress through a destination-filtering proxy.
5. Give every key that must not call agents an explicit agent list, then
   move the agent service to a production profile and register it on
   `litellm-prod`.

### D2P-025 - Shared web browser

<span class="profile profile-dev">dev</span> <span class="profile profile-browser">browser</span>

Tags: `register-added:v1.3.0`, `state:dev-only`,
`stable-support:unverified`, `activation:service`.

The optional `browser` profile runs `browser-mcp`, which reads public web pages
with Obscura and offers `read_page` and `extract_links` through `litellm-dev`'s
MCP gateway. See [Shared web browser](dev/browser.md).

Promotion plan:

1. Compare its results with Xberg's on the pages people really use, and promote
   it only if they need it.
2. Review a newer Obscura release and its advisories; the project is young and
   publishes no image signatures.
3. Test on the Linux production host, and size the container for the expected
   number of simultaneous pages.
4. Join `litellm-prod` to `browser-sandbox`, extend the network contract, and
   set its `LITELLM_BROWSER` to `auto`.
5. Verify grants, refusals of private addresses, and the prompt-injection
   screen on the production LiteLLM image.

## Recurring release workflow

For every new stable LiteLLM release:

1. Create a release delta using
   `docs/prompts/create-dev-to-prod-delta.md`.
2. Record the current prod, current dev, and candidate stable tags and digests.
3. Review release notes, but prove support with candidate-image validation.
4. Classify each `D2P-*` item as unchanged, newly stable-supported, promoted,
   deferred, retired, or blocked.
5. Run dev on the exact candidate stable digest.
6. Prepare isolated production dependencies, secrets, storage, observability,
   backups, and rollback.
7. Deploy the stable image with old production behavior.
8. Canary one capability at a time.
9. Verify correctness, authorization, isolation, latency, cost, resources,
   restart behavior, backup, restore, and rollback.
10. Update this register only after the release delta is reviewed and accepted.

## Release delta history

Add one row per generated and reviewed release delta.

| Delta | From prod | Candidate stable | Result |
| --- | --- | --- | --- |
| None yet | `v1.106.3` | Not selected | Initial register |
