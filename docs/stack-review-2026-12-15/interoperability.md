# Interoperability

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

Interoperability asks whether the parts still work together: profiles alone
and combined, GitHub and GitLab, versions that must agree, and commands that
assume something another part provides. Part of the
[stack review of 2026-12-15](README.md).

## Findings

| ID | Severity | Part | Finding | Where | Fix |
| --- | --- | --- | --- | --- | --- |
| INT-1 | High | CI, images, and docs | The GitLab release can publish when Ruff or zizmor fail. `publish-release` waits only on the jobs in its `needs:` list, which leaves out `lint-python` and `audit-github-workflows`. GitHub gates on the whole `validate.yml`. | `.gitlab/ci/release.yml:10-18`, `.gitlab/ci/validate.yml:37`, `:61`, `.github/workflows/release.yml:46-57` | Add both jobs to `needs:` (`audit-github-workflows` as optional), and a test that compares the list with the validate jobs. |
| INT-2 | High | Cross-part | `xberg policy apply` leaves Open WebUI's extractor on the old policy. `openwebui-xberg` mounts the generated `security/xberg-config.toml`, but only `xberg-dns`, `xberg-egress-proxy`, and `xberg` are recreated. A tightened policy is not enforced for uploads until someone restarts `openwebui-xberg`; the policy guide does not say so. | `compose.optional.yml:347` (at `810c859`), `scripts/xberg_allowlist.py:79`, `scripts/maintenance.py:416`, `docs/xberg-egress-policy.md:228` | Add `openwebui-xberg` to `SANDBOX_SERVICES`, or derive the list from services that mount a generated file. |
| INT-3 | Medium | Compose and config | Three profiles fail when enabled alone: `openwebui` (`openwebui-xberg` depends on `xberg-egress-proxy`, which is only in `prod` and `dev`), `demo` (depends on `litellm-prod`), and `vector-store` (depends on `litellm-dev`). | `compose.optional.yml:374-378` (at `810c859`), `docker-compose.yml:222-224`, `:792-793` | Add the dependencies' profiles, mark them `required: false`, or document the combination. |
| INT-4 | Medium | CI, images, and docs | Pull requests that change some Dockerfiles do not trigger the image build and scan. `images.py` builds every Compose service with `build:`, but the path filters leave out `presidio/**`, `agents/**`, and `docs-site/Dockerfile*`; those are scanned only nightly, after merge. | `scripts/ci/images.py:10`, `.github/workflows/supply-chain.yml:15-54`, `.gitlab/ci/supply-chain.yml:9-28` | Add the paths on both platforms, or generate them from the Compose build contexts. |
| INT-5 | Medium | CI, images, and docs | Dependabot covers less than the docs say. Docker base images skip `/agents/weather` and `/gpu-host/decider`, which use the same Python digest as pgvector; `pip` covers only `/docs-site`, not `scripts/`, `agents/weather`, or `gpu-host/decider`. | `.github/dependabot.yml:50-92`, `docs/component-versions.md:138`, `docs/development-workflow.md:208-211` | Add those directories, or correct the docs. |
| INT-6 | Medium | CI, images, and docs | The dev container very likely cannot build the docs (not run). It has only Python 3.15 and sets `UV_PYTHON_PREFERENCE=only-system`, while the docs build asks uv for Python 3.13. Its Docker feature is 27.4 while CI uses 29.9.3, and CI only builds the container image. | `.devcontainer/Dockerfile:3`, `:16`, `scripts/commands/build_docs.py:111`, `:409`, `.github/workflows/devcontainer.yml:38`, `.gitlab/ci/devcontainer.yml:22` | Base the container on Python 3.13 or allow uv-managed Python, and run `validate.sh` and a docs build inside it in CI. |
| INT-7 | Medium | Python tooling | Running without uv is supported unevenly. `forward()` has a fallback, but `invoke()` (used by `upgrade preflight`) and the pgvector check go through `run_python_script`, which fails with "uv is required"; in-process runs of some checks fail at `import truststore`. | `scripts/commands/__init__.py:348-355`, `scripts/maintenance.py:147`, `scripts/commands/verify_litellm_upgrade.py:637` | Run nested commands in-process, or require one documented runtime. |
| INT-8 | Medium | Compose and config | Two LiteLLM releases (prod `v1.108.9`, dev `v1.114.0-dev.2`) share one base config, the gateway modules, and the entrypoint. `bge-m3-download` reuses the prod LiteLLM image as a Hugging Face downloader, and Dependabot ignores `*litellm*`. | `compose.gateway.yml:15-22`, `compose.optional.yml:653` (at `810c859`) | A contract that renders the base config against both images, and a small pinned image for the download job. |
| INT-9 | Low | Compose and config | Loki's healthcheck runs `loki -version`, so services that wait for it to be healthy gain nothing. | `docker-compose.yml:950` | Probe `/ready`. |
| INT-10 | Low | Compose and config | Prometheus scrapes `litellm-dev` and pgvector as static targets, while optional profiles use DNS discovery, so a production-only stack keeps targets that are always down. Prometheus also always joins `bge-m3-local`. | `litellm/prometheus.yml:12-26`, `docker-compose.yml:833` | Use `dns_sd_configs` for those jobs. |
| INT-11 | Low | CI, images, and docs | The GitLab CI files are never linted; `validate.sh` only checks that every file is included and every image is pinned. GitHub workflows get actionlint and zizmor. | `scripts/ci/validate.sh:120-206` | Validate against the GitLab CI schema, or run `glab ci lint`. |
| INT-12 | Low | CI, images, and docs | Undocumented platform gaps: build-provenance attestation exists only on GitHub (public repositories only), and neither platform uses the `CHANGELOG.md` entry as release notes. | `.github/workflows/release.yml:78-82` | Document the gaps, or attach the changelog section on both. |
| INT-13 | Low | CI, images, and docs | Some services are in no diagram: the `demo` profile's `litellm-demo-data-prod`, and `pgvector-migrate`, `pgvector-access-init`, and `pgvector-exporter`. | `docker-compose.yml:204-206`, `:676`, `:701`, `:871`, `diagrams/README.md:348` | Add them to `21-prod-profile.mmd` and `22-dev-profile.mmd`. |
| INT-14 | Low | Cross-part | `migrate-layout` prints plain `docker compose stop` / `up` hints that skip the `.env.optional` layering, so `image-security-monitor` would get the example `IMAGE_SECURITY_UID`. | `scripts/maintenance.py:228`, `:256`, `docs/environment-variables.md:376-378` | Print `maintenance.py up --profile security ...` instead. |
| INT-15 | Low | Cross-part | `.dockerignore` lines such as `!presidio/` re-include whole folders, so the per-file allowlist entries narrow nothing; `presidio/Dockerfile` copies `python-pins.txt`, which is not on the list. Same for `!scripts/`, `!security/`, `!grafana/`. Inferred from BuildKit's rules. | `.dockerignore:21`, `presidio/Dockerfile:8` | List files only, and add `python-pins.txt`. |
| INT-16 | Low | Cross-part | The "one image-security scheduler only" rule is not enforced: `security schedule install` does not refuse while the `security` profile runs, and `scan.lock` protects only when both use the default folders. | `docs/image-security.md:285` | Refuse to install the timer while the Compose scheduler runs. |
| INT-17 | Low | CI, images, and docs | `pgvector/Dockerfile` is the one image whose Python packages are not hash-locked, and its single-stage build keeps `build-essential` in the final image. | `pgvector/Dockerfile:12`, `:21-23` | Hashed requirements and a multi-stage build. |

## Done well

- The `-p` project name carries through to Traefik's constraint, its network,
  and Alloy's filter.
- Optional profiles use DNS-discovered probes and `required: false`
  dependencies, and required variables are guarded with `:?`.
- Every service name that a script passes to `docker compose` exists in
  Compose, and no script hard-codes a container name.
- Exit codes are consistent across commands: 128 plus the signal number, 130
  on Ctrl-C, and 1 on errors, with tracebacks kept in the log file.
