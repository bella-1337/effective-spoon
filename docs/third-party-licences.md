# Third-party licence register

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

This register is the authoritative licence record for the LiteLLM stack. It
covers every container image the stack runs or builds, the model weights it
loads, the data lists it downloads at runtime, and the Python packages the
repository itself installs. Generated SBOMs
(see [Generate SBOMs and licence evidence](image-security.md#generate-sboms-and-licence-evidence)) are
supporting evidence; they cannot replace this register because scanners do not
detect the licence of most single-binary applications (for example Grafana,
Loki, Traefik, Qdrant, and ClickHouse).

`./scripts/maintenance.py doctor` and `scripts/ci/validate.sh` fail when a
Compose image, Dockerfile base image, auxiliary deployment image, or pinned
model revision is missing from this register, or when a listed image is no
longer used. Digest-only updates do not require an edit; a tag change does.
The same tag change also updates the
[component versions](component-versions.md) table.

## Usage basis

All statements below assume the current deployment model. Re-review the
register before any of these assumptions changes.

- The stack is self-hosted on the organisation's own Linux hosts with Docker
  Engine and the Docker CLI/Compose plugin.
- It is used only internally by the organisation. No paid or unpaid service is
  offered to external customers or other third parties.
- Container images are run unmodified as published. Only configuration files
  are mounted. The four local images are built from pinned upstream sources and
  are not distributed outside the organisation.
- No software or image from this stack is redistributed. A release bundle
  contains only this repository's own files.

Under these assumptions, no component requires a paid licence, a licence key,
or the display of licence notices in a user interface. Copyleft obligations
(GPL, AGPL) are triggered by distribution or, for AGPL, by modifying the
program and offering it to users over a network; neither applies today.

Licence categories: **permissive** (MIT, Apache-2.0, BSD, PostgreSQL, PSF),
**weak copyleft** (MPL-2.0, LGPL), **strong copyleft** (GPL, AGPL), and
**source-available** (licences that are not OSI open source).

## Runtime images

| Image | Services (profile) | Licence | Category | Obligations and notes |
| --- | --- | --- | --- | --- |
| <span class="profile profile-prod">prod</span> `ghcr.io/berriai/litellm:v1.108.35` | `litellm-prod` (prod); `bge-m3-download` (bge-m3) | MIT; `enterprise/` code under the BerriAI commercial licence | Permissive, with commercial add-ons | No key is configured. SSO beyond 5 users, audit logs, key rotation, team/key policy attachment, secret managers, IP allow-lists, organisations, and `DOCS_*`/`EMAIL_*` branding need a LiteLLM Enterprise licence. `store_audit_logs: true` writes nothing without a licence. |
| <span class="profile profile-dev">dev</span> `ghcr.io/berriai/litellm:v1.116.0-rc.1` | `litellm-dev` (dev; pre-release) | Same as above | Permissive, with commercial add-ons | Same as above. |
| <span class="profile profile-dev">dev</span> <span class="profile profile-agents">agents</span> `litellm-weather-agent:0.1.0` | `weather-agent` (agents) | Repository code under MIT, built on the Python base below. Apache-2.0: `a2a-sdk`, `openai`, `google-api-core`, `google-auth`, `googleapis-common-protos`, `proto-plus`, `opentelemetry-api`, `requests`. BSD-3-Clause: `httpx`, `httpcore`, `starlette`, `sse-starlette`, `uvicorn`, `protobuf`, `click`, `idna`, `pycparser`. MIT: `pydantic`, `pydantic-core`, `anyio`, `jiter`, `json-rpc`, `urllib3`, and others. `certifi`: MPL-2.0. The rest: ISC, BSD-2-Clause, MIT-0, PSF-2.0, or dual Apache-2.0/BSD or MIT/Apache-2.0 | Permissive, one weak copyleft (`certifi`) | Local build of `agents/weather/Dockerfile`; every package in `agents/weather/requirements.txt` is installed with `--require-hashes`. MPL-2.0 needs only that changes to `certifi`'s own files be shared; the image uses it unmodified. The image carries OCI source, revision, and licence labels. |
| <span class="profile profile-dev">dev</span> <span class="profile profile-browser">browser</span> `litellm-browser:0.1.0` | `browser-mcp` (browser) | Repository code under MIT, built on the Python base below, with the `obscura` binary (Apache-2.0; it embeds V8, BSD-3-Clause, and Rust crates under their own licences). Python packages: MIT (`mcp`, `pydantic`, `anyio`, `PyJWT`, and others), BSD-3-Clause (`starlette`, `sse-starlette`, `uvicorn`, `httpx2`, `click`, `idna`), Apache-2.0 (`opentelemetry-api`, `python-multipart`), PSF-2.0 (`typing-extensions`), or dual Apache-2.0/BSD | Permissive | Local build of `browser/Dockerfile`; every package in `browser/requirements.txt` is installed with `--require-hashes`. The image carries OCI source, revision, and licence labels. |
| <span class="profile profile-dev">dev</span> `litellm-pgvector:5bd8f3ab1fa9129e758a2c4b17ba1c6f3047ba24` | `litellm-pgvector` (dev) | MIT (`BerriAI/litellm-pgvector`), built on the Python base below | Permissive | Local build from upstream commit `5bd8f3ab`; the image carries OCI source, revision, and licence labels. |
| <span class="profile profile-lens">lens</span> `litellm-lens:1.108.0-rc.1` | `lens` (lens) | MIT (`BerriAI/lens`; no `enterprise/` directory exists at the pinned commit), built on `cgr.dev/chainguard/wolfi-base` with Node.js (MIT) and Python 3.13 (PSF-2.0); bundled npm packages and Rust crates under their own licences | Permissive | Local build of upstream release-candidate commit `b2ac5f8a289c3f77f02b81d67ca1ee075bfead6d` (tag `v1.108.0-rc.1`) with the upstream `deploy/runtime/Dockerfile`, because Lens publishes no image yet; the image carries OCI source, revision, and licence labels. Investigations send selected trace content to the configured analysis model; see [LiteLLM Lens](lens.md#data-protection). |
| <span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span> `ghcr.io/open-webui/open-webui:v0.14.3` | `openwebui` (openwebui) | Open WebUI License: BSD-3-Clause with an added branding clause; Python and npm packages under their own licences; bundled models `sentence-transformers/all-MiniLM-L6-v2` and `TaylorAI/bge-micro-v2` (Apache-2.0 and MIT) and `Systran/faster-whisper-base` (MIT) | Source-available | The branding clause forbids removing or altering the "Open WebUI" name and logo in a deployment with more than 50 end users in any 30-day period, unless the copyright holder gave written permission or an enterprise licence allows it. The stack adds only a name through Open WebUI's own `WEBUI_NAME`, which Open WebUI suffixes with "(Open WebUI)", and keeps its logo and favicon; a contract rejects mounts over its built-in images. Pinned by digest; `OFFLINE_MODE` keeps it from downloading models or checking for updates. See [Open WebUI](open-webui.md#licence). |
| <span class="profile profile-dev">dev</span> <span class="profile profile-bge-m3">bge-m3</span> `ghcr.io/huggingface/text-embeddings-inference:cuda-1.9.4` | `bge-m3` (bge-m3) | Text Embeddings Inference: Apache-2.0; bundles NVIDIA CUDA runtime libraries under the NVIDIA CUDA EULA | Permissive, with proprietary redistributable runtime | Using the bundled CUDA libraries is permitted without a fee. Re-review before redistributing the image. Pinned by digest. `bge-m3-download` fetches the weights with the pinned prod LiteLLM image listed above. |
| <span class="profile profile-docs">docs</span> `litellm-stack-docs:0.2.1` | `docs` (docs) | Repository documentation and code under MIT; the built site contains the Zensical theme and Mermaid.js output listed under [documentation toolchain](#documentation-toolchain); uv (MIT OR Apache-2.0), Python (PSF-2.0), and Debian packages under their own licences | Permissive base, mixed OS packages | Local build of `docs-site/Dockerfile`: the versioned site of every release plus the build context as `dev`, served by the Python standard library. The toolchains, Git, and Graphviz stay in the build stage. |
| <span class="profile profile-security">security</span> `litellm-image-security-monitor:0.1.0` | `image-security-monitor` (security) | Repository code under MIT plus Trivy (Apache-2.0), Docker CLI and buildx (Apache-2.0), uv (MIT OR Apache-2.0) | Permissive | Local build. |
| <span class="profile profile-lens">lens</span> `clickhouse/clickhouse-server:26.11.20.21` | `lens-clickhouse` (lens) | Apache-2.0 | Permissive | The latest patch of the 26.9 series that Lens pins (26.9.6.6) at its release-candidate commit. |
| `postgres:17.12` | `grafana-db-init` (core); `lens-preflight` (lens); `openwebui-preflight`, `openwebui-db-init` (openwebui); `bge-m3-preflight` (bge-m3) | PostgreSQL Licence | Permissive | None. |
| `postgres:16.16-alpine3.24` | `postgres`, `postgres-init` (core); `pgvector-access-init`, `pgvector-migrate`, `litellm-demo-data-dev` (dev); `litellm-demo-data-prod` (demo) | PostgreSQL Licence | Permissive | None. |
| <span class="profile profile-dev">dev</span> `pgvector/pgvector:0.8.7-pg16` | `vector-postgres` (`dev` profile) | PostgreSQL Licence | Permissive | None. |
| `grafana/grafana:13.3.1` | `grafana` (core) | AGPL-3.0 | Strong copyleft | Unmodified internal use creates no obligation. Do not patch Grafana source and expose it to external users without legal review. |
| `grafana/loki:3.7.10` | `loki` (core) | AGPL-3.0 | Strong copyleft | Same as Grafana. |
| `grafana/alloy:v1.23.0` | `alloy` (core) | Apache-2.0 | Permissive | None. |
| `prom/prometheus:v3.17.0` | `prometheus`, `prometheus-secrets-init` (core); `xberg-secrets-init` (prod, dev); `pgvector-secrets-init` (dev) | Apache-2.0 | Permissive | None. |
| `prom/node-exporter:v1.12.1` | `node-exporter` (core) | Apache-2.0 | Permissive | None. |
| `prom/blackbox-exporter:v0.30.0` | `blackbox` (core) | Apache-2.0 | Permissive | None. |
| `prometheuscommunity/postgres-exporter:v0.20.1` | `postgres-exporter` (core); `pgvector-exporter` (dev) | Apache-2.0 | Permissive | None. |
| `gcr.io/cadvisor/cadvisor:v0.55.1` | `cadvisor` (core) | Apache-2.0 | Permissive | None. |
| `ghcr.io/tecnativa/docker-socket-proxy:v0.5.0` | `traefik-docker-proxy`, `alloy-docker-proxy` (core); `image-security-docker-proxy` (security) | Apache-2.0; bundles HAProxy (GPL-2.0-or-later) | Permissive, with GPL component | Unmodified internal use creates no GPL obligation. |
| `traefik:v3.7.19` | `traefik` (core) | MIT | Permissive | None. |
| `litellm-presidio-analyzer:2.2.362-2` | `presidio-analyzer` (core) | Presidio: MIT; spaCy `en_core_web_lg` and `de_core_news_lg`: MIT; `fr_core_news_lg`: LGPL-LR (see [models](#models)) | Mixed: permissive, with a weak-copyleft linguistic resource | Local build of `presidio/Dockerfile`: the upstream analyzer plus the pinned German and French spaCy pipelines, with the upstream `certifi` (MPL-2.0) upgraded to the fixed version in `presidio/python-pins.txt`. LGPL-LR obligations (provide the model and its source data licence terms, allow modification) apply only if the image is distributed outside the organisation. |
| `mcr.microsoft.com/presidio-anonymizer:2.2.362` | `presidio-anonymizer` (core) | MIT | Permissive | None. |
| `searxng/searxng:2026.11.15-2d500cb6b` | `searxng` (core) | AGPL-3.0 | Strong copyleft | Unmodified internal use creates no AGPL obligation. The licence grants no right to use the queried search engines; see [external services](#external-services-and-terms) and [Search-engine terms of use](search-extraction-and-caching.md#search-engine-terms-of-use). |
| `ghcr.io/xberg-io/xberg:1.5.5-core` | `xberg` (prod, dev) | MIT | Permissive | None. |
| `ubuntu/bind9:9.20-26.04_stable` | `xberg-dns` (prod, dev) | BIND 9: MPL-2.0; Ubuntu base packages under their own licences | Weak copyleft | Unmodified internal use creates no MPL obligation. |
| `ubuntu/squid:7.2-26.04_edge` | `xberg-egress-proxy` (core) | Squid: GPL-2.0-or-later; Ubuntu base packages under their own licences | Strong copyleft | Unmodified internal use creates no GPL obligation. The `edge` track is not a long-term-support channel; this is a support concern, not a licence one. |
| <span class="profile profile-dev">dev</span> `qdrant/qdrant:v1.20.4` | `qdrant` (dev) | Apache-2.0 | Permissive | None. |

## Build and auxiliary images

These images are not Compose services but are executed or embedded when the
stack is built, scanned, or extended.

| Image | Used by | Licence | Category | Obligations and notes |
| --- | --- | --- | --- | --- |
| `python:3.11-slim-bookworm` | Base of `pgvector/Dockerfile`, `agents/weather/Dockerfile`, `browser/Dockerfile`, and `gpu-host/decider/Dockerfile` | Python: PSF-2.0; Debian packages under their own licences | Permissive base, mixed OS packages | None for internal use. |
| <span class="profile profile-dev">dev</span> <span class="profile profile-browser">browser</span> `h4ckf0r0day/obscura:0.2.9` | Its binary is copied into `browser/Dockerfile` | Apache-2.0 | Permissive | Pinned by digest; the project publishes no image signatures. |
| `mcr.microsoft.com/presidio-analyzer:2.2.362` | Base of `presidio/Dockerfile` | MIT; includes the spaCy `en_core_web_lg` model (see [models](#models)) | Permissive | None. |
| <span class="profile profile-security">security</span> <span class="profile profile-docs">docs</span> `ghcr.io/astral-sh/uv:0.9.30-python3.13-bookworm-slim` | Base of `security/image-monitor.Dockerfile` and `docs-site/Dockerfile` | uv: MIT OR Apache-2.0; Python: PSF-2.0; Debian packages under their own licences | Permissive base, mixed OS packages | None for internal use. |
| <span class="profile profile-security">security</span> `docker:29.9.3-cli` | Docker CLI and buildx copied into `security/image-monitor.Dockerfile` | Apache-2.0 | Permissive | None. |
| `aquasec/trivy:0.76.2` | Trivy copied into the monitor image; also run directly by host-mode scans | Apache-2.0 | Permissive | Trivy vulnerability and Java databases are downloaded at scan time under Aqua's database terms; internal use is permitted. |
| `gpu-models/strands-decider:0.4.0` | `gpu-host/compose.yml` (`decider`, `decider-download`, remote GPU host); built from `gpu-host/decider/Dockerfile` | strands-decider 0.4.0: Apache-2.0; PyTorch (BSD-3-Clause), Transformers and PEFT (Apache-2.0), flash-linear-attention (MIT), and other Python packages under their own licences, installed from the hash-locked `gpu-host/decider/requirements.txt`; NVIDIA CUDA 13.0 runtime wheels (`nvidia-*`, `cuda-toolkit`) under the NVIDIA CUDA EULA | Permissive, with proprietary redistributable runtime | Using the CUDA libraries is permitted without a fee. Re-review before redistributing the image. Built on the GPU host; upstream publishes no image. |
| <span class="profile profile-lens">lens</span> `cgr.dev/chainguard/wolfi-base` and `node:24` (build digests pinned upstream; runtime base digest overridden in `compose.optional.yml`) | Build and runtime bases of the upstream Lens `deploy/runtime/Dockerfile` at the pinned commit | Wolfi packages and Node.js under their own licences (Apache-2.0, MIT, and others) | Permissive bases, mixed OS packages | None for internal use. Not listed as rows the contracts check, because the Dockerfile is fetched from the pinned Lens commit rather than kept in this repository. |
| `docker.io/nginxinc/nginx-unprivileged:1.31.7-alpine` | `gpu-host/compose.yml` (`tls`, the Decider's TLS terminator and bearer-key check) | nginx: BSD-2-Clause; Alpine packages under their own licences | Permissive | None. |

## Models

Model weights are downloaded at runtime and are not part of any image SBOM.
Each model is pinned to an immutable revision.

| Model | Revision | Used by | Licence | Notes |
| --- | --- | --- | --- | --- |
| <span class="profile profile-dev">dev</span> <span class="profile profile-bge-m3">bge-m3</span> `BAAI/bge-m3` | `5617a9f61b028005a4858fdac845db406aefb181` | `compose.optional.yml` (`bge-m3-download`, `bge-m3`; bge-m3 profile) | MIT | This revision ships `pytorch_model.bin` (pickle format) rather than safetensors; load it only from the pinned revision. Text Embeddings Inference reads it with its own pickle parser, without executing Python code. |
| `StrandsAgents/strands-decider-E4B-gemma4-v2-2611` | Chosen by the operator as `DECIDER_MODEL_REVISION` (a 40-character commit) in `gpu-host/.env`; `gpu-host/deploy.py` refuses anything else | `decider` on the remote GPU host (`strands-decider` model of both gateways) | Apache-2.0 | Strands Decider v2 E4B, fine-tuned from `google/gemma-4-E4B-it` (Apache-2.0). The v2 checkpoint carries its full weights, so the Gemma base is not downloaded. Re-review the model card when changing the revision. |
| `spacy/en_core_web_lg` | Bundled in `mcr.microsoft.com/presidio-analyzer:2.2.362` at build time | `presidio-analyzer` | MIT | Trained partly on OntoNotes 5, which Explosion licenses commercially; the released model package is MIT. |
| `spacy/de_core_news_lg` | `3.8.0`, wheel SHA-256 `36fda650e476b54d5e87803635e36dadd1e8e034c4b5962088586d684f4c9fed` (`presidio/spacy-models.txt`) | `presidio-analyzer` | MIT | Trained on the TIGER Corpus, Tiger2Dep, and WikiNER; the released model package is MIT. |
| `spacy/fr_core_news_lg` | `3.8.0`, wheel SHA-256 `da5bf7fc860af64293d88638b4416b3de3a29005b785bfff67d09b06c77345de` (`presidio/spacy-models.txt`) | `presidio-analyzer` | LGPL-LR (Lesser General Public License For Linguistic Resources) | Weak copyleft inherited from the UD French Sequoia corpus. Internal, unmodified use creates no obligation; distributing the analyzer image to third parties requires providing the model under LGPL-LR. Review with legal before such distribution. |
| <span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span> `sentence-transformers/all-MiniLM-L6-v2`, `TaylorAI/bge-micro-v2`, `Systran/faster-whisper-base` | Bundled in `ghcr.io/open-webui/open-webui:v0.13.5` at build time | `openwebui` (document embedding and speech-to-text) | Apache-2.0 (all-MiniLM-L6-v2); MIT (bge-micro-v2, faster-whisper-base) | Pinned by the image digest; `OFFLINE_MODE` stops Open WebUI from downloading other revisions. Run on the host; no content leaves it. |
| Operator-chosen model, served as `gemma4` by default | Chosen and pinned (`vllm serve --revision`) by the operator; not pinned by the stack | `pii-assist` model of both gateways, when `PII_ASSIST_API_BASE` is set | Depends on the model; earlier Gemma releases use Google's Gemma Terms of Use, not an OSI licence | Runs outside the stack on the operator's vLLM server (vLLM: Apache-2.0). Review the chosen model's licence and use restrictions before enabling it, and pin its revision. |

## Runtime-downloaded data

Xberg's default deny lists are downloaded at runtime by
`python3 scripts/maintenance.py xberg denylist update` from the URLs in
`security/xberg-destinations.toml`; see
[Deny lists](xberg-egress-policy.md#deny-lists). They are written to
`security/xberg-denylists/`, which Git ignores, so they are never committed,
are not part of any release bundle or image, and are not redistributed by the
repository. They are not pinned: each update fetches the current version, and
`security/xberg-denylists/manifest.json` records the SHA-256 of what was
downloaded.

| Data | Source | Used by | Licence | Notes |
| --- | --- | --- | --- | --- |
| HaGeZi "NSFW" DNS blocklist (`hagezi-nsfw`, adult content) | `https://cdn.jsdelivr.net/gh/hagezi/dns-blocklists@latest/rpz/nsfw.txt` | `xberg-dns` (denylist mode) | GPL-3.0 | Converted into a response-policy zone and used only within the organisation. Sharing the downloaded or converted list outside the organisation would be distribution under GPL-3.0. |
| UT1 blacklists, "games" category (`ut1-games`, computer gaming), Université Toulouse Capitole | `https://raw.githubusercontent.com/olbat/ut1-blacklists/master/blacklists/games/domains` (GitHub mirror of <https://dsi.ut-capitole.fr/blacklists/>) | `xberg-dns` (denylist mode) | CC BY-SA 4.0 | Used within the organisation; no obligation arises without sharing. Sharing the list or an adaptation outside the organisation requires attribution and the same licence. |

## Repository Python dependencies

| Package | Version | Used by | Licence | Notes |
| --- | --- | --- | --- | --- |
| `pyyaml` | 6.0.3 | The maintenance scripts that run the repository contracts (host tooling, `scripts/requirements.txt` and `scripts/maintenance.py.lock`) | MIT | None. |
| `tzdata` | 2026.6 | Windows only; never installed on Linux | Apache-2.0 | Not deployed. |
| `truststore` | 0.10.5 | `./scripts/maintenance.py upgrade verify` and `check pgvector` (host tooling, `scripts/maintenance.py.lock`) | MIT | Not deployed in any image. |

All other repository scripts use only the Python standard library.

## Documentation toolchain

`./scripts/maintenance.py docs` installs these packages from the hash-locked
`docs-site/requirements.txt` into a local virtual environment to build the
[documentation site](documentation-site.md) with Zensical. They run only at
build time, on a workstation or CI runner, and are neither deployed with the
stack nor redistributed. The published site contains Zensical's theme
JavaScript and stylesheets (MIT) and only Material Design Icons (Apache-2.0)
plus the theme's own interface icons. It uses no Font Awesome icons or Twemoji
emoji, whose CC BY 4.0 licence would require attribution.

| Package | Version | Licence | Notes |
| --- | --- | --- | --- |
| `zensical` | 0.0.74 | MIT | Site generator; pre-1.0, pinned exactly (see [Maintenance](documentation-site.md#maintenance)). |
| `zensical-ui` | 0.0.41 | MIT | Theme templates and assets; bundles icon sets under their own licences (Material Design Icons: Apache-2.0; Lucide: ISC; Octicons: MIT; Simple Icons: CC0-1.0; Font Awesome: CC BY 4.0 and MIT). Only Material Design Icons are used. |
| `pymdown-extensions` | 12.3 | MIT | None. |
| `markdown` | 3.11.2 | BSD-3-Clause | None. |
| `jinja2` | 3.1.6 | BSD-3-Clause | None. |
| `markupsafe` | 3.0.4 | BSD-3-Clause | None. |
| `pygments` | 2.21.0 | BSD-2-Clause | None. |
| `click` | 8.5.0 | BSD-3-Clause | None. |
| `deepmerge` | 4.0.0 | MIT | None. |
| `pathspec` | 1.1.1 | MPL-2.0 | Used unmodified; MPL-2.0 file-level obligations apply only on distribution of modified files. |
| `pyyaml` | 6.0.3 | MIT | None. |
| `tomli` | 2.5.0 | MIT | None. |

The build also renders the diagrams with these tools, which are likewise
build-time only. The published site contains their output, not their code,
except for Mermaid.js, which the diagram viewer pages run in the browser.

| Tool | Version | Licence | Notes |
| --- | --- | --- | --- |
| dashmotion `layout.py` and `check_diagram.py` | 2.2.4, commit `ae2fe4f` | MIT | Downloaded by the `scripts/render-diagrams.py` of releases tagged before the site drew diagrams with Mermaid, when the versioned site builds them (in CI and in the `docs` image's build stage); not redistributed. |
| Graphviz (`dot`) | Debian bookworm package in CI and in the `docs` image's build stage | EPL-1.0 | Installed by `scripts/ci/docs.sh` in the CI image and by `docs-site/Dockerfile` in its build stage, to build the diagrams of releases tagged before the site drew them with Mermaid; not in the final `docs` image. |
| Mermaid.js (`mermaid` npm package, `dist/mermaid.min.js`) | 12.3.0 | MIT | Downloaded by `scripts/mermaid_viewer.py` and checked against pinned SHA-256 digests. Published unmodified on the site, with its licence as `diagrams/assets/mermaid-LICENSE.txt`, for the diagram viewer pages. The bundle includes libraries under their own licences, such as DOMPurify (Apache-2.0 or MPL-2.0), d3 (ISC), and lodash-es and Cytoscape.js (MIT), and keeps the licence comments its build preserves. |

The CI jobs build the site in `ghcr.io/astral-sh/uv:0.9.30-python3.13-bookworm`
(uv: MIT OR Apache-2.0; Python: PSF-2.0; Debian packages under their own
licences), a CI tool image like the linters, not part of the stack.

## External services and terms

These are contractual terms rather than software licences, but they are
required for compliant operation.

| Service | Terms | Required action |
| --- | --- | --- |
| Amazon Bedrock (only when `BEDROCK_MODELS` is set) | AWS Customer Agreement, AWS Service Terms, and each model provider's third-party terms on AWS Marketplace | Accept the model EULA in the Bedrock console; the AWS Data Processing Addendum covers personal data. |
| Azure OpenAI (only when `AZURE_OPENAI_DEPLOYMENTS` is set) | Microsoft Product Terms and the Microsoft Products and Services Data Protection Addendum | An Azure subscription under those terms; apply for modified abuse monitoring if prompts must not be retained for review. |
| Google Vertex AI (only when `VERTEX_MODELS` is set) | Google Cloud Platform Terms of Service, Service Specific Terms, and the Cloud Data Processing Addendum | A Google Cloud billing account under those terms; keep data logging and caching off unless they are documented. |
| <span class="profile profile-lens">lens</span> Lens analysis models (optional) | The terms of the provider behind the configured LiteLLM gateway model | Only when `LENS_GATEWAY_API_KEY` is set: investigations send selected trace content to that model. Cover it with the same agreements as gateway traffic. |
| Search engines queried by SearXNG | Each engine's terms of service | Restrict engines, use contracted APIs, or formally accept the risk. See [Search-engine terms of use](search-extraction-and-caching.md#search-engine-terms-of-use). |
| jsDelivr CDN and GitHub (Xberg deny lists) | Each service's terms of use and each list's licence | `xberg denylist update` downloads the lists listed under [runtime-downloaded data](#runtime-downloaded-data) when an operator or a scheduled job runs it. |
| Hugging Face Hub | Hugging Face terms of service and each model's licence | Download only the pinned revisions listed under [models](#models). |
| <span class="profile profile-agents">agents</span> Open-Meteo (example weather agent) | Open-Meteo terms; data under CC BY 4.0 (geocoding from GeoNames, CC BY 4.0) | The free API is for non-commercial use only. Show the attribution the agent adds to its answers, and use Open-Meteo's paid API or another provider for commercial use. |
| Docker Hub, GHCR, MCR, Chainguard, GitHub (Lens source) | Each registry's terms of service | Anonymous pulls are rate-limited on Docker Hub; authenticate pulls if limits are reached. |

## Review procedure

1. When Dependabot or an operator changes an image tag, model revision, or
   Python dependency, update the matching row in the same change.
2. Confirm the licence from the upstream `LICENSE` file or model card, and check
   the SBOM licence evidence under `var/security-reports/sbom/` for unexpected
   `forbidden`, `restricted`, `reciprocal`, or `unknown` findings. The generator
   prints these as `REVIEW:` lines.
3. Re-review the whole register when the [usage basis](#usage-basis) changes,
   when a LiteLLM licence key is introduced, and at least yearly.

| Date | Reviewer | Scope |
| --- | --- | --- |
| 2026-11-01 | Prepared by the stack maintainers; awaiting sign-off by the compliance owner | Initial register for repository baseline `cb9576b` |
