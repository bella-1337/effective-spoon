#!/usr/bin/env python3
"""Check a filtered patch in throwaway clones; the checkout is never changed.

Run from the repository the patch is for:

    python3 .claude/skills/filtered-release-diff/scripts/verify_patch.py \
      --base REF --target REF --patch FILE [--tree ID] [--exclude REGEX ...]

Exit codes: 0 every check passed, 1 a check failed, 2 the input is wrong.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# Enough to finish the unit tests in seconds without starving a laptop.
TEST_SHARDS = 4
# Far above a normal run, so only a hung command reaches it.
COMMAND_TIMEOUT_SECONDS = 600
HUNK = re.compile(r"^@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@")
MARKDOWN_LINK = re.compile(r"\]\(([^)\s]+)\)")
HEADING = re.compile(r"^#{1,6}\s+(.*?)\s*#*$")


class InputError(Exception):
    """The arguments do not describe something that can be checked."""


def run(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            args, cwd=cwd, capture_output=True, text=True, errors="replace",
            timeout=COMMAND_TIMEOUT_SECONDS, check=False,
        )
    except FileNotFoundError:
        return subprocess.CompletedProcess(args, 127, "", f"{args[0]} is not installed")
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, "", f"timed out after {COMMAND_TIMEOUT_SECONDS} s")


def git(cwd: Path, *args: str) -> str:
    result = run(["git", *args], cwd)
    if result.returncode:
        raise InputError(f"git {args[0]} failed: {result.stderr.strip()}")
    return result.stdout


def commit_id(root: Path, ref: str) -> str:
    return git(root, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").strip()


def clone(root: Path, destination: Path, commit: str) -> Path:
    git(root, "clone", "--quiet", "--shared", "--no-checkout", "--", str(root), str(destination))
    git(destination, "checkout", "--quiet", "--detach", commit)
    return destination


def patch_lines(text: str) -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    """(changed, context) lines with their line numbers; file headers count as changed."""
    changed: list[tuple[int, str]] = []
    context: list[tuple[int, str]] = []
    old = new = 0
    for number, line in enumerate(text.splitlines(), 1):
        if old > 0 or new > 0:
            if line.startswith("\\"):
                continue
            (changed if line[:1] in ("+", "-") else context).append((number, line))
            old -= line[:1] != "+"
            new -= line[:1] != "-"
        elif match := HUNK.match(line):
            old, new = (int(count) if count is not None else 1 for count in match.groups())
            # Git repeats a nearby line after the second @@.
            context.append((number, line))
        elif line.startswith(("diff --git ", "rename ", "copy ")):
            changed.append((number, line))
    return changed, context


def anchors(path: Path) -> set[str]:
    found: set[str] = set()
    fenced = False
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced and (match := HEADING.match(line)):
            text = re.sub(r"\[([^]]*)\]\([^)]*\)", r"\1", match[1])
            text = re.sub(r"<[^>]*>", "", text)
            slug = re.sub(r"[^\w\- ]", "", text.lower()).strip().replace(" ", "-")
            unique, count = slug, 0
            while unique in found:
                count += 1
                unique = f"{slug}-{count}"
            found.add(unique)
    return found


def broken_links(tree: Path, page: str) -> set[str]:
    source = tree / page
    if not source.is_file():
        return set()
    broken: set[str] = set()
    for link in MARKDOWN_LINK.findall(source.read_text(encoding="utf-8", errors="replace")):
        if re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*:", link) or link.startswith("/"):
            continue
        name, _, anchor = link.partition("#")
        target = (source.parent / name) if name else source
        if not target.exists():
            broken.add(link)
        elif anchor and target.suffix == ".md" and anchor not in anchors(target):
            broken.add(link)
    return broken


def repository_checks(tree: Path) -> dict[str, tuple[bool, str]]:
    """The repository's own checks, side by side: name -> (passed, last output)."""
    tests = tree / "scripts" / "tests"
    modules = sorted(path.stem for path in tests.glob("test_*.py"))
    python = ["uv", "run", "--no-project", "--with-requirements", str(tree / "scripts/requirements.txt"), "python3"]
    jobs: dict[str, tuple[list[str], Path]] = {}
    for index in range(TEST_SHARDS):
        if shard := modules[index::TEST_SHARDS]:
            jobs[f"unit tests {index + 1}/{TEST_SHARDS}"] = ([*python, "-m", "unittest", *shard], tests)
    maintenance = str(tree / "scripts" / "maintenance.py")
    jobs["image registers"] = ([maintenance, "generate", "image-registers", "--check"], tree)
    jobs["reader versions"] = ([maintenance, "docs", "human-status"], tree)
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        running = {name: pool.submit(run, args, cwd) for name, (args, cwd) in jobs.items()}
        results = {name: future.result() for name, future in running.items()}
    report: dict[str, tuple[bool, str]] = {}
    for name, result in results.items():
        output = (result.stdout + result.stderr).strip()
        passed = result.returncode == 0
        if name == "reader versions":
            # The command only lists states, so read them.
            output = "\n".join(line for line in output.splitlines() if line.startswith(("stale", "missing"))) or output
            passed = passed and not output.startswith(("stale", "missing"))
        report[name] = (passed, "\n".join(output.splitlines()[-15:]))
    if not modules:
        report["unit tests"] = (False, "no test modules found in scripts/tests")
    return report


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Check a filtered patch in throwaway clones.")
    parser.add_argument("--base", required=True, help="ref the patch applies to")
    parser.add_argument("--target", required=True, help="ref the wanted changes come from")
    parser.add_argument("--patch", required=True, type=Path)
    parser.add_argument("--tree", help="tree ID from 'git write-tree' in the build clone")
    parser.add_argument("--exclude", action="append", default=[], metavar="REGEX",
                        help="excluded topic, any case; repeat for each topic")
    return parser.parse_args()


def verify(arguments: argparse.Namespace) -> bool:
    root = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").strip())
    base, target = commit_id(root, arguments.base), commit_id(root, arguments.target)
    patch = arguments.patch.resolve()
    if not patch.is_file():
        raise InputError(f"no such patch file: {patch}")
    try:
        topics = [(text, re.compile(text, re.IGNORECASE)) for text in arguments.exclude]
    except re.error as error:
        raise InputError(f"--exclude is not a valid regular expression: {error}") from error

    passed = True

    def report(ok: bool, name: str, detail: str = "") -> None:
        nonlocal passed
        passed = passed and ok
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
        for line in detail.splitlines():
            print(f"      {line}")

    with tempfile.TemporaryDirectory(prefix="verify-patch-") as scratch:
        before = clone(root, Path(scratch) / "base", base)
        after = clone(root, Path(scratch) / "patched", base)
        applied = run(["git", "apply", "--index", "--", str(patch)], after)
        report(applied.returncode == 0, "applies to the base", applied.stderr)
        if applied.returncode:
            return False

        tree = git(after, "write-tree").strip()
        if arguments.tree:
            report(tree == arguments.tree, "same tree as the build clone", f"patched tree: {tree}")
        else:
            print(f"NOTE  no --tree given; patched tree: {tree}")

        whitespace = run(["git", "diff", "--cached", "--check", base], after)
        report(whitespace.returncode == 0, "no whitespace errors", whitespace.stdout)

        changed, context = patch_lines(patch.read_text(encoding="utf-8", errors="replace"))
        for text, topic in topics:
            hits = [f"{number}: {line[:160]}" for number, line in changed if topic.search(line)]
            report(not hits, f"excluded from changed lines: {text}", "\n".join(hits))
            nearby = [f"{number}: {line[:160]}" for number, line in context if topic.search(line)]
            if nearby:
                print(f"NOTE  {text} is in {len(nearby)} unchanged context line(s)")

        pages = [name for name in git(after, "ls-files", "-z", "--", "*.md").split("\0") if name]
        new_breaks = [
            f"{page}: {link}"
            for page in pages
            for link in sorted(broken_links(after, page) - broken_links(before, page))
        ]
        report(not new_breaks, "no newly broken links", "\n".join(new_breaks))

        baseline, results = repository_checks(before), repository_checks(after)
        for name, (ok, output) in results.items():
            already = not ok and not baseline.get(name, (True, ""))[0]
            report(ok, name + (" (also fails on the base)" if already else ""), "" if ok else output)

        left_out = git(after, "diff", "--cached", "--stat=100", "-R", target)
        print("\nLeft out compared with the target; each needs an 'out' row in the scope table:")
        print(left_out.rstrip() or "nothing")
    return passed


def main() -> int:
    try:
        passed = verify(parse_arguments())
    except InputError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    print("\nRESULT: " + ("every check passed" if passed else "FAILED; fix the selection, not the check"))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
