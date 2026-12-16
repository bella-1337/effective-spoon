# Separation of concerns

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

Separation of concerns asks whether production and development, secrets and
configuration, edge and application, and checks and the things they check
are kept apart. Part of the [stack review of 2026-12-15](README.md).

## Findings

| ID | Severity | Part | Finding | Where | Fix |
| --- | --- | --- | --- | --- | --- |
| SOC-1 | High | Compose and config | The dev gateway uses production's master key and database superuser. `LITELLM_MASTER_KEY` is set only in the shared base, and both `DATABASE_URL`s use `PG_USER`, the cluster superuser. The dev gateway runs a pre-release image. Prometheus reads one key file for both jobs. | `compose.gateway.yml:51`, `docker-compose.yml:185`, `:234`, `:238`, `:554-555`, `litellm/prometheus.yml:10`, `:17` | Give dev its own master key and a non-superuser role that owns only `litellm_dev`, and give Prometheus one credential file per job. |
| SOC-2 | High | Compose and config | The network called `internal` is not internal: it is declared `internal: {}`, so every member has a route to the Internet, including Presidio (which receives raw prompts), PostgreSQL, Loki, the privileged cAdvisor, and the weather agent. The architecture guide describes it as the private tier. | `compose.optional.yml:55` (at `810c859`), `ARCHITECTURE.md:83` | Set `internal: true`, and add a small egress network for the services that need one, such as SearXNG. |
| SOC-3 | High | Compose and config | Secrets can be read through the Docker API. Credentials are plain environment variables, and the Traefik and Alloy socket proxies allow `CONTAINERS=1`, whose `/containers/{id}/json` returns `Config.Env`. Traefik (internet-facing), Alloy, and cAdvisor can therefore read the master key, provider keys, and `PG_PASSWORD`. cAdvisor also mounts `/var/run`, which holds the raw Docker socket and bypasses the proxy its comment says it uses. | `docker-compose.yml:149`, `:986`, `:903-914` | Move credentials to Compose `secrets:` with `*_FILE` where images support it, and drop the `/var/run` mount. |
| SOC-4 | Medium | Compose and config | The Xberg sandbox network holds its own clients: `litellm-prod`, `litellm-dev`, `openwebui`, and the unauthenticated `openwebui-xberg` API. The gateway sets `FORWARDED_ALLOW_IPS=*`, and the `X-OpenWebUI-User-*` mappings apply to every key, so any caller on that network with a key can spoof the client IP or end user. Traefik's header stripping is the only control. | `compose.gateway.yml:146`, `litellm/config.base.yaml:92-96` | One sandbox network per client pair, forwarded-IP trust limited to Traefik's subnet, and the header mappings limited to Open WebUI's key. |
| SOC-5 | Medium | Compose and config | Telemetry write endpoints are unauthenticated: Prometheus always enables `--web.enable-remote-write-receiver` (needed only by Open WebUI), and Alloy's OTLP receiver listens on `0.0.0.0:4317`. Any `internal` member can forge metrics or alerts. | `docker-compose.yml:824`, `alloy/config.alloy:109` | A dedicated telemetry network, and remote write only with the `openwebui` profile. |
| SOC-6 | Medium | Compose and config | **Unverified.** LiteLLM `/metrics` may be public. No configuration sets `require_auth_for_metrics_endpoint`, the Traefik router forwards every path, and the getting-started guide says the master key protects it. | `docker-compose.yml:192`, `docs/getting-started.md:219` | Set the flag explicitly, or block `/metrics` at Traefik. |
| SOC-7 | Medium | Python tooling | The release gate imports every contract. `maintenance.py` imports all stack contracts and `xberg_allowlist` on every run, and loading them puts `litellm/modules` first on `sys.path`. CI runs `release verify-changelog` through it, so a broken contract import blocks publishing, though `release.py` says it needs only the standard library. | `scripts/maintenance.py:22-47`, `scripts/stack_contracts/gateway.py:14`, `scripts/commands/release.py:27-28`, `.github/workflows/release.yml:44`, `.gitlab/ci/release.yml:32` | Import contracts lazily, inside the commands that use them. |
| SOC-8 | Medium | Cross-part | Supply-chain pin checks are split. About 120 lines of inline Python in a shell heredoc check Action SHA pins and GitLab image digests with regex YAML parsing and no unit test; the other pin checks live in `supply_chain.py`, and `doctor` never runs these. | `scripts/ci/validate.sh:78-206`, `scripts/stack_contracts/supply_chain.py` | Move them into `supply_chain.py`, with tests. |
| SOC-9 | Medium | CI, images, and docs | The private-docs check is built differently per platform: about 25 lines of inline `gh api` / `jq` on GitHub, `maintenance.py docs verify-private` on GitLab. Other sizeable inline logic: the Dependabot register push step and the release publish step. | `.github/workflows/docs.yml:79-104`, `.gitlab/ci/docs.yml:53`, `.github/workflows/dependabot-registers.yml:72-102`, `.github/workflows/release.yml:88-100` | Move each into `scripts/ci/` or a `verify-private --github` mode that both platforms call. |
| SOC-10 | Medium | CI, images, and docs | `ARCHITECTURE.md` gives a plain `docker compose --profile prod --profile dev up -d --wait` command that `SKILL.md` says reports the dev demo-data job as a failure, and it puts dev-host checks in a production guide. | `ARCHITECTURE.md:367`, `:375`, `SKILL.md:204-208` | Point to `maintenance.py up`, and move the dev checks to `docs/dev/`. |
| SOC-11 | Low | Compose and config | Traefik joins `internal` only to be scraped, and Grafana sets no `GF_ANALYTICS_*`, so it reports usage and checks for updates over the `edge` network. | `docker-compose.yml:141`, Grafana service | A scrape-only network for Traefik, and analytics off in Grafana. |

## Done well

- Preflight containers validate values and run with `network_mode: none`;
  `scripts/stack_contracts/` validates wiring. The two do not overlap.
- Socket proxies refuse `POST`, and only Traefik publishes host ports.
- `lens-storage`, `bge-m3-local`, the monitor networks, and `xberg-sandbox`
  are truly internal.
