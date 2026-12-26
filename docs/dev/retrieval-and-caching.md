# Dev retrieval and caching

<span class="profile profile-dev">dev</span>

[← Back to the Dev environment](README.md). Run all commands from the repository root.

Commands that use hostname variables such as `$LITELLM_DEV_HOST` expect them
to be loaded first with `eval "$(python3 scripts/maintenance.py env)"`;
see [Public hostnames and `STACK_DOMAIN`](../getting-started.md#public-hostnames-and-stack_domain).

The development gateway adds retrieval and caching features that production
does not run: embeddings from BGE-M3, semantic MCP tool filtering, an opt-in
semantic response cache, and a pgvector knowledge store that Xberg extractions
can be indexed into. Each is a capability module with an entry in the
[dev-to-prod promotion register](../dev-to-prod-promotion-register.md).
Production search and extraction are in
[Search and document extraction](../search-extraction-and-caching.md).

## On-host BGE-M3 embeddings

<span class="profile profile-bge-m3">bge-m3</span>

The development profile's embeddings (MCP tool filtering, the semantic cache,
the `sme-knowledge` store, and Xberg auto-indexing) come from `BAAI/bge-m3` in
the optional `bge-m3` profile, on the stack host's own NVIDIA GPU. Production
does not use BGE-M3. With `BGE_M3_API_BASE` empty, the development gateway
skips these capabilities. [On-host BGE-M3](bge-m3-on-host.md) covers the
requirements, settings, network and security model, and operation.

## Semantic tool filtering in development

The development gateway uses `BAAI/bge-m3` from the optional on-host `bge-m3`
profile (see [On-host BGE-M3 embeddings](#on-host-bge-m3-embeddings)) to
semantically select up to three relevant MCP tools with a minimum similarity
score of `0.3`.
This affects MCP tools offered automatically through Chat Completions and the
Responses API; it does not change MCP permissions or direct
`/mcp-rest/tools/call` requests. Production keeps semantic filtering disabled
because the embedding model is intentionally development-only.

## Development semantic response cache

<video controls preload="metadata" playsinline width="100%" poster="../../assets/videos/semantic-cache.png" src="../assets/videos/semantic-cache.mp4"></video>

*Film, 30 seconds: Semantic Cache, an opted-in question matched to a saved answer, and a miss sent to the model. [Download the MP4](../assets/videos/semantic-cache.mp4).*

The development profile uses an authenticated, internal Qdrant service for an
opt-in semantic response cache. LiteLLM embeds request messages with the on-host
`bge-m3` model and reuses a previous complete response only when cosine
similarity is at least `0.92`. A cache hit does not call the configured
generation model.

The cache is intentionally:

- development-only and disabled by default for each request;
- limited to asynchronous Chat Completions calls;
- scoped by the authenticated end-user identity in addition to the LiteLLM
  virtual key, team, and organization;
- stored on a bounded 1 GB `tmpfs`, so stopping or recreating Qdrant deletes all
  cached prompts and responses.

Set `QDRANT_API_KEY` to a separate random secret. Opt in only for single-turn,
non-sensitive requests and send a stable authenticated end-user identifier:

```sh
curl --fail --silent "https://$LITELLM_DEV_HOST/v1/chat/completions" \
  -H "Authorization: ******" \
  -H "x-litellm-customer-id: example-user-123" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "<configured model>",
    "messages": [{"role": "user", "content": "What is LiteLLM?"}],
    "cache": {"use-cache": true}
  }'
```

Do not opt in multi-turn conversations, tool-calling or agent loops,
permission-sensitive RAG, personalized responses, or time-sensitive queries.
Semantically similar text can have materially different answers, and a false
match replays the earlier answer without calling the model.

After the on-host `bge-m3` service is healthy, run the end-to-end verification:

```sh
./scripts/maintenance.py check semantic-cache
```

The check authenticates to Qdrant, sends two different but semantically similar
single-turn prompts, and requires the second request to replay the first
response without creating another cached point. Semantic-cache hits also carry
the `x-litellm-semantic-similarity` response header for clients that inspect
response headers.

## pgvector storage

The stack deploys a separate PostgreSQL 16 database with pgvector 0.8.7. Its
named `pgvector-data` volume starts with an empty `sme-knowledge` store. In the development profile, Xberg extraction indexing is disabled by default.
When the operator explicitly sets `XBERG_AUTO_INDEX_ENABLED=true`, successful
Xberg `extract` calls with trusted principal attribution are anonymized through
Presidio, chunked, and indexed in this store using on-host `bge-m3` embeddings.
Docker named volumes grow with stored data; Compose does not preallocate 50 GB.
Monitor the volume and host filesystem and alert before either is exhausted.

The schema uses 1,024-dimensional vectors for the multilingual `bge-m3`
embedding model, an HNSW cosine-distance index, JSON metadata filtering,
cascading deletion by store, and content length constraints. The database is
only reachable on the internal Compose network. A separate PostgreSQL exporter
exposes database metrics to Prometheus.

The development profile builds BerriAI's official `litellm-pgvector` connector
from commit `5bd8f3ab1fa9129e758a2c4b17ba1c6f3047ba24`. Because that commit pins
releases with known exploited and critical vulnerabilities,
`pgvector/requirements-overrides.txt` installs patched LiteLLM, FastAPI,
Starlette, AnyIO, and python-multipart releases over its requirements, and the
build fails if `pip check` finds them inconsistent. Remove an override once
upstream pins a fixed release. The connector is internal
only, authenticates every vector-store request, and uses development LiteLLM to
embed search queries with the on-host `bge-m3` model. `sme-knowledge` is declared
in `litellm/modules/capabilities/vector-store.yaml`, so it appears in the
development LiteLLM Vector Stores UI and survives proxy database resets because the registration is
repository-owned configuration.

Set `PG_VECTOR_API_KEY` to a separate, cryptographically random secret in
`.env`, then build and start the development profile:

```sh
docker compose --profile dev up -d --build
```

The official connector is intentionally development-only. Production neither
lists the store nor depends on the local vLLM model services. Before enabling it in
production, select and validate a production embedding model, data residency,
credentials, capacity, and availability independently.

Validate the store and rejection controls with:

```sh
./scripts/maintenance.py check pgvector
```

The check verifies unauthenticated rejection at LiteLLM and the connector,
confirms the managed store appears in LiteLLM, searches it through the official
connector and local embedding model, and attempts invalid database
writes with an unknown store, the wrong vector dimensions, and empty content.
Every invalid attempt must fail and the final vector row count must remain
unchanged.

Opt-in automatic indexing is implemented by
`litellm/modules/xberg_auto_index.py` through LiteLLM's
`async_post_mcp_tool_call_hook`. It applies only to the `xberg` server's
`extract` tool and stores the trusted pseudonymous principal in chunk metadata.
Each source is limited to 1,000,000 extracted characters and
256 chunks; chunks are approximately 4,000 characters with overlap. Repeating
an extraction atomically replaces that source's existing chunks instead of
creating duplicates. URL query strings, fragments, and credentials are not
stored in source metadata.

Extracted content must pass through Presidio before embedding; a Presidio
failure fails closed for indexing while leaving the original tool response
available. Indexing is best effort and runs as a bounded background task after extraction:
an embedding-service or vector-database failure is logged while the original
Xberg response is still returned to the caller. The task times out after three
minutes and can be lost if the development proxy stops before it finishes; call
`extract` again to retry. The callback is enabled only in development because
the pgvector connector and the on-host `bge-m3` service are development-only.

Before production ingestion, select a reviewed component that provides:

- authenticated ingestion and search APIs;
- document-, tenant-, and team-level authorization;
- chunking, embedding, and prompt-injection controls;
- source identifiers that support complete update and erasure;
- bounded request sizes, rate limits, and generic errors; and
- retention, backup, restore, and data-subject deletion procedures.
