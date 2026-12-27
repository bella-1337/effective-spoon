from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import yaml

SCRIPTS = Path(__file__).resolve().parents[1]
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import maintenance_common  # noqa: E402

SPEC = importlib.util.spec_from_file_location("build_docs", SCRIPTS / "commands" / "build_docs.py")
assert SPEC is not None and SPEC.loader is not None
build_docs = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = build_docs
SPEC.loader.exec_module(build_docs)


PROFILES = ("prod", "dev", "lens", "openwebui", "bge-m3", "agents", "browser", "security", "docs")
BADGE = re.compile(r'<span class="profile profile-([a-z0-9-]+)">([a-z0-9-]+)</span>')


def badge_line_problems(line: str) -> list[str]:
    """Return what is wrong with a line that should hold only profile badges."""
    badges = BADGE.findall(line)
    problems = []
    if not badges or " ".join(f'<span class="profile profile-{c}">{t}</span>' for c, t in badges) != line.strip():
        problems.append("only badges separated by single spaces")
    labels = [text for _, text in badges]
    problems += [f"class {c} does not match label {t}" for c, t in badges if c != t]
    problems += [f"unknown profile {t}" for t in labels if t not in PROFILES]
    if labels != sorted(set(labels), key=lambda t: PROFILES.index(t) if t in PROFILES else 99):
        problems.append("list each profile once, in the order " + ", ".join(PROFILES))
    return problems


def markdown_lines(text: str) -> list[str]:
    lines, fenced = [], False
    for line in text.splitlines():
        if line.startswith(("```", "~~~")):
            fenced = not fenced
        lines.append("" if fenced or line.startswith(("```", "~~~")) else line)
    return lines


def page_badge_line(text: str) -> str | None:
    lines = markdown_lines(text)
    title = next((i for i, line in enumerate(lines) if line.startswith("# ")), None)
    if title is None:
        return None
    following = next((line for line in lines[title + 1 :] if line.strip()), "")
    return following if following.startswith('<span class="profile') else None


def heading_badges(text: str) -> dict[str, str]:
    lines, found = markdown_lines(text), {}
    for i, line in enumerate(lines):
        if line.startswith("##"):
            following = next((l for l in lines[i + 1 :] if l.strip()), "")
            if following.startswith('<span class="profile'):
                found[line.rstrip()] = following
    return found


def git(cwd: Path, *args: str) -> str:
    environment = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
        "GIT_CONFIG_NOSYSTEM": "1",
        "HOME": str(cwd),
    }
    result = subprocess.run(
        ["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True, env=environment
    )
    return result.stdout.strip()


class VersionPlanTests(unittest.TestCase):
    def version(self, name: str, kind: str) -> object:
        return build_docs.Version(name=name, ref=name, commit="0" * 40, kind=kind, source_ref=name)

    def test_manifest_lists_dev_first_and_aliases_newest_release_as_latest(self) -> None:
        versions = [
            self.version("dev", "dev"),
            self.version("v1.10.0", "release"),
            self.version("v1.9.2", "release"),
        ]
        self.assertEqual(
            build_docs.versions_manifest(versions),
            [
                {"version": "dev", "title": "dev (unreleased)", "aliases": []},
                {"version": "v1.10.0", "title": "v1.10.0 (latest)", "aliases": ["latest"]},
                {"version": "v1.9.2", "title": "v1.9.2", "aliases": []},
            ],
        )

    def test_manifest_without_releases_has_no_latest_alias(self) -> None:
        manifest = build_docs.versions_manifest([self.version("dev", "dev")])
        self.assertEqual(manifest, [{"version": "dev", "title": "dev (unreleased)", "aliases": []}])

    def test_release_tags_sort_numerically_and_ignore_other_tags(self) -> None:
        tags = "v1.9.0\nv1.10.0\nv1.2.3-rc1\nvnext\nv0.1.0\n"
        with mock.patch.object(build_docs, "git", return_value=tags):
            self.assertEqual(build_docs.release_tags(), ["v1.10.0", "v1.9.0", "v0.1.0"])

    def test_plan_skips_tags_without_the_documentation_site(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            git(repo, "init", "--quiet", "--initial-branch=master")
            (repo / "README.md").write_text("# Old\n", encoding="utf-8")
            git(repo, "add", "-A")
            git(repo, "commit", "--quiet", "-m", "Before the site")
            git(repo, "tag", "v0.2.0")
            (repo / "docs-site").mkdir()
            (repo / "mkdocs.yml").write_text("site_name: Test\n", encoding="utf-8")
            (repo / "docs-site" / "requirements.txt").write_text("\n", encoding="utf-8")
            git(repo, "add", "-A")
            git(repo, "commit", "--quiet", "-m", "Add the site")
            git(repo, "tag", "-a", "v0.3.0", "-m", "v0.3.0")
            with mock.patch.object(build_docs, "ROOT", repo), mock.patch.object(
                maintenance_common, "ROOT", repo
            ), mock.patch.object(build_docs, "capture", lambda args: git(repo, *args[1:]) + "\n"):
                versions = build_docs.plan_versions("refs/heads/master", "master")
        self.assertEqual([(v.name, v.kind, v.source_ref) for v in versions], [
            ("dev", "dev", "master"),
            ("v0.3.0", "release", "v0.3.0"),
        ])

    def test_plan_skips_releases_without_the_warranty_and_licence_notice(self) -> None:
        tags = ["v0.1.1", "v0.1.0", "v0.0.9"]
        with mock.patch.object(build_docs, "release_tags", return_value=tags), \
                mock.patch.object(build_docs, "git", return_value="0" * 40), \
                mock.patch.object(build_docs, "has_docs", return_value=True):
            versions = build_docs.plan_versions("refs/heads/master", "master")
        self.assertEqual([v.name for v in versions], ["dev", "v0.1.1"])

    def test_plan_keeps_only_the_newest_releases(self) -> None:
        tags = ["v0.9.0", "v0.8.0", "v0.7.0", "v0.6.0", "v0.5.0", "v0.4.0", "v0.3.0"]
        with mock.patch.object(build_docs, "release_tags", return_value=tags), \
                mock.patch.object(build_docs, "git", return_value="0" * 40), \
                mock.patch.object(build_docs, "has_docs", side_effect=lambda ref: ref != "refs/tags/v0.8.0"):
            limited = build_docs.plan_versions("refs/heads/master", "master", releases=5)
            every = build_docs.plan_versions("refs/heads/master", "master", releases=0)
        # A tag without the site does not count towards the limit.
        self.assertEqual(
            [v.name for v in limited], ["dev", "v0.9.0", "v0.7.0", "v0.6.0", "v0.5.0", "v0.4.0"]
        )
        self.assertEqual(len(every), 7)

    def test_release_limit_reads_the_option_then_the_environment(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(build_docs.RELEASES_ENV, None)
            self.assertEqual(build_docs.release_limit(None), build_docs.DEFAULT_RELEASES)
            self.assertEqual(build_docs.DEFAULT_RELEASES, 5)
            self.assertEqual(build_docs.release_limit("0"), 0)
            self.assertEqual(build_docs.release_limit("3"), 3)
        with mock.patch.dict(os.environ, {build_docs.RELEASES_ENV: "2"}):
            self.assertEqual(build_docs.release_limit(None), 2)
            self.assertEqual(build_docs.release_limit("7"), 7)
        for raw in ("-1", "five", "1.5", "1000", "", "٣"):
            with self.subTest(raw=raw), self.assertRaises(maintenance_common.ScriptError):
                build_docs.release_limit(raw)

    def test_releases_option_is_parsed_and_wired_into_every_build(self) -> None:
        parse = build_docs.parser().parse_args
        self.assertEqual(parse(["site", "--releases", "5"]).releases, "5")
        self.assertEqual(parse(["versions", "--releases", "0"]).releases, "0")
        self.assertEqual(parse(["serve", "--all-versions", "--releases", "3"]).releases, "3")
        with self.assertRaises(maintenance_common.ScriptError):
            build_docs.serve(types.SimpleNamespace(site=None, all_versions=False, releases="3", dev_addr="127.0.0.1:8000"))
        with self.assertRaises(maintenance_common.ScriptError):
            build_docs.serve(types.SimpleNamespace(site="/site", all_versions=True, releases=None, dev_addr="127.0.0.1:8000"))
        # The default and the validation live in build_docs.py only; the
        # other builds pass DOCS_RELEASES through without a default of their own.
        dockerfile = (build_docs.ROOT / "docs-site" / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("ARG DOCS_RELEASES=\n", dockerfile)
        workflow = (build_docs.ROOT / ".github" / "workflows" / "docs.yml").read_text(encoding="utf-8")
        self.assertIn("--env DOCS_RELEASES", workflow)
        compose = yaml.safe_load((build_docs.ROOT / "compose.optional.yml").read_text(encoding="utf-8"))
        self.assertEqual(compose["services"]["docs"]["build"]["args"]["DOCS_RELEASES"], "${DOCS_RELEASES:-}")
        for path in ("scripts/ci/docs.sh", "docs-site/Dockerfile", ".gitlab/ci/docs.yml", "compose.optional.yml"):
            with self.subTest(path=path):
                text = (build_docs.ROOT / path).read_text(encoding="utf-8")
                self.assertNotRegex(text, r"DOCS_RELEASES(?::-|=|: \")5")


class OutputSafetyTests(unittest.TestCase):
    def test_refuses_the_repository_root_and_its_parents(self) -> None:
        for path in (str(build_docs.ROOT), str(build_docs.ROOT.parent)):
            with self.assertRaises(maintenance_common.ScriptError):
                build_docs.prepare_output(path)

    def test_refuses_a_foreign_non_empty_directory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "keep.txt").write_text("data", encoding="utf-8")
            with self.assertRaises(maintenance_common.ScriptError):
                build_docs.prepare_output(directory)
            self.assertTrue((Path(directory) / "keep.txt").exists())

    def test_reuses_and_empties_its_own_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "public"
            build_docs.prepare_output(str(output))
            (output / "stale.html").write_text("old", encoding="utf-8")
            build_docs.prepare_output(str(output))
            self.assertEqual(sorted(p.name for p in output.iterdir()), [build_docs.OUTPUT_MARKER])

    def test_root_files_redirect_to_latest_and_block_crawlers(self) -> None:
        versions = [
            build_docs.Version("dev", "dev", "a" * 40, "dev", "master"),
            build_docs.Version("v1.0.0", "v1.0.0", "b" * 40, "release", "v1.0.0"),
        ]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            build_docs.write_root_files(output, versions, "https://docs.example.internal/stack")
            self.assertIn('url=latest/"', (output / "index.html").read_text(encoding="utf-8"))
            self.assertIn("Disallow: /", (output / "robots.txt").read_text(encoding="utf-8"))
            self.assertIn(
                'href="https://docs.example.internal/stack/"',
                (output / "404.html").read_text(encoding="utf-8"),
            )
            self.assertEqual(json.loads((output / "versions.json").read_text())[1]["aliases"], ["latest"])

    def test_root_redirects_to_dev_before_the_first_release(self) -> None:
        versions = [build_docs.Version("dev", "dev", "a" * 40, "dev", "master")]
        with tempfile.TemporaryDirectory() as directory:
            build_docs.write_root_files(Path(directory), versions, "")
            self.assertIn('url=dev/"', (Path(directory) / "index.html").read_text(encoding="utf-8"))


class ContextTests(unittest.TestCase):
    def arguments(self, **values: str | None) -> object:
        return types.SimpleNamespace(
            repo_url=values.get("repo_url"),
            repo_kind=values.get("repo_kind"),
            default_branch=values.get("default_branch"),
        )

    def test_gitlab_ci_supplies_repository_and_default_branch(self) -> None:
        environment = {
            "GITLAB_CI": "true",
            "CI_PROJECT_URL": "https://gitlab.example.internal/platform/litellm-stack",
            "CI_DEFAULT_BRANCH": "main",
        }
        with mock.patch.dict(os.environ, environment, clear=True):
            context = build_docs.detect_context(self.arguments())
        self.assertEqual(
            context,
            build_docs.Context(
                "https://gitlab.example.internal/platform/litellm-stack", "gitlab", "main"
            ),
        )

    def test_github_actions_supplies_repository(self) -> None:
        environment = {
            "GITHUB_ACTIONS": "true",
            "GITHUB_SERVER_URL": "https://github.com",
            "GITHUB_REPOSITORY": "example/stack",
            "DOCS_DEFAULT_BRANCH": "master",
        }
        with mock.patch.dict(os.environ, environment, clear=True):
            context = build_docs.detect_context(self.arguments())
        self.assertEqual(context, build_docs.Context("https://github.com/example/stack", "github", "master"))

    def test_rejects_a_plain_http_repository_url(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True), self.assertRaises(
            maintenance_common.ScriptError
        ):
            build_docs.detect_context(
                self.arguments(repo_url="http://git.example.internal/x", default_branch="master")
            )


class VisibilityTests(unittest.TestCase):
    def check(self, status: int, allow_public: str = "") -> None:
        arguments = types.SimpleNamespace(url="https://docs.example.internal/")
        with mock.patch.object(build_docs, "anonymous_status", return_value=status), mock.patch.dict(
            os.environ, {"DOCS_ALLOW_PUBLIC_PAGES": allow_public}
        ):
            build_docs.verify_private(arguments)

    def test_public_site_is_refused(self) -> None:
        with self.assertRaises(maintenance_common.ScriptError):
            self.check(200)

    def test_public_site_passes_only_with_explicit_override(self) -> None:
        self.check(200, allow_public="true")

    def test_sign_in_redirect_and_denials_pass(self) -> None:
        for status in (302, 401, 403):
            self.check(status)

    def test_first_deployment_is_allowed_with_a_warning(self) -> None:
        self.check(404)

    def test_unexpected_status_fails_closed(self) -> None:
        with self.assertRaises(maintenance_common.ScriptError):
            self.check(500)

    def test_non_https_and_empty_urls_are_refused(self) -> None:
        for url in ("http://docs.example.internal/", ""):
            with self.assertRaises(maintenance_common.ScriptError):
                build_docs.verify_private(types.SimpleNamespace(url=url))


class RepositoryContractTests(unittest.TestCase):
    def test_docs_image_is_identical_on_both_platforms(self) -> None:
        workflow = (ROOT / ".github" / "workflows" / "docs.yml").read_text(encoding="utf-8")
        images = (ROOT / ".gitlab" / "ci" / "images.yml").read_text(encoding="utf-8")
        github = next(
            line.split(":", 1)[1].strip()
            for line in workflow.splitlines()
            if line.strip().startswith("DOCS_IMAGE:")
        )
        gitlab = next(
            line.split(":", 1)[1].strip().strip('"')
            for line in images.splitlines()
            if line.strip().startswith("DOCS_IMAGE:")
        )
        self.assertEqual(github, gitlab)

    def test_every_markdown_file_is_in_the_navigation(self) -> None:
        # Zensical publishes every Markdown file outside the excluded
        # directories; one missing from nav is reachable only by search.
        config = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
        navigation = config[config.index("\nnav:") :]
        excluded = {"site", "public", "dist", "logs", "backups", "node_modules", "upgrade-state", "var"}
        for directory, subdirectories, files in os.walk(ROOT):
            subdirectories[:] = [
                name for name in subdirectories if not name.startswith(".") and name not in excluded
            ]
            if Path(directory).relative_to(ROOT).as_posix() == "docs-site":
                # Reader versions replace their page at build time.
                subdirectories[:] = [name for name in subdirectories if name != "human"]
            for name in files:
                if name.endswith(".md"):
                    path = Path(directory, name).relative_to(ROOT).as_posix()
                    self.assertIn(f": {path}\n", navigation, f"{path} is missing from mkdocs.yml nav")

    def test_site_publishes_documentation_files_only(self) -> None:
        config = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
        rules = config[config.index("exclude_docs: |") :].split("\n\n", 1)[0].splitlines()[1:]
        rules = [rule.strip() for rule in rules]
        self.assertEqual(rules[0], "*", "exclude_docs must start by excluding everything")
        # Zensical honours a directory exclusion only in the /** form.
        for hidden in ("**/.*/**", "/site/**", "/public/**"):
            self.assertIn(hidden, rules)
        # The Markdown for AI models is published; the reader versions are
        # never published as pages of their own.
        self.assertIn("!/llm/**", rules)
        self.assertIn("/docs-site/human/**", rules)
        self.assertGreater(rules.index("/docs-site/human/**"), rules.index("!*.md"))

    def test_every_reader_version_matches_the_current_page(self) -> None:
        # A page changed without its reader version: the site would fall back
        # to the page, so refresh docs-site/human/<page> and stamp it.
        pages = set(build_docs.published_pages(ROOT))
        for page in build_docs.human_pages(ROOT):
            with self.subTest(page=page):
                self.assertIn(page, pages, f"docs-site/human/{page} has no page")
                state, body = build_docs.human_state(ROOT, page)
                self.assertEqual(
                    state,
                    "fresh",
                    f"{page} changed after its reader version was written; update "
                    f"docs-site/human/{page}, then run scripts/build-docs.py human-stamp {page}",
                )
                self.assertTrue(body.strip())

    def test_core_guides_have_reader_versions_and_no_other_page_does(self) -> None:
        # Only the guides in WITH_READER_VERSION have a reader version; every
        # other page is shown as written (see docs/documentation-site.md).
        human = set(build_docs.human_pages(ROOT))
        pages = set(build_docs.published_pages(ROOT))
        self.assertEqual(
            sorted(set(build_docs.WITH_READER_VERSION) - human),
            [],
            "write docs-site/human/<page> for each core guide, then run scripts/build-docs.py human-stamp <page>",
        )
        self.assertEqual(
            sorted(human - set(build_docs.WITH_READER_VERSION)),
            [],
            "only the guides in WITH_READER_VERSION have a reader version; delete the others",
        )
        self.assertEqual(sorted(set(build_docs.WITH_READER_VERSION) - pages), [])

    def test_reader_versions_keep_every_heading_of_their_page(self) -> None:
        # Other pages link to headings by anchor; the strict build checks the
        # links of the reader versions only, so check the anchors here.
        def headings(text: str) -> list[str]:
            found, fenced = [], False
            for line in text.splitlines():
                if line.startswith(("```", "~~~")):
                    fenced = not fenced
                elif not fenced and line.startswith("#"):
                    found.append(line.rstrip())
            return found

        for page in build_docs.human_pages(ROOT):
            with self.subTest(page=page):
                original = (ROOT / page).read_text(encoding="utf-8")
                body = build_docs.human_state(ROOT, page)[1]
                missing = [h for h in headings(original) if h not in headings(body)]
                self.assertEqual(missing, [], f"docs-site/human/{page} drops headings")

    def test_every_page_states_its_profiles_under_the_title(self) -> None:
        # Readers must see at once which Compose profile a page applies to;
        # docs/documentation-site.md#profile-badges sets the convention.
        for page in build_docs.published_pages(ROOT):
            with self.subTest(page=page):
                line = page_badge_line((ROOT / page).read_text(encoding="utf-8"))
                self.assertIsNotNone(line, f"{page}: put a profile badge line right under the title")
                self.assertEqual(badge_line_problems(line), [], page)

    def test_profile_badges_are_well_formed(self) -> None:
        # A typo in a class or label would show an unstyled or wrong badge.
        pages = [ROOT / page for page in build_docs.published_pages(ROOT)]
        pages += [ROOT / "docs-site" / "human" / page for page in build_docs.human_pages(ROOT)]
        for path in pages:
            text = path.read_text(encoding="utf-8")
            for match in re.finditer(r'<span class="profile[^"]*">[^<]*</span>', text):
                with self.subTest(page=path.relative_to(ROOT).as_posix(), badge=match.group(0)):
                    self.assertEqual(badge_line_problems(match.group(0)), [])
            self.assertEqual(
                text.count('class="profile'),
                len(re.findall(r'<span class="profile[^"]*">[^<]*</span>', text)),
                f"{path}: malformed profile badge",
            )

    def test_reader_versions_keep_the_profile_badges_of_their_page(self) -> None:
        # The site shows the reader version in place of the page, so it must
        # carry the same page badges and the same badge under each heading.
        for page in build_docs.human_pages(ROOT):
            with self.subTest(page=page):
                original = (ROOT / page).read_text(encoding="utf-8")
                body = build_docs.human_state(ROOT, page)[1]
                self.assertEqual(page_badge_line(body), page_badge_line(original))
                reader = heading_badges(body)
                for heading, badges in heading_badges(original).items():
                    self.assertEqual(reader.get(heading), badges, f"{heading} in docs-site/human/{page}")

    def test_docs_image_build_context_includes_the_staging_script(self) -> None:
        ignore = (ROOT / "docs-site" / "Dockerfile.dockerignore").read_text(encoding="utf-8")
        self.assertIn("!scripts/commands/build_docs.py\n", ignore)
        self.assertIn("!scripts/commands/__init__.py\n", ignore)
        dockerfile = (ROOT / "docs-site" / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("python3 -m commands.build_docs site --working-tree", dockerfile)
        self.assertIn("--mount=type=bind,from=git-history,target=/git,readonly", dockerfile)
        self.assertIn('"serve", "--site", "/site"', dockerfile)
        self.assertNotIn("!.git", ignore)

    def test_build_refuses_a_site_with_hidden_paths(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            site = Path(directory)
            (site / "index.html").write_text("ok", encoding="utf-8")
            build_docs.check_published(site)
            leaked = site / ".docs-cache" / "venvs" / "LICENSE"
            leaked.mkdir(parents=True)
            with self.assertRaises(maintenance_common.ScriptError):
                build_docs.check_published(site)


class StagingTests(unittest.TestCase):
    PAGE = "docs/guide.md"
    ORIGINAL = "# Guide\n\nThe full reference text.\n"

    def test_stages_the_demo_films_but_no_other_video(self) -> None:
        from pathlib import PurePosixPath

        self.assertTrue(build_docs.is_staged(PurePosixPath("docs/assets/videos/semantic-cache.mp4")))
        self.assertTrue(build_docs.is_staged(PurePosixPath("docs/assets/videos/semantic-cache.png")))
        self.assertFalse(build_docs.is_staged(PurePosixPath("var/demo-videos/today-stitched.mp4")))
        self.assertFalse(build_docs.is_staged(PurePosixPath("today-stitched.mp4")))

    def tree(self, root: Path) -> Path:
        for path, text in {
            "README.md": "# Home\n",
            self.PAGE: self.ORIGINAL,
            "mkdocs.yml": "site_name: Test\n",
            "diagrams/README.md": "# Diagrams\n",
            "diagrams/01-a.mmd": "flowchart TD\n",
            "diagrams/01-a.html": "<svg/>",
            "diagrams/assets/mermaid.min.js": "//",
            "diagrams/assets/diagram-controls.js": "//",
            "docs-site/overrides/main.html": "",
            "litellm/provider-secrets/vertex.json": "{}",
            "litellm/config.prod.yaml": "model_list: []\n",
            ".env": "SECRET=1\n",
            "site/old.md": "# Old build\n",
        }.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text, encoding="utf-8")
        return root

    def human(self, root: Path, body: str, original: str | None = None) -> None:
        human = root / "docs-site" / "human" / self.PAGE
        human.parent.mkdir(parents=True, exist_ok=True)
        stamp = build_docs.human_stamp(self.PAGE, (original or self.ORIGINAL).encode())
        human.write_text(stamp + "\n" + body, encoding="utf-8")

    def test_page_urls_follow_directory_urls(self) -> None:
        self.assertEqual(build_docs.page_url("README.md"), "")
        self.assertEqual(build_docs.page_url("diagrams/README.md"), "diagrams/")
        self.assertEqual(build_docs.page_url("docs/getting-started.md"), "docs/getting-started/")
        self.assertEqual(build_docs.llm_copy("README.md"), "llm/index.md.txt")
        self.assertEqual(
            build_docs.llm_copy("docs/getting-started.md"), "llm/docs/getting-started/index.md.txt"
        )

    def test_reader_versions_are_an_allowlist_of_whole_paths(self) -> None:
        self.assertTrue(build_docs.needs_reader_version("docs/getting-started.md"))
        self.assertFalse(build_docs.needs_reader_version("docs/dns-entries.md"))
        self.assertFalse(build_docs.needs_reader_version("AGENTS.md"))
        self.assertFalse(build_docs.needs_reader_version("other/docs/getting-started.md"))

    def test_published_pages_skip_hidden_build_and_reader_directories(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = self.tree(Path(directory))
            self.human(root, "# Guide\n")
            self.assertEqual(
                build_docs.published_pages(root), ["README.md", "diagrams/README.md", self.PAGE]
            )
            self.assertEqual(build_docs.human_pages(root), [self.PAGE])

    def test_fresh_reader_version_is_shown_and_the_original_is_published(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = self.tree(Path(directory))
            self.human(root, "# Guide\n\nIn plain words.\n")
            build_docs.stage_pages(root, root)
            self.assertEqual((root / self.PAGE).read_text(), "# Guide\n\nIn plain words.\n")
            self.assertEqual(
                (root / "llm/docs/guide/index.md.txt").read_text(), self.ORIGINAL
            )
            self.assertEqual((root / "llm/index.md.txt").read_text(), "# Home\n")
            self.assertFalse((root / "docs-site" / "human").exists())

    def test_stale_reader_version_falls_back_to_the_page(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = self.tree(Path(directory))
            self.human(root, "# Guide\n\nOutdated.\n", original="# Guide\n\nOlder text.\n")
            self.assertEqual(build_docs.human_state(root, self.PAGE)[0], "stale")
            build_docs.stage_pages(root, root)
            self.assertEqual((root / self.PAGE).read_text(), self.ORIGINAL)

    def test_unstamped_or_orphaned_reader_versions_fail(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = self.tree(Path(directory))
            human = root / "docs-site" / "human" / self.PAGE
            human.parent.mkdir(parents=True)
            human.write_text("# Guide\n", encoding="utf-8")
            with self.assertRaisesRegex(maintenance_common.ScriptError, "stamp"):
                build_docs.stage_pages(root, root)
        with tempfile.TemporaryDirectory() as directory:
            root = self.tree(Path(directory))
            orphan = root / "docs-site" / "human" / "docs" / "gone.md"
            orphan.parent.mkdir(parents=True)
            orphan.write_text("# Gone\n", encoding="utf-8")
            with self.assertRaisesRegex(maintenance_common.ScriptError, "without a page"):
                build_docs.stage_pages(root, root)

    def test_staging_copies_only_published_files(self) -> None:
        with tempfile.TemporaryDirectory() as source_dir, tempfile.TemporaryDirectory() as stage_dir:
            source = self.tree(Path(source_dir))
            self.human(source, "# Guide\n\nIn plain words.\n")
            stage = Path(stage_dir)
            # Branding adds its own files to every staged tree; BrandingTests cover them.
            with mock.patch.object(build_docs, "ROOT", source), mock.patch.object(build_docs, "apply_branding") as brand:
                build_docs.stage_working_tree(stage)
            brand.assert_called_once_with(stage)
            staged = sorted(
                path.relative_to(stage).as_posix() for path in stage.rglob("*") if path.is_file()
            )
            self.assertEqual(staged, [
                "README.md",
                "diagrams/01-a.mmd",
                "diagrams/README.md",
                "diagrams/assets/mermaid.min.js",
                "docs-site/overrides/main.html",
                "docs/guide.md",
                "llm/diagrams/index.md.txt",
                "llm/docs/guide/index.md.txt",
                "llm/index.md.txt",
                "mkdocs.yml",
            ])
            self.assertIn("In plain words.", (stage / self.PAGE).read_text())
            self.assertEqual((source / self.PAGE).read_text(), self.ORIGINAL)

    def test_staging_refuses_the_repository_itself(self) -> None:
        with self.assertRaises(maintenance_common.ScriptError):
            build_docs.stage_pages(build_docs.ROOT, build_docs.ROOT)

    def test_stamp_refuses_paths_outside_the_published_pages(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = self.tree(Path(directory))
            self.human(root, "# Guide\n")
            with mock.patch.object(build_docs, "ROOT", root):
                for page in ("../outside.md", "litellm/config.prod.yaml", "docs/missing.md"):
                    with self.assertRaises(maintenance_common.ScriptError):
                        build_docs.human_stamp_command(types.SimpleNamespace(pages=[page]))

    def test_symlinked_reader_version_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = self.tree(Path(directory))
            human = root / "docs-site" / "human" / self.PAGE
            human.parent.mkdir(parents=True)
            human.symlink_to(root / "README.md")
            with self.assertRaisesRegex(maintenance_common.ScriptError, "symlink"):
                build_docs.stage_pages(root, root)

    def test_stamp_records_the_current_page(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = self.tree(Path(directory))
            self.human(root, "# Guide\n", original="# Guide\n\nOlder text.\n")
            with mock.patch.object(build_docs, "ROOT", root):
                build_docs.human_stamp_command(types.SimpleNamespace(pages=[self.PAGE]))
                self.assertEqual(build_docs.human_state(root, self.PAGE), ("fresh", "# Guide\n"))


class DiagramRenderingTests(unittest.TestCase):
    def tree(self, root: Path, *, html: bool) -> Path:
        (root / "diagrams").mkdir()
        (root / "scripts").mkdir()
        (root / "scripts" / "render-diagrams.py").write_text("", encoding="utf-8")
        (root / "diagrams" / "01-sample.mmd").write_text("flowchart TD\n", encoding="utf-8")
        if html:
            (root / "diagrams" / "01-sample.html").write_text("<svg/>", encoding="utf-8")
        return root

    def test_renders_with_the_renderer_of_the_same_tree(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = self.tree(Path(temporary), html=False)
            with mock.patch.object(build_docs.subprocess, "run", return_value=mock.Mock(returncode=0)) as run:
                build_docs.render_diagrams(source)
            run.assert_called_once_with(
                [sys.executable, str(source / "scripts" / "render-diagrams.py")], cwd=source, check=False
            )

    def test_release_with_committed_html_is_published_as_tagged(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = self.tree(Path(temporary), html=True)
            with mock.patch.object(build_docs.subprocess, "run", return_value=mock.Mock(returncode=0)) as run:
                build_docs.render_diagrams(source)
                run.assert_not_called()
                build_docs.render_diagrams(source, always=True)
                run.assert_called_once()

    def test_failed_rendering_fails_the_build(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = self.tree(Path(temporary), html=False)
            with mock.patch.object(build_docs.subprocess, "run", return_value=mock.Mock(returncode=1)):
                with self.assertRaisesRegex(maintenance_common.ScriptError, "could not render"):
                    build_docs.render_diagrams(source)


class EditLinkTests(unittest.TestCase):
    def test_dev_and_local_builds_edit_on_the_default_branch(self) -> None:
        github = build_docs.Context("https://github.com/example/stack", "github", "main")
        gitlab = build_docs.Context("https://gitlab.example.internal/x/stack", "gitlab", "main")
        self.assertEqual(build_docs.edit_uri(github, "dev", "main"), "edit/main/")
        self.assertEqual(build_docs.edit_uri(gitlab, "local", "main"), "-/edit/main/")

    def test_releases_link_to_the_file_at_their_tag(self) -> None:
        github = build_docs.Context("https://github.com/example/stack", "github", "main")
        gitlab = build_docs.Context("https://gitlab.example.internal/x/stack", "gitlab", "main")
        self.assertEqual(build_docs.edit_uri(github, "release", "v1.2.3"), "blob/v1.2.3/")
        self.assertEqual(build_docs.edit_uri(gitlab, "release", "v1.2.3"), "-/blob/v1.2.3/")

    def test_build_date_is_not_parsed_as_a_yaml_date(self) -> None:
        # !ENV values are parsed as YAML, and Zensical rejects date objects.
        context = build_docs.Context("", "github", "main")
        env = build_docs.docs_environment(context, version="dev", kind="dev", source_ref="main", commit="")
        self.assertRegex(env["DOCS_BUILD_DATE"], r"^\d{4}-\d{2}-\d{2} UTC$")


class AllVersionsPreviewTests(unittest.TestCase):
    def test_dev_addr_accepts_ipv4_names_and_bracketed_ipv6(self) -> None:
        self.assertEqual(build_docs.parse_dev_addr("127.0.0.1:8000"), ("127.0.0.1", 8000))
        self.assertEqual(build_docs.parse_dev_addr("localhost:9000"), ("localhost", 9000))
        self.assertEqual(build_docs.parse_dev_addr("[::1]:8000"), ("::1", 8000))

    def test_dev_addr_rejects_a_missing_or_invalid_port(self) -> None:
        for raw in ("127.0.0.1", ":8000", "127.0.0.1:", "127.0.0.1:http", "127.0.0.1:0", "127.0.0.1:70000"):
            with self.subTest(raw=raw), self.assertRaises(maintenance_common.ScriptError):
                build_docs.parse_dev_addr(raw)

    def test_serve_parses_the_all_versions_flag(self) -> None:
        self.assertFalse(build_docs.parser().parse_args(["serve"]).all_versions)
        self.assertTrue(build_docs.parser().parse_args(["serve", "--all-versions"]).all_versions)

    def test_plan_puts_dev_before_the_release_versions(self) -> None:
        release = build_docs.Version(name="v1.0.0", ref="refs/tags/v1.0.0", commit="1" * 40, kind="release", source_ref="v1.0.0")
        with mock.patch.object(build_docs, "release_versions", return_value=[release]), \
                mock.patch.object(build_docs, "git", return_value="2" * 40):
            versions = build_docs.plan_versions("refs/heads/master", "master")
        self.assertEqual([version.name for version in versions], ["dev", "v1.0.0"])

    def test_serve_parses_the_site_option(self) -> None:
        self.assertEqual(build_docs.parser().parse_args(["serve", "--site", "/site"]).site, "/site")
        with self.assertRaises(maintenance_common.ScriptError):
            build_docs.serve(types.SimpleNamespace(site="/site", all_versions=True, dev_addr="127.0.0.1:8000"))

    def test_serving_a_directory_without_a_built_site_fails(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(maintenance_common.ScriptError):
                build_docs.serve_built_site(types.SimpleNamespace(site=directory, dev_addr="127.0.0.1:0"))

    def test_site_working_tree_options_are_checked(self) -> None:
        parse = build_docs.parser().parse_args
        args = parse(["site", "--working-tree", "--dev-commit", ""])
        self.assertTrue(args.working_tree)
        self.assertEqual(args.dev_commit, "")
        context = build_docs.Context(repo_url="", repo_kind="github", default_branch="master")
        with mock.patch.object(build_docs, "detect_context", return_value=context):
            for argv in (["site", "--working-tree", "--dev-ref", "HEAD"], ["site", "--dev-commit", "abc1234"]):
                with self.subTest(argv=argv), self.assertRaises(maintenance_common.ScriptError):
                    build_docs.build_site(parse(argv))

    def test_working_tree_commit_accepts_only_a_sha_or_empty(self) -> None:
        self.assertEqual(build_docs.working_tree_commit(""), "")
        self.assertEqual(build_docs.working_tree_commit("a" * 40), "a" * 40)
        for bad in ("HEAD", "abc", "A" * 40, "a" * 41, "abc1234;rm"):
            with self.subTest(bad=bad), self.assertRaises(maintenance_common.ScriptError):
                build_docs.working_tree_commit(bad)

    def test_preview_server_serves_files_but_never_lists_directories(self) -> None:
        import threading
        import urllib.error
        import urllib.request

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "dev").mkdir()
            (root / "dev" / "index.html").write_text("dev home", encoding="utf-8")
            (root / "empty").mkdir()
            (root / "versions.json").write_text("[]", encoding="utf-8")
            (root / ".docs-build").write_text("marker", encoding="utf-8")
            (root / "dev" / ".hidden").write_text("hidden", encoding="utf-8")
            server = build_docs.PreviewServer("127.0.0.1", 0, root)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_address[1]}"
            try:
                with mock.patch.object(build_docs.PreviewHandler, "log_message"):
                    with urllib.request.urlopen(f"{base}/dev/", timeout=5) as response:
                        self.assertEqual(response.read(), b"dev home")
                    with urllib.request.urlopen(f"{base}/versions.json", timeout=5) as response:
                        self.assertEqual(response.read(), b"[]")
                    for path in ("/empty/", "/", "/.docs-build", "/dev/.hidden", "/dev/%2Ehidden"):
                        with self.subTest(path=path), self.assertRaises(urllib.error.HTTPError) as caught:
                            urllib.request.urlopen(base + path, timeout=5)
                        self.assertEqual(caught.exception.code, 404)
                        caught.exception.close()
                    (root / "404.html").write_text("site not found page", encoding="utf-8")
                    with self.assertRaises(urllib.error.HTTPError) as caught:
                        urllib.request.urlopen(f"{base}/missing/", timeout=5)
                    self.assertEqual(caught.exception.code, 404)
                    self.assertEqual(caught.exception.read(), b"site not found page")
                    self.assertNotIn("Python", caught.exception.headers.get("Server", ""))
                    caught.exception.close()
            finally:
                server.shutdown()
                server.server_close()


class BrandingTests(unittest.TestCase):
    CONFIG = (
        "site_name: Sovereign LLM Gateway\n"
        "theme:\n"
        "  name: material\n"
        "  logo: docs-site/assets/logo.svg\n"
        "  favicon: docs-site/assets/favicon.svg\n"
        "extra_css:\n"
        "  - docs-site/assets/stylesheets/extra.css\n"
        "\n"
        "extra_javascript:\n"
        "  - x.js\n"
    )

    def stage(self, directory: Path) -> Path:
        tree = directory / "tree"
        (tree / "docs-site" / "overrides").mkdir(parents=True)
        (tree / "mkdocs.yml").write_text(self.CONFIG, encoding="utf-8")
        (tree / "docs-site" / "overrides" / "main.html").write_text(
            build_docs.HERO_EYEBROW, encoding="utf-8"
        )
        for page in ("README.md", "CHANGELOG.md"):
            (tree / page).write_text("# Sovereign LLM Gateway\n", encoding="utf-8")
            copy = tree / build_docs.llm_copy(page)
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_text("# Sovereign LLM Gateway\n", encoding="utf-8")
        return tree

    def brand_dir(self, directory: Path) -> Path:
        assets = directory / "brand"
        assets.mkdir()
        (assets / "logo.svg").write_text("<svg/>", encoding="utf-8")
        (assets / "logo-dark.png").write_bytes(b"png")
        (assets / "favicon.svg").write_text("<svg/>", encoding="utf-8")
        (assets / "theme.css").write_text(":root { --md-accent-fg-color: red; }\n", encoding="utf-8")
        return assets

    def assert_theme_switcher(self, tree: Path, default: str) -> None:
        config = (tree / "mkdocs.yml").read_text(encoding="utf-8")
        themes = [build_docs.DEFAULT_THEME, *(t for t in build_docs.available_themes() if t != build_docs.DEFAULT_THEME)]
        self.assertIn(f'extra:\n  docs_theme: "{default}"\n  docs_themes: {json.dumps(themes)}\n', config)
        self.assertIn("  - docs-site/assets/brand/brand.css\n", config)
        self.assertEqual(
            (tree / build_docs.THEME_SWITCHER_PARTIAL).read_bytes(),
            (ROOT / build_docs.THEME_SWITCHER_PARTIAL).read_bytes(),
        )
        css = (tree / build_docs.BRAND_OUTPUT_DIR / "brand.css").read_text(encoding="utf-8")
        # Every preset is present, and none applies until the reader picks it.
        self.assertIn('html[data-docs-theme="indigo"],\n[data-docs-theme="indigo"] [data-md-color-scheme="default"] {', css)
        self.assertIn('[data-docs-theme="contrast"] .md-typeset a {', css)
        self.assertNotRegex(css, r'(?m)^(:root|\[data-md-color-scheme|\.md-)')

    def test_unbranded_site_offers_the_theme_switcher(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            tree = self.stage(Path(directory))
            branding = build_docs.branding_from_values(theme="emerald")
            self.assertTrue(branding.is_placeholder)
            build_docs.apply_branding(tree, branding)
            self.assert_theme_switcher(tree, "emerald")
            config = (tree / "mkdocs.yml").read_text(encoding="utf-8")
            self.assertIn("site_name: Sovereign LLM Gateway\n", config)
            self.assertIn("  logo: docs-site/assets/logo.svg\n", config)

    def test_placeholder_brand_keeps_its_name_and_offers_the_theme_switcher(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            tree = self.stage(base)
            assets = base / build_docs.PLACEHOLDER_ASSETS_DIR
            assets.mkdir(parents=True)
            (assets / "logo.svg").write_text("<svg/>", encoding="utf-8")
            branding = build_docs.branding_from_values(
                build_docs.PLACEHOLDER_COMPANY, build_docs.PLACEHOLDER_ASSETS_DIR.as_posix(), root=base
            )
            self.assertTrue(branding.is_placeholder)
            build_docs.apply_branding(tree, branding)
            self.assert_theme_switcher(tree, build_docs.DEFAULT_THEME)
            config = (tree / "mkdocs.yml").read_text(encoding="utf-8")
            self.assertIn('site_name: "Foo-Bar AI Gateway"\n', config)
            self.assertIn("  logo: docs-site/assets/brand/logo.svg\n", config)

    def test_a_real_brand_keeps_one_theme(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            placeholder = base / build_docs.PLACEHOLDER_ASSETS_DIR
            placeholder.mkdir(parents=True)
            self.brand_dir(base)
            real = (
                ("Acme", ""),  # a real name
                ("Acme", build_docs.PLACEHOLDER_ASSETS_DIR.as_posix()),  # a real name with the example images
                (build_docs.PLACEHOLDER_COMPANY, "brand"),  # the example name with real images
            )
            for company, assets_dir in real:
                with self.subTest(company=company, assets_dir=assets_dir):
                    self.assertFalse(build_docs.branding_from_values(company, assets_dir, root=base).is_placeholder)
            # A theme.css of its own makes the example directory a real brand.
            (placeholder / "theme.css").write_text(":root { --md-accent-fg-color: red; }\n", encoding="utf-8")
            branding = build_docs.branding_from_values(
                build_docs.PLACEHOLDER_COMPANY, build_docs.PLACEHOLDER_ASSETS_DIR.as_posix(), root=base
            )
            self.assertFalse(branding.is_placeholder)
            tree = self.stage(base)
            build_docs.apply_branding(tree, build_docs.branding_from_values("Acme", theme="indigo"))
            self.assertNotIn("docs_themes", (tree / "mkdocs.yml").read_text(encoding="utf-8"))
            self.assertFalse((tree / build_docs.THEME_SWITCHER_PARTIAL).exists())
            css = (tree / build_docs.BRAND_OUTPUT_DIR / "brand.css").read_text(encoding="utf-8")
            self.assertEqual(css, (ROOT / build_docs.THEMES_DIR / "indigo.css").read_text(encoding="utf-8"))

    def test_every_preset_meets_the_wcag_contrast_minimums(self) -> None:
        for theme in build_docs.available_themes():
            css = (ROOT / build_docs.THEMES_DIR / f"{theme}.css").read_text(encoding="utf-8")
            results = build_docs.theme_contrast(css)
            # Links, header text, and accent are always judged, in both modes.
            judged = {(mode, label) for mode, label, _fg, _bg, ratio, _minimum in results if ratio is not None}
            for mode in ("light", "dark"):
                for label in ("links", "header text", "accent"):
                    self.assertIn((mode, label), judged, f"{theme}: {mode} {label}")
            for mode, label, foreground, background, ratio, minimum in results:
                if ratio is not None:
                    with self.subTest(theme=theme, mode=mode, check=label):
                        self.assertGreaterEqual(ratio, minimum, f"{foreground} on {background}")

    def test_the_company_colours_guide_example_passes_theme_check(self) -> None:
        guide = (ROOT / "docs" / "company-colours.md").read_text(encoding="utf-8")
        match = re.search(r"\n   ```css\n(.*?)\n   ```\n", guide, re.DOTALL)
        assert match is not None, "docs/company-colours.md lost its theme.css template"
        example = "\n".join(line.removeprefix("   ") for line in match.group(1).splitlines())
        results = build_docs.theme_contrast(example)
        self.assertTrue(all(ratio >= minimum for *_rest, ratio, minimum in results if ratio is not None))
        for theme in build_docs.available_themes():
            with self.subTest(theme=theme):
                self.assertIn(f"`{theme}`", guide)

    def test_theme_check_judges_layers_in_cascade_order(self) -> None:
        preset = ':root,\n[data-md-color-scheme="default"] { --md-typeset-a-color: #be123c; }\n'
        # A company layer that sets a pale link colour for light mode only.
        company = ":root, [data-md-color-scheme='default'] { --brand: #ffd0d0; --md-typeset-a-color: var(--brand); }"
        results = {(m, label): (fg, ratio) for m, label, fg, _bg, ratio, _min in build_docs.theme_contrast(preset, company)}
        self.assertEqual(results[("light", "links")][0], "var(--brand)")
        self.assertLess(results[("light", "links")][1], 1.5)
        # Dark mode keeps extra.css's own dark link colour, which wins on <body>.
        self.assertGreater(results[("dark", "links")][1], 4.5)
        self.assertAlmostEqual(
            build_docs.contrast_ratio((0, 0, 0, 1.0), (1, 1, 1, 1.0)), 21.0, places=3
        )
        self.assertIsNone(build_docs.resolve_colour("rgb(0 0 0)", {}))
        with tempfile.TemporaryDirectory() as directory:
            pale = Path(directory) / "theme.css"
            pale.write_text(company, encoding="utf-8")
            with self.assertRaises(maintenance_common.ScriptError):
                build_docs.theme_check(types.SimpleNamespace(css=[str(pale)]))

    def test_presets_must_be_flat_rules_to_be_switchable(self) -> None:
        self.assertTrue(build_docs.theme_switcher_css())
        self.assertEqual(
            build_docs.scope_theme("/* x */\n:root, .a b { --c: 1; }\n", "t"),
            'html[data-docs-theme="t"],\n[data-docs-theme="t"] .a b { --c: 1;\n}\n',
        )
        for css in ("@media print { :root { --c: 1; } }\n", ":root { --c: 1; } stray\n"):
            with self.subTest(css=css), self.assertRaises(maintenance_common.ScriptError):
                build_docs.scope_theme(css, "t")

    def test_company_name_logo_and_theme_reach_the_staged_tree(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            tree = self.stage(base)
            assets = self.brand_dir(base)
            branding = build_docs.branding_from_values("Foo & Bar", assets.name, "indigo", root=base)
            build_docs.apply_branding(tree, branding)
            config = (tree / "mkdocs.yml").read_text(encoding="utf-8")
            self.assertIn('site_name: "Foo & Bar AI Gateway"\n', config)
            self.assertIn("  logo: docs-site/assets/brand/logo.svg\n", config)
            self.assertIn("  favicon: docs-site/assets/brand/favicon.svg\n", config)
            self.assertIn(
                "  - docs-site/assets/stylesheets/extra.css\n  - docs-site/assets/brand/brand.css\n\n", config
            )
            output = tree / build_docs.BRAND_OUTPUT_DIR
            css = (output / "brand.css").read_text(encoding="utf-8")
            indigo = (ROOT / build_docs.THEMES_DIR / "indigo.css").read_text(encoding="utf-8")
            # The preset first, then the company's own styles, then the dark logo.
            self.assertLess(css.index(indigo), css.index("color: red"))
            self.assertIn('content: url("logo-dark.png")', css)
            self.assertTrue((output / "logo.svg").is_file())
            banner = (tree / "docs-site" / "overrides" / "main.html").read_text(encoding="utf-8")
            self.assertIn(">Foo &amp; Bar AI Gateway<", banner)
            # Pages and their Copy for LLM text name the company; the changelog keeps its history.
            for page, title in (("README.md", "Foo & Bar AI Gateway"), ("CHANGELOG.md", "Sovereign LLM Gateway")):
                for path in (page, build_docs.llm_copy(page)):
                    with self.subTest(path=path):
                        self.assertEqual((tree / path).read_text(encoding="utf-8"), f"# {title}\n")

    def test_theme_without_company_changes_only_the_styles(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            tree = self.stage(Path(directory))
            build_docs.apply_branding(tree, build_docs.branding_from_values(theme="contrast"))
            config = (tree / "mkdocs.yml").read_text(encoding="utf-8")
            self.assertIn("site_name: Sovereign LLM Gateway\n", config)
            self.assertIn("  logo: docs-site/assets/logo.svg\n", config)
            self.assertEqual((tree / "README.md").read_text(encoding="utf-8"), "# Sovereign LLM Gateway\n")
            self.assertIn("  - docs-site/assets/brand/brand.css\n", config)

    def test_refuses_unsafe_names_unknown_themes_and_linked_files(self) -> None:
        for name in ("<script>", 'A"B', "x" * 61, " "):
            with self.subTest(name=name), self.assertRaises(maintenance_common.ScriptError):
                build_docs.branding_from_values(name + "!" if name == " " else name)
        with self.assertRaises(maintenance_common.ScriptError):
            build_docs.branding_from_values(theme="../extra")
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            tree = self.stage(base)
            assets = base / "brand"
            assets.mkdir()
            secret = base / "secret.txt"
            secret.write_text("secret", encoding="utf-8")
            (assets / "theme.css").symlink_to(secret)
            branding = build_docs.branding_from_values("Foo-Bar", "brand", root=base)
            with self.assertRaises(maintenance_common.ScriptError):
                build_docs.apply_branding(tree, branding)

    def test_every_preset_is_documented_and_the_example_brand_works(self) -> None:
        guide = (ROOT / "docs" / "documentation-site.md").read_text(encoding="utf-8")
        for theme in build_docs.available_themes():
            with self.subTest(theme=theme):
                self.assertIn(f"`{theme}`", guide)
        self.assertEqual(build_docs.DEFAULT_THEME in build_docs.available_themes(), True)

    def test_branding_file_is_read_and_checked(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            self.brand_dir(base)
            path = base / build_docs.BRANDING_FILE
            path.parent.mkdir(parents=True)
            # No file: the site keeps its own name and offers the theme switcher.
            branding = build_docs.branding_from_file(path, root=base)
            self.assertEqual((branding.company, branding.theme, branding.assets), ("", "slate", None))
            self.assertTrue(branding.is_placeholder)
            path.write_text('company_name = "Foo-Bar"\nassets_dir = "brand"\ntheme = "indigo"\n', encoding="utf-8")
            branding = build_docs.branding_from_file(path, root=base)
            self.assertEqual((branding.company, branding.theme, branding.assets), ("Foo-Bar", "indigo", (base / "brand").resolve()))
            for body in (
                'company_name = "Foo-Bar"\nassets_dir = "../elsewhere"\n',
                'company_name = "Foo-Bar"\nassets_dir = "/etc"\n',
                'company_name = "Foo-Bar"\nassets_dir = "."\n',
                'company_name = "Foo-Bar"\nassets_dir = "missing"\n',
                'company_name = 3\n',
                'logo = "x.svg"\n',
                'company_name = "Foo-Bar\n',
            ):
                with self.subTest(body=body), self.assertRaises(maintenance_common.ScriptError):
                    path.write_text(body, encoding="utf-8")
                    build_docs.branding_from_file(path, root=base)


class BrandingParityTests(unittest.TestCase):
    """GitHub and GitLab Pages, docs serve, and the docs image must show the same site."""

    def test_the_environment_cannot_change_the_branding(self) -> None:
        expected = build_docs.branding_from_file()
        overrides = {"BRAND_COMPANY_NAME": "Other Co", "BRAND_ASSETS_DIR": "branding", "DOCS_THEME": "contrast"}
        with mock.patch.dict(os.environ, overrides):
            self.assertEqual(build_docs.branding_from_file(), expected)

    def test_committed_branding_is_valid_and_matches_the_gateway_example(self) -> None:
        branding = build_docs.branding_from_file()
        self.assertTrue(branding.company)
        self.assertIsNotNone(branding.assets)
        example = dict(
            line.split("=", 1)
            for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
            if line.startswith(("BRAND_COMPANY_NAME=", "BRAND_ASSETS_DIR="))
        )
        self.assertEqual(branding.company, example["BRAND_COMPANY_NAME"])
        self.assertEqual(branding.assets, (ROOT / example["BRAND_ASSETS_DIR"]).resolve())

    def test_the_image_reads_only_the_committed_branding(self) -> None:
        dockerfile = (ROOT / "docs-site" / "Dockerfile").read_text(encoding="utf-8")
        for setting in ("BRAND_COMPANY_NAME", "BRAND_ASSETS_DIR", "DOCS_THEME", "from=branding"):
            with self.subTest(setting=setting):
                self.assertNotIn(setting, dockerfile)
        compose = yaml.safe_load((ROOT / "compose.optional.yml").read_text(encoding="utf-8"))
        build = compose["services"]["docs"]["build"]
        # No branding argument: only the revision and how many releases to keep.
        self.assertEqual(set(build.get("args", {})), {"STACK_REPOSITORY_REVISION", "DOCS_RELEASES"})
        self.assertEqual(set(build.get("additional_contexts", {})), {"git-history"})
        # The build context must carry the branding file and the brand directory.
        allowlist = (ROOT / "docs-site" / "Dockerfile.dockerignore").read_text(encoding="utf-8").splitlines()
        assets = build_docs.branding_from_file().assets
        assert assets is not None
        top = assets.relative_to(ROOT).parts[0]
        self.assertIn(f"!{top}/", allowlist)
        self.assertIn("!docs-site/", allowlist)

    def test_doctor_reports_gateway_branding_that_differs_from_the_site(self) -> None:
        branding = build_docs.branding_from_file()
        assert branding.assets is not None
        assets = "./" + branding.assets.relative_to(ROOT).as_posix()
        self.assertEqual(build_docs.gateway_branding_drift(branding.company, assets, branding), [])
        self.assertEqual(build_docs.gateway_branding_drift("", "", branding), [])
        drift = build_docs.gateway_branding_drift("Other Co", "./branding", branding)
        self.assertEqual(len(drift), 2)
        self.assertIn("BRAND_COMPANY_NAME is 'Other Co'", drift[0])
        self.assertIn("BRAND_ASSETS_DIR is './branding'", drift[1])

    def test_ci_builds_set_no_branding_of_their_own(self) -> None:
        for path in (ROOT / ".github" / "workflows" / "docs.yml", ROOT / ".gitlab" / "ci" / "docs.yml",
                     ROOT / "scripts" / "ci" / "docs.sh"):
            text = path.read_text(encoding="utf-8")
            for setting in ("BRAND_COMPANY_NAME", "BRAND_ASSETS_DIR", "DOCS_THEME"):
                with self.subTest(path=path.name, setting=setting):
                    self.assertNotIn(setting, text)


class HeroDiagramTests(unittest.TestCase):
    """Connectors in the hero diagrams must stay visible.

    The connector group is drawn before the components, so a filled shape
    drawn after it hides any connector segment under it, or an arrowhead that
    ends inside it.
    """

    PARTIALS = ("hero-stack.html", "hero-dev-stack.html")
    NS = "{http://www.w3.org/2000/svg}"
    TOKEN = re.compile(r"[A-Za-z]|-?\d*\.?\d+")

    def path_points(self, d: str) -> list[list[tuple[float, float]]]:
        tokens, subpaths, i, cmd, x, y = self.TOKEN.findall(d), [], 0, "", 0.0, 0.0
        while i < len(tokens):
            if tokens[i].isalpha():
                cmd = tokens[i]
                i += 1
                if cmd in "Zz":
                    continue
            arity = {"M": 2, "L": 2, "H": 1, "V": 1, "A": 7}[cmd.upper()]
            values = [float(token) for token in tokens[i:i + arity]]
            i += arity
            relative = cmd.islower()
            if cmd.upper() in "ML":
                x, y = (x + values[0], y + values[1]) if relative else values
            elif cmd.upper() == "H":
                x = x + values[0] if relative else values[0]
            elif cmd.upper() == "V":
                y = y + values[0] if relative else values[0]
            else:
                x, y = (x + values[5], y + values[6]) if relative else (values[5], values[6])
            if cmd.upper() == "M":
                subpaths.append([(x, y)])
                cmd = "l" if relative else "L"
            else:
                subpaths[-1].append((x, y))
        return subpaths

    def covering_shapes(self, svg, connectors) -> list[tuple[float, float, float, float, str]]:
        shapes, after = [], False
        for element in svg.iter():
            if element is connectors:
                after = True
                continue
            fill = element.get("fill")
            if (not after or "ring" in (element.get("class") or "").split() or fill in (None, "none")
                    or element.get("fill-opacity") == "0" or element.get("opacity") == "0"):
                continue
            if element.tag == self.NS + "rect":
                x, y = float(element.get("x", 0)), float(element.get("y", 0))
                shapes.append((x, y, x + float(element.get("width")), y + float(element.get("height")), element.get("owner", "")))
            elif element.tag == self.NS + "path":
                points = [point for sub in self.path_points(element.get("d")) for point in sub]
                xs, ys = [point[0] for point in points], [point[1] for point in points]
                shapes.append((min(xs), min(ys), max(xs), max(ys), element.get("owner", "")))
        return shapes

    @staticmethod
    def inside(point, box, margin=0.75) -> bool:
        return box[0] + margin < point[0] < box[2] - margin and box[1] + margin < point[1] < box[3] - margin

    def covered(self, start, end, box, margin=0.75) -> bool:
        (x1, y1), (x2, y2) = start, end
        if x1 == x2:
            return box[0] + margin < x1 < box[2] - margin and max(min(y1, y2), box[1] + margin) < min(max(y1, y2), box[3] - margin)
        if y1 == y2:
            return box[1] + margin < y1 < box[3] - margin and max(min(x1, x2), box[0] + margin) < min(max(x1, x2), box[2] - margin)
        return any(self.inside((x1 + (x2 - x1) * k / 50, y1 + (y2 - y1) * k / 50), box, margin) for k in range(1, 50))

    def test_no_connector_is_hidden_behind_a_component(self) -> None:
        import xml.etree.ElementTree as ET

        for name in self.PARTIALS:
            source = (ROOT / "docs-site" / "overrides" / "partials" / name).read_text(encoding="utf-8")
            source = re.sub(r"\{\{.*?\}\}", "x", re.sub(r"\{#.*?#\}", "", source, flags=re.S))
            svg = ET.fromstring(source[source.index("<svg"):source.index("</svg>") + len("</svg>")])
            for anchor in svg.iter(self.NS + "a"):
                for element in anchor.iter():
                    element.set("owner", anchor.get("id", ""))
            connectors = next(group for group in svg.iter(self.NS + "g")
                              if any("c" in (path.get("class") or "").split() for path in group.iter(self.NS + "path")))
            shapes = self.covering_shapes(svg, connectors)
            problems = []
            for path in connectors.iter(self.NS + "path"):
                for points in self.path_points(path.get("d")):
                    for index, (start, end) in enumerate(zip(points, points[1:])):
                        for box in shapes:
                            if index == 0 and self.inside(points[0], box, -1):
                                continue  # a connector may leave its own component
                            if self.covered(start, end, box):
                                problems.append(f"{path.get('d')} runs under {box[4] or 'a shape'}")
                    problems += [f"{path.get('d')} ends inside {box[4] or 'a shape'}" for box in shapes if self.inside(points[-1], box)]
            with self.subTest(partial=name):
                self.assertEqual(problems, [])


if __name__ == "__main__":
    unittest.main()
