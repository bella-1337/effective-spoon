<!-- human-version-of: docs/getting-started.md sha256: 6e9d7911806899235946b1e69615d0242b4ea605e7fe49932a425171c02942ee -->

# Getting started

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

[← Back to the README](../README.md#documentation). Run all commands from the repository root.

This guide takes you through a first deployment, from the environment file to
a verified, running stack. Install the
[prerequisites](../README.md#prerequisites) first, then follow steps 1–8 in
order.

!!! tip "Use the maintenance commands"
    Start, stop, and remove the stack with `./scripts/maintenance.py`, not
    plain `docker compose`:

    - `up` checks every profile and the safety rules before it starts
      anything.
    - `up`, `stop`, and `down` all load `.env` and, when it exists,
      `.env.optional`.
    - `stop` and `down` act on every profile, so no container of an optional
      profile is left behind.

!!! tip "No GPU host needed"
    The stack starts without any GPU. Without the remote GPU host, the Claude
    routers pick a model tier with LiteLLM's built-in scoring instead of the
    Strands Decider. Without the optional `bge-m3` profile, the development
    features that need BGE-M3 embeddings are switched off. You can
    [connect the GPU host later](#optional-connect-the-remote-gpu-host) and
    add [BGE-M3 on this host](bge-m3-on-host.md).

## 1. Configure the environment

Create the ignored local environment file from the versioned template:

```sh
cp .env.example .env
chmod 600 .env
```

Optional services live in `compose.optional.yml` and remain gated by Compose
profiles. Create their separate environment file only when you enable
LiteLLM Lens, Open WebUI, or the image-security monitor:

```sh
cp .env.optional.example .env.optional
chmod 600 .env.optional
```

Then fill in `.env`.

**Required:**

- `STACK_DOMAIN` and `DATA_SOVEREIGNTY_REGION`;
- every value that starts with `replace_with_`: the database, Grafana,
  SearXNG, Qdrant, and pgvector secrets, and `LITELLM_MASTER_KEY`.

To fill every `replace_with_` placeholder with a new random value at once:

```sh
python3 -c 'import pathlib, re, secrets; p = pathlib.Path(".env"); p.write_text(re.sub(r"replace_with_\w+", lambda m: secrets.token_urlsafe(32), p.read_text()))'
```

**Can stay empty:**

- the cloud model lists;
- `MODEL_EFFORT_VARIANTS` and the `CLAUDE_ROUTER_*` routers;
- `PII_ASSIST_*`;
- the three remote GPU host settings: `STRANDS_DECIDER_API_BASE`,
  `STRANDS_DECIDER_API_KEY`, and `GPU_HOST_CA_BUNDLE`;
- the two on-host BGE-M3 settings: `BGE_M3_API_BASE` and `BGE_M3_API_KEY`.

Review the operational defaults, then validate the result before startup:

```sh
docker compose config --quiet
```

Both files must be regular files: maintenance commands refuse symlinked
environment files. If a secrets manager renders them, copy its output into
place with `install -m 600 SOURCE .env`.

The [environment variable reference](environment-variables.md) has the
complete catalog: accepted formats, defaults, security classification,
rotation guidance, change impact, and operational practices.

!!! warning
    Do not commit `.env`, `.env.optional`, provider keys, database passwords,
    rendered Compose configuration, or TLS private keys.

The example `.test` names are reserved for testing.

### Data-sovereignty region and models

Choose the region first.

- `DATA_SOVEREIGNTY_REGION` (`eu` or `us`) is required, and every cloud model
  must stay inside it.
- The template configures no cloud model. Leave the provider lists empty to
  start with only the self-hosted models.
- To add models later, set `BEDROCK_MODELS`, `AZURE_OPENAI_DEPLOYMENTS`, or
  `VERTEX_MODELS` and their credentials. Then recreate `litellm-prod` and
  `litellm-dev`.
- The gateway refuses to start when a provider location falls outside the
  region.

See [Data sovereignty and regional models](data-sovereignty.md).

### Public hostnames and `STACK_DOMAIN`

No public hostname is hard-coded in the Compose files, scripts, or commands in
this documentation. Set the deployment's base domain once in `.env`:

```dotenv
STACK_DOMAIN=ai.corp.example
```

How the hostnames are built:

- Every public `*_HOST` variable in `.env` and `.env.optional` defaults to
  `<service>.${STACK_DOMAIN}` (for example
  `LITELLM_PROD_HOST=llm.${STACK_DOMAIN}`).
- Docker Compose and the maintenance scripts expand that reference
  identically.
- To use a hostname outside the convention, replace only that variable's value
  with a full hostname.
- Compose refuses to render when `STACK_DOMAIN` or a required hostname is
  empty, and `check game-day` rejects malformed rendered hostnames.

The commands below use shell variables instead of literal hostnames. Load the
resolved values into the current shell first (Python 3.11+, no other
dependencies):

```sh
eval "$(python3 scripts/maintenance.py env)"
echo "$LITELLM_PROD_HOST"
```

Use the same names in the certificate request and host resolution.

Corporate branding, virtual-key rotation, and key email notifications are
optional; see [Corporate branding and virtual-key management](branding-and-key-management.md).

## 2. Deliver TLS certificates

Set `TRAEFIK_TLS_CERT_FILE` and `TRAEFIK_TLS_KEY_FILE` to the host paths that
the on-prem certificate delivery process populates. The defaults are:

- `traefik/certs/litellm-stack.pem`;
- `traefik/certs/litellm-stack-key.pem`.

Requirements:

- The certificate must include the full required chain and cover every
  configured public hostname.
- The private key must match the certificate and be readable only by the
  deployment account and Docker daemon.

After certificate renewal, recreate Traefik so it loads the updated
bind-mounted files:

```sh
./scripts/maintenance.py up -d --force-recreate traefik
```

Confirm the delivered certificate before startup:

```sh
openssl x509 -in "${TRAEFIK_TLS_CERT_FILE:-traefik/certs/litellm-stack.pem}" \
  -noout -subject -issuer -dates -ext subjectAltName
```

### Local development fallback

Install `mkcert` using the package instructions for your operating system, then
run:

```sh
mkcert -install
mkdir -p traefik/certs
eval "$(python3 scripts/maintenance.py env)"
mkcert \
  -cert-file traefik/certs/litellm-stack.pem \
  -key-file traefik/certs/litellm-stack-key.pem \
  "$LITELLM_PROD_HOST" "$LITELLM_DEV_HOST" "$GRAFANA_HOST" \
  "$LENS_HOST" "$OPENWEBUI_HOST" "$DOCS_HOST"
```

The names come from `.env` and `.env.optional`, so the certificate always
matches the configured routes. `GRAFANA_HOST` is part of the default stack.
Some names are needed only for an optional profile:

- <span class="profile profile-lens">lens</span> `LENS_HOST` only for the `lens` profile;
- <span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span> `OPENWEBUI_HOST` only for the `openwebui` profile;
- <span class="profile profile-docs">docs</span> `DOCS_HOST` only for the `docs` profile.

`mkcert` creates a locally trusted CA and a private key. Its certificates are
for local/private use only: browsers on other devices will not trust them
unless that device explicitly trusts the local CA.

!!! warning
    Never publish the generated private key or the CA root key. Do not use the
    local fallback for the on-prem deployment.

## 3. Resolve the hostnames

For an on-prem deployment, create the internal DNS records listed in
[DNS entries](dns-entries.md) instead of editing host files.

For a stack running on this machine, generate the `/etc/hosts` line from the
configured names and append it:

```sh
eval "$(python3 scripts/maintenance.py env)"
printf '127.0.0.1 %s %s %s %s %s %s\n' \
  "$LITELLM_PROD_HOST" "$LITELLM_DEV_HOST" "$GRAFANA_HOST" \
  "$LENS_HOST" "$OPENWEBUI_HOST" "$DOCS_HOST" |
  sudo tee -a /etc/hosts
```

Other setups:

- On Windows, edit `C:\Windows\System32\drivers\etc\hosts` as Administrator
  and add the same names. Print them with the `printf` command above.
- For a remote Docker host, use that host's reachable private IP instead of
  `127.0.0.1`.

Keep the names identical to `.env` and the certificate SANs.

Check resolution before starting:

```sh
getent hosts "$LITELLM_PROD_HOST" 2>/dev/null || \
  dscacheutil -q host -a name "$LITELLM_PROD_HOST"
```

## 4. Fetch Grafana dashboards

Grafana is part of the default stack. The repository's fetch script downloads
maintained upstream dashboards into Grafana's provisioning tree: Traefik,
PostgreSQL, node, and LiteLLM's official dashboard. The stack's own LiteLLM
dashboards are already in `grafana/dashboards/`.

Run the script before the first start, and whenever you intentionally want to
refresh those upstream assets:

```sh
./scripts/maintenance.py generate dashboards
```

The script uses Python's HTTPS client with certificate verification, immutable
dashboard revisions or source commits, size limits, JSON validation, and
pinned SHA-256 checksums. Updating a dashboard therefore requires reviewing
the upstream change and updating both its immutable URL and expected
checksum.

## 5. Configure Prometheus metrics authentication

LiteLLM protects its metrics endpoint with the master key. Before you start
the stack, create the ignored file that Prometheus reads:

```sh
mkdir -p litellm/secrets
grep '^LITELLM_MASTER_KEY=' .env | cut -d= -f2- \
  > litellm/secrets/litellm-master-key
chmod 600 litellm/secrets/litellm-master-key
```

The one-shot `prometheus-secrets-init` service copies this host-private file
into a named volume, with ownership and mode readable by the non-root
Prometheus process.

Whenever `LITELLM_MASTER_KEY` changes, recreate this file and restart
`prometheus-secrets-init` and Prometheus:

```sh
./scripts/maintenance.py up -d --wait --force-recreate prometheus-secrets-init prometheus
```

## 6. Validate configuration

Check every Compose profile and the safety rules without starting any
containers:

```sh
./scripts/maintenance.py doctor
```

`up` runs the same checks before every start.

!!! warning
    To inspect the fully interpolated model, use `docker compose config`
    carefully: its output can contain resolved secrets. Do not paste or commit
    that output.

## 7. Start a profile

Both profiles run Xberg. By default Xberg may fetch any public HTTPS site
except the names on downloaded deny lists (adult content and computer
gaming). The lists are downloaded, not committed.

Download them before the first start:

```sh
python3 scripts/maintenance.py xberg denylist update
```

- Without the lists, Xberg's resolver does not start, and `maintenance.py up`
  refuses to start the `prod` or `dev` profile.
- The command needs outbound HTTPS from the host to `cdn.jsdelivr.net` and
  `raw.githubusercontent.com`.
- Refresh the lists regularly afterwards, for example from cron; see
  [Deny lists](xberg-egress-policy.md#deny-lists).
- To limit Xberg to listed sites instead, see
  [Allowlist mode](xberg-egress-policy.md#allowlist-mode).

Services without a profile are shared. Select the LiteLLM proxy with exactly
one of:

```sh
# Production LiteLLM config
./scripts/maintenance.py up --profile prod -d

# Development LiteLLM config, including detailed debug logging
./scripts/maintenance.py up --profile dev -d
```

`maintenance.py up` does two things:

1. It runs `doctor` first. `doctor` renders every profile and checks the
   safety contracts, including that the generated Xberg egress files match
   `security/xberg-destinations.toml`. When a check fails, it starts nothing.
2. It then runs `docker compose --profile ... up` with `.env` and, when
   present, `.env.optional`, passing every other option through. For
   example, `--wait` returns only once the services are healthy.

Both proxies can run together when needed. You add every optional profile
below the same way, with another `--profile`:

```sh
./scripts/maintenance.py up --profile prod --profile dev -d --wait
```

[Profile combinations](#profile-combinations) lists which combinations work.

Prometheus, Grafana, Loki, and Alloy are shared services and start with every
profile.

- Compose refuses to render until `GRAFANA_HOST`, `GRAFANA_ADMIN_PASSWORD`,
  `GRAFANA_SECURITY_SECRET_KEY`, and `GRAFANA_DATABASE_PASSWORD` are set in
  `.env`.
- The one-shot `grafana-db-init` service creates and updates the
  least-privilege `grafana_ro` database role.
- Alloy ships container logs to Loki. It also receives the gateways'
  OpenTelemetry spans and writes each one to Loki as a log line.

### Optional: LiteLLM Lens

<span class="profile profile-lens">lens</span>

LiteLLM Lens is optional as well. Enable it when you want AI agents to review
your own agents' traces, group recurring failures, and turn runs into
datasets, inside the LiteLLM dashboard. Lens has no published image yet, so
the first start builds it from a pinned upstream commit. That takes several
minutes:

```sh
./scripts/maintenance.py lens secrets
./scripts/maintenance.py up --profile prod --profile lens -d --build --wait
./scripts/maintenance.py lens status
```

`./scripts/maintenance.py lens secrets` fills these values, without rotating existing ones:

- the two gateway connection secrets in `.env`;
- the Lens administrator token and ClickHouse password in `.env.optional`.

Start Lens together with the gateways, or recreate the gateways after Lens is
healthy. A gateway that started without Lens keeps it disabled.

See [LiteLLM Lens](lens.md) for agent tracing keys, analysis models, data
protection, backups, and upgrades.

### Optional: Open WebUI

<span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span>

Open WebUI is a chat interface for people who do not use an API client. It
runs on the production gateway and tells LiteLLM who each signed-in person is.
Spend and customer budgets then name the person, not Open WebUI's shared key.

1. Create a virtual key for Open WebUI on the production gateway.
2. Fill the `OPENWEBUI_*` values in `.env.optional`.
3. Start it with the gateway:

   ```sh
   ./scripts/maintenance.py up --profile prod --profile openwebui -d --wait
   ```

Open WebUI creates the first administrator from `OPENWEBUI_ADMIN_EMAIL` and
then turns sign-up off. An administrator can turn it back on; new accounts
then wait for approval.

See [Open WebUI](open-webui.md) for sign-up, data protection, backups, and
upgrades.

### Optional: documentation site

<span class="profile profile-docs">docs</span>

To serve this documentation from the stack at `DOCS_HOST`
(`gateway-deployment-docs.${STACK_DOMAIN}` by default), start the `docs`
profile. It runs `zensical serve` on the checked-out revision, built into the
image. Export that revision first; the pages then name the commit they
describe:

```sh
export STACK_REPOSITORY_REVISION="$(git rev-parse HEAD)"
./scripts/maintenance.py up --profile docs -d --build --wait docs
```

The site has no sign-in. See
[Documentation site](documentation-site.md#serve-the-site-from-the-stack).

### Optional: demonstration data

<span class="profile profile-prod">prod</span>

Synthetic production dashboard data is opt-in. To seed it explicitly, activate
the `demo` profile together with production:

```sh
./scripts/maintenance.py up --profile prod --profile demo -d --wait
```

### What the profiles share

The production and development proxies use separate databases and config
files. PostgreSQL, Traefik, Prometheus, Grafana, Loki, Alloy, SearXNG,
Presidio, and exporters are shared. Lens is shared only when its optional
profile is enabled.

### Profile combinations

`prod` and `dev` are the two gateways. Every other profile adds services to
them. The shared core (PostgreSQL, Traefik, Prometheus, Grafana, Loki, Alloy,
SearXNG, Presidio, and Xberg) starts with any profile.

How this was tested, on Docker Desktop for macOS with Compose 2.31:

- each combination below was started with
  `./scripts/maintenance.py up ... -d --wait`;
- its gateways were checked over HTTPS;
- it was removed with `./scripts/maintenance.py down`;
- all 1,023 combinations were also rendered with `docker compose config`.

| Profiles | Result |
| --- | --- |
| `prod` | ✅ Works |
| `dev` | ✅ Works |
| `prod` + `dev` | ✅ Works |
| `prod` + `demo` | ✅ Works |
| `prod` or `dev` + `lens` | ✅ Works |
| `prod` + `semantic-cache` | ✅ Works |
| `prod` + `docs` | ✅ Works |
| `lens`, `semantic-cache`, `docs`, or `security` alone | ✅ Works. It starts that profile's services and the shared core, with no gateway. |
| `demo` without `prod` | ❌ Not supported. Compose refuses, because the demo-data job seeds `litellm-prod`. |
| `vector-store` without `dev` | ❌ Not supported. Compose refuses, because `litellm-pgvector` embeds through `litellm-dev`. Running the vector store beside `prod` alone is part of its production promotion (`D2P-009`). |
| `bge-m3`, with `dev` | ⚠️ Needs Linux with an NVIDIA GPU and the NVIDIA Container Toolkit. Not tested; its image has no build for Apple silicon Macs. Its preflight refuses to start unless `BGE_M3_API_BASE=http://bge-m3:8080/v1`. See [On-host BGE-M3](bge-m3-on-host.md). |
| Every profile except `bge-m3` | ⚠️ Renders, but was not started in the test. It needs up to nine Docker networks, and the test host's Docker had run out of network address pools (see below). |

Things to know when you combine profiles:

- Right after `up --wait` returns, Traefik can answer `404` for a few seconds,
  until it has read the new containers' routes.
- Each copy of the stack creates up to ten Docker networks. Docker's default
  address pools hold about 30. On a host with many other Compose projects,
  `up` can fail with `all predefined address pools have been fully
  subnetted`. Remove networks you no longer need, or add
  `default-address-pools` to the Docker daemon configuration.
- A second copy of the stack on the same Docker host needs:
    - its own `COMPOSE_PROJECT_NAME`;
    - its own `XBERG_SANDBOX_SUBNET` and `XBERG_DNS_IP`;
    - other host ports for Traefik, because `docker-compose.yml` publishes
      80 and 443.

## 8. Verify the stack

Check container state and recent logs:

```sh
./scripts/maintenance.py status
docker compose --profile prod logs --tail=100
```

Replace `prod` with `dev` when that is the selected profile. Then verify the
HTTPS routes using the configured hostnames:

```sh
eval "$(python3 scripts/maintenance.py env)"
curl --fail --show-error --silent "https://$LITELLM_PROD_HOST/health/liveliness"
curl --fail --show-error --silent "https://$GRAFANA_HOST/api/health"
# Optional lens profile only:
curl --fail --show-error --silent "https://$LENS_HOST/health/ready"
# Optional openwebui profile only:
curl --fail --show-error --silent "https://$OPENWEBUI_HOST/health"
# Optional docs profile only:
curl --fail --show-error --silent --output /dev/null "https://$DOCS_HOST/"
# SearXNG is internal-only; Traefik must not route it (expect 404).
curl --silent --output /dev/null --write-out '%{http_code}\n' \
  -H "Host: search.$STACK_DOMAIN" "https://$LITELLM_PROD_HOST/"
```

### If curl does not trust the certificate

If command-line `curl` does not use the operating system trust store, point it
at the `mkcert` root certificate:

```sh
curl --cacert "$(mkcert -CAROOT)/rootCA.pem" \
  --fail --show-error --silent \
  "https://$LITELLM_PROD_HOST/health/liveliness"
```

!!! warning
    Do not use `curl -k` as a permanent workaround; it disables certificate
    verification.

### Open the dashboards

1. Open `https://$GRAFANA_HOST`.
2. Sign in as `admin` with `GRAFANA_ADMIN_PASSWORD` from `.env`.
3. Open the LiteLLM dashboards.

## Optional: connect the remote GPU host

The remote GPU host runs one model: the **Strands Decider v2 E4B**, which
decides which tier each Claude router request belongs to.

Deploy it with the [GPU host guide](../gpu-host/README.md), then connect this
stack as below. **BGE-M3**, which creates embeddings for the development
profile's semantic cache, vector store, MCP tool filter, and Xberg indexing,
runs on this host instead, in the [`bge-m3` profile](bge-m3-on-host.md).

### Trust the remote GPU host

The GPU host's TLS certificate comes from its own mkcert CA.

1. Copy its public `gpu-host/state/mkcert/rootCA.pem` to this host. Never copy
   `rootCA-key.pem`.
2. Build the bundle that `GPU_HOST_CA_BUNDLE` mounts into both LiteLLM
   containers:

   ```sh
   ./scripts/maintenance.py generate gpu-ca-bundle --root-ca /path/to/rootCA.pem
   ```

3. Set the three settings in `.env`, using the values `gpu-host/deploy.py`
   prints:

   ```dotenv
   STRANDS_DECIDER_API_BASE=https://decider.${STACK_DOMAIN}:8443
   STRANDS_DECIDER_API_KEY=<DECIDER_API_KEY from the GPU host>
   GPU_HOST_CA_BUNDLE=./traefik/certs/gpu-host-ca-bundle.pem
   ```

4. Create a DNS record for the name in `STRANDS_DECIDER_API_BASE` that points
   at the GPU host's private IP. The LiteLLM containers resolve names through
   DNS; this host's `/etc/hosts` is not visible inside them.
5. Recreate the gateways:

   ```sh
   ./scripts/maintenance.py up --profile prod --profile dev -d --wait --force-recreate litellm-prod litellm-dev
   ```

Each gateway's log reports the result, for example
`Strands Decider: https://decider.ai.corp.example:8443; GPU host CA bundle: trusted`.

!!! note "Safety checks"
    A gateway refuses to start when `STRANDS_DECIDER_API_BASE` is set but
    `GPU_HOST_CA_BUNDLE` is empty or holds no certificates, when it is not an
    `https://` address, or when it is set without its key. A leftover
    `D3_DECISION_API_BASE` from the old D3-mini setup also stops the gateways;
    delete it and `D3_DECISION_API_KEY`. While the bundle is not in use, the
    gateways trust only the public certificate authorities in their image.

### Check the remote models

Check the Strands Decider through LiteLLM rather than calling the GPU host
directly. For the development profile with the `bge-m3` profile running, also
check that BGE-M3 returns a 1,024-dimension embedding:

```sh
eval "$(python3 scripts/maintenance.py env)"
LITELLM_MASTER_KEY="$(grep '^LITELLM_MASTER_KEY=' .env | cut -d= -f2-)"
curl --fail --silent "https://$LITELLM_DEV_HOST/v1/systemone" \
  -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model":"strands-decider","state":"Fix a local typo.","questions":{"tier":{"type":"choice","instructions":"Choose coding effort.","criteria":{"SIMPLE":"Local change","MEDIUM":"Bounded multi-step change","COMPLEX":"Cross-module change","REASONING":"High-risk reasoning"}}}}'
curl --fail --silent "https://$LITELLM_DEV_HOST/v1/embeddings" \
  -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model":"bge-m3","input":"embedding probe"}' |
  python3 -c 'import json, sys; print(len(json.load(sys.stdin)["data"][0]["embedding"]))'
```

## Stop, restart, and remove

```sh
# Stop every container of the stack without deleting anything
./scripts/maintenance.py stop

# Start the selected profiles again
./scripts/maintenance.py up --profile prod -d --wait

# Remove every container and network; named data volumes remain
./scripts/maintenance.py down
```

`stop` and `down` act on every profile, whichever ones you started.

!!! warning
    Use `./scripts/maintenance.py down --volumes` only when you intentionally
    want to delete PostgreSQL, Prometheus, Grafana, Loki, and Lens data. That
    operation is destructive.
