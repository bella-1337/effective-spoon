"""Build, preview, and assemble the versioned documentation site.

The pages are the repository's own Markdown files, published by Zensical
from mkdocs.yml, plus the diagrams rendered from diagrams/*.mmd. The toolchain is installed from the hash-locked
docs-site/requirements.txt of each version into a cached uv virtual
environment, so an old release is rebuilt with the toolchain it was released
with.

Every build runs on a staged copy of the published files. Where
docs-site/human/ holds a reader version of a page, written for the current
text of that page, the site shows it; otherwise it shows the page itself.
The page's own Markdown, the reference text for AI models, is published next
to it under llm/, and the "Copy for LLM" button copies it.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import html
import http.server
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import threading
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Iterator, Sequence

from maintenance_common import LOG, ROOT, ScriptError, capture, fail, run_main

USAGE = """Usage: scripts/maintenance.py docs COMMAND [OPTIONS]

Build the documentation site with the hash-locked Zensical toolchain from
docs-site/requirements.txt, installed with uv into .docs-cache/.

Commands:
  serve [--dev-addr HOST:PORT] [--all-versions [--releases N] | --site DIR]
      Preview the working tree with live reload (default 127.0.0.1:8000).
      With --all-versions, build the releases the site command builds plus
      the working tree as "dev", and serve them with the version selector;
      edits rebuild dev, and you reload the page to see them. With --site,
      serve a site that `site` built into DIR (the docs profile does this).
  build
      Build the working tree once in strict mode into site/.
  site [--output DIR] [--dev-ref REF | --working-tree [--dev-commit SHA]] [--site-url URL]
       [--releases N]
      Build the versioned site (default: public/): "dev" from the default
      branch, one version per release tag vMAJOR.MINOR.PATCH newer than v0.1.0
      that contains mkdocs.yml, up to the newest N of them (--releases), a
      "latest" copy of the newest release,
      versions.json for the version selector, and a root page that redirects
      to latest (or dev). --working-tree builds "dev" from the working tree,
      uncommitted changes included; its pages name --dev-commit (an empty
      value means unknown), else HEAD.
  versions [--dev-ref REF] [--releases N]
      Print the versions the site command would build, as JSON.
  verify-private URL
      Fail when URL serves content to an anonymous visitor.
  stage --output DIR
      Copy the published files of the working tree into DIR, an absent or
      empty directory, with the reader versions swapped in and the Markdown
      for AI models under llm/ (the docs image builds from this).
  human-status
      List every page and its reader version: fresh, stale (written for an
      older text), missing (a guide without one), or as-is (a page that the
      site shows as written, such as the agent instructions).
  human-stamp PAGE...
      Record that the reader version of each PAGE (for example
      docs/getting-started.md) now matches the page's current text.
  theme-check [CSS...]
      Check colour contrast against WCAG minimums in light and dark mode:
      links, body text, and header text at 4.5:1, the accent at 3:1. Without
      CSS, check every preset and, when the brand directory in
      docs-site/branding.toml has a theme.css, that file on its preset.

Options for build, site, and versions:
  --repo-url URL        Repository for source and edit links
                        (default: from GitHub Actions or GitLab CI, else mkdocs.yml)
  --repo-kind KIND      github or gitlab (default: from CI, else github)
  --default-branch NAME Default branch (default: from CI or origin/HEAD, else master)

Option for site, versions, and serve --all-versions:
  --releases N          Build only the newest N releases, plus dev; 0 builds
                        every release (default: DOCS_RELEASES, else 5)

Environment:
  DOCS_ALLOW_PUBLIC_PAGES=true  let verify-private accept a public site
  DOCS_RELEASES=N               default for --releases

Branding: every build, local or CI, and the docs image read the site's name,
brand directory, and colour theme from docs-site/branding.toml, so they all
show the same site.
"""

REQUIREMENTS = Path("docs-site") / "requirements.txt"
CACHE = ROOT / ".docs-cache"
DOCS_PYTHON = "3.13"
OUTPUT_MARKER = ".docs-build"
SITE_DIR = "site"  # site_dir in mkdocs.yml; Zensical has no option to override it
RELEASE_TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
COMMIT_SHA = re.compile(r"^[0-9a-f]{7,40}$")
VERSION_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
REPO_KINDS = ("github", "gitlab")
LATEST = "latest"
DEV = "dev"
HTTP_TIMEOUT_SECONDS = 20
# Pages of releases up to and including this one carry no warranty disclaimer
# or licence notice, so those releases are no longer published.
LAST_UNPUBLISHED_RELEASE = (0, 1, 0)
# How many releases the versioned site keeps, newest first, when neither
# --releases nor DOCS_RELEASES says otherwise; 0 keeps every release.
DEFAULT_RELEASES = 5
MAX_RELEASES = 999
RELEASES_ENV = "DOCS_RELEASES"
# Reader versions of pages, at the same relative path as the page.
HUMAN_DIR = PurePosixPath("docs-site") / "human"
VISUAL_GUIDES_DIR = PurePosixPath("docs") / "visual-guides"
# Each page's own Markdown is published at llm/<page URL>index.md.txt; .txt
# because Zensical turns every .md file into a page.
LLM_DIR = "llm"
LLM_FILE = "index.md.txt"
# First line of a reader version: the page it was written for and the SHA-256
# of that page's text at the time. A changed page makes the stamp stale.
HUMAN_STAMP = re.compile(
    r"\A<!-- human-version-of: (?P<page>\S+) sha256: (?P<digest>[0-9a-f]{64}) -->\n+"
)
# Directories that exclude_docs in mkdocs.yml never publishes, at any depth.
UNPUBLISHED_DIRS = frozenset(
    {
        "site", "public", "dist", "var", "logs", "backups", "upgrade-state",
        "security-metrics", "security-reports", "security-state",
        "node_modules", "__pycache__",
    }
)
SYNC_INTERVAL_SECONDS = 1.0
# Pages with a plainer reader version in docs-site/human/: the guides people
# read from start to finish. Every other page is shown as written. The unit
# tests fail on a missing reader version for these pages and on a reader
# version for any other page. Older releases built by this script keep the
# reader versions they were tagged with.
WITH_READER_VERSION = (
    "README.md",
    "docs/getting-started.md",
    "OPERATIONS-GAME-DAY.md",
    "docs/presidio-guardrails.md",
    "docs/backup-and-restore.md",
)
# Branding and colour themes, applied to every staged version (see
# apply_branding). The themes come from the working tree, so older releases
# get the current presets too.
THEMES_DIR = PurePosixPath("docs-site") / "assets" / "stylesheets" / "themes"
BRAND_OUTPUT_DIR = PurePosixPath("docs-site") / "assets" / "brand"
# The one source of the site's branding: every build reads it from the working
# tree, never from the environment, so GitHub and GitLab Pages, docs serve, and
# the docs image show the same site.
BRANDING_FILE = PurePosixPath("docs-site") / "branding.toml"
BRANDING_KEYS = ("company_name", "assets_dir", "theme")
DEFAULT_THEME = "slate"
THEME_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
DEFAULT_SITE_NAME = "Sovereign LLM Gateway"
SITE_NAME_SUFFIX = " AI Gateway"
# Letters, digits, spaces, and the punctuation of company names. No < > " or
# backslash, so the name is safe in YAML, HTML text, and HTML attributes.
BRAND_NAME = re.compile(r"^\w[\w .,&'()+-]{0,59}$")
BRAND_FILE_MAX_BYTES = 1024 * 1024
BRAND_IMAGE_SUFFIXES = (".svg", ".png", ".webp", ".jpg", ".jpeg")
# File stem in the brand directory -> accepted suffixes, first match wins.
BRAND_FILES = {
    "logo": BRAND_IMAGE_SUFFIXES,
    "logo-dark": BRAND_IMAGE_SUFFIXES,
    "favicon": (".svg", ".png", ".ico"),
}
BRAND_THEME_CSS = "theme.css"
BRAND_STYLESHEET = "brand.css"
# The repository's example brand. A site that carries only it (or no brand at
# all) offers readers a theme switcher; a real brand keeps its one theme.
PLACEHOLDER_COMPANY = "Foo-Bar"
PLACEHOLDER_ASSETS_DIR = PurePosixPath("branding") / "foo-bar"
# The header's light/dark toggle plus the theme menu, copied from the working
# tree into every staged version so older releases get the switcher too.
THEME_SWITCHER_PARTIAL = PurePosixPath("docs-site") / "overrides" / "partials" / "palette.html"
THEME_ATTRIBUTE = "data-docs-theme"
CSS_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
CSS_RULE = re.compile(r"\s*([^{}]+?)\s*\{([^{}]*)\}")
CSS_VARIABLE = re.compile(r"(--[\w-]+)\s*:\s*([^;]+?)\s*(?:;|$)")
HEX_COLOUR = re.compile(r"^#([0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
LIGHT_SELECTORS = {":root", '[data-md-color-scheme="default"]'}
DARK_SELECTORS = {'[data-md-color-scheme="slate"]'}
# Material's light page background, which extra.css keeps.
MATERIAL_LIGHT_BACKGROUND = "#ffffff"
# theme-check: (label, foreground variable, background variable, WCAG minimum).
# 4.5:1 is WCAG AA for body text; 3:1 for the accent, which marks hover and
# focus rather than carrying text on its own.
THEME_CONTRAST_CHECKS = (
    ("links", "--md-typeset-a-color", "--md-default-bg-color", 4.5),
    ("body text", "--md-default-fg-color", "--md-default-bg-color", 4.5),
    ("header text", "--md-primary-bg-color", "--md-primary-fg-color", 4.5),
    ("accent", "--md-accent-fg-color", "--md-default-bg-color", 3.0),
)
HERO_EYEBROW = f'<span class="docs-hero__eyebrow">{DEFAULT_SITE_NAME}</span>'
# Pages that name the default on purpose: the change history and the guide
# that explains the branding. Every other page names the company's site.
KEEP_DEFAULT_NAME = ("CHANGELOG.md", "docs/documentation-site.md")


@dataclass(frozen=True)
class Version:
    name: str
    ref: str
    commit: str
    kind: str  # "dev" or "release"
    source_ref: str


@dataclass(frozen=True)
class Context:
    repo_url: str
    repo_kind: str
    default_branch: str


# --------------------------------------------------------------------------
# Git and repository context


def git(*args: str) -> str:
    return capture(["git", *args]).strip()


def git_ok(*args: str) -> bool:
    result = subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, check=False, text=True
    )
    return result.returncode == 0


def detect_context(args: argparse.Namespace) -> Context:
    env = os.environ
    repo_url, repo_kind, default_branch = "", "github", ""
    if env.get("GITHUB_ACTIONS") == "true" and env.get("GITHUB_REPOSITORY"):
        server = env.get("GITHUB_SERVER_URL", "https://github.com")
        repo_url = f"{server}/{env['GITHUB_REPOSITORY']}"
        default_branch = env.get("DOCS_DEFAULT_BRANCH", "")
    elif env.get("GITLAB_CI") == "true" and env.get("CI_PROJECT_URL"):
        repo_url, repo_kind = env["CI_PROJECT_URL"], "gitlab"
        default_branch = env.get("CI_DEFAULT_BRANCH", "")
    repo_url = args.repo_url or repo_url
    repo_kind = (args.repo_kind or repo_kind).lower()
    if repo_kind not in REPO_KINDS:
        fail(f"--repo-kind must be one of: {', '.join(REPO_KINDS)}")
    if repo_url and not repo_url.startswith("https://"):
        fail(f"repository URL must use https://: {repo_url}")
    default_branch = args.default_branch or default_branch or origin_head() or "master"
    return Context(repo_url=repo_url, repo_kind=repo_kind, default_branch=default_branch)


def origin_head() -> str:
    if not git_ok("symbolic-ref", "--quiet", "refs/remotes/origin/HEAD"):
        return ""
    return git("symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD").removeprefix(
        "origin/"
    )


def resolve_dev_ref(requested: str | None, default_branch: str) -> str:
    candidates = (
        [requested]
        if requested
        else [f"refs/remotes/origin/{default_branch}", f"refs/heads/{default_branch}"]
    )
    for candidate in candidates:
        if git_ok("rev-parse", "--verify", "--quiet", f"{candidate}^{{commit}}"):
            return candidate
    fail(
        f"cannot find the dev revision ({' or '.join(candidates)}); fetch the default "
        "branch or pass --dev-ref"
    )
    raise AssertionError("unreachable")


def has_docs(ref: str) -> bool:
    return all(
        git_ok("cat-file", "-e", f"{ref}:{path}") for path in ("mkdocs.yml", REQUIREMENTS.as_posix())
    )


def release_number(tag: str) -> tuple[int, int, int]:
    match = RELEASE_TAG.match(tag)
    if match is None:
        fail(f"not a release tag: {tag}")
        raise AssertionError("unreachable")
    major, minor, patch = (int(part) for part in match.groups())
    return major, minor, patch


def release_tags() -> list[str]:
    """Release tags, newest first."""
    names = [name for name in git("tag", "--list", "v*").splitlines() if RELEASE_TAG.match(name)]
    return sorted(names, key=release_number, reverse=True)


def release_limit(raw: str | None) -> int:
    """How many releases to build: --releases, else DOCS_RELEASES, else DEFAULT_RELEASES.

    0 means every release.
    """
    source = "--releases"
    if raw is None:
        raw, source = os.environ.get(RELEASES_ENV, "").strip(), RELEASES_ENV
        if not raw:
            return DEFAULT_RELEASES
    if not raw.isascii() or not raw.isdigit() or int(raw) > MAX_RELEASES:
        fail(f"{source} must be a whole number from 0 (every release) to {MAX_RELEASES}: {raw!r}", exit_code=2)
    return int(raw)


def plan_versions(dev_ref: str, default_branch: str, *, releases: int = 0) -> list[Version]:
    dev = Version(
        name=DEV,
        ref=dev_ref,
        commit=git("rev-parse", f"{dev_ref}^{{commit}}"),
        kind="dev",
        source_ref=default_branch,
    )
    return [dev, *release_versions(releases)]


def release_versions(limit: int = 0) -> list[Version]:
    """The published release versions, newest first; only the newest limit when limit > 0."""
    versions: list[Version] = []
    tags = release_tags()
    for index, tag in enumerate(tags):
        if limit and len(versions) == limit:
            LOG.info(
                f"Skipping {len(tags) - index} older release tag(s) from {tag} down: "
                f"the site keeps the newest {limit} (--releases)."
            )
            break
        if release_number(tag) <= LAST_UNPUBLISHED_RELEASE:
            LOG.info(f"Skipping {tag}: it predates the warranty and licence notice.")
            continue
        if not has_docs(f"refs/tags/{tag}"):
            LOG.info(f"Skipping {tag}: it predates the documentation site.")
            continue
        versions.append(
            Version(
                name=tag,
                ref=f"refs/tags/{tag}",
                commit=git("rev-parse", f"refs/tags/{tag}^{{commit}}"),
                kind="release",
                source_ref=tag,
            )
        )
    return versions


def versions_manifest(versions: Sequence[Version]) -> list[dict[str, object]]:
    """The versions.json read by the Material version selector (mike format)."""
    releases = [version for version in versions if version.kind == "release"]
    manifest: list[dict[str, object]] = []
    for version in versions:
        if version.kind == "dev":
            manifest.append({"version": DEV, "title": "dev (unreleased)", "aliases": []})
        elif releases and version is releases[0]:
            manifest.append(
                {"version": version.name, "title": f"{version.name} (latest)", "aliases": [LATEST]}
            )
        else:
            manifest.append({"version": version.name, "title": version.name, "aliases": []})
    return manifest


# --------------------------------------------------------------------------
# Toolchain and Zensical


def ensure_toolchain(requirements: Path) -> Path:
    """Install the hash-locked toolchain once per requirements file content."""
    if not requirements.is_file() or requirements.is_symlink():
        fail(f"documentation requirements are missing or unsafe: {requirements}")
    if shutil.which("uv") is None:
        fail("uv is required; see docs/maintenance-runtime.md")
    # One environment per toolchain and platform; a cache shared between a host
    # and a container must not reuse the other's interpreter.
    platform_tag = f"{sys.platform}-{platform.machine()}-{DOCS_PYTHON}".encode()
    digest = hashlib.sha256(requirements.read_bytes() + platform_tag).hexdigest()[:16]
    venv = CACHE / "venvs" / digest
    python = venv / "bin" / "python"
    marker = venv / ".installed"
    if marker.is_file() and python.is_file():
        return python
    LOG.info(f"Installing the documentation toolchain ({digest}).")
    CACHE.mkdir(mode=0o700, exist_ok=True)
    shutil.rmtree(venv, ignore_errors=True)
    for command in (
        ["uv", "venv", "--quiet", "--python", DOCS_PYTHON, str(venv)],
        [
            "uv", "pip", "install", "--quiet", "--require-hashes",
            "--python", str(python), "--requirement", str(requirements),
        ],
    ):
        if subprocess.run(command, cwd=ROOT, check=False).returncode:
            fail(f"could not install the documentation toolchain from {requirements}")
    marker.write_text(digest + "\n", encoding="utf-8")
    return python


def docs_environment(
    context: Context,
    *,
    version: str,
    kind: str,
    source_ref: str,
    commit: str,
    site_url: str = "",
    latest: str = "",
) -> dict[str, str]:
    env = dict(os.environ)
    env.update(
        {
            "DOCS_VERSION": version,
            "DOCS_VERSION_KIND": kind,
            "DOCS_SOURCE_REF": source_ref,
            "DOCS_GIT_COMMIT": commit,
            "DOCS_EDIT_URI": edit_uri(context, kind, source_ref),
            "DOCS_DEFAULT_BRANCH": context.default_branch,
            "DOCS_BUILD_DATE": datetime.now(timezone.utc).strftime("%Y-%m-%d UTC"),
            "DOCS_LATEST_VERSION": latest,
            "DOCS_SITE_URL": site_url,
        }
    )
    if context.repo_url:
        env["DOCS_REPO_URL"] = context.repo_url
    return env


def edit_uri(context: Context, kind: str, source_ref: str) -> str:
    """Edit on the default branch; a release links to its file at the tag."""
    prefix = "-/" if context.repo_kind == "gitlab" else ""
    if kind == "release":
        return f"{prefix}blob/{source_ref}/"
    return f"{prefix}edit/{context.default_branch}/"


def zensical(python: Path, arguments: Sequence[str], *, config: Path, env: dict[str, str]) -> None:
    command = [str(python.parent / "zensical"), *arguments, "--config-file", str(config)]
    if subprocess.run(command, cwd=config.parent, env=env, check=False).returncode:
        fail(f"zensical {arguments[0]} failed for {config}")


def check_published(site: Path) -> None:
    """Fail when a build published a hidden path, such as the toolchain cache."""
    leaked = sorted(
        path.relative_to(site).as_posix()
        for path in site.rglob("*")
        if any(part.startswith(".") for part in path.relative_to(site).parts)
    )
    if leaked:
        fail(
            "the build published hidden paths; fix exclude_docs in mkdocs.yml: "
            + ", ".join(leaked[:5])
        )


MERMAID_VERSION = "12.3.0"
# jsDelivr serves the files of the npm package unchanged; the digests were
# checked against the registry tarball, whose integrity npm publishes.
MERMAID_URL = f"https://cdn.jsdelivr.net/npm/mermaid@{MERMAID_VERSION}/"
MERMAID_FILES = {
    "dist/mermaid.min.js": ("mermaid.min.js", "336df803d87a38b70a01e736e666c8f7601d2ce42f5e47c8fafe5d721074b9a3"),
    "LICENSE": ("mermaid-LICENSE.txt", "ec9fb67dcb25eccc416ed56e1aab819222c805a2a4bfe4cb19e7556bf2ffde80"),
}
MERMAID_TIMEOUT_SECONDS = 60


def install_mermaid(source: Path) -> None:
    """Put the pinned Mermaid.js into diagrams/assets/ for the site to serve.

    mkdocs.yml loads it before the theme draws the `mermaid` fences, so the
    published site makes no third-party request. The files are downloaded
    once into the user cache and checked against their digests on every use.
    """
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "litellm-stack" / "mermaid" / MERMAID_VERSION
    cache.mkdir(parents=True, exist_ok=True)
    assets = source / "diagrams" / "assets"
    if assets.is_symlink() or (assets.exists() and not assets.is_dir()):
        fail(f"{assets} is not a directory")
    assets.mkdir(parents=True, exist_ok=True)
    for name, (published, digest) in MERMAID_FILES.items():
        cached = cache / published
        if not (cached.is_file() and not cached.is_symlink() and sha256(cached.read_bytes()) == digest):
            try:
                with urllib.request.urlopen(MERMAID_URL + name, timeout=MERMAID_TIMEOUT_SECONDS) as response:
                    body = response.read()
            except OSError as error:
                fail(f"could not download Mermaid {name}: {error}. Offline, copy the pinned files into {cache}.")
            if sha256(body) != digest:
                fail(f"Mermaid {name} does not match its pinned SHA-256 digest; refusing to publish it")
            partial = cached.with_name(cached.name + ".partial")
            partial.write_bytes(body)
            os.replace(partial, cached)
        target = assets / published
        if target.is_symlink():
            fail(f"refusing to replace symbolic link: {target}")
        shutil.copyfile(cached, target)


def render_diagrams(source: Path, *, always: bool = False) -> None:
    """Prepare the tree's diagrams for the site.

    Current trees draw their Mermaid sources on the page and only need the
    pinned Mermaid.js. Releases tagged while the stack rendered animated HTML
    with scripts/render-diagrams.py are still built with that renderer.
    """
    diagrams = source / "diagrams"
    renderer = source / "scripts" / "render-diagrams.py"
    sources = sorted(diagrams.glob("*.mmd")) if diagrams.is_dir() else []
    if not sources:
        return
    if not renderer.is_file():
        install_mermaid(source)
        return
    if not always and all(path.with_suffix(".html").is_file() for path in sources):
        return
    LOG.info(f"Rendering {len(sources)} diagrams in {source}.")
    if subprocess.run([sys.executable, str(renderer)], cwd=source, check=False).returncode:
        fail(f"could not render the diagrams in {source}")


def build_into(python: Path, source: Path, output: Path, env: dict[str, str]) -> None:
    """Build source in strict mode and move its site directory to output."""
    site = source / SITE_DIR
    if site.is_symlink() or (site.exists() and not site.is_dir()):
        fail(f"{site} is not a directory")
    shutil.rmtree(site, ignore_errors=True)
    zensical(python, ["build", "--strict", "--clean"], config=source / "mkdocs.yml", env=env)
    if not (site / "index.html").is_file():
        fail(f"zensical produced no {SITE_DIR}/index.html in {source}")
    check_published(site)
    shutil.rmtree(output, ignore_errors=True)
    shutil.move(str(site), str(output))


def prepare_output(raw: str) -> Path:
    """Create or reuse an output directory this script owns, emptied."""
    output = Path(raw).expanduser()
    output = (output if output.is_absolute() else ROOT / output).resolve()
    if output in (ROOT, Path("/"), Path.home()) or ROOT.is_relative_to(output):
        fail(f"refusing to use {output} as the output directory")
    if output.is_symlink() or (output.exists() and not output.is_dir()):
        fail(f"output path is not a directory: {output}")
    if output.exists() and any(output.iterdir()) and not (output / OUTPUT_MARKER).is_file():
        fail(f"{output} is not empty and was not created by this script; remove it first")
    shutil.rmtree(output, ignore_errors=True)
    output.mkdir(parents=True)
    (output / OUTPUT_MARKER).write_text("Generated by scripts/build-docs.py\n", encoding="utf-8")
    return output


def export_tree(ref: str, destination: Path) -> None:
    """Extract the committed tree of ref with the safe tarfile data filter."""
    if not hasattr(tarfile, "data_filter"):
        fail("Python with the tarfile data filter (3.11.4 or newer) is required")
    with subprocess.Popen(
        ["git", "archive", "--format=tar", ref], cwd=ROOT, stdout=subprocess.PIPE
    ) as archive:
        assert archive.stdout is not None
        with tarfile.open(fileobj=archive.stdout, mode="r|") as tar:
            tar.extractall(destination, filter="data")
    if archive.returncode:
        fail(f"git archive failed for {ref}")


# --------------------------------------------------------------------------
# Staging: reader versions and the Markdown for AI models


def walk_files(tree: Path) -> Iterator[PurePosixPath]:
    """Regular files under tree, outside hidden and never-published directories."""
    for directory, subdirectories, files in os.walk(tree):
        subdirectories[:] = sorted(
            name
            for name in subdirectories
            if not name.startswith(".") and name not in UNPUBLISHED_DIRS
        )
        relative = PurePosixPath(Path(directory).relative_to(tree).as_posix())
        for name in sorted(files):
            if not name.startswith(".") and not Path(directory, name).is_symlink():
                yield relative / name


def is_human_path(path: PurePosixPath) -> bool:
    return path.parts[: len(HUMAN_DIR.parts)] == HUMAN_DIR.parts


def is_staged(path: PurePosixPath) -> bool:
    """The files the site reads, mirroring the re-included rules of exclude_docs.

    An allowlist, so secrets and runtime state next to the documentation (such
    as litellm/provider-secrets/) are never copied into the staging tree.
    """
    parts = path.parts
    if is_human_path(path):
        return False
    if path.suffix == ".md" or path.as_posix() == "mkdocs.yml" or parts[0] == "docs-site":
        return True
    if parts[0] == "diagrams":
        # Sources and the pinned Mermaid.js; HTML left by the former renderer
        # in an older checkout is not published.
        return (len(parts) == 2 and path.suffix == ".mmd") or (
            parts[1:2] == ("assets",) and path.name in {"mermaid.min.js", "mermaid-LICENSE.txt"}
        )
    if path.parent in {VISUAL_GUIDES_DIR, VISUAL_GUIDES_DIR / "assets"}:
        # Standalone pages with their scripts and styles, published unchanged.
        return path.suffix in {".html", ".js", ".css"}
    return parts[0] == "docs" and path.suffix in {".png", ".svg", ".mp4"}


def published_pages(tree: Path) -> list[str]:
    return [
        path.as_posix()
        for path in walk_files(tree)
        if path.suffix == ".md" and not is_human_path(path)
    ]


def human_pages(tree: Path) -> list[str]:
    human = tree / HUMAN_DIR
    if not human.is_dir():
        return []
    return [path.as_posix() for path in walk_files(human) if path.suffix == ".md"]


def needs_reader_version(page: str) -> bool:
    return page in WITH_READER_VERSION


def page_url(page: str) -> str:
    """The directory URL Zensical gives a page: README.md and index.md name their folder."""
    path = PurePosixPath(page).with_suffix("")
    if path.name in {"README", "index"}:
        path = path.parent
    return "" if path == PurePosixPath(".") else f"{path.as_posix()}/"


def llm_copy(page: str) -> str:
    return f"{LLM_DIR}/{page_url(page)}{LLM_FILE}"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def human_stamp(page: str, original: bytes) -> str:
    return f"<!-- human-version-of: {page} sha256: {sha256(original)} -->\n"


def human_state(source: Path, page: str) -> tuple[str, str]:
    """(state, body) of a page's reader version: missing, fresh, or stale."""
    human = source / HUMAN_DIR / page
    if human.is_symlink():
        fail(f"{HUMAN_DIR / page} must be a regular file, not a symlink")
    if not human.is_file():
        return "missing", ""
    text = human.read_text(encoding="utf-8")
    match = HUMAN_STAMP.match(text)
    if match is None or match["page"] != page:
        fail(
            f"{HUMAN_DIR / page} must start with its stamp; run "
            f"scripts/maintenance.py docs human-stamp {page}"
        )
    original = (source / page).read_bytes()
    state = "fresh" if match["digest"] == sha256(original) else "stale"
    return state, text[match.end() :]


def stage_pages(source: Path, tree: Path) -> None:
    """Publish each page's Markdown under llm/ and swap in fresh reader versions.

    source holds the pages and docs-site/human/; tree is the staging tree and
    may be source itself when that is a disposable export. A stale reader
    version is skipped with a warning, so the site never shows text written
    for an older page; the unit tests fail on it in CI.
    """
    if tree.resolve() == ROOT.resolve():
        fail("refusing to stage the documentation inside the repository itself")
    pages = published_pages(source)
    orphans = sorted(set(human_pages(source)) - set(pages))
    if orphans:
        fail(f"reader versions without a page: {', '.join(str(HUMAN_DIR / o) for o in orphans)}")
    for page in pages:
        original = (source / page).read_bytes()
        copy = tree / llm_copy(page)
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(original)
        state, body = human_state(source, page)
        if state == "stale":
            LOG.warning(
                f"WARNING: {HUMAN_DIR / page} was written for an older {page}; the site "
                f"shows {page} instead. Update the reader version, then run "
                f"scripts/maintenance.py docs human-stamp {page}."
            )
        target = tree / page
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body.encode("utf-8") if state == "fresh" else original)
    shutil.rmtree(tree / HUMAN_DIR, ignore_errors=True)


def stage_working_tree(stage: Path) -> None:
    """Copy the published files of the working tree into stage, then stage the pages."""
    for path in walk_files(ROOT):
        if is_staged(path):
            target = stage / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / path, target)
    stage_pages(ROOT, stage)
    apply_branding(stage)


def source_signature() -> tuple[tuple[str, int, int], ...]:
    entries = []
    for path in walk_files(ROOT):
        if is_staged(path) or is_human_path(path):
            stat = (ROOT / path).stat()
            entries.append((path.as_posix(), stat.st_mtime_ns, stat.st_size))
    return tuple(entries)


def keep_staged(stage: Path, stop: threading.Event) -> None:
    """Re-stage after each change, so the preview's live reload still works."""
    signature = source_signature()
    while not stop.wait(SYNC_INTERVAL_SECONDS):
        current = source_signature()
        if current == signature:
            continue
        signature = current
        try:
            stage_working_tree(stage)
        except ScriptError as error:
            LOG.warning(f"WARNING: could not refresh the preview: {error}")


# --------------------------------------------------------------------------
# Branding and colour themes


@dataclass(frozen=True)
class Branding:
    company: str  # empty: the site keeps its own name, logo, and favicon
    theme: str
    assets: Path | None  # resolved assets_dir; None without a company name
    placeholder_assets: bool = False  # assets is the example brand directory, without a theme.css

    @property
    def is_placeholder(self) -> bool:
        """No brand, or only the repository's Foo-Bar example: readers may switch themes."""
        return self.company in ("", PLACEHOLDER_COMPANY) and (self.assets is None or self.placeholder_assets)


def available_themes() -> list[str]:
    """The colour themes in docs-site/assets/stylesheets/themes/ of the working tree."""
    return sorted(
        path.stem
        for path in (ROOT / THEMES_DIR).glob("*.css")
        if path.is_file() and not path.is_symlink() and THEME_NAME.match(path.stem)
    )


def branding_from_values(company: str = "", assets_dir: str = "", theme: str = "", *,
                         root: Path | None = None) -> Branding:
    """Check the branding settings, refusing bad values.

    assets_dir must be a directory inside root, given relative to it, so that
    every build (CI checkouts and the docs image included) finds the same files.
    """
    company = company.strip()
    if company and not BRAND_NAME.match(company):
        fail(
            f"company_name in {BRANDING_FILE} must be 1 to 60 letters, digits, spaces, "
            "and the characters . , & ' ( ) + -"
        )
    theme = theme.strip() or DEFAULT_THEME
    # The default theme is extra.css itself and needs no lookup.
    themes = available_themes()
    if theme != DEFAULT_THEME and theme not in themes:
        fail(f"theme in {BRANDING_FILE} must be one of {', '.join(themes)}, not {theme!r}")
    assets = None
    placeholder_assets = False
    raw = assets_dir.strip()
    base = (ROOT if root is None else root).resolve()
    if company and raw:
        relative = PurePosixPath(raw)
        path = (base / relative).resolve()
        if relative.is_absolute() or not path.is_relative_to(base) or path == base:
            fail(f"assets_dir in {BRANDING_FILE} must be a directory inside the repository, "
                 f"relative to its root, not {raw!r}")
        if not path.is_dir():
            fail(f"assets_dir in {BRANDING_FILE} is not a directory: {raw}")
        assets = path
        # A theme.css of its own makes the example directory a real brand.
        placeholder_assets = path == (base / PLACEHOLDER_ASSETS_DIR).resolve() and not (
            path / BRAND_THEME_CSS
        ).exists()
    return Branding(company=company, theme=theme, assets=assets, placeholder_assets=placeholder_assets)


def branding_from_file(path: Path | None = None, *, root: Path | None = None) -> Branding:
    """Read the site's branding from docs-site/branding.toml; no file means no branding."""
    root = ROOT if root is None else root
    path = root / BRANDING_FILE if path is None else path
    if not path.exists():
        return branding_from_values(root=root)
    if path.is_symlink() or not path.is_file():
        fail(f"{path} must be a regular file")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        fail(f"{path} is not valid TOML: {error}")
    unknown = sorted(set(data) - set(BRANDING_KEYS))
    if unknown:
        fail(f"{path} has unknown settings: {', '.join(unknown)}")
    values = {key: data.get(key, "") for key in BRANDING_KEYS}
    for key, value in values.items():
        if not isinstance(value, str):
            fail(f"{key} in {path} must be a string")
    return branding_from_values(values["company_name"], values["assets_dir"], values["theme"], root=root)


def gateway_branding_drift(company: str, assets_dir: str, branding: Branding | None = None) -> list[str]:
    """How the gateways' BRAND_COMPANY_NAME and BRAND_ASSETS_DIR (.env) differ from the site's branding."""
    branding = branding_from_file() if branding is None else branding
    drift = []
    company = company.strip()
    if company and company != branding.company:
        drift.append(f"BRAND_COMPANY_NAME is {company!r} in .env but company_name is "
                     f"{branding.company!r} in {BRANDING_FILE}")
    raw = assets_dir.strip()
    if raw and branding.assets is not None:
        path = Path(raw).expanduser()
        if (path if path.is_absolute() else ROOT / path).resolve() != branding.assets:
            drift.append(f"BRAND_ASSETS_DIR is {raw!r} in .env but assets_dir in {BRANDING_FILE} names "
                         f"{branding.assets.relative_to(ROOT.resolve()).as_posix()}")
    return drift


def brand_file(assets: Path, name: str) -> Path | None:
    """A regular file directly in assets, at most BRAND_FILE_MAX_BYTES; None when absent."""
    path = assets / name
    if not path.exists() and not path.is_symlink():
        return None
    # No links: the build copies only files that are really in the directory.
    if path.is_symlink() or not path.is_file():
        fail(f"{path} must be a regular file, not a link or a directory")
    if path.stat().st_size > BRAND_FILE_MAX_BYTES:
        fail(f"{path} is larger than {BRAND_FILE_MAX_BYTES // 1024} KiB")
    return path


def replace_line(text: str, pattern: str, replacement: str, *, what: str, config: Path) -> str:
    """Replace the one match of pattern; warn and keep the text when there is not one."""
    updated, count = re.subn(pattern, lambda _match: replacement, text, flags=re.MULTILINE)
    if count != 1:
        LOG.warning(f"WARNING: {config} has {count} {what} entries instead of 1; left it unchanged.")
        return text
    return updated


def rename_in_pages(tree: Path, site_name: str) -> None:
    """Replace the default site name with site_name in the staged pages and their llm/ copies."""
    kept = {*KEEP_DEFAULT_NAME, *(llm_copy(page) for page in KEEP_DEFAULT_NAME)}
    pages = [*tree.rglob("*.md"), *(tree / LLM_DIR).rglob(f"*{LLM_FILE}")]
    for path in pages:
        if path.relative_to(tree).as_posix() in kept or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        if DEFAULT_SITE_NAME in text:
            path.write_text(text.replace(DEFAULT_SITE_NAME, site_name), encoding="utf-8")


def scope_theme(css: str, theme: str) -> str:
    """Rewrite a preset so it applies only while <html data-docs-theme="theme"> is set.

    :root becomes html[data-docs-theme="theme"]; every other selector is
    nested under the attribute, which also outranks extra.css. Presets are
    flat lists of rules; anything else (at-rules, nesting) is refused.
    """
    scope = f'[{THEME_ATTRIBUTE}="{theme}"]'
    text = CSS_COMMENT.sub("", css)
    rules, position = [], 0
    for match in CSS_RULE.finditer(text):
        if text[position : match.start()].strip():
            break
        selectors = []
        for selector in match.group(1).split(","):
            selector = " ".join(selector.split())
            selectors.append(f"html{scope}" if selector == ":root" else f"{scope} {selector}")
        rules.append(",\n".join(selectors) + " {" + match.group(2).rstrip() + "\n}\n")
        position = match.end()
    if text[position:].strip() or "@" in text:
        fail(f"theme {theme!r} in {THEMES_DIR} must be a flat list of CSS rules to be switchable")
    return "".join(rules)


def theme_switcher_css() -> str:
    """Every preset, each scoped to its data-docs-theme value, for the header's theme menu."""
    parts = []
    for theme in available_themes():
        css = scope_theme((ROOT / THEMES_DIR / f"{theme}.css").read_text(encoding="utf-8"), theme)
        if css:
            parts.append(f"/* Theme {theme!r}, while the reader has chosen it. */\n{css}")
    return "\n".join(parts)


def enable_theme_switcher(tree: Path, text: str, default: str) -> str:
    """Copy the header's theme menu into tree and list the themes in mkdocs.yml's extra."""
    partial = tree / THEME_SWITCHER_PARTIAL
    partial.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / THEME_SWITCHER_PARTIAL, partial)
    themes = [DEFAULT_THEME, *(theme for theme in available_themes() if theme != DEFAULT_THEME)]
    # JSON is valid YAML: a double-quoted scalar and a flow sequence.
    entries = f"  docs_theme: {json.dumps(default)}\n  docs_themes: {json.dumps(themes)}\n"
    updated, count = re.subn(r"^extra:\n", lambda match: match.group(0) + entries, text, count=1, flags=re.MULTILINE)
    return updated if count else text.rstrip("\n") + "\n\nextra:\n" + entries


def theme_variables(css: str) -> tuple[dict[str, str], dict[str, str]]:
    """The custom properties a stylesheet sets for light mode and for dark mode."""
    light: dict[str, str] = {}
    dark: dict[str, str] = {}
    for match in CSS_RULE.finditer(CSS_COMMENT.sub("", css)):
        selectors = {" ".join(s.split()).replace("'", '"') for s in match.group(1).split(",")}
        values = dict(CSS_VARIABLE.findall(match.group(2)))
        if selectors & LIGHT_SELECTORS:
            light.update(values)
        if selectors & DARK_SELECTORS:
            dark.update(values)
    return light, dark


def theme_colours(*layers: str) -> dict[str, dict[str, str]]:
    """The colour variables a reader sees with extra.css and then each layer loaded.

    Light mode: extra.css, then each layer's light rules. Dark mode inherits
    the light values set on :root, but the dark rules on <body> win over them:
    extra.css's dark rules, then each layer's.
    """
    base_light, base_dark = theme_variables(
        (ROOT / "docs-site" / "assets" / "stylesheets" / "extra.css").read_text(encoding="utf-8")
    )
    parsed = [theme_variables(css) for css in layers]
    light = {"--md-default-bg-color": MATERIAL_LIGHT_BACKGROUND, **base_light}
    for layer_light, _ in parsed:
        light.update(layer_light)
    dark = {**light, **base_dark}
    for _, layer_dark in parsed:
        dark.update(layer_dark)
    return {"light": light, "dark": dark}


def resolve_colour(value: str | None, variables: dict[str, str]) -> tuple[float, float, float, float] | None:
    """A #hex value, following var(--name) references, as RGBA in 0..1; None when it is anything else."""
    for _ in range(8):
        if value is None:
            return None
        reference = re.fullmatch(r"var\(\s*(--[\w-]+)\s*\)", value.strip())
        if not reference:
            break
        value = variables.get(reference.group(1))
    match = HEX_COLOUR.match((value or "").strip())
    if not match:
        return None
    digits = match.group(1)
    if len(digits) in (3, 4):
        digits = "".join(c * 2 for c in digits)
    channels = [int(digits[i : i + 2], 16) / 255 for i in range(0, len(digits), 2)]
    return (*channels[:3], channels[3] if len(channels) == 4 else 1.0)


def contrast_ratio(foreground: tuple[float, ...], background: tuple[float, ...]) -> float:
    """WCAG 2 contrast ratio, with a translucent foreground laid over the background."""
    alpha = foreground[3]
    mixed = [alpha * f + (1 - alpha) * b for f, b in zip(foreground[:3], background[:3])]

    def luminance(rgb: list[float] | tuple[float, ...]) -> float:
        linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    high, low = sorted((luminance(mixed), luminance(background[:3])), reverse=True)
    return (high + 0.05) / (low + 0.05)


def theme_contrast(*layers: str) -> list[tuple[str, str, str, str, float | None, float]]:
    """(mode, check, foreground, background, ratio, minimum) for every THEME_CONTRAST_CHECKS pair.

    ratio is None when a colour is unset or not a #hex value, which the check
    cannot judge; Material then supplies a default that meets the minimum.
    """
    results = []
    for mode, variables in theme_colours(*layers).items():
        for label, foreground_name, background_name, minimum in THEME_CONTRAST_CHECKS:
            foreground = resolve_colour(variables.get(foreground_name), variables)
            background = resolve_colour(variables.get(background_name), variables)
            ratio = contrast_ratio(foreground, background) if foreground and background else None
            results.append((
                mode, label, variables.get(foreground_name, "unset"), variables.get(background_name, "unset"),
                ratio, minimum,
            ))
    return results


def theme_check_targets(paths: list[str]) -> list[tuple[str, list[str]]]:
    """What theme-check judges: the given stylesheets, else every preset and the configured brand."""
    if paths:
        targets = []
        for raw in paths:
            path = Path(raw)
            if path.is_symlink() or not path.is_file():
                fail(f"{raw} must be a regular CSS file")
            targets.append((raw, [path.read_text(encoding="utf-8")]))
        return targets
    targets = [
        (f"preset {theme}", [(ROOT / THEMES_DIR / f"{theme}.css").read_text(encoding="utf-8")])
        for theme in available_themes()
    ]
    branding = branding_from_file()
    theme_css = brand_file(branding.assets, BRAND_THEME_CSS) if branding.assets is not None else None
    if theme_css is not None:
        layers = [(ROOT / THEMES_DIR / f"{branding.theme}.css").read_text(encoding="utf-8")]
        layers.append(theme_css.read_text(encoding="utf-8"))
        name = theme_css.relative_to(ROOT.resolve()).as_posix() if theme_css.is_relative_to(ROOT.resolve()) else str(theme_css)
        targets.append((f"brand {name} on preset {branding.theme}", layers))
    return targets


def theme_check(args: argparse.Namespace) -> None:
    failures = 0
    for name, layers in theme_check_targets(args.css):
        LOG.info(name)
        for mode, label, foreground, background, ratio, minimum in theme_contrast(*layers):
            if ratio is None:
                if "unset" in (foreground, background):
                    continue  # Material's own default, which meets the minimum
                LOG.info(f"  SKIP {mode:5} {label}: {foreground} on {background} is not a #hex pair")
                continue
            verdict = "PASS" if ratio >= minimum else "FAIL"
            failures += verdict == "FAIL"
            LOG.info(f"  {verdict} {mode:5} {label}: {foreground} on {background} is {ratio:.1f}:1 (needs {minimum}:1)")
    if failures:
        fail(f"{failures} colour pair(s) are below the WCAG contrast minimum")
    LOG.info("PASS: every checked colour pair meets its WCAG contrast minimum")


def apply_branding(tree: Path, branding: Branding | None = None) -> None:
    """Put the company name, logo, favicon, and colour theme into a staged tree.

    Edits only the staged copy: site_name, theme.logo, and theme.favicon in
    mkdocs.yml, the home page banner's name in older releases, the default
    name in the pages (except KEEP_DEFAULT_NAME), and one more
    extra_css entry, docs-site/assets/brand/brand.css. With a real brand it
    holds the theme preset followed by the company's own theme.css, so the
    company has the last word on every colour, font, and spacing. With no
    brand or only the Foo-Bar placeholder it holds every preset, scoped, and
    the header gets a theme menu that starts on the configured theme.
    """
    branding = branding_from_file() if branding is None else branding
    config = tree / "mkdocs.yml"
    text = config.read_text(encoding="utf-8")
    output = tree / BRAND_OUTPUT_DIR
    output.mkdir(parents=True, exist_ok=True)
    stylesheet = []
    if branding.is_placeholder:
        stylesheet.append(theme_switcher_css())
        text = enable_theme_switcher(tree, text, branding.theme)
    elif branding.theme != DEFAULT_THEME:
        stylesheet.append((ROOT / THEMES_DIR / f"{branding.theme}.css").read_text(encoding="utf-8"))
    if branding.company:
        site_name = branding.company + SITE_NAME_SUFFIX
        # JSON is a valid YAML double-quoted scalar.
        text = replace_line(
            text, r"^site_name: .*$", f"site_name: {json.dumps(site_name)}", what="site_name", config=config
        )
        main = tree / "docs-site" / "overrides" / "main.html"
        if main.is_file():
            banner = main.read_text(encoding="utf-8")
            eyebrow = f'<span class="docs-hero__eyebrow">{html.escape(site_name)}</span>'
            main.write_text(banner.replace(HERO_EYEBROW, eyebrow), encoding="utf-8")
        rename_in_pages(tree, site_name)
    copied: dict[str, str] = {}
    if branding.assets is not None:
        for stem, suffixes in BRAND_FILES.items():
            for suffix in suffixes:
                source = brand_file(branding.assets, stem + suffix)
                if source is not None:
                    shutil.copyfile(source, output / source.name)
                    copied[stem] = source.name
                    break
        theme_css = brand_file(branding.assets, BRAND_THEME_CSS)
        if theme_css is not None:
            try:
                stylesheet.append(theme_css.read_text(encoding="utf-8"))
            except UnicodeDecodeError:
                fail(f"{theme_css} is not UTF-8 text")
    for stem in ("logo", "favicon"):
        if stem in copied:
            path = (BRAND_OUTPUT_DIR / copied[stem]).as_posix()
            text = replace_line(text, rf"^  {stem}: .*$", f"  {stem}: {path}", what=f"theme.{stem}", config=config)
    if "logo-dark" in copied:
        stylesheet.append(
            "/* The dark logo, in the header and the navigation drawer. */\n"
            f'[data-md-color-scheme="slate"] .md-logo img {{ content: url("{copied["logo-dark"]}"); }}\n'
        )
    (output / BRAND_STYLESHEET).write_text("\n".join(stylesheet), encoding="utf-8")
    entry = f"  - {(BRAND_OUTPUT_DIR / BRAND_STYLESHEET).as_posix()}\n"
    updated, count = re.subn(
        r"^extra_css:\n(?:  - .*\n)*", lambda match: match.group(0) + entry, text, flags=re.MULTILINE
    )
    if count != 1:
        fail(f"{config} has no single extra_css list for the theme")
    config.write_text(updated, encoding="utf-8")


# --------------------------------------------------------------------------
# Site assembly


def redirect_page(target: str) -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="robots" content="noindex, nofollow">
<meta http-equiv="refresh" content="0; url={target}">
<link rel="canonical" href="{target}">
<title>LiteLLM stack documentation</title>
</head>
<body>
<p><a href="{target}">Continue to the LiteLLM stack documentation</a>.</p>
</body>
</html>
"""


def not_found_page(home: str) -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="robots" content="noindex, nofollow">
<title>Page not found · LiteLLM stack documentation</title>
<style>body{{font-family:system-ui,sans-serif;max-width:36rem;margin:4rem auto;padding:0 1rem;color:#0f172a}}a{{color:#0e7490}}</style>
</head>
<body>
<h1>Page not found</h1>
<p>This page does not exist in this version of the documentation. It may have
moved or been added in a different version.</p>
<p><a href="{home}">Go to the documentation home</a>.</p>
</body>
</html>
"""


def write_root_files(output: Path, versions: Sequence[Version], site_url: str) -> None:
    releases = [version for version in versions if version.kind == "release"]
    default = f"{LATEST}/" if releases else f"{DEV}/"
    (output / "versions.json").write_text(
        json.dumps(versions_manifest(versions), indent=2) + "\n", encoding="utf-8"
    )
    (output / "index.html").write_text(redirect_page(default), encoding="utf-8")
    home = f"{site_url.rstrip('/')}/" if site_url else "/"
    (output / "404.html").write_text(not_found_page(home), encoding="utf-8")
    (output / "robots.txt").write_text("User-agent: *\nDisallow: /\n", encoding="utf-8")
    (output / ".nojekyll").write_text("", encoding="utf-8")


def build_version(
    context: Context, version: Version, output: Path, *, latest: str, site_url: str = ""
) -> None:
    """Build one committed version into output/<version name>."""
    LOG.info(f"Building {version.name} from {version.ref} ({version.commit[:12]}).")
    CACHE.mkdir(mode=0o700, exist_ok=True)
    # Not under .docs-cache: Zensical matches exclude_docs against the
    # full path, so a hidden parent directory would exclude every page.
    with tempfile.TemporaryDirectory(prefix="litellm-docs-") as work:
        source = Path(work) / "src"
        source.mkdir()
        export_tree(version.commit, source)
        render_diagrams(source)
        stage_pages(source, source)
        apply_branding(source)
        python = ensure_toolchain(source / REQUIREMENTS)
        env = docs_environment(
            context,
            version=version.name,
            kind=version.kind,
            source_ref=version.source_ref,
            commit=version.commit,
            site_url=f"{site_url.rstrip('/')}/{version.name}/" if site_url else "",
            latest=latest,
        )
        build_into(python, source, output / version.name, env)


def working_tree_commit(requested: str | None) -> str:
    """The commit named on dev pages: --dev-commit if given, else HEAD if any."""
    if requested is not None:
        if requested and not COMMIT_SHA.match(requested):
            fail(f"--dev-commit must be a Git commit SHA: {requested}", exit_code=2)
        return requested
    return git("rev-parse", "HEAD") if git_ok("rev-parse", "--verify", "--quiet", "HEAD") else ""


def build_working_tree_dev(
    context: Context, output: Path, work: Path, *, commit: str, latest: str, site_url: str = ""
) -> tuple[Path, Path, dict[str, str]]:
    """Build the working tree as dev into output/dev; return what a rebuild needs."""
    LOG.info(f"Building {DEV} from the working tree.")
    python = ensure_toolchain(ROOT / REQUIREMENTS)
    env = docs_environment(
        context,
        version=DEV,
        kind="dev",
        source_ref=context.default_branch,
        commit=commit,
        site_url=f"{site_url.rstrip('/')}/{DEV}/" if site_url else "",
        latest=latest,
    )
    render_diagrams(ROOT, always=True)
    stage = work / "src"
    stage_working_tree(stage)
    build_into(python, stage, output / DEV, env)
    return python, stage, env


def assemble_site(
    context: Context,
    output: Path,
    work: Path,
    *,
    dev_ref: str | None,
    dev_commit: str | None,
    site_url: str = "",
    releases: int = 0,
) -> tuple[list[Version], tuple[Path, Path, dict[str, str]] | None]:
    """Build every version into output; dev from dev_ref, or the working tree when None.

    Returns the versions and, for a working-tree dev, what rebuilding it needs.
    releases > 0 builds only that many of the newest releases.
    """
    if dev_ref is None:
        commit = working_tree_commit(dev_commit)
        dev = Version(name=DEV, ref="the working tree", commit=commit, kind="dev", source_ref=context.default_branch)
        versions = [dev, *release_versions(releases)]
    else:
        versions = plan_versions(dev_ref, context.default_branch, releases=releases)
    releases = [version for version in versions if version.kind == "release"]
    latest = releases[0].name if releases else ""
    for version in releases:
        build_version(context, version, output, latest=latest, site_url=site_url)
    rebuild = None
    if dev_ref is None:
        rebuild = build_working_tree_dev(
            context, output, work, commit=versions[0].commit, latest=latest, site_url=site_url
        )
    else:
        build_version(context, versions[0], output, latest=latest, site_url=site_url)
    if latest:
        shutil.copytree(output / latest, output / LATEST)
    write_root_files(output, versions, site_url)
    return versions, rebuild


def build_site(args: argparse.Namespace) -> None:
    context = detect_context(args)
    if args.site_url and not args.site_url.startswith("https://"):
        fail(f"--site-url must use https://: {args.site_url}")
    if args.working_tree and args.dev_ref:
        fail("--working-tree and --dev-ref are mutually exclusive", exit_code=2)
    if args.dev_commit is not None and not args.working_tree:
        fail("--dev-commit needs --working-tree", exit_code=2)
    releases = release_limit(args.releases)
    dev_ref = None if args.working_tree else resolve_dev_ref(args.dev_ref, context.default_branch)
    output = prepare_output(args.output or "public")
    with tempfile.TemporaryDirectory(prefix="litellm-docs-") as work:
        versions, _ = assemble_site(
            context, output, Path(work), dev_ref=dev_ref, dev_commit=args.dev_commit, site_url=args.site_url,
            releases=releases,
        )
    latest = next((version.name for version in versions if version.kind == "release"), "")
    LOG.info(
        f"PASS: built {', '.join(v.name for v in versions)}"
        f"{f' ({LATEST} = {latest})' if latest else ''} into {output}"
    )


def build_working_tree(args: argparse.Namespace) -> None:
    context = detect_context(args)
    python = ensure_toolchain(ROOT / REQUIREMENTS)
    commit = git("rev-parse", "HEAD") if git_ok("rev-parse", "--verify", "--quiet", "HEAD") else ""
    env = docs_environment(
        context,
        version="local",
        kind="local",
        source_ref=context.default_branch,
        commit=commit,
    )
    render_diagrams(ROOT, always=True)
    with tempfile.TemporaryDirectory(prefix="litellm-docs-") as work:
        stage = Path(work) / "src"
        stage_working_tree(stage)
        build_into(python, stage, ROOT / SITE_DIR, env)
    LOG.info(f"PASS: built the working tree into {ROOT / SITE_DIR}")


def parse_dev_addr(raw: str) -> tuple[str, int]:
    """Split HOST:PORT; an IPv6 host is written in brackets, as [::1]:8000."""
    host, separator, port = raw.rpartition(":")
    host = host[1:-1] if host.startswith("[") and host.endswith("]") else host
    if not separator or not host or not port.isdigit() or not 0 < int(port) < 65536:
        fail(f"--dev-addr must be HOST:PORT, for example 127.0.0.1:8000: {raw}", exit_code=2)
    return host, int(port)


class PreviewHandler(http.server.SimpleHTTPRequestHandler):
    """Serve the built files only: no directory listings, the site's own 404 page."""

    server_version = "litellm-stack-docs"
    sys_version = ""

    def send_head(self):  # type: ignore[no-untyped-def]
        # Hidden files, such as the output marker, are never part of the site.
        path = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
        if any(part.startswith(".") for part in path.split("/") if part):
            self.send_error(404)
            return None
        return super().send_head()

    def list_directory(self, path: str | os.PathLike[str]) -> None:  # type: ignore[override]
        self.send_error(404)
        return None

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        page = Path(self.directory) / "404.html"
        if code != 404 or not page.is_file():
            super().send_error(code, message, explain)
            return
        body = page.read_bytes()
        self.send_response(404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)


class PreviewServer(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, host: str, port: int, directory: Path) -> None:
        self.address_family = socket.AF_INET6 if ":" in host else socket.AF_INET
        handler = functools.partial(PreviewHandler, directory=str(directory))
        super().__init__((host, port), handler)


def rebuild_dev_on_change(
    python: Path, stage: Path, output: Path, env: dict[str, str], stop: threading.Event
) -> None:
    """Rebuild dev after each change; a failed build keeps the previous one."""
    signature = source_signature()
    while not stop.wait(SYNC_INTERVAL_SECONDS):
        current = source_signature()
        if current == signature:
            continue
        signature = current
        try:
            stage_working_tree(stage)
            build_into(python, stage, output / DEV, env)
        except ScriptError as error:
            LOG.warning(f"WARNING: kept the previous dev build: {error}")
            continue
        LOG.info("Rebuilt dev; reload the page to see the change.")


def serve_directory(
    directory: Path, dev_addr: str, *, watch: tuple[Path, Path, dict[str, str]] | None = None
) -> None:
    """Serve a built versioned site; with watch, rebuild dev after each change."""
    host, port = parse_dev_addr(dev_addr)
    try:
        server = PreviewServer(host, port, directory)
    except OSError as error:
        fail(f"cannot serve on {dev_addr}: {error}")
        raise AssertionError("unreachable") from error
    stop = threading.Event()
    if watch is not None:
        python, stage, env = watch
        threading.Thread(
            target=rebuild_dev_on_change, args=(python, stage, directory, env, stop), daemon=True
        ).start()
    versions = json.loads((directory / "versions.json").read_text(encoding="utf-8"))
    names = ", ".join(str(entry.get("version")) for entry in versions if isinstance(entry, dict))
    LOG.info(
        f"Serving {names} on http://{dev_addr}/ (Ctrl+C to stop)."
        + (f" Edits rebuild {DEV}; reload the page to see them." if watch else "")
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()


def serve_all_versions(args: argparse.Namespace) -> None:
    """Build every release plus the working tree as dev, and serve them together."""
    context = detect_context(args)
    parse_dev_addr(args.dev_addr)  # fail before the long build, not after it
    releases = release_limit(args.releases)
    with tempfile.TemporaryDirectory(prefix="litellm-docs-") as work:
        output = Path(work) / "public"
        output.mkdir()
        _, rebuild = assemble_site(
            context, output, Path(work), dev_ref=None, dev_commit=None, releases=releases
        )
        serve_directory(output, args.dev_addr, watch=rebuild)


def serve_built_site(args: argparse.Namespace) -> None:
    """Serve a site that `site` already built, as the docs profile's container does."""
    directory = Path(args.site).expanduser().resolve()
    if not (directory / "index.html").is_file() or not (directory / "versions.json").is_file():
        fail(f"{directory} is not a site built by `docs site`: no index.html and versions.json")
    serve_directory(directory, args.dev_addr)


def serve(args: argparse.Namespace) -> None:
    if args.site and args.all_versions:
        fail("--site and --all-versions are mutually exclusive", exit_code=2)
    if args.releases is not None and not args.all_versions:
        fail("--releases needs --all-versions", exit_code=2)
    if args.site:
        serve_built_site(args)
        return
    if args.all_versions:
        serve_all_versions(args)
        return
    context = detect_context(args)
    python = ensure_toolchain(ROOT / REQUIREMENTS)
    env = docs_environment(
        context,
        version="local",
        kind="local",
        source_ref=context.default_branch,
        commit="",
    )
    render_diagrams(ROOT, always=True)
    # Zensical serves a staged copy, which a watcher refreshes on every change.
    with tempfile.TemporaryDirectory(prefix="litellm-docs-") as work:
        stage = Path(work) / "src"
        stage_working_tree(stage)
        stop = threading.Event()
        watcher = threading.Thread(target=keep_staged, args=(stage, stop), daemon=True)
        watcher.start()
        try:
            zensical(
                python, ["serve", "--dev-addr", args.dev_addr], config=stage / "mkdocs.yml", env=env
            )
        finally:
            stop.set()


def stage_command(args: argparse.Namespace) -> None:
    output = Path(args.output).expanduser()
    output = (output if output.is_absolute() else ROOT / output).resolve()
    if output == ROOT or output.is_relative_to(ROOT) or ROOT.is_relative_to(output):
        fail(f"refusing to stage into {output}; use a directory outside the repository")
    if output.is_symlink() or (output.exists() and (not output.is_dir() or any(output.iterdir()))):
        fail(f"{output} must be an absent or empty directory")
    output.mkdir(parents=True, exist_ok=True)
    render_diagrams(ROOT, always=True)
    stage_working_tree(output)
    LOG.info(f"PASS: staged the documentation into {output}")


def human_status(args: argparse.Namespace) -> None:
    human = set(human_pages(ROOT))
    for page in published_pages(ROOT):
        if page in human:
            print(f"{human_state(ROOT, page)[0]:8} {page}")
        elif needs_reader_version(page):
            print(f"{'missing':8} {page}")
        else:
            print(f"{'as-is':8} {page}")


def human_stamp_command(args: argparse.Namespace) -> None:
    pages = set(published_pages(ROOT))
    for page in args.pages:
        # Only published pages, so a path cannot leave the repository.
        page = PurePosixPath(page).as_posix()
        if page not in pages:
            fail(f"{page} is not a published Markdown page of this repository")
        human = ROOT / HUMAN_DIR / page
        if human.is_symlink() or not human.is_file():
            fail(f"{HUMAN_DIR / page} must exist as a regular file")
        text = human.read_text(encoding="utf-8")
        match = HUMAN_STAMP.match(text)
        body = text[match.end() :] if match else text.lstrip("\n")
        human.write_text(human_stamp(page, (ROOT / page).read_bytes()) + "\n" + body, encoding="utf-8")
        LOG.info(f"PASS: {HUMAN_DIR / page} is stamped for the current {page}")


def print_versions(args: argparse.Namespace) -> None:
    context = detect_context(args)
    versions = plan_versions(
        resolve_dev_ref(args.dev_ref, context.default_branch),
        context.default_branch,
        releases=release_limit(args.releases),
    )
    print(json.dumps(versions_manifest(versions), indent=2))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None


def anonymous_status(url: str) -> int:
    opener = urllib.request.build_opener(_NoRedirect())
    request = urllib.request.Request(
        url, method="GET", headers={"User-Agent": "litellm-stack-docs-visibility-check"}
    )
    try:
        with opener.open(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
            return int(response.status)
    except urllib.error.HTTPError as error:
        return int(error.code)
    except (urllib.error.URLError, OSError) as error:
        fail(f"cannot reach {url} to check its visibility: {error}")
    raise AssertionError("unreachable")


def verify_private(args: argparse.Namespace) -> None:
    url = args.url
    if not url:
        fail("no Pages URL to check; enable Pages for the project first")
    if not url.startswith("https://"):
        fail(f"the Pages URL must use https://: {url}")
    allow_public = os.environ.get("DOCS_ALLOW_PUBLIC_PAGES", "").strip().lower() == "true"
    status = anonymous_status(url)
    if 200 <= status < 300:
        if allow_public:
            LOG.warning(f"WARNING: {url} is public; DOCS_ALLOW_PUBLIC_PAGES=true accepts that.")
            return
        fail(
            f"{url} serves content to anonymous visitors (HTTP {status}). Restrict Pages "
            "access to project members (see docs/documentation-site.md) or set "
            "DOCS_ALLOW_PUBLIC_PAGES=true to publish publicly on purpose."
        )
    if status == 404:
        LOG.warning(
            f"WARNING: {url} returned 404, so its visibility cannot be checked before the "
            "first deployment. Confirm the Pages access setting after it is published."
        )
        return
    if 300 <= status < 400 or status in (401, 403):
        LOG.info(f"PASS: {url} requires authentication (HTTP {status}).")
        return
    fail(f"unexpected HTTP {status} from {url}; cannot confirm that it is private")


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="scripts/maintenance.py docs", add_help=False)
    commands = root.add_subparsers(dest="command")

    def with_context(command: argparse.ArgumentParser) -> argparse.ArgumentParser:
        command.add_argument("--repo-url")
        command.add_argument("--repo-kind", choices=REPO_KINDS)
        command.add_argument("--default-branch")
        return command

    serve_parser = with_context(commands.add_parser("serve", add_help=False))
    serve_parser.add_argument("--dev-addr", default="127.0.0.1:8000")
    serve_parser.add_argument("--all-versions", action="store_true")
    serve_parser.add_argument("--site")
    serve_parser.add_argument("--releases")
    with_context(commands.add_parser("build", add_help=False))
    site = with_context(commands.add_parser("site", add_help=False))
    site.add_argument("--output")
    site.add_argument("--dev-ref")
    site.add_argument("--site-url", default="")
    site.add_argument("--working-tree", action="store_true")
    site.add_argument("--dev-commit")
    site.add_argument("--releases")
    versions_parser = with_context(commands.add_parser("versions", add_help=False))
    versions_parser.add_argument("--dev-ref")
    versions_parser.add_argument("--releases")
    commands.add_parser("verify-private", add_help=False).add_argument("url")
    commands.add_parser("stage", add_help=False).add_argument("--output", required=True)
    commands.add_parser("human-status", add_help=False)
    commands.add_parser("human-stamp", add_help=False).add_argument("pages", nargs="+")
    commands.add_parser("theme-check", add_help=False).add_argument("css", nargs="*")
    return root


def main() -> None:
    argv = sys.argv[1:]
    if not argv or argv[0] in {"-h", "--help", "help"}:
        print(USAGE, end="")
        return
    try:
        args = parser().parse_args(argv)
    except SystemExit:
        fail("invalid arguments; run scripts/maintenance.py docs --help", exit_code=2)
    if args.command is None:
        fail("missing command; run scripts/maintenance.py docs --help", exit_code=2)
    handlers = {
        "serve": serve,
        "build": build_working_tree,
        "site": build_site,
        "versions": print_versions,
        "verify-private": verify_private,
        "stage": stage_command,
        "human-status": human_status,
        "human-stamp": human_stamp_command,
        "theme-check": theme_check,
    }
    handlers[args.command](args)


if __name__ == "__main__":
    run_main(main)
