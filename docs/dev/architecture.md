# Dev architecture

<span class="profile profile-dev">dev</span>

[← Back to the Dev environment](README.md)

How the development gateway (`dev` profile) and the profiles that serve only
it fit into the stack. The production architecture is in
[Stack architecture](../../ARCHITECTURE.md).

## Profiles and services

| Profile | Proxy | Database | Intended use |
| --- | --- | --- | --- |
| `dev` | `litellm-dev` | `litellm_dev` | Debug-oriented proxy configuration |
| <span class="profile profile-bge-m3">bge-m3</span> `bge-m3` | `bge-m3`, `bge-m3-download`, `bge-m3-preflight` | Model weights (`bge-m3-models`) | Optional BGE-M3 on Text Embeddings Inference on this host's NVIDIA GPU, reached only by `litellm-dev` (and scraped by Prometheus) on the internal `bge-m3-local` network; see [On-host BGE-M3](bge-m3-on-host.md) |
| <span class="profile profile-agents">agents</span> `agents` | `weather-agent` | None | Optional example A2A agent on the `internal` network, reached only through `litellm-dev`'s agent gateway, with its own key for its model calls; see [Agents](agents.md) |
| <span class="profile profile-browser">browser</span> `browser` | `browser-mcp` | None | Optional web page reader (Obscura), reached only through `litellm-dev`'s MCP gateway on the internal `browser-sandbox` network, with `xberg-egress-proxy` as its only way out; see [Shared web browser](browser.md) |

`litellm-dev` extends the shared `litellm-gateway` service like `litellm-prod`
(see [Gateway Configuration](../../ARCHITECTURE.md#gateway-configuration)),
and sets dev's feature settings. It adds only `bge-m3-local` and
`browser-sandbox` to the shared networks. `postgres-init` creates its `litellm_dev` database, and Grafana
reads it through the `LiteLLM PG (dev)` data source (`litellm-pg-dev`).

The launcher refuses a `BGE_M3_API_BASE` other than `http://bge-m3:8080/v1`
(the on-host `bge-m3` profile). With `BGE_M3_API_BASE` empty the development
gateway skips the `embeddings` capability and every capability that requires
it (`skip_without` in the capability module).

The development BGE-M3 embedding model runs on this host in the optional
`bge-m3` profile, served by Text Embeddings Inference on the host's GPU with
its weights in the `bge-m3-models` volume. TEI's API key guards every model
route, and only `litellm-dev` calls it, on the internal `bge-m3-local` network.
With the profile running, Prometheus also scrapes Text Embeddings Inference's
`/metrics` (job `bge-m3`) on that network.

## Volumes

| Volume | Owner | Contents |
| --- | --- | --- |
| `pgvector-data` | PostgreSQL + pgvector | Development shared knowledge chunks and embeddings |
| `pgvector-secrets` | `litellm-pgvector` | Copies of the connector's three credentials, readable only by its user; see [Secret files](environment-variables.md#secret-files) |
| Qdrant tmpfs | Qdrant | Ephemeral development semantic-cache entries, capped at 1 GiB |

## Capability modules

Each development feature bundle is a capability module in
`litellm/modules/capabilities/` (`embeddings`, `semantic-cache`,
`vector-store`, `mcp-tool-filter`, `xberg-index`, `pii-policy`), one per
dev-to-prod register entry. A module names its register entry, the
capabilities it requires, and the environment it needs, and holds its LiteLLM
settings. `config.dev.yaml` lists them in `x-capabilities`; `config.prod.yaml`
lists none. The launcher merges them after the profile config and refuses to
start when a listed capability's environment is missing.
`LITELLM_DEV_CAPABILITIES` narrows the dev list for a run but cannot extend it.
The capability services carry a capability profile beside `dev`
(`semantic-cache`, `vector-store`).
