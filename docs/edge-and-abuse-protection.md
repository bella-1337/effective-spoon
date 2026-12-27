# Edge and abuse protection

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

This guide describes the controls that protect the stack against denial of
service, traffic interception, and prompt injection, how to tune them, and the
risks they do not cover. The values are sized for a company-internal
deployment of about 200 users, not for a public endpoint: they stop runaway
scripts and accidents without getting in the way of normal use, including
coding agents and dashboards. The
[2026-11-01 probe report](security-probe-2026-11-01.md) contains the evidence
behind each control.

## Edge: Traefik

`traefik/dynamic.yml` defines the controls, and the `websecure` entrypoint in
`docker-compose.yml` attaches the edge middlewares to every route, including
Grafana and the optional Lens and Open WebUI routes.
Lens trace uploads share the uploading client's budget; agents that batch their exports stay far below it.

| Control | Setting | Effect |
| --- | --- | --- |
| TLS policy | `minVersion: VersionTLS12`, AEAD-only TLS 1.2 suites (Mozilla "intermediate") | TLS 1.0/1.1 and CBC/SHA-1 suites are refused; all current corporate clients connect |
| `sniStrict` | `false` | Monitors and clients that connect by IP address still complete the handshake; they receive Traefik's default certificate and a `404` |
| `edge-security-headers` | HSTS for one day, `nosniff`, referrer policy | Daily users' browsers refuse to downgrade to HTTP; an expired or replaced private certificate locks browsers out for at most a day |
| `edge-strip-identity-headers` | Removes every `X-OpenWebUI-*` user, role, auth-type, chat, and message header from incoming requests | A client with a virtual key cannot make the production gateway bill or log a request as another person; only Open WebUI, which calls `litellm-prod` on the internal network, sets these headers. The contracts fail when a gateway trusts an identity header that this middleware does not remove. See [Open WebUI](open-webui.md#why-a-client-cannot-claim-another-person) |
| `edge-rate-limit` | 500 requests/s per client, burst 2,000 | Runaway scripts receive cheap `429` responses from Traefik instead of reaching LiteLLM |
| `edge-in-flight` | 1,024 concurrent requests per public hostname | Caps the open requests to each service while allowing many long streaming requests. All clients of a hostname share the limit, so one runaway client can use it up |

`edge-in-flight` sets no `sourceCriterion`, and Traefik then counts by request
host ([InFlightReq](https://doc.traefik.io/traefik/reference/routing-configuration/http/middlewares/inflightreq/)).

For `edge-rate-limit`, the client is the TCP peer. Traefik discards
client-supplied `X-Forwarded-For` headers because no trusted forwarders are configured. Everyone behind one VPN,
NAT, or corporate load balancer therefore
shares a single budget, which is why the limits are generous. In the
2026-11-02 check, 200 concurrent clients at about 300 requests/s received no
`429` responses, while an unthrottled flood was still cut to its budget.

Raise a limit, rather than removing it, if your gateway aggregates more
traffic.

### No request-body size limit (accepted)

Request bodies are not size-limited at the edge, and LiteLLM's own
`max_request_size_mb` is an Enterprise-only setting. LiteLLM reads a whole body
before it checks the API key, so anyone who can reach Traefik can make it hold
large requests in memory. In the 2026-11-01 probe, four concurrent 150 MB
requests with an invalid key raised `litellm-prod` from 1.04 to 2.6 GiB until
they completed.

This risk is accepted for a company-internal deployment of about 200 users:
the endpoint is not reachable from the Internet, the rate limit still bounds how
fast one source can send such requests, and the in-flight limit bounds how many
each hostname can hold. A body cap was
evaluated and removed. Traefik's `buffering` middleware also buffers responses,
so it needed a second router per LiteLLM service to keep streaming, which added
more configuration than the risk justifies.

Revisit this decision if the stack becomes reachable from outside the company
network, if untrusted users or partners receive access, or if the host has
little memory headroom. Options then are a `buffering` middleware on a
dedicated large-body router, a memory limit on the LiteLLM services (an
out-of-memory restart drops every open request), or an upstream proxy that
enforces a body limit.

### Port 80

Port 80 only redirects to HTTPS. A client configured with an `http://` base
URL still sends its first request, including the API key, in plaintext before
the redirect. Configure every client with `https://`. HSTS protects browsers
after their first HTTPS visit; API SDKs do not honour HSTS.

## LiteLLM

- `default_key_generate_params` in `litellm/config.base.yaml`, which both
  profile configurations extend, gives keys
  created without explicit limits `max_parallel_requests: 32` and
  `rpm_limit: 1200`, well above a busy coding agent. They only stop runaway
  scripts. No default token limit is set, because spend is governed by
  budgets. Give shared service or team keys explicit, higher values. Keys
  created before this change keep their stored limits.
- `default_team_params` and `default_internal_user_params` in
  `litellm/config.base.yaml` fill the fields a creation request leaves empty, through
  `/team/new`, `/user/new`, or SSO, JWT, and SCIM auto-creation:
  - New teams get `max_budget: 500` (USD), `budget_duration: 30d`, and
    `rpm_limit: 6000`. No default token limit is set, for the same reason as
    for keys.
  - New users get `user_role: internal_user`, `max_budget: 50` (USD), and
    `budget_duration: 30d`. Proxy admins are not given these defaults.
  - An explicit value in the request wins, including an explicit
    `budget_duration: null` on a team. Teams and users created earlier keep
    their stored values.
  - Because the keys are set in the YAML, the config file owns them. LiteLLM
    ignores any values stored for them in the database (the admin UI's default
    team and user settings, or a restored backup), logs a warning at startup
    when a stored value differs, and refuses UI changes to them. Change them
    in `litellm/config.base.yaml` instead.
  - Both profiles get them from the one base file, so a dev-to-prod move
    never has to carry them, and never does so through the `litellm_dev`
    database. The `creation_default_failures` contract in
    `scripts/stack_contracts/gateway.py` fails when either key is missing
    from the base or set in a profile config.
- `presidio_analyze_chunk_size_bytes: 100000` in
  `litellm/modules/guardrails/presidio.yaml` splits large prompts so a single
  request cannot exhaust the analyzer's memory.
- Presidio Analyzer and Anonymizer each run two synchronous workers
  (`PRESIDIO_ANALYZER_WORKERS`, `PRESIDIO_ANONYMIZER_WORKERS`). Raise them on
  busy hosts. The analyzer preloads its English, German, and French pipelines,
  so its workers share them and each extra worker adds only about 0.1 GiB to
  the roughly 2.7 GiB `PRESIDIO_ANALYZER_MEMORY_LIMIT` must cover.

## Prompt injection

`litellm/modules/guardrails/prompt-injection.yaml` defines the default-on
`prompt-injection-tool-output` guardrail. It applies LiteLLM's bundled
`prompt_injection_system_prompt` and `prompt_injection_jailbreak` keyword
categories to MCP tool results (`post_mcp_call`) with the `MASK` action:

- explicit attack phrases, such as "ignore all previous instructions", are
  replaced with `[KEYWORD_REDACTED]` and the rest of the document is returned;
- broader word pairs, such as "show" with "system prompt", also appear in
  ordinary AI documentation, so they are only logged as warnings.

Change both categories to `action: BLOCK` to reject such results instead; that
also blocks legitimate documents about prompts and LLMs. Only admin-controlled
key or team metadata can opt out of a default-on guardrail; request bodies
cannot.

User prompts are not screened by default, because coding requests routinely
discuss system prompts and jailbreak techniques. To screen them as well, add
`pre_call` to the guardrail's `mode` and test representative prompts for false
positives first. The keyword categories catch common phrasing only; treat them
as one layer, not as a guarantee.

The Presidio guardrail masks tool results when an agent sends them back to a
model (`pre_call`). It does not mask the response of `/mcp-rest/tools/call`
itself: Presidio cannot rewrite Xberg's structured output and would block every
document containing a name. Grant MCP access only to trusted keys and teams.

## Xberg sandbox

Xberg runs in denylist mode by default: it may fetch any public HTTPS host
except the adult-content and computer-gaming names on the downloaded deny
lists and the manual `[[deny]]` entries. Allowlist mode limits it to the
listed destinations. The modes, the lists, and the trade-off are described in
[Xberg egress policy](xberg-egress-policy.md).

Both Xberg processes also require `XBERG_API_TOKEN` from every caller, so a
service that only shares the `xberg-sandbox` network cannot use them.

| File | Control |
| --- | --- |
| `security/xberg-destinations.toml` | The single source of the policy: `mode`, the `[[deny_list]]` lists, the manual `[[deny]]` entries, and the `[[destination]]` hosts. The other files in this table, except `security/xberg-egress-squid.conf` and `security/xberg-denylists/`, are generated from it |
| `security/xberg-config.toml` | Local paths and `file://` URIs are disabled. Denylist mode: only `https://` URLs, and Xberg's own SSRF address check is off because the proxy and resolver enforce it. Allowlist mode: Xberg's SSRF allowlist of the destinations |
| `security/xberg-egress-squid.conf` | Only HTTPS `CONNECT` tunnels to port 443; names resolve through `xberg-dns`; the mode's name rules run before any DNS lookup; private, loopback, link-local, CGNAT, multicast, and reserved addresses are denied after resolution; the ICMP pinger is off |
| `security/xberg-egress-policy.conf` | Squid's name rules for the mode. Denylist: deny the manual entries and IP-address (IPv4 and IPv6) destinations. Allowlist: deny every name that is not a destination |
| `security/xberg-egress-denylist.txt` and `security/xberg-egress-allowlist.txt` | Squid's manual deny entries (denylist mode) and destinations (allowlist mode) |
| `security/xberg-dns.conf` and `security/xberg-dns-zones.conf` | Resolver options and zones. Denylist: forward every name except denied ones, which two response-policy zones answer with `NXDOMAIN`; `named` refuses to start without the downloaded lists. Allowlist: an empty authoritative root answers `NXDOMAIN` locally, and only delegated, forwarded names are resolved upstream |
| `security/xberg-dns-deny-manual.rpz` and `security/xberg-dns-deny-root.zone` | The manual deny zone (denylist mode) and the empty root (allowlist mode) |
| `security/xberg-denylists/` | The downloaded deny lists: local state written by `xberg denylist update`, ignored by Git |

To change the policy, edit only `security/xberg-destinations.toml`, then run
`python3 scripts/maintenance.py xberg policy apply`. It regenerates the
SSRF policy, the resolver files, and the Squid files with matching
exact-or-subdomain semantics, and recreates the running sandbox services,
which read their configuration only at startup. In allowlist mode, list
every CNAME target of a new destination in its `dns_aliases`.
`python3 scripts/maintenance.py doctor` fails when a generated file differs
from the source, or when `XBERG_HEALTHCHECK_DOMAIN` is not one of the listed
destinations.

In denylist mode, download the deny lists with
`python3 scripts/maintenance.py xberg denylist update` before the first start
and regularly afterwards; without them the resolver does not start and Xberg
cannot reach anything.

## Internal network

Traefik, LiteLLM, the blackbox exporter, and the Xberg egress proxy drop
`NET_RAW`, so a compromise of one of them cannot ARP-spoof plaintext
service-to-service traffic. cAdvisor remains privileged by design.

## Residual risks

- **Unbounded request bodies.** See
  [No request-body size limit](#no-request-body-size-limit-accepted).
- **Shared Presidio capacity.** LiteLLM's per-key parallel-request limit is
  enforced after guardrails run, so a key can still queue large prompts that
  delay masking for other callers. Monitor guardrail latency and add Presidio
  workers as load grows.
- **Masked, not blocked, injection.** Reworded injections that avoid the
  bundled phrases reach the model. Treat tool output as untrusted in agents.
- **Forwarded-header trust.** `LITELLM_FORWARDED_ALLOW_IPS=*` lets any
  container that reaches LiteLLM directly, including Xberg, choose the client
  address. Do not rely on per-key `allowed_ips` until it is narrowed; see
  [Environment variables](environment-variables.md).
- **Plaintext internal links.** PostgreSQL, Presidio, Loki, and Alloy (OTLP
  spans) traffic on the `internal` network is not encrypted.
- **Unconstrained GPU host CA.** LiteLLM trusts the GPU host's mkcert CA for
  all outbound TLS, and mkcert CAs have no name constraints, so its private key
  could impersonate a completion provider. It never leaves the GPU host; see the
  [GPU host guide](../gpu-host/README.md#network-and-security).
- **Upstream error detail.** Provider authentication errors are returned to
  callers and include a masked fragment of the provider API key.
- **Open Xberg egress in denylist mode.** In the default denylist mode, a
  prompt-injected document or tool call can make Xberg fetch, or look up, any
  public site that is not on a deny list, so data could leave in a URL or a
  DNS name. This reverses, for the default, the M4/P3 hardening of the
  [2026-11-01 probe](security-probe-2026-11-01.md#m4p3--xberg-egress-and-dns);
  the HTTPS-only rule still holds. Set `mode = "allowlist"` where that
  guarantee is needed; see
  [Xberg egress policy](xberg-egress-policy.md).
