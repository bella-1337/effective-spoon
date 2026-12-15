"""Update the image tags in the licence register and the version table.

An image update, such as a Dependabot pull request, changes a pin in a Compose
file or Dockerfile but not docs/third-party-licences.md or
docs/component-versions.md, which must name every image the stack uses with
its exact tag. This command rewrites a register row's tag when exactly one
pinned image of that repository replaced exactly one listed one. It does not
add or remove rows: a new image needs its licence reviewed, and the repository
contract still reports it. The `.github/workflows/dependabot-registers.yml`
workflow runs it on Dependabot pull requests.
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

import stack_yaml
from maintenance_common import ROOT
from stack_contracts.supply_chain import (
    LICENCE_REGISTER,
    LICENCE_REGISTER_IMAGE_SECTIONS,
    REGISTER_ROW_RE,
    VERSION_ROW_RE,
    VERSION_TABLE,
    auxiliary_images,
    image_without_digest,
)

# The Compose files whose services pin images; docker-compose.yml includes
# compose.optional.yml, and compose.gateway.yml pins no image.
COMPOSE_FILES = (Path("docker-compose.yml"), Path("compose.optional.yml"))


def split_reference(reference: str) -> tuple[str, str]:
    """'registry/repo:tag' -> ('registry/repo', 'tag'); no tag -> (reference, '')."""
    repository, separator, tag = reference.rpartition(":")
    if not separator or "/" in tag:
        return reference, ""
    return repository, tag


def pinned_images(root: Path) -> set[str]:
    """Every image reference the stack pins, without digests."""
    images: set[str] = set()
    for relative in COMPOSE_FILES:
        services = stack_yaml.mapping(stack_yaml.mapping(stack_yaml.load(root / relative)).get("services"))
        images.update(
            image_without_digest(image)
            for service in services.values()
            if isinstance(image := stack_yaml.mapping(service).get("image"), str)
        )
    extra, _ = auxiliary_images(root)
    return images | extra


def licence_rows(source: str) -> set[str]:
    rows: set[str] = set()
    section = ""
    for line in source.splitlines():
        if line.startswith("## "):
            section = line.strip()
        elif section in LICENCE_REGISTER_IMAGE_SECTIONS and (match := REGISTER_ROW_RE.match(line)):
            rows.add(match.group(1))
    return rows


def version_rows(source: str) -> set[str]:
    return {f"{repository}:{tag}" for tag, repository in VERSION_ROW_RE.findall(source)}


def plan_renames(listed: set[str], pinned: set[str]) -> tuple[dict[str, str], list[str]]:
    """Pair each stale row with the pin that replaced it, by repository.

    Returns old -> new references, and the changes left for a person: a
    repository with no clear one-to-one replacement, a new image, or an image
    the stack no longer uses.
    """
    stale: dict[str, list[str]] = defaultdict(list)
    added: dict[str, list[str]] = defaultdict(list)
    for reference in sorted(listed - pinned):
        stale[split_reference(reference)[0]].append(reference)
    for reference in sorted(pinned - listed):
        added[split_reference(reference)[0]].append(reference)
    renames: dict[str, str] = {}
    unresolved: list[str] = []
    for repository in sorted(stale.keys() | added.keys()):
        old, new = stale.get(repository, []), added.get(repository, [])
        if len(old) == 1 and len(new) == 1:
            renames[old[0]] = new[0]
        elif not old:
            unresolved.extend(f"new image, add a reviewed row: {reference}" for reference in new)
        elif not new:
            unresolved.extend(f"image no longer pinned, remove its row: {reference}" for reference in old)
        else:
            unresolved.append(
                f"{repository}: cannot pair {', '.join(old)} with {', '.join(new)}; update these rows by hand"
            )
    return renames, unresolved


def rewrite_licence_register(source: str, renames: dict[str, str]) -> str:
    lines, section = [], ""
    for line in source.splitlines(keepends=True):
        if line.startswith("## "):
            section = line.strip()
        elif section in LICENCE_REGISTER_IMAGE_SECTIONS and (match := REGISTER_ROW_RE.match(line)):
            old = match.group(1)
            if old in renames:
                # Only the image cell: the first backticked reference of the row.
                line = line.replace(f"`{old}`", f"`{renames[old]}`", 1)
        lines.append(line)
    return "".join(lines)


def rewrite_version_table(source: str, renames: dict[str, str]) -> str:
    lines = []
    for line in source.splitlines(keepends=True):
        match = VERSION_ROW_RE.match(line)
        if match:
            tag, repository = match.groups()
            new = renames.get(f"{repository}:{tag}")
            if new:
                new_repository, new_tag = split_reference(new)
                if new_repository == repository:
                    # Only the tag cell: the first backticked value of the row.
                    line = line.replace(f"`{tag}`", f"`{new_tag}`", 1)
        lines.append(line)
    return "".join(lines)


def sync(root: Path, write: bool) -> tuple[list[str], list[str]]:
    """Return (changes made or needed, changes left for a person)."""
    pinned = pinned_images(root)
    changes: list[str] = []
    unresolved: set[str] = set()
    for relative, read_rows, rewrite in (
        (LICENCE_REGISTER, licence_rows, rewrite_licence_register),
        (VERSION_TABLE, version_rows, rewrite_version_table),
    ):
        path = root / relative
        if not path.is_file() or path.is_symlink():
            raise SystemExit(f"Register is missing or unsafe: {relative}")
        source = path.read_text(encoding="utf-8")
        renames, left = plan_renames(read_rows(source), pinned)
        unresolved.update(f"{relative}: {item}" for item in left)
        updated = rewrite(source, renames)
        if updated != source:
            changes.extend(f"{relative}: {old} -> {new}" for old, new in sorted(renames.items()))
            if write:
                path.write_text(updated, encoding="utf-8")
    return changes, sorted(unresolved)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--check", action="store_true", help="Only report; exit 1 when a register needs a change.")
    options = parser.parse_args()
    changes, unresolved = sync(ROOT, write=not options.check)
    for change in changes:
        print(("NEEDED: " if options.check else "UPDATED: ") + change)
    for item in unresolved:
        print(f"REVIEW: {item}")
    if changes and not options.check:
        print("Review the notes column of each updated licence row: it may name the old version.")
    if not changes and not unresolved:
        print("PASS: the registers name every pinned image")
    return 1 if options.check and (changes or unresolved) else 0


if __name__ == "__main__":
    sys.exit(main())
