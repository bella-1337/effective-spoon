<!-- human-version-of: README.md sha256: b070e21d7960b1c3f27465b17954f2bdb0db30ade198539d26b06ef3635bd829 -->

# Sovereign LLM Gateway

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

<!-- badges:start -->
[![CI](https://github.com/bella-1337/effective-spoon/actions/workflows/validate.yml/badge.svg)](https://github.com/bella-1337/effective-spoon/actions/workflows/validate.yml)
[![Supply chain](https://github.com/bella-1337/effective-spoon/actions/workflows/supply-chain.yml/badge.svg)](https://github.com/bella-1337/effective-spoon/actions/workflows/supply-chain.yml)
[![Documentation](https://github.com/bella-1337/effective-spoon/actions/workflows/docs.yml/badge.svg)](https://github.com/bella-1337/effective-spoon/actions/workflows/docs.yml)
[![Release](https://github.com/bella-1337/effective-spoon/actions/workflows/release.yml/badge.svg)](https://github.com/bella-1337/effective-spoon/actions/workflows/release.yml)
[![Dev container](https://github.com/bella-1337/effective-spoon/actions/workflows/devcontainer.yml/badge.svg)](https://github.com/bella-1337/effective-spoon/actions/workflows/devcontainer.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/bella-1337/effective-spoon/badge)](https://scorecard.dev/viewer/?uri=github.com/bella-1337/effective-spoon)
[![Latest release](https://img.shields.io/github/v/release/bella-1337/effective-spoon?sort=semver)](https://github.com/bella-1337/effective-spoon/releases/latest)
[![Docs site](https://img.shields.io/badge/docs-GitHub%20Pages-blue)](https://bella-1337.github.io/effective-spoon/)
[![Dependabot](https://img.shields.io/badge/dependabot-enabled-brightgreen?logo=dependabot)](https://github.com/bella-1337/effective-spoon/blob/master/.github/dependabot.yml)
<!-- badges:end -->

This is the starting point of the documentation. Read it to learn what the
gateway does, what you need before you install it, and which guide to open
next.

The gateway is a region-locked AI gateway: every prompt stays in the
data-sovereignty region you choose. It works like this:

1. In `.env`, set `DATA_SOVEREIGNTY_REGION` to `eu` or `us`.
2. In `.env`, list the models to serve from Amazon Bedrock, Azure OpenAI, or
   Google Vertex AI.
3. The gateway wires only those models into LiteLLM. It refuses to start when
   a provider location could process prompts outside the region.

You don't need any cloud model. With none configured, the gateway serves only
its self-hosted models. See
[Data sovereignty and regional models](docs/data-sovereignty.md).

Under the hood, the gateway is a Docker Compose stack. It runs a LiteLLM
production proxy behind Traefik, together with:

- PostgreSQL, Presidio, SearXNG, and Xberg MCP;
- the default observability set: Prometheus with host/container exporters,
  Loki, Grafana Alloy, and Grafana, for metrics, logs, request traces,
  dashboards, and alerting.

Optional profiles add LiteLLM Lens (AI review of agent traces
inside the LiteLLM dashboard), and Open WebUI (a chat interface that tells the
production gateway who each signed-in person is).

These guides describe the production deployment (the `prod` profile). A
separate development gateway (the `dev` profile), and the features that run
only there, have their own section: [Dev environment](docs/dev/README.md).

For TLS, the on-prem deployment expects a certificate delivery process to
place the configured TLS certificate and private key on the host. The bundled
`mkcert` workflow is available only for a private workstation or a trusted
development network.

<video controls preload="metadata" playsinline width="100%" poster="docs/assets/videos/ai-gateway.png" src="docs/assets/videos/ai-gateway.mp4"></video>

*Film, 30 seconds: AI Gateway, what the gateway is and what sits around it. [Download the MP4](docs/assets/videos/ai-gateway.mp4).*

<video controls preload="metadata" playsinline width="100%" poster="docs/assets/videos/using-the-ai-gateway.png" src="docs/assets/videos/using-the-ai-gateway.mp4"></video>

*Film, 30 seconds: Using the AI Gateway, a developer's five steps from virtual key to answer. [Download the MP4](docs/assets/videos/using-the-ai-gateway.mp4).*

## Prerequisites

Have these ready before your first deployment:

- A Linux host with Docker Engine and Docker Compose v2.20.0 or newer. The
  stack needs that version for the top-level `include` model.
- Python 3.11 or newer and [`uv`](https://docs.astral.sh/uv/), for the
  maintenance tools in `./scripts/maintenance.py`. It declares their
  dependencies inline (PyYAML for the repository contracts, truststore for the
  HTTPS checks) and locks them in `scripts/maintenance.py.lock`.
- Optional: a remote GPU host, deployed with the separate
  [`gpu-host/`](gpu-host/README.md) stack. It serves the Strands Decider v2
  E4B, which picks a tier for the Claude routers. It uses TLS with a
  certificate from the host's mkcert CA. See
  [Hardware sizing](docs/hardware-sizing.md#remote-gpu-host).
  - With it, `GPU_HOST_CA_BUNDLE` holds the public roots plus that mkcert CA.
    Build it with
    `./scripts/maintenance.py generate gpu-ca-bundle --root-ca rootCA.pem`.
  - Without it, the Claude routers pick a tier locally. See
    [Getting started](docs/getting-started.md#optional-connect-the-remote-gpu-host).
- [`uv`](https://docs.astral.sh/uv/getting-started/installation/), for the
  maintenance scripts.
- A delivered TLS certificate and matching private key. For local development
  only, `mkcert` instead.
- `curl`, for the documented manual API and health checks.
- Administrator access, to install the local CA and update host resolution.

Run all commands from this repository's root.

## Hardware sizing

Run production on its own host. The Strands Decider runs on a separate
remote GPU host, so the prod host needs no GPU.

For about 100,000 production requests a day with every optional profile, plan
on roughly 128 GB RAM for prod. For the remote host, see the
[GPU recommendations](docs/hardware-sizing.md#gpu-recommendations).

The [hardware sizing guide](docs/hardware-sizing.md) has the details:

- [Host specifications](docs/hardware-sizing.md) and cloud equivalents
- <span class="profile profile-prod">prod</span> [Prod host budget](docs/hardware-sizing.md#prod-host-budget) of memory, CPU,
  and disk
- <span class="profile profile-prod">prod</span> [Resource limits](docs/hardware-sizing.md#resource-limits) to set on the
  prod host
- [Remote GPU host](docs/hardware-sizing.md#remote-gpu-host) network
  placement and GPU recommendations

## Getting started

For a first deployment, follow the
[getting-started guide](docs/getting-started.md) step by step:

1. [Configure the environment](docs/getting-started.md#1-configure-the-environment)
2. [Deliver TLS certificates](docs/getting-started.md#2-deliver-tls-certificates)
3. [Resolve the hostnames](docs/getting-started.md#3-resolve-the-hostnames)
4. [Fetch Grafana dashboards](docs/getting-started.md#4-fetch-grafana-dashboards)
5. [Configure Prometheus metrics authentication](docs/getting-started.md#5-configure-prometheus-metrics-authentication)
6. [Validate configuration](docs/getting-started.md#6-validate-configuration)
7. [Start a profile](docs/getting-started.md#7-start-a-profile)
8. [Verify the stack](docs/getting-started.md#8-verify-the-stack)

To stop, restart, or remove the stack, see
[Stop, restart, and remove](docs/getting-started.md#stop-restart-and-remove).

## Documentation

The guides below are also published as a versioned documentation site on
GitHub Pages or GitLab Pages. It has a version selector for each release and
for the unreleased `dev` branch. You can view it two other ways:

- Preview it locally with `./scripts/maintenance.py docs serve`.
- Serve the same versioned site from the stack with the optional `docs`
  profile, at `gateway-deployment-docs.${STACK_DOMAIN}`. Its `dev` version is
  the deployed revision.

See [Documentation site](docs/documentation-site.md).

### Guides

| Guide | Covers |
| --- | --- |
| [Data sovereignty and regional models](docs/data-sovereignty.md) | `DATA_SOVEREIGNTY_REGION`, allowed provider locations per region, wiring Bedrock, Azure OpenAI, and Vertex AI models from `.env`, how the Claude routers stay in the region, provider-side controls |
| [Getting started](docs/getting-started.md) | Environment files, `STACK_DOMAIN` hostnames, TLS certificates, host resolution, Prometheus authentication, validation, starting and verifying profiles, stopping and removing the stack |
| [DNS entries](docs/dns-entries.md) | Every internal DNS record of an on-prem deployment: the stack's public hostnames per profile, the remote GPU host's name, names that need no record, and generating and checking the records |
| [Hardware sizing](docs/hardware-sizing.md) | Prod and remote GPU host specifications, memory, CPU, and disk budgets, prod resource limits |
| [Development and delivery workflow](docs/development-workflow.md) | Feature requests, development container, local, GitHub Actions, and GitLab CI checks, release delivery |
| [Reference stack: BerriAI Inference Stack](docs/reference-inference-stack.md) | How to check feature requests against LiteLLM's reference deployment, and how the two stacks differ |
| [Documentation site](docs/documentation-site.md) | Local preview, versions and the dev switch, the optional `docs` profile that serves the deployed revision at `DOCS_HOST`, GitHub Pages and GitLab Pages publishing |
| [Visual guides](docs/visual-guides/README.md) | Interactive pages for the browser: a short guide for people who use the production gateway, one for people who use the development gateway, and a map of every request path; [how to update them](docs/visual-guides/maintaining.md) when a feature changes |
| [Demo videos](docs/demo-videos.md) | Explainer films of the stack made with Claude Code's `/motion` command in parallel subagents, the series' settings and sources, MP4 export, and stitching the films into one reel with title cards |
| [Corporate branding and virtual-key management](docs/branding-and-key-management.md) | Admin UI branding, Enterprise virtual-key rotation, key email notifications |
| <span class="profile profile-prod">prod</span> [Microsoft Entra SSO and group sync](docs/entra-sso-and-scim.md) | Entra sign-in to LiteLLM for programmers, free for up to five users; with a LiteLLM Enterprise licence, LiteLLM users and teams kept in step with Entra groups through SCIM and the on-premises provisioning agent, on a VPN-only host |
| [Observability](docs/observability.md) | Default Prometheus, Grafana, Loki, and Alloy: dashboards, logs, request traces, alerting and recovery; demonstration data and telemetry stores |
| <span class="profile profile-lens">lens</span> [LiteLLM Lens](docs/lens.md) | Optional `lens` profile: AI review of agent traces in the LiteLLM dashboard, secrets, gateway connection, analysis models, data protection, backup, and upgrades |
| <span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span> [Open WebUI](docs/open-webui.md) | Optional `openwebui` profile: chat interface on the production gateway, user forwarding to LiteLLM spend and customer budgets, accounts and sign-up approval, data protection, backup, and upgrades |
| [Search and document extraction](docs/search-extraction-and-caching.md) | SearXNG search and engine terms of use, Xberg MCP document extraction |
| [Xberg egress policy](docs/xberg-egress-policy.md) | Which public sites Xberg may fetch: denylist and allowlist modes, the downloaded deny lists, manual deny entries, and applying a policy change |
| [Claude routers](docs/claude-routers.md) | The three complexity routers, how each request is routed, effort variants, a cost-effective configuration, connecting the Strands Decider, and comparing classifiers on your prompts |
| [Claude Code in VS Code](docs/claude-code-vscode.md) | Connecting the Claude Code extension to the gateway with a virtual key per project folder in `.claude/settings.local.json`, and the three Claude routers in place of Haiku, Sonnet, and Opus in the model picker |
| [Claude Code managed settings](docs/claude-code-managed-settings.md) | Creating a `managed-settings.json` that holds every Claude Code session on a machine to the gateway and the Claude routers, and giving each project folder its own key, on Windows from KeePass |
| [Presidio PII masking and guardrails](docs/presidio-guardrails.md) | Presidio masking in English, German, and French with UK formats, the optional local-model assist, checking what the guardrail masks, and changing, adding, disabling, and verifying LiteLLM guardrails |
| [Edge and abuse protection](docs/edge-and-abuse-protection.md) | TLS policy, HSTS, per-client rate limits, per-key defaults, Xberg sandbox egress and DNS, prompt-injection screening, and residual risks |
| [EU technical-control baseline](docs/eu-technical-controls.md) | Modular policy configuration, data minimisation and retention, integrity and transport, deployment decisions outside this repository |
| [Databases](docs/databases-and-pgvector.md) | LiteLLM schema verification |
| [Maintenance runtime](docs/maintenance-runtime.md) | Installing `uv` for the maintenance tools, the `./scripts/maintenance.py` entry point, why they use Python, and the runtime state and logs they keep in `var/` |
| [Image security and supply-chain evidence](docs/image-security.md) | Trivy and CISA KEV image scanning, exceptions, alerts, scheduling, SBOMs, licence evidence, OCI image labels |
| [Remote GPU host](gpu-host/README.md) | The Strands Decider v2 E4B for the Claude routers: engine choice, memory budget, deployment, network security |
| [Back up and restore the databases](docs/backup-and-restore.md) | Taking and scheduling database backups, retention, what a backup leaves out, restoring into a new instance, and the game-day preflight |
| [Validate and roll back a LiteLLM image upgrade](docs/upgrades-and-rollback.md) | Checking a candidate image, capturing a rollback point, the regression suite, image-only and database rollback, and the rollback override |

### Reference

| Document | Covers |
| --- | --- |
| [Changelog](CHANGELOG.md) | Notable changes in each release |
| [Architecture](ARCHITECTURE.md) | Stack components and their interactions |
| [Diagrams](diagrams/README.md) | Animated architecture diagrams and flow sequence diagrams, including clients and external services, generated from Mermaid sources |
| [Environment variable reference](docs/environment-variables.md) | Every variable, its format, default, classification, rotation, and change impact |
| [Component versions](docs/component-versions.md) | Version of every image, model, and host tool the stack uses |
| [Third-party licence register](docs/third-party-licences.md) | Licences of the deployed images and external services |
| [Operations game day](OPERATIONS-GAME-DAY.md) | Quarterly failure and recovery exercise |
| [DDoS, MITM, and prompt-injection probe (2026-11-01)](docs/security-probe-2026-11-01.md) | Live probe evidence, findings, applied fixes, and residual risks |

### Dev environment

<span class="profile profile-dev">dev</span>

These pages cover the development gateway and the features that run only
there. You don't need them to run production.

| Guide | Covers |
| --- | --- |
| [Dev environment](docs/dev/README.md) | Overview: what the `dev` profile adds, and where each dev page is |
| [Start the dev profile](docs/dev/start.md) | Adding `LITELLM_DEV_HOST`, starting and checking the development gateway, verifying its database, and the tested dev profile combinations |
| [Dev environment variables](docs/dev/environment-variables.md) | `LITELLM_DEV_HOST`, pgvector and Qdrant secrets, capability selection, BGE-M3, Qdrant, and indexing settings |
| [Dev host budget](docs/dev/host-budget.md) | CPU, memory, disk, and GPU for the development host |
| [Back up the dev databases](docs/dev/backups.md) | The pgvector `vector_store` in backups and restores |
| [Dev architecture](docs/dev/architecture.md) | The `dev` and `bge-m3` profiles, the development volumes, and the capability modules |
| [Dev PII masking policy](docs/dev/pii-policy.md) | The `eu-data-protection` policy that masks every development request, turning it off, and verifying it |
| [Dev retrieval and caching](docs/dev/retrieval-and-caching.md) | BGE-M3 embeddings, semantic MCP tool filtering, the semantic response cache, pgvector storage, and opt-in Xberg auto-indexing |
| <span class="profile profile-bge-m3">bge-m3</span> [On-host BGE-M3](docs/dev/bge-m3-on-host.md) | Optional `bge-m3` profile: BGE-M3 embeddings for the dev profile on the stack host's NVIDIA GPU, GPU sizing, settings, network and security model, monitoring |
| [Dev diagrams](docs/dev/diagrams.md) | The development profile, its model plane, BGE-M3, the semantic cache, and Xberg auto-indexing |
| [Development-to-production promotion register](docs/dev-to-prod-promotion-register.md) | Development-only capabilities and their production promotion status |

## Security notes

- Report vulnerabilities privately, as described in the
  [security policy](https://github.com/bella-1337/effective-spoon/blob/master/.github/SECURITY.md).
- Keep `.env` and everything under `traefik/certs/` private.
- Rotate any credential that is accidentally exposed.
- Restrict host access: the Docker socket mounted by Traefik is
  security-sensitive.
- <span class="profile profile-dev">dev</span> Do not expose the `dev` profile or its logs to untrusted users. See
  [Dev environment](docs/dev/README.md).
- Keep image digests immutable in deployed revisions. Review updates rather
  than returning to floating tags.

## Contributing

This project does not accept outside contributions at the moment. Please do
not open pull requests or feature requests; they will not be reviewed or
merged. You are welcome to fork the repository under the terms of its licence.

The one exception is security. If you find a vulnerability:

1. Do not open a public issue, pull request, or discussion.
2. If a live credential was exposed, rotate it first, and say so in the
   report.
3. Report it privately through
   [GitHub private vulnerability reporting](https://github.com/bella-1337/effective-spoon/security/advisories/new).
   Include:
    - the affected file, service, or release tag;
    - steps to reproduce, or a proof of concept that uses placeholder
      credentials only;
    - the impact you expect, for example credential exposure, privilege
      escalation, or data leaving the stack.

The [security policy](https://github.com/bella-1337/effective-spoon/blob/master/.github/SECURITY.md)
describes the supported versions and what is in scope.

## Licence and warranty

This stack is published as is, **without warranty of any kind**, express or
implied, including the warranties of merchantability, fitness for a particular
purpose, and non-infringement. Use it at your own risk; the authors are not
liable for any claim, damage, or other liability arising from its use.

- <span class="profile profile-security">security</span> The stack's own container image (`litellm-image-security-monitor`) is
  released under the [MIT License](https://opensource.org/license/mit). The
  packages and tools it bundles keep their own licences.
- Every third-party tool the stack uses, including each container image,
  model, and package, is distributed under its own licence, which you must
  comply with. The [third-party licence register](docs/third-party-licences.md)
  lists them.
- The repository's own files are licensed under the
  [Apache License 2.0](https://github.com/bella-1337/effective-spoon/blob/master/LICENSE).
