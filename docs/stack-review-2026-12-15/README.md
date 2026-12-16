---
document_type: architecture-review
reviewed_date: 2026-12-15
reviewed_commit: 810c859
scope: whole repository
---

# Stack architecture review — 2026-12-15

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

This review looks at the whole repository against five points: collisions,
cohesion, separation of concerns, interoperability, and abstraction. Each
point has its own page. It is a read-only review: nothing was changed to fix
these findings.

| Point | Page | High | Medium | Low |
| --- | --- | ---: | ---: | ---: |
| Collisions | [Collisions](collisions.md) | 1 | 5 | 8 |
| Cohesion | [Cohesion](cohesion.md) | 0 | 5 | 4 |
| Separation of concerns | [Separation of concerns](separation-of-concerns.md) | 3 | 7 | 1 |
| Interoperability | [Interoperability](interoperability.md) | 2 | 6 | 9 |
| Abstraction | [Abstraction](abstraction.md) | 0 | 2 | 5 |
| **Total** | | **6** | **25** | **27** |

## Scope and method

The repository was split into four parts, and each part was reviewed against
all five points:

| Part | What it covers |
| --- | --- |
| Compose and config | `docker-compose.yml`, `compose.gateway.yml`, `compose.optional.yml`, `.env.example`, `.env.optional.example`, and the service configuration in `traefik/`, `litellm/`, `presidio/`, `searxng/`, `alloy/`, `loki/`, `grafana/`, `pgvector/`, `gpu-host/`, `lens/`, `agents/`, `security/` |
| Python tooling | `scripts/`: `maintenance.py`, `maintenance_common.py`, `maintenance_contracts.py`, `scripts/commands/`, `scripts/stack_contracts/`, the legacy wrappers, `scripts/ci/`, `scripts/tests/` |
| CI, images, and docs | `.github/`, `.gitlab-ci.yml`, `.gitlab/`, every Dockerfile, `.devcontainer/`, linter configuration, `mkdocs.yml`, `docs-site/`, `docs/`, `diagrams/`, the root guides, `branding/` |
| Cross-part seams | How the parts above depend on each other: names, ports, paths, and environment variables that one part defines and another assumes |

- Every finding was confirmed by reading the cited lines. A finding that could
  not be confirmed says **unverified**.
- Profile combinations were rendered with `docker compose ... config` and the
  example environment files only, so no real secret was rendered.
- No stack was started and no test suite was run.
- Line numbers refer to commit `810c859`. The working tree also had
  uncommitted Open WebUI SSO and `DOCS_RELEASES` changes; line numbers in
  `compose.optional.yml` refer to `810c859`, not to those changes.
- The superseded [stack review of 2026-10-26](../../STACK-REVIEW-2026-10-26-COMMIT-7f611c8.md)
  was not used as input.

These findings were also re-checked by hand after the part reviews:
the backup and restore database lists, the `truststore` dependency gap, the
`internal` network, the shared dev and prod credentials, the cAdvisor
`/var/run` mount, the Loki healthcheck, the Prometheus remote-write flag, the
GitLab release `needs:` list, the dev container Python, the
`SANDBOX_SERVICES` list, and `LENS_HOST`.

## Fix first

1. **SOC-1 to SOC-3:** give the dev gateway its own master key
   and database role, make the `internal` network internal, and stop passing
   credentials as environment variables that the Docker API proxies expose.
2. **INT-1:** make the GitLab release wait for `lint-python`
   and `audit-github-workflows`.
3. **INT-2:** restart `openwebui-xberg` when the Xberg policy is
   applied.
4. **COL-1:** define the backup database list once, so a new
   database cannot make backups unrestorable.
5. **INT-3:** make the `openwebui`, `demo`, and `vector-store`
   profiles start on their own, or document that they need `prod` or `dev`.

## Done well

- **Pinning:** every pulled image is pinned by digest, every GitHub Action
  by SHA, and every GitLab image through a digest-pinned `*_IMAGE` variable;
  `scripts/ci/validate.sh` enforces the last two.
- **Names:** no container, Traefik router, service, middleware, volume, or
  profile name clashes, and no variable is defined in both environment
  examples.
- **One command registry:** `scripts/commands/__init__.py` holds every
  command, alias, and legacy script path, and tests check it.
- **One source for the Xberg egress policy:** `security/xberg-destinations.toml`
  renders eight files, and a contract catches drift.
- **One loader:** YAML goes through `scripts/stack_yaml.py`, rendered Compose
  through `load_compose_config`, and environment-file layering through
  `compose_command`.
- **Validation split:** preflight containers validate values, and
  `scripts/stack_contracts/` validates wiring, without overlap.
- **Hardening:** socket proxies refuse `POST`, preflight jobs run with
  `network_mode: none`, only Traefik publishes host ports, and CI uses
  `persist-credentials: false` with least-privilege permissions.
- **Shared CI scripts:** `scripts/ci/static-checks.sh`, `validate.sh`, and
  `docs.sh` run on both GitHub and GitLab with the same images.
