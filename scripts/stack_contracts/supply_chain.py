"""Image pinning, provenance labels, licence register, and runtime lifecycle contracts."""

from __future__ import annotations

import re
import tomllib
from datetime import date
from pathlib import Path
from typing import Any, Mapping

from maintenance_common import (
    ROOT,
)
import stack_yaml


LICENCE_REGISTER = Path("docs") / "third-party-licences.md"


LICENCE_REGISTER_IMAGE_SECTIONS = ("## Runtime images", "## Build and auxiliary images")


RUNTIME_LIFECYCLE_POLICY = Path("security") / "runtime-lifecycle.toml"


LOCAL_BUILD_DOCKERFILES = (
    Path("pgvector") / "Dockerfile",
    Path("browser") / "Dockerfile",
    Path("security") / "image-monitor.Dockerfile",
    Path("presidio") / "Dockerfile",
    Path("docs-site") / "Dockerfile",
    Path("gpu-host") / "decider" / "Dockerfile",
)


# A build context fetched from a Git repository must pin a full commit, so the
# image is reproducible and its revision label names the exact source.
REMOTE_BUILD_CONTEXT_RE = re.compile(r"^(?:https://|git@)\S+?\.git#([0-9a-f]{40})$")


DOCKERFILE_FROM_RE = re.compile(r"^FROM\s+(?:--platform=\S+\s+)?(\S+)", re.MULTILINE | re.IGNORECASE)


# The remote GPU host stack pins its images in gpu-host/compose.yml and its
# model revisions there and in gpu-host/deploy.py; the licence register must
# cover them like the main stack's images.
GPU_HOST_COMPOSE = Path("gpu-host") / "compose.yml"


GPU_HOST_REVISION_SOURCES = (GPU_HOST_COMPOSE, Path("gpu-host") / "deploy.py")


GPU_HOST_REVISION_RE = re.compile(r"revision\W+([0-9a-f]{40})\b", re.IGNORECASE)


TRIVY_IMAGE_RE = re.compile(r'^\s*"(aquasec/trivy:[^"@]+)"', re.MULTILINE)


OWN_IMAGE_REQUIRED_LABELS = (
    "vendor",
    "title",
    "description",
    "version",
    "revision",
    "licenses",
    "base.name",
)


# Base images such as uv set these; own images must override them explicitly.
OWN_IMAGE_OVERRIDDEN_LABELS = ("created", "source", "url")


# Rows read "| `image` | ...", optionally after profile badges such as
# <span class="profile profile-dev">dev</span> (docs/documentation-site.md#profile-badges).
REGISTER_ROW_RE = re.compile(
    r'^\|\s*(?:<span class="profile[^"]*">[^<]*</span>\s*)*`([^`]+)`\s*\|', re.MULTILINE
)


VERSION_TABLE = Path("docs") / "component-versions.md"


# Rows read "| Component | `tag` | `repository` | Used by |"; the contract joins
# repository and tag back into the image reference the stack pins.
VERSION_ROW_RE = re.compile(r"^\|[^|`]+\|\s*`([^`]+)`\s*\|\s*`([^`]+)`\s*\|", re.MULTILINE)


def remote_build_revision(build: Mapping[str, Any]) -> str | None:
    """Return the pinned commit of a Git build context, or None for local builds."""
    context = str(build.get("context") or "")
    if not context.startswith(("https://", "git@")):
        return None
    match = REMOTE_BUILD_CONTEXT_RE.fullmatch(context)
    return match.group(1) if match else ""


def image_without_digest(reference: str) -> str:
    return reference.partition("@")[0]


def register_image_rows(source: str) -> set[str]:
    """Return image references from the register's image tables."""
    images: set[str] = set()
    section = ""
    for line in source.splitlines():
        if line.startswith("## "):
            section = line.strip()
            continue
        if section in LICENCE_REGISTER_IMAGE_SECTIONS:
            match = REGISTER_ROW_RE.match(line)
            if match:
                images.add(match.group(1))
    return images


def auxiliary_images(root: Path) -> tuple[set[str], list[str]]:
    """Collect build bases and non-Compose images the stack executes."""
    images: set[str] = set()
    failures: list[str] = []
    for relative in LOCAL_BUILD_DOCKERFILES:
        path = root / relative
        if not path.is_file() or path.is_symlink():
            failures.append(f"Local build Dockerfile is missing or unsafe: {relative}")
            continue
        for reference in DOCKERFILE_FROM_RE.findall(path.read_text(encoding="utf-8")):
            images.add(image_without_digest(reference))
    gpu_compose = root / GPU_HOST_COMPOSE
    if gpu_compose.is_file() and not gpu_compose.is_symlink():
        images.update(
            image_without_digest(reference)
            for service in stack_yaml.mapping(stack_yaml.mapping(stack_yaml.load(gpu_compose)).get("services")).values()
            if isinstance(reference := stack_yaml.mapping(service).get("image"), str)
        )
    monitor = root / "scripts" / "commands" / "monitor_image_vulnerabilities.py"
    if monitor.is_file() and not monitor.is_symlink():
        images.update(TRIVY_IMAGE_RE.findall(monitor.read_text(encoding="utf-8")))
    return images, failures


def compose_model_revisions(services: Mapping[str, Any]) -> set[str]:
    revisions: set[str] = set()
    for service in services.values():
        command = service.get("command") if isinstance(service, dict) else None
        if not isinstance(command, list):
            continue
        for option, value in zip(command, command[1:]):
            if option in {"--revision", "--tokenizer-revision"} and isinstance(value, str):
                revisions.add(value)
    return revisions


def rendered_supply_chain_failures(config: Mapping[str, Any]) -> list[str]:
    """Check the register and own-image labels against a fully rendered config."""
    services = config.get("services")
    if not isinstance(services, dict):
        return ["Compose configuration has no services object"]
    return [
        *licence_register_failures(services),
        *version_table_failures(services),
        *own_image_label_failures(config),
    ]


def final_base_image(dockerfile: Path) -> str | None:
    if not dockerfile.is_file() or dockerfile.is_symlink():
        return None
    references = DOCKERFILE_FROM_RE.findall(dockerfile.read_text(encoding="utf-8"))
    return image_without_digest(references[-1]) if references else None


def runtime_lifecycle_failures(
    root: Path = ROOT,
    today: date | None = None,
) -> list[str]:
    """Keep supported runtime series on a dated, patch-updatable upgrade path."""
    failures: list[str] = []
    policy_path = root / RUNTIME_LIFECYCLE_POLICY
    if not policy_path.is_file() or policy_path.is_symlink():
        return [f"Runtime lifecycle policy is missing or unsafe: {RUNTIME_LIFECYCLE_POLICY}"]
    try:
        with policy_path.open("rb") as handle:
            policy = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as error:
        return [f"Runtime lifecycle policy is invalid: {error}"]

    runtimes = policy.get("runtime")
    if not isinstance(runtimes, list) or not runtimes:
        return ["Runtime lifecycle policy must declare at least one [[runtime]]"]

    dependabot_path = root / ".github" / "dependabot.yml"
    dependabot_source = (
        dependabot_path.read_text(encoding="utf-8")
        if dependabot_path.is_file() and not dependabot_path.is_symlink()
        else ""
    )
    check_date = today or date.today()
    seen: set[str] = set()
    for runtime in runtimes:
        if not isinstance(runtime, dict):
            failures.append("Runtime lifecycle entries must be TOML tables")
            continue
        name = runtime.get("name")
        if not isinstance(name, str) or not name.strip():
            failures.append("Runtime lifecycle entry has no name")
            continue
        if name in seen:
            failures.append(f"Runtime lifecycle policy repeats {name}")
            continue
        seen.add(name)

        string_fields = (
            "dockerfile",
            "base_image",
            "series",
            "owner",
            "runbook",
            "dependabot_directory",
            "dependabot_dependency",
        )
        missing = [
            field
            for field in string_fields
            if not isinstance(runtime.get(field), str) or not runtime[field].strip()
        ]
        if missing:
            failures.append(f"Runtime lifecycle policy for {name} lacks: {', '.join(missing)}")
            continue
        security_notes = runtime.get("security_notes")
        if (
            not isinstance(security_notes, list)
            or len(security_notes) < 3
            or any(not isinstance(note, str) or not note.strip() for note in security_notes)
        ):
            failures.append(
                f"Runtime lifecycle policy for {name} needs security notes for patch updates, "
                "scanner limits, and series migration"
            )

        review_on = runtime.get("review_on")
        support_ends = runtime.get("support_ends")
        if not isinstance(review_on, date) or not isinstance(support_ends, date):
            failures.append(f"Runtime lifecycle policy for {name} needs TOML review/support dates")
            continue
        if review_on >= support_ends:
            failures.append(f"Runtime lifecycle review for {name} must precede support end")
        elif check_date >= support_ends:
            failures.append(
                f"Runtime {name} passed its support end on {support_ends}; "
                f"complete {runtime['runbook']} immediately"
            )
        elif check_date >= review_on:
            failures.append(
                f"Runtime {name} upgrade review was due on {review_on}, before support ends "
                f"on {support_ends}; complete {runtime['runbook']}"
            )

        dockerfile = root / runtime["dockerfile"]
        actual_base = final_base_image(dockerfile)
        if actual_base != runtime["base_image"]:
            failures.append(
                f"Runtime lifecycle base image for {name} is {runtime['base_image']}, "
                f"but {runtime['dockerfile']} uses {actual_base or 'no final FROM image'}"
            )
        expected_prefix = f"{runtime['dependabot_dependency']}:{runtime['series']}"
        if not runtime["base_image"].startswith(expected_prefix):
            failures.append(
                f"Runtime lifecycle series for {name} does not match {runtime['base_image']}"
            )

        blocks = re.split(r"(?=^  - package-ecosystem:)", dependabot_source, flags=re.MULTILINE)
        matching_blocks = [
            block
            for block in blocks
            if re.search(r"^  - package-ecosystem:\s*docker\s*$", block, re.MULTILINE)
            and re.search(
                rf"^\s+directory:\s*{re.escape(runtime['dependabot_directory'])}\s*$",
                block,
                re.MULTILINE,
            )
        ]
        if len(matching_blocks) != 1:
            failures.append(
                f"Dependabot must have one Docker entry for {runtime['dependabot_directory']} "
                f"to maintain {name}"
            )
            continue
        block = matching_blocks[0]
        dependency_rule = re.search(
            rf"^\s+- dependency-name:\s*{re.escape(runtime['dependabot_dependency'])}\s*$"
            rf"(?P<body>.*?)(?=^\s+- dependency-name:|\Z)",
            block,
            re.MULTILINE | re.DOTALL,
        )
        if dependency_rule is None:
            failures.append(f"Dependabot has no lifecycle rule for {name}")
            continue
        update_types = set(
            re.findall(
                r"version-update:semver-(major|minor|patch)",
                dependency_rule.group("body"),
            )
        )
        if not {"major", "minor"}.issubset(update_types):
            failures.append(
                f"Dependabot lifecycle rule for {name} must defer major/minor series upgrades"
            )
        if "patch" in update_types:
            failures.append(
                f"Dependabot lifecycle rule for {name} must allow patch security updates"
            )

    return failures


def own_image_label_failures(config: Mapping[str, Any], root: Path = ROOT) -> list[str]:
    """Require consistent OCI labels on every image this repository builds."""
    failures: list[str] = []
    services = config.get("services")
    if not isinstance(services, dict):
        return failures
    vendor = config.get("x-stack-domain")
    for name, service in sorted(services.items()):
        build = service.get("build") if isinstance(service, dict) else None
        if not isinstance(build, dict):
            continue
        labels = build.get("labels")
        labels = labels if isinstance(labels, dict) else {}
        missing = [
            key
            for key in OWN_IMAGE_REQUIRED_LABELS
            if not str(labels.get(f"org.opencontainers.image.{key}") or "").strip()
        ]
        missing.extend(
            key
            for key in OWN_IMAGE_OVERRIDDEN_LABELS
            if f"org.opencontainers.image.{key}" not in labels
        )
        if missing:
            failures.append(
                f"Locally built image of {name} lacks OCI labels: " + ", ".join(missing)
            )
            continue
        if isinstance(vendor, str) and labels["org.opencontainers.image.vendor"] != vendor:
            failures.append(f"Vendor label of {name} must equal STACK_DOMAIN")
        image = service.get("image")
        tag = str(image).partition("@")[0].rsplit("/", 1)[-1].partition(":")[2] if image else ""
        if labels["org.opencontainers.image.version"] != tag:
            failures.append(f"Version label of {name} must equal its image tag")
        revision = remote_build_revision(build)
        if revision is not None:
            # The Dockerfile lives in the pinned upstream commit; the revision
            # label must name that commit instead.
            if not revision:
                failures.append(
                    f"Remote build context of {name} must pin a full 40-character commit"
                )
            elif labels["org.opencontainers.image.revision"] != revision:
                failures.append(
                    f"Revision label of {name} must equal its pinned build-context commit"
                )
            continue
        base = final_base_image(root / str(build.get("dockerfile") or "Dockerfile"))
        if labels["org.opencontainers.image.base.name"] != base:
            failures.append(
                f"Base-name label of {name} must equal the final FROM image of its Dockerfile"
            )
    return failures


def licence_register_failures(
    services: Mapping[str, Any], root: Path = ROOT
) -> list[str]:
    """Keep docs/third-party-licences.md in step with every image and model pin."""
    register = root / LICENCE_REGISTER
    if not register.is_file() or register.is_symlink():
        return [f"Licence register is missing or unsafe: {LICENCE_REGISTER}"]
    source = register.read_text(encoding="utf-8")
    listed = register_image_rows(source)
    required = {
        image_without_digest(service["image"])
        for service in services.values()
        if isinstance(service, dict) and isinstance(service.get("image"), str)
    }
    extra, failures = auxiliary_images(root)
    required |= extra
    failures.extend(
        f"Licence register has no row for image {image}"
        for image in sorted(required - listed)
    )
    failures.extend(
        f"Licence register lists an image the stack no longer uses: {image}"
        for image in sorted(listed - required)
    )
    revisions = compose_model_revisions(services)
    for relative in GPU_HOST_REVISION_SOURCES:
        source_file = root / relative
        if source_file.is_file() and not source_file.is_symlink():
            revisions.update(GPU_HOST_REVISION_RE.findall(source_file.read_text(encoding="utf-8")))
    failures.extend(
        f"Licence register does not record pinned model revision {revision}"
        for revision in sorted(revisions)
        if f"`{revision}`" not in source
    )
    for name, service in sorted(services.items()):
        build = service.get("build") if isinstance(service, dict) else None
        remote_revision = remote_build_revision(build) if isinstance(build, dict) else None
        if remote_revision and f"`{remote_revision}`" not in source:
            failures.append(
                f"Licence register does not record the pinned source commit of {name}: "
                f"{remote_revision}"
            )
        labels = build.get("labels") if isinstance(build, dict) else None
        revision = (
            labels.get("org.opencontainers.image.revision")
            if isinstance(labels, dict)
            else None
        )
        contexts = build.get("additional_contexts") if isinstance(build, dict) else None
        if revision is None or not isinstance(contexts, dict):
            continue
        # Only Git URL contexts pin an upstream revision; a local directory,
        # such as the docs image's Git history, has none to compare.
        sources = [
            str(value) for value in contexts.values() if str(value).startswith(("https://", "git@"))
        ]
        if not sources:
            continue
        if not any(value.endswith(f"#{revision}") for value in sources):
            failures.append(
                f"Build revision label of {name} does not match its pinned upstream context"
            )
    return failures


def version_table_failures(
    services: Mapping[str, Any], root: Path = ROOT
) -> list[str]:
    """Keep docs/component-versions.md in step with every image the stack uses."""
    table = root / VERSION_TABLE
    if not table.is_file() or table.is_symlink():
        return [f"Version table is missing or unsafe: {VERSION_TABLE}"]
    listed = {
        f"{repository}:{tag}"
        for tag, repository in VERSION_ROW_RE.findall(table.read_text(encoding="utf-8"))
    }
    required = {
        image_without_digest(service["image"])
        for service in services.values()
        if isinstance(service, dict) and isinstance(service.get("image"), str)
    }
    extra, failures = auxiliary_images(root)
    required |= extra
    failures.extend(
        f"Version table has no row for image {image}" for image in sorted(required - listed)
    )
    failures.extend(
        f"Version table lists an image the stack no longer uses: {image}"
        for image in sorted(listed - required)
    )
    return failures
