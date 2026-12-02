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

A config may also list capabilities in `x-capabilities`. Each is a file
modules/capabilities/<name>.yaml next to the config: an `x-capability` block
(its register entry, the capabilities it requires, and the environment it
needs) plus LiteLLM settings, merged by the same rules after the profile.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable, Sequence

BASE_KEY = "x-extends"
CAPABILITIES_KEY = "x-capabilities"
CAPABILITY_KEY = "x-capability"
CAPABILITY_DIRECTORY = Path("modules") / "capabilities"
CAPABILITY_NAME_RE = re.compile(r"[a-z][a-z0-9-]{0,63}")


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


def declared_capabilities(config: dict[str, Any]) -> list[str]:
    """The capability names a config lists in x-capabilities."""
    names = config.get(CAPABILITIES_KEY, [])
    if not isinstance(names, list) or not all(
        isinstance(name, str) and CAPABILITY_NAME_RE.fullmatch(name) for name in names
    ):
        raise ValueError(f"{CAPABILITIES_KEY} must be a list of capability names such as semantic-cache")
    return list(names)


def with_capabilities(
    config: dict[str, Any],
    directory: Path,
    read: Callable[[Path], Any],
    selected: Sequence[str] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Merge the config's capabilities into it; return it and their metadata.

    `selected` narrows the declared list (None keeps all of it). A capability
    pulls in the capabilities it requires, which the config must also declare,
    so narrowing never enables something the config did not list.
    """
    declared = declared_capabilities(config)
    config = {key: value for key, value in config.items() if key != CAPABILITIES_KEY}
    wanted = declared if selected is None else [name for name in declared if name in selected]
    fragments: dict[str, dict[str, Any]] = {}
    order: list[str] = []

    def add(name: str, chain: tuple[str, ...]) -> None:
        if name in order:
            return
        if name in chain:
            raise ValueError(f"capability {name} requires itself through {' -> '.join(chain)}")
        if name not in declared:
            raise ValueError(f"capability {chain[-1]} requires {name}, which {CAPABILITIES_KEY} does not list")
        fragment = read(directory / CAPABILITY_DIRECTORY / f"{name}.yaml")
        if not isinstance(fragment, dict) or not isinstance(fragment.get(CAPABILITY_KEY), dict):
            raise ValueError(f"capability {name} must be a YAML mapping with an {CAPABILITY_KEY} block")
        meta = fragment[CAPABILITY_KEY]
        for required in meta.get("requires", []):
            add(required, (*chain, name))
        fragments[name] = fragment
        order.append(name)

    for name in wanted:
        add(name, ())
    capabilities: list[dict[str, Any]] = []
    for name in order:
        fragment = dict(fragments[name])
        meta = fragment.pop(CAPABILITY_KEY)
        config = merge(config, fragment)
        capabilities.append({"name": name, **meta})
    return config, capabilities


def effective(
    path: Path, read: Callable[[Path], Any], selected: Sequence[str] | None = None
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The config the gateway loads: its base, the profile, then its capabilities."""
    return with_capabilities(layered(path, read), path.parent, read, selected)
