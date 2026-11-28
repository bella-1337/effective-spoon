<!-- human-version-of: docs/search-extraction-and-caching.md sha256: d267e3f7da94bac9d1d32a1684f365dc226c7e74e0e6d4799638ed2cd93953a5 -->

# Search, document extraction, and caching

[← Back to the README](../README.md#documentation). Run all commands from the repository root.

This page covers the internal services that clients reach through the
LiteLLM gateways: SearXNG web search, Xberg document extraction over
MCP, the D3-mini coding router and BGE-M3 embeddings on the remote GPU host,
and the development semantic response cache. Read it to call these services,
change what Xberg may fetch, or understand their limits.

Commands that use hostname variables such as `$LITELLM_PROD_HOST` expect them
to be loaded first with `eval "$(python3 scripts/maintenance.py stack-env)"`;
see [Public hostnames and `STACK_DOMAIN`](getting-started.md#public-hostnames-and-stack_domain).

## Use SearXNG search through LiteLLM

Both LiteLLM profiles expose the internal SearXNG service as the native
`searxng-search` search tool. SearXNG is internal-only in every profile:

- it is attached only to the internal Compose network;
- it has no Traefik route;
- it publishes no host port.

Clients authenticate to LiteLLM, which is the only way to reach it. There is
no public search UI.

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

SearXNG itself is AGPL-3.0 and free to run internally unmodified, but it
grants no right to use the search engines it queries.

- `searxng/settings.yml` sets `use_default_settings: true`, so the image's
  default engine set is active (for example DuckDuckGo, Brave, Wikipedia, and
  Bing and Google news/media engines).
- SearXNG obtains those results by scraping the public web pages, not through
  a licensed API.
- Most commercial engines' terms of service prohibit automated querying and
  reuse of results.
- This deployment also sends traffic from a single egress IP on behalf of
  every LiteLLM user, and feeds results to LLMs.

Consequences:

- Using the default engines is not covered by any agreement; treat it as a
  legal and compliance risk to be accepted or mitigated, not as licensed.
- Engines can rate-limit, CAPTCHA, or block the egress IP without notice, so
  search results can degrade or disappear silently.
- Search terms leave the organisation and are sent to each queried engine.

Before production use, have the decision recorded by the responsible owner
and choose one of these options:

1. Restrict SearXNG to sources whose terms allow automated use (for example
   Wikipedia/Wikidata and other open-data or internal sources) by replacing
   `use_default_settings: true` with an explicit `use_default_settings.engines.keep_only`
   list.
2. Use engines through their contracted APIs (for example a paid Brave Search
   or Google Programmable Search API key) under the provider's commercial
   terms.
3. Formally accept the residual risk of scraping the default engines for
   internal use.

Review this decision whenever the SearXNG image or its default engine list
changes.

### Chat UI and the search tool

The beta LiteLLM Chat UI is enabled for both profiles, at
`https://$LITELLM_DEV_HOST/ui/chat` and `https://$LITELLM_PROD_HOST/ui/chat`.

- Users must sign in and can only select models allowed by their LiteLLM
  access policy.
- Both proxies also accept the `admin` user with the master key at UI sign-in
  (`disable_env_credential_login: false`). Treat the master key as the
  production administrator password.
- The native `searxng-search` endpoint is available through both gateways. It
  is separate from the Chat UI's MCP tool picker.

## Use Xberg MCP document extraction

Both LiteLLM profiles register the internal Xberg Streamable HTTP MCP server
as `xberg`. The container has no published host port, and LiteLLM is the
authentication boundary. Only the `extract`, `detect_mime_type`,
`get_version`, and `list_formats` tools are exposed; cache mutation and
warming tools are intentionally excluded.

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

Use `https://$LITELLM_DEV_HOST` for the development profile.

!!! warning "Xberg fetches URLs for its callers"

    Xberg accepts remote URLs and therefore acts as a server-side fetcher.
    Grant MCP access only to trusted keys and teams.

### Xberg egress policy

Xberg has no direct route to the Internet or to the stack's `internal`
network. The `xberg-sandbox` network is internal. Xberg's only routes out
are:

- the Squid egress proxy, `xberg-egress-proxy`;
- the sandbox resolver, `xberg-dns`.

The `mode` setting in `security/xberg-destinations.toml` decides which public
sites Xberg may fetch:

| Mode | Xberg may fetch | Use it when |
| --- | --- | --- |
| `denylist` (default) | Any public HTTPS host except the names on the downloaded deny lists and the manual `[[deny]]` entries | Users need to extract documents from public sites that cannot be listed in advance |
| `allowlist` | Only the `[[destination]]` hosts; every other name is denied without a DNS lookup | A document or prompt injected into a model must not be able to make Xberg reach arbitrary sites |

Both modes keep these controls:

- All outbound traffic is an HTTPS `CONNECT` tunnel to port 443 through
  Squid. Squid denies plaintext HTTP. After resolving a name, it also denies
  private, loopback, link-local (including the cloud metadata address
  `169.254.169.254`), CGNAT, multicast, and reserved addresses.
- Local paths and `file://` URIs are disabled in `security/xberg-config.toml`.
  Send local documents as `kind: bytes` instead.
- The default-on `prompt-injection-tool-output` guardrail redacts explicit
  injection phrases, such as "ignore all previous instructions", from tool
  results.

### Denylist mode

Denylist mode is the default. Three layers enforce it:

| Layer | What it enforces |
| --- | --- |
| `xberg-dns` (BIND) | Forwards every name upstream except denied ones. Two response-policy zones answer denied names with `NXDOMAIN`: `xberg-deny-manual` (the `[[deny]]` entries) and `xberg-deny-lists` (the downloaded lists). Each entry also denies every name below it. A denied name is never looked up upstream. |
| `xberg-egress-proxy` (Squid) | Resolves names through `xberg-dns` (Compose `dns:`), so it cannot connect to a name the resolver denies. It also denies the manual `[[deny]]` names itself, refuses IP-address destinations, IPv4 or IPv6, such as `https://1.1.1.1` (they would bypass the resolver's deny lists), and applies the address rules above. |
| Xberg | Accepts only `https://` URLs (`scheme_allowlist = ["https"]`) and no local files. Its own SSRF address check (`deny_private`) is off. Behind the proxy, Xberg cannot apply that check to the real destination, and with it on, Xberg refused every hostname not on an allowlist. Squid and the resolver see the real destination and enforce the address rules instead. |

**Fail closed.** If the deny lists are missing, Xberg cannot fetch anything:

- The resolver configuration includes `security/xberg-denylists/lists.conf`,
  which only `xberg-denylist update` writes. Without that file, `named`
  refuses to start, so Xberg gets no DNS answers. The resolver never runs
  without the deny lists.
- `python3 scripts/maintenance.py up` with `--profile prod` or
  `--profile dev` refuses to start in denylist mode until the lists are
  downloaded.
- A failed update keeps the previous lists in use.

**Loopback.** Xberg's `NO_PROXY` is `127.0.0.1,localhost`, which its
healthcheck needs. So Xberg can reach its own loopback interface. Only
Xberg's own plain-HTTP MCP port listens there, so an `https://` request to it
fails.

!!! warning "Security trade-off of denylist mode"

    In denylist mode, a prompt-injected document or tool call can make Xberg
    fetch, or look up, any public site that is not on a deny list. Data could
    leave the stack in a URL or a DNS name.

    This reverses, for the default, the hardening of findings M4 and P3 in
    the
    [November 2026 security probe](security-probe-2026-11-01.md#m4p3--xberg-egress-and-dns).
    That hardening confined Xberg to allowlisted names and answered every
    other lookup with `NXDOMAIN` without querying upstream. The HTTPS-only
    rule from M4 still holds. The prompt-injection tool-output guardrail is
    unchanged and catches common phrasing only.

    If you need the guarantee that Xberg cannot reach arbitrary sites, use
    [allowlist mode](#allowlist-mode).

### Deny lists

The `[[deny_list]]` entries in `security/xberg-destinations.toml` name the
lists to download. The defaults deny adult content and computer gaming:

| `name` | Category | Source | Licence | Size |
| --- | --- | --- | --- | --- |
| `hagezi-nsfw` | adult content | HaGeZi "NSFW" list in RPZ format, `https://cdn.jsdelivr.net/gh/hagezi/dns-blocklists@latest/rpz/nsfw.txt` | GPL-3.0 | about 100,000 names |
| `ut1-games` | computer gaming | UT1 (Université Toulouse Capitole) "games" category, through its daily-synced GitHub mirror `olbat/ut1-blacklists`, `https://raw.githubusercontent.com/olbat/ut1-blacklists/master/blacklists/games/domains`; the official download is <https://dsi.ut-capitole.fr/blacklists/> | CC BY-SA 4.0 | about 33,600 names |

Each `[[deny_list]]` needs all of these keys:

- `name`: lowercase letters, digits, and hyphens.
- `category`: a description, shown by `xberg-denylist status`.
- `url`: an `https://` URL.
- `format`: `rpz` (lines such as `name CNAME .` or `*.name CNAME .`) or
  `domains` (one name per line).
- `licence`: the list's licence.
- `min_entries`: the fewest valid entries to accept. It guards against a
  truncated or changed list: `20000` for `hagezi-nsfw`, `5000` for
  `ut1-games`.

Download the lists before the first start in denylist mode. Refresh them
regularly afterwards:

```sh
python3 scripts/maintenance.py xberg-denylist update
python3 scripts/maintenance.py xberg-denylist status
```

What `update` does:

1. Downloads every list over HTTPS with certificate verification. Each list
   has a 64 MB size cap and a 120-second timeout.
2. Lowercases every name and checks it with the same hostname rule as the
   source file. It rejects IP addresses, wildcards, single-label names, and
   malformed names. Nothing a list publisher writes reaches the resolver's
   configuration unchecked.
3. Drops names that a shorter entry already covers.
4. Stops when a list cannot be downloaded or has fewer than `min_entries`
   valid entries. The previous lists stay in use.
5. Writes `lists.rpz`, `manifest.json`, and last `lists.conf` (the zone
   declaration) to `security/xberg-denylists/`. Each file is replaced
   atomically.
6. In denylist mode, restarts a running `xberg-dns` so the new lists take
   effect. If it is not running, the next start uses them.

`status` prints the mode, when the lists were built, and the number of
entries and rejected entries per list.

The lists change daily. There is no built-in timer, so run `update`
regularly, for example from cron on the stack host:

```sh
# m h dom mon dow  command
30 4 * * * cd /path/to/litellm-stack && python3 scripts/maintenance.py xberg-denylist update
```

The downloaded lists are local state. Git ignores `security/xberg-denylists/`
except its `.gitkeep`. The lists are never committed, and the repository does
not redistribute them; see
[Third-party licences](third-party-licences.md#runtime-downloaded-data).

Measured in November 2026:

- 99,934 `hagezi-nsfw` entries and 33,652 `ut1-games` entries;
- 89 UT1 entries rejected (IP addresses and malformed names);
- 133,310 names after overlaps were removed, in a 6.7 MB zone file;
- `xberg-dns` used about 262 MB of memory.

That is why its limit, `XBERG_DNS_MEMORY_LIMIT`, defaults to `512m`; see
[Environment variables](environment-variables.md#presidio-xberg-and-pgvector-connector).

### Manual deny entries

To deny more sites, add `[[deny]]` entries to
`security/xberg-destinations.toml`:

```toml
[[deny]]
host = "example-casino.test"
reason = "Not needed for work"   # optional note for reviewers
```

Rules for `host`:

- It is a lowercase DNS name with no scheme, port, path, wildcard, or IP
  address.
- The name and every name below it are denied.
- An entry that another entry already covers is rejected, and so is a name
  listed twice.

Manual entries are enforced twice. The resolver's `xberg-deny-manual` zone
answers `NXDOMAIN` for them, and Squid denies them from
`security/xberg-egress-denylist.txt`. They are committed with the source file
and take effect with [`xberg-allowlist apply`](#apply-a-policy-change).

### Allowlist mode

Set `mode = "allowlist"` when Xberg must reach only named sites. In this
mode:

- `xberg-dns` serves an empty authoritative root that answers `NXDOMAIN`
  locally for every name. It forwards upstream only the `[[destination]]`
  hosts and their `dns_aliases`, so a lookup for any other name never leaves
  the sandbox.
- Squid denies every name that is not a destination, before it resolves the
  name.
- Xberg's SSRF policy allows only the destinations. Xberg permits an allowed
  hostname before its built-in private-range check, so Squid's address rules
  are what keep an allowed name from reaching a private address.
- The deny lists and `[[deny]]` entries are not used. `maintenance.py up`
  does not require the downloaded lists.

This mode needs at least one `[[destination]]`. The repository lists the
Xberg documentation host:

```toml
[[destination]]
host = "docs.xberg.io"
subdomains = false
dns_aliases = ["xberg-io.github.io"] # GitHub Pages
```

Add a destination in the same form:

```toml
[[destination]]
host = "docs.example.com"
subdomains = false            # true also allows every name below the host
dns_aliases = ["example.cdn.net"]  # CNAME targets: dig +noall +answer <host>
```

- `dns_aliases` lists every CNAME target in the host's resolution chain,
  because Xberg's SSRF check resolves the name itself. Aliases can be
  resolved but not fetched.
- A host that redirects elsewhere needs the redirect target as its own
  destination.
- Keep the list narrow and review every addition.

To switch modes, change `mode` and apply the change:

```sh
python3 scripts/maintenance.py xberg-allowlist apply
```

Before switching back to denylist mode, run `xberg-denylist update` if the
lists have not been downloaded.

### Apply a policy change

Xberg's SSRF policy, its resolver, and the Squid proxy each read their own
files. All eight are generated from `security/xberg-destinations.toml`, so
that is the only file to edit:

| Generated file | Read by |
| --- | --- |
| `security/xberg-config.toml` | Xberg (SSRF and URL policy) |
| `security/xberg-dns.conf` | `xberg-dns` (resolver options and, in denylist mode, the response-policy zones) |
| `security/xberg-dns-zones.conf` | `xberg-dns` (zones for the current mode) |
| `security/xberg-dns-deny-root.zone` | `xberg-dns` (empty root, allowlist mode) |
| `security/xberg-dns-deny-manual.rpz` | `xberg-dns` (manual `[[deny]]` entries, denylist mode) |
| `security/xberg-egress-policy.conf` | Squid (the current mode's name rules) |
| `security/xberg-egress-allowlist.txt` | Squid (destinations, allowlist mode) |
| `security/xberg-egress-denylist.txt` | Squid (manual `[[deny]]` entries, denylist mode) |

The same `xberg-allowlist` command serves both modes:

```sh
python3 scripts/maintenance.py xberg-allowlist render   # rewrite the generated files
python3 scripts/maintenance.py xberg-allowlist check    # fail when they differ from the source
python3 scripts/maintenance.py xberg-allowlist apply    # render, then recreate the sandbox services
```

Use `apply`. A plain `docker compose up -d` does not restart the sandbox
services after a configuration file changes, and they read it only at start.
`python3 scripts/maintenance.py doctor` rejects hand-edited or stale
generated files.

The Xberg healthcheck resolves `XBERG_HEALTHCHECK_DOMAIN` (default
`docs.xberg.io`) through `xberg-dns`, so the name must resolve in the current
mode:

- In allowlist mode, `doctor` requires it to match a `[[destination]]` entry.
  If you remove `docs.xberg.io`, set `XBERG_HEALTHCHECK_DOMAIN` to a
  remaining destination, or the healthcheck fails.
- In denylist mode, `doctor` fails if a `[[deny]]` entry covers that name.

See [Edge and abuse protection](edge-and-abuse-protection.md#xberg-sandbox).

### Semantic tool filtering in development

The development gateway uses `BAAI/bge-m3` on the remote GPU host (see
[Remote BGE-M3 embeddings](#remote-bge-m3-embeddings)) to semantically select
up to three relevant MCP tools with a minimum similarity score of `0.3`.

- This affects MCP tools offered automatically through Chat Completions and
  the Responses API.
- It does not change MCP permissions or direct `/mcp-rest/tools/call`
  requests.
- Production keeps semantic filtering disabled, because the embedding model
  is intentionally development-only.

### D3-mini coding router

Both LiteLLM profiles register a remote `vllm-sr/d3-mini` deployment as a
native Decisions model. The `coding-router` Auto Router works like this:

1. It sends only the classification request to D3.
2. It then sends the request to a model configured for its tier in
   `CODING_ROUTER_SIMPLE_MODEL`, `CODING_ROUTER_MEDIUM_MODEL`,
   `CODING_ROUTER_COMPLEX_MODEL`, or `CODING_ROUTER_REASONING_MODEL`.
3. If the classifier is unavailable or takes longer than
   `CODING_ROUTER_CLASSIFIER_TIMEOUT_MS` (default 3 seconds), LiteLLM scores
   the request locally instead.

The router exists only when `CODING_ROUTER_DEFAULT_MODEL` names a configured
provider model; see
[Data sovereignty and regional models](data-sovereignty.md#coding-router).
BGE-M3 is a separate remote pooling service; embeddings never pass through
D3.

Deploy D3-mini on the separate NVIDIA GPU host before starting this stack,
with the [`gpu-host/`](../gpu-host/README.md) Compose project, which also
serves BGE-M3. It needs:

- Docker Compose;
- one CUDA-capable GPU;
- `mkcert`;
- two DNS names that resolve to the host;
- a random API key of at least 32 characters per model.

```sh
cd gpu-host
install -m 600 .env.example .env   # set the server names and keys
./deploy.py
```

What the deployment sets up:

- D3-mini runs on the vLLM Semantic Router model runtime behind an
  unprivileged Nginx TLS proxy, both pinned by digest.
- The model revision is pinned, and model downloads persist.
- Only the three Decisions routes are published.
- The deployment checks a real four-tier decision before reporting success.

Restrict the port at the firewall to the LiteLLM hosts. Copy the endpoint and
the same secret to `D3_DECISION_API_BASE` and `D3_DECISION_API_KEY` in this
stack's `.env`.

### Trusting the GPU host's certificate

The proxy's certificate for both models comes from a dedicated mkcert CA on
the GPU host. Copy its public `rootCA.pem` (never `rootCA-key.pem`) to each
LiteLLM host and build the combined bundle:

```sh
./scripts/build-gpu-host-ca-bundle.py --root-ca /path/to/rootCA.pem
```

The script joins the operating system's public roots with that CA in
`traefik/certs/gpu-host-ca-bundle.pem`. `GPU_HOST_CA_BUNDLE` mounts it into
both LiteLLM containers as `SSL_CERT_FILE`.

LiteLLM verifies D3, BGE-M3, and every completion provider against this
bundle, so it must contain the public roots as well. A bundle holding only the
mkcert CA would break the cloud model providers.

!!! warning "Protect the CA's private key"

    Because mkcert CAs carry no name constraints, the CA's private key can
    impersonate any server to LiteLLM. Protect it as described in the
    [GPU host guide](../gpu-host/README.md#network-and-security).

### Calling the router

Start the stack and call the router through the normal LiteLLM hostname and
credential:

```sh
docker compose --profile dev up -d
```


```sh
curl --fail --silent "https://$LITELLM_DEV_HOST/v1/chat/completions" \
  -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "coding-router",
    "messages": [{
      "role": "user",
      "content": "Analyze this architecture and compare its tradeoffs."
    }],
    "temperature": 0
  }'
```

- LiteLLM remains the only client-facing authentication, policy, guardrail,
  provider, spend, and observability boundary.
- The remote listener uses a separate bearer credential, TLS 1.2+, and a
  narrow route allowlist.
- Neither endpoint logs prompt content by default.

Validate D3's coding-tier accuracy on representative internal prompts before
relying on cost savings.

## Remote BGE-M3 embeddings

The development profile's embeddings come from `BAAI/bge-m3` on the remote
GPU host. They are used for MCP tool filtering, the semantic cache, the
`sme-knowledge` store, and Xberg auto-indexing. Production does not use
BGE-M3.

The [`gpu-host/`](../gpu-host/README.md) stack serves it with Hugging Face
Text Embeddings Inference next to D3-mini on the same GPU; that README
explains the engine choice and the 48 GB memory budget.

BGE-M3 is reached over the same verified TLS as D3:

- the proxy publishes only `/v1/embeddings` and `/health`;
- TEI's image and the model revision are pinned;
- the container runs unprivileged on a read-only root filesystem;
- its API key guards every compute route;
- inputs over 8,192 tokens are rejected rather than truncated, so a long
  prompt cannot match a cached answer for a shared prefix.

The deployment reports success only after an unauthenticated request is
refused and a real embedding has 1,024 dimensions.

Set `BGE_M3_API_BASE` (for example `https://bge-m3.${STACK_DOMAIN}:9443/v1`)
and the same `BGE_M3_API_KEY` in the dev host's `.env`. LiteLLM's
`hosted_vllm` provider is its generic OpenAI-compatible adapter and works with
TEI.

## Development semantic response cache

The development profile uses an authenticated, internal Qdrant service for an
opt-in semantic response cache. LiteLLM embeds request messages with the
remote `bge-m3` model and reuses a previous complete response only when
cosine similarity is at least `0.92`. A cache hit does not call the
configured generation model.

The cache is intentionally:

- development-only and disabled by default for each request;
- limited to asynchronous Chat Completions calls;
- scoped by the authenticated end-user identity in addition to the LiteLLM
  virtual key, team, and organization;
- stored on a bounded 1 GB `tmpfs`, so stopping or recreating Qdrant deletes
  all cached prompts and responses.

Set `QDRANT_API_KEY` to a separate random secret. Opt in only for
single-turn, non-sensitive requests, and send a stable authenticated end-user
identifier:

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

!!! warning "When not to use the cache"

    Do not opt in:

    - multi-turn conversations;
    - tool-calling or agent loops;
    - permission-sensitive RAG;
    - personalized responses;
    - time-sensitive queries.

    Semantically similar text can have materially different answers, and a
    false match replays the earlier answer without calling the model.

After the remote BGE-M3 and D3-mini endpoints are healthy, run the end-to-end
verification:

```sh
./scripts/verify-semantic-cache.py
```

The check authenticates to Qdrant and sends two different but semantically
similar single-turn prompts. It requires the second request to replay the
first response without creating another cached point.

Semantic-cache hits also carry the `x-litellm-semantic-similarity` response
header for clients that inspect response headers.
