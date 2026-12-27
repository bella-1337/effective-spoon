from __future__ import annotations

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import sys

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

import maintenance_common as common  # noqa: E402
import maintenance_contracts as contracts  # noqa: E402
import stack_contracts.compose as compose_contracts  # noqa: E402
import stack_contracts.supply_chain as supply_chain_contracts  # noqa: E402
import xberg_allowlist  # noqa: E402


class MaintenanceContractTests(unittest.TestCase):
    def test_compose_render_rejects_unsafe_default_optional_environment(self) -> None:
        for kind in ("symlink", "directory"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                optional = root / ".env.optional"
                if kind == "symlink":
                    target = root / "target.env"
                    target.write_text("OPTIONAL=value\n", encoding="utf-8")
                    optional.symlink_to(target)
                else:
                    optional.mkdir()

                with patch.object(compose_contracts, "ROOT", root), patch.object(
                    compose_contracts, "compose_capture"
                ) as compose_capture:
                    with self.assertRaisesRegex(
                        common.ScriptError, "environment file is unsafe.*install -m 600"
                    ):
                        contracts.load_compose_config(root / ".env")

                compose_capture.assert_not_called()

    def test_compose_render_selects_default_optional_environment(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for present, expected in ((False, ".env.optional.example"), (True, ".env.optional")):
                if present:
                    (root / ".env.optional").write_text("OPTIONAL=value\n", encoding="utf-8")
                with self.subTest(present=present), patch.object(
                    compose_contracts, "ROOT", root
                ), patch.object(
                    compose_contracts, "compose_capture", return_value='{"services": {}}'
                ) as compose_capture:
                    contracts.load_compose_config(root / ".env")

                arguments = compose_capture.call_args.args[0]
                self.assertEqual(arguments[3], root / expected)

    def test_compose_render_enables_every_profile_once(self) -> None:
        with patch.object(
            compose_contracts,
            "compose_capture",
            return_value='{"services": {}}',
        ) as compose_capture:
            config = contracts.load_compose_config(
                Path("/tmp/test.env"),
                Path("/tmp/test.optional.env"),
            )

        self.assertEqual(config, {"services": {}})
        arguments = compose_capture.call_args.args[0]
        self.assertEqual(
            [
                arguments[index + 1]
                for index, argument in enumerate(arguments)
                if argument == "--profile"
            ],
            list(contracts.COMPOSE_PROFILES),
        )
        self.assertEqual(
            arguments[:4],
            [
                "--env-file",
                Path("/tmp/test.env"),
                "--env-file",
                Path("/tmp/test.optional.env"),
            ],
        )
        self.assertEqual(arguments[-3:], ["config", "--format", "json"])

    def test_backup_metric_is_valid_prometheus_text(self) -> None:
        metric = contracts.backup_freshness_metrics(123)

        self.assertIn(
            f"# TYPE {contracts.BACKUP_FRESHNESS_METRIC} gauge",
            metric,
        )
        self.assertTrue(metric.endswith(f"{contracts.BACKUP_FRESHNESS_METRIC} 123\n"))
        with self.assertRaises(ValueError):
            contracts.backup_freshness_metrics(-1)

    def test_restore_contracts_generate_safe_names_and_session_cleanup(self) -> None:
        self.assertEqual(
            contracts.restore_database_names("litellm_prod", 42),
            ("litellm_prod_restore_42", "litellm_prod_pre_restore_42"),
        )
        self.assertIn(
            "pg_terminate_backend",
            contracts.terminate_database_connections_sql("litellm_prod"),
        )
        self.assertIn("litellm-pgvector", contracts.RESTORE_DATABASE_CLIENTS)
        self.assertIn("pgvector-exporter", contracts.RESTORE_DATABASE_CLIENTS)
        with self.assertRaises(ValueError):
            contracts.restore_database_names("litellm-prod", 42)
        with self.assertRaises(ValueError):
            contracts.terminate_database_connections_sql("litellm_prod'; DROP")

    def test_rollback_override_requires_known_services_and_immutable_images(self) -> None:
        image = "registry.example/litellm@sha256:" + ("a" * 64)
        override = contracts.render_rollback_override(
            ["litellm-prod"], {"litellm-prod": image}
        )

        self.assertTrue(override.startswith(contracts.ACTIVE_ROLLBACK_MARKER + "\n"))
        self.assertIn(f"    image: {image}\n", override)
        with self.assertRaises(ValueError):
            contracts.render_rollback_override(
                ["unknown"], {"unknown": image}
            )
        with self.assertRaises(ValueError):
            contracts.render_rollback_override(
                ["litellm-prod"], {"litellm-prod": "litellm:latest"}
            )

    def test_alert_uids_are_parsed_from_provisioning_documents(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            alert_file = Path(directory) / "rules.yml"
            alert_file.write_text(
                "groups:\n  - rules:\n      - uid: first-rule\n      - uid: second_rule\n",
                encoding="utf-8",
            )

            self.assertEqual(
                contracts.alert_rule_uids(Path(directory)),
                {"first-rule", "second_rule"},
            )

    def test_traefik_dynamic_config_must_not_route_to_searxng(self) -> None:
        exposed = (
            "http:\n  services:\n    search:\n      loadBalancer:\n"
            "        servers:\n          - url: http://SearXNG:8080\n"
        )
        self.assertEqual(
            contracts.traefik_dynamic_config_failures(exposed),
            ["Traefik dynamic configuration must not route to internal-only SearXNG"],
        )
        self.assertEqual(
            contracts.traefik_dynamic_config_failures(
                "# searxng stays internal-only\ntls:\n  certificates: []\n"
            ),
            [],
        )

    def test_repository_contracts_detect_disconnected_workflows(self) -> None:
        with patch.object(contracts.runpy, "run_path", return_value={}):
            failures = contracts.validate_repository_contracts()

        self.assertTrue(
            any("disconnected from shared contracts" in failure for failure in failures),
            failures,
        )

    def write_runtime_lifecycle_fixture(self, root: Path) -> None:
        (root / "security").mkdir()
        (root / "security" / "runtime-lifecycle.toml").write_text(
            """[[runtime]]
name = "pgvector-python"
dockerfile = "pgvector/Dockerfile"
base_image = "python:3.11-slim-bookworm"
series = "3.11"
review_on = 2027-04-01
support_ends = 2027-10-01
owner = "stack maintainers"
runbook = "docs/image-security.md#runtime-lifecycle-upgrades"
dependabot_directory = "/pgvector"
dependabot_dependency = "python"
security_notes = [
  "Dependabot supplies same-series patch security updates.",
  "Vulnerability scanners do not make unsupported runtimes safe.",
  "Series migrations follow the upgrade runbook before support ends.",
]
""",
            encoding="utf-8",
        )
        (root / "pgvector").mkdir()
        (root / "pgvector" / "Dockerfile").write_text(
            f"FROM python:3.11-slim-bookworm@sha256:{'a' * 64}\n",
            encoding="utf-8",
        )
        (root / ".github").mkdir()
        (root / ".github" / "dependabot.yml").write_text(
            """version: 2
updates:
  - package-ecosystem: docker
    directory: /pgvector
    schedule:
      interval: weekly
    ignore:
      - dependency-name: python
        update-types:
          - version-update:semver-major
          - version-update:semver-minor
""",
            encoding="utf-8",
        )

    def test_runtime_lifecycle_keeps_patch_updates_and_forces_series_review(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_runtime_lifecycle_fixture(root)
            self.assertEqual(
                contracts.runtime_lifecycle_failures(root, date(2026, 11, 7)),
                [],
            )
            self.assertEqual(
                contracts.runtime_lifecycle_failures(root, date(2027, 4, 1)),
                [
                    "Runtime pgvector-python upgrade review was due on 2027-04-01, "
                    "before support ends on 2027-10-01; complete "
                    "docs/image-security.md#runtime-lifecycle-upgrades"
                ],
            )
            self.assertEqual(
                contracts.runtime_lifecycle_failures(root, date(2027, 10, 1)),
                [
                    "Runtime pgvector-python passed its support end on 2027-10-01; "
                    "complete docs/image-security.md#runtime-lifecycle-upgrades immediately"
                ],
            )

            policy = root / "security" / "runtime-lifecycle.toml"
            policy.write_text(
                policy.read_text(encoding="utf-8").replace(
                    "security_notes = [",
                    'security_notes = [\n  "",',
                ),
                encoding="utf-8",
            )
            self.assertIn(
                "Runtime lifecycle policy for pgvector-python needs security notes for "
                "patch updates, scanner limits, and series migration",
                contracts.runtime_lifecycle_failures(root, date(2026, 11, 7)),
            )

            dependabot = root / ".github" / "dependabot.yml"
            dependabot.write_text(
                dependabot.read_text(encoding="utf-8")
                + "          - version-update:semver-patch\n",
                encoding="utf-8",
            )
            self.assertIn(
                "Dependabot lifecycle rule for pgvector-python must allow patch security updates",
                contracts.runtime_lifecycle_failures(root, date(2026, 11, 7)),
            )

    def test_runtime_lifecycle_detects_untracked_base_image_change(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_runtime_lifecycle_fixture(root)
            (root / "pgvector" / "Dockerfile").write_text(
                f"FROM python:3.12-slim-bookworm@sha256:{'b' * 64}\n",
                encoding="utf-8",
            )

            self.assertEqual(
                contracts.runtime_lifecycle_failures(root, date(2026, 11, 7)),
                [
                    "Runtime lifecycle base image for pgvector-python is "
                    "python:3.11-slim-bookworm, but pgvector/Dockerfile uses "
                    "python:3.12-slim-bookworm"
                ],
            )


    def test_gpu_host_images_and_model_revisions_feed_the_licence_register(self) -> None:
        image = "registry.example.test/gpu/runtime:1.2.3"
        compose_revision, deploy_revision = "1" * 40, "2" * 40
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_register_fixture(root, ["python:3.11", "base:1"], "")
            (root / "gpu-host").mkdir(exist_ok=True)
            (root / contracts.GPU_HOST_COMPOSE).write_text(
                f"services:\n  model:\n    image: {image}@sha256:{'c' * 64}\n"
                f"    command: [--revision, {compose_revision}]\n",
                encoding="utf-8",
            )
            (root / "gpu-host" / "deploy.py").write_text(
                f'MODEL_REVISION = "{deploy_revision}"\n', encoding="utf-8"
            )

            images, failures = contracts.auxiliary_images(root)
            self.assertEqual(failures, [])
            self.assertIn(image, images)
            self.assertEqual(
                contracts.licence_register_failures({}, root),
                [
                    f"Licence register has no row for image {image}",
                    f"Licence register does not record pinned model revision {compose_revision}",
                    f"Licence register does not record pinned model revision {deploy_revision}",
                ],
            )

            (root / "docs" / "third-party-licences.md").unlink()
            (root / "docs").rmdir()
            self.write_register_fixture(
                root,
                ["python:3.11", "base:1", image],
                f"`{compose_revision}` `{deploy_revision}`\n",
            )
            self.assertEqual(contracts.licence_register_failures({}, root), [])

    def test_gateways_must_extend_the_shared_definition(self) -> None:
        gateway = (SCRIPTS.parent / "compose.gateway.yml").read_text(encoding="utf-8")
        core = (SCRIPTS.parent / "docker-compose.yml").read_text(encoding="utf-8")
        self.assertEqual(contracts.gateway_extension_failures(core, gateway), [])

        drifted = core.replace(
            "  litellm-dev:\n    extends:\n",
            "  litellm-dev:\n    restart: always\n    extends:\n",
        ).replace("      service: litellm-gateway\n", "      service: other\n", 1)
        failures = contracts.gateway_extension_failures(drifted, "services: {}\n")
        for expected in (
            "must define the litellm-gateway service",
            "litellm-prod must extend litellm-gateway",
            "litellm-dev redefines shared gateway settings; change them in compose.gateway.yml: restart",
        ):
            self.assertTrue(any(expected in failure for failure in failures), (expected, failures))

    def test_shared_compose_fragments_must_match_across_include(self) -> None:
        fragments = "".join(
            f"{key}: &{key.removeprefix('x-')}\n  value: 1\n\n"
            for key in contracts.SHARED_COMPOSE_FRAGMENTS
        )
        self.assertEqual(
            contracts.shared_compose_fragment_failures(
                "name: stack\n" + fragments, "# optional\n" + fragments
            ),
            [],
        )

        drifted = fragments.replace(
            "x-resources-small: &resources-small\n  value: 1",
            "x-resources-small: &resources-small\n  value: 2",
        )
        missing = fragments.replace("x-default-logging:", "x-other-logging:")
        self.assertEqual(
            contracts.shared_compose_fragment_failures(fragments, drifted),
            [
                "Shared Compose fragment x-resources-small differs between "
                "docker-compose.yml and compose.optional.yml"
            ],
        )
        self.assertEqual(
            contracts.shared_compose_fragment_failures(fragments, missing),
            ["Shared Compose fragment x-default-logging is missing from compose.optional.yml"],
        )

    def test_public_hostnames_must_not_be_hard_coded(self) -> None:
        env_examples = {
            ".env.example": {
                "STACK_DOMAIN": "example.test",
                "LITELLM_PROD_HOST": "llm.${STACK_DOMAIN}",
                "LITELLM_DEV_HOST": "llm-dev.example.test",
            },
            ".env.optional.example": {
                "GRAFANA_HOST": "grafana.${STACK_DOMAIN}",
                "LENS_HOST": "lens.${STACK_DOMAIN}",
            },
        }
        failures = contracts.public_hostname_source_failures(
            {
                "docker-compose.yml": "name: stack\n"
                "x: Host(`${LITELLM_PROD_HOST:-llm.example.test}`)\n",
                "compose.optional.yml": "y: ${GRAFANA_HOST:?Set GRAFANA_HOST in .env.optional}\n",
            },
            env_examples,
        )

        self.assertEqual(
            failures,
            [
                "docker-compose.yml hard-codes a public hostname fallback: "
                "${LITELLM_PROD_HOST:-llm.example.test}",
                "docker-compose.yml does not require STACK_DOMAIN",
                "LITELLM_DEV_HOST example must derive from ${STACK_DOMAIN}",
                "OPENWEBUI_HOST must be defined in exactly one environment example",
                "DOCS_HOST must be defined in exactly one environment example",
            ],
        )

    def test_rendered_traefik_hosts_must_be_dns_names(self) -> None:
        services = {
            "litellm-prod": {
                "labels": {"traefik.http.routers.litellm-prod.rule": "Host(`llm.`)"}
            },
            "grafana": {
                "labels": ["traefik.http.routers.grafana.rule=Host(`grafana.corp.internal`)"]
            },
        }

        self.assertEqual(
            contracts.public_hostname_failures(services),
            [
                "litellm-prod Traefik rule has an invalid public hostname 'llm.'; "
                "set STACK_DOMAIN or the matching *_HOST variable"
            ],
        )

    def test_branding_uses_only_native_litellm_inputs(self) -> None:
        def service(**environment: str) -> dict[str, object]:
            return {
                "environment": environment,
                "volumes": [{"target": "/app/branding", "read_only": True}],
            }

        valid = {
            "UI_LOGO_PATH": "/app/branding/logo.png",
            "UI_LOGO_PATH_DARK": "https://cdn.corp.example/logo-dark.svg",
            "LITELLM_FAVICON_URL": "/app/branding/favicon.png",
        }
        self.assertEqual(
            contracts.branding_failures({"litellm-prod": service(**valid)}), []
        )
        failures = contracts.branding_failures(
            {
                "litellm-dev": {
                    "environment": {**valid, "UI_LOGO_PATH": "/etc/passwd", "LITELLM_FAVICON_URL": "http://x.test/f.png"},
                    "volumes": [{"target": "/app/branding", "read_only": False}],
                }
            }
        )
        self.assertEqual(
            failures,
            [
                "litellm-dev must mount the brand asset directory read-only at /app/branding",
                "litellm-dev UI_LOGO_PATH must be an https:// URL or a file under /app/branding/",
                "litellm-dev LITELLM_FAVICON_URL must be an https:// URL or a file under /app/branding/",
            ],
        )

    def test_brand_example_files_must_be_raster_images_litellm_serves(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            assets = root / "brand"
            assets.mkdir()
            (assets / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\nrest")
            (assets / "logo.svg").write_text("<svg><script>x</script></svg>", encoding="utf-8")
            (assets / "favicon.svg").write_text("<svg/>", encoding="utf-8")
            failures = contracts.brand_asset_failures(
                root,
                {
                    "BRAND_ASSETS_DIR": "./brand",
                    "UI_LOGO_PATH": "/app/branding/logo.png",
                    "UI_LOGO_PATH_DARK": "/app/branding/missing.png",
                    "LITELLM_FAVICON_URL": "/app/branding/favicon.svg",
                },
            )
            outside = contracts.brand_asset_failures(root, {"BRAND_ASSETS_DIR": "../elsewhere"})

        self.assertEqual(
            failures,
            [
                "UI_LOGO_PATH_DARK example file is missing: ./brand/missing.png",
                "LITELLM_FAVICON_URL example file is not a PNG, JPEG, GIF, WEBP, or ICO image "
                "that LiteLLM can serve: ./brand/favicon.svg",
                "Brand SVG contains scriptable content: brand/logo.svg",
            ],
        )
        self.assertEqual(
            outside, ["BRAND_ASSETS_DIR in .env.example must be a repository-relative directory"]
        )

    def write_register_fixture(self, root: Path, rows: list[str], revisions: str) -> None:
        (root / "docs").mkdir()
        (root / "docs" / "third-party-licences.md").write_text(
            "# Register\n\n## Runtime images\n\n| Image | Licence |\n| --- | --- |\n"
            + "".join(f"| `{row}` | MIT |\n" for row in rows)
            + "\n## Models\n\n"
            + revisions,
            encoding="utf-8",
        )
        for relative, base in (
            ("pgvector/Dockerfile", "python:3.11@sha256:" + "a" * 64),
            ("docs-site/Dockerfile", "base:1"),
            ("security/image-monitor.Dockerfile", "base:1 AS builder"),
            ("presidio/Dockerfile", "base:1"),
            ("browser/Dockerfile", "python:3.11@sha256:" + "a" * 64),
            ("docs-site/Dockerfile", "base:1 AS build"),
            ("gpu-host/decider/Dockerfile", "python:3.11@sha256:" + "a" * 64),
        ):
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"FROM {base}\n", encoding="utf-8")

    def test_licence_register_must_match_images_and_model_pins(self) -> None:
        revision = "5" * 40
        services = {
            "app": {"image": "example/app:1.0@sha256:" + "b" * 64},
            "model": {"image": "vllm/vllm:1", "command": ["--revision", revision]},
            "tools": {
                "image": "local-tools:0.1.0",
                "build": {
                    "labels": {"org.opencontainers.image.revision": "c" * 40},
                    "additional_contexts": {"upstream": "https://example.test/x.git#" + "c" * 40},
                },
            },
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_register_fixture(
                root,
                ["example/app:1.0", "vllm/vllm:1", "local-tools:0.1.0", "python:3.11", "base:1"],
                f"`{revision}`\n",
            )
            self.assertEqual(contracts.licence_register_failures(services, root), [])

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_register_fixture(root, ["example/app:0.9", "vllm/vllm:1", "python:3.11", "base:1"], "")
            services["tools"]["build"]["labels"]["org.opencontainers.image.revision"] = "d" * 40
            failures = contracts.licence_register_failures(services, root)
        self.assertEqual(
            failures,
            [
                "Licence register has no row for image example/app:1.0",
                "Licence register has no row for image local-tools:0.1.0",
                "Licence register lists an image the stack no longer uses: example/app:0.9",
                f"Licence register does not record pinned model revision {revision}",
                "Build revision label of tools does not match its pinned upstream context",
            ],
        )

    def test_licence_register_rows_may_start_with_profile_badges(self) -> None:
        source = (
            "## Runtime images\n\n"
            "| Image | Services |\n| --- | --- |\n"
            '| <span class="profile profile-dev">dev</span> `example/dev:1` | `dev` |\n'
            '| <span class="profile profile-prod">prod</span> '
            '<span class="profile profile-openwebui">openwebui</span> `example/ui:2` | `ui` |\n'
            "| `example/core:3` | `core` |\n"
            '| <span class="profile profile-lens">lens</span> `a` and `b` (notes) | `x` |\n'
        )
        self.assertEqual(
            supply_chain_contracts.register_image_rows(source),
            {"example/dev:1", "example/ui:2", "example/core:3"},
        )

    def test_build_revision_check_ignores_local_additional_contexts(self) -> None:
        services = {
            "docs": {
                "image": "local-docs:0.2.0",
                "build": {
                    "labels": {"org.opencontainers.image.revision": "unknown"},
                    "additional_contexts": {"git-history": ".git"},
                },
            },
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_register_fixture(root, ["local-docs:0.2.0", "python:3.11", "base:1"], "")
            self.assertEqual(contracts.licence_register_failures(services, root), [])

    def test_licence_register_is_required(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(
                contracts.licence_register_failures({}, Path(directory)),
                ["Licence register is missing or unsafe: docs/third-party-licences.md"],
            )

    def test_version_table_must_match_images(self) -> None:
        services = {
            "app": {"image": "example/app:1.0@sha256:" + "b" * 64},
            "db": {"image": "postgres:16"},
        }
        rows = (
            "| App | `1.0` | `example/app` | `app` (core) |\n"
            "| PostgreSQL | `16` | `postgres` | `db` (core) |\n"
            "| Python | `3.11` | `python` | Base |\n"
            "| Base | `1` | `base` | Base |\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_register_fixture(root, [], "")
            table = root / contracts.VERSION_TABLE
            table.write_text(
                "# Versions\n\n| Component | Version | Image | Used by |\n| --- | --- | --- | --- |\n" + rows,
                encoding="utf-8",
            )
            self.assertEqual(contracts.version_table_failures(services, root), [])

            table.write_text(rows.replace("`1.0`", "`0.9`"), encoding="utf-8")
            self.assertEqual(
                contracts.version_table_failures(services, root),
                [
                    "Version table has no row for image example/app:1.0",
                    "Version table lists an image the stack no longer uses: example/app:0.9",
                ],
            )

            table.unlink()
            self.assertEqual(
                contracts.version_table_failures(services, root),
                ["Version table is missing or unsafe: docs/component-versions.md"],
            )


    def test_own_images_require_consistent_oci_labels(self) -> None:
        labels = {
            f"org.opencontainers.image.{key}": value
            for key, value in {
                "vendor": "example.test",
                "title": "tools",
                "description": "Tools",
                "version": "0.1.0",
                "revision": "abc123",
                "licenses": "MIT",
                "base.name": "base:1",
                "created": "",
                "source": "",
                "url": "",
            }.items()
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "tools.Dockerfile").write_text(
                "FROM helper:2 AS helper\nFROM base:1@sha256:" + "a" * 64 + "\n",
                encoding="utf-8",
            )
            config = {
                "x-stack-domain": "example.test",
                "services": {
                    "tools": {
                        "image": "registry.example.test/tools:0.1.0",
                        "build": {"dockerfile": "tools.Dockerfile", "labels": dict(labels)},
                    },
                    "upstream": {"image": "postgres:16"},
                },
            }
            self.assertEqual(contracts.own_image_label_failures(config, root), [])

            build = config["services"]["tools"]["build"]
            build["labels"]["org.opencontainers.image.vendor"] = "other.test"
            build["labels"]["org.opencontainers.image.version"] = "0.2.0"
            build["labels"]["org.opencontainers.image.base.name"] = "helper:2"
            self.assertEqual(
                contracts.own_image_label_failures(config, root),
                [
                    "Vendor label of tools must equal STACK_DOMAIN",
                    "Version label of tools must equal its image tag",
                    "Base-name label of tools must equal the final FROM image of its Dockerfile",
                ],
            )

            del build["labels"]["org.opencontainers.image.revision"]
            del build["labels"]["org.opencontainers.image.source"]
            build["labels"]["org.opencontainers.image.title"] = " "
            self.assertEqual(
                contracts.own_image_label_failures(config, root),
                ["Locally built image of tools lacks OCI labels: title, revision, source"],
            )

    def test_remote_build_context_must_pin_commit_named_by_labels(self) -> None:
        commit = "b" * 40
        labels = {
            f"org.opencontainers.image.{key}": value
            for key, value in {
                "vendor": "example.test",
                "title": "upstream-service",
                "description": "Upstream service",
                "version": "1.0.0-rc.1",
                "revision": commit,
                "licenses": "MIT",
                "base.name": "upstream/base",
                "created": "",
                "source": "https://example.test/upstream",
                "url": "https://example.test/upstream",
            }.items()
        }
        build = {
            "context": f"https://example.test/upstream.git#{commit}",
            "dockerfile": "deploy/runtime/Dockerfile",
            "labels": labels,
        }
        config = {
            "x-stack-domain": "example.test",
            "services": {"remote": {"image": "upstream-service:1.0.0-rc.1", "build": build}},
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertEqual(contracts.own_image_label_failures(config, root), [])

            labels["org.opencontainers.image.revision"] = "c" * 40
            self.assertEqual(
                contracts.own_image_label_failures(config, root),
                ["Revision label of remote must equal its pinned build-context commit"],
            )

            for context in (
                "https://example.test/upstream.git#main",
                "https://example.test/upstream.git",
                "git@example.test:upstream.git#" + commit[:12],
            ):
                with self.subTest(context=context):
                    build["context"] = context
                    self.assertEqual(
                        contracts.own_image_label_failures(config, root),
                        ["Remote build context of remote must pin a full 40-character commit"],
                    )

        self.assertIsNone(contracts.remote_build_revision({"context": "."}))
        self.assertEqual(
            contracts.remote_build_revision({"context": f"git@example.test:x/y.git#{commit}"}),
            commit,
        )

    def test_licence_register_records_remote_build_commits(self) -> None:
        commit = "e" * 40
        services = {
            "remote": {
                "image": "upstream-service:1.0",
                "build": {"context": f"https://example.test/upstream.git#{commit}"},
            }
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_register_fixture(root, ["upstream-service:1.0", "python:3.11", "base:1"], "")
            self.assertEqual(
                contracts.licence_register_failures(services, root),
                [
                    "Licence register does not record the pinned source commit of remote: "
                    + commit
                ],
            )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_register_fixture(
                root, ["upstream-service:1.0", "python:3.11", "base:1"], f"`{commit}`\n"
            )
            self.assertEqual(contracts.licence_register_failures(services, root), [])


class EdgeAndAbuseContractTests(unittest.TestCase):
    """Regression guards for the DDoS, MITM, and prompt-injection hardening."""

    REPO = SCRIPTS.parent

    def test_repository_strips_every_trusted_identity_header(self) -> None:
        traefik = (self.REPO / "traefik" / "dynamic.yml").read_text(encoding="utf-8")
        configs = {
            name: (self.REPO / "litellm" / name).read_text(encoding="utf-8")
            for name in ("config.base.yaml", "config.prod.yaml", "config.dev.yaml")
        }
        self.assertIn(
            "X-OpenWebUI-User-Id",
            contracts.gateway_identity_headers(configs["config.base.yaml"]),
        )
        self.assertEqual(contracts.identity_header_strip_failures(traefik, configs), [])

    def test_identity_header_without_edge_strip_is_rejected(self) -> None:
        traefik = (
            "http:\n  middlewares:\n    edge-strip-identity-headers:\n      headers:\n"
            "        customRequestHeaders:\n          X-OpenWebUI-User-Id: \"\"\n"
        )
        gateway = (
            "general_settings:\n  user_header_name: X-Legacy-User\n  user_header_mappings:\n"
            "    - header_name: X-OpenWebUI-User-Id\n      litellm_user_role: internal_user\n"
            "    - header_name: X-OpenWebUI-User-Email\n      litellm_user_role: customer\n"
        )
        failures = contracts.identity_header_strip_failures(traefik, {"prod": gateway})
        self.assertEqual(len(failures), 2, failures)
        self.assertTrue(any("X-OpenWebUI-User-Email" in failure for failure in failures))
        self.assertTrue(any("X-Legacy-User" in failure for failure in failures))

    def _copy_policy_files(self, root: Path) -> None:
        for relative in (
            "security/xberg-destinations.toml",
            "security/xberg-egress-squid.conf",
            *(str(path) for path in xberg_allowlist.GENERATED_FILES),
            "docker-compose.yml",
            "compose.gateway.yml",
            "litellm/config.base.yaml",
            "litellm/config.prod.yaml",
            "litellm/config.dev.yaml",
            "docs/dev-to-prod-promotion-register.md",
            *(
                str(path.relative_to(self.REPO))
                for path in sorted((self.REPO / "litellm" / "modules" / "capabilities").glob("*.yaml"))
            ),
            "litellm/modules/guardrails/presidio.yaml",
            "litellm/modules/guardrails/prompt-injection.yaml",
        ):
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text((self.REPO / relative).read_text(encoding="utf-8"), encoding="utf-8")

    def _replace(self, path: Path, old: str, new: str) -> None:
        source = path.read_text(encoding="utf-8")
        self.assertIn(old, source)
        path.write_text(source.replace(old, new, 1), encoding="utf-8")

    def test_traefik_edge_hardening_rejects_weak_tls_and_missing_limits(self) -> None:
        weak = (
            "tls:\n  options:\n    default:\n      minVersion: VersionTLS10\n"
            "      cipherSuites:\n        - TLS_ECDHE_RSA_WITH_AES_128_CBC_SHA\n"
        )
        failures = contracts.traefik_edge_hardening_failures(weak)
        for expected in (
            "require TLS 1.2",
            "AEAD-only",
            "HSTS",
            "edge-rate-limit",
        ):
            self.assertTrue(any(expected in failure for failure in failures), (expected, failures))

    def test_compose_rejects_removed_edge_controls(self) -> None:
        hardened = {
            "traefik": {
                "command": [
                    "--entrypoints.websecure.http.middlewares="
                    "edge-security-headers@file,edge-strip-identity-headers@file,"
                    "edge-rate-limit@file,edge-in-flight@file",
                    "--providers.docker.constraints=Label(`com.docker.compose.project`,`litellm-stack`)",
                ],
                "cap_drop": ["NET_RAW"],
            },
            "litellm-prod": {"cap_drop": ["NET_RAW"]},
            "presidio-analyzer": {"environment": {"WORKERS": "2", "GUNICORN_CMD_ARGS": "--preload"}},
            "presidio-anonymizer": {"environment": {"WORKERS": "2"}},
        }
        self.assertEqual(contracts.edge_and_abuse_compose_failures(hardened), [])

        regressed = {
            "traefik": {
                "command": [
                    "--entrypoints.websecure.http.middlewares=edge-security-headers@file",
                    "--entrypoints.websecure.forwardedheaders.insecure=true",
                ]
            },
            "litellm-prod": {},
            "presidio-analyzer": {"environment": {"WORKERS": "1"}},
        }
        failures = contracts.edge_and_abuse_compose_failures(regressed)
        for expected in (
            "edge-rate-limit",
            "forwarded headers",
            "own Compose project",
            "traefik must drop NET_RAW",
            "litellm-prod must drop NET_RAW",
            "presidio-analyzer needs at least two workers",
            "presidio-analyzer must preload its models",
        ):
            self.assertTrue(any(expected in failure for failure in failures), (expected, failures))

    def test_xberg_policy_rejects_file_access_plain_http_and_open_dns(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._copy_policy_files(root)
            self.assertEqual(contracts.xberg_sandbox_policy_failures(root), [])

            security = root / "security"
            self._replace(security / "xberg-config.toml", "allow_file_uris = false", "allow_file_uris = true")
            self._replace(security / "xberg-config.toml", 'scheme_allowlist = ["https"]', 'scheme_allowlist = ["https", "http"]')
            self._replace(
                security / "xberg-egress-squid.conf",
                "http_access deny !CONNECT\n",
                "acl Safe_ports port 80\n",
            )
            self._replace(
                security / "xberg-egress-squid.conf",
                "include /etc/squid/xberg-egress-policy.conf\n",
                "",
            )
            self._replace(security / "xberg-egress-policy.conf", "http_access deny xberg_ip_literal\n", "")
            self._replace(security / "xberg-dns-zones.conf", 'include "/etc/bind/denylists/lists.conf";', "")
            self._replace(security / "xberg-dns.conf", 'zone "xberg-deny-lists";', "")
            self._replace(
                root / "docker-compose.yml",
                "    dns:\n      - \"${XBERG_DNS_IP:-172.29.0.53}\"\n    depends_on:\n      xberg-dns:",
                "    depends_on:\n      xberg-dns:",
            )

            failures = contracts.xberg_sandbox_policy_failures(root)
        for expected in (
            "local path and file://",
            "HTTPS CONNECT",
            "plaintext port 80",
            "name policy before resolving",
            "refuse IP-literal destinations",
            "both deny response-policy zones",
            "refuse to start without the downloaded deny lists",
            "only https:// URLs",
            "through the sandbox resolver",
            "differ from security/xberg-destinations.toml",
        ):
            self.assertTrue(any(expected in failure for failure in failures), (expected, failures))

    def test_xberg_allowlist_mode_keeps_dns_deny_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._copy_policy_files(root)
            security = root / "security"
            self._replace(security / "xberg-destinations.toml", 'mode = "denylist"', 'mode = "allowlist"')
            xberg_allowlist.write_rendered(root)
            self.assertEqual(contracts.xberg_sandbox_policy_failures(root), [])

            self._replace(security / "xberg-dns-zones.conf", "type primary;", "type hint;")
            self._replace(security / "xberg-egress-policy.conf", "http_access deny !xberg_allowed\n", "")
            # A hand edit to one generated allowlist is drift, even when the
            # name matches: the leading dot widens Squid to every subdomain.
            (security / "xberg-egress-allowlist.txt").write_text(".docs.xberg.io\n", encoding="utf-8")

            failures = contracts.xberg_sandbox_policy_failures(root)
        for expected in (
            "authoritative empty root",
            "deny unlisted names in allowlist mode",
            "differ from security/xberg-destinations.toml",
        ):
            self.assertTrue(any(expected in failure for failure in failures), (expected, failures))

    def test_alloy_drops_openwebui_url_named_spans(self) -> None:
        self.assertEqual(contracts.alloy_openwebui_failures(self.REPO), [])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "alloy/config.alloy"
            target.parent.mkdir(parents=True)
            target.write_text((self.REPO / "alloy/config.alloy").read_text(encoding="utf-8"), encoding="utf-8")
            self._replace(target, " and kind != SPAN_KIND_SERVER", " and kind == SPAN_KIND_INTERNAL")
            failures = contracts.alloy_openwebui_failures(root)
        self.assertTrue(any("non-server spans" in failure for failure in failures), failures)

    def test_grafana_keeps_litellm_and_openwebui_folders_apart(self) -> None:
        self.assertEqual(contracts.grafana_folder_failures(self.REPO), [])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for relative in (
                "grafana/dashboards/dashboards.yml",
                "grafana/alerting/image-security.yml",
                "grafana/alerting/openwebui.yml",
            ):
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text((self.REPO / relative).read_text(encoding="utf-8"), encoding="utf-8")
            self._replace(root / "grafana/dashboards/dashboards.yml", "foldersFromFilesStructure: false", "foldersFromFilesStructure: true")
            self._replace(root / "grafana/alerting/image-security.yml", "folder: LiteLLM", "folder: Security")
            self._replace(root / "grafana/alerting/openwebui.yml", "folder: Open WebUI", "folder: LiteLLM")
            self._replace(root / "grafana/dashboards/dashboards.yml", "path: /etc/grafana/dashboards/openwebui", "path: /etc/grafana/provisioning/dashboards/openwebui")
            failures = contracts.grafana_folder_failures(root)
        self.assertTrue(any("folder per dashboard directory" in failure for failure in failures), failures)
        self.assertTrue(any("image-security.yml must use the LiteLLM folder, not Security" in failure for failure in failures), failures)
        self.assertTrue(any("openwebui.yml must use the Open WebUI folder, not LiteLLM" in failure for failure in failures), failures)
        self.assertTrue(any("outside the LiteLLM provider's path" in failure for failure in failures), failures)

    def test_grafana_home_dashboard_is_the_provisioned_stack_health(self) -> None:
        self.assertEqual(contracts.grafana_home_dashboard_failures(self.REPO), [])
        home = "grafana/dashboards/stack-health/stack-health.json"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for relative in ("docker-compose.yml", home):
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text((self.REPO / relative).read_text(encoding="utf-8"), encoding="utf-8")
            self._replace(root / home, '"uid": "stack-health"', '"uid": "other"')
            failures = contracts.grafana_home_dashboard_failures(root)
            self.assertTrue(any("must be the stack-health dashboard" in failure for failure in failures), failures)
            self._replace(
                root / "docker-compose.yml",
                "/etc/grafana/provisioning/dashboards/stack-health/stack-health.json",
                "/etc/grafana/provisioning/dashboards/../stack-health.json",
            )
            failures = contracts.grafana_home_dashboard_failures(root)
            self.assertTrue(any("is not a file in grafana/dashboards/" in failure for failure in failures), failures)
            self._replace(
                root / "docker-compose.yml",
                "GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH: /etc/grafana/provisioning/dashboards/../stack-health.json",
                "",
            )
            failures = contracts.grafana_home_dashboard_failures(root)
        self.assertTrue(any("GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH" in failure for failure in failures), failures)

    def test_service_status_panel_and_cadvisor_follow_compose(self) -> None:
        listed = contracts.status_panel_services(
            json.loads((self.REPO / "grafana/dashboards/stack-health/stack-health.json").read_text(encoding="utf-8"))
        )
        self.assertIn("litellm-prod", listed)
        groups = contracts.status_panel_groups(
            json.loads((self.REPO / "grafana/dashboards/stack-health/stack-health.json").read_text(encoding="utf-8"))
        )
        self.assertGreater(len(groups), 1)
        self.assertEqual(sum(len(names) for names in groups.values()), len(listed))
        services = {
            name: {"restart": "unless-stopped"} for name in listed
        }
        services["postgres-init"] = {"restart": "no"}
        services["cadvisor"] = {
            "restart": "unless-stopped",
            "command": ["--docker=tcp://alloy-docker-proxy:2375"],
            "networks": {"internal": None, "alloy-monitor": None},
            "depends_on": {"alloy-docker-proxy": {"condition": "service_healthy"}},
        }
        services["alloy-docker-proxy"] = {"restart": "unless-stopped", "environment": {"INFO": "1", "POST": "0"}}
        self.assertEqual(contracts.service_status_failures(services, self.REPO), [])

        services["new-service"] = {"restart": "unless-stopped"}
        del services["loki"]
        services["cadvisor"]["networks"] = {"internal": None}
        services["alloy-docker-proxy"]["environment"] = {"POST": "0"}
        failures = contracts.service_status_failures(services, self.REPO)
        self.assertTrue(any("miss services: new-service" in failure for failure in failures), failures)
        self.assertTrue(any("list unknown services: loki" in failure for failure in failures), failures)
        self.assertTrue(any("cAdvisor must read Docker metadata" in failure for failure in failures), failures)
        self.assertTrue(any("must allow Docker /info" in failure for failure in failures), failures)

    def test_grafana_teams_channel_stays_env_only_and_critical_only(self) -> None:
        self.assertEqual(contracts.grafana_notification_failures(self.REPO), [])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for relative in ("grafana/notifications/teams.yml", "docker-compose.yml", ".env.example"):
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text((self.REPO / relative).read_text(encoding="utf-8"), encoding="utf-8")
            teams = root / "grafana/notifications/teams.yml"
            self._replace(teams, "url: $GRAFANA_TEAMS_WEBHOOK_URL", "url: https://example.webhook.office.com/x")
            self._replace(teams, '["severity", "=", "critical"]', '["severity", "=~", "critical|warning"]')
            self._replace(root / ".env.example", "GRAFANA_TEAMS_WEBHOOK_URL=\n", "GRAFANA_TEAMS_WEBHOOK_URL=https://example.invalid/x\n")
            self._replace(root / "docker-compose.yml", 'entrypoint: ["/bin/sh", "/etc/grafana/stack/start.sh"]', "")
            failures = contracts.grafana_notification_failures(root)
        for expected in (
            "read its URL from GRAFANA_TEAMS_WEBHOOK_URL",
            "must not contain a literal URL",
            "only severity=critical",
            "grafana/start.sh in a tmpfs",
            "leave GRAFANA_TEAMS_WEBHOOK_URL empty",
        ):
            self.assertTrue(any(expected in failure for failure in failures), (expected, failures))

    def test_litellm_guardrails_reject_missing_injection_screen_and_limits(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._copy_policy_files(root)
            self.assertEqual(contracts.litellm_guardrail_failures(root), [])

            modules = root / "litellm" / "modules" / "guardrails"
            (modules / "prompt-injection.yaml").unlink()
            self._replace(
                modules / "presidio.yaml",
                "presidio_analyze_chunk_size_bytes: 100000",
                "presidio_analyze_chunk_size_bytes: 500000",
            )
            self._replace(
                root / "litellm" / "config.base.yaml",
                "    max_parallel_requests: 32\n",
                "",
            )

            failures = contracts.litellm_guardrail_failures(root)
        for expected in (
            "default-on prompt-injection guardrail",
            "200 KB or less",
            "config.prod.yaml must set default per-key request limits",
        ):
            self.assertTrue(any(expected in failure for failure in failures), (expected, failures))

    def test_capabilities_name_their_register_entry_and_exist(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._copy_policy_files(root)
            self.assertEqual(contracts.capability_failures(root), [])
            capability = root / "litellm" / "modules" / "capabilities" / "semantic-cache.yaml"
            self._replace(capability, "register: D2P-006", "register: D2P-999")
            self._replace(root / "litellm" / "config.dev.yaml", "  - xberg-index\n", "  - xberg-index\n  - unknown-thing\n")
            failures = contracts.capability_failures(root)
        for expected in (
            "capability semantic-cache must name its dev-to-prod register entry",
            "config.dev.yaml lists capability unknown-thing, which has no module",
        ):
            self.assertTrue(any(expected in failure for failure in failures), (expected, failures))

    def test_creation_defaults_live_only_in_the_shared_base(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._copy_policy_files(root)
            self.assertEqual(contracts.creation_default_failures(root), [])
            self.assertEqual(contracts.profile_config_failures(root), [])

            base = root / "litellm" / "config.base.yaml"
            self._replace(base, "    rpm_limit: 6000\n", "")
            self._replace(base, "    user_role: internal_user\n", "    user_role: proxy_admin\n")
            dev = root / "litellm" / "config.dev.yaml"
            self._replace(dev, "litellm_settings:\n", "litellm_settings:\n  default_team_params:\n    max_budget: 900\n")
            self._replace(root / "litellm" / "config.prod.yaml", "x-extends: config.base.yaml\n", "")

            failures = contracts.creation_default_failures(root) + contracts.profile_config_failures(root)
        for expected in (
            "config.base.yaml must set litellm_settings.default_team_params",
            "config.base.yaml default_internal_user_params must default new users to internal_user",
            "litellm_settings.default_team_params belongs in config.base.yaml only, not in config.dev.yaml",
            "litellm/config.prod.yaml must start with x-extends: config.base.yaml",
        ):
            self.assertTrue(any(expected in failure for failure in failures), (expected, failures))

if __name__ == "__main__":
    unittest.main()
