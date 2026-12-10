# Dev environment

<span class="profile profile-dev">dev</span>

[← Back to the README](../../README.md#documentation). Run all commands from the repository root.

The rest of this documentation describes the production deployment. This
section covers the development gateway (`dev` profile) and the features that
run only there. Read it when you run a development host, or when you work on a
capability before it is promoted to production through the
[dev-to-prod promotion register](../dev-to-prod-promotion-register.md).

Do not expose the `dev` profile or its logs to untrusted users: it logs
detailed debug output, and its features are not reviewed for production data.

## What the dev profile adds

| Feature | Guide |
| --- | --- |
| A second gateway, `litellm-dev`, with its own database (`litellm_dev`), hostname (`LITELLM_DEV_HOST`), and debug-oriented configuration | This page |
| Capability modules: embeddings, semantic cache, vector store, MCP tool filter, Xberg indexing, and the PII masking policy | [Capability modules](#capability-modules) |
| The `eu-data-protection` policy, which masks PII in every request | [Dev PII masking policy](pii-policy.md) |
| The pgvector knowledge store, semantic MCP tool filtering, the semantic response cache, and Xberg auto-indexing | [Dev retrieval and caching](retrieval-and-caching.md) |
| BGE-M3 embeddings on the host's GPU, in the optional `bge-m3` profile | [On-host BGE-M3](bge-m3-on-host.md) |
| The mock `test-model`, so development needs no GPU model server | [Promotion register](../dev-to-prod-promotion-register.md) |
| Variables used only by these services | [Dev environment variables](environment-variables.md) |
| Diagrams of the development profile and its flows | [Dev diagrams](diagrams.md) |

## Architecture

| Profile | Proxy | Database | Intended use |
| --- | --- | --- | --- |
| `dev` | `litellm-dev` | `litellm_dev` | Debug-oriented proxy configuration |
| <span class="profile profile-bge-m3">bge-m3</span> `bge-m3` | `bge-m3`, `bge-m3-download`, `bge-m3-preflight` | Model weights (`bge-m3-models`) | Optional BGE-M3 on Text Embeddings Inference on this host's NVIDIA GPU, reached only by `litellm-dev` (and scraped by Prometheus) on the internal `bge-m3-local` network; see [On-host BGE-M3](bge-m3-on-host.md) |

`litellm-dev` extends the shared `litellm-gateway` service like `litellm-prod`
(see [Gateway Configuration](../../ARCHITECTURE.md#gateway-configuration)),
and sets dev's feature settings. It adds only `bge-m3-local` to the shared
networks. `postgres-init` creates its `litellm_dev` database, and Grafana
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

| Volume | Owner | Contents |
| --- | --- | --- |
| `pgvector-data` | PostgreSQL + pgvector | Development shared knowledge chunks and embeddings |
| Qdrant tmpfs | Qdrant | Ephemeral development semantic-cache entries, capped at 1 GiB |

### Capability modules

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

## Start the dev profile

Follow [Getting started](../getting-started.md) first; the dev profile uses
the same `.env`, certificates, and shared services. Then:

1. Add `$LITELLM_DEV_HOST` to the TLS certificate, the `mkcert` command, and
   host resolution, beside the other names in
   [Deliver TLS certificates](../getting-started.md#2-deliver-tls-certificates)
   and [Resolve the hostnames](../getting-started.md#3-resolve-the-hostnames).
   For an on-prem deployment, create its DNS record:

   | Variable | Default name | Needed for | Used by |
   | --- | --- | --- | --- |
   | `LITELLM_DEV_HOST` | `llm-dev.${STACK_DOMAIN}` | `dev` profile | API clients and the development admin UI |

2. Start the development gateway, alone or beside production:

   ```sh
   # Development LiteLLM config, including detailed debug logging
   ./scripts/maintenance.py up --profile dev -d

   # Both gateways
   ./scripts/maintenance.py up --profile prod --profile dev -d --wait
   ```

3. Check it:

   ```sh
   ./scripts/maintenance.py status
   docker compose --profile dev logs --tail=100
   eval "$(python3 scripts/maintenance.py env)"
   curl --fail --show-error --silent "https://$LITELLM_DEV_HOST/health/liveliness"
   ```

After adding cloud models or connecting the remote GPU host, recreate both
gateways:

```sh
./scripts/maintenance.py up --profile prod --profile dev -d --wait --force-recreate litellm-prod litellm-dev
```

With the `bge-m3` profile running, check that BGE-M3 returns a 1,024-dimension
embedding:

```sh
LITELLM_MASTER_KEY="$(grep '^LITELLM_MASTER_KEY=' .env | cut -d= -f2-)"
curl --fail --silent "https://$LITELLM_DEV_HOST/v1/embeddings" \
  -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model":"bge-m3","input":"embedding probe"}' |
  python3 -c 'import json, sys; print(len(json.load(sys.stdin)["data"][0]["embedding"]))'
```

Verify the development database schema as for production, in
[Databases](../databases-and-pgvector.md#verify-the-litellm-database-schema):

```sh
docker compose exec -T postgres sh -c \
  'psql -U "$POSTGRES_USER" -d litellm_dev' \
  < scripts/verify-schema.sql
```

### Dev profile combinations

Tested as described in
[Profile combinations](../getting-started.md#profile-combinations):

| Profiles | Result |
| --- | --- |
| `dev` | Works |
| `prod` + `dev` | Works |
| `dev` + `lens` | Works |
| `prod` + `semantic-cache` | Works |
| `semantic-cache` alone | Works: starts the Qdrant cache and the shared core, with no gateway |
| `vector-store` without `dev` | Not supported: Compose refuses, because `litellm-pgvector` embeds through `litellm-dev`. Running the vector store beside `prod` alone is part of its production promotion (`D2P-009`) |
| <span class="profile profile-bge-m3">bge-m3</span> `bge-m3`, with `dev` | Needs Linux with an NVIDIA GPU and the NVIDIA Container Toolkit; not tested, and its image has no arm64 build for macOS. Its preflight refuses to start unless `BGE_M3_API_BASE=http://bge-m3:8080/v1`; see [On-host BGE-M3](bge-m3-on-host.md) |

## Dev host budget

Run the development gateway on its own host, not on the production host.

| Host | Runs | CPU | RAM | Disk | GPU |
| --- | --- | --- | --- | --- | --- |
| **Dev** | Shared services, `prod` and `dev`, all optional profiles | 12 cores / 24 threads (8 / 16 minimum) | 64 GB (48 GB minimum) | 2 × 1 TB NVMe, RAID 1 | 1 × 16 GB (RTX PRO 2000 Blackwell) for the optional `bge-m3` profile, about 4 GiB used |

Cloud equivalent: `m7i.4xlarge` (16 vCPU, 64 GB).

The dev host is the only environment besides prod, so it runs the `prod`
profile with one worker as a pre-production check, alongside `dev`. It uses
the default resource limits, whose memory caps together come to about 52 GB,
under the 64 GB host.

| Block | RAM | vCPU |
| --- | --- | --- |
| Edge, data, and Presidio (2 workers each) | 9.5 GB | 5 |
| Metrics and logs | 3 GB | 1.5 |
| LiteLLM prod and dev, 1 worker each | 8 GB | 2 |
| Qdrant (2 GB limit plus 1 GB `tmpfs`) and litellm-pgvector | 3.5 GB | 1.5 |
| Grafana and Loki, `security` | 5.5 GB | 3.5 |
| <span class="profile profile-lens">lens</span> `lens` with the default limits | 4 GB | 2 |
| **Total** | **~34 GB** | **~16** |

BGE-M3 runs on the dev host's GPU in the optional `bge-m3` profile (see
[GPU sizing](bge-m3-on-host.md#gpu-sizing)); without it, the dev features that
embed are skipped. The optional local `pii-assist` model runs outside the
stack, in your own vLLM server on the Docker host or a private network. vLLM
needs a GPU, sized for the chosen model's weights plus its KV cache; on the
stack host it shares the card with BGE-M3, which takes about 4 GiB at worst,
so set vLLM's `--gpu-memory-utilization` to leave that free.

The remote GPU host's Strands Decider serves both gateways, so a dev load test
can slow prod routing; see
[Remote GPU host](../hardware-sizing.md#remote-gpu-host).

## Back up the dev databases

The [backup command](../backup-and-restore.md) always includes `litellm_dev`,
which lives in the shared PostgreSQL. On a dev host it also backs up the
pgvector store:

| Database | Backed up when | Recorded as not deployed when |
| --- | --- | --- |
| `vector_store` | `vector-postgres` exists. If the container exists but is stopped, the backup is partial, as for any other unavailable database | `vector-postgres` was never created, such as on a production-only deployment |

Start `vector-postgres` with `postgres` before a restore that includes
`vector_store`. The restore refuses to run while `litellm-dev`,
`litellm-pgvector`, or the pgvector exporter is running.
