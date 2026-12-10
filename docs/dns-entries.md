# DNS entries

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

[← Back to the README](../README.md#documentation). Run all commands from the repository root.

An on-prem deployment needs internal DNS records for the stack's public
hostnames and for the remote GPU host. This page lists every record, which
profile needs it, and how to generate and check the records from the
configured names. Create the records before the first start, together with
the TLS certificate, which must cover the same names (see
[Getting started](getting-started.md#2-deliver-tls-certificates)).

No hostname is hard-coded. Each public name is a `*_HOST` variable in `.env`
or `.env.optional` and defaults to `<service>.${STACK_DOMAIN}`. Use the
resolved values, never the defaults shown below, in the DNS records and the
certificate SANs:

```sh
eval "$(python3 scripts/maintenance.py env)"
env | grep -E '^(STACK_DOMAIN|[A-Z_]+_HOST)=' | sort
```

## Records for the stack host

Every public name points at the private IP of the Docker host that runs
Traefik. Traefik listens on ports 80 and 443, redirects HTTP to HTTPS, and
routes each request to its service by hostname, so all names share the one
address. Use an `A` record for each name, or a `CNAME` to the host's own
name.

| Variable | Default name | Needed for | Used by |
| --- | --- | --- | --- |
| <span class="profile profile-prod">prod</span> `LITELLM_PROD_HOST` | `llm.${STACK_DOMAIN}` | `prod` profile | API clients and the production admin UI; also the image URL in LiteLLM emails (`EMAIL_LOGO_URL`) |
| <span class="profile profile-dev">dev</span> `LITELLM_DEV_HOST` | `llm-dev.${STACK_DOMAIN}` | `dev` profile | API clients and the development admin UI |
| `GRAFANA_HOST` | `grafana.${STACK_DOMAIN}` | Always (core stack) | Operators using Grafana |
| <span class="profile profile-lens">lens</span> `LENS_HOST` | `lens.${STACK_DOMAIN}` | `lens` profile | Users of LiteLLM Lens |
| <span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span> `OPENWEBUI_HOST` | `chat.${STACK_DOMAIN}` | `openwebui` profile | People chatting through Open WebUI |
| <span class="profile profile-docs">docs</span> `DOCS_HOST` | `gateway-deployment-docs.${STACK_DOMAIN}` | `docs` profile | Readers of the deployment's documentation site |

The `prod`, `dev`, and `GRAFANA_HOST` variables are required in `.env`:
Compose refuses to render without them. The others are set in `.env.optional`
and matter only when their profile runs; you may still create their records
ahead of time. Publish the records only in the internal DNS
zone that the stack's clients use. The documentation site has no sign-in, so
keep `DOCS_HOST` on the private network; see
[Serve the site from the stack](documentation-site.md#serve-the-site-from-the-stack).

## Records for the remote GPU host

The Strands Decider runs on a separate GPU host
([GPU host guide](../gpu-host/README.md)). Its name comes from
`gpu-host/.env` and must match the name in the gateway's `.env`:

| GPU host variable | Example | Gateway variable that uses it | Port |
| --- | --- | --- | --- |
| `DECIDER_SERVER_NAME` | `decider.example.test` | `STRANDS_DECIDER_API_BASE` (`https://decider.${STACK_DOMAIN}:8443`) | `DECIDER_PUBLIC_PORT`, default `8443` |

Point the name at the GPU host's private IP. These records must be in DNS:
the LiteLLM containers resolve names through DNS, and entries in the stack
host's `/etc/hosts` are not visible inside them. The GPU host's certificate,
issued by its own mkcert CA, covers the same name, and the gateway trusts it
through `GPU_HOST_CA_BUNDLE`
([Trust the remote GPU host](getting-started.md#trust-the-remote-gpu-host)).

BGE-M3 runs on the stack host in the optional `bge-m3` profile:
`BGE_M3_API_BASE` is `http://bge-m3:8080/v1`, a container name, and needs no
DNS record; see [On-host BGE-M3](bge-m3-on-host.md). Without the GPU host,
leave `STRANDS_DECIDER_API_BASE` empty and create no record.

## Names that need no record

- **Container names**, such as `litellm-prod`, `postgres`, `alloy`, or
  `bge-m3`, resolve through Docker's embedded DNS on the stack's own
  networks.
- **`host.docker.internal`** is mapped by `extra_hosts: host-gateway` in both
  gateway services, so they can reach a model server on the Docker host, such
  as the vLLM server for `PII_ASSIST_API_BASE`.
- **The Xberg sandbox** has its own resolver, `xberg-dns`. In the default
  denylist mode it forwards every name except the denied ones, which it
  answers with `NXDOMAIN`; in allowlist mode it answers only for the listed
  destinations. Xberg and its egress proxy both use it; see
  [Xberg sandbox](edge-and-abuse-protection.md#xberg-sandbox).

Every other name the containers look up, such as the cloud provider endpoints
of the models in `.env`, goes to the Docker host's resolvers. The stack host's
DNS must therefore resolve those provider names as well as the internal zone.

## Generate the records

Print zone-file lines for the stack host from the configured names. Replace
`STACK_IP` with the Docker host's private IP and drop the lines of profiles
you do not run:

```sh
eval "$(python3 scripts/maintenance.py env)"
STACK_IP=10.0.0.10   # the stack host's private IP
for name in "$LITELLM_PROD_HOST" "$LITELLM_DEV_HOST" "$GRAFANA_HOST" \
  "$LENS_HOST" "$OPENWEBUI_HOST" "$DOCS_HOST"; do
  printf '%s. IN A %s\n' "$name" "$STACK_IP"
done
```

Add the GPU host's name with the GPU host's IP in the same way. On a
single workstation without internal DNS, use `/etc/hosts` instead, as in
[Resolve the hostnames](getting-started.md#3-resolve-the-hostnames); that
works for the stack's own names but not for the GPU host's name, which the
containers must resolve through DNS.

## Check the records

From a client machine, every stack name must resolve to the stack host:

```sh
eval "$(python3 scripts/maintenance.py env)"
for name in "$LITELLM_PROD_HOST" "$LITELLM_DEV_HOST" "$GRAFANA_HOST"; do
  getent hosts "$name" 2>/dev/null || dscacheutil -q host -a name "$name"
done
```

From inside a gateway container, the GPU host's name must resolve to the GPU
host (replace the example name with `DECIDER_SERVER_NAME`):

```sh
docker compose exec -T litellm-prod python3 -c \
  'import socket, sys; print(socket.gethostbyname(sys.argv[1]))' decider.example.test
```

Then confirm that the certificate covers the same names:

```sh
openssl x509 -in "${TRAEFIK_TLS_CERT_FILE:-traefik/certs/litellm-stack.pem}" \
  -noout -ext subjectAltName
```

After a hostname changes, update the DNS record, the certificate, and the
`*_HOST` variable together, then recreate Traefik and the services whose
routes changed (`docker compose up -d --force-recreate traefik <service>`).
