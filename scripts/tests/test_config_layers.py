from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "litellm" / "modules"))

import config_layers  # noqa: E402


def read_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


class ConfigLayersTests(unittest.TestCase):
    def test_merge_recurses_into_mappings_extends_lists_and_replaces_scalars(self) -> None:
        base = {
            "include": ["a.yaml"],
            "litellm_settings": {"request_timeout": 30, "callbacks": ["x"], "keep": True},
        }
        overlay = {
            "include": ["b.yaml"],
            "litellm_settings": {"request_timeout": 60, "callbacks": ["y"]},
            "vector_store_registry": [{"name": "v"}],
        }
        self.assertEqual(
            config_layers.merge(base, overlay),
            {
                "include": ["a.yaml", "b.yaml"],
                "litellm_settings": {"request_timeout": 60, "callbacks": ["x", "y"], "keep": True},
                "vector_store_registry": [{"name": "v"}],
            },
        )
        self.assertEqual(base["litellm_settings"]["callbacks"], ["x"], "merge must not change the base")

    def test_layered_reads_the_named_base_next_to_the_config(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "config.base.yaml").write_text('{"model_list": [{"model_name": "base"}]}', encoding="utf-8")
            (root / "config.dev.yaml").write_text(
                '{"x-extends": "config.base.yaml", "model_list": [{"model_name": "dev"}]}', encoding="utf-8"
            )
            config = config_layers.layered(root / "config.dev.yaml", read_json)
        self.assertEqual(config, {"model_list": [{"model_name": "base"}, {"model_name": "dev"}]})

    def test_layered_refuses_other_directories_and_cycles(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("../outside.yaml", "sub/config.yaml", "", 7):
                with self.subTest(base=name):
                    (root / "config.yaml").write_text(json.dumps({"x-extends": name}), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "same directory"):
                        config_layers.layered(root / "config.yaml", read_json)
            (root / "a.yaml").write_text('{"x-extends": "b.yaml"}', encoding="utf-8")
            (root / "b.yaml").write_text('{"x-extends": "a.yaml"}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "extends itself"):
                config_layers.layered(root / "a.yaml", read_json)

    def test_repository_profiles_extend_the_shared_base(self) -> None:
        for name in ("config.prod.yaml", "config.dev.yaml"):
            with self.subTest(config=name):
                source = (ROOT / "litellm" / name).read_text(encoding="utf-8")
                self.assertIn("\nx-extends: config.base.yaml\n", "\n" + source)


if __name__ == "__main__":
    unittest.main()
