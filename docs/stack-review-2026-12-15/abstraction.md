# Abstraction

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

Abstraction asks whether shared helpers exist and are used, whether callers
need to know another part's internals, and whether any layer adds nothing.
Part of the [stack review of 2026-12-15](README.md).

## Findings

| ID | Severity | Part | Finding | Where | Fix |
| --- | --- | --- | --- | --- | --- |
| ABS-1 | Medium | Python tooling | Commands call each other in two ways. The upgrade verifier imports the Lens status check in-process, but starts a whole `maintenance.py check pgvector` subprocess and gets only an exit code back. | `scripts/commands/verify_litellm_upgrade.py:41`, `:637` | Each check exposes a function that returns pass or fail results, and orchestrators call it. |
| ABS-2 | Medium | Cross-part | The upgrade checker rebuilds the gateway with `docker run` and copies its environment and mounts by hand ("As compose.gateway.yml sets them"). Only the image is taken from Compose. | `scripts/commands/check_litellm_upgrade_compatibility.py:503-517`, `compose.gateway.yml:26-27`, `:122-123` | Build the environment and volumes from `load_compose_config()["services"]["litellm-prod"]`. |
| ABS-3 | Low | Python tooling | `maintenance_contracts.py` is a leaky facade: its `__all__` re-exports about 100 names, including private ones such as `_is_root_user` and `_positive_int`, and some modules import `stack_contracts` directly. | `scripts/maintenance_contracts.py:137-243`, `scripts/commands/sync_image_registers.py` | Export public names only, and use one import path. |
| ABS-4 | Low | Python tooling | Shared helpers are bypassed: `release.py` prints to stderr instead of `LOG`, so nothing reaches `var/logs/`; `build_gpu_host_ca_bundle.py` has its own logging and exit path; the upgrade compatibility check imports `yaml` directly, skipping `stack_yaml`'s error message. | `scripts/commands/release.py:382-387`, `scripts/commands/build_gpu_host_ca_bundle.py:137-140`, `scripts/commands/check_litellm_upgrade_compatibility.py:184` | Use `LOG`, `run_main`, and `stack_yaml` everywhere. |
| ABS-5 | Low | Python tooling | The SVG safety check is not shared. `public_surface.py` screens SVGs only in the `.env.example` assets folder, while the docs build copies brand files from `branding.toml`'s `assets_dir` after only size and symlink checks. | `scripts/stack_contracts/public_surface.py:89-111`, `scripts/commands/build_docs.py:856-869`, `:1100-1105` | One brand-asset validator used by both. |
| ABS-6 | Low | CI, images, and docs | GitHub workflows repeat steps: the PyYAML install three times, the same path lists in two workflows, and seven near-identical `docker run` blocks. GitLab already reuses pieces through `extends`. | `.github/workflows/validate.yml:27-30`, `.github/workflows/gateway-modules.yml:45-48`, `.github/workflows/dependabot-registers.yml:50-53`, `.github/workflows/supply-chain.yml` | YAML anchors or a local composite action such as `run-in-image`. |
| ABS-7 | Low | Compose and config | `BGE_M3_API_BASE` accepts only one value, `http://bge-m3:8080/v1`, so it is a setting that callers must fill in but cannot change. | `compose.optional.yml:621` (at `810c859`) | Derive it inside Compose and remove the variable. |

## Done well

- The gateway uses `extends` layering and `x-` configuration fragments, and a
  contract checks that shared fragments match across files.
- GitLab CI reuses `.docker-in-docker`, `.supply-chain-rules`, and `.docs`.
- One YAML loader (`scripts/stack_yaml.py`, PyYAML imported only when
  needed), one rendered-Compose loader (`load_compose_config`), and one
  environment-file layering (`compose_command`).
- One subprocess helper (`maintenance_common.run`) with no shell, timeouts,
  and clean failures.
- `workflow_bindings` checks that commands use the shared contract helpers.
