from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("release", SCRIPTS / "commands" / "release.py")
assert SPEC is not None and SPEC.loader is not None
release = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = release
SPEC.loader.exec_module(release)

BASE = "https://example.invalid/stack"

UNRELEASED = f"""# Changelog

Intro.

## [Unreleased]

### Added

- A new thing.

## [v0.1.0] - 2026-01-01

### Added

- The first thing.

[Unreleased]: {BASE}/compare/v0.1.0...HEAD
[v0.1.0]: {BASE}/releases/tag/v0.1.0
"""

RELEASED = f"""# Changelog

Intro.

## [Unreleased]

## [v0.2.0] - 2026-02-02

### Added

- A new thing.

## [v0.1.0] - 2026-01-01

### Added

- The first thing.

[Unreleased]: {BASE}/compare/v0.2.0...HEAD
[v0.2.0]: {BASE}/compare/v0.1.0...v0.2.0
[v0.1.0]: {BASE}/releases/tag/v0.1.0
"""

V010 = release.Version(0, 1, 0)
V020 = release.Version(0, 2, 0)

# A neutral Git identity and no user or system configuration (such as tag
# signing), for both this test's git calls and the script's.
GIT_ENVIRONMENT = {
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.invalid",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.invalid",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": os.devnull,
}


def git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, **GIT_ENVIRONMENT},
    )
    return result.stdout.strip()


class VersionTests(unittest.TestCase):
    def test_parses_orders_and_bumps(self) -> None:
        version = release.Version.parse("v1.9.3")
        self.assertEqual(str(version), "v1.9.3")
        self.assertLess(version, release.Version.parse("v1.10.0"))
        self.assertEqual(str(version.bump("patch")), "v1.9.4")
        self.assertEqual(str(version.bump("minor")), "v1.10.0")
        self.assertEqual(str(version.bump("major")), "v2.0.0")

    def test_rejects_other_shapes(self) -> None:
        for text in ("1.2.3", "v1.2", "v01.2.3", "v1.2.3-rc1", "v1.2.3\n", "-v1.2.3"):
            with self.subTest(text=text), self.assertRaises(release.ReleaseError):
                release.Version.parse(text)


class ChangelogTests(unittest.TestCase):
    def test_release_moves_entries_and_links(self) -> None:
        self.assertEqual(release.release_changelog(UNRELEASED, V020, V010, "2026-02-02"), RELEASED)

    def test_released_changelog_verifies(self) -> None:
        self.assertEqual(release.verify_changelog(RELEASED, V020), "2026-02-02")

    def test_verify_refuses_entries_still_unreleased(self) -> None:
        # A tag cut before the changelog change was merged (as v0.6.0 was).
        with self.assertRaisesRegex(release.ReleaseError, "still has entries"):
            release.verify_changelog(UNRELEASED, V020)

    def test_verify_refuses_another_version(self) -> None:
        with self.assertRaisesRegex(release.ReleaseError, "newest"):
            release.verify_changelog(RELEASED, release.Version(0, 3, 0))

    def test_verify_refuses_missing_links(self) -> None:
        stale_link = RELEASED.replace("compare/v0.2.0...HEAD", "compare/v0.1.0...HEAD")
        with self.assertRaisesRegex(release.ReleaseError, "compares from v0.1.0"):
            release.verify_changelog(stale_link, V020)
        no_link = RELEASED.replace(f"[v0.2.0]: {BASE}/compare/v0.1.0...v0.2.0\n", "")
        with self.assertRaisesRegex(release.ReleaseError, "comparison link"):
            release.verify_changelog(no_link, V020)

    def test_release_refuses_unsafe_input(self) -> None:
        empty = UNRELEASED.replace("### Added\n\n- A new thing.\n\n", "")
        with self.assertRaisesRegex(release.ReleaseError, "nothing under"):
            release.release_changelog(empty, V020, V010, "2026-02-02")
        with self.assertRaisesRegex(release.ReleaseError, "latest release tag is v0.0.9"):
            release.release_changelog(UNRELEASED, V020, release.Version(0, 0, 9), "2026-02-02")
        with self.assertRaisesRegex(release.ReleaseError, "already has"):
            release.release_changelog(UNRELEASED, V010, V010, "2026-02-02")
        with self.assertRaisesRegex(release.ReleaseError, "YYYY-MM-DD"):
            release.release_changelog(UNRELEASED, V020, V010, "2 Feb 2026")

    def test_verify_changelog_command(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "CHANGELOG.md"
            path.write_text(RELEASED, encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(release.main(["verify-changelog", "v0.2.0", "--changelog", str(path)]), 0)
            path.write_text(UNRELEASED, encoding="utf-8")
            with contextlib.redirect_stderr(io.StringIO()) as error:
                self.assertEqual(release.main(["verify-changelog", "v0.2.0", "--changelog", str(path)]), 1)
            self.assertIn("still has entries", error.getvalue())

    def test_docs_image_comes_from_the_docs_workflow(self) -> None:
        self.assertRegex(release.docs_image(SCRIPTS.parent), r"@sha256:[0-9a-f]{64}$")


class ReleaseFlowTests(unittest.TestCase):
    """prepare and tag against a real clone of a local bare origin."""

    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        environment = mock.patch.dict(os.environ, GIT_ENVIRONMENT)
        environment.start()
        self.addCleanup(environment.stop)
        root = Path(scratch.name)
        self.origin = root / "origin.git"
        self.repo = root / "work"
        git(root, "init", "--quiet", "--bare", "--initial-branch=master", str(self.origin))
        git(root, "clone", "--quiet", str(self.origin), str(self.repo))
        git(self.repo, "switch", "--quiet", "-c", "master")
        (self.repo / "CHANGELOG.md").write_text(UNRELEASED, encoding="utf-8")
        git(self.repo, "add", "CHANGELOG.md")
        git(self.repo, "commit", "--quiet", "-m", "Initial")
        git(self.repo, "tag", "-a", "v0.1.0", "-m", "v0.1.0")
        git(self.repo, "push", "--quiet", "origin", "master", "refs/tags/v0.1.0")

    def run_release(self, *argv: str) -> tuple[int, str]:
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output), \
                mock.patch.object(release, "run_release_checks") as checks:
            code = release.main(list(argv), repo=self.repo)
        self.checks = checks
        return code, output.getvalue()

    def merge_release_branch(self, branch: str) -> None:
        git(self.repo, "push", "--quiet", "origin", f"{branch}:master")
        git(self.repo, "switch", "--quiet", "master")
        git(self.repo, "pull", "--quiet", "--ff-only", "origin", "master")

    def test_prepare_then_tag(self) -> None:
        code, output = self.run_release("prepare", "--bump", "minor", "--date", "2026-02-02", "--push")
        self.assertEqual(code, 0, output)
        self.assertEqual(git(self.repo, "branch", "--show-current"), "release/v0.2.0")
        self.assertEqual(git(self.repo, "show", "HEAD:CHANGELOG.md") + "\n", RELEASED)
        self.assertEqual(git(self.repo, "log", "-1", "--format=%s"), "Prepare the v0.2.0 release")
        self.assertTrue(git(self.origin, "branch", "--list", "release/v0.2.0"))

        code, output = self.run_release("tag", "v0.2.0")
        self.assertEqual(code, 1)
        self.assertIn("is not origin/master", output)

        self.merge_release_branch("release/v0.2.0")
        code, output = self.run_release("tag", "v0.2.0", "--push")
        self.assertEqual(code, 0, output)
        head = git(self.repo, "rev-parse", "HEAD")
        self.checks.assert_called_once_with(self.repo, head)
        self.assertEqual(git(self.repo, "rev-parse", "v0.2.0^{commit}"), head)
        self.assertEqual(git(self.repo, "cat-file", "-t", "v0.2.0"), "tag")
        self.assertEqual(git(self.origin, "rev-parse", "v0.2.0^{commit}"), head)

        code, output = self.run_release("tag", "v0.2.0")
        self.assertEqual(code, 1)
        self.assertIn("is not newer than the latest release v0.2.0", output)

    def test_tag_refuses_a_changelog_that_was_not_released(self) -> None:
        code, output = self.run_release("tag", "v0.2.0", "--push")
        self.assertEqual(code, 1)
        self.assertIn("still has entries under '## [Unreleased]'", output)
        self.checks.assert_not_called()
        self.assertEqual(git(self.repo, "tag", "--list", "v0.2.0"), "")
        self.assertEqual(git(self.origin, "tag", "--list", "v0.2.0"), "")

    def test_tag_does_not_push_without_push(self) -> None:
        self.run_release("prepare", "--version", "v0.2.0", "--date", "2026-02-02")
        self.merge_release_branch("release/v0.2.0")
        code, output = self.run_release("tag", "v0.2.0")
        self.assertEqual(code, 0, output)
        self.assertTrue(git(self.repo, "tag", "--list", "v0.2.0"))
        self.assertEqual(git(self.origin, "tag", "--list", "v0.2.0"), "")
        self.assertIn("git push origin refs/tags/v0.2.0", output)

    def test_tag_refuses_when_checks_fail(self) -> None:
        self.run_release("prepare", "--version", "v0.2.0", "--date", "2026-02-02")
        self.merge_release_branch("release/v0.2.0")
        failure = release.ReleaseError("Hermetic validation failed with exit code 1")
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output), \
                mock.patch.object(release, "run_release_checks", side_effect=failure):
            code = release.main(["tag", "v0.2.0", "--push"], repo=self.repo)
        self.assertEqual(code, 1)
        self.assertEqual(git(self.repo, "tag", "--list", "v0.2.0"), "")

    def test_checks_run_in_a_clean_clone_of_the_commit(self) -> None:
        # A stale local .env made validate.sh fail where CI passed.
        (self.repo / ".env").write_text("STALE=1\n", encoding="utf-8")
        head = git(self.repo, "rev-parse", "HEAD")
        steps = []

        def record(command: list[str], cwd: Path, name: str) -> None:
            steps.append((
                name, cwd, (cwd / ".env").exists(), git(cwd, "rev-parse", "HEAD"),
                git(cwd, "status", "--porcelain"),
            ))

        with mock.patch.object(release, "docs_image", return_value="docs@sha256:" + "0" * 64), \
                mock.patch.object(release, "run_step", side_effect=record):
            release.run_release_checks(self.repo, head)

        self.assertEqual([step[0] for step in steps], [
            "Hermetic validation (scripts/ci/validate.sh)",
            "Documentation site build (scripts/ci/docs.sh check)",
        ])
        for name, cwd, has_env, commit, status in steps:
            with self.subTest(step=name):
                self.assertNotEqual(cwd, self.repo)
                self.assertFalse(has_env)
                self.assertEqual(commit, head)
                self.assertEqual(status, "")
        self.assertFalse(steps[0][1].exists(), "the temporary clone is removed")

    def test_checks_clone_shares_no_git_files_with_the_repository(self) -> None:
        # Hard-linked objects failed the documentation build in Docker.
        linked = []

        def record(command: list[str], cwd: Path, name: str) -> None:
            files = [path for path in (cwd / ".git" / "objects").rglob("*") if path.is_file()]
            self.assertTrue(files)
            linked.extend(path for path in files if path.stat().st_nlink > 1)

        with mock.patch.object(release, "docs_image", return_value="docs@sha256:" + "0" * 64), \
                mock.patch.object(release, "run_step", side_effect=record):
            release.run_release_checks(self.repo, git(self.repo, "rev-parse", "HEAD"))

        self.assertEqual(linked, [])

    def test_prepare_refuses_unsafe_starts(self) -> None:
        (self.repo / "notes.txt").write_text("draft\n", encoding="utf-8")
        code, output = self.run_release("prepare", "--bump", "patch")
        self.assertEqual(code, 1)
        self.assertIn("uncommitted or untracked", output)
        (self.repo / "notes.txt").unlink()

        code, output = self.run_release("prepare", "--version", "v0.1.0")
        self.assertEqual(code, 1)
        self.assertIn("not newer", output)

        git(self.repo, "commit", "--quiet", "--allow-empty", "-m", "Local only")
        code, output = self.run_release("prepare", "--bump", "patch")
        self.assertEqual(code, 1)
        self.assertIn("is not origin/master", output)


if __name__ == "__main__":
    unittest.main()
