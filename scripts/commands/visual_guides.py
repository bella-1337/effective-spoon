"""Check the visual guides against the stack, and write their service list.

The pages in docs/visual-guides/ are plain HTML and JavaScript without a build
step. This command keeps them in step with the repository: it writes
assets/map-services.js from the Compose files, and checks that every source a
guide names, `file|exact text`, is still in that file. The unit tests run the
same check, so a change that moves the facts under a guide fails there.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import stack_yaml
from maintenance_common import ROOT

ASSETS = Path("docs") / "visual-guides" / "assets"
SERVICES_FILE = ASSETS / "map-services.js"
SOURCE_FILES = ("prod-guide.js", "dev-guide.js", "map-paths.js", "map-notes.js")
GATEWAY_FILE = "compose.gateway.yml"
COMPOSE_FILES = ("docker-compose.yml", "compose.optional.yml", "gpu-host/compose.yml")
GPU_HOST_FILE = "gpu-host/compose.yml"
# The GPU host's service names that would read ambiguously next to the stack's.
GPU_HOST_IDS = {"tls": "gpu-tls"}
CONDITIONS = {
    "service_started": "started",
    "service_healthy": "healthy",
    "service_completed_successfully": "finished",
}
HEADER = (
    "// Generated from the Compose files. Do not edit; run\n"
    "// ./scripts/maintenance.py generate visual-guides\n"
)
# A single-quoted JavaScript string that holds 'path/to/file.ext|exact text'.
SOURCE = re.compile(r"'((?:[\w.-]+/)*[\w.-]+\.\w+)\|((?:[^'\\\n]|\\.)+)'")
MEMORY_DEFAULT = re.compile(r":-(.+?)\}")


def names(value: Any) -> list[str]:
    """Keys of a mapping or items of a list: Compose allows both forms."""
    return [str(item) for item in value] if isinstance(value, (dict, list)) else []


def dependencies(service: dict[str, Any]) -> dict[str, Any]:
    value = service.get("depends_on")
    return dict(value) if isinstance(value, dict) else {name: {} for name in names(value)}


def image_repository(reference: Any) -> str:
    """The image without its tag and digest, so a version update changes nothing."""
    name = str(reference or "").split("@", 1)[0]
    head, separator, tag = name.rpartition(":")
    return head if separator and "/" not in tag else name


def describe(name: str, relative: str, service: dict[str, Any], gateway: dict[str, Any]) -> dict[str, Any]:
    base = gateway if service.get("extends") else {}
    limits = service.get("deploy")
    for key in ("resources", "limits"):
        limits = stack_yaml.mapping(limits).get(key)
    memory = MEMORY_DEFAULT.search(str(stack_yaml.mapping(limits).get("memory", "")))
    if service.get("network_mode") == "none":
        networks = ["none"]
    else:
        networks = list(dict.fromkeys(names(base.get("networks")) + names(service.get("networks"))))
    needs = [
        [other, CONDITIONS.get(options.get("condition", ""), "started"), options.get("required") is False]
        for other, raw in {**dependencies(base), **dependencies(service)}.items()
        for options in [stack_yaml.mapping(raw)]
    ]
    return {
        "name": name,
        "file": relative,
        "profiles": names(service.get("profiles")),
        "image": image_repository(service.get("image")),
        "built": bool(service.get("build")) or (relative == GPU_HOST_FILE and name not in GPU_HOST_IDS),
        "networks": networks,
        "needs": needs,
        "oneshot": service.get("restart") in ("no", False),
        "ports": [str(port) for port in stack_yaml.sequence(service.get("ports"))],
        "mem": memory.group(1) if memory else "",
    }


def services(root: Path) -> dict[str, dict[str, Any]]:
    def read(relative: str) -> dict[str, Any]:
        return stack_yaml.mapping(stack_yaml.mapping(stack_yaml.load(root / relative)).get("services"))

    gateway = stack_yaml.mapping(read(GATEWAY_FILE).get("litellm-gateway"))
    found: dict[str, dict[str, Any]] = {}
    for relative in COMPOSE_FILES:
        for name, service in read(relative).items():
            key = GPU_HOST_IDS.get(name, name) if relative == GPU_HOST_FILE else name
            found[key] = describe(name, relative, stack_yaml.mapping(service), gateway)
    return found


def render(found: dict[str, dict[str, Any]]) -> str:
    rows = ",\n".join(f" {json.dumps(key)}: {json.dumps(value)}" for key, value in found.items())
    return f"{HEADER}const SERVICES = {{\n{rows}\n}};\n"


def missing_sources(root: Path) -> list[str]:
    """Sources a guide names that the repository no longer has."""
    problems: list[str] = []
    texts: dict[str, str | None] = {}
    for name in SOURCE_FILES:
        found = set(SOURCE.findall((root / ASSETS / name).read_text(encoding="utf-8")))
        if not found:
            problems.append(f"{name}: names no source")
        for relative, needle in sorted(found):
            if relative not in texts:
                path = (root / relative).resolve()
                inside = path.is_relative_to(root.resolve()) and path.is_file()
                texts[relative] = path.read_text(encoding="utf-8") if inside else None
            text = texts[relative]
            if text is None:
                problems.append(f"{name}: no such file: {relative}")
            elif re.sub(r"\\(.)", r"\1", needle) not in text:
                problems.append(f"{name}: {relative} no longer says: {needle}")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--check", action="store_true", help="Change nothing; exit 1 when a guide is out of date.")
    options = parser.parse_args()
    path = ROOT / SERVICES_FILE
    expected = render(services(ROOT))
    failed = False
    if not path.is_file() or path.read_text(encoding="utf-8") != expected:
        if options.check:
            print(f"NEEDED: {SERVICES_FILE.as_posix()} differs from the Compose files; run generate visual-guides")
            failed = True
        else:
            path.write_text(expected, encoding="utf-8")
            print(f"UPDATED: {SERVICES_FILE.as_posix()}")
    for problem in missing_sources(ROOT):
        print(f"FAIL: {problem}")
        failed = True
    if not failed:
        print("PASS: the visual guides match the Compose files and name current sources")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
