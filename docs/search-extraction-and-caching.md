# Search, document extraction, and caching

[← Back to the README](../README.md#documentation). Run all commands from the repository root.

Commands that use hostname variables such as `$LITELLM_PROD_HOST` expect them
to be loaded first with `eval "$(python3 scripts/maintenance.py stack-env)"`;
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

Xberg has no direct route to the Internet or the stack's `internal` network.
The `xberg-sandbox` network is internal, so the Squid egress proxy
(`xberg-egress-proxy`) and the sandbox resolver (`xberg-dns`) are its only
routes out. Which public sites Xberg may fetch depends on `mode` in
`security/xberg-destinations.toml`:

| Mode | Xberg may fetch | Use it when |
| --- | --- | --- |
| `denylist` (default) | Any public HTTPS host except the names on the downloaded deny lists and the manual `[[deny]]` entries | Users need to extract documents from public sites that cannot be listed in advance |
| `allowlist` | Only the `[[destination]]` hosts; every other name is denied without a DNS lookup | A document or prompt injected into a model must not be able to make Xberg reach arbitrary sites |

Open WebUI's own page fetches (`fetch_url`, `#` URLs, and **Attach Webpage**)
use the same proxy, so this policy and its deny lists apply to them too; see
[Tools](open-webui.md#tools).

Both modes keep the same base controls:

- outbound traffic must be an HTTPS `CONNECT` tunnel to port 443 through the
  Squid proxy, which denies plaintext HTTP and, after resolving a name,
  private, loopback, link-local (including the cloud metadata address
  `169.254.169.254`), CGNAT, multicast, and reserved addresses;
- local paths and `file://` URIs are disabled in `security/xberg-config.toml`;
  send local documents as `kind: bytes` instead;
- a default-on `prompt-injection-tool-output` guardrail redacts explicit
  injection phrases, such as "ignore all previous instructions", from tool
  results.

### Denylist mode

Denylist mode is the default. Three layers enforce it:

| Layer | What it enforces |
| --- | --- |
| `xberg-dns` (BIND) | Forwards every name upstream except the denied ones, which two response-policy zones answer with `NXDOMAIN`: `xberg-deny-manual` (the `[[deny]]` entries) and `xberg-deny-lists` (the downloaded lists). Each entry also denies every name below it. A denied name is never looked up upstream. |
| `xberg-egress-proxy` (Squid) | Resolves names through `xberg-dns` (Compose `dns:`), so it cannot connect to a name the resolver denies. It also denies the manual `[[deny]]` names itself, refuses IP-address destinations (IPv4 and IPv6) such as `https://1.1.1.1`, which would bypass the resolver's deny lists, and applies the base address rules above. |
| Xberg | Accepts only `https://` URLs (`scheme_allowlist = ["https"]`) and no local files. Its own SSRF address check (`deny_private`) is off: behind the proxy, Xberg cannot apply that check to the real destination, and with it on Xberg refused every hostname that was not on an allowlist. Squid and the resolver, which see the real destination, enforce the address rules instead. |

**Fail closed.** The resolver configuration includes
`security/xberg-denylists/lists.conf`, which only `xberg-denylist update`
writes. Without that file `named` refuses to start, so Xberg gets no DNS
answers and cannot fetch anything: the resolver never runs without the deny
lists. `python3 scripts/maintenance.py up` with `--profile prod` or
`--profile dev` refuses to start in denylist mode until the lists are
downloaded. A failed update keeps the previous lists in use.

**Loopback.** Xberg's `NO_PROXY` is `127.0.0.1,localhost`, which its
healthcheck needs, so Xberg can reach its own loopback interface. Only Xberg's
own plain-HTTP MCP port listens there, so an `https://` request to it fails.

!!! warning "Security trade-off of denylist mode"

    In denylist mode a prompt-injected document or tool call can make Xberg
    fetch, or look up, any public site that is not on a deny list, so data
    could leave the stack in a URL or a DNS name. This reverses, for the
    default, the hardening of findings M4 and P3 in the
    [November 2026 security probe](security-probe-2026-11-01.md#m4p3--xberg-egress-and-dns),
    which confined Xberg to allowlisted names and answered every other lookup
    with `NXDOMAIN` without querying upstream. The HTTPS-only rule from M4
    still holds. The prompt-injection tool-output guardrail is unchanged and
    catches common phrasing only. If you need the guarantee that Xberg
    cannot reach arbitrary sites, use [allowlist mode](#allowlist-mode).

### Deny lists

The `[[deny_list]]` entries in `security/xberg-destinations.toml` name the
lists to download. The defaults deny adult content and computer gaming:

| `name` | Category | Source | Licence | Size |
| --- | --- | --- | --- | --- |
| `hagezi-nsfw` | adult content | HaGeZi "NSFW" list in RPZ format, `https://cdn.jsdelivr.net/gh/hagezi/dns-blocklists@latest/rpz/nsfw.txt` | GPL-3.0 | about 100,000 names |
| `ut1-games` | computer gaming | UT1 (Université Toulouse Capitole) "games" category, through its daily-synced GitHub mirror `olbat/ut1-blacklists`, `https://raw.githubusercontent.com/olbat/ut1-blacklists/master/blacklists/games/domains`; the official download is <https://dsi.ut-capitole.fr/blacklists/> | CC BY-SA 4.0 | about 33,600 names |

Each `[[deny_list]]` needs every key:

- `name`: lowercase letters, digits, and hyphens;
- `category`: a description, shown by `xberg-denylist status`;
- `url`: an `https://` URL;
- `format`: `rpz` (lines such as `name CNAME .` or `*.name CNAME .`) or
  `domains` (one name per line);
- `licence`: the list's licence;
- `min_entries`: the smallest number of valid entries to accept, which
  guards against a truncated or changed list (`20000` for `hagezi-nsfw`,
  `5000` for `ut1-games`).

Download the lists before the first start in denylist mode, and refresh them
regularly afterwards:

```sh
python3 scripts/maintenance.py xberg-denylist update
python3 scripts/maintenance.py xberg-denylist status
```

`update`:

1. downloads every list over HTTPS with certificate verification, with a
   64 MB size cap and a 120-second timeout per list;
2. lowercases every name and validates it with the same hostname rule as the
   source file, rejecting IP addresses, wildcards, single-label names, and
   malformed names, so nothing a list publisher writes reaches the resolver's
   configuration unchecked;
3. drops names that a shorter entry already covers;
4. stops when a list cannot be downloaded or has fewer than `min_entries`
   valid entries, and keeps the previous lists in use;
5. writes `lists.rpz`, `manifest.json`, and last `lists.conf` (the zone
   declaration) to `security/xberg-denylists/`, each replaced atomically;
6. in denylist mode, restarts a running `xberg-dns` so the new lists take
   effect; when it is not running, the next start uses them.

`status` prints the mode, when the lists were built, and the number of
entries and rejected entries per list.

The lists change daily. There is no built-in timer, so run `update`
regularly, for example from cron on the stack host:

```sh
# m h dom mon dow  command
30 4 * * * cd /path/to/litellm-stack && python3 scripts/maintenance.py xberg-denylist update
```

The downloaded lists are local state. `security/xberg-denylists/` is ignored
by Git except its `.gitkeep`, so the lists are never committed and the
repository does not redistribute them; see
[Third-party licences](third-party-licences.md#runtime-downloaded-data).

Measured in November 2026: 99,934 `hagezi-nsfw` and 33,652 `ut1-games`
entries, with 89 UT1 entries rejected (IP addresses and malformed names),
gave 133,310 names after overlaps were removed and a 6.7 MB zone file.
`xberg-dns` used about 262 MB of memory with them, so its limit,
`XBERG_DNS_MEMORY_LIMIT`, defaults to `512m`; see
[Environment variables](environment-variables.md#presidio-xberg-and-pgvector-connector).

### Manual deny entries

Deny further sites with `[[deny]]` entries in
`security/xberg-destinations.toml`:

```toml
[[deny]]
host = "example-casino.test"
reason = "Not needed for work"   # optional note for reviewers
```

`host` is a lowercase DNS name with no scheme, port, path, wildcard, or IP
address. The name and every name below it are denied. An entry that another
entry already covers, or a name listed twice, is rejected. Manual entries are
enforced twice: the resolver's `xberg-deny-manual` zone answers `NXDOMAIN` for
them, and Squid denies them from `security/xberg-egress-denylist.txt`. They are
committed with the source file and take effect with
[`xberg-allowlist apply`](#apply-a-policy-change).

### Allowlist mode

Set `mode = "allowlist"` for deployments where Xberg must reach only named
sites. In this mode:

- `xberg-dns` serves an empty authoritative root that answers `NXDOMAIN`
  locally for every name, and forwards upstream only the `[[destination]]`
  hosts and their `dns_aliases`, so a lookup for any other name never leaves
  the sandbox;
- Squid denies every name that is not a destination before it resolves the
  name;
- Xberg's SSRF policy allows only the destinations. Xberg permits an allowed
  hostname before its built-in private-range check, so Squid's address rules
  are what keep an allowed name from reaching a private address;
- the deny lists and `[[deny]]` entries are not used, and `maintenance.py up`
  does not require the downloaded lists.

At least one `[[destination]]` is required in this mode. The repository lists
the Xberg documentation host:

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

`dns_aliases` lists every CNAME target in the host's resolution chain, because
Xberg's SSRF check resolves the name itself; aliases are resolvable only, not
fetchable. A host that redirects elsewhere needs the redirect target as its
own destination. Keep the list narrow and review every addition.

To switch modes, change `mode` and apply the change:

```sh
python3 scripts/maintenance.py xberg-allowlist apply
```

Before switching back to denylist mode, run `xberg-denylist update` if the
lists have not been downloaded.

### Apply a policy change

Xberg's SSRF policy, its resolver, and the Squid proxy each read their own
files, and all eight are generated from `security/xberg-destinations.toml`, so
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

A plain `docker compose up -d` does not restart the sandbox services after a
configuration file changes, and they read it only at start, so use `apply`.
`python3 scripts/maintenance.py doctor` rejects hand-edited or stale generated
files.

The Xberg healthcheck resolves `XBERG_HEALTHCHECK_DOMAIN` (default
`docs.xberg.io`) through `xberg-dns`, so the name must resolve in the current
mode, and `doctor` checks it against the mode: in allowlist mode it must match
a `[[destination]]` entry (if you remove `docs.xberg.io`, set
`XBERG_HEALTHCHECK_DOMAIN` to a remaining destination), and in denylist mode no
`[[deny]]` entry may cover it. Otherwise the healthcheck fails. See [Edge and abuse protection](edge-and-abuse-protection.md#xberg-sandbox).

### Semantic tool filtering in development

The development gateway uses `BAAI/bge-m3` from the optional on-host `bge-m3`
profile (see [On-host BGE-M3 embeddings](#on-host-bge-m3-embeddings)) to
semantically select up to three relevant MCP tools with a minimum similarity
score of `0.3`.
This affects MCP tools offered automatically through Chat Completions and the
Responses API; it does not change MCP permissions or direct
`/mcp-rest/tools/call` requests. Production keeps semantic filtering disabled
because the embedding model is intentionally development-only.

### Strands Decider and the Claude routers

Both LiteLLM profiles register a remote Strands Decider v2 E4B deployment
(`strands-decider`, LiteLLM's native `strands_decider` provider) as a
Decisions model. The `claude-router`, `claude-router-high-complexity`, and
`claude-router-max-complexity` Auto Routers send only the classification
request to the Decider, then send the request to the model that router
configures for its tier (for example `CLAUDE_ROUTER_REASONING_MODEL` or
`CLAUDE_ROUTER_MAX_COMPLEXITY_REASONING_MODEL`). If the
classifier is unavailable or takes longer than
`CLAUDE_ROUTER_CLASSIFIER_TIMEOUT_MS` (default 3 seconds), LiteLLM scores the
request locally instead. Each router exists only when its `DEFAULT_MODEL`
names a configured provider model or effort variant; see
[Data sovereignty and regional models](data-sovereignty.md#claude-routers).
Embeddings never pass through the Decider: BGE-M3 runs on the stack host.

Deploy the Decider on the separate NVIDIA GPU host before starting this stack,
with the [`gpu-host/`](../gpu-host/README.md) Compose project. It needs Docker
Compose, one CUDA-capable GPU with about 40 GB of memory, `mkcert`, a DNS name
that resolves to the host, a random API key of at least 32 characters, and the
40-character model revision to pin:

```sh
cd gpu-host
install -m 600 .env.example .env   # set the server name, key, and model revision
./deploy.py
```

The Decider runs from an image this repository builds on a base pinned by
digest, with a hash-locked `strands-decider[cuda]==0.4.0`. The weights are
downloaded once at the pinned revision and served offline. The Decider server
has no authentication of its own, so an unprivileged Nginx TLS proxy publishes
only `POST /v1/systemone` and `GET /health` on port 8443 and requires the
bearer key on every decision. Restrict the port at the firewall to the LiteLLM
hosts. Copy the endpoint and the same secret to `STRANDS_DECIDER_API_BASE` and
`STRANDS_DECIDER_API_KEY` in this stack's `.env`. Left empty, the gateways
register no `strands-decider` model and the Claude routers use LiteLLM's local
heuristic. A leftover `D3_DECISION_API_BASE` stops the gateway with a message
naming the new settings.

### Trusting the GPU host's certificate

The proxy's certificate comes from a dedicated mkcert CA on the GPU host. Copy
its public `rootCA.pem` (never `rootCA-key.pem`) to each LiteLLM host and build
the combined bundle:

```sh
./scripts/maintenance.py gpu-host-ca-bundle --root-ca /path/to/rootCA.pem
```

The script joins the operating system's public roots with that CA in
`traefik/certs/gpu-host-ca-bundle.pem`, which `GPU_HOST_CA_BUNDLE` mounts into
both LiteLLM containers as `SSL_CERT_FILE`. LiteLLM verifies the Decider and
every completion provider against it, so it must contain the public roots as
well; a bundle holding only the mkcert CA would break the cloud model providers. Because mkcert CAs
carry no name constraints, the CA's private key can impersonate any server to
LiteLLM; protect it as described in the [GPU host guide](../gpu-host/README.md).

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
    "model": "claude-router",
    "messages": [{
      "role": "user",
      "content": "Analyze this architecture and compare its tradeoffs."
    }],
    "temperature": 0
  }'
```

LiteLLM remains the only client-facing authentication, policy, guardrail,
provider, spend, and observability boundary. The remote listener uses a separate
bearer credential, TLS 1.2+, and a narrow route allowlist. Neither endpoint logs
prompt content by default. Validate the Decider's tier accuracy on
representative internal prompts before relying on cost savings; see
[Compare classifiers on your prompts](data-sovereignty.md#compare-classifiers-on-your-prompts).

## On-host BGE-M3 embeddings

The development profile's embeddings (MCP tool filtering, the semantic cache,
the `sme-knowledge` store, and Xberg auto-indexing) come from `BAAI/bge-m3` in
the optional `bge-m3` profile, which runs Hugging Face Text Embeddings
Inference on the stack host's own NVIDIA GPU. Production does not use BGE-M3.
[On-host BGE-M3](bge-m3-on-host.md) covers the requirements, start-up, and
operation.

`bge-m3` sits on the internal `bge-m3-local` network with `litellm-dev` and
Prometheus only, with no published port and no Traefik route. TEI's image and
the model revision are pinned; a one-shot `bge-m3-download` fetches that
revision, and the server runs offline, unprivileged, on a read-only root
filesystem, and requires `BGE_M3_API_KEY` as a bearer token on every model
route. Inputs over 8,192 tokens are rejected rather than truncated, so a long
prompt cannot match a cached answer for a shared prefix.

Set `BGE_M3_API_BASE=http://bge-m3:8080/v1` and a random `BGE_M3_API_KEY` in
the dev host's `.env`; the gateway accepts no other address. LiteLLM's
`hosted_vllm` provider is its generic OpenAI-compatible adapter and works with
TEI. Left empty, the development gateway skips the `embeddings` capability and
the semantic cache, vector store, MCP tool filter, and Xberg indexing built on
it.

## Development semantic response cache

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
./scripts/maintenance.py verify-semantic-cache
```

The check authenticates to Qdrant, sends two different but semantically similar
single-turn prompts, and requires the second request to replay the first
response without creating another cached point. Semantic-cache hits also carry
the `x-litellm-semantic-similarity` response header for clients that inspect
response headers.
