from __future__ import annotations

import importlib.util
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))


def load_script(name: str) -> ModuleType:
    path = SCRIPTS / name
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"could not load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class BackupDeploymentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.module = load_script("commands/backup_databases.py")

    def run_backup(
        self, running: set[str], created: set[str], missing: frozenset[str] = frozenset()
    ) -> tuple[str, MagicMock, int]:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            publish = MagicMock()
            with (
                patch.object(sys, "argv", ["backup-databases.py"]),
                patch.object(self.module, "require_docker"),
                patch.object(self.module, "compose"),
                patch.object(self.module, "safe_output_root", return_value=root),
                patch.object(self.module, "service_is_running", side_effect=lambda name: name in running),
                patch.object(self.module, "service_is_created", side_effect=lambda name: name in created),
                patch.object(
                    self.module,
                    "database_exists",
                    side_effect=lambda _service, database: 1 if database in missing else 0,
                ),
                patch.object(
                    self.module,
                    "dump_database",
                    side_effect=lambda _service, _database, destination: destination.write_bytes(b"dump"),
                ),
                patch.object(self.module, "publish_success_metric", publish),
                patch.object(self.module, "prune_old_backups"),
            ):
                code = 0
                try:
                    self.module.main()
                except SystemExit as error:
                    code = int(error.code or 0)
                metadata = next(root.glob("litellm-stack-*/metadata.txt")).read_text(encoding="utf-8")
        return metadata, publish, code

    def test_a_database_whose_service_was_never_created_is_not_a_partial_backup(self) -> None:
        metadata, publish, code = self.run_backup(running={"postgres"}, created={"postgres"})
        self.assertEqual(code, 0)
        self.assertIn("databases_not_deployed=vector_store\n", metadata)
        self.assertIn("databases_skipped=\n", metadata)
        publish.assert_called_once()

    def test_a_created_but_stopped_database_service_still_makes_the_backup_partial(self) -> None:
        metadata, publish, code = self.run_backup(
            running={"postgres"}, created={"postgres", "vector-postgres"}
        )
        self.assertEqual(code, 3)
        self.assertIn("databases_skipped=vector_store:service-unavailable\n", metadata)
        publish.assert_not_called()

    def test_an_existing_openwebui_database_is_backed_up(self) -> None:
        metadata, publish, code = self.run_backup(
            running={"postgres", "vector-postgres"}, created={"postgres", "vector-postgres"}
        )
        self.assertEqual(code, 0)
        self.assertIn(
            "databases_backed_up=litellm_prod,litellm_dev,vector_store,openwebui\n", metadata
        )
        publish.assert_called_once()

    def test_a_missing_openwebui_database_without_its_service_is_not_deployed(self) -> None:
        metadata, publish, code = self.run_backup(
            running={"postgres", "vector-postgres"},
            created={"postgres", "vector-postgres"},
            missing=frozenset({"openwebui"}),
        )
        self.assertEqual(code, 0)
        self.assertIn("databases_not_deployed=openwebui\n", metadata)
        self.assertIn("databases_skipped=\n", metadata)
        publish.assert_called_once()

    def test_a_missing_openwebui_database_with_its_service_makes_the_backup_partial(self) -> None:
        metadata, publish, code = self.run_backup(
            running={"postgres", "vector-postgres"},
            created={"postgres", "vector-postgres", "openwebui"},
            missing=frozenset({"openwebui"}),
        )
        self.assertEqual(code, 3)
        self.assertIn("databases_skipped=openwebui:database-not-found\n", metadata)
        publish.assert_not_called()


class RestoreSafetyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.module = load_script("commands/restore_databases.py")
        self.archive_dir = tempfile.TemporaryDirectory()
        self.archive = Path(self.archive_dir.name) / "database.dump"
        self.archive.write_bytes(b"archive")

    def tearDown(self) -> None:
        self.archive_dir.cleanup()

    def test_successful_restore_preserves_previous_database(self) -> None:
        renames: list[tuple[str, str]] = []
        with (
            patch.object(self.module, "service_is_running", return_value=True),
            patch.object(
                self.module,
                "compose_from_file",
                return_value=SimpleNamespace(returncode=0),
            ),
            patch.object(
                self.module,
                "postgres_command",
                side_effect=[True, True, True],
            ),
            patch.object(self.module, "compose_capture", return_value="3"),
            patch.object(
                self.module, "container_environment", return_value="litellm"
            ),
            patch.object(
                self.module,
                "database_exists",
                side_effect=[True, False],
            ),
            patch.object(
                self.module,
                "rename_database",
                side_effect=lambda _service, source, destination: (
                    renames.append((source, destination)) or True
                ),
            ),
        ):
            self.assertTrue(
                self.module.restore_database("postgres", "litellm_prod", self.archive)
            )

        self.assertEqual(renames[0][0], "litellm_prod")
        self.assertIn("_pre_restore_", renames[0][1])
        self.assertIn("_restore_", renames[1][0])
        self.assertEqual(renames[1][1], "litellm_prod")

    def test_failed_post_promotion_check_restores_previous_database(self) -> None:
        renames: list[tuple[str, str]] = []
        with (
            patch.object(self.module, "service_is_running", return_value=True),
            patch.object(
                self.module,
                "compose_from_file",
                return_value=SimpleNamespace(returncode=0),
            ),
            patch.object(
                self.module,
                "postgres_command",
                side_effect=[True, True, False],
            ),
            patch.object(self.module, "compose_capture", return_value="3"),
            patch.object(
                self.module, "container_environment", return_value="litellm"
            ),
            patch.object(
                self.module,
                "database_exists",
                side_effect=[True, False],
            ),
            patch.object(
                self.module,
                "rename_database",
                side_effect=lambda _service, source, destination: (
                    renames.append((source, destination)) or True
                ),
            ),
        ):
            self.assertFalse(
                self.module.restore_database("postgres", "litellm_prod", self.archive)
            )

        self.assertEqual(renames[-1][1], "litellm_prod")
        self.assertIn("_pre_restore_", renames[-1][0])

    def test_openwebui_is_restored_as_its_own_role(self) -> None:
        commands: list[tuple[str, ...]] = []
        restores: list[list[str]] = []

        def restore(arguments: list[str], _archive: Path, check: bool) -> SimpleNamespace:
            restores.append(arguments)
            return SimpleNamespace(returncode=0)

        with (
            patch.object(self.module, "service_is_running", return_value=True),
            patch.object(self.module, "compose_from_file", side_effect=restore),
            patch.object(self.module, "role_exists", return_value=True),
            patch.object(
                self.module,
                "postgres_command",
                side_effect=lambda _service, *arguments: commands.append(arguments) or True,
            ),
            patch.object(self.module, "compose_capture", return_value="3"),
            patch.object(self.module, "container_environment", return_value="litellm"),
            patch.object(self.module, "database_exists", side_effect=[True, False]),
            patch.object(self.module, "rename_database", return_value=True),
        ):
            self.assertTrue(
                self.module.restore_database("postgres", "openwebui", self.archive)
            )

        createdb = next(command for command in commands if command[0] == "createdb")
        self.assertEqual(createdb[1:3], ("--owner", "openwebui"))
        grants = next(command for command in commands if command[0] == "psql")
        self.assertIn("REVOKE ALL ON DATABASE", " ".join(grants))
        self.assertIn('TO "openwebui"', " ".join(grants))
        self.assertIn("--role", restores[-1])
        self.assertEqual(restores[-1][restores[-1].index("--role") + 1], "openwebui")

    def test_openwebui_restore_stops_without_its_role(self) -> None:
        with (
            patch.object(self.module, "service_is_running", return_value=True),
            patch.object(
                self.module, "compose_from_file", return_value=SimpleNamespace(returncode=0)
            ),
            patch.object(self.module, "role_exists", return_value=False),
            patch.object(self.module, "postgres_command") as command,
        ):
            self.assertFalse(
                self.module.restore_database("postgres", "openwebui", self.archive)
            )
        command.assert_not_called()

    def test_rename_terminates_stale_sessions_before_alter(self) -> None:
        calls: list[list[str]] = []

        def capture(arguments: list[str], check: bool) -> SimpleNamespace:
            self.assertFalse(check)
            calls.append(arguments)
            return SimpleNamespace(returncode=0)

        with (
            patch.object(self.module, "container_environment", return_value="litellm"),
            patch.object(self.module, "compose", side_effect=capture),
        ):
            self.assertTrue(
                self.module.rename_database(
                    "postgres", "litellm_prod", "litellm_prod_pre_restore_123"
                )
            )

        self.assertIn("pg_terminate_backend", calls[0][-1])
        self.assertIn("ALTER DATABASE", calls[1][-1])

    def test_restore_requires_known_database_clients_stopped(self) -> None:
        checked: list[str] = []

        with patch.object(
            self.module,
            "service_is_running",
            side_effect=lambda service: checked.append(service) or False,
        ):
            self.module.require_application_services_stopped()

        self.assertEqual(checked, list(self.module.RESTORE_DATABASE_CLIENTS))

        with patch.object(
            self.module,
            "service_is_running",
            side_effect=lambda service: service == "litellm-pgvector",
        ):
            with self.assertRaisesRegex(RuntimeError, "litellm-pgvector"):
                self.module.require_application_services_stopped()


class DashboardSupplyChainTests(unittest.TestCase):
    def test_all_provisioned_dashboards_are_valid_json(self) -> None:
        root = SCRIPTS.parent
        dashboards = list((root / "grafana" / "dashboards").glob("*/*.json"))
        self.assertGreaterEqual(len(dashboards), 5)
        for path in dashboards:
            document = json.loads(path.read_text(encoding="utf-8"))
            self.assertTrue(document.get("uid"), path)
            self.assertTrue(document.get("title"), path)
            self.assertIsInstance(document.get("panels"), list, path)

    def test_management_roi_uses_environment_managed_config(self) -> None:
        path = (
            SCRIPTS.parent
            / "grafana"
            / "dashboards"
            / "litellm-management"
            / "litellm-management.json"
        )
        document = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(document["title"], "LiteLLM Management Summary")
        variables = {item["name"]: item for item in document["templating"]["list"]}
        self.assertEqual(set(variables), {"DS_PG"})
        sql = "\n".join(
            target.get("rawSql", "")
            for panel in document["panels"]
            for target in panel.get("targets", [])
        )
        self.assertIn('"LiteLLM_ManagementROIConfig"', sql)
        self.assertIn("minutes_saved_per_request", sql)
        self.assertIn("minutes_saved_per_session", sql)
        self.assertIn("COUNT(DISTINCT NULLIF(session_id, ''))", sql)
        self.assertNotIn("${roi_", sql)

    def test_dashboard_sources_are_immutable_and_checksummed(self) -> None:
        module = load_script("commands/fetch_dashboards.py")
        for url, _relative, checksum in module.DASHBOARDS:
            self.assertNotIn("/latest/", url)
            self.assertNotIn("/main/", url)
            self.assertRegex(checksum, r"^[0-9a-f]{64}$")

    def test_fetched_dashboard_is_readable_by_grafana(self) -> None:
        module = load_script("commands/fetch_dashboards.py")
        content = b'{"title":"test"}'
        response = MagicMock()
        response.__enter__.return_value.read.return_value = content
        response.__exit__.return_value = False

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(module, "ROOT", Path(directory)),
            patch.object(
                module,
                "DASHBOARDS",
                (
                    (
                        "https://example.invalid/dashboard.json",
                        "test/dashboard.json",
                        hashlib.sha256(content).hexdigest(),
                    ),
                ),
            ),
            patch.object(module.urllib.request, "urlopen", return_value=response),
            patch.object(sys, "argv", ["fetch-dashboards.py"]),
        ):
            module.main()
            destination = (
                Path(directory) / "grafana" / "dashboards" / "test" / "dashboard.json"
            )
            self.assertEqual(os.stat(destination).st_mode & 0o777, 0o644)


if __name__ == "__main__":
    unittest.main()
