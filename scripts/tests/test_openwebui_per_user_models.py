"""Tests for openwebui/per_user_models.py."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "openwebui" / "per_user_models.py"
spec = importlib.util.spec_from_file_location("per_user_models", SCRIPT)
assert spec and spec.loader
per_user_models = importlib.util.module_from_spec(spec)
spec.loader.exec_module(per_user_models)


class PerUserModelsTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.package = Path(directory.name)
        for name in {edit[0] for edit in per_user_models.EDITS}:
            path = self.package / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("".join(old for file, old, _ in per_user_models.EDITS if file == name), encoding="utf-8")

    def read(self) -> dict[str, str]:
        return {name: (self.package / name).read_text(encoding="utf-8") for name, _, _ in per_user_models.EDITS}

    def test_applies_every_edit_once(self) -> None:
        self.assertEqual(per_user_models.apply(self.package), len(per_user_models.EDITS))
        for name, old, new in per_user_models.EDITS:
            self.assertIn(new, self.read()[name])
            self.assertNotIn(old, self.read()[name])

    def test_a_restarted_container_is_left_alone(self) -> None:
        per_user_models.apply(self.package)
        before = self.read()
        self.assertEqual(per_user_models.apply(self.package), 0)
        self.assertEqual(self.read(), before)

    def test_a_changed_version_is_refused_without_a_partial_edit(self) -> None:
        path = self.package / per_user_models.EDITS[-1][0]
        path.write_text("something else\n", encoding="utf-8")
        before = self.read()
        with self.assertRaisesRegex(ValueError, "does not match"):
            per_user_models.apply(self.package)
        self.assertEqual(self.read(), before)

    def test_an_ambiguous_line_is_refused(self) -> None:
        path = self.package / per_user_models.EDITS[-1][0]
        path.write_text(path.read_text(encoding="utf-8") * 2, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "does not match"):
            per_user_models.apply(self.package)


if __name__ == "__main__":
    unittest.main()
