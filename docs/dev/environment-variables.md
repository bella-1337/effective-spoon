# Dev environment variables

<span class="profile profile-dev">dev</span>

[← Back to the Dev environment](README.md). The conventions (Required, Secret,
Recreate) are those of the
[environment variable reference](../environment-variables.md#conventions),
which lists every variable the production deployment uses.

These variables are used only by the development gateway (`litellm-dev`) and
the services that run beside it. A production-only host can leave the
credentials below empty, but keep the lines.

## Hostname

| Variable | Requirement / default | Format | Description and guidance |
| --- | --- | --- | --- |
| `LITELLM_DEV_HOST` | Required; example: `llm-dev.${STACK_DOMAIN}` | DNS hostname or `${STACK_DOMAIN}` reference | Public Traefik hostname and advertised base URL for the development-profile LiteLLM proxy. It must be covered by the TLS certificate. |

## Credentials

| Variable | Classification / format | Description and rotation guidance |
| --- | --- | --- |
| `PG_VECTOR_PASSWORD` | Secret; URL-safe random string | Password for the isolated pgvector owner. Used by migrations, LiteLLM development, and the pgvector connector. Coordinate database-side and consumer changes. |
| `PG_VECTOR_EXPORTER_PASSWORD` | Secret; URL-safe random string | Password for the read-only `vector_exporter` monitoring role. Rotate through `pgvector-access-init` and recreate `pgvector-exporter`. |
| `PG_VECTOR_API_KEY` | Secret; at least 32 random bytes | Shared authentication key between LiteLLM development and the internal pgvector service. Rotate both services together. |
| `QDRANT_API_KEY` | Secret; at least 32 random bytes | API key protecting the development Qdrant service. Rotate Qdrant and LiteLLM development together. |

### Secret files

The development services read their credentials from files in `/run/secrets`, as
described in [Secret files](../environment-variables.md#secret-files):

| Service | How it reads the files |
| --- | --- |
| `litellm-dev` | The launcher (`prepare_runtime_config.py`), like `litellm-prod` |
| `vector-postgres`, `pgvector-exporter` | Their images' own `POSTGRES_PASSWORD_FILE` and `DATA_SOURCE_PASS_FILE` settings |
| `qdrant`, `pgvector-migrate`, `pgvector-access-init`, `litellm-demo-data-dev` | A start command that reads the file |
| `litellm-pgvector` | The `pgvector-secrets` volume, filled by `pgvector-secrets-init` |

After changing one of these credentials, recreate its services:

```sh
./scripts/maintenance.py up --profile dev -d --force-recreate \
  litellm-dev qdrant vector-postgres pgvector-secrets-init litellm-pgvector \
  pgvector-access-init pgvector-exporter
```

The optional `bge-m3` and `agents` profiles still use environment variables, so
`BGE_M3_API_KEY` and the weather agent's two credentials remain visible in
`docker inspect`.

## Gateway capabilities

| Variable | Default / format | Description and guidance |
| --- | --- | --- |
| `LITELLM_DEV_CAPABILITIES` | empty; comma-separated capability names, or `none` | Narrows the development gateway's capabilities (`x-capabilities` in `litellm/config.dev.yaml`) for a run, for example `embeddings,semantic-cache`. Empty keeps them all. A name the config does not list is refused, so it cannot enable a capability. |

## Development model and data services

These variables affect only the `dev` profile. Embedding model and dimension
changes must be validated together with the on-host BGE-M3 deployment;
incompatible values can cause startup failures or corrupt semantic-cache
expectations.

### On-host BGE-M3 embeddings

<span class="profile profile-bge-m3">bge-m3</span>

BGE-M3 runs on this host in the optional `bge-m3` profile. Its revision is
pinned in `compose.optional.yml` and its sizing is in
[the profile's settings](#optional-on-host-bge-m3-profile); see
[On-host BGE-M3](bge-m3-on-host.md).

| Variable | Default / format | Description and guidance |
| --- | --- | --- |
| `BGE_M3_API_BASE` | Optional: empty (BGE-M3 off); exactly `http://bge-m3:8080/v1` | On-host BGE-M3 endpoint, used by LiteLLM development and Xberg auto-indexing, reachable only on the internal `bge-m3-local` network. LiteLLM appends `/embeddings`. Prod never calls it. The gateway refuses to start with any other non-empty value. Empty: the development gateway skips the `embeddings` capability and the ones built on it (semantic cache, vector store, MCP tool filter, Xberg indexing) unless `LITELLM_DEV_CAPABILITIES` names them. |
| `BGE_M3_API_KEY` | With `BGE_M3_API_BASE`; secret; 32 to 512 URL-safe random characters | Bearer key Text Embeddings Inference requires on every model route. Rotate it by recreating `bge-m3` and then `litellm-dev`. |

### Qdrant semantic cache

| Variable | Default / format | Description and guidance |
| --- | --- | --- |
| `QDRANT_STORAGE_SIZE` | `1g`; Docker tmpfs size | Volatile Qdrant storage limit. The bundled development cache is intentionally non-persistent; all contents disappear on recreation. |
| `QDRANT_CPU_LIMIT` | `1`; positive decimal CPUs | CPU limit for Qdrant. |
| `QDRANT_MEMORY_LIMIT` | `2g`; Docker size | Memory limit for Qdrant. Keep enough headroom for indexes and query peaks. |

### Xberg auto-indexing and pgvector connector

| Variable | Default / format | Description and guidance |
| --- | --- | --- |
| `XBERG_AUTO_INDEX_ENABLED` | `false`; boolean | Explicit opt-in for automatic development extraction indexing. Enabling it sends eligible content through Xberg, Presidio, the embedding service, and pgvector; complete a data-handling review first. |
| `XBERG_INDEX_EMBEDDING_MODEL` | `hosted_vllm/bge-m3`; LiteLLM model alias | Embedding model used by automatic indexing. Keep compatible with the configured vector dimensions. |
| `PGVECTOR_EMBEDDING_MODEL` | `openai/bge-m3`; connector model identifier | Model the pgvector connector requests from LiteLLM development. Keep aligned with LiteLLM model configuration. |
| `PGVECTOR_EMBEDDING_DIMENSIONS` | `1024`; positive integer | Stored vector width. It must match model output and the database schema. Changing it requires a planned schema migration and re-index. |

## Optional on-host BGE-M3 profile

<span class="profile profile-bge-m3">bge-m3</span>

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
| `BGE_M3_MAX_BATCH_TOKENS` | `16384`; whole number | Tokens Text Embeddings Inference batches at once. GPU memory grows roughly in proportion; see [GPU sizing](bge-m3-on-host.md#gpu-sizing). |
| `BGE_M3_MAX_CLIENT_BATCH_SIZE` | `64`; whole number | Most inputs one embedding request may carry. |
| `BGE_M3_CPU_LIMIT` | `2`; positive decimal CPUs | CPU cap of `bge-m3`. |
| `BGE_M3_MEMORY_LIMIT` | `8g`; Docker size | Host memory cap of `bge-m3`. |

See [On-host BGE-M3](bge-m3-on-host.md) for the operating guide.

## Optional agents profile

<span class="profile profile-agents">agents</span>

Used only by the optional `agents` profile, which runs the example
`weather-agent` behind `litellm-dev`'s agent gateway. Set them in
`.env.optional`. The agent refuses to start while any of them is empty.

| Variable | Default / format | Description and guidance |
| --- | --- | --- |
| `WEATHER_AGENT_LITELLM_KEY` | Required. Secret. A `litellm-dev` virtual key | The agent's own key for its model calls. Limit it to `WEATHER_AGENT_MODEL` and give it a budget; never use the master key. Recreate `weather-agent` after a change. |
| `WEATHER_AGENT_MODEL` | Required. A model name on `litellm-dev` | The model the agent asks to call its weather tool; it must support tool calls. |
| `WEATHER_AGENT_SHARED_SECRET` | Required. Secret. 32-512 characters, for example `openssl rand -hex 32` | Bearer secret the gateway must send on every call. Register the same value as the agent's `litellm_params.api_key`; see [Agents](agents.md#start-the-profile). |

## Optional browser profile

<span class="profile profile-browser">browser</span>

Used only by the optional `browser` profile, the [shared web browser](browser.md).
`LITELLM_BROWSER` goes in `.env`, the limits in `.env.optional`.

| Variable | Default / format | Description and guidance |
| --- | --- | --- |
| `LITELLM_BROWSER` | `auto`; `auto`, `on`, or `off` | Switch for the browser tools on `litellm-dev`. `auto` offers them while `browser-mcp` resolves when the gateway starts; `on` refuses to start the gateway unless it does; `off` never offers them. Recreate `litellm-dev` after changing it. Production never offers them. |
| `BROWSER_CPU_LIMIT` | `1` | CPU limit of `browser-mcp`. |
| `BROWSER_MEMORY_LIMIT` | `1g` | Memory limit of `browser-mcp`. It loads two pages at a time, each able to use roughly 500 MB, so do not lower it. |
| `BROWSER_PIDS_LIMIT` | `256` | Limit on processes and threads in `browser-mcp`. |
