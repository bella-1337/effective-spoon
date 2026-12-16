# Cohesion

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

Cohesion asks whether each module, file, or service does one job, and
whether each job has one owner. Part of the
[stack review of 2026-12-15](README.md).

## Findings

| ID | Severity | Part | Finding | Where | Fix |
| --- | --- | --- | --- | --- | --- |
| COH-1 | Medium | Python tooling | `verify_litellm_upgrade.py` (1567 lines) is mostly one `Suite` class with about 40 methods covering auth, isolation, pgvector, Presidio, SearXNG, Xberg, Lens, observability, and logs. Its constructor calls Docker and reads the environment, so it cannot be unit-tested. | `scripts/commands/verify_litellm_upgrade.py:176-189` | Split it into one module per area, with HTTP and Compose clients passed in. |
| COH-2 | Medium | Python tooling | `build_docs.py` (1642 lines, 84 definitions) holds git context, toolchain install, Mermaid rendering, branding and themes, a preview HTTP server, and private-site checks. `doctor` reaches into it for branding. | `scripts/commands/build_docs.py:390`, `:521`, `:753-1130`, `:1333`, `:1538`; `scripts/maintenance.py:199` | Move branding to its own module, used by `docs`, `doctor`, and the contracts. |
| COH-3 | Medium | Compose and config | The Xberg runtime is defined twice: the core block is repeated for `openwebui-xberg` (environment, proxy, DNS, limits). `http://xberg-egress-proxy:3128` appears 8 times, and the `XBERG_DNS_IP` default 4 times; it must sit inside `XBERG_SANDBOX_SUBNET`. The contract only checks that the images match. | `docker-compose.yml:397-463`, `compose.optional.yml:334-386`, `scripts/stack_contracts/compose.py:552` | An `xberg-base` service in its own file, used through `extends`, as the gateway already does. |
| COH-4 | Medium | Cross-part | The runtime-folder list exists in six copies with nothing tying them together, and the test copy is already stale (it lacks `var` and `security-*`). | `scripts/maintenance_common.py:59`, `.gitignore:23-40`, `mkdocs.yml:49-55`, `scripts/commands/build_docs.py:141-147`, `docs-site/Dockerfile.dockerignore:19-27`, `scripts/tests/test_build_docs.py:340` | One test that every list covers `RUNTIME_DIRS`. |
| COH-5 | Medium | Cross-part | The metrics textfile folder has three owners. node-exporter and the monitor mount a fixed `./var/security-metrics`, Python honours an `IMAGE_SECURITY_METRICS_DIR` / `--metrics-dir` override (whose output nobody scrapes), and the backup freshness metric ignores the override. | `docker-compose.yml:894`, `compose.optional.yml:949`, `scripts/commands/monitor_image_vulnerabilities.py:114`, `scripts/commands/install_image_security_schedule.py:349`, `scripts/commands/backup_databases.py:134` | One setting used by the mount and every writer, or remove the override. |
| COH-6 | Low | Python tooling | `xberg policy` and `xberg denylist` are built into `maintenance.py` instead of a command module, on top of `xberg_allowlist.py` (768 lines), whose name is out of date now that it also handles deny lists. | `scripts/maintenance.py:253-330`, `scripts/xberg_allowlist.py` | Move them to `scripts/commands/xberg.py`. |
| COH-7 | Low | Cross-part | The docs-build `docker run` is written twice. The GitHub workflow passes `DOCS_RELEASES`; `release.py` does not, so an override reaches one and not the other. | `.github/workflows/docs.yml:127-140`, `scripts/commands/release.py:259-272` | One shared helper. |
| COH-8 | Low | CI, images, and docs | Version numbers in prose go stale: "Trivy 0.76.2" in a diagram, LiteLLM `v1.108.9` in two guides. `generate image-registers` rewrites only the two register files. They match today. | `diagrams/08-image-security.mmd:12`, `docs/lens.md:44`, `docs/entra-sso-and-scim.md:17` | Drop versions from prose, or extend the generator. |
| COH-9 | Low | Cross-part | `gpu-host/deploy.py` copies the logging handlers and environment parser from `maintenance_common`. This is deliberate, since it is deployed alone, but nothing catches drift. | `gpu-host/deploy.py:90-174` | A test that compares the two. |

## Done well

- One command registry in `scripts/commands/__init__.py`, with all legacy
  script paths as identical thin wrappers.
- One source for the Xberg egress policy, rendered into eight files with a
  drift contract. It is the model for COH-3, COH-4, and COH-5.
