"""Parse the stack's YAML files for the repository contracts.

The contracts read YAML as data instead of matching its text, so a check does
not depend on indentation, quoting, key order, or comments. PyYAML is imported
only when a YAML check runs: scripts that never read YAML keep working on a
plain Python 3.11 installation. Install it with the system package
(`python3-yaml` on Debian and Ubuntu, `py3-yaml` on Alpine) or
`python3 -m pip install pyyaml`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

MISSING_PYYAML = (
    "PyYAML is required for the repository contracts: install python3-yaml "
    "(Debian/Ubuntu), py3-yaml (Alpine), or run `python3 -m pip install pyyaml`"
)


class YamlUnavailableError(RuntimeError):
    """PyYAML is not installed."""


def loads(source: str) -> Any:
    """Parse one YAML document with the safe loader."""
    try:
        import yaml
    except ModuleNotFoundError as error:
        raise YamlUnavailableError(MISSING_PYYAML) from error
    return yaml.safe_load(source)


def load(path: Path) -> Any:
    """Parse a YAML file, or return None when it does not exist."""
    if not path.is_file():
        return None
    return loads(path.read_text(encoding="utf-8"))


def mapping(value: Any) -> dict[str, Any]:
    """Return value when it is a mapping, else an empty one."""
    return value if isinstance(value, dict) else {}


def sequence(value: Any) -> list[Any]:
    """Return value when it is a list, else an empty one."""
    return value if isinstance(value, list) else []
