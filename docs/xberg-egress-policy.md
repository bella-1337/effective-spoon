# Xberg egress policy

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

[← Back to the README](../README.md#documentation). Run all commands from the repository root.

This guide covers which public sites the Xberg document extractor may fetch,
and how to change that. [Use Xberg MCP document extraction](search-extraction-and-caching.md#use-xberg-mcp-document-extraction)
covers calling Xberg, and
[Edge and abuse protection](edge-and-abuse-protection.md#xberg-sandbox) the
sandbox around it.

## Modes and base controls

Xberg has no direct route to the Internet or the stack's `internal` network.
The `xberg-sandbox` network is internal, so the Squid egress proxy
(`xberg-egress-proxy`) and the sandbox resolver (`xberg-dns`) are its only
routes out. The optional [shared web browser](dev/browser.md) of the development
gateway uses the same proxy, so this policy covers it too. Which public sites
Xberg may fetch depends on `mode` in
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

## Denylist mode

Denylist mode is the default. Three layers enforce it:

| Layer | What it enforces |
| --- | --- |
| `xberg-dns` (BIND) | Forwards every name upstream except the denied ones, which two response-policy zones answer with `NXDOMAIN`: `xberg-deny-manual` (the `[[deny]]` entries) and `xberg-deny-lists` (the downloaded lists). Each entry also denies every name below it. A denied name is never looked up upstream. |
| `xberg-egress-proxy` (Squid) | Resolves names through `xberg-dns` (Compose `dns:`), so it cannot connect to a name the resolver denies. It also denies the manual `[[deny]]` names itself, refuses IP-address destinations (IPv4 and IPv6) such as `https://1.1.1.1`, which would bypass the resolver's deny lists, and applies the base address rules above. |
| Xberg | Accepts only `https://` URLs (`scheme_allowlist = ["https"]`) and no local files. Its own SSRF address check (`deny_private`) is off: behind the proxy, Xberg cannot apply that check to the real destination, and with it on Xberg refused every hostname that was not on an allowlist. Squid and the resolver, which see the real destination, enforce the address rules instead. |

**Fail closed.** The resolver configuration includes
`security/xberg-denylists/lists.conf`, which only `xberg denylist update`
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

## Deny lists

The `[[deny_list]]` entries in `security/xberg-destinations.toml` name the
lists to download. The defaults deny adult content and computer gaming:

| `name` | Category | Source | Licence | Size |
| --- | --- | --- | --- | --- |
| `hagezi-nsfw` | adult content | HaGeZi "NSFW" list in RPZ format, `https://cdn.jsdelivr.net/gh/hagezi/dns-blocklists@latest/rpz/nsfw.txt` | GPL-3.0 | about 100,000 names |
| `ut1-games` | computer gaming | UT1 (Université Toulouse Capitole) "games" category, through its daily-synced GitHub mirror `olbat/ut1-blacklists`, `https://raw.githubusercontent.com/olbat/ut1-blacklists/master/blacklists/games/domains`; the official download is <https://dsi.ut-capitole.fr/blacklists/> | CC BY-SA 4.0 | about 33,600 names |

Each `[[deny_list]]` needs every key:

- `name`: lowercase letters, digits, and hyphens;
- `category`: a description, shown by `xberg denylist status`;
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
python3 scripts/maintenance.py xberg denylist update
python3 scripts/maintenance.py xberg denylist status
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
30 4 * * * cd /path/to/litellm-stack && python3 scripts/maintenance.py xberg denylist update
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
[Environment variables](environment-variables.md#presidio-and-xberg).

## Manual deny entries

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
[`xberg policy apply`](#apply-a-policy-change).

## Allowlist mode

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

## Apply a policy change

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

The same `xberg policy` command serves both modes:

```sh
python3 scripts/maintenance.py xberg policy render   # rewrite the generated files
python3 scripts/maintenance.py xberg policy check    # fail when they differ from the source
python3 scripts/maintenance.py xberg policy apply    # render, then recreate the sandbox services
```

A plain `docker compose up -d` does not restart the sandbox services after a
configuration file changes, and they read it only at start, so use `apply`.
`python3 scripts/maintenance.py doctor` rejects hand-edited or stale generated
files.

### Switch modes

Change `mode` in `security/xberg-destinations.toml`, then apply it:

```sh
python3 scripts/maintenance.py xberg policy apply
```

Before switching back to denylist mode, run `xberg denylist update` if the
lists have not been downloaded.

### The healthcheck domain

The Xberg healthcheck resolves `XBERG_HEALTHCHECK_DOMAIN` (default
`docs.xberg.io`) through `xberg-dns`, so the name must resolve in the current
mode, and `doctor` checks it against the mode: in allowlist mode it must match
a `[[destination]]` entry (if you remove `docs.xberg.io`, set
`XBERG_HEALTHCHECK_DOMAIN` to a remaining destination), and in denylist mode no
`[[deny]]` entry may cover it. Otherwise the healthcheck fails. See [Edge and abuse protection](edge-and-abuse-protection.md#xberg-sandbox).
