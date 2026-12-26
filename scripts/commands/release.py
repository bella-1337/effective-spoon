"""Cut a release of this stack in a fixed order, refusing every unsafe step.

Always release with this script; never tag by hand. A hand-made tag can land
on a commit whose CHANGELOG.md still lists the changes under [Unreleased],
and a published tag can never be moved.

    scripts/maintenance.py release prepare --bump minor        # or --version v1.2.3
    #   open a pull request for release/vX.Y.Z and merge it into master
    scripts/maintenance.py release tag v1.2.3 --push

prepare  Starts from an up-to-date master with a clean tree. Moves the
         [Unreleased] entries under "## [vX.Y.Z] - YYYY-MM-DD", updates the
         comparison links, and commits that on a new release/vX.Y.Z branch.
         --push also pushes the branch.
tag      Requires HEAD to be origin/master with a clean tree and a changelog
         that records exactly this release. Runs scripts/ci/validate.sh and
         the documentation build (scripts/ci/docs.sh check in the pinned
         DOCS_IMAGE), both in a temporary clone of the commit without the
         local .env files, then creates the annotated tag.
         --push pushes it, which starts the release pipelines and cannot be
         undone.
verify-changelog
         Checks only the changelog for a version. The GitHub and GitLab
         release jobs run it, so a tag cut without this script cannot publish
         a release whose changelog does not record it.

Only the standard library is used, so CI can run the check with any Python
3.11 or newer.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHANGELOG = "CHANGELOG.md"
REMOTE = "origin"
DEFAULT_BRANCH = "master"
DOCS_WORKFLOW = ".github/workflows/docs.yml"

VERSION_PATTERN = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
UNRELEASED_HEADING = "## [Unreleased]"
RELEASE_HEADING = re.compile(r"^## \[(v[0-9]+\.[0-9]+\.[0-9]+)\] - ([0-9]{4}-[0-9]{2}-[0-9]{2})$")
ANY_SECTION_HEADING = re.compile(r"^## ")
UNRELEASED_LINK = re.compile(r"^\[Unreleased\]: (?P<base>\S+)/compare/(?P<previous>v[0-9.]+)\.\.\.HEAD$")
VERSION_LINK = re.compile(r"^\[(?P<version>v[0-9.]+)\]: (?P<target>\S+)$")
DOCS_IMAGE_PATTERN = re.compile(r"^\s*DOCS_IMAGE:\s*(\S+@sha256:[0-9a-f]{64})\s*$")


class ReleaseError(RuntimeError):
    """A precondition failed; nothing past that point was done."""


@dataclass(frozen=True, order=True)
class Version:
    major: int
    minor: int
    patch: int

    @classmethod
    def parse(cls, text: str) -> Version:
        match = VERSION_PATTERN.fullmatch(text)
        if not match:
            raise ReleaseError(f"not a release version (want vMAJOR.MINOR.PATCH): {text!r}")
        return cls(*(int(part) for part in match.groups()))

    def bump(self, part: str) -> Version:
        if part == "major":
            return Version(self.major + 1, 0, 0)
        if part == "minor":
            return Version(self.major, self.minor + 1, 0)
        if part == "patch":
            return Version(self.major, self.minor, self.patch + 1)
        raise ReleaseError(f"unknown bump: {part!r}")

    def __str__(self) -> str:
        return f"v{self.major}.{self.minor}.{self.patch}"


# --- changelog --------------------------------------------------------------


def _unreleased_bounds(lines: list[str]) -> tuple[int, int]:
    """Index of the [Unreleased] heading and of the next "## " heading."""
    try:
        start = lines.index(UNRELEASED_HEADING)
    except ValueError:
        raise ReleaseError(f"{CHANGELOG} has no '{UNRELEASED_HEADING}' heading") from None
    for index in range(start + 1, len(lines)):
        if ANY_SECTION_HEADING.match(lines[index]):
            return start, index
    raise ReleaseError(f"{CHANGELOG} has no release heading after '{UNRELEASED_HEADING}'")


def _link_index(lines: list[str]) -> int:
    for index, line in enumerate(lines):
        if UNRELEASED_LINK.match(line):
            return index
    raise ReleaseError(
        f"{CHANGELOG} has no '[Unreleased]: <repo>/compare/vX.Y.Z...HEAD' link"
    )


def release_changelog(text: str, version: Version, previous: Version, date: str) -> str:
    """Return the changelog with the [Unreleased] entries released as version."""
    if not DATE_PATTERN.fullmatch(date):
        raise ReleaseError(f"release date must be YYYY-MM-DD: {date!r}")
    lines = text.split("\n")
    start, end = _unreleased_bounds(lines)
    if not any(line.strip() for line in lines[start + 1 : end]):
        raise ReleaseError(f"{CHANGELOG} has nothing under '{UNRELEASED_HEADING}' to release")
    if any(
        (match := RELEASE_HEADING.match(line)) and match.group(1) == str(version) for line in lines
    ):
        raise ReleaseError(f"{CHANGELOG} already has a {version} heading")

    link_at = _link_index(lines)
    link = UNRELEASED_LINK.match(lines[link_at])
    assert link is not None
    if link.group("previous") != str(previous):
        raise ReleaseError(
            f"the [Unreleased] link compares from {link.group('previous')}, "
            f"but the latest release tag is {previous}"
        )
    base = link.group("base")
    lines[link_at : link_at + 1] = [
        f"[Unreleased]: {base}/compare/{version}...HEAD",
        f"[{version}]: {base}/compare/{previous}...{version}",
    ]
    lines[start + 1 : start + 1] = ["", f"## [{version}] - {date}"]
    return "\n".join(lines)


def verify_changelog(text: str, version: Version) -> str:
    """Check that the changelog records version as its newest release.

    Returns the release date from the heading.
    """
    lines = text.split("\n")
    start, end = _unreleased_bounds(lines)
    if any(line.strip() for line in lines[start + 1 : end]):
        raise ReleaseError(
            f"{CHANGELOG} still has entries under '{UNRELEASED_HEADING}'; "
            f"run 'scripts/maintenance.py release prepare' and merge its pull request first"
        )
    heading = RELEASE_HEADING.match(lines[end])
    if not heading or heading.group(1) != str(version):
        raise ReleaseError(
            f"the newest {CHANGELOG} section is {lines[end]!r}, "
            f"not '## [{version}] - YYYY-MM-DD'"
        )
    link = UNRELEASED_LINK.match(lines[_link_index(lines)])
    assert link is not None
    if link.group("previous") != str(version):
        raise ReleaseError(
            f"the [Unreleased] link compares from {link.group('previous')}, not {version}"
        )
    if not any(
        (match := VERSION_LINK.match(line)) and match.group("version") == str(version)
        for line in lines
    ):
        raise ReleaseError(f"{CHANGELOG} has no '[{version}]: ...' comparison link")
    return heading.group(2)


# --- git --------------------------------------------------------------------


def git(repo: Path, *args: str, check: bool = True) -> str:
    result = subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=False
    )
    if check and result.returncode != 0:
        raise ReleaseError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def release_versions(repo: Path) -> list[Version]:
    versions = []
    for name in git(repo, "tag", "--list", "v*").splitlines():
        if VERSION_PATTERN.fullmatch(name):
            versions.append(Version.parse(name))
    return sorted(versions)


def remote_has_tag(repo: Path, version: Version) -> bool:
    return bool(git(repo, "ls-remote", "--tags", REMOTE, f"refs/tags/{version}"))


def sync_with_master(repo: Path) -> str:
    """Fetch master and tags; require a clean tree at origin/master's commit."""
    if git(repo, "status", "--porcelain", "--untracked-files=normal"):
        raise ReleaseError("the working tree has uncommitted or untracked changes")
    git(repo, "fetch", "--quiet", "--tags", REMOTE, DEFAULT_BRANCH)
    head = git(repo, "rev-parse", "HEAD")
    master = git(repo, "rev-parse", f"refs/remotes/{REMOTE}/{DEFAULT_BRANCH}")
    if head != master:
        raise ReleaseError(
            f"HEAD ({head[:12]}) is not {REMOTE}/{DEFAULT_BRANCH} ({master[:12]}); "
            f"check out the latest {DEFAULT_BRANCH} first"
        )
    return head


def require_new_version(repo: Path, version: Version, latest: Version | None) -> None:
    if latest is not None and version <= latest:
        raise ReleaseError(f"{version} is not newer than the latest release {latest}")
    if git(repo, "tag", "--list", str(version)):
        raise ReleaseError(f"tag {version} already exists locally")
    if remote_has_tag(repo, version):
        raise ReleaseError(f"tag {version} already exists on {REMOTE}")


# --- checks -----------------------------------------------------------------


def docs_image(repo: Path) -> str:
    for line in (repo / DOCS_WORKFLOW).read_text(encoding="utf-8").splitlines():
        match = DOCS_IMAGE_PATTERN.match(line)
        if match:
            return match.group(1)
    raise ReleaseError(f"no digest-pinned DOCS_IMAGE in {DOCS_WORKFLOW}")


def run_step(command: list[str], cwd: Path, name: str) -> None:
    print(f"==> {name}", flush=True)
    result = subprocess.run(command, cwd=cwd, check=False)
    if result.returncode != 0:
        raise ReleaseError(f"{name} failed with exit code {result.returncode}")


def run_release_checks(repo: Path, commit: str) -> None:
    """Run the two checks the release procedure requires on commit.

    Both run in a temporary clone of commit, so they check exactly what is
    tagged. The operator's ignored files, such as .env and .env.optional,
    never reach them: validate.sh would otherwise use a local .env instead of
    .env.example, and a stale one fails the Compose check that CI passes.
    The clone also works from a Git worktree, where the bind-mounted
    directory has no usable .git, and keeps public/ out of the checkout.
    """
    common_dir = Path(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    image = docs_image(repo)
    with tempfile.TemporaryDirectory(prefix="litellm-stack-release-") as scratch:
        clone = Path(scratch) / "repo"
        # Copy the objects: with Git's default hard links to the operator's
        # repository, Git in the docs container reported a sound commit as corrupt.
        git(repo, "clone", "--quiet", "--no-hardlinks", "--no-checkout", str(common_dir), str(clone))
        git(clone, "checkout", "--quiet", "-B", DEFAULT_BRANCH, commit)
        run_step(["./scripts/ci/validate.sh"], clone, "Hermetic validation (scripts/ci/validate.sh)")
        # docs.sh builds "dev" from the committed HEAD and needs every release tag.
        run_step(
            [
                "docker", "run", "--rm",
                "--env", f"DOCS_RUN_AS={os.getuid()}:{os.getgid()}",
                "--volume", f"{clone}:/repo",
                "--workdir", "/repo",
                "--env", "HOME=/tmp",
                "--env", "MAINTENANCE_FILE_LOGGING=false",
                "--env", f"DOCS_DEFAULT_BRANCH={DEFAULT_BRANCH}",
                "--entrypoint", "sh",
                image,
                "scripts/ci/docs.sh", "check",
            ],
            clone,
            "Documentation site build (scripts/ci/docs.sh check)",
        )


# --- commands ---------------------------------------------------------------


def command_prepare(args: argparse.Namespace, repo: Path) -> None:
    sync_with_master(repo)
    versions = release_versions(repo)
    if not versions:
        raise ReleaseError("no vX.Y.Z release tag found to compare from")
    latest = versions[-1]
    version = Version.parse(args.version) if args.version else latest.bump(args.bump)
    require_new_version(repo, version, latest)
    branch = f"release/{version}"
    if git(repo, "branch", "--list", branch) or git(
        repo, "ls-remote", "--heads", REMOTE, f"refs/heads/{branch}"
    ):
        raise ReleaseError(f"branch {branch} already exists")

    date = args.date or dt.date.today().isoformat()
    path = repo / CHANGELOG
    updated = release_changelog(path.read_text(encoding="utf-8"), version, latest, date)
    verify_changelog(updated, version)

    git(repo, "switch", "--quiet", "-c", branch)
    path.write_text(updated, encoding="utf-8")
    git(repo, "add", "--", CHANGELOG)
    git(
        repo, "commit", "--quiet",
        "-m", f"Prepare the {version} release",
        "-m", f"Move the unreleased changelog entries under {version} and update the "
              f"comparison links. Created by scripts/maintenance.py release prepare.",
    )
    print(f"Committed the {version} changelog on {branch} ({latest} -> {version}, {date}).")
    if args.push:
        git(repo, "push", "--quiet", "--set-upstream", REMOTE, branch)
        print(f"Pushed {branch} to {REMOTE}.")
    else:
        print(f"Next: git push --set-upstream {REMOTE} {branch}")
    print(
        f"Then open a pull request for {branch}, merge it into {DEFAULT_BRANCH}, check out the "
        f"merged {DEFAULT_BRANCH}, and run: scripts/maintenance.py release tag {version} --push"
    )


def command_tag(args: argparse.Namespace, repo: Path) -> None:
    version = Version.parse(args.version)
    commit = sync_with_master(repo)
    versions = release_versions(repo)
    require_new_version(repo, version, versions[-1] if versions else None)
    date = verify_changelog(git(repo, "show", f"{commit}:{CHANGELOG}"), version)
    print(f"{CHANGELOG} at {commit[:12]} records {version} ({date}).")

    run_release_checks(repo, commit)

    # The checks take minutes; refuse if master moved or the tree changed meanwhile.
    if sync_with_master(repo) != commit:
        raise ReleaseError(f"{REMOTE}/{DEFAULT_BRANCH} moved during the checks; run tag again")
    require_new_version(repo, version, versions[-1] if versions else None)
    git(repo, "tag", "--annotate", str(version), "-m", f"LiteLLM stack {version}", commit)
    print(f"Created annotated tag {version} on {commit[:12]}.")
    if args.push:
        git(repo, "push", "--quiet", REMOTE, f"refs/tags/{version}")
        print(f"Pushed {version}; the release pipelines are starting. The tag cannot be moved.")
    else:
        print(f"Next, to publish (cannot be undone): git push {REMOTE} refs/tags/{version}")


def command_verify_changelog(args: argparse.Namespace, repo: Path) -> None:
    version = Version.parse(args.version)
    path = Path(args.changelog) if args.changelog else repo / CHANGELOG
    date = verify_changelog(path.read_text(encoding="utf-8"), version)
    print(f"{CHANGELOG} records {version} ({date}).")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Cut a release in a fixed order. See the module docstring."
    )
    commands = parser.add_subparsers(dest="command", required=True)

    prepare = commands.add_parser("prepare", help="commit the release changelog on a branch")
    target = prepare.add_mutually_exclusive_group(required=True)
    target.add_argument("--version", help="release version, vMAJOR.MINOR.PATCH")
    target.add_argument("--bump", choices=("major", "minor", "patch"))
    prepare.add_argument("--date", help="release date, YYYY-MM-DD (default: today)")
    prepare.add_argument("--push", action="store_true", help="push the release branch")

    tag = commands.add_parser("tag", help="check master and create the release tag")
    tag.add_argument("version", help="release version, vMAJOR.MINOR.PATCH")
    tag.add_argument("--push", action="store_true", help="push the tag (cannot be undone)")

    verify = commands.add_parser("verify-changelog", help="check the changelog records a version")
    verify.add_argument("version", help="release version, vMAJOR.MINOR.PATCH")
    verify.add_argument("--changelog", help=argparse.SUPPRESS)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None, repo: Path = ROOT) -> int:
    args = parse_args(argv)
    handlers = {
        "prepare": command_prepare,
        "tag": command_tag,
        "verify-changelog": command_verify_changelog,
    }
    if args.command != "verify-changelog" and shutil.which("git") is None:
        print("release: git is not installed", file=sys.stderr)
        return 127
    try:
        handlers[args.command](args, repo)
    except ReleaseError as error:
        print(f"release: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
