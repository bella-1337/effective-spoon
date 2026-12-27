# Documentation site

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

[← Back to the README](../README.md#documentation). Run all commands from the repository root.

The guides in this repository are also published as a searchable, versioned
documentation site built with [Zensical](https://zensical.org/), the successor
of Material for MkDocs by the same team. The site is built from the same
Markdown files you read on GitHub or GitLab, where they already live, without a
build plugin. Those files are the full reference text, which agents and AI
models read. Where `docs-site/human/` holds a shorter
[reader version](#reader-versions-and-copy-for-llm) of a page, written for its
current text, the site shows that version instead, and every page has a
**Copy for LLM** button that copies the page's own Markdown.

Like the repository, the site is published as is, without warranty of any kind.
Its footer says so on every page and states the licences: the stack's own
container images are MIT-licensed, and every third-party tool keeps its own
licence, as the [licence register](third-party-licences.md) records.

## Preview and build locally

You need [`uv`](maintenance-runtime.md), which the maintenance scripts already
require. The first run installs the hash-locked toolchain from
`docs-site/requirements.txt` into `.docs-cache/`.

```sh
./scripts/maintenance.py docs serve          # live preview on http://127.0.0.1:8000
./scripts/maintenance.py docs build          # strict build of the working tree into site/
./scripts/maintenance.py docs human-status   # which pages have a current reader version
```

Both build a staged copy of the published files in a temporary directory, with
the reader versions swapped in; `serve` refreshes that copy within a second of
each change, so live reload still works.

`build` and the CI builds run Zensical in strict mode, so they fail on a broken
link to a page or heading and on any other warning. A unit test fails when a
Markdown file is missing from the navigation, and the build fails if it ever
publishes a hidden path such as the toolchain cache.

`serve` previews one version, `local`, so its version selector has nothing to
switch to. To preview every version with your uncommitted changes as `dev`:

```sh
./scripts/maintenance.py docs serve --all-versions   # http://127.0.0.1:8000
```

It builds the releases that `site` builds, then the working tree as `dev`,
and serves them with the version selector. Building the releases takes a few
minutes the first time each toolchain is installed. There is no live reload:
an edit rebuilds `dev` in strict mode within a few seconds, and you reload
the page to see it. A build that fails, for example on a broken link, leaves
the previous `dev` in place and prints the error. Like `serve`, it listens
only on `127.0.0.1` unless you pass `--dev-addr`. The [`docs` profile](#serve-the-site-from-the-stack)
serves the same site from the stack.

To build the full versioned site the way CI does, from committed revisions
only:

```sh
./scripts/maintenance.py docs versions              # the versions it would build
./scripts/maintenance.py docs site --dev-ref HEAD   # into public/
python3 -m http.server --directory public 8000      # browse it
```

### How many releases are built

`site`, `versions`, and `serve --all-versions` build `dev` and only the newest
five releases, so the build time does not grow with every release. Pass
`--releases N` to keep the newest `N` releases instead, or `--releases 0` to
build every release back to the first published one:

```sh
./scripts/maintenance.py docs site --dev-ref HEAD --releases 3    # dev and the newest 3 releases
./scripts/maintenance.py docs serve --all-versions --releases 0   # every release
```

Without `--releases`, the `DOCS_RELEASES` environment variable sets the
number, and when it is unset or empty the default is `5`. The script is the
one place that holds the default and validates the value; every other build
only passes `DOCS_RELEASES` through:

| Build | Where to change the number |
| --- | --- |
| GitHub Actions (`.github/workflows/docs.yml`) | Repository variable `DOCS_RELEASES` |
| GitLab CI (`.gitlab/ci/docs.yml`) | Project CI/CD variable `DOCS_RELEASES` |
| `scripts/ci/docs.sh` | Environment variable `DOCS_RELEASES` |
| <span class="profile profile-docs">docs</span> profile image | `DOCS_RELEASES` in `.env.optional`, passed as a build argument |

A release that drops out of the newest `N` leaves the version selector and
the published site at the next deployment, and its links answer with the
site's 404 page. Tags without the documentation site, and releases up to
`v0.1.0`, do not count towards `N`.

## Versions and the dev switch

The version selector next to the site title switches between:

| Version | Built from | Notes |
| --- | --- | --- |
| `dev` | The default branch (`master`) | Unreleased changes. Every page shows a banner with the commit and a link to the latest release. |
| `vMAJOR.MINOR.PATCH` | Each of the newest five release tags that contain `mkdocs.yml` ([`--releases`](#how-many-releases-are-built)) | Older releases show a banner that links to the latest release. |
| `latest` | A copy of the newest release | The site root redirects here, or to `dev` until the first release exists. |

`./scripts/maintenance.py docs site` builds each version from its own committed tree
(`git archive`) with the toolchain pinned in that revision, so an old release
renders as it did when it was tagged. It then writes `versions.json`, which
the theme's version selector reads, the root redirect, a `404.html`, and a
`robots.txt` that disallows crawling. Tags created before the documentation
site existed are skipped, and so is `v0.1.0` and every earlier release, whose
pages carry no warranty disclaimer or licence notice. Of the rest, it keeps
the newest five; see [How many releases are built](#how-many-releases-are-built).
Until a newer release exists, the site root redirects to `dev`.

The selector keeps you on the same page when it exists in the other version.
Each page's edit button opens the file on the default branch for `dev`, or the
file at the release tag for a release.

## How the site is assembled

| Path | Purpose |
| --- | --- |
| `mkdocs.yml` | Site configuration, theme, navigation, and the rules for which files are published |
| `docs-site/overrides/main.html` | The home page banner, the dev, local, deployment, and older-release banners, and the `noindex` header |
| `docs-site/overrides/partials/` | The footer with the warranty disclaimer, licence notice, and build information, a repository link without the GitHub API call, a fix for the older-release banner script, page content without the README's status badges, which would load third-party images, and the **Copy for LLM** button |
| `docs-site/human/` | [Reader versions](#reader-versions-and-copy-for-llm) of pages, at the same paths as the pages they replace on the site |
| `docs-site/assets/` | Logo, favicon, banner illustration, and stylesheet |
| `docs-site/requirements.in`, `requirements.txt` | The toolchain and its hash-locked pins |
| `scripts/commands/build_docs.py` | Installs the toolchain, stages the pages with their reader versions, previews, builds, and assembles the versioned site |
| `scripts/ci/docs.sh` | The single build entry point shared by GitHub Actions and GitLab CI |
| <span class="profile profile-docs">docs</span> `docs-site/Dockerfile`, `Dockerfile.dockerignore` | The image of the optional [`docs` profile](#serve-the-site-from-the-stack), which builds every version and serves them with `docs serve --site` |

Zensical reads `mkdocs.yml` with the repository root as its `docs_dir`, so
every page keeps its repository path and the relative links between guides
work unchanged. `./scripts/maintenance.py docs` runs it on a staged copy of the
published files, so always build through that script. `README.md` is the home page, and each other `README.md` is the
index page of its directory. `exclude_docs` first excludes everything, then
re-includes only Markdown, the rendered diagrams, their Mermaid sources and
viewer pages, the self-hosted Mermaid.js in `diagrams/assets/`, images under
`docs/`, the pages of the [visual guides](visual-guides/maintaining.md) with their
scripts and styles, the site assets, and the Markdown for AI models in `llm/`; hidden
directories, build output, runtime state, and `docs-site/human/` stay
excluded. Compose files, scripts, and other source
files are not published, so a guide links to them only as code (for example
`searxng/settings.yml`) or with an absolute link to the repository.

The site loads no fonts, scripts, or API data from third parties and shows no
repository statistics, so it works on an isolated network and does not reveal
page views to third parties.

### Add or move a page

1. Write the guide as Markdown anywhere in the repository, usually under
   `docs/`, and link it from the [README](../README.md#documentation) table.
2. Add it to `nav:` in `mkdocs.yml`; the unit tests fail on a Markdown file
   that is not in the navigation.
3. Run `./scripts/maintenance.py docs build`. A new guide has no reader version
   unless it is added to `WITH_READER_VERSION`; see
   [Reader versions](#reader-versions-and-copy-for-llm).

Use relative links between Markdown files, as GitHub and GitLab expect, and
link to a heading with its GitHub-style anchor; the site uses the same
anchors. Do not link to a line number (`#L12`) of a page or to a source file
with a relative link: neither exists on the site.

## Reader versions and Copy for LLM

Each guide is written as complete reference text: every rule, default, and
exception, in the order an operator or an AI model needs them. That makes a
good source for agents, and a slow read for a person. So the guides people
read from start to finish also have a reader version, a rewrite in plainer
and shorter language with the same facts, which the site shows in their place.

- **The guide stays the source of truth.** Agents, GitHub, and GitLab read the
  guide itself. Change the guide first, then its reader version.
- **The reader version lives at the same path** under `docs-site/human/`, for
  example `docs-site/human/docs/getting-started.md` for
  `docs/getting-started.md`.
- **Only the core guides have one.** `WITH_READER_VERSION` in
  `scripts/commands/build_docs.py` lists them: `README.md`, `docs/getting-started.md`, `OPERATIONS-GAME-DAY.md`,
  `docs/presidio-guardrails.md`, and `docs/backup-and-restore.md`.
  Every other page is shown as written. The unit tests fail on a core guide
  without a reader version and on a reader version for any other page; older
  releases keep the reader versions they were tagged with.
  `./scripts/maintenance.py docs human-status` shows each page as `fresh`, `stale`,
  `missing`, or `as-is`.
- **Copy for LLM** on every page copies the guide's own Markdown, not the
  reader text. The build publishes it at `llm/<page>/index.md.txt` (for
  example `llm/docs/getting-started/index.md.txt`), and each page links it in
  its head as `text/markdown`. The theme's own clipboard handler copies it, so
  the site loads no extra script.
- **A stamp keeps them in step.** The first line of a reader version records
  the guide it was written for and the SHA-256 of that guide's text. When the
  guide changes, the stamp no longer matches: the build shows the guide
  instead, with a warning, so the site never shows outdated reader text, and
  the unit tests fail until the reader version is updated.

After changing a guide that has a reader version:

1. Update `docs-site/human/<same path>` to match the new text.
2. Run `./scripts/maintenance.py docs human-stamp <path>`, for example
   `./scripts/maintenance.py docs human-stamp docs/getting-started.md`.
3. Run `./scripts/maintenance.py docs build`.

Rules for a reader version:

- Keep every heading of the guide, word for word, so links to its anchors from
  other pages keep working; a unit test checks this. You may add headings.
- Keep every fact, command, value, file path, and link. Copy code blocks
  unchanged.
- Start with what the page is for and when to read it. Prefer short sentences,
  plain words, and lists over long paragraphs.
- Avoid the habits of machine-written text: inflated or promotional words,
  filler such as "it is important to note", lists padded to three items, and
  chains of dashes.
- Relative links resolve as they do from the guide, because the reader version
  replaces the guide at its path.

## Dev environment pages

The site describes the production deployment. The development gateway (`dev`
profile), the profiles that serve only it (`semantic-cache`, `vector-store`,
`bge-m3`), and the features they run have their own **Dev environment** tab,
whose entry page is [Dev environment](dev/README.md). Its pages live in
`docs/dev/`, plus the
[dev-to-prod promotion register](dev-to-prod-promotion-register.md), which
stays at its path because the repository contracts read it.

The tab opens on the overview, which says what the `dev` profile adds and
lists the other pages under **Where to go next**. `nav:` in `mkdocs.yml`
groups those pages in three sections:

| Section | Pages | Holds |
| --- | --- | --- |
| **Set up** | [Start the dev profile](dev/start.md), [Dev environment variables](dev/environment-variables.md), [Dev host budget](dev/host-budget.md), [Back up the dev databases](dev/backups.md) | What an operator does to run and keep a development host |
| **Capabilities** | [Dev architecture](dev/architecture.md), [Dev PII masking policy](dev/pii-policy.md), [Dev retrieval and caching](dev/retrieval-and-caching.md), [On-host BGE-M3](dev/bge-m3-on-host.md) | How the development gateway and its features work |
| **Reference** | [Dev visual guide](dev/visual-guide.md), [Dev diagrams](dev/diagrams.md), [Dev-to-prod promotion register](dev-to-prod-promotion-register.md) | Material to look up while working on the dev profile |

- **Put a new dev page in one group.** Add it to that section of `nav:` and
  to the overview's **Where to go next** list, and start it with a link back
  to the overview, `[← Back to the Dev environment](README.md)`.
- **Use content tabs only for alternatives.** A `=== "Label"` block
  (`pymdownx.tabbed`) suits a choice where the reader follows one option,
  such as starting the dev gateway alone or beside production. Never tab
  sequential steps, and keep a list's content indented by four spaces so a
  tab block can sit inside a step. GitHub and GitLab show a tab as its label
  followed by an indented block.
- **Write dev-only content in `docs/dev/`.** A section, bullet, or table row
  that applies only to `dev` or its sub-profiles belongs on a page there, not
  in a production guide. A production guide may keep a one-line link to it
  where a reader would otherwise miss it.
- **Shared facts stay in the production guides.** Core services that run with
  either gateway, such as the shared PostgreSQL that also holds
  `litellm_dev`, are still described where they are.
- **Registers stay complete.** The [component versions](component-versions.md)
  and [licence register](third-party-licences.md) list every pin, dev ones
  included, because the maintenance contracts check them against Compose.
- **Diagrams of the dev profile** go on [Dev diagrams](dev/diagrams.md), with
  their sources in `diagrams/` like the others.

## Profile badges

Every page states which Compose profiles it applies to, as a line of badges
right under its title. A section or a bullet that applies to fewer or other
profiles than its page gets its own badge: a badge line right under the
section heading, a badge at the start of the bullet, or, in a table, a badge
at the start of the row's first cell.

```html
<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>
```

| Badge | Means |
| --- | --- |
| `prod`, `dev` | The production or development gateway profile. Both together: the whole stack, including the core services that run with either |
| `lens`, `openwebui`, `bge-m3`, `agents`, `browser`, `security`, `docs` | The optional profile of that name; with `prod` or `dev`, the gateway it serves |

The development sub-profiles `semantic-cache` and `vector-store` are badged
`dev`. Pages that do not describe a running profile, such as the changelog or
this guide, are badged `prod` and `dev`.

- **Never put a badge inside a heading.** It would change the heading's link
  anchor.
- **Write each profile once, in the order** `prod`, `dev`, `lens`,
  `openwebui`, `bge-m3`, `agents`, `browser`, `security`, `docs`, with the class
  matching the label. The site styles the badges in `docs-site/assets/stylesheets/extra.css`;
  GitHub, GitLab, and **Copy for LLM** show them as plain words.
- **Reader versions keep the badges** of their page: the same page badges, and
  the same badge line under each heading.

The unit tests fail on a page without a badge line under its title, on an
unknown or misordered badge, and on a reader version whose badges differ from
its page.

## Serve the site from the stack

<span class="profile profile-docs">docs</span>

The optional `docs` profile serves this documentation from the stack itself,
at `https://$DOCS_HOST`. `DOCS_HOST` is set in `.env.optional` and defaults to
`gateway-deployment-docs.${STACK_DOMAIN}`. It serves the same versioned site
as `docs serve --all-versions`: the newest `DOCS_RELEASES` published releases
(default 5), `latest`, and the checked-out tree the image was built from as
`dev`, with the version selector.
The `dev` banner names the commit, and its edit buttons open the file on the
default branch.

The image builds the releases from the repository's Git history, so build it
from a full clone with its release tags: not a shallow clone and not a release
bundle, which has no history. In a git worktree, `.git` is a file; point
`STACK_GIT_DIR` at the repository's Git directory instead, as below (in a
plain clone this prints `.git`'s absolute path, so it is safe either way).

```sh
cp .env.optional.example .env.optional   # if it does not exist yet; keep DOCS_HOST
git fetch --tags
export STACK_REPOSITORY_REVISION="$(git rev-parse HEAD)"
export STACK_GIT_DIR="$(git rev-parse --path-format=absolute --git-common-dir)"
docker compose --env-file .env --env-file .env.optional \
  --profile docs up -d --build --wait docs
curl --fail --silent --output /dev/null "https://$DOCS_HOST/"
```

Add `DOCS_HOST` to the TLS certificate and to host resolution, as in
[Getting started](getting-started.md#2-deliver-tls-certificates). Rebuild the
image after each upgrade and after each new release (`up -d --build docs`), so
`dev` keeps matching the deployment and the selector lists the new release.
Without `STACK_REPOSITORY_REVISION`, the `dev` banner says that the revision
is unknown; a value that is not a commit SHA fails the build. Unlike
`docs serve --all-versions`, the container never sees later edits: it serves
what the image was built from.

How it works:

- `docs-site/Dockerfile` runs `docs site --working-tree` in a build stage,
  with the `DOCS_RELEASES` build argument in its environment: the newest
  releases from the Git history, then the build context as `dev`, each
  in strict mode with its own hash-locked toolchain, so a broken link fails the
  image build. Compose passes the Git history as the read-only `git-history`
  build context (`STACK_GIT_DIR`, default `.git`); it is mounted for that one
  step and never enters an image layer. Releases tagged before the site drew
  diagrams with Mermaid render them with their own renderer, so the build
  stage installs Git and Graphviz. The build needs network access to install
  the toolchains, to download the pinned Mermaid.js, and for those older
  releases, the renderer, as `site` does. It takes a few minutes; BuildKit
  cache mounts keep the toolchains for the next build.
- `docs-site/Dockerfile.dockerignore` limits the build context to the
  published files and the build scripts, so `.env`, certificates, and runtime
  state never reach the image.
- The final image holds only the built site and the server of
  `docs serve --site`, from the Python standard library: it serves the files
  as they are, never lists a directory, answers hidden paths with 404, and
  shows the site's own page-not-found page. It runs as a non-root user with a
  read-only root filesystem and no capabilities; only `/tmp` is a small
  `tmpfs`. It joins only the `edge` network, so it reaches no other service,
  and it mounts no volumes.
- Traefik answers only `GET` and `HEAD` (the router rule) and adds a
  same-origin Content Security Policy, `X-Frame-Options: SAMEORIGIN`,
  `X-Robots-Tag: noindex`, and a `Permissions-Policy` through the `docs-headers`
  middleware in the service's labels, on top of the HSTS, `nosniff`, referrer
  policy, and rate limits it applies to every route. The version selector
  reads `versions.json` from the same origin, which the policy allows.

The site has **no sign-in**. Anyone who can reach Traefik can read it. The
pages contain no secrets, but they do describe the stack's hostnames,
networks, and security controls, so expose `DOCS_HOST` only on the private
network that already reaches the other stack hostnames. The maintenance
contracts fail if the `docs` service leaves its profile, joins another
network, publishes a port, mounts a volume, or becomes a dependency of another
service.

## Branding and themes

<span class="profile profile-docs">docs</span>

The site can carry your company's name, logo, and colours. They are set in one
committed file, `docs-site/branding.toml`, and every build reads that file and
nothing else for them: GitHub and GitLab Pages, `docs serve` and `docs build`,
and the `docs` image. So the published pages and the image always show the
same site. `.env` and environment variables do not change it.

```toml
company_name = "Foo-Bar"
assets_dir = "branding/foo-bar"
theme = "slate"
```

| Setting | Effect on the site |
| --- | --- |
| `company_name` | The site is named `<name> AI Gateway` in the header, browser tab, home page banner, and every page that names the product. Empty: the site keeps the name **Sovereign LLM Gateway** and ignores `assets_dir`. |
| `assets_dir` | The brand directory, inside the repository and relative to its root: `logo`, `logo-dark`, and `favicon` images and an optional `theme.css`, described below. It must be committed, because CI and the image build read it from the repository. |
| `theme` | The colour theme: `slate` (default), `indigo`, `sky`, `teal`, `emerald`, `lime`, `amber`, `rose`, `fuchsia`, `violet`, `graphite`, or `contrast`. Without a real brand it is the theme readers start on; see [Theme switcher](#theme-switcher). |

Keep `company_name` and `assets_dir` the same as `BRAND_COMPANY_NAME` and
`BRAND_ASSETS_DIR` in `.env`, which brand the gateways and Open WebUI.
`./scripts/maintenance.py doctor` warns when they differ; the site keeps the
committed values either way.

From the brand directory the build takes, when present:

| File | Use |
| --- | --- |
| `logo.svg` (or `.png`, `.webp`, `.jpg`, `.jpeg`) | Header logo, in place of the site's own logo |
| `logo-dark.svg` (same types) | Header logo in dark mode |
| `favicon.svg` (or `.png`, `.ico`) | Browser-tab icon |
| `theme.css` | Your own styles, loaded after the theme, so it overrides any colour, font, or spacing |

Each file must be a regular file directly in the directory, not a link, and at
most 1 MiB. SVG gives the sharpest logo. The `foo-bar/` example directory has
all three images.

A theme sets the
[Material colour variables](https://squidfunk.github.io/mkdocs-material/setup/changing-the-colors/#custom-colors)
for light and dark mode. Start `theme.css` from one of the presets in
`docs-site/assets/stylesheets/themes/` and change what you need, then run
[`theme-check`](#check-colour-contrast). For example:

```css
:root,
[data-md-color-scheme="default"] {
  --md-primary-fg-color: #7a0019;   /* header and tabs */
  --md-accent-fg-color: #ffb81c;    /* hover and focus */
  --md-typeset-a-color: #7a0019;    /* links */
}
[data-md-color-scheme="slate"] {
  --md-accent-fg-color: #ffcc4d;
  --md-typeset-a-color: #ffcc4d;
}
```

The site loads nothing from another origin, and its Content Security Policy
blocks fonts and images on other hosts. The build copies only the files listed
above, so a font or image that `theme.css` uses must be one the reader already
has or be inlined as a `data:` URL.

Branding applies to every version a build makes, older releases included, so
switching versions never brings back the default name. A change reaches Pages
with the next build of the default branch. The image holds the branding, so
rebuild it after a change, with the commands in
[Serve the site from the stack](#serve-the-site-from-the-stack).

How it works: `scripts/commands/build_docs.py` reads `docs-site/branding.toml`
from the working tree and applies the branding to each staged copy before the
build. It sets `site_name`, `theme.logo`, and
`theme.favicon` in the staged `mkdocs.yml`, replaces **Sovereign LLM Gateway**
with the new name in the pages and their Copy for LLM text, copies the brand
files to `docs-site/assets/brand/`, and adds `brand.css` (the theme, then your
`theme.css`) to `extra_css`. The changelog and this guide keep the default
name, because they refer to it on purpose. The technical name, LiteLLM stack,
stays as it is: it names the software, not the site. It refuses a name with characters other than
letters, digits, spaces, and `. , & ' ( ) + -`, an unknown theme or setting,
and an `assets_dir` outside the repository. The image's build context
(`docs-site/Dockerfile.dockerignore`) carries `docs-site/` and `branding/`, so
the image build reads the same files as CI. Repository tests fail when the
image or a CI job gets branding from anywhere else.

### Theme switcher

A site without a real brand lets readers pick the colour theme. Its header
then has a palette menu beside the light and dark toggle, listing every
preset. The menu starts on `theme` and remembers the reader's choice in the
browser's local storage, as the light and dark toggle does.

The site has no real brand when `docs-site/branding.toml` holds only the
repository's placeholders:

- `company_name` is empty or `Foo-Bar`, and
- `assets_dir` is empty or `branding/foo-bar` without a `theme.css`.

Any other name or brand directory, or a `theme.css` added to
`branding/foo-bar`, is a real brand. Its site shows the one `theme` with
`theme.css` on top and has no menu, so readers always see the company's
colours.

How it works: for a site without a real brand, `brand.css` holds every
preset with each rule scoped to `html[data-docs-theme="<name>"]`, and the
build lists the themes in `extra.docs_themes` and `extra.docs_theme` of the
staged `mkdocs.yml`. `docs-site/overrides/partials/palette.html` is the
theme's own light and dark toggle followed by the menu, which it draws only
when `extra.docs_themes` is set. Its script sets `data-docs-theme` on the
page before the content below the header is drawn. The build copies that
partial into every version it stages, so older releases get the menu too. A
preset must stay a flat list of CSS rules, without `@` rules or nesting, so
the build can scope it; the build fails otherwise.

### Check colour contrast

```sh
./scripts/maintenance.py docs theme-check                          # every preset and the brand's theme.css
./scripts/maintenance.py docs theme-check branding/acme/theme.css  # one stylesheet on the default look
```

`theme-check` works out the colours a reader sees in light and dark mode,
with `extra.css`, the preset, and the brand's `theme.css` loaded in that
order, and judges them against WCAG minimums: links, body text, and header
text need 4.5:1, the accent 3:1. It fails on any pair below its minimum. It
judges `#hex` values and `var(--name)` references to them, and skips other
colour syntax. The unit tests run it over every preset.

To give the site a company's colours, an agent follows
[Match the documentation site to company colours](company-colours.md).

To try another look, edit `docs-site/branding.toml` and preview it with
`./scripts/maintenance.py docs serve`; commit the change to publish it.

To add a preset, put `<name>.css` in `docs-site/assets/stylesheets/themes/`
and list it in the table above. The theme switcher lists it on its own,
and `theme-check` must pass for it.

## Publishing

Both platforms run the same `scripts/ci/docs.sh` in the same digest-pinned
image (`DOCS_IMAGE`: uv, Python 3.13, and Git), with the full Git history so
that every release tag and the default branch are available.

| Event | GitHub Actions (`docs.yml`) | GitLab CI (`docs.yml`) |
| --- | --- | --- |
| Pull or merge request | `build` job: `docs.sh check`, with `dev` taken from the change | `docs` job, same command |
| Default-branch push, publishing enabled | `build`, then `deploy` to GitHub Pages | `pages` job deploys to GitLab Pages |
| Release tag, publishing enabled | `publish-release` reruns the workflow on the default branch, which builds and deploys | `pages` job deploys to GitLab Pages |
| Default-branch push or release tag, publishing disabled | `build` only | `docs` only |

Publishing is on by default: `DOCS_PAGES_ENABLED` is `true` in
`.github/workflows/docs.yml` and `.gitlab-ci.yml`. To only build the site, for
example in a fork, set a repository (GitHub) or project CI/CD (GitLab)
variable `DOCS_PAGES_ENABLED` to `false`; it overrides the default. A release
tag rebuilds the whole site, so the new version appears in the selector as soon
as the tag is pushed. On GitHub the rebuild runs on the default branch, so the
`github-pages` environment only has to admit that branch, and it cancels a
still-running default-branch build of the same commit instead of deploying
twice.

### GitHub Pages

1. Under **Settings > Pages**, set **Source** to **GitHub Actions**.
2. Under **Settings > Environments > github-pages > Deployment branches and
   tags**, keep the default branch. No tag rule is needed: release tags
   publish through a default-branch run.
3. Push to the default branch, or run the **Documentation** workflow on it.

Before building, the workflow reads the Pages settings with the job token. It
stops when Pages is not enabled or when the source is not GitHub Actions. A
public repository publishes a public site. A private repository publishes only
when GitHub reports its site as private, which requires GitHub Enterprise
Cloud, or when `DOCS_ALLOW_PUBLIC_PAGES` is `true`; on GitHub Free, Pro, or
Team, Pages of a private repository are public on the Internet.

### GitLab Pages

1. Confirm that Pages access control is available. It is on GitLab.com; on a
   self-managed instance an administrator enables it in the Pages settings.
2. Under **Settings > General > Visibility, project features, permissions**,
   set **Pages** to **Only Project Members**.
3. Run a pipeline on the default branch.

The `pages` job first requests `CI_PAGES_URL` without credentials. It stops
when the current site answers with content instead of a sign-in redirect, so a
site that was opened to everyone is not updated. Before the first deployment
the site does not exist yet (HTTP 404), so the check cannot decide; after it,
open the site in a private browser window and confirm that GitLab asks you to
sign in. When the runner cannot reach the Pages host, the job fails rather than
publish unchecked.

### Visibility checks

- `DOCS_ALLOW_PUBLIC_PAGES=true` turns both visibility checks into warnings,
  so a private repository or project can publish a public site on purpose.
- Every page carries `noindex, nofollow, noarchive`, and the root `robots.txt`
  disallows crawling, so search engines do not index the site.

## Maintenance

- **Toolchain updates.** Zensical is pre-1.0 and changes quickly, so it is
  pinned to an exact version. Dependabot proposes updates of
  `docs-site/requirements.txt`; before merging one, read the
  [Zensical release notes](https://github.com/zensical/zensical/releases) and
  check the preview, especially the banners and the version selector. To
  change a pin by hand, edit `docs-site/requirements.in` and regenerate the
  lock with the command in its header. Record new packages in the
  [licence register](third-party-licences.md#documentation-toolchain).
- **Image updates.** `DOCS_IMAGE` appears in `.github/workflows/docs.yml` and
  `.gitlab/ci/images.yml`; update both digests together.
  The `docs` profile's `docs-site/Dockerfile` pins the same uv image as the
  other local builds; Dependabot proposes its updates.
- **Why Zensical.** Material for MkDocs receives only security fixes until
  5 May 2027, MkDocs 1.x has had no release since August 2024, and MkDocs 2.0
  supports neither Material nor plugins. Zensical reads the same `mkdocs.yml`
  and theme overrides. It does not run MkDocs plugins or hooks, so the site
  uses none.
- **Diagrams.** `diagrams/README.md` includes each source `diagrams/*.mmd`
  into a `mermaid` fence (`pymdownx.snippets`), and the theme draws it in the
  browser with Mermaid.js. `./scripts/maintenance.py docs` downloads Mermaid.js once at
  a pinned version, checks it against its SHA-256 digests, and copies it into
  the ignored `diagrams/assets/` directory; `mkdocs.yml` loads it before the
  theme, so the site makes no third-party request. Releases tagged while the
  stack rendered animated HTML are still built with their own renderer, which
  needs Graphviz (`dot`); `scripts/ci/docs.sh` installs it in CI. See the
  [diagram guide](../diagrams/README.md#updating-diagrams).
