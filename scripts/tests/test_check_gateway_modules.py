from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))


def load_script() -> object:
    spec = importlib.util.spec_from_file_location("check_gateway_modules", SCRIPTS / "commands" / "check_gateway_modules.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class GatewayModuleCheckTests(unittest.TestCase):
    def setUp(self) -> None:
        try:
            import yaml  # noqa: F401
        except ModuleNotFoundError:
            self.skipTest("PyYAML is not installed")
        self.module = load_script()

    def test_references_are_found_anywhere_in_a_config(self) -> None:
        config = {
            "litellm_settings": {"callbacks": ["modules.a.handler", "langfuse_otel"]},
            "guardrails": [{"litellm_params": {"guardrail": "modules.b.Guard"}}],
            "other": "modules.not_a_reference",
        }
        self.assertEqual(self.module.module_references(config), {"modules.a.handler", "modules.b.Guard"})

    def test_repository_references_include_every_custom_guardrail_and_callback(self) -> None:
        references = self.module.configured_references()
        for expected in (
            "modules.pii_assist.PiiAssistGuardrail",
            "modules.pii_vault.PiiRestoreGuardrail",
            "modules.langfuse_user_attribution.proxy_handler_instance",
            "modules.xberg_auto_index.proxy_handler_instance",
        ):
            self.assertIn(expected, references)

    def test_gateway_images_must_be_pinned(self) -> None:
        with self.assertRaisesRegex(self.module.ScriptError, "litellm-dev"):
            self.module.gateway_images(
                {"services": {"litellm-prod": {"image": "x@sha256:" + "0" * 64}, "litellm-dev": {"image": "x:latest"}}}
            )


if __name__ == "__main__":
    unittest.main()
