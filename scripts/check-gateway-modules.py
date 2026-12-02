#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml==6.0.3"]
# ///
"""Import the gateway modules in every pinned LiteLLM gateway image.

Both gateways mount the same litellm/modules, but production runs a stable
LiteLLM image and development a nightly one. The modules subclass LiteLLM's
CustomGuardrail and CustomLogger and use some of its internal paths, so a
change to them must work on both images. This check imports every module and
resolves every `modules.*` reference in the effective prod and dev configs and
the guardrail modules, inside each image, without network access.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from maintenance_common import LOG, ROOT, ScriptError, require_docker, run, run_main
from maintenance_contracts import PROFILE_CONFIGS, effective_config, load_compose_config
import stack_yaml

GATEWAYS = ("litellm-prod", "litellm-dev")
MODULES = ROOT / "litellm" / "modules"
# Runs inside the image: import every module as the launcher does (flat) and
# resolve each reference as LiteLLM does (as the `modules` package).
IMPORT_PROBE = """
import importlib, pathlib, sys
sys.path[:0] = ["/app", "/app/modules"]
failures = []
for path in sorted(pathlib.Path("/app/modules").glob("*.py")):
    try:
        importlib.import_module(path.stem)
    except Exception as error:
        failures.append(f"import {path.stem}: {type(error).__name__}: {error}")
for reference in sys.argv[1:]:
    module, _, attribute = reference.rpartition(".")
    try:
        getattr(importlib.import_module(module), attribute)
    except Exception as error:
        failures.append(f"resolve {reference}: {type(error).__name__}: {error}")
print("\\n".join(failures))
sys.exit(1 if failures else 0)
"""


def module_references(value: Any) -> set[str]:
    """Every `modules.<file>.<name>` string in a parsed config."""
    if isinstance(value, str):
        return {value} if value.startswith("modules.") and value.count(".") >= 2 else set()
    if isinstance(value, dict):
        return set().union(*(module_references(item) for item in value.values()), set())
    if isinstance(value, list):
        return set().union(*(module_references(item) for item in value), set())
    return set()


def configured_references(root: Path = ROOT) -> list[str]:
    references: set[str] = set()
    for name in PROFILE_CONFIGS:
        references |= module_references(effective_config(root, name))
    for path in sorted((root / "litellm" / "modules").rglob("*.yaml")):
        references |= module_references(stack_yaml.load(path))
    return sorted(references)


def gateway_images(config: dict[str, Any]) -> dict[str, str]:
    services = stack_yaml.mapping(config.get("services"))
    images = {name: stack_yaml.mapping(services.get(name)).get("image") for name in GATEWAYS}
    missing = [name for name, image in images.items() if not isinstance(image, str) or "@sha256:" not in image]
    if missing:
        raise ScriptError(f"gateway image is missing or not pinned by digest: {', '.join(missing)}")
    return images  # type: ignore[return-value]


def ensure_image(image: str, pull: bool) -> None:
    if run(["docker", "image", "inspect", image], capture=True, check=False).returncode == 0:
        return
    if not pull:
        raise ScriptError(f"image is not present locally (pass --pull to fetch it): {image}")
    run(["docker", "pull", "--quiet", image], capture=True)


def probe(image: str, references: list[str]) -> list[str]:
    result = run(
        [
            "docker", "run", "--rm", "--network", "none", "--read-only", "--tmpfs", "/tmp",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
            "-e", "LITELLM_LOCAL_MODEL_COST_MAP=True",
            "-v", f"{MODULES}:/app/modules:ro",
            "--entrypoint", "python", image, "-c", IMPORT_PROBE, *references,
        ],
        capture=True,
        check=False,
    )
    output = result.stdout if isinstance(result.stdout, str) else ""
    failures = [line for line in output.splitlines() if line.startswith(("import ", "resolve "))]
    if result.returncode and not failures:
        failures = [f"probe container failed (exit code {result.returncode})"]
    return failures


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pull", action="store_true", help="pull a gateway image that is not present locally")
    args = parser.parse_args()
    require_docker(daemon=True)
    config = load_compose_config(ROOT / ".env.example", ROOT / ".env.optional.example")
    references = configured_references()
    failed = False
    for gateway, image in gateway_images(config).items():
        ensure_image(image, args.pull)
        failures = probe(image, references)
        for failure in failures:
            LOG.error(f"FAIL: {gateway} ({image.partition('@')[0]}): {failure}")
        if failures:
            failed = True
        else:
            LOG.info(
                f"PASS: {gateway} ({image.partition('@')[0]}) imports every gateway module "
                f"and resolves {len(references)} configured references"
            )
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    run_main(main)
