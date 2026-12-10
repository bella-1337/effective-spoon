# Search, document extraction, and caching

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

[← Back to the README](../README.md#documentation). Run all commands from the repository root.

Commands that use hostname variables such as `$LITELLM_PROD_HOST` expect them
to be loaded first with `eval "$(python3 scripts/maintenance.py env)"`;
see [Public hostnames and `STACK_DOMAIN`](getting-started.md#public-hostnames-and-stack_domain).

## Use SearXNG search through LiteLLM

Both LiteLLM profiles expose the internal SearXNG service as the native
`searxng-search` search tool. SearXNG is internal-only in every profile: it is
attached only to the internal Compose network, has no Traefik route, and
publishes no host port. Clients authenticate to LiteLLM to reach it; there is
no public search UI.

One service is the exception: the optional
[Open WebUI](open-webui.md#tools) queries SearXNG directly over the internal
network for its built-in web search, because Open WebUI's search client does
not speak LiteLLM's `/v1/search` format. Those queries bypass LiteLLM, so they
appear in neither its spend logs nor its per-user attribution, and no LiteLLM
key permission limits them. Open WebUI uses the result snippets only and does
not fetch the result pages.

Test production search with:

```sh
curl --fail --show-error --silent \
  "https://$LITELLM_PROD_HOST/v1/search/searxng-search" \
  -H "Authorization: Bearer ${LITELLM_MASTER_KEY}" \
  -H "Content-Type: application/json" \
  -d '{"query":"LiteLLM SearXNG integration","max_results":5}'
```

Use `https://$LITELLM_DEV_HOST` to test the development profile. SearXNG
returns a fixed page of results, so `max_results` may not reduce the number of
results returned by the upstream service.

### Search-engine terms of use

SearXNG itself is AGPL-3.0 and free to run internally unmodified, but it grants
no right to use the search engines it queries. `searxng/settings.yml`
sets `use_default_settings: true`, so the image's default engine set is active
(for example DuckDuckGo, Brave, Wikipedia, and Bing and Google news/media
engines). SearXNG obtains those results by scraping the public web pages, not
through a licensed API. Most commercial engines' terms of service prohibit
automated querying and reuse of results, and this deployment additionally
sends traffic from a single egress IP on behalf of every LiteLLM user and
feeds results to LLMs. Consequences:

- Using the default engines is not covered by any agreement; treat it as a
  legal and compliance risk to be accepted or mitigated, not as licensed.
- Engines can rate-limit, CAPTCHA, or block the egress IP without notice, so
  search results can degrade or disappear silently.
- Search terms leave the organisation and are sent to each queried engine.

Before production use, have the decision recorded by the responsible owner and
choose one of these options:

1. Restrict SearXNG to sources whose terms allow automated use (for example
   Wikipedia/Wikidata and other open-data or internal sources) by replacing
   `use_default_settings: true` with an explicit `use_default_settings.engines.keep_only`
   list.
2. Use engines through their contracted APIs (for example a paid Brave Search
   or Google Programmable Search API key) under the provider's commercial terms.
3. Formally accept the residual risk of scraping the default engines for
   internal use.

Review this decision whenever the SearXNG image or its default engine list
changes.

The beta LiteLLM Chat UI is enabled for both profiles, at
`https://$LITELLM_DEV_HOST/ui/chat` and `https://$LITELLM_PROD_HOST/ui/chat`.
Users must sign in and can only select models allowed by their LiteLLM access
policy. Both proxies also accept the `admin` user with the master key at UI
sign-in (`disable_env_credential_login: false`); treat the master key as the
production administrator password. The native `searxng-search` endpoint is
available through both gateways; it is separate from the Chat UI's MCP tool
picker.

## Use Xberg MCP document extraction

<video controls preload="metadata" playsinline width="100%" poster="../assets/videos/xberg-extract-and-auto-index.png" src="assets/videos/xberg-extract-and-auto-index.mp4"></video>

*Film, 30 seconds: Xberg Extract and Auto-Index, an extract call through the sandbox, then a page cut, masked, embedded, and stored. [Download the MP4](assets/videos/xberg-extract-and-auto-index.mp4).*

Both LiteLLM profiles register the internal Xberg Streamable HTTP MCP server as
`xberg`. The container has no published host port and LiteLLM is the
authentication boundary. Only the `extract`, `detect_mime_type`, `get_version`,
and `list_formats` tools are exposed; cache mutation and warming tools are
intentionally excluded.

List the available tools:

```sh
curl --fail --show-error --silent \
  "https://$LITELLM_PROD_HOST/mcp-rest/tools/list?server_id=xberg" \
  -H "x-litellm-api-key: ******"
```

Extract the official Xberg Docker guide through LiteLLM:

```sh
curl --fail --show-error --silent \
  "https://$LITELLM_PROD_HOST/mcp-rest/tools/call" \
  -H "x-litellm-api-key: ******" \
  -H "Content-Type: application/json" \
  -d '{
    "server_id": "xberg",
    "name": "extract",
    "arguments": {
      "input": {
        "kind": "uri",
        "uri": "https://docs.xberg.io/guides/docker/"
      }
    }
  }'
```

Use `https://$LITELLM_DEV_HOST` for the development profile. Xberg accepts
remote URLs and therefore acts as a server-side fetcher. Grant MCP access only
to trusted keys and teams. The optional Open WebUI's key holds this grant and
offers the tool to every approved Open WebUI user; see
[Open WebUI tools](open-webui.md#tools). With the `openwebui` profile, a
second Xberg process, `openwebui-xberg`, serves Xberg's REST API in the same
sandbox to extract Open WebUI uploads; see
[Uploaded files](open-webui.md#uploaded-files).

### Xberg egress policy

Xberg reaches the Internet only through the sandbox's egress proxy and
resolver. In the default `denylist` mode it may fetch any public HTTPS host
except denied names; in `allowlist` mode only listed hosts. Modes, deny lists,
and how to apply a change are in [Xberg egress policy](xberg-egress-policy.md).

### Semantic tool filtering in development

<span class="profile profile-dev">dev</span>

The development gateway uses `BAAI/bge-m3` from the optional on-host `bge-m3`
profile (see [On-host BGE-M3 embeddings](#on-host-bge-m3-embeddings)) to
semantically select up to three relevant MCP tools with a minimum similarity
score of `0.3`.
This affects MCP tools offered automatically through Chat Completions and the
Responses API; it does not change MCP permissions or direct
`/mcp-rest/tools/call` requests. Production keeps semantic filtering disabled
because the embedding model is intentionally development-only.

## On-host BGE-M3 embeddings

<span class="profile profile-dev">dev</span> <span class="profile profile-bge-m3">bge-m3</span>

The development profile's embeddings (MCP tool filtering, the semantic cache,
the `sme-knowledge` store, and Xberg auto-indexing) come from `BAAI/bge-m3` in
the optional `bge-m3` profile, on the stack host's own NVIDIA GPU. Production
does not use BGE-M3. With `BGE_M3_API_BASE` empty, the development gateway
skips these capabilities. [On-host BGE-M3](bge-m3-on-host.md) covers the
requirements, settings, network and security model, and operation.

## Development semantic response cache

<span class="profile profile-dev">dev</span>

<video controls preload="metadata" playsinline width="100%" poster="../assets/videos/semantic-cache.png" src="assets/videos/semantic-cache.mp4"></video>

*Film, 30 seconds: Semantic Cache, an opted-in question matched to a saved answer, and a miss sent to the model. [Download the MP4](assets/videos/semantic-cache.mp4).*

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
