# Dev diagrams

<span class="profile profile-dev">dev</span>

[← Back to the Dev environment](README.md)

Diagrams of the development gateway (`dev` profile) and the services and flows
that run only with it. They follow the conventions of the production
[Diagrams](../../diagrams/README.md#conventions) page, and their sources are in
the same `diagrams/` directory.

In the production diagrams, two details apply to development only:

- In the [Xberg MCP sandbox](../../diagrams/README.md#xberg-mcp-sandbox), extraction results can feed opt-in pgvector auto-indexing in dev.
- In the [Data layer and backups](../../diagrams/README.md#data-layer-and-backups), pgvector runs in a separate PostgreSQL 16 instance, with the dev profile only.

## Architecture

### Development profile

Everything the `dev` profile adds, including the local model services.

litellm-dev owns client policy; the remote GPU host serves Strands Decider tier decisions over TLS, and the optional bge-m3 profile serves embeddings on this host.

**Request path**

- Clients and the beta Chat UI use the development hostname
- litellm-dev authenticates, applies the eu-data-protection policy (Presidio before and after every model call), and runs the Auto Router
- The Strands Decider returns a tier; the completion goes to that tier's model from .env, inside DATA_SOVEREIGNTY_REGION

**Dev-only services**

- On-host BGE-M3 embeds for the semantic cache, tool filter, and pgvector
- Qdrant holds the opt-in semantic cache on tmpfs
- litellm-pgvector serves the sme-knowledge store

**Boundaries**

- Embeddings stay on this host; the Decider link uses TLS from the GPU host's mkcert CA
- Xberg egress is filtered by the sandbox resolver and the Squid proxy
- Do not expose the dev profile or its debug logs to untrusted users

```mermaid
--8<-- "diagrams/22-dev-profile.mmd"
```

Source: [`22-dev-profile.mmd`](../../diagrams/22-dev-profile.mmd)

### Development model plane

The dev-only Qdrant cache, on-host BGE-M3 embeddings, and pgvector knowledge store.

Dev-only services that give LiteLLM a semantic cache and a pgvector knowledge store, with BGE-M3 embeddings from the optional on-host bge-m3 profile.

**Semantic cache**

- Opt-in per request with cache.use-cache
- Hit when cosine similarity is at least 0.92, scoped per end user
- Qdrant runs on tmpfs, so recreating it deletes every entry

**Knowledge store**

- sme-knowledge lives in vector-postgres (1,024-dim HNSW)
- Search goes through BerriAI's litellm-pgvector connector
- Opt-in Xberg auto-indexing anonymizes chunks with Presidio first

**Scope**

- Qdrant and the connector run only in the dev profile; only litellm-dev calls BGE-M3, on the internal bge-m3-local network
- Production lists no vector store and no semantic cache
- Promote capabilities through the dev-to-prod register

```mermaid
--8<-- "diagrams/07-dev-model-plane.mmd"
```

Source: [`07-dev-model-plane.mmd`](../../diagrams/07-dev-model-plane.mmd)

### On-host BGE-M3 profile

<span class="profile profile-bge-m3">bge-m3</span>

The optional `bge-m3` profile: BGE-M3 on Text Embeddings Inference on the stack host's GPU, its preflight and one-shot download, and the internal `bge-m3-local` network.

Development embeddings on the stack host's own NVIDIA GPU, for litellm-dev's semantic cache, vector store, MCP tool filter, and Xberg auto-indexing.

**Embedding path**

- litellm-dev sends inputs to http://bge-m3:8080/v1/embeddings with BGE_M3_API_KEY as a bearer token
- Inputs over 8,192 tokens are rejected, never truncated
- Without the profile, the embedding capabilities are skipped; production never calls BGE-M3

**Isolation**

- bge-m3 sits on the internal bge-m3-local network with litellm-dev and Prometheus only
- It runs offline, without root, with a read-only model volume
- No host port and no Traefik route

**Start-up**

- bge-m3-preflight rejects bad settings with no network
- bge-m3-download alone reaches Hugging Face, for the pinned revision, using the pinned prod LiteLLM image
- bge-m3 serves the directory named after that revision

```mermaid
--8<-- "diagrams/27-bge-m3-profile.mmd"
```

Source: [`27-bge-m3-profile.mmd`](../../diagrams/27-bge-m3-profile.mmd)

### Agents profile

<span class="profile profile-agents">agents</span>

The optional `agents` profile: the example `weather-agent` behind `litellm-dev`'s agent gateway, and how one person and one trace follow a request through it.

A caller reaches the agent only through the gateway; the agent's own model calls go back through the gateway under the same person and trace.

**Calls into the agent**

- Open WebUI's A2A agents pipe, or an API client, uses its own key on POST /a2a/weather-agent; LiteLLM checks the agent grant and logs the user and end user
- Every user request is masked by the PII policy; calls into the agent are exempt by the agent's model names
- LiteLLM sends the agent's api_key as a bearer secret, the trace ID, and the email header listed in extra_headers
- The model route (a2a/weather-agent) sends neither the trace ID nor the email, so it breaks the trace

**The agent's model calls**

- weather-agent calls /v1/chat/completions with its own key and copies only the trace ID and email header
- Those calls skip masking only because they carry the agent-pii-exempt tag and come from the key aliased weather-agent; a tag alone never matches
- user_header_mappings record the same end user, and the spend log keeps the same session_id

**Isolation**

- weather-agent is on the internal network with no Traefik route and no host port
- It fetches weather only from Open-Meteo's fixed URLs

```mermaid
--8<-- "diagrams/30-agents-profile.mmd"
```

Source: [`30-agents-profile.mmd`](../../diagrams/30-agents-profile.mmd)

### Browser profile

<span class="profile profile-browser">browser</span>

The optional `browser` profile: the Obscura web page reader behind `litellm-dev`'s MCP gateway, and its only way out.

- A caller needs the `browser` grant on its key or team; LiteLLM checks it on every call
- Each call gets its own browser process, so no cookies or pages pass between people
- browser-mcp is on the internal browser-sandbox network only, with no Traefik route, host port, or secret
- Every page request goes through Xberg's egress proxy, which allows only HTTPS to public addresses and applies the same destination policy

```mermaid
--8<-- "diagrams/31-browser-profile.mmd"
```

Source: [`31-browser-profile.mmd`](../../diagrams/31-browser-profile.mmd)

## Flows

### Semantic cache

The development cache opt-in, similarity threshold, hit, and miss paths.

How litellm-dev decides between replaying a cached answer from Qdrant and calling the model.

```mermaid
--8<-- "diagrams/12-semantic-cache-flow.mmd"
```

Source: [`12-semantic-cache-flow.mmd`](../../diagrams/12-semantic-cache-flow.mmd)

### Xberg auto-indexing

Extraction, the background indexing task, and its fail-closed Presidio step.

The caller always gets the extraction; indexing into pgvector runs as a bounded background task in dev.

```mermaid
--8<-- "diagrams/13-xberg-auto-index-flow.mmd"
```

Source: [`13-xberg-auto-index-flow.mmd`](../../diagrams/13-xberg-auto-index-flow.mmd)
