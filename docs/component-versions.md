# Component versions

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

[← Back to the README](../README.md#reference)

Every image the stack runs or builds, every model it loads, and the host
tools it needs, with the version in use, in one place. Every image is
pinned by digest in its Compose file or Dockerfile. This page lists the
readable tag; check the digest in the source file.

`./scripts/maintenance.py doctor` and `scripts/ci/validate.sh` fail when this
table is missing an image the stack uses, or still lists one it no longer uses.
Update the row in the same change that moves a tag. A digest-only update needs
no edit. Licences of the same components are in the
[third-party licence register](third-party-licences.md).

Profile `core` services run without a profile. Other profiles are described in
[Runtime profiles](../ARCHITECTURE.md#runtime-profiles).

## Edge and gateways

| Component | Version | Image | Used by (profile) |
| --- | --- | --- | --- |
| <span class="profile profile-prod">prod</span> LiteLLM (production, LTS) | `v1.108.35` | `ghcr.io/berriai/litellm` | `litellm-prod` (prod); `bge-m3-download` (bge-m3) |
| <span class="profile profile-dev">dev</span> LiteLLM (development, pre-release) | `v1.116.0-rc.1` | `ghcr.io/berriai/litellm` | `litellm-dev` (dev) |
| Traefik | `v3.7.19` | `traefik` | `traefik` (core) |
| Docker socket proxy | `v0.5.0` | `ghcr.io/tecnativa/docker-socket-proxy` | `traefik-docker-proxy`, `alloy-docker-proxy` (core); `image-security-docker-proxy` (security) |

## Guardrails, search, and extraction

| Component | Version | Image | Used by (profile) |
| --- | --- | --- | --- |
| Presidio analyzer, English, German, and French (local build) | `2.2.362-2` | `litellm-presidio-analyzer` | `presidio-analyzer` (core) |
| Presidio anonymizer | `2.2.362` | `mcr.microsoft.com/presidio-anonymizer` | `presidio-anonymizer` (core) |
| SearXNG | `2026.11.15-2d500cb6b` | `searxng/searxng` | `searxng` (core) |
| Xberg | `1.5.5-core` | `ghcr.io/xberg-io/xberg` | `xberg` (prod, dev); `openwebui-xberg` (openwebui) |
| BIND 9 (Xberg DNS) | `9.20-26.04_stable` | `ubuntu/bind9` | `xberg-dns` (prod, dev) |
| Squid (Xberg egress proxy) | `7.2-26.04_edge` | `ubuntu/squid` | `xberg-egress-proxy` (core) |

## Data stores

| Component | Version | Image | Used by (profile) |
| --- | --- | --- | --- |
| PostgreSQL 16 | `16.16-alpine3.24` | `postgres` | `postgres`, `postgres-init` (core); `pgvector-access-init`, `pgvector-migrate`, `litellm-demo-data-dev` (dev); `litellm-demo-data-prod` (demo) |
| <span class="profile profile-dev">dev</span> PostgreSQL 16 + pgvector | `0.8.7-pg16` | `pgvector/pgvector` | `vector-postgres` (`dev` profile) |
| PostgreSQL 17 | `17.12` | `postgres` | `grafana-db-init` (core); `lens-preflight` (lens); `openwebui-preflight`, `openwebui-db-init` (openwebui); `bge-m3-preflight` (bge-m3) |
| <span class="profile profile-dev">dev</span> LiteLLM pgvector connector (local build) | `5bd8f3ab1fa9129e758a2c4b17ba1c6f3047ba24` | `litellm-pgvector` | `litellm-pgvector` (dev) |
| <span class="profile profile-dev">dev</span> Qdrant | `v1.20.4` | `qdrant/qdrant` | `qdrant` (dev) |

## Observability

| Component | Version | Image | Used by (profile) |
| --- | --- | --- | --- |
| Prometheus | `v3.17.0` | `prom/prometheus` | `prometheus`, `prometheus-secrets-init` (core); `xberg-secrets-init` (prod, dev); `pgvector-secrets-init` (dev) |
| Grafana Alloy | `v1.23.0` | `grafana/alloy` | `alloy` (core) |
| Blackbox exporter | `v0.30.0` | `prom/blackbox-exporter` | `blackbox` (core) |
| Node exporter | `v1.12.1` | `prom/node-exporter` | `node-exporter` (core) |
| cAdvisor | `v0.55.1` | `gcr.io/cadvisor/cadvisor` | `cadvisor` (core) |
| PostgreSQL exporter | `v0.20.1` | `prometheuscommunity/postgres-exporter` | `postgres-exporter` (core); `pgvector-exporter` (dev) |
| Grafana | `13.3.1` | `grafana/grafana` | `grafana` (core) |
| Loki | `3.7.10` | `grafana/loki` | `loki` (core) |

## LiteLLM Lens

<span class="profile profile-lens">lens</span>

| Component | Version | Image | Used by (profile) |
| --- | --- | --- | --- |
| LiteLLM Lens (local build) | `1.108.0-rc.1` | `litellm-lens` | `lens` (lens) |
| ClickHouse | `26.11.20.21` | `clickhouse/clickhouse-server` | `lens-clickhouse` (lens) |

Lens publishes no release image yet. The stack builds the upstream
`deploy/runtime/Dockerfile` from the pinned release-candidate commit
`b2ac5f8a289c3f77f02b81d67ca1ee075bfead6d` (tag `v1.108.0-rc.1`). Its build
images are pinned by digest upstream; the runtime base is overridden with a
newer `cgr.dev/chainguard/wolfi-base` digest in `compose.optional.yml`. See
[LiteLLM Lens](lens.md#upgrade-lens).

## Open WebUI

<span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span>

| Component | Version | Image | Used by (profile) |
| --- | --- | --- | --- |
| Open WebUI | `v0.14.3` | `ghcr.io/open-webui/open-webui` | `openwebui` (openwebui) |

`openwebui-preflight` and `openwebui-db-init` use the PostgreSQL 17 image
listed under [Data stores](#data-stores). See
[Open WebUI](open-webui.md#upgrade-open-webui).

## On-host BGE-M3

<span class="profile profile-dev">dev</span> <span class="profile profile-bge-m3">bge-m3</span>

| Component | Version | Image | Used by (profile) |
| --- | --- | --- | --- |
| Text Embeddings Inference (CUDA) | `cuda-1.9.4` | `ghcr.io/huggingface/text-embeddings-inference` | `bge-m3` (bge-m3) |

The image selects kernels for the installed NVIDIA GPU at start-up.
`bge-m3-download` reuses the prod LiteLLM image for its Hugging Face client,
and `bge-m3-preflight` the `postgres:17.12` image listed under
[Data stores](#data-stores). See [On-host BGE-M3](dev/bge-m3-on-host.md).

## Agents

<span class="profile profile-dev">dev</span> <span class="profile profile-agents">agents</span>

| Component | Version | Image | Used by (profile) |
| --- | --- | --- | --- |
| Example weather agent (local build) | `0.1.0` | `litellm-weather-agent` | `weather-agent` (agents) |
| A2A Python SDK | `1.4.1` | Python package in `litellm-weather-agent` | `weather-agent` (agents) |

`agents/weather/requirements.txt` pins every package with its hashes; update
it from `requirements.in` with the command at the top of that file. See
[Agents](dev/agents.md).

## Shared web browser

<span class="profile profile-dev">dev</span> <span class="profile profile-browser">browser</span>

| Component | Version | Image | Used by (profile) |
| --- | --- | --- | --- |
| Web page reader (local build) | `0.1.0` | `litellm-browser` | `browser-mcp` (browser) |
| Obscura headless browser | `0.2.9` | Binary in `litellm-browser` | `browser-mcp` (browser) |
| MCP Python SDK | `2.4.1` | Python package in `litellm-browser` | `browser-mcp` (browser) |

See [Shared web browser](dev/browser.md#update-obscura) for updates.

## Image security

| Component | Version | Image | Used by (profile) |
| --- | --- | --- | --- |
| <span class="profile profile-security">security</span> Image-security monitor (local build) | `0.1.0` | `litellm-image-security-monitor` | `image-security-monitor` (security) |
| Trivy | `0.76.2` | `aquasec/trivy` | Copied into the monitor image; host-mode scans |
| <span class="profile profile-security">security</span> Docker CLI and buildx | `29.9.3-cli` | `docker` | Copied into the monitor image |

## Documentation site

<span class="profile profile-docs">docs</span>

| Component | Version | Image | Used by (profile) |
| --- | --- | --- | --- |
| Documentation site (local build, every version) | `0.2.1` | `litellm-stack-docs` | `docs` (docs), built on the uv image listed under [Build base images](#build-base-images) with the Zensical toolchain pinned in each version's `docs-site/requirements.txt` |

## Build base images

| Component | Version | Image | Used by (profile) |
| --- | --- | --- | --- |
| Python | `3.11-slim-bookworm` | `python` | Base of `pgvector/Dockerfile`, `agents/weather/Dockerfile`, `browser/Dockerfile`, and `gpu-host/decider/Dockerfile` |
| <span class="profile profile-dev">dev</span> <span class="profile profile-browser">browser</span> Obscura | `0.2.9` | `h4ckf0r0day/obscura` | Its `obscura` binary is copied into `browser/Dockerfile` |
| Presidio analyzer (upstream) | `2.2.362` | `mcr.microsoft.com/presidio-analyzer` | Base of `presidio/Dockerfile` |
| uv with Python 3.13 | `0.9.30-python3.13-bookworm-slim` | `ghcr.io/astral-sh/uv` | Base of `security/image-monitor.Dockerfile` and `docs-site/Dockerfile` |

## Remote GPU host

Deployed separately with [`gpu-host/`](../gpu-host/README.md).

| Component | Version | Image | Used by (profile) |
| --- | --- | --- | --- |
| Strands Decider server (local build, CUDA 13.0 PyTorch) | `0.4.0` | `gpu-models/strands-decider` | `decider`, `decider-download` |
| nginx (unprivileged) | `1.31.7-alpine` | `docker.io/nginxinc/nginx-unprivileged` | `tls` |

The Decider image is built on the GPU host from `gpu-host/decider/Dockerfile`
with the hash-locked packages in `gpu-host/decider/requirements.txt`; upstream
publishes no image.

## Models

| Model | Revision | Loaded by |
| --- | --- | --- |
| `StrandsAgents/strands-decider-E4B-gemma4-v2-2611` | `DECIDER_MODEL_REVISION` in `gpu-host/.env`, a 40-character commit chosen by the operator | `decider` on the remote GPU host |
| <span class="profile profile-dev">dev</span> <span class="profile profile-bge-m3">bge-m3</span> `BAAI/bge-m3` | `5617a9f61b028005a4858fdac845db406aefb181` (`x-bge-m3-model-dir` in `compose.optional.yml`) | `bge-m3` (bge-m3 profile) |
| `spacy/en_core_web_lg` | Bundled in Presidio analyzer `2.2.362` | `presidio-analyzer` |
| `spacy/de_core_news_lg` | `3.8.0` (`presidio/spacy-models.txt`) | `presidio-analyzer` |
| `spacy/fr_core_news_lg` | `3.8.0` (`presidio/spacy-models.txt`) | `presidio-analyzer` |
| `pii-assist` model (your vLLM server, outside the stack) | As served under `PII_ASSIST_VLLM_MODEL` (default `gemma4`); the revision is pinned by the operator | `pii-assist` model of both gateways, when `PII_ASSIST_API_BASE` is set |

## Host tools

| Tool | Version | Needed for |
| --- | --- | --- |
| Docker Engine on Linux, with Compose v2 | Compose `v2.20.0` or newer | Running the stack |
| Python | `3.11` or newer | `scripts/ci/validate.sh` and the maintenance scripts |
| uv | See [Maintenance runtime](maintenance-runtime.md) | Maintenance scripts with pinned dependencies |
| mkcert | Any current release | Local TLS certificates only |
| Graphviz | Any current release with `dot -Tjson` | Building the diagrams of releases tagged before the site drew them with Mermaid; CI installs it for the versioned documentation build |
