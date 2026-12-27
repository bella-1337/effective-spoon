#!/usr/bin/env python3
"""Show which changes of a patch a tree already has, ignoring line numbers.

    python3 .claude/skills/apply-diverged-patch/scripts/patch_status.py \
      --patch FILE [--tree DIRECTORY] [--map OLD=NEW ...] [--quiet]

It reads any patch from "git diff", such as those of the filtered-release-diff
skill, with new, deleted, renamed, and binary files and mode changes. Each run of
removed and added lines is one change, searched for by its text; an operation on
a whole file is one change too:

    applied    the new text is there and the old text is gone
    pending    the old text, or the place to insert at, is there exactly once
    ambiguous  it is there more than once: the surroundings must decide
    judge      neither text is there: the file differs, so read it

With --guide it prints an apply guide skeleton instead: every change as text to
find and text to put there, with the TODO lines for you to fill in.

Exit codes: 0 every change is applied, 1 some are not, 2 the input is wrong.
A file that is not at the patch's path is reported with the files that share the
most text with it. Name the right one with --map and run the script again.

The script only reads; it never changes the tree.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

# Skip big generated files when looking for a renamed one.
MAX_SEARCH_BYTES = 2_000_000
# Shorter lines, such as "services:" or "}", say little about which file it is.
MIN_TELLING_LENGTH = 12
MAX_CANDIDATES = 3
HUNK = re.compile(r"^@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@")


class InputError(Exception):
    """The arguments do not describe something that can be checked."""


@dataclass
class FileDiff:
    """One "diff --git" section."""

    old: str
    new: str
    created: bool = False
    deleted: bool = False
    binary: bool = False
    old_blob: str = ""
    new_blob: str = ""
    new_mode: str = ""
    known: set[str] = field(default_factory=set)  # lines the file held before


@dataclass
class Change:
    number: int
    file: FileDiff
    kind: str = "text"  # or: rename, copy, binary, mode, create, delete
    removed: list[str] = field(default_factory=list)
    added: list[str] = field(default_factory=list)
    before: str | None = None  # nearest unchanged line above
    after: str | None = None  # nearest unchanged line below

    def summary(self) -> str:
        if self.kind == "text":
            return next((line.strip() for line in self.added or self.removed if line.strip()), "")[:90]
        return {
            "rename": f"rename from {self.file.old}", "copy": f"copy from {self.file.old}",
            "binary": "replace the binary content", "mode": f"set mode {self.file.new_mode}",
            "create": "create an empty file", "delete": "delete the file",
        }[self.kind]


def unquote(name: str) -> str:
    """Undo Git's C-style quoting of unusual paths."""
    if not name.startswith('"'):
        return name
    return name.strip('"').encode("latin-1", "backslashreplace").decode("unicode_escape").encode("latin-1").decode("utf-8")


def section_path(line: str) -> str:
    """The path in "diff --git a/X b/X"; a rename states its paths on their own lines."""
    names = line[len("diff --git "):]
    return unquote(names[: (len(names) - 1) // 2])[2:]


def read_changes(text: str) -> list[Change]:
    changes: list[Change] = []
    file: FileDiff | None = None
    old = new = 0
    current: Change | None = None
    context: str | None = None
    mode_changed = False
    has_text = False

    def add(kind: str) -> Change:
        assert file is not None
        changes.append(Change(len(changes) + 1, file, kind))
        return changes[-1]

    def finish() -> None:
        """Record what the section does to the file as a whole."""
        if file is None:
            return
        if file.binary:
            add("delete" if file.deleted else "binary")
        elif not has_text and (file.created or file.deleted):
            add("create" if file.created else "delete")
        if mode_changed:
            add("mode")

    # Only "\n" ends a patch line; splitlines() would also split at form feeds.
    for line in text.split("\n"):
        if old > 0 or new > 0:
            mark, body = line[:1], line[1:]
            if mark == "\\":
                continue
            assert file is not None
            if mark != "+":
                file.known.add(body)
            if mark in ("+", "-"):
                if current is None:
                    current = add("text")
                    current.before = context
                (current.added if mark == "+" else current.removed).append(body)
            else:
                if current is not None:
                    current.after = body
                    current = None
                context = body
            old -= mark != "+"
            new -= mark != "-"
        elif line.startswith("diff --git "):
            finish()
            path = section_path(line)
            file = FileDiff(path, path)
            mode_changed = has_text = False
        elif file is None:
            continue  # a description above the first file
        elif match := HUNK.match(line):
            old, new = (int(count) if count is not None else 1 for count in match.groups())
            current = context = None
            has_text = True
        elif line.startswith("new file mode "):
            file.created, file.new_mode = True, line.split()[-1]
        elif line.startswith("deleted file mode "):
            file.deleted = True
        elif line.startswith("new mode "):
            mode_changed, file.new_mode = True, line.split()[-1]
        elif line.startswith("rename from "):
            file.old = unquote(line[len("rename from "):])
        elif line.startswith("rename to "):
            file.new = unquote(line[len("rename to "):])
            add("rename")
        elif line.startswith("copy from "):
            file.old = unquote(line[len("copy from "):])
        elif line.startswith("copy to "):
            file.new = unquote(line[len("copy to "):])
            add("copy")
        elif line.startswith("index "):
            file.old_blob, _, file.new_blob = line.split()[1].partition("..")
        elif line.startswith(("GIT binary patch", "Binary files ")):
            file.binary = True
    finish()
    if old > 0 or new > 0:
        raise InputError("the patch ends in the middle of a change")
    if not changes:
        raise InputError('the file holds no "git diff" changes')
    return changes


def tree_files(root: Path) -> list[Path]:
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=root, capture_output=True, text=True, check=False, timeout=60,
    )
    if listed.returncode:
        raise InputError("--tree must be inside a Git repository, to search it for renamed files")
    paths = [root / name for name in listed.stdout.split("\0") if name]
    return [path for path in paths if path.is_file() and not path.is_symlink() and path.stat().st_size <= MAX_SEARCH_BYTES]


def candidates(missing: dict[str, set[str]], root: Path) -> dict[str, list[str]]:
    """For each path that is not there, the files that share the most telling lines with it."""
    telling = {
        path: {line.strip() for line in lines if len(line.strip()) >= MIN_TELLING_LENGTH}
        for path, lines in missing.items()
    }
    wanted: set[str] = set().union(*telling.values())
    found: dict[str, set[str]] = {}
    for file in tree_files(root):
        try:
            lines = {line.strip() for line in file.read_text(encoding="utf-8").splitlines()}
        except UnicodeError:
            continue
        found[file.relative_to(root).as_posix()] = lines & wanted
    # A line that many files share counts for less.
    spread = Counter(line for lines in found.values() for line in lines)
    result: dict[str, list[str]] = {}
    for path, lines in telling.items():
        scores = {
            name: sum(1 / spread[line] for line in shared & lines) + (Path(name).name == Path(path).name)
            for name, shared in found.items()
        }
        best = sorted((name for name in scores if scores[name] > 0), key=lambda name: (-scores[name], name))
        result[path] = [f"{name} ({len(found[name] & lines)} of {len(lines)} lines)" for name in best[:MAX_CANDIDATES]]
    return result


def inside(root: Path, name: str) -> Path:
    file = (root / name).resolve()
    if not file.is_relative_to(root):
        raise InputError(f"path outside the tree: {name}")
    return file


def positions(lines: list[str], block: list[str]) -> list[int]:
    size = len(block)
    return [index for index in range(len(lines) - size + 1) if lines[index:index + size] == block] if size else []


def blob_matches(data: bytes, blob: str) -> bool:
    if len(blob) < 7 or not blob.strip("0"):
        return False
    # Git's object format, not a security use: SHA-256 repositories have longer IDs.
    digest = hashlib.sha256 if len(blob) == 64 else hashlib.sha1
    return digest(b"blob %d\0" % len(data) + data).hexdigest().startswith(blob)


def file_status(change: Change, source: Path, target: Path) -> str:
    """The status of an operation on a whole file."""
    diff = change.file
    if change.kind in ("rename", "copy"):
        moved = not source.is_file() if change.kind == "rename" else True
        if target.is_file():
            return "applied" if moved else "ambiguous"
        return "pending" if source.is_file() else "judge"
    if change.kind == "create":
        return "applied" if target.is_file() else "pending"
    if change.kind == "delete":
        if not source.is_file():
            return "applied"
        return "pending" if not diff.binary or blob_matches(source.read_bytes(), diff.old_blob) else "judge"
    if not target.is_file():
        return "pending" if diff.created else "judge"
    if change.kind == "mode":
        return "applied" if bool(target.stat().st_mode & 0o100) == (diff.new_mode == "100755") else "pending"
    data = target.read_bytes()
    if blob_matches(data, diff.new_blob):
        return "applied"
    return "pending" if blob_matches(data, diff.old_blob) else "judge"


def text_status(change: Change, lines: list[str] | None) -> str:
    if lines is None:
        if change.file.deleted:
            return "applied"
        return "pending" if change.file.created else "judge"
    new, old = positions(lines, change.added), positions(lines, change.removed)
    if change.file.created:
        return "applied" if lines == change.added else "judge"
    if change.file.deleted:
        return "pending" if lines == change.removed else "judge"
    if change.added and not any(line.strip() for line in change.added):
        return "judge"  # blank lines match anywhere
    if change.added and change.removed:
        if new and not old:
            return "applied"
        if new and old:
            return "ambiguous"
    elif change.added:
        if new:
            return "applied" if len(new) == 1 else "ambiguous"
        places = [
            index for index in range(len(lines) + 1)
            if (change.before is None or (index > 0 and lines[index - 1] == change.before))
            and (change.after is None or (index < len(lines) and lines[index] == change.after))
        ]
        return "judge" if not places else "pending" if len(places) == 1 else "ambiguous"
    elif not old:
        return "applied"
    return "judge" if not old else "pending" if len(old) == 1 else "ambiguous"


def fenced(lines: list[str]) -> str:
    longest = max((len(run) for line in lines for run in re.findall(r"`+", line)), default=0)
    fence = "`" * max(3, longest + 1)
    return "\n".join((f"{fence}text", *lines, fence))


def guide(changes: list[Change]) -> str:
    """The patch as instructions without line numbers."""
    parts: list[str] = []
    path = None
    for change in changes:
        if change.file.new != path:
            path = change.file.new
            parts.append(f"## `{path}`\n\n**Component, if the file has another name:** TODO\n\n**Purpose:** TODO")
        parts.append(f"### Change {change.number}\n\n**Must be true afterwards:** TODO")
        if change.kind != "text":
            note = " Take the content from the patch file; text cannot carry it." if change.kind == "binary" else ""
            parts.append(f"Whole file: {change.summary()}.{note}")
        elif change.file.created:
            parts.append("Create the file with this content:\n\n" + fenced(change.added))
        elif change.file.deleted:
            parts.append("Delete the file, if it still holds this:\n\n" + fenced(change.removed))
        elif change.removed:
            parts.append("Find:\n\n" + fenced(change.removed))
            parts.append("Replace with:\n\n" + fenced(change.added) if change.added else "Delete it.")
        else:
            near = [f"after this line:\n\n{fenced([change.before])}"] if (change.before or "").strip() else []
            if (change.after or "").strip():
                near.append(f"before this line:\n\n{fenced([change.after])}")
            parts.append("Insert " + "\n\nand ".join(near or ["at the place the purpose describes."]))
            parts.append("This text:\n\n" + fenced(change.added))
    return "\n\n".join(parts) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Show which changes of a patch a tree already has.")
    parser.add_argument("--patch", required=True, type=Path)
    parser.add_argument("--tree", type=Path, default=Path("."), help="directory to check (default: current)")
    parser.add_argument("--map", action="append", default=[], metavar="OLD=NEW",
                        help="the file has another path in this tree; repeat for each file")
    parser.add_argument("--quiet", action="store_true", help="list only the changes that are not applied")
    parser.add_argument("--guide", action="store_true", help="print an apply guide skeleton and stop")
    arguments = parser.parse_args()
    try:
        if not arguments.patch.is_file():
            raise InputError(f"no such patch file: {arguments.patch}")
        root = arguments.tree.resolve(strict=True)
        # newline="" keeps carriage returns, so both sides compare as they are.
        with arguments.patch.open(encoding="utf-8", errors="surrogateescape", newline="") as handle:
            changes = read_changes(handle.read())
        if arguments.guide:
            print(guide(changes), end="")
            return 0
        renamed = {}
        for pair in arguments.map:
            before, equals, after = pair.partition("=")
            if not equals or before not in {name for change in changes for name in (change.file.old, change.file.new)}:
                raise InputError(f"--map needs OLD=NEW with OLD a path in the patch: {pair}")
            if not inside(root, after).is_file():
                raise InputError(f"--map names a file that does not exist: {after}")
            renamed[before] = after
        counts: Counter[str] = Counter()
        missing: dict[str, set[str]] = {}
        for change in changes:
            diff = change.file
            source_name = renamed.get(diff.old, diff.old)
            name = renamed.get(diff.new, diff.new)
            source, target = inside(root, source_name), inside(root, name)
            if change.kind in ("rename", "copy", "delete", "create"):
                state = file_status(change, source, target)
            else:
                if not target.is_file() and source.is_file():
                    name, target = source_name, source  # the rename is still to do
                if change.kind == "text":
                    lines = None
                    if target.is_file():
                        content = target.read_bytes().decode("utf-8", "surrogateescape")
                        lines = content.removesuffix("\n").split("\n") if content else []
                    state = text_status(change, lines)
                else:
                    state = file_status(change, source, target)
            if not source.is_file() and not target.is_file() and not diff.created:
                missing[diff.old] = diff.known
            counts[state] += 1
            if state != "applied" or not arguments.quiet:
                note = "" if target.is_file() else " (no such file)"
                print(f"{state:9} {change.number:3} {name}{note}: {change.summary()}")
        deleted = {change.file.old for change in changes if change.file.deleted}
        for path, names in (candidates(missing, root) if missing else {}).items():
            if not names and path in deleted:
                continue  # the patch deletes it, and nothing here looks like it
            print(f"MISSING   {path}: " + ("maybe " + ", ".join(names) if names else "no file shares its text"))
    except (InputError, OSError, UnicodeError, subprocess.TimeoutExpired) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    print("TOTAL     " + ", ".join(f"{counts[name]} {name}" for name in ("applied", "pending", "ambiguous", "judge")))
    return 0 if counts["applied"] == len(changes) else 1


if __name__ == "__main__":
    sys.exit(main())
