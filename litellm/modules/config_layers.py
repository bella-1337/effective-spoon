"""Layer a profile's LiteLLM config on the shared base config.

config.prod.yaml and config.dev.yaml start with `x-extends: config.base.yaml`
and hold only what differs from it. The runtime-config launcher and the
repository contracts both build the effective config with layered(), so the
gateway and its checks see the same result.

Merge rules, applied key by key with the profile config on top:

- mappings merge recursively;
- lists extend: the base entries first, then the profile's (as LiteLLM's own
  `include:` does), so a profile adds models, callbacks, or includes;
- any other value from the profile replaces the base value.

A profile cannot remove what the base sets; settings that differ between the
profiles belong in the profile configs, not the base.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

BASE_KEY = "x-extends"


def merge(base: Any, overlay: Any) -> Any:
    """Return overlay layered on base under the rules above."""
    if isinstance(base, dict) and isinstance(overlay, dict):
        merged = dict(base)
        for key, value in overlay.items():
            merged[key] = merge(base[key], value) if key in base else value
        return merged
    if isinstance(base, list) and isinstance(overlay, list):
        return [*base, *overlay]
    return overlay


def layered(path: Path, read: Callable[[Path], Any]) -> dict[str, Any]:
    """Read a config and the base it names in x-extends, then merge them.

    The base must be a file name in the same directory, so a config cannot
    pull in a file from elsewhere. A base may itself extend another one.
    """
    return _layered(path, read, frozenset())


def _layered(path: Path, read: Callable[[Path], Any], seen: frozenset[Path]) -> dict[str, Any]:
    resolved = path.resolve()
    if resolved in seen:
        raise ValueError(f"LiteLLM config {path.name} extends itself through {BASE_KEY}")
    config = read(path)
    if not isinstance(config, dict):
        raise ValueError(f"LiteLLM config {path.name} must be a YAML mapping")
    base_name = config.pop(BASE_KEY, None)
    if base_name is None:
        return config
    if not isinstance(base_name, str) or Path(base_name).name != base_name or base_name in {"", ".", ".."}:
        raise ValueError(f"{BASE_KEY} in {path.name} must name a config file in the same directory")
    return merge(_layered(path.parent / base_name, read, seen | {resolved}), config)
