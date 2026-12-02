<!-- human-version-of: docs/third-party-licences.md sha256: 48506cfbab19f062dcafb69b87695def88f665ef51ab3c142c131f1c2de63465 -->

# Third-party licence register

This register is the authoritative licence record for the LiteLLM stack. Read
it when you add or update an image, a model, or a Python package, or when you
need to know what a component's licence lets the organisation do.

It covers:

- every container image the stack runs or builds
- the model weights it loads
- the data lists it downloads at runtime
- the Python packages the repository itself installs

Generated SBOMs (see
[Generate SBOMs and licence evidence](image-security.md#generate-sboms-and-licence-evidence))
are supporting evidence. They cannot replace this register, because scanners do
not detect the licence of most single-binary applications (for example Grafana,
Loki, MinIO, Traefik, Qdrant, and ClickHouse).

`./scripts/maintenance.py doctor` and `scripts/ci/validate.sh` fail when:

- a Compose image, Dockerfile base image, auxiliary deployment image, or
  pinned model revision is missing from this register, or
- a listed image is no longer used.

Digest-only updates do not require an edit; a tag change does. The same tag
change also updates the [component versions](component-versions.md) table.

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

Under these assumptions:

- No component requires a paid licence, a licence key, or the display of
  licence notices in a user interface.
- Copyleft obligations (GPL, AGPL) are triggered by distribution or, for AGPL,
  by modifying the program and offering it to users over a network. Neither
  applies today.

The tables use these licence categories:

- **permissive** (MIT, Apache-2.0, BSD, PostgreSQL, PSF)
- **weak copyleft** (MPL-2.0, LGPL)
- **strong copyleft** (GPL, AGPL)
- **source-available** (licences that are not OSI open source)

## Runtime images

These are the images of the stack's Compose services. The profile is in
parentheses after each service.

| Image | Services (profile) | Licence | Category | Obligations and notes |
| --- | --- | --- | --- | --- |
| `ghcr.io/berriai/litellm:v1.108.9` | `litellm-prod` (prod) | MIT; `enterprise/` code under the BerriAI commercial licence | Permissive, with commercial add-ons | No key is configured. SSO beyond 5 users, audit logs, key rotation, team/key policy attachment, secret managers, IP allow-lists, organisations, and `DOCS_*`/`EMAIL_*` branding need a LiteLLM Enterprise licence. `store_audit_logs: true` writes nothing without a licence. |
| `ghcr.io/berriai/litellm:v1.111.0-dev.4` | `litellm-dev` (dev; nightly) | Same as above | Permissive, with commercial add-ons | Same as above. |
| `litellm-pgvector:5bd8f3ab1fa9129e758a2c4b17ba1c6f3047ba24` | `litellm-pgvector` (dev) | MIT (`BerriAI/litellm-pgvector`), built on the Python base below | Permissive | Local build from upstream commit `5bd8f3ab`; the image carries OCI source, revision, and licence labels. |
| `litellm-lens:1.108.0-rc.1` | `lens` (lens) | MIT (`BerriAI/lens`; no `enterprise/` directory exists at the pinned commit), built on `cgr.dev/chainguard/wolfi-base` with Node.js (MIT) and Python 3.13 (PSF-2.0); bundled npm packages and Rust crates under their own licences | Permissive | Local build of upstream release-candidate commit `b2ac5f8a289c3f77f02b81d67ca1ee075bfead6d` (tag `v1.108.0-rc.1`) with the upstream `deploy/runtime/Dockerfile`, because Lens publishes no image yet; the image carries OCI source, revision, and licence labels. Investigations send selected trace content to the configured analysis model; see [LiteLLM Lens](lens.md#data-protection). |
| `vllm/vllm-openai:v0.33.0` | `d3-mini`, `d3-mini-download` (d3) | vLLM: Apache-2.0; PyTorch (BSD-3-Clause), Triton (MIT), and other Python packages under their own licences; bundles NVIDIA CUDA 13.0 runtime libraries under the NVIDIA CUDA EULA | Permissive, with proprietary redistributable runtime | Using the bundled CUDA libraries is permitted without a fee. Re-review before redistributing the image. Pinned by digest. Usage statistics are turned off (`VLLM_NO_USAGE_STATS`, `DO_NOT_TRACK`). |
| `litellm-opensearch-tools:0.1.0` | `opensearch-certs`, `opensearch-setup`, `opensearch-dashboards-setup`, `opensearch-bridge` (opensearch) | Repository code under MIT; packages listed under [repository Python dependencies](#repository-python-dependencies) | Mixed; see below | Local build. Includes psycopg (LGPL-3.0); internal use only. |
| `litellm-stack-docs:0.1.0` | `docs` (docs) | Repository documentation and code under MIT; the Zensical toolchain and Mermaid.js listed under [documentation toolchain](#documentation-toolchain); uv (MIT OR Apache-2.0), Python (PSF-2.0), and Debian packages under their own licences | Permissive base, mixed OS packages | Local build of `docs-site/Dockerfile`, which runs `zensical serve`. The build stage's Graphviz (EPL-1.0) renders the diagrams and is not copied into the image. |
| `litellm-image-security-monitor:0.1.0` | `image-security-monitor` (security) | Repository code under MIT plus Trivy (Apache-2.0), Docker CLI and buildx (Apache-2.0), uv (MIT OR Apache-2.0) | Permissive | Local build. |
| `docker.langfuse.com/langfuse/langfuse:4.80.0` | `langfuse-web` (langfuse) | MIT; `ee/` code under the Langfuse Enterprise licence | Permissive, with commercial add-ons | Enterprise features (project-level retention, SCIM, organisation APIs, fine-grained project access) need a licence key and are not used. |
| `docker.langfuse.com/langfuse/langfuse-worker:4.80.0` | `langfuse-worker` (langfuse) | Same as above | Permissive, with commercial add-ons | Same as above. |
| `clickhouse/clickhouse-server:26.3.64.3` | `langfuse-clickhouse`, `langfuse-clickhouse-observability-setup` (langfuse) | Apache-2.0 | Permissive | None. |
| `clickhouse/clickhouse-server:26.9.29.5` | `lens-clickhouse` (lens) | Apache-2.0 | Permissive | The latest patch of the 26.9 series that Lens pins (26.9.6.6) at its release-candidate commit; kept separate from the Langfuse ClickHouse so each upgrades with its own application. |
| `cgr.dev/chainguard/minio:latest` | `langfuse-minio` (langfuse) | MinIO: AGPL-3.0; image distributed under Chainguard's free-tier terms | Strong copyleft | Unmodified internal use creates no AGPL obligation. Chainguard's free tier offers only the `latest` tag without support; pin by digest (done) and review the terms if a paid Chainguard or MinIO subscription is introduced. |
| `redis:7.4.12` | `langfuse-redis` (langfuse) | RSALv2 or SSPLv1 (dual) | Source-available | Internal use is permitted. Offering Redis itself as a service to third parties is not. Valkey (BSD-3-Clause) is a drop-in alternative if legal policy rejects source-available licences. |
| `postgres:17.12` | `grafana-db-init` (core); `opensearch-preflight` (opensearch); `langfuse-postgres`, `langfuse-preflight` (langfuse); `lens-preflight` (lens); `d3-mini-preflight` (d3) | PostgreSQL Licence | Permissive | None. |
| `postgres:16.16-alpine3.24` | `postgres`, `postgres-init` (core); `pgvector-access-init`, `pgvector-migrate`, `litellm-demo-data-dev` (dev); `litellm-demo-data-prod` (demo) | PostgreSQL Licence | Permissive | None. |
| `pgvector/pgvector:0.8.7-pg16` | `vector-postgres` (`dev` profile) | PostgreSQL Licence | Permissive | None. |
| `opensearchproject/opensearch:3.9.0` | `opensearch` (opensearch) | Apache-2.0 | Permissive | The security plugin is included under Apache-2.0; no commercial licence exists or is needed. |
| `opensearchproject/opensearch-dashboards:3.9.0` | `opensearch-dashboards` (opensearch) | Apache-2.0 | Permissive | None. |
| `opensearchproject/data-prepper:2.17.0` | `data-prepper` (opensearch) | Apache-2.0 | Permissive | None. |
| `grafana/grafana:13.3.1` | `grafana` (core) | AGPL-3.0 | Strong copyleft | Unmodified internal use creates no obligation. Do not patch Grafana source and expose it to external users without legal review. |
| `grafana/loki:3.7.10` | `loki` (core) | AGPL-3.0 | Strong copyleft | Same as Grafana. |
| `grafana/alloy:v1.22.0` | `alloy` (core); `alloy-opensearch` (opensearch) | Apache-2.0 | Permissive | None. |
| `prom/prometheus:v3.16.0` | `prometheus`, `prometheus-secrets-init` (core) | Apache-2.0 | Permissive | None. |
| `prom/node-exporter:v1.12.1` | `node-exporter` (core) | Apache-2.0 | Permissive | None. |
| `prom/blackbox-exporter:v0.29.1` | `blackbox` (core) | Apache-2.0 | Permissive | None. |
| `prometheuscommunity/postgres-exporter:v0.20.1` | `postgres-exporter` (core); `pgvector-exporter` (dev) | Apache-2.0 | Permissive | None. |
| `gcr.io/cadvisor/cadvisor:v0.55.1` | `cadvisor` (core) | Apache-2.0 | Permissive | None. |
| `ghcr.io/tecnativa/docker-socket-proxy:v0.5.0` | `traefik-docker-proxy`, `alloy-docker-proxy` (core); `image-security-docker-proxy` (security) | Apache-2.0; bundles HAProxy (GPL-2.0-or-later) | Permissive, with GPL component | Unmodified internal use creates no GPL obligation. |
| `traefik:v3.7.19` | `traefik` (core) | MIT | Permissive | None. |
| `litellm-presidio-analyzer:2.2.362-1` | `presidio-analyzer` (core) | Presidio: MIT; spaCy `en_core_web_lg` and `de_core_news_lg`: MIT; `fr_core_news_lg`: LGPL-LR (see [models](#models)) | Mixed: permissive, with a weak-copyleft linguistic resource | Local build of `presidio/Dockerfile`: the upstream analyzer plus the pinned German and French spaCy pipelines. LGPL-LR obligations (provide the model and its source data licence terms, allow modification) apply only if the image is distributed outside the organisation. |
| `mcr.microsoft.com/presidio-anonymizer:2.2.362` | `presidio-anonymizer` (core) | MIT | Permissive | None. |
| `searxng/searxng:2026.11.15-2d500cb6b` | `searxng` (core) | AGPL-3.0 | Strong copyleft | Unmodified internal use creates no AGPL obligation. The licence grants no right to use the queried search engines; see [external services](#external-services-and-terms) and [Search-engine terms of use](search-extraction-and-caching.md#search-engine-terms-of-use). |
| `ghcr.io/xberg-io/xberg:1.4.2-core` | `xberg` (prod, dev) | MIT | Permissive | None. |
| `ubuntu/bind9:9.20-26.04_stable` | `xberg-dns` (prod, dev) | BIND 9: MPL-2.0; Ubuntu base packages under their own licences | Weak copyleft | Unmodified internal use creates no MPL obligation. |
| `ubuntu/squid:7.2-26.04_edge` | `xberg-egress-proxy` (core) | Squid: GPL-2.0-or-later; Ubuntu base packages under their own licences | Strong copyleft | Unmodified internal use creates no GPL obligation. The `edge` track is not a long-term-support channel; this is a support concern, not a licence one. |
| `qdrant/qdrant:v1.20.1` | `qdrant` (dev) | Apache-2.0 | Permissive | None. |

## Build and auxiliary images

These images are not Compose services. They are executed or embedded when the
stack is built, scanned, or extended.

| Image | Used by | Licence | Category | Obligations and notes |
| --- | --- | --- | --- | --- |
| `python:3.11-slim-bookworm` | Base of `pgvector/Dockerfile` | Python: PSF-2.0; Debian packages under their own licences | Permissive base, mixed OS packages | None for internal use. |
| `mcr.microsoft.com/presidio-analyzer:2.2.362` | Base of `presidio/Dockerfile` | MIT; includes the spaCy `en_core_web_lg` model (see [models](#models)) | Permissive | None. |
| `ghcr.io/astral-sh/uv:0.9.30-python3.13-bookworm-slim` | Base of `opensearch/tools/Dockerfile`, `security/image-monitor.Dockerfile`, and `docs-site/Dockerfile` | uv: MIT OR Apache-2.0; Python: PSF-2.0; Debian packages under their own licences | Permissive base, mixed OS packages | None for internal use. |
| `docker:29.9.3-cli` | Docker CLI and buildx copied into `security/image-monitor.Dockerfile` | Apache-2.0 | Permissive | None. |
| `aquasec/trivy:0.76.2` | Trivy copied into the monitor image; also run directly by host-mode scans | Apache-2.0 | Permissive | Trivy vulnerability and Java databases are downloaded at scan time under Aqua's database terms; internal use is permitted. |
| `ghcr.io/huggingface/text-embeddings-inference:cuda-1.9.4` | `gpu-host/compose.yml` (`bge-m3`, remote GPU host) | Text Embeddings Inference: Apache-2.0; bundles NVIDIA CUDA runtime libraries under the NVIDIA CUDA EULA | Permissive, with proprietary redistributable runtime | Using the bundled CUDA libraries is permitted without a fee. Re-review before redistributing the image. |
| `ghcr.io/vllm-project/semantic-router/vllm-sr-cuda:latest` | `gpu-host/compose.yml` (`d3-mini`, remote GPU host) | Apache-2.0; bundles NVIDIA CUDA runtime libraries under the NVIDIA CUDA EULA | Permissive, with proprietary redistributable runtime | Same CUDA note as Text Embeddings Inference. Pinned by digest despite the `latest` tag. |
| `cgr.dev/chainguard/wolfi-base` and `node:24` (build digests pinned upstream; runtime base digest overridden in `compose.optional.yml`) | Build and runtime bases of the upstream Lens `deploy/runtime/Dockerfile` at the pinned commit | Wolfi packages and Node.js under their own licences (Apache-2.0, MIT, and others) | Permissive bases, mixed OS packages | None for internal use. Not listed as rows the contracts check, because the Dockerfile is fetched from the pinned Lens commit rather than kept in this repository. |
| `docker.io/nginxinc/nginx-unprivileged:1.31.7-alpine` | `gpu-host/compose.yml` (`d3-tls`, D3 TLS terminator) | nginx: BSD-2-Clause; Alpine packages under their own licences | Permissive | None. |

## Models

Model weights are downloaded at runtime and are not part of any image SBOM.
Each model is pinned to an immutable revision.

| Model | Revision | Used by | Licence | Notes |
| --- | --- | --- | --- | --- |
| `BAAI/bge-m3` | `5617a9f61b028005a4858fdac845db406aefb181` | `gpu-host/compose.yml` (`bge-m3`) | MIT | This revision ships `pytorch_model.bin` (pickle format) rather than safetensors; load it only from the pinned revision. Text Embeddings Inference reads it with its own pickle parser, without executing Python code. |
| `vllm-sr/d3-mini` | `a475367de0d8133a3c1a2a0dc12303d89cfa2ab4` (tag `v3.1.0`) | `gpu-host/deploy.py`; `compose.optional.yml` (`d3-mini`, d3 profile) | Apache-2.0 | Fine-tuned from Qwen3.5-4B (Apache-2.0). Newer revisions exist; re-review the model card when updating the pin. |
| `spacy/en_core_web_lg` | Bundled in `mcr.microsoft.com/presidio-analyzer:2.2.362` at build time | `presidio-analyzer` | MIT | Trained partly on OntoNotes 5, which Explosion licenses commercially; the released model package is MIT. |
| `spacy/de_core_news_lg` | `3.8.0`, wheel SHA-256 `36fda650e476b54d5e87803635e36dadd1e8e034c4b5962088586d684f4c9fed` (`presidio/spacy-models.txt`) | `presidio-analyzer` | MIT | Trained on the TIGER Corpus, Tiger2Dep, and WikiNER; the released model package is MIT. |
| `spacy/fr_core_news_lg` | `3.8.0`, wheel SHA-256 `da5bf7fc860af64293d88638b4416b3de3a29005b785bfff67d09b06c77345de` (`presidio/spacy-models.txt`) | `presidio-analyzer` | LGPL-LR (Lesser General Public License For Linguistic Resources) | Weak copyleft inherited from the UD French Sequoia corpus. Internal, unmodified use creates no obligation; distributing the analyzer image to third parties requires providing the model under LGPL-LR. Review with legal before such distribution. |
| Operator-chosen model, served as `gemma4` by default | Chosen and pinned (`vllm serve --revision`) by the operator; not pinned by the stack | `pii-assist` model of both gateways, when `PII_ASSIST_API_BASE` is set | Depends on the model; earlier Gemma releases use Google's Gemma Terms of Use, not an OSI licence | Runs outside the stack on the operator's vLLM server (vLLM: Apache-2.0). Review the chosen model's licence and use restrictions before enabling it, and pin its revision. |

## Runtime-downloaded data

Xberg's default deny lists are downloaded at runtime, not shipped with the
repository:

- `python3 scripts/maintenance.py xberg-denylist update` downloads them from
  the URLs in `security/xberg-destinations.toml`; see
  [Deny lists](search-extraction-and-caching.md#deny-lists).
- They are written to `security/xberg-denylists/`, which Git ignores. They are
  never committed, are not part of any release bundle or image, and are not
  redistributed by the repository.
- They are not pinned. Each update fetches the current version, and
  `security/xberg-denylists/manifest.json` records the SHA-256 of what was
  downloaded.

| Data | Source | Used by | Licence | Notes |
| --- | --- | --- | --- | --- |
| HaGeZi "NSFW" DNS blocklist (`hagezi-nsfw`, adult content) | `https://cdn.jsdelivr.net/gh/hagezi/dns-blocklists@latest/rpz/nsfw.txt` | `xberg-dns` (denylist mode) | GPL-3.0 | Converted into a response-policy zone and used only within the organisation. Sharing the downloaded or converted list outside the organisation would be distribution under GPL-3.0. |
| UT1 blacklists, "games" category (`ut1-games`, computer gaming), Université Toulouse Capitole | `https://raw.githubusercontent.com/olbat/ut1-blacklists/master/blacklists/games/domains` (GitHub mirror of <https://dsi.ut-capitole.fr/blacklists/>) | `xberg-dns` (denylist mode) | CC BY-SA 4.0 | Used within the organisation; no obligation arises without sharing. Sharing the list or an adaptation outside the organisation requires attribution and the same licence. |

## Repository Python dependencies

| Package | Version | Used by | Licence | Notes |
| --- | --- | --- | --- | --- |
| `orjson` | 3.13.0 | `litellm-opensearch-tools` image (JSON log serialiser) | MPL-2.0 AND (Apache-2.0 OR MIT) | Used unmodified as a library; MPL-2.0 file-level obligations apply only on distribution of modified files. |
| `psycopg` | 3.3.6 | `litellm-opensearch-tools` image | LGPL-3.0-only | Used unmodified as a library; LGPL obligations apply only on distribution. |
| `psycopg-binary` | 3.3.6 | `litellm-opensearch-tools` image | LGPL-3.0-only; bundles libpq (PostgreSQL Licence) and OpenSSL (Apache-2.0) | Same as `psycopg`. |
| `python-json-logger` | 4.2.0 | `litellm-opensearch-tools` image (JSON log formatter) | BSD-2-Clause | None. |
| `pyyaml` | 6.0.3 | `litellm-opensearch-tools` image; the maintenance scripts that run the repository contracts (host tooling, `scripts/requirements.txt` and the scripts' lock files) | MIT | None. |
| `tzdata` | 2026.6 | Windows only; never installed on Linux | Apache-2.0 | Not deployed. |
| `truststore` | 0.10.5 | `scripts/verify-litellm-upgrade.py`, `scripts/verify-pgvector.py` (host tooling) | MIT | Not deployed in any image. |

All other repository scripts use only the Python standard library.

## Documentation toolchain

`scripts/build-docs.py` installs these packages from the hash-locked
`docs-site/requirements.txt` into a local virtual environment to build the
[documentation site](documentation-site.md) with Zensical.

- They run only at build time, on a workstation or CI runner. They are neither
  deployed with the stack nor redistributed.
- The published site contains Zensical's theme JavaScript and stylesheets
  (MIT), and only Material Design Icons (Apache-2.0) plus the theme's own
  interface icons.
- It uses no Font Awesome icons or Twemoji emoji, whose CC BY 4.0 licence would
  require attribution.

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
| dashmotion `layout.py` and `check_diagram.py` | 2.2.4, commit `ae2fe4f` | MIT | Downloaded by `scripts/render-diagrams.py` and checked against pinned SHA-256 digests; not redistributed. |
| Graphviz (`dot`) | Debian bookworm package in CI and in the docs image's build stage | EPL-1.0 | Installed by `scripts/ci/docs.sh` in the CI image and by the build stage of `docs-site/Dockerfile`, which does not copy it into the `docs` image; a workstation uses its own. |
| Mermaid.js (`mermaid` npm package, `dist/mermaid.min.js`) | 12.3.0 | MIT | Downloaded by `scripts/mermaid_viewer.py` and checked against pinned SHA-256 digests. Published unmodified on the site, with its licence as `diagrams/assets/mermaid-LICENSE.txt`, for the diagram viewer pages. The bundle includes libraries under their own licences, such as DOMPurify (Apache-2.0 or MPL-2.0), d3 (ISC), and lodash-es and Cytoscape.js (MIT), and keeps the licence comments its build preserves. |

The CI jobs build the site in `ghcr.io/astral-sh/uv:0.9.30-python3.13-bookworm`
(uv: MIT OR Apache-2.0; Python: PSF-2.0; Debian packages under their own
licences). It is a CI tool image like the linters, not part of the stack.

## External services and terms

These are contractual terms rather than software licences, but compliant
operation requires them.

| Service | Terms | Required action |
| --- | --- | --- |
| Amazon Bedrock (only when `BEDROCK_MODELS` is set) | AWS Customer Agreement, AWS Service Terms, and each model provider's third-party terms on AWS Marketplace | Accept the model EULA in the Bedrock console; the AWS Data Processing Addendum covers personal data. |
| Azure OpenAI (only when `AZURE_OPENAI_DEPLOYMENTS` is set) | Microsoft Product Terms and the Microsoft Products and Services Data Protection Addendum | An Azure subscription under those terms; apply for modified abuse monitoring if prompts must not be retained for review. |
| Google Vertex AI (only when `VERTEX_MODELS` is set) | Google Cloud Platform Terms of Service, Service Specific Terms, and the Cloud Data Processing Addendum | A Google Cloud billing account under those terms; keep data logging and caching off unless they are documented. |
| Lens analysis models (optional) | The terms of the provider behind the configured LiteLLM gateway model | Only when `LENS_GATEWAY_API_KEY` is set: investigations send selected trace content to that model. Cover it with the same agreements as gateway traffic. |
| Search engines queried by SearXNG | Each engine's terms of service | Restrict engines, use contracted APIs, or formally accept the risk. See [Search-engine terms of use](search-extraction-and-caching.md#search-engine-terms-of-use). |
| jsDelivr CDN and GitHub (Xberg deny lists) | Each service's terms of use and each list's licence | `xberg-denylist update` downloads the lists listed under [runtime-downloaded data](#runtime-downloaded-data) when an operator or a scheduled job runs it. |
| Hugging Face Hub | Hugging Face terms of service and each model's licence | Download only the pinned revisions listed under [models](#models). |
| Docker Hub, GHCR, MCR, Chainguard, Langfuse registry, GitHub (Lens source) | Each registry's terms of service | Anonymous pulls are rate-limited on Docker Hub; authenticate pulls if limits are reached. |

## Review procedure

1. When Dependabot or an operator changes an image tag, model revision, or
   Python dependency, update the matching row in the same change.
2. Confirm the licence from the upstream `LICENSE` file or model card.
3. Check the SBOM licence evidence under `security-reports/sbom/` for
   unexpected `forbidden`, `restricted`, `reciprocal`, or `unknown` findings.
   The generator prints these as `REVIEW:` lines.
4. Re-review the whole register:
    - when the [usage basis](#usage-basis) changes
    - when a LiteLLM or Langfuse licence key is introduced
    - at least yearly

Review history:

| Date | Reviewer | Scope |
| --- | --- | --- |
| 2026-11-01 | Prepared by the stack maintainers; awaiting sign-off by the compliance owner | Initial register for repository baseline `cb9576b` |
