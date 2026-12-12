# Documentation site for the optional docs profile (compose.optional.yml).
#
# The image serves the same versioned site as `maintenance.py docs serve
# --all-versions`: every published release, a "latest" copy of the newest one,
# and the checked-out tree as "dev", with the version selector. Traefik routes
# DOCS_HOST to it and adds the security headers.
#
# The build stage runs `maintenance.py docs site --working-tree`. It reads the
# releases from the repository's Git history, which Compose passes as the
# read-only `git-history` build context (STACK_GIT_DIR, default .git), and
# builds "dev" from the build context itself. Each version is built in strict
# mode with its own hash-locked Zensical toolchain, so a broken link fails the
# image build. Releases tagged before the site drew diagrams with Mermaid render
# them with their own scripts/render-diagrams.py, which needs Graphviz. Git,
# Graphviz, the toolchains, and the Git history stay in the build stage; the
# final image holds only the built site and the stdlib server that serves it.
# docs-site/Dockerfile.dockerignore keeps the build context to the published
# files and the build scripts; .env and every other secret stay out.

FROM ghcr.io/astral-sh/uv:0.9.30-python3.13-bookworm-slim@sha256:531f855bda2c73cd6ef67d56b733b357cea384185b3022bd09f05e002cd144ca AS build

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_PYTHON_PREFERENCE=only-system \
    MAINTENANCE_FILE_LOGGING=false

# Debian removes superseded package versions from its mirrors, so exact pins
# would break rebuilds. Git and Graphviz run only in this build stage and never
# reach the final image.
# hadolint ignore=DL3008
RUN apt-get update \
    && apt-get install --yes --no-install-recommends git graphviz \
    && rm -rf /var/lib/apt/lists/*

# The repository commit the stack was built from: the dev banner names it and
# the edit buttons open the files at it. Compose passes
# STACK_REPOSITORY_REVISION; anything but a commit SHA is refused, and an
# empty value makes the banner say that the revision is unknown.
ARG STACK_REPOSITORY_REVISION=
RUN rev="$STACK_REPOSITORY_REVISION"; \
    case "$rev" in \
      "") ;; \
      *[!0-9a-f]*) echo "STACK_REPOSITORY_REVISION must be a Git commit SHA" >&2; exit 1 ;; \
      *) if [ "${#rev}" -lt 7 ] || [ "${#rev}" -gt 40 ]; then \
           echo "STACK_REPOSITORY_REVISION must be a Git commit SHA" >&2; exit 1; \
         fi ;; \
    esac

WORKDIR /src
COPY . .

# Branding and colour theme of every version (build_docs.py checks them):
# BRAND_COMPANY_NAME names the site "<name> AI Gateway"; the `branding` build
# context (BRAND_ASSETS_DIR) supplies its logo, logo-dark, favicon, and
# theme.css; DOCS_THEME picks a preset from docs-site/assets/stylesheets/themes.
ARG BRAND_COMPANY_NAME=
ARG DOCS_THEME=

# The Git history and the brand directory are mounted read-only for this step
# only, so neither enters a layer except the brand files the site publishes.
# safe.directory: the mounted files belong to the host user.
RUN --mount=type=bind,from=git-history,target=/git,readonly \
    --mount=type=bind,from=branding,target=/branding,readonly \
    --mount=type=cache,target=/src/.docs-cache \
    --mount=type=cache,target=/root/.cache \
    BRAND_ASSETS_DIR=/branding \
    GIT_DIR=/git GIT_WORK_TREE=/src \
    GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0='*' \
    PYTHONPATH=/src/scripts python3 -m commands.build_docs site --working-tree \
      --dev-commit "$STACK_REPOSITORY_REVISION" --output /public \
    && rm -f /public/.docs-build /public/.nojekyll

FROM ghcr.io/astral-sh/uv:0.9.30-python3.13-bookworm-slim@sha256:531f855bda2c73cd6ef67d56b733b357cea384185b3022bd09f05e002cd144ca

# Debian removes superseded package versions too; the CI image scan checks them.
RUN apt-get update \
    && apt-get upgrade --yes --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*

COPY --from=build /public /site
COPY --from=build /src/scripts/maintenance_common.py /app/scripts/
COPY --from=build /src/scripts/commands/__init__.py /src/scripts/commands/build_docs.py /app/scripts/commands/
RUN chmod -R a=rX /site /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    MAINTENANCE_FILE_LOGGING=false \
    PYTHONPATH=/app/scripts

USER 65532:65532
EXPOSE 8000
# The same server as `maintenance.py docs serve --all-versions`: static files
# only, no directory listings, the site's own 404 page.
CMD ["python3", "-m", "commands.build_docs", "serve", "--site", "/site", "--dev-addr", "0.0.0.0:8000"]
