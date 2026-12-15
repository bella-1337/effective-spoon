from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

from commands import sync_image_registers as sync  # noqa: E402

LICENCES = """# Third-party licences

## Runtime images

| Image | Used by | Licence | Type | Notes |
| --- | --- | --- | --- | --- |
| `grafana/grafana:13.3.1` | `grafana` (core) | AGPL-3.0 | Strong copyleft | Pinned since 13.3.1. |
| <span class="profile profile-lens">lens</span> `clickhouse/clickhouse-server:26.9.29.5` | `lens-clickhouse` (lens) | Apache-2.0 | Permissive | 26.9 series. |

## External services

| `grafana/grafana:13.3.1` is mentioned here but is not a register row. |
"""

VERSIONS = """# Component versions

| Component | Version | Image | Used by |
| --- | --- | --- | --- |
| Grafana | `13.3.1` | `grafana/grafana` | `grafana` (core) |
| ClickHouse | `26.9.29.5` | `clickhouse/clickhouse-server` | `lens-clickhouse` (lens) |
"""


class PlanTests(unittest.TestCase):
    def test_pairs_one_stale_row_with_its_replacement(self) -> None:
        renames, left = sync.plan_renames({"grafana/grafana:13.3.1", "redis:7.4.11"}, {"grafana/grafana:13.4.0", "redis:7.4.11"})
        self.assertEqual(renames, {"grafana/grafana:13.3.1": "grafana/grafana:13.4.0"})
        self.assertEqual(left, [])

    def test_leaves_new_removed_and_ambiguous_images_to_a_person(self) -> None:
        renames, left = sync.plan_renames(
            {"old/gone:1", "python:3.11-slim", "python:3.13-slim"},
            {"new/image:1", "python:3.11.9-slim", "python:3.13.1-slim"},
        )
        self.assertEqual(renames, {})
        self.assertEqual(len(left), 3)
        self.assertTrue(any("new image" in item and "new/image:1" in item for item in left))
        self.assertTrue(any("no longer pinned" in item and "old/gone:1" in item for item in left))
        self.assertTrue(any(item.startswith("python: cannot pair") for item in left))

    def test_splits_registry_ports_from_tags(self) -> None:
        self.assertEqual(sync.split_reference("localhost:5000/team/app:1.2"), ("localhost:5000/team/app", "1.2"))
        self.assertEqual(sync.split_reference("localhost:5000/team/app"), ("localhost:5000/team/app", ""))
        self.assertEqual(sync.split_reference("redis:7.4.12"), ("redis", "7.4.12"))


class RewriteTests(unittest.TestCase):
    renames = {
        "grafana/grafana:13.3.1": "grafana/grafana:13.4.0",
        "clickhouse/clickhouse-server:26.9.29.5": "clickhouse/clickhouse-server:26.11.13.2",
    }

    def test_licence_register_changes_only_the_image_cell_of_register_rows(self) -> None:
        updated = sync.rewrite_licence_register(LICENCES, self.renames)
        self.assertIn("| `grafana/grafana:13.4.0` | `grafana` (core) | AGPL-3.0 | Strong copyleft | Pinned since 13.3.1. |", updated)
        self.assertIn("lens</span> `clickhouse/clickhouse-server:26.11.13.2` |", updated)
        # Text outside the image sections keeps the old reference.
        self.assertIn("| `grafana/grafana:13.3.1` is mentioned here", updated)

    def test_version_table_changes_only_the_tag_cell(self) -> None:
        updated = sync.rewrite_version_table(VERSIONS, self.renames)
        self.assertIn("| Grafana | `13.4.0` | `grafana/grafana` | `grafana` (core) |", updated)
        self.assertIn("| ClickHouse | `26.11.13.2` | `clickhouse/clickhouse-server` |", updated)

    def test_sync_writes_both_registers_and_reports_the_rest(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "docs").mkdir()
            (root / "docs" / "third-party-licences.md").write_text(LICENCES, encoding="utf-8")
            (root / "docs" / "component-versions.md").write_text(VERSIONS, encoding="utf-8")
            pins = {"grafana/grafana:13.4.0", "clickhouse/clickhouse-server:26.11.13.2"}
            original = sync.pinned_images
            sync.pinned_images = lambda _root: pins
            try:
                changes, left = sync.sync(root, write=False)
                self.assertEqual(len(changes), 4)
                self.assertEqual(left, [])
                self.assertIn("13.3.1", (root / "docs" / "component-versions.md").read_text(encoding="utf-8"))
                sync.sync(root, write=True)
                again, _ = sync.sync(root, write=False)
            finally:
                sync.pinned_images = original
            self.assertEqual(again, [])
            self.assertIn("`13.4.0`", (root / "docs" / "component-versions.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
