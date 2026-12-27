# Changelog

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

All notable changes to this stack are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and releases use
[semantic versioning](https://semver.org/spec/v2.0.0.html) tags
(`vMAJOR.MINOR.PATCH`). Each tag publishes a validated source bundle and its
`SHA256SUMS`; see [Development and delivery workflow](docs/development-workflow.md#continuous-delivery).

## [Unreleased]

### Security

- Xberg moves from `1.4.2-core` to `1.5.5-core`, still pinned by digest, and
  both Xberg processes (`xberg` and `openwebui-xberg`) now require a bearer
  token, `XBERG_API_TOKEN`, from the gateways and Open WebUI. Before, any
  service on the `xberg-sandbox` network could call them. Xberg 1.5 does not
  start on a network address without a token unless
  `XBERG_ALLOW_UNAUTHENTICATED` is set; the contracts refuse that setting. The
  new one-shot job `xberg-secrets-init` checks the token and hands it to the
  two read-only containers.

  **Before upgrading:** add `XBERG_API_TOKEN` to `.env` (or
  `secrets.enc.env`), for example from `openssl rand -hex 32`; no Compose
  command runs without it. **After upgrading an existing Open WebUI:** enter
  the same value as the external loader's key under **Admin Panel → Settings →
  Documents**. Open WebUI keeps the old key in its database, and uploads fail
  with `401` until you change it.

- Traefik now also refuses `/authorize` on the production gateway. It already
  refused `/sso/cli`, so that only administrators hand out credentials, but
  `lite login --pkce` got past that: anyone who could sign in received a
  personal credential for the gateway, limited to their own models, that lasts
  24 hours and can be renewed. **After upgrading:** a credential issued earlier
  can still be renewed until its LiteLLM user is deleted.

### Added

- Shared web browser on the development gateway, in the optional `browser`
  profile: two MCP tools, `read_page` and `extract_links`, read public web
  pages after running their JavaScript, with the Obscura headless browser. Each
  call gets its own browser process in a container that holds no secrets and
  reaches the Internet only through the Xberg egress proxy. Keys get the tools
  only when granted `browser`. `LITELLM_BROWSER` turns them on or off. The
  egress proxy and `litellm-dev` join the new `browser-sandbox` network, so the
  next `docker compose up` recreates them. See
  [Shared web browser](docs/dev/browser.md).
- Sign in to MCP tools with Microsoft Entra ID instead of a virtual key, on the
  production gateway: LiteLLM teams decide which tools each person gets. See
  [Sign in to MCP tools](docs/entra-sso-and-scim.md#sign-in-to-mcp-tools).
- [Visual guides](docs/visual-guides/README.md): interactive pages on the
  documentation site. One short guide is for people who use the production
  gateway, one for people who use the development gateway, and a map shows every
  request path. [Maintain the visual guides](docs/visual-guides/maintaining.md)
  says what to update when a feature changes, and
  `./scripts/maintenance.py generate visual-guides` keeps the map's service list
  and the guides' sources in step with the repository.

### Changed

- While Open WebUI forwards each person's Entra token
  (`OPENWEBUI_LITELLM_API_CLIENT_ID`), its Xberg tool sends that token too,
  instead of the shared key, so LiteLLM decides by person or team who gets the
  tool. **If you already forward tokens:** grant `xberg` to the teams that
  should have it, then change the tool's **Auth** to **OAuth** in Open WebUI's
  Admin Panel, which keeps the old setting. See
  [Give people the Xberg tool](docs/open-webui.md#give-people-the-xberg-tool).
- [Edge and abuse protection](docs/edge-and-abuse-protection.md) now says that
  the 1,024 in-flight limit applies per public hostname, shared by all its
  clients, not per client. The limit itself is unchanged.

## [v0.15.0] - 2026-12-26

### Security

- The Strands Decider image on the [GPU host](gpu-host/README.md) moves from
  PyTorch 2.11 with CUDA 12.8 to PyTorch 2.14.1 with CUDA 13.0, and to
  setuptools 84.2.1. This fixes CVE-2025-3000 (Low), CVE-2026-59890 (Medium), and
  GHSA-xmj3-9gf7-h52w (Low); PyTorch has no fixed release for CUDA 12.8. Before
  upgrading, check that the host has NVIDIA driver 580 or newer and a GPU newer
  than Volta. Pillow's CVE-2026-137940 (Medium) has no fixed release yet;
  upstream names 13.1.0 as the fix.

### Added

- [Encrypted secrets](docs/encrypted-secrets.md): `./scripts/maintenance.py
  secrets` keeps the stack's credentials in `secrets.enc.env`, encrypted with
  SOPS and an age or AWS KMS key, and decrypts them in memory for Compose.
  Optional; without the file nothing changes. The BerriAI Inference Stack
  (v0.4.2) keeps secrets in a generated `.env`. SOPS was chosen over Keyorix
  (v0.97.0), which is before 1.0, has no declared support period, and would add
  a server that must run before the stack.
- Services in production and development, including Lens and Open WebUI, read
  their credentials from [mounted files](docs/environment-variables.md#secret-files)
  instead of environment variables, so `docker inspect` and services that read
  the Docker API no longer see them, and `doctor` checks this. It follows
  Docker's Compose secrets documentation and OWASP's Secrets Management Cheat
  Sheet. After changing one of these credentials, recreate its services with
  `--force-recreate`. Before upgrading, run `doctor`: it names credential lines
  missing from `.env` or `.env.optional`, which must exist even if empty. The
  optional `bge-m3` and `agents` development profiles still use environment
  variables.

### Changed

- <span class="profile profile-openwebui">openwebui</span> LiteLLM is the only
  place that decides [who may use which model](docs/open-webui.md#give-people-models).
  Open WebUI's own model permissions no longer apply: after upgrading, everyone
  sees every model the shared key allows, and every custom **Workspace** model.
  Before upgrading, limit that key or set models on people's LiteLLM customer
  records.
- <span class="profile profile-lens">lens</span> ClickHouse 26.11 hides the
  shell from itself at startup, which would fail the `lens-clickhouse` health
  check and keep Lens from starting. The isolation stays on, with read-only
  access to what the check needs (`lens/clickhouse/config.d/isolation.xml`).
- Prometheus gets the master key as a Compose secret, so the plaintext file
  `litellm/secrets/litellm-master-key` is no longer needed. `doctor` and `up`
  warn while it exists: delete it after upgrading, unless you may roll back to an
  older release, which needs it. After changing `LITELLM_MASTER_KEY`, recreate
  `prometheus-secrets-init` and `prometheus` with `--force-recreate`.
- The guides no longer name GPU models or assume a GPU size. How to choose one is
  now in [GPU recommendations](docs/hardware-sizing.md#gpu-recommendations) and,
  for BGE-M3, in [GPU sizing](docs/dev/bge-m3-on-host.md#gpu-sizing).
- The deployment guides cover Linux hosts only: Docker Engine instead of Docker
  Desktop, and `getent` for name checks. The profile combination results now
  say that they come from a development workstation.
- With [token forwarding](docs/open-webui.md#forward-each-persons-entra-token),
  people no longer need a key of their own: without one, LiteLLM applies the
  models, budget, and rate limits of their team as set in LiteLLM. People with
  neither are refused, and claims in the token grant nothing, including
  LiteLLM's default administrator scope. Teams and their members are managed in
  LiteLLM rather than taken from Entra groups, unlike LiteLLM's Open WebUI for
  Organizations guide; the BerriAI Inference Stack has no Open WebUI. Because
  Open WebUI shares one model list between all users,
  `openwebui/per_user_models.py` corrects it at start-up and stops the container
  if a new image no longer matches.
- People that Entra sign-in or token forwarding adds to LiteLLM start without
  models, also on LiteLLM's built-in Chat page, and so do teams that group sync
  creates. People and teams that already exist with an empty model list can use
  every model: set their models after upgrading.

## [v0.14.1] - 2026-12-26

### Fixed

- `./scripts/maintenance.py release tag` copies the Git objects into the
  temporary clone it checks instead of hard-linking them to the operator's
  repository. With hard links, the documentation build in Docker could stop
  with `loose object ... is corrupt` although the repository was sound.

## [v0.14.0] - 2026-12-26

### Added

- Open WebUI can forward each signed-in person's Entra access token to the
  production gateway instead of the shared key, and LiteLLM uses the
  virtual key mapped to the person's email, with that key's models, budget, and
  rate limits. People without a mapped key are refused. Off until
  `OPENWEBUI_LITELLM_API_CLIENT_ID` is set, and it needs a LiteLLM Enterprise
  licence (`LITELLM_LICENSE`). The gateway always checks the token's issuer and
  audience and refuses to start with malformed settings. The licence can be
  added last: until then tokens are refused and virtual keys keep working. This combines
  LiteLLM's Open WebUI for Organizations guide with its JWT to virtual key
  mapping; the BerriAI Inference Stack has no Open WebUI. Access is per person
  rather than by Entra group. See
  [Forward each person's Entra token](docs/open-webui.md#forward-each-persons-entra-token).
- Programmers can sign in to the production gateway's own pages with Entra, once
  the `LITELLM_MICROSOFT_*` values are set. They see their keys and spend, and
  only administrators create keys: new people get the role
  `internal_user_viewer`, and Traefik refuses `lite login` (`/sso/cli`) on the
  production host, whether or not sign-in is on. This is LiteLLM's standard
  sign-in; the BerriAI Inference Stack documents none. Chosen over
  self-service keys and command-line sign-in. See
  [Microsoft Entra SSO](docs/entra-sso-and-scim.md#what-programmers-can-do).
- [Claude Code managed settings](docs/claude-code-managed-settings.md):
  `tools/claude_code_managed_settings.py`, a standalone Python script, creates
  a `managed-settings.json` that holds Claude Code to the gateway and the
  enabled Claude routers, and holds no key. With `--folder`, it adds the
  command that fetches a project folder's own key to that folder's
  `.claude/settings.local.json`, on Windows from KeePass through KPScript.
  Without `--output`, managed settings go to the system's own path. The file
  also blocks reading secrets and bypassing permissions, asks before hard to
  undo commands, and keeps transcripts for 14 days; `--strict` allows only
  administrator-approved hooks, MCP servers, and plugins. It registers the
  gateway's LiteLLM plugin marketplace, or another with `--marketplace`. These follow Claude
  Code's administrator guide and OWASP's AI Agent Security Cheat Sheet.
  The BerriAI Inference Stack documents no
  Claude Code setup, so the settings follow Claude Code's managed-settings and
  LLM gateway rollout documentation. It is a separate script rather than a
  `maintenance.py` command because it configures client machines, not the stack.
- [Claude Code in VS Code](docs/claude-code-vscode.md): connect the Claude
  Code extension to the gateway with a virtual key per project folder, kept
  in that folder's git-ignored `.claude/settings.local.json`, and map
  `claude-router`, `claude-router-high-complexity`, and
  `claude-router-max-complexity` to the Haiku, Sonnet, and Opus entries of
  the model picker. The BerriAI Inference Stack (v0.4.2) has no Claude Code
  setup; the mapping follows Claude Code's model-configuration and LLM
  gateway documentation rather than gateway-side `claude-*` aliases, which
  LiteLLM's documentation warns against. A demo film for it is listed in
  [Demo videos](docs/demo-videos.md).
- <span class="profile profile-prod">prod</span> Optional single sign-on with Microsoft Entra ID for
  [Open WebUI](docs/open-webui.md#single-sign-on-with-microsoft-entra-id).
  Set `OPENWEBUI_MICROSOFT_CLIENT_ID`, `OPENWEBUI_MICROSOFT_CLIENT_SECRET`, and
  `OPENWEBUI_MICROSOFT_TENANT_ID` in `.env.optional` to turn it on; empty, the
  profile keeps password sign-in only. New accounts still wait as `pending`.
  Switches in `.env.optional` turn on account creation, linking by email,
  and role and group sync from Entra; all are off by default. The redirect
  URI, the `offline_access` scope, and Compose-owned OAuth settings are
  fixed, and `openwebui-preflight` refuses incomplete or malformed values and
  the personal Microsoft accounts tenant. In the egress policy's `allowlist`
  mode, add `login.microsoftonline.com` as a destination.

### Changed

- Production LiteLLM, and the `bge-m3-download` job, move from `v1.108.9` to
  the `v1.108.35` LTS patch release, still pinned by digest. From 1.108.32,
  exact response cache entries are kept per caller, and from 1.108.33 MCP OAuth
  and OpenAPI tools reach internal addresses only when allowlisted; the stack's
  Xberg MCP server uses neither.
- Development LiteLLM moves from `v1.114.0-dev.2` to `v1.116.0-rc.1`, still
  pinned by digest. It takes the release candidate rather than the newest
  nightly, `v1.116.0-dev.1`, because only the candidate has the upstream fix for
  Claude Code requests on `/v1/messages`: with a masking guardrail,
  `v1.114.0-dev.2` also sent the last system block unmasked and dropped Claude
  Code's billing header. Production's `v1.108.9` did not have this bug.
- `upgrade check` runs the candidate's validator with unbuffered output. The
  success line could stay in Python's buffer, so a compatible image failed
  with a timeout on the production config.
- The versioned documentation site builds `dev` and only the newest five
  releases. `./scripts/maintenance.py docs site`, `versions`, and
  `serve --all-versions` take `--releases N` (`0` builds every release), and
  GitHub Actions, GitLab CI, `scripts/ci/docs.sh`, and the `docs` profile
  image read `DOCS_RELEASES`. See
  [How many releases are built](docs/documentation-site.md#how-many-releases-are-built).

## [v0.13.0] - 2026-12-15

### Added

- <span class="profile profile-dev">dev</span> Optional `agents` profile with an example A2A agent,
  `weather-agent`, behind `litellm-dev`'s agent gateway. Callers reach it only
  through the gateway with their own key. The agent calls models with its own
  key and copies the caller's trace ID and email header, so on the `/a2a`
  route both spend log rows record the same person and trace. The guide
  records what `v1.114.0-dev.2` does on each route: the model route drops
  the trace and the person, and a key with no agent list can call every
  agent. See [Agents](docs/dev/agents.md) and register entry `D2P-024`.
- <span class="profile profile-dev">dev</span> The `agent-pii-exempt` policy: every user request is still masked,
  but calls into `weather-agent` and the agent's own model calls are not.
  The agent's calls match by the `agent-pii-exempt` tag together with its
  exact key alias, because LiteLLM lets callers set request tags; a contract
  rejects a tag-only or wildcard exemption.
- <span class="profile profile-dev">dev</span> An Open WebUI Pipe function, `agents/openwebui/a2a_agents_pipe.py`,
  that offers each configured agent as a model and calls it on the `/a2a`
  route as the signed-in user, so the spend log ties the agent's model calls
  to that person. The new [Add an agent](docs/dev/add-an-agent.md) guide
  covers adding any agent and offering it in Open WebUI.
- `./scripts/maintenance.py generate image-registers` rewrites the image tags
  in the licence register and the version table from the pins, and the
  `dependabot-registers.yml` workflow runs it on Dependabot image pull
  requests and pushes the update, so they no longer fail validation for a
  moved tag. See
  [Dependabot image updates](docs/development-workflow.md#dependabot-image-updates).

### Changed

- The Open WebUI `user_header_mappings` moved from `config.prod.yaml` to
  `config.base.yaml`, so `litellm-dev` records the forwarded user too.
  Traefik already strips those headers on every public host.
- The documentation site's hero diagrams no longer hide connectors: the
  gateway header was drawn over the arrows that enter the gateway. A test now
  fails when a component covers a connector. The dev hero also shows the
  optional A2A agents.

## [v0.12.0] - 2026-12-13

### Added

- [Microsoft Entra SSO and group sync](docs/entra-sso-and-scim.md), a guide
  for deployments with a LiteLLM Enterprise licence on a host reachable only
  over VPN: Entra sign-in to the admin UI, and LiteLLM users and teams kept in
  step with Entra groups through SCIM, delivered by the Microsoft Entra
  on-premises provisioning agent so nothing is opened to the internet. It
  covers existing users at the switch, what each Entra change does in LiteLLM,
  why teams do not limit Open WebUI, and the settings `litellm-prod` would
  need. The stack does not configure SSO or SCIM itself.

- **Stack health**, a new Grafana home dashboard (`stack-health`): request
  rate, provider error rate, latency, services down, error and fatal log
  counts, the firing and pending alerts, error lines per service (each linked
  to its logs in Explore), and a table of which dashboard answers which
  question. Grafana opens it first
  (`GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH`), so a first look no longer
  starts in a detailed dashboard. See
  [Stack health home dashboard](docs/observability.md#stack-health-home-dashboard).
- Alerts on container logs in Loki (`grafana/alerting/stack-logs.yml`), so an
  error that only reaches a log is no longer missed: **Service is logging
  errors** (more than four `ERROR`-level lines in 10 minutes, sustained for 5
  minutes) and **Service logged a critical or fatal error**, both warnings.
  A new critical alert, **Production provider error rate is high**, fires
  when more than 5% of `litellm-prod`'s provider calls fail for 10 minutes and
  notifies Teams. Two known-benign line types (the egress proxy's health-probe
  lines and cAdvisor's glog INFO lines) are excluded and stay in Loki; fixing
  them at the source is listed under
  [Planned improvements](docs/observability.md#planned-improvements). The
  contracts require the new rules and the home dashboard, and
  `upgrade verify --only observability` checks that Grafana's home page is
  Stack health and that the new rules evaluate. See
  [Alerting](docs/observability.md#alerting).
  - Approach: the BerriAI Inference Stack (v0.4.2) collects no logs in Loki
    and provisions no alert rules, so this follows best practice instead:
    Grafana's [dashboard best practices](https://grafana.com/docs/grafana/latest/dashboards/build-dashboards/best-practices/)
    (an overview first, with drill-down links), the
    [Loki alerting guide](https://grafana.com/docs/loki/latest/alert/)
    (alert on log patterns that have no metric), and the
    [Google SRE book, chapter 6](https://sre.google/sre-book/monitoring-distributed-systems/)
    (page on symptoms, keep alerts actionable). The rules are Grafana-managed,
    like every other rule in `grafana/alerting/`, rather than Loki ruler rules,
    so there stays one place where rules are defined and evaluated.
- Stack health is split into **User health** (gateway traffic, errors,
  latency, and the services users depend on), **Admin health** (services
  down, log errors, alerts, and the monitoring services), and a collapsed
  **Log details** section. Service-status tiles show each long-running
  Compose service as Healthy, Running, Unhealthy, or Not deployed, from
  cAdvisor's container metrics and the existing scrapes and probes; the
  contracts fail when a long-running service is missing from the tiles.
  The "Where to look next" table links the host dashboard (Node Exporter
  Full).
  - Approach: the BerriAI Inference Stack (v0.4.2) shows no per-service
    status, so this uses cAdvisor's standard `container_last_seen` and
    `container_health_state` metrics rather than a new exporter.

- A colour theme menu in the documentation site's header, beside the light
  and dark toggle, while `docs-site/branding.toml` holds no brand or only the
  Foo-Bar placeholders. Readers pick any colour preset; the menu starts on `theme` and remembers the choice in the
  browser. A real company name or brand directory keeps its one theme and
  shows no menu. Every version a build makes gets the menu, older releases
  included. The BerriAI Inference Stack has no docs site or themes, so there
  was nothing to compare. See
  [Theme switcher](docs/documentation-site.md#theme-switcher).

- Eight colour presets for the documentation site: `sky`, `teal`, `lime`,
  `amber`, `rose`, `fuchsia`, `violet`, and `graphite`. Each sets the header, accent, and link colours for light and
  dark mode, with links at WCAG AA contrast or better. A real brand selects
  one with `theme` in `docs-site/branding.toml`; an unbranded site lists them
  in its theme menu. `graphite` underlines its grey links. See
  [Branding and themes](docs/documentation-site.md#branding-and-themes).

- `./scripts/maintenance.py docs theme-check [CSS...]` judges the colours a
  reader sees in light and dark mode against WCAG minimums (4.5:1 for links,
  body text, and header text; 3:1 for the accent): every preset, and the
  brand's `theme.css` on its preset, or the stylesheets given. The unit tests
  run it over every preset. See
  [Check colour contrast](docs/documentation-site.md#check-colour-contrast).

- An agent guide,
  [Match the documentation site to company colours](docs/company-colours.md):
  what to ask the user for, the brand directory and `branding.toml`, which
  preset to start from, which Material variable paints what, a `theme.css`
  template, and fixing `theme-check` failures by adjusting shades.

### Changed

- Open WebUI's spend per person is now its own Grafana dashboard, **Open
  WebUI Spend per Person** (`openwebui-spend`, last 7 days by default), in the
  **Open WebUI** folder, instead of a row at the bottom of the **Open WebUI**
  dashboard. The panels and queries are unchanged; the two dashboards link to
  each other. See
  [Observability](docs/observability.md#optional-open-webui-profile).

- cAdvisor reads Docker metadata through `alloy-docker-proxy`
  (`--docker=tcp://alloy-docker-proxy:2375`, and the containerd socket from
  the host root mount), so its metrics carry each container's Compose service
  and health state on Docker Desktop as well. The proxy now allows the
  read-only `/info` endpoint (`INFO=1`); it still refuses writes (`POST=0`).

- The feature-request steps now say what to do when the BerriAI Inference
  Stack has no such capability: research the current best practice from
  primary sources (upstream documentation, OWASP, CIS, SRE guidance), cite
  them when asking which approach to implement, and record them with the
  decision. See [Feature requests](docs/reference-inference-stack.md#feature-requests)
  and `AGENTS.md`.

- Every feature request now gets a best-practice check from primary sources
  after the reference-stack comparison, not only when the BerriAI Inference
  Stack lacks the capability; the requester then chooses between the
  reference approach and the best practice. See
  [Feature requests](docs/reference-inference-stack.md#feature-requests).
- `AGENTS.md` lets a Claude Code session use the `opusplan` model setting
  where an instruction calls for Claude Opus 5.5. The gateway's model names
  are unchanged.

### Fixed

- The documentation site's home and Dev environment banners, their request-path
  diagrams, and the local and deployment announcement banners now follow the
  reader's theme. In light mode the hero band and diagram are light; the
  glows, grid, buttons, and highlights take the chosen preset's accent and
  header colours; and the `contrast` theme drops the hero's glows and
  textures. The dev banner keeps its warning amber in every theme.

## [v0.11.0] - 2026-12-12

### Added

- `./scripts/maintenance.py upgrade verify --only xberg-access` checks the
  production gateway's `/xberg/mcp` route end to end: a key with the `xberg`
  MCP grant can call every Xberg tool and a key without it is refused, Open
  WebUI's identity headers are stripped at Traefik and attributed on the
  internal network, and, with `VERIFY_CHAT_MODEL`, a chat calls an Xberg
  tool. It creates two short-lived keys and deletes them. It tests this
  stack's own Open WebUI wiring, so it was not compared with the BerriAI
  Inference Stack. See
  [What the regression suite checks](docs/upgrades-and-rollback.md#what-the-regression-suite-checks).

- Branding and colour themes for the documentation site, set in the committed
  `docs-site/branding.toml` (`company_name`, `assets_dir`, `theme`). The site
  and its pages say `<name> AI Gateway` instead of **Sovereign LLM Gateway**
  and take their logo, dark logo, and favicon from the brand directory;
  `theme` picks a preset (`slate`, the default, `indigo`, `emerald`, or
  `contrast`), and an optional `theme.css` in the brand directory overrides
  any style on top of it. Every build reads that one file, GitHub and GitLab
  Pages, `docs serve`, and the `docs` image (`litellm-stack-docs:0.2.1`), so
  the published pages and the image always look the same; `.env` and
  `DOCS_THEME` no longer brand the site, and `doctor` warns when
  `BRAND_COMPANY_NAME` or `BRAND_ASSETS_DIR` in `.env` differ from it. The
  committed file was chosen over CI repository variables beside `.env`, which
  leave two settings to drift apart. Branding applies to every version a
  build makes, older releases included. The BerriAI Inference
  Stack (v0.4.0) has no documentation site, themes, or branding settings, so
  there was no reference approach to follow. Build-time branding of every
  version was chosen over branding only `dev`, which would change the name
  when switching versions, and over mounting the brand directory into the
  running container, which cannot change the site name in the built pages.
  See [Branding and themes](docs/documentation-site.md#branding-and-themes).

- A **Spend per person** row on Grafana's **Open WebUI** dashboard: total
  spend, people, requests, and average spend for requests that name a person,
  the top ten people's spend over time, and a table of each person's spend,
  requests, tokens, and last request. It reads `end_user` (the signed-in
  user's email) from `LiteLLM_SpendLogs` on the existing **LiteLLM PG (prod)**
  data source, so Open WebUI users need no LiteLLM account. The BerriAI
  Inference Stack (v0.4.2) forwards no end user and has no such view. The
  spend logs were chosen over LiteLLM's Prometheus `end_user` label, which
  needs a gateway change, adds a series per person and model, and would keep
  emails in Prometheus. See [Open WebUI](docs/open-webui.md#user-forwarding).

- `./scripts/maintenance.py docs serve --all-versions` previews the whole
  versioned site locally, as CI builds it: every published release plus the
  working tree as `dev`, with a working version selector. Edits rebuild
  `dev`; reload the page to see them. Plain `docs serve` keeps its
  single-version live preview. A flag on `serve` was chosen over a
  `site --serve` option or documentation only, because it shows uncommitted
  changes. It changes only this repository's documentation tooling, not the
  stack, so it was not compared with the BerriAI Inference Stack. See
  [Preview and build locally](docs/documentation-site.md#preview-and-build-locally).

- A hero banner on the [Dev environment](docs/dev/README.md) overview, like
  the home page's, that pictures the development gateway: the
  `eu-data-protection` masking policy on every request, the Claude router and
  optional Strands Decider, the capability modules, and the Qdrant, pgvector,
  and optional BGE-M3 services. Each component links to its guide. Both
  heroes put the clients on top, the stack as one block, and the services
  outside it (the region-locked models, and on dev the pii-assist model
  server and Strands Decider; on prod the public web) in their own column,
  with no crossing connectors on dev and two on prod. The home page hero now
  shows production only: no PII masking path, Presidio, Strands Decider, or
  BGE-M3.

- Profile badges on every documentation page: a line of badges under each
  title says which Compose profiles the page applies to (`prod`, `dev`, or an
  optional profile such as `lens`, `openwebui`, or `bge-m3`), and sections,
  bullets, and table rows that apply to fewer or other profiles carry their
  own badge. The site shows them as coloured pills; GitHub, GitLab, and
  **Copy for LLM** show plain words. Badges sit on their own line, never in a
  heading, so no link anchor changes. Unit tests check that every page has a
  badge line, that badges use known labels in a fixed order, and that reader
  versions keep their page's badges. Why this approach: the BerriAI Inference
  Stack (v0.4.2, commit `7fe86fc`) has no `prod`/`dev` profile split, so it
  offers none; inline HTML badges need no third-party images, which the site
  does not load. See
  [Profile badges](docs/documentation-site.md#profile-badges).

### Changed

- The optional `docs` profile serves the whole versioned site, the same as
  `docs serve --all-versions`: every published release, `latest`, and the
  checked-out tree as `dev`, with the version selector. The image
  (`litellm-stack-docs:0.2.0`) builds every version in its build stage with
  `docs site --working-tree`, reading the releases from the Git history that
  Compose passes as a read-only build context (`STACK_GIT_DIR`, default
  `.git`), and serves the result with the same standard-library server
  (`docs serve --site`) instead of `zensical serve`. Build it from a full
  clone with its tags; in a git worktree, set `STACK_GIT_DIR`. The image-scan
  CI jobs now fetch the full history. Building in the image was chosen over a
  host-side build step so that `up --build docs` stays one command, and the
  same server over nginx so that local and deployed behaviour match. The
  BerriAI Inference Stack (v0.4.2) serves no documentation site, so there was
  no reference approach. See
  [Serve the site from the stack](docs/documentation-site.md#serve-the-site-from-the-stack).

- The **Dev environment** tab is grouped into an Overview and three sections:
  Set up ([Start the dev profile](docs/dev/start.md), dev environment
  variables, [Dev host budget](docs/dev/host-budget.md),
  [Back up the dev databases](docs/dev/backups.md)), Capabilities
  ([Dev architecture](docs/dev/architecture.md), the PII masking policy,
  retrieval and caching, on-host BGE-M3), and Reference (dev diagrams, the
  promotion register). The long overview page was split into those pages, and
  the start page uses content tabs for its either/or choices.

- The documentation now describes the production deployment only. Everything
  that applies just to the development gateway (`dev` profile) and its
  sub-profiles moved out of the production guides into a separate
  **Dev environment** tab, entered from [Dev environment](docs/dev/README.md):
  dev architecture and capability modules, starting the dev profile and its
  profile combinations, the dev host budget, dev environment variables,
  retrieval and caching (BGE-M3 embeddings, semantic tool filtering, the
  semantic cache, pgvector, and Xberg auto-indexing), the development PII
  masking policy, the dev diagrams, and the promotion register. The on-host
  BGE-M3 guide moved to `docs/dev/bge-m3-on-host.md`. The component-version
  and licence registers still list every pin, because the contracts check
  them. Why this approach: the BerriAI Inference Stack has no `prod`/`dev`
  split to follow, and separate pages keep the split the same on GitHub,
  GitLab, the site, and for agents. See
  [Dev environment pages](docs/documentation-site.md#dev-environment-pages).
- The guides are split into modules, each with one job, so a link can point
  at the exact step or fact:
  - [Upgrades and rollback](docs/upgrades-and-rollback.md) has numbered steps
    (check the candidate, capture a rollback point, upgrade and verify) and a
    rollback section, instead of one unbroken page.
  - [Backup and restore](docs/backup-and-restore.md) has sections for taking,
    scheduling, and restoring a backup, what a backup contains, and what it
    leaves out; its reader version has the same headings.
  - The new [Claude routers](docs/claude-routers.md) guide brings together the
    router sections from the data sovereignty guide and the Strands Decider
    sections that sat under Xberg in the search guide.
  - The new [Xberg egress policy](docs/xberg-egress-policy.md) guide holds the
    modes, deny lists, and policy commands that were in the search guide.
  - In the Open WebUI guide, "Settings owned by the database" moved from
    "Uploaded files" to "Operate Open WebUI".
  - The search guide's BGE-M3 section and the upgrade guide's list of
    maintenance commands now link to the guides that own those facts instead
    of repeating them.

- `./scripts/maintenance.py` groups its commands by area as `GROUP ACTION`,
  so `help` lists about 15 entries instead of 32 names. Lifecycle commands
  (`up`, `stop`, `down`, `status`, `doctor`, `env`) and `lens`, `docs`,
  `release`, `coding-router-compare`, and `migrate-layout` stay at the top
  level:
  - `db backup|restore`;
  - `upgrade check|prepare|preflight|verify|rollback` (`preflight` was
    `pre-upgrade`);
  - `security scan|sbom|schedule|run-scheduler`;
  - `xberg policy render|check|apply` (was `xberg-allowlist`) and
    `xberg denylist update|status`;
  - `check game-day|gateway-modules|pgvector|semantic-cache`;
  - `generate dashboards|gpu-ca-bundle`;
  - `env` (was `stack-env`).

  `GROUP --help` and `help GROUP` list a group's actions. Every earlier name
  (`backup`, `upgrade-check`, `post-upgrade`, `security-scan`, `sbom`,
  `xberg-allowlist`, `stack-env`, and the rest) still runs the same command
  with the same options, so installed systemd timers, CI jobs, the old
  `scripts/<name>.py` paths, and runbooks in released bundles keep working;
  help no longer lists them. A newly installed image-security timer, the
  guides, diagrams, CI jobs, and messages use the grouped names; an installed
  timer needs no reinstall. Why this approach: the BerriAI Inference Stack
  (v0.4.2, commit `7fe86fc`) has no maintenance CLI to follow, only
  `install.sh docker|kubernetes`, and keeping the old names as aliases avoids
  breaking callers outside this repository. See
  [Maintenance runtime](docs/maintenance-runtime.md).

### Fixed

- `./scripts/maintenance.py security-scheduler --help` printed the scan's help,
  then generated SBOMs and waited for the nightly run instead of exiting. The
  scheduler now parses its own options first, so `--help` and a mistyped
  option end before any job runs.
- The scheduled SBOM job ignored the scheduler's `--services` and `--project`
  options and always covered the default project. Both jobs now get the same
  scope and project; `--enforce` still applies to the scan only.
- `--help` (or `-h`) on the built-in commands `doctor`, `up`, `stop`, `down`,
  `status`, `stack-env`, `pre-upgrade`, `xberg-allowlist`, `xberg-denylist`,
  and `migrate-layout` failed with a usage error, and `up --help` ran `doctor`
  first. Each now prints its own help and exits without running anything.
- The [Open WebUI tools](docs/open-webui.md#tools) guide said the gateway
  records each Xberg tool call against the signed-in user like a chat request.
  LiteLLM v1.108.9 records the forwarded email as the call's `end_user` but
  applies the `X-OpenWebUI-User-Id` mapping to model requests only, so `user`
  stays empty on `call_mcp_tool` rows. The guide, the `compose.optional.yml`
  comment, and the Open WebUI diagram notes now say so, and the guide notes
  that `detect_mime_type` always fails because Xberg refuses local paths on
  its MCP HTTP transport.

## [v0.10.0] - 2026-12-09

### Added

- [Open WebUI](docs/open-webui.md) as the optional `openwebui` profile
  (`ghcr.io/open-webui/open-webui:v0.13.5`, pinned by digest) at
  `OPENWEBUI_HOST`. It chats through the production gateway on the internal
  network with its own virtual key, and forwards each signed-in user:
  `user_header_mappings` in `litellm/config.prod.yaml` records
  `X-OpenWebUI-User-Id` as the request's LiteLLM user and
  `X-OpenWebUI-User-Email` as its customer, so spend, customer budgets, and
  logs name the person rather than the shared key.
  - Accounts, chats, and settings live in a new `openwebui` database and role
    in the shared PostgreSQL, created by the one-shot `openwebui-db-init`;
    uploads and the vector index live in the `openwebui-data` volume.
    `./scripts/maintenance.py backup` dumps that database whenever it exists
    (recording it as not deployed on hosts that never ran Open WebUI), and
    `restore` restores it as the `openwebui` role and refuses while
    `openwebui` runs. The volume is not copied; the guide gives its backup
    commands. The reference stack has no Open WebUI to back up.
  - `openwebui-preflight` refuses to start without the secrets, a dedicated
    `sk-` virtual key (not the master key), and a first administrator, whom
    Open WebUI creates on its first start so nobody can claim the instance by
    signing up first. Open WebUI then turns sign-up off; administrators turn
    it back on, and new accounts wait as `pending` until approved.
  - `OFFLINE_MODE` keeps it from downloading models or checking for updates;
    the image bundles its embedding and speech-to-text models. Ollama,
    community sharing, and telemetry are off. Prometheus probes it as job
    `openwebui`, and the **Open WebUI is not ready** alert covers it.
  - Why this approach: the BerriAI Inference Stack (v0.4.2) has no Open WebUI
    and forwards no end-user identity. The forwarding follows LiteLLM's own
    Open WebUI tutorial; the Traefik header strip below is this stack's
    addition. The image is under the Open WebUI License, which forbids
    removing its branding above 50 users.
  - Branding: Open WebUI shows `BRAND_COMPANY_NAME` as
    `<name> AI Chat (Open WebUI)` through its own `WEBUI_NAME` setting. Its
    logo, favicon, and splash stay Open WebUI's, because its licence forbids
    replacing them above 50 users and this stack is sized for about 200. A
    contract rejects mounts over Open WebUI's built-in images and
    `CUSTOM_NAME`, which downloads branding from `api.openwebui.com`.
  - Tools for every approved user: web search on the stack's SearXNG, and
    the Xberg extraction MCP server through `litellm-prod`'s `/xberg/mcp` with
    Open WebUI's key, which now needs `object_permission.mcp_servers:
    ["xberg"]`. Open WebUI forwards the user on tool calls too. Web search
    calls SearXNG directly, because Open WebUI's search client cannot use
    LiteLLM's `/v1/search`; those queries are not logged or attributed by
    LiteLLM. In Native function calling the model also gets Open WebUI's
    `fetch_url` and reads whole result pages; those fetches, `#` URLs, and
    **Attach Webpage** go through Xberg's egress proxy (`HTTPS_PROXY`), so
    the same Squid rules and deny lists apply. Open WebUI's own
    private-address check is off (`ENABLE_LOCAL_WEB_FETCH`) because it also
    refused the proxy, and `WEB_FETCH_FILTER_LIST` refuses every `NO_PROXY`
    stack service as a page. The reference stack has no search or MCP tools.
    Contracts keep the SearXNG URL internal, page fetches on the proxy with
    every `NO_PROXY` host blocked, and every seeded tool server
    behind `litellm-prod` with a bearer key; the preflight limits the key to
    characters safe in the tool-server JSON. Open WebUI keeps these settings
    in its database after the first start, so the guide covers changing and
    rotating them in the Admin Panel.
  - Uploaded files are extracted by Xberg: the new `openwebui-xberg` service
    runs `xberg serve` (same pinned image, SSRF policy file, sandbox resolver,
    and egress proxy as `xberg`) on the internal `xberg-sandbox` network,
    which Open WebUI now joins, and Open WebUI's `external` content
    extraction engine calls its `PUT /process`. Xberg's API has no
    authentication, so the sandbox network is its boundary; uploads skip
    LiteLLM. CORS allows no browser origin. Contracts keep the extractor on
    the sandbox network only, read-only, on the sandbox resolver and proxy,
    with the same policy file and image as `xberg`. Sizing for the profile
    rises by 1 GB and 1 CPU.
  - OpenTelemetry: Open WebUI sends metrics and spans to Alloy. Alloy
    remote-writes its metrics to Prometheus (`job="open-webui"`; Prometheus
    now runs with `--web.enable-remote-write-receiver`) and writes only its
    inbound server spans to Loki, because its client spans are named by
    full URL, search queries included. Grafana shows them in a new
    **Open WebUI** folder with an **Open WebUI** dashboard; the **Open WebUI
    is not ready** alert moved there too, into `grafana/alerting/openwebui.yml`.
    The folder contract now allows exactly the LiteLLM and Open WebUI folders.

### Changed

- The `eu-data-protection` PII masking policy and its attachments are
  development-only: the new `pii-policy` capability
  (`litellm/modules/capabilities/pii-policy.yaml`, register entry
  `D2P-023`) includes the policy, and only `config.dev.yaml` lists it.
  **Production no longer masks personal data:** `litellm-prod`, and so Open
  WebUI, sends prompts to the providers unmasked unless a request names the
  guardrails. Both gateways still define `pii-assist`, `presidio-pii`, and
  `pii-restore`. Promote the capability to mask production again.
  `upgrade-check` now requires the policy in dev and rejects it in prod, and
  `upgrade-verify` expects dev to resolve the three guardrails and prod none,
  comparing them as a set because LiteLLM returns them sorted.
- Development LiteLLM follows the nightly channel from `v1.111.0-dev.4` to
  `v1.114.0-dev.2`, still pinned by digest. It passes the upgrade
  compatibility check; the Presidio language shim and reversible PII masking
  both install on it, and the Lens adapter is still included.
- The docs home page hero is an animated diagram of a request's path: API
  clients or the optional Open WebUI, through Traefik, PII masking, and the
  Claude router to a region-locked model and back, with telemetry flowing
  to Grafana. Under reduced motion it is a still diagram. Hovering or
  focusing a component highlights its links and shows a card with its role,
  profile, and port, linking to its guide; it is inline SVG and CSS only, so
  the docs site's Content-Security-Policy is unchanged. The diagram is drawn
  at its own size or larger at every width so its text stays sharp: beside
  the text on wide screens, under it on tablets, and in a sideways scroller
  on phones.
- The Claude routers classify with Strands Decider v2 E4B
  (`StrandsAgents/strands-decider-E4B-gemma4-v2-2611`) instead of D3-mini.
  It runs only on the remote GPU host, from an image this repository builds
  (`gpu-host/decider/`): a base image pinned by digest, a hash-locked
  `strands-decider[cuda]==0.4.0`, non-root and read-only, with the weights
  downloaded once at the operator's pinned `DECIDER_MODEL_REVISION` and
  served offline. The `strands-decider` server has no authentication, so the
  host's TLS proxy publishes only `POST /v1/systemone` and `GET /health` and
  requires the bearer key. The gateways call it as the `strands-decider` model
  (`strands_decider/strands-decider-E4B-gemma4-v2-2611`, LiteLLM's own
  provider) over HTTPS only; `CLAUDE_ROUTER_CLASSIFIER` takes
  `strands-decider` or `heuristic`. The code, the fine-tuned weights, and the
  Gemma 4 base are Apache-2.0. Strands recommends a 40 GB GPU for E4B; the
  GPU host has 48 GB. Not yet run on a GPU: no NVIDIA GPU was available and
  huggingface.co was unreachable when this was written.
  - Upgrade: rename `D3_DECISION_API_BASE` and `D3_DECISION_API_KEY` in
    `.env` to `STRANDS_DECIDER_API_BASE` and `STRANDS_DECIDER_API_KEY`, and
    redeploy the GPU host with `gpu-host/deploy.py`. A leftover
    `D3_DECISION_API_BASE` or `CLAUDE_ROUTER_CLASSIFIER=d3-mini` stops the
    gateway with a message naming the new settings.
  - `coding-router-compare` takes `--decider NAME=MODEL@URL` instead of
    `--d3`, reads `STRANDS_DECIDER_API_KEY`, trusts `GPU_HOST_CA_BUNDLE` (or
    `--ca-bundle`), and reports `decider_answered`.
  - Why this approach: the BerriAI Inference Stack has no complexity
    classifier model. The classifier no longer runs on the vLLM OpenAI image,
    and Strands publishes no container image, so the stack builds its own
    from Strands' reference server (`strands-decider serve`).
- BGE-M3 moved from the GPU host to the stack host, as the optional
  [`bge-m3` profile](docs/dev/bge-m3-on-host.md) for `litellm-dev`. Text
  Embeddings Inference (the same pinned `cuda-1.9.4` image) serves
  `BAAI/bge-m3` at revision `5617a9f…` on the internal `bge-m3-local`
  network, shared only with `litellm-dev` and Prometheus, with no route out
  of the host; a one-shot `bge-m3-download` fetches the revision with the
  pinned prod LiteLLM image, and the server reads it offline. It needs about
  4 GiB of the host GPU. Prometheus scrapes it as job `bge-m3`, and the
  **On-host BGE-M3 is unavailable** alert covers it.
  - Upgrade: set `BGE_M3_API_BASE=http://bge-m3:8080/v1` and a new random
    `BGE_M3_API_KEY` in `.env`, add `--profile bge-m3` next to `dev`, and
    remove the old `https://…:9443/v1` value; the gateway now accepts only
    the on-host address.

### Removed

- The on-host `d3` profile (`d3-mini-preflight`, `d3-mini-download`,
  `d3-mini` on `vllm/vllm-openai`), its `d3-local` and `d3-download`
  networks, the `d3-mini-models` volume, every `D3_*` variable in
  `.env.optional`, the Prometheus `d3-mini` job, and the **On-host D3-mini is
  unavailable** alert. D3-mini also left the GPU host. Remove the volume with
  `docker volume rm <project>_d3-mini-models` once nothing needs it.
- The optional Langfuse integration. Grafana is the stack's observability UI:
  gateway and Open WebUI spans reach Loki through Alloy, and metrics
  reach Prometheus. The BerriAI reference stack has no Langfuse either. Gone
  are the `langfuse` profile and its services (web, worker, PostgreSQL,
  ClickHouse and its observability setup, Redis, MinIO, and preflight), the
  gateways' `langfuse_otel` callback and the `langfuse_user_attribution`
  pre-call hook, the `LITELLM_LANGFUSE` switch and every `LANGFUSE_*`
  variable, the `LANGFUSE_WEB_HOST` and `LANGFUSE_S3_HOST` routes, the
  Prometheus scrape job and three ClickHouse alerts, the `upgrade-check`
  attribution test, the `upgrade-verify` `langfuse` check, the game-day
  Langfuse drill (drill 3 now isolates Lens), diagram 04, and the
  documentation. `upgrade-verify`'s `observability` check now verifies the
  gateways' span-privacy settings instead. Lens is now the only gateway
  integration.

  Upgrading leaves the old containers and volumes in place. Back up anything
  you still need from them first. Then start the stack with your usual
  profiles plus `--remove-orphans`, which removes the Langfuse containers, and
  delete the volumes:

  ```sh
  docker compose --env-file .env --env-file .env.optional \
    --profile prod --profile dev up -d --remove-orphans
  docker volume ls --filter name=langfuse
  docker volume rm <project>_langfuse-postgres-data <project>_langfuse-clickhouse-data \
    <project>_langfuse-clickhouse-logs <project>_langfuse-minio-data <project>_langfuse-redis-data
  ```

  Delete the `LANGFUSE_*` and `LITELLM_LANGFUSE` values from `.env` and
  `.env.optional`, and the two Langfuse DNS records.

### Fixed

- `./scripts/maintenance.py upgrade-check` no longer fails the region-lock
  check on a correct stack: it accepts the `strands_decider/` models, and it
  ignores Open WebUI's `OPENAI_API_KEY`, which only reaches the gateway.
- The `docs` profile's tab title no longer stays "Waiting for connection".
  `zensical serve` refused its live-reload WebSocket because the browser's
  `Origin` was `DOCS_HOST`; Traefik now rewrites `Origin` to localhost along
  with `Host`, so the handshake succeeds.
- Setting `CLAUDE_ROUTER_CLASSIFIER` (or another shared router setting)
  without any `CLAUDE_ROUTER_*DEFAULT_MODEL` still stops the gateway, but the
  message now says that no Claude router is enabled and how to enable one.

### Security

- Traefik's `websecure` entrypoint now runs `edge-strip-identity-headers`,
  which removes every `X-OpenWebUI-*` user, role, chat, and message header from
  public requests. Without it, any client with a virtual key could make the
  production gateway bill or log a request as another person. A new contract
  fails when a gateway config trusts an identity header (`user_header_mappings`
  or `user_header_name`) that the middleware does not remove. Recreate
  `traefik` and `litellm-prod` when upgrading.

## [v0.9.1] - 2026-12-06

### Security

- The `litellm-presidio-analyzer` image is now `2.2.362-2`: it upgrades
  `certifi` from 2026.2.25, which the upstream
  `mcr.microsoft.com/presidio-analyzer:2.2.362` image ships, to 2026.10.18,
  fixing CVE-2026-144304 (Critical). The v0.9.0 release run failed on this
  finding in its image gate, so v0.9.0 has no GitHub release.
  - The upgrade is pinned by version and hash in the new
    `presidio/python-pins.txt`, which `presidio/Dockerfile` installs after the
    spaCy pipelines. Remove the entry once a pinned upstream image ships
    certifi 2026.10.18 or later.
  - Why not an exception: the stack builds this image itself, so it can ship
    the fix now instead of excepting a fixable Critical finding. The
    analyzer's `GHSA-6q48-6c7w-9gw2` certifi exception in
    `security/exceptions.toml` no longer matches anything and is removed; the
    upstream `presidio-anonymizer` image keeps its entry.

## [v0.9.0] - 2026-12-06

### Added

- [Demo videos](docs/demo-videos.md): how to make the stack's explainer films
  with Claude Code's `/motion` command, one subagent per film, with the
  series' settings and each film's sources, then export them and stitch them
  into one reel in which every film opens with a card showing its name. The
  reference stack has no demo-video tooling; the stitch script stays in the
  guide rather than becoming a maintenance subcommand, by choice.
- The documentation site plays the five demo films: all of them on
  [Demo videos](docs/demo-videos.md), and each one at the top of the README,
  [Presidio guardrails](docs/presidio-guardrails.md), or its section of
  [Search, extraction, and caching](docs/search-extraction-and-caching.md).
  Web-sized copies (about 3 MB each) and poster frames live in
  `docs/assets/videos/`, which the site build and the `docs` image now
  publish.

### Fixed

- `./scripts/maintenance.py release tag` runs `scripts/ci/validate.sh` in its
  temporary clone of the commit, like the documentation build, instead of in
  the checkout. `validate.sh` used a local `.env` when one existed, so a stale
  one (for example without `DATA_SOVEREIGNTY_REGION`) failed the release
  checks on a commit that CI passed.

## [v0.8.0] - 2026-12-04

### Changed

- **Breaking:** `coding-router` is now `claude-router`, and every
  `CODING_ROUTER_*` setting is now `CLAUDE_ROUTER_*`. Clients must call the
  new model name, and `.env` files must rename their settings. A leftover
  `CODING_ROUTER_DEFAULT_MODEL` stops both gateways with a message to rename,
  so the router is never silently dropped.

### Fixed

- Traefik routes only its own Compose project's containers
  (`providers.docker.constraints`). With a second copy of the stack on the
  same Docker host, both Traefiks joined each other's routers and about half
  of all requests timed out with a 504. A contract now requires the
  constraint.
- The `docs` profile is reachable at `DOCS_HOST` again: `zensical serve`
  answers only requests for `localhost` and returned `400 Bad Request`
  through Traefik, so a `docs-host` middleware now passes requests on with
  that host.
- PostgreSQL health checks (`postgres`, `vector-postgres`, and Langfuse's
  database) use TCP. On a first start, the image's temporary socket-only
  initialisation server passed the socket check, and `postgres-init` could
  fail to connect while the real server started.
- Getting started lists which profile combinations work, from a test of each
  combination.

### Added

- Two more complexity routers, each enabled by its own default model:
  `claude-router-high-complexity` (`CLAUDE_ROUTER_HIGH_COMPLEXITY_*`) and
  `claude-router-max-complexity` (`CLAUDE_ROUTER_MAX_COMPLEXITY_*`). They set
  only their default and tier models; the classifier, keyword, and flag
  settings are shared by all three routers.
- `MODEL_EFFORT_VARIANTS` adds a configured model again under a new name at a
  fixed reasoning effort (`low` to `max`), for example
  `sonnet-high=claude-sonnet-5-5:high`. On current Claude models this sets the
  depth of adaptive thinking, so `claude-router` and
  `claude-router-high-complexity` can use Sonnet with thinking for reasoning
  instead of Opus. See
  [Data sovereignty and regional models](docs/data-sovereignty.md#claude-routers)
  for a cost-effective tier mapping that uses Opus only in
  `claude-router-max-complexity`.
- The remote GPU host is optional. With `D3_DECISION_API_BASE`,
  `D3_DECISION_API_KEY`, `BGE_M3_API_BASE`, `BGE_M3_API_KEY`, and
  `GPU_HOST_CA_BUNDLE` empty (the new `.env.example` default), both gateways
  start: they register no `d3-mini` or `bge-m3` model, the Claude routers
  classify with LiteLLM's local heuristic, and the development gateway skips
  the `embeddings` capability and the ones built on it.
  - Fixed: a missing `GPU_HOST_CA_BUNDLE` file made Docker mount an empty
    folder as `SSL_CERT_FILE`, which broke every HTTPS call, cloud providers
    included. The launcher now keeps `SSL_CERT_FILE` only while the bundle
    holds certificates, and refuses to start when an `https://` GPU host URL
    is set without one, or `D3_DECISION_API_BASE` without its key.
  - Getting started now fills the `replace_with_` placeholders with one
    command and moves the GPU host to an optional final section.
- `./scripts/maintenance.py stop` and `./scripts/maintenance.py down` stop or
  remove every container of the stack, whichever profiles started it, with
  `.env` and `.env.optional` loaded. Plain `docker compose stop` or `down`
  acts only on the profiles on its command line. Getting started now uses
  `maintenance.py` for every start, stop, and removal.
- `./scripts/maintenance.py up --wait` no longer fails when the only stopped
  containers are one-shot jobs that finished successfully, such as the
  demo-data seeders of the `dev` and `demo` profiles, which Compose's `--wait`
  counts as failures.
- Decision: BerriAI Inference Stack v0.4.2 has no complexity routing (it picks
  vLLM replicas with llm-d), so this follows the stack's existing Auto Router
  design, extended with shared settings and effort variants.

## [v0.7.1] - 2026-12-03

### Security

- `security/exceptions.toml` excepts CVE-2026-137199 (Critical) in
  `cross-spawn` 7.0.6 in the `litellm-lens` image until 2027-01-31, so the
  image release gate passes again.
  - Only the optional MCP stdio client in the Lens agent uses `cross-spawn`,
    and Lens never configures an MCP stdio server.
  - Why not upgrade: Lens 0.9.0 ships the fix but moves its tracing-key API,
    which the embedded Lens UI of the 1.108 LTS gateways still calls. The
    user chose to keep production on LTS and move Lens together with a
    gateway line of 1.112 or later. See
    [LiteLLM Lens](docs/lens.md#architecture).

## [v0.7.0] - 2026-12-02

### Removed

- The optional `opensearch` profile is retired: OpenSearch, OpenSearch
  Dashboards, Data Prepper, `opensearch-bridge`, `alloy-opensearch`, their
  setup, preflight, and certificate jobs, the `litellm-opensearch-tools`
  image, `alloy/opensearch.alloy`, and every `OPENSEARCH_*` and
  `DATA_PREPPER_*` variable, including `OPENSEARCH_DASHBOARDS_HOST`.
  - Prometheus, Loki, Alloy, and Grafana are the one observability plane.
    Gateway spans always go through `alloy` to Loki, so starting or stopping a
    profile no longer requires recreating the gateways for tracing. Grafana
    alert rules are the only alerting path.
  - `postgres-init` no longer creates the `opensearch_ro` role and disables
    it (`NOLOGIN`, no password) where an earlier release created it.
  - The `opensearch` and `opensearch-logs` upgrade checks and the
    OpenSearch contracts are removed; a contract fails if an OpenSearch or
    Data Prepper service is defined again.
  - Upgrade note: remove the OpenSearch settings from `.env.optional` and the
    `OPENSEARCH_DATABASE_PASSWORD` line from `.env`, and delete the
    OpenSearch Dashboards DNS entry. The `opensearch-*` and
    `alloy-opensearch-data` volumes are no longer used; remove them with
    `docker volume rm` once you no longer need their data.
  - Why: a stack review found four observability systems, with the
    OpenSearch profile carrying the most custom code (about 4,650 lines,
    including a Grafana-to-OpenSearch alert translator). The user chose to
    retire it rather than freeze it.

### Changed

- **Upgrade action required.** `./scripts/maintenance.py` is the one entry
  point for every maintenance tool, and runtime state moved under `var/`.
  - Each tool is a module in `scripts/commands/` and runs as a subcommand
    (`backup`, `restore`, `upgrade-check`, `docs`, `release`, `lens`,
    `gateway-modules`, and the rest; see `./scripts/maintenance.py help`) in
    one uv environment with one lock file, `scripts/maintenance.py.lock`. The
    eight per-script lock files are removed.
  - The old `scripts/<name>.py` paths are shims that forward to their
    subcommand, so runbooks, CI, and installed timers keep working.
  - Logs, backups, upgrade state, and the image-security state, reports, and
    metrics now default to `var/logs`, `var/backups`, `var/upgrade-state`,
    and `var/security-*`; their environment overrides are unchanged. After
    updating a deployed checkout, stop `node-exporter` and
    `image-security-monitor`, run `./scripts/maintenance.py migrate-layout`,
    and start them again; reinstall an installed image-security timer with
    `sudo ./scripts/maintenance.py security-schedule install`. `doctor`
    refuses to pass while the old folders still hold data.
  - The image-security monitor and docs images run their tools as modules
    of the `commands` package; the docs image no longer needs the renderer.
  - Why: the stack review found 23 hyphenated, non-importable scripts with
    their own lock files, and runtime output mixed into the repository root.
- Diagrams are drawn by the documentation site with Mermaid.js instead of the
  custom animated renderer. `diagrams/README.md` now shows every diagram,
  with each diagram's summary and notes as text, and includes its `.mmd`
  source into a `mermaid` fence. `scripts/build-docs.py` downloads the pinned
  Mermaid.js and `mkdocs.yml` loads it locally, so the site makes no
  third-party request. All 27 sources parse with that Mermaid.
  - Removed `scripts/render-diagrams.py`, `sequence_diagrams.py`,
    `diagram_layout.py`, `diagram_controls.py`, `mermaid_viewer.py`, their
    tests, and the renderer-only `%% @` directives; the `docs` profile image
    no longer installs Graphviz. CI still installs it to build the diagrams of
    releases tagged before this change.
- Only the five core guides keep a reader version in `docs-site/human/`:
  `README.md`, `docs/getting-started.md`, `OPERATIONS-GAME-DAY.md`,
  `docs/presidio-guardrails.md`, and `docs/backup-and-restore.md`. The
  other 24 reader versions are removed and those pages are shown as written.
  `WITH_READER_VERSION` in `scripts/build-docs.py` replaces the exemption
  list, and the unit tests reject a reader version for any other page.
  - Why: the stack review found about 9,200 lines of reader text kept in
    step with about 9,300 lines of guides, plus a 2,000-line diagram renderer.
    The user chose to trim both.
- The gateway launcher reads its optional integrations and the config's
  capabilities from registries instead of hard-coding each one. See
  [Gateway Configuration](ARCHITECTURE.md#gateway-configuration).
  - Langfuse and Lens each have a switch, `LITELLM_LANGFUSE` and
    `LITELLM_LENS`: `auto` (default, the previous behaviour) follows whether
    the profile's service resolves at gateway start, `on` refuses to start
    without it, and `off` never enables it.
  - The development features are capability modules in
    `litellm/modules/capabilities/` (`embeddings`, `semantic-cache`,
    `vector-store`, `mcp-tool-filter`, `xberg-index`), one per dev-to-prod
    register entry, listed in `config.dev.yaml`'s `x-capabilities`. The
    effective dev config is unchanged. The launcher refuses to start when a
    listed capability's environment is missing, and
    `LITELLM_DEV_CAPABILITIES` narrows the list for a run. Promoting one is a
    reviewed change to `config.prod.yaml`.
  - `qdrant` also has the `semantic-cache` profile, and the pgvector services
    and connector the `vector-store` profile, so a promoted capability's
    services can run without the whole `dev` profile.
  - A new contract ties every capability module to its register entry.
- The pgvector data services (`vector-postgres`, `pgvector-migrate`,
  `pgvector-access-init`, `pgvector-exporter`) run with the `dev` profile only,
  like the connector that uses them, so production-only deployments no longer
  start them. Their volume is kept.
  - `backup-databases.py` records a database whose service this deployment
    never created under `databases_not_deployed` and still publishes a
    complete backup; a created but stopped service still makes it partial.
    `rollback-litellm-upgrade.py` starts `vector-postgres` only where it
    exists.
- The Presidio endpoints have one source: `PRESIDIO_ANALYZER_API_BASE` and
  `PRESIDIO_ANONYMIZER_API_BASE` in `compose.gateway.yml`, which the
  `presidio-pii` guardrail and Xberg indexing both read. `presidio.yaml` no
  longer repeats them, and a contract keeps it that way.
- Both LiteLLM gateways are layers on one shared definition instead of two
  near-identical copies. See
  [Gateway Configuration](ARCHITECTURE.md#gateway-configuration).
  - `compose.gateway.yml` defines the `litellm-gateway` service, which
    `litellm-prod` and `litellm-dev` extend; each now sets only its image,
    profile, config file, database, trace name, host, routes, and dev's
    feature settings. The rendered Compose model is unchanged. A new contract
    rejects a gateway that redefines a shared key.
  - `litellm/config.base.yaml` holds the shared LiteLLM settings;
    `config.prod.yaml` and `config.dev.yaml` extend it with `x-extends` and
    hold only what differs. `litellm/modules/config_layers.py` merges them at
    gateway start, and the contracts and the upgrade compatibility check use
    the same merge. The effective configs are unchanged apart from the order of
    the dev models.
  - The team and user creation defaults now live only in the base, so the
    contract that compared the two copies is replaced by one that keeps them
    out of the profile configs.
- The repository contracts parse YAML instead of matching its text with
  regular expressions, so a check no longer breaks on indentation, quoting,
  key order, or comments. They live in `scripts/stack_contracts/`, one module
  per area; `scripts/maintenance_contracts.py` runs them all and re-exports
  their names for the maintenance scripts.
  - PyYAML is now a tooling dependency. The scripts that run the contracts
    declare `pyyaml==6.0.3` inline with uv lock files, `scripts/requirements.txt`
    pins it with hashes for `validate.sh` on hosts without it, and both CI
    systems install the distribution package.
  - Why: a stack review found the 1,800-line contracts module to be a second,
    regex-based YAML parser; the first contract written against it in this
    change cycle had a regex bug that only its test caught.

### Added

- `scripts/check-gateway-modules.py` imports every module in `litellm/modules`
  and resolves every configured `modules.*` reference inside both pinned
  gateway images (stable prod, nightly dev), offline. The new
  `gateway-modules` CI job (GitHub and GitLab) runs it when the modules, the
  configs, or a gateway pin change.
- Both LiteLLM profiles set defaults for new teams and users in the YAML, so
  they are reviewed, versioned, and survive database restores. See
  [LiteLLM](docs/edge-and-abuse-protection.md#litellm).
  - `default_team_params`: `max_budget: 500`, `budget_duration: 30d`,
    `rpm_limit: 6000`. `default_internal_user_params`:
    `user_role: internal_user`, `max_budget: 50`, `budget_duration: 30d`.
    They apply only when a team or user is created without these fields.
  - The config file now owns these keys: defaults set earlier in the admin UI
    and stored in the database are ignored, and the UI can no longer change
    them.
  - A new contract check fails when either key is missing from a profile or
    the prod and dev values differ.
  - Approach: the BerriAI Inference Stack sets no team or user defaults
    (checked `compose/litellm/config.yaml` on `main`, latest tag v0.4.2). The
    user chose YAML-owned defaults, identical in both profiles, over defaults
    managed per database in the admin UI, which a dev-to-prod move would not
    carry.
- `scripts/release.py` cuts every release in a fixed order, and the release
  jobs refuse a tag whose changelog does not record it. See
  [Cut a release](docs/development-workflow.md#cut-a-release).
  - `prepare --bump major|minor|patch` (or `--version vX.Y.Z`) moves the
    `[Unreleased]` entries under `## [vX.Y.Z] - YYYY-MM-DD`, updates the
    comparison links, and commits that on a new `release/vX.Y.Z` branch.
    `tag vX.Y.Z` then runs on the merged `master`: it checks the changelog,
    runs `validate.sh` and `docs.sh check` (in the pinned `DOCS_IMAGE`, in a
    temporary clone, so it also works from a Git worktree), and creates the
    annotated tag. Both refuse a dirty tree, a `HEAD` that is not
    `origin/master`, and a version that is not newer than the latest tag or
    already exists. `--push` pushes the branch or tag.
  - The GitHub `Release` workflow and the GitLab `publish-release` job run
    `scripts/release.py verify-changelog` on the tag and stop unless
    `CHANGELOG.md` has an empty `[Unreleased]` section, a newest heading for
    that version, and its comparison links.
  - Why: v0.6.0 was tagged by hand on the commit before its changelog change
    was merged, so its bundle lists the release under `[Unreleased]`. Run
    against that commit, `verify-changelog v0.6.0` fails.
  - Approach: the BerriAI Inference Stack has no public release tooling (no
    release script, Make target, or changelog; checked v0.4.2); its releases
    come from a private pipeline. The user chose a local script plus the CI
    changelog guard over a CI-driven release, which would need a token that
    bypasses the `master` and tag rulesets.

## [v0.6.0] - 2026-11-28

### Added

- Microsoft Teams notifications for critical alerts, wired from `.env`. See
  [Microsoft Teams notifications](docs/observability.md#microsoft-teams-notifications).
  - Set `GRAFANA_TEAMS_WEBHOOK_URL` to a Teams Workflows URL ("Post to a
    channel when a webhook request is received") and recreate `grafana`.
    Grafana then provisions a **Microsoft Teams** contact point and routes
    every `severity=critical` alert to it, firing and resolved. Warning and
    info alerts stay visible in Grafana only, on its built-in `empty`
    receiver.
  - The URL stays in `.env`: `grafana/notifications/teams.yml` reads it from
    the environment, and the new Grafana entrypoint `grafana/start.sh` adds
    that file only while the variable is set. Removing the variable deletes
    the contact point and resets the policy on the next start. A non-`https://`
    URL stops Grafana with exit code 64.
  - Grafana's alerting provisioning is now assembled at start in a tmpfs from
    the read-only `grafana/alerting/` and `grafana/notifications/`. A doctor
    contract keeps the URL out of the repository and the route critical-only.
  - Checked on a running stack against a mock Teams Workflows endpoint: the
    three firing critical alerts arrived as Teams messages and the two firing
    warnings did not; an `http://` URL stopped Grafana; removing the variable
    removed the contact point.
  - Approach: the BerriAI Inference Stack provisions no Grafana alerting or
    notifications (checked v0.4.2), so there was none to follow; the user
    chose provisioning only when the variable is set, for critical alerts.

### Security

- Reversible masking (`PII_REVERSIBLE_MASKING=true`) no longer lets a copied
  vault be decrypted. See
  [Reversible masking](docs/presidio-guardrails.md#reversible-masking).
  - Before, every request's vault was encrypted under one key per gateway
    process, and the gateway used any `metadata.pii_vault` the client sent.
    Anyone who could read a request's vault, for example from a logger that
    records request metadata, could send it with a prompt that repeats
    `<PERSON_1>` and get that request's personal data back in clear while the
    process ran. Logged vaults also showed the same HMAC for the same value
    in every request.
  - Each request now gets its own encryption and lookup keys, held by the
    gateway's vault object outside the serialised metadata. A vault sent by a
    client is replaced. A malformed one no longer fails the request with a
    500.
  - Detections that partly overlap are masked as one token covering both.
    Before, the reversible path kept only the first, and the rest of the
    second value reached the provider in clear.
  - Checked end to end with LiteLLM 1.108.9 and 1.111.0-dev.4 and the stack's
    Presidio services: chat, streaming, and tool-call restore still work, and
    a replayed vault now returns only tokens.

### Changed

- Grafana keeps every dashboard and alert rule in one **LiteLLM** folder.
  Before, each dashboard got its own folder (`litellm-admin`,
  `litellm-cost`, `litellm-management`, `litellm-stack`,
  `litellm-team-cost`) and the image-security alerts a **Security** folder.
  - `grafana/dashboards/dashboards.yml` sets `foldersFromFilesStructure:
    false`, and its provider is renamed `litellm-dashboards`, because Grafana
    re-saves a provisioned dashboard only when its file changes; the new
    provider name moves existing dashboards on the next Grafana start.
  - The image-security alert groups use the **LiteLLM** folder.
  - A `maintenance.py doctor` contract rejects any other dashboard or alert
    folder.
  - Upgrading: recreate `grafana`. The old folders stay behind empty; delete
    them in **Dashboards** (or with `DELETE /api/folders/<uid>`) after
    checking that they hold no dashboards or alert rules.
  - Checked on a running stack: all five dashboards and all 21 alert rules
    moved to **LiteLLM**, and the `observability` regression checks pass.

- Prometheus, Grafana, Loki, and one Alloy are now the default observability
  set, and OpenSearch moves to the optional `opensearch` profile, for
  deployments that need multi-user dashboards. See
  [Observability](docs/observability.md).
  - The core stack now runs `loki`, `alloy`, `grafana-db-init`, and `grafana`
    beside Prometheus and its exporters, without a profile. The `grafana`
    profile and the `alloy-loki` service are gone: the core `alloy` ships
    container logs to Loki with the same parsing and redaction.
  - The `opensearch` profile runs `opensearch-preflight`, `opensearch-certs`,
    `opensearch`, `opensearch-setup`, `opensearch-dashboards`,
    `opensearch-dashboards-setup`, `data-prepper`, `opensearch-bridge`, and a
    second collector, `alloy-opensearch`, which ships container logs and the
    gateways' spans to Data Prepper. Enable it with
    `docker compose --env-file .env --env-file .env.optional --profile prod --profile dev --profile opensearch up -d`.
    The new `opensearch-preflight` stops the profile with exit code 64 until
    every OpenSearch password is set in `.env.optional`.
  - The gateways send their OTLP spans to `alloy:4317`, which writes each span
    to Loki as one log line labelled `job="traces"`, with the model, token,
    and HTTP status attributes. At start, the gateway launcher sends spans to
    `alloy-opensearch` instead when the `opensearch` profile runs, so they
    reach OpenSearch Trace Analytics and not Loki. It prints
    `Traces: Loki through alloy` or `Traces: OpenSearch through alloy-opensearch`.
    Recreate `litellm-prod` and `litellm-dev` after starting or stopping the
    profile. See [Choose where gateway spans go](docs/observability.md#choose-where-gateway-spans-go).
  - The coding-router routing attributes stay in OpenSearch only, with the
    profile. The on-host D3-mini (`d3` profile) sends its spans to `alloy` on
    `d3-local`, so they always go to Loki, also with the `opensearch` profile.
  - `grafana/alerting/` stays the single source of alert rules. Grafana loads
    it; with the `opensearch` profile, `opensearch-setup` also turns it into
    OpenSearch monitors.
- Upgrading: move the variables between the environment files, as in
  [Environment variable reference](docs/environment-variables.md).
  - Move `GRAFANA_HOST`, `GRAFANA_ADMIN_PASSWORD`,
    `GRAFANA_SECURITY_SECRET_KEY`, `GRAFANA_DATABASE_USER`,
    `GRAFANA_DATABASE_PASSWORD`, and `GRAFANA_ALLOW_SIGN_UP` from
    `.env.optional` into `.env`. Compose now requires the host and the three
    secrets.
  - Move `OPENSEARCH_DASHBOARDS_HOST`, the OpenSearch passwords and master key,
    `OPENSEARCH_SESSION_ID_SALT`, and the OpenSearch and Data Prepper sizing,
    retention, certificate, and alert-channel settings from `.env` into
    `.env.optional`. `OPENSEARCH_DATABASE_PASSWORD` stays required in `.env`,
    because `postgres-init` still creates the read-only `opensearch_ro`
    account the bridge uses. `LITELLM_OTEL_TRACE_EXPORTER` stays in `.env`.
  - Add `GRAFANA_HOST` to the TLS certificate and DNS if it is not there yet;
    `OPENSEARCH_DASHBOARDS_HOST` is needed only with the profile.
  - Existing OpenSearch volumes (`opensearch-data` and the certificate
    volumes) are kept, and the profile reuses them. Without
    `--profile opensearch`, Compose no longer starts the OpenSearch services,
    so OpenSearch stops receiving data until the profile is enabled. Remove
    the old `alloy-loki` container with `up -d --remove-orphans`; its
    `alloy-loki-data` volume is no longer used.
- Approach: the [BerriAI Inference Stack](https://github.com/BerriAI/inference-stack)
  uses Prometheus and Grafana with LiteLLM's upstream dashboards. The user
  chose to move this stack toward it and to keep OpenSearch as an optional
  profile for multi-user dashboards. See
  [Reference stack](docs/reference-inference-stack.md).
- Xberg's web egress now uses deny lists by default instead of an allowlist:
  Xberg may fetch any public HTTPS site except adult-content and
  computer-gaming sites and the names you deny yourself. Allowlist mode stays
  available as a setting. See
  [Xberg egress policy](docs/search-extraction-and-caching.md#xberg-egress-policy).
  - `security/xberg-destinations.toml` stays the single source and gains
    `mode = "denylist"` (default) or `"allowlist"`, `[[deny_list]]` entries
    (`name`, `category`, `url` over HTTPS, `format` `rpz` or `domains`,
    `licence`, `min_entries`), and manual `[[deny]]` entries (`host`, which
    also denies every name below it, and an optional `reason`).
    `[[destination]]` entries are unchanged and required only in allowlist
    mode; `docs.xberg.io` stays listed.
  - The default lists are `hagezi-nsfw`, the HaGeZi "NSFW" RPZ list from
    `https://cdn.jsdelivr.net/gh/hagezi/dns-blocklists@latest/rpz/nsfw.txt`
    (GPL-3.0, about 100,000 names), and `ut1-games`, the "games" category of
    the UT1 blacklists of Université Toulouse Capitole, from the daily-synced
    GitHub mirror `olbat/ut1-blacklists` (CC BY-SA 4.0, about 33,600 names).
    The lists are downloaded, never committed: `security/xberg-denylists/` is
    ignored by Git, and the repository does not redistribute them. See
    [Runtime-downloaded data](docs/third-party-licences.md#runtime-downloaded-data).
  - New command `python3 scripts/maintenance.py xberg-denylist update|status`.
    `update` downloads every list over verified HTTPS (64 MB cap, 120-second
    timeout), lowercases and validates every name with the source file's
    hostname rule, drops names a shorter entry covers, refuses a list with
    fewer than `min_entries` valid entries (keeping the previous lists),
    writes `lists.rpz`, `manifest.json`, and `lists.conf` atomically, and
    restarts a running `xberg-dns`. `status` prints the mode, build time, and
    per-list counts. The lists change daily and there is no built-in timer:
    run `update` regularly, for example from cron.
  - `xberg-dns` forwards every name except denied ones, which two
    response-policy zones answer with `NXDOMAIN`. Squid now resolves names
    through `xberg-dns`, also denies the manual entries itself, and refuses
    IP-address destinations (IPv4 and IPv6); HTTPS `CONNECT` to port 443 only and the
    private, loopback, link-local, CGNAT, and multicast address denials are
    unchanged. In denylist mode Xberg accepts only `https://` URLs and its own
    SSRF address check (`deny_private`) is off: behind the proxy it cannot
    check the real destination, and with the check on it refused every
    hostname not on an allowlist. Local paths and `file://` stay disabled.
  - Fail closed: the resolver configuration includes the `lists.conf` that
    `update` writes, so without the downloaded lists `xberg-dns` does not
    start and Xberg gets no DNS answers at all. `maintenance.py up` with
    `--profile prod` or `--profile dev` refuses to start in denylist mode
    until the lists exist.
  - `xberg-allowlist render|check|apply` now generates eight files, adding
    `xberg-egress-denylist.txt`, `xberg-egress-policy.conf`,
    `xberg-dns-deny-manual.rpz`, and `xberg-dns.conf`, which was maintained
    by hand. `doctor` still fails on drift.
  - `XBERG_DNS_MEMORY_LIMIT` (default `512m`, was a fixed `128m`) sets the
    resolver's memory limit. With both lists (133,310 names after overlaps,
    a 6.7 MB zone) `xberg-dns` used about 262 MB.
  - Security trade-off: in denylist mode a prompt-injected document or tool
    call can make Xberg fetch, or look up, any public site not on a list, so
    data could leave in a URL or DNS name. This reverses, for the default,
    the M4/P3 hardening of the
    [November 2026 security probe](docs/security-probe-2026-11-01.md), which
    confined Xberg to allowlisted names; the HTTPS-only rule still holds and
    the prompt-injection tool-output guardrail is unchanged. Xberg can also
    reach its own loopback (`NO_PROXY`, needed by its healthcheck), where
    only its plain-HTTP MCP port listens, so an `https://` request fails.
    Deployments that need the earlier guarantee set `mode = "allowlist"` in
    `security/xberg-destinations.toml` and run
    `python3 scripts/maintenance.py xberg-allowlist apply`.
  - Tested end to end on a live deployment through both gateways'
    `/mcp-rest/tools/call` with the real Xberg: an `en.wikipedia.org` page and
    a `docs.xberg.io` guide were fetched; `www.pornhub.com`,
    `www.xvideos.com`, `store.steampowered.com`, and `www.miniclip.com` were
    blocked by the resolver; `http://` URLs, `https://1.1.1.1`,
    `https://10.0.0.1`, `169.254.169.254`, `file://`, and the internal
    services `xberg-dns`, `xberg-egress-proxy`, and `litellm-prod` were
    refused; a manual `[[deny]]` for `wikipedia.org` was blocked by the
    resolver, and Squid logged `TCP_DENIED/403` for `de.wikipedia.org`. In
    allowlist mode `docs.xberg.io` was fetched, `github.com` answered
    `NXDOMAIN`, and adult sites stayed blocked.
- Upgrading: run `python3 scripts/maintenance.py xberg-denylist update` before
  restarting the stack. Without the lists, `xberg-dns` does not start and
  Xberg cannot reach anything. The host needs outbound HTTPS to
  `cdn.jsdelivr.net` and `raw.githubusercontent.com`. Then, with the stack
  running, run `python3 scripts/maintenance.py xberg-allowlist apply`, which
  recreates `xberg-dns`, `xberg-egress-proxy`, and `xberg` with the new files
  and Compose settings. Set `XBERG_DNS_MEMORY_LIMIT` only to change the
  `512m` default.
- Approach: the BerriAI Inference Stack has no web-fetch or extraction tool
  (see [Reference stack](docs/reference-inference-stack.md)), so it offers no
  approach to follow. The user chose deny lists by default, with adult
  content and computer gaming denied from maintained public lists and manual
  entries, and kept allowlist mode for high-security deployments.

## [v0.5.1] - 2026-11-27

### Fixed

- The docs image's strict build switches to the staged tree with `WORKDIR`
  instead of `cd`. Hadolint's DL3003 warning failed the lint job, so the
  v0.5.0 tag pipeline did not publish a release.

## [v0.5.0] - 2026-11-27

### Added

- Reader versions of the guides and a **Copy for LLM** button on every page of
  the [documentation site](docs/documentation-site.md#reader-versions-and-copy-for-llm).
  - The site shows a plainer rewrite of each reader guide from
    `docs-site/human/`; the Markdown guides stay the full reference text for
    agents and AI models.
  - **Copy for LLM** copies the page's own Markdown, which the build publishes
    under `llm/` and links from each page as `text/markdown`.
  - Each reader version is stamped with the SHA-256 of the guide it was written
    for. A changed guide makes the stamp stale: the site then shows the guide
    itself, and the unit tests fail until the reader version is updated with
    `scripts/build-docs.py human-stamp`.
  - The build and the `docs` image run on a staged copy of the published files
    (`scripts/build-docs.py stage`), which copies only the files the site reads.
  - Every guide must have a reader version; the unit tests fail on a new guide
    without one. Agent instructions, the changelog, dated reports, the
    promotion register, and prompts are shown as written.
- [DNS entries](docs/dns-entries.md) lists every internal DNS record of an
  on-prem deployment: the stack's public hostnames per profile, the remote GPU
  host's names, the names that need no record, and commands that generate and
  check the records.
- [Presidio PII masking and guardrails](docs/presidio-guardrails.md#check-what-the-guardrail-masks)
  explains how administrators see what the `presidio-pii` guardrail masks
  without calling a model: `POST /guardrails/apply_guardrail` and the admin
  UI's guardrail test playground, both limited by LiteLLM to proxy
  administrators.
- German and French in the Presidio analyzer, and UK formats in English. See
  [Languages and UK formats](docs/presidio-guardrails.md#languages-and-uk-formats).
  - The new `litellm-presidio-analyzer:2.2.362-1` image (`presidio/Dockerfile`)
    adds the `de_core_news_lg` (MIT) and `fr_core_news_lg` (LGPL-LR) 3.8.0
    pipelines, pinned by hash, to the upstream analyzer. LGPL-LR obligations
    apply only if the image is distributed outside the organisation.
  - `presidio/analyzer-engine.yaml` and `presidio/recognizers.yaml` set the
    languages and switch on UK National Insurance number, passport, and
    postcode recognizers. Credit cards are also detected in German and French.
  - Gunicorn preloads the pipelines, so workers share them: about 2.7 GiB for
    two workers. A contract requires the preload.
  - German and French street-address recognizers mask whole addresses
    (street, house number, postcode, and city) as `LOCATION`. Before, the
    house number and postcode stayed visible ("<LOCATION> 12, 80331
    <LOCATION>"). Their repetitions are bounded so crafted input cannot make
    matching slow; `scripts/tests/test_presidio_recognizers.py` covers matches,
    non-matches such as amounts and years, and 100 KB inputs. The `pii-assist`
    guardrail also folds a postcode or house number left between its own
    placeholders into them.
- Optional local-model assist (`pii-assist` guardrail,
  `litellm/modules/pii_assist.py`). See
  [Local-model assist](docs/presidio-guardrails.md#local-model-assist).
  - Before Presidio, a model served by your own vLLM server on the Docker host
    or a private network detects each prompt's language and personal data. The guardrail sets
    the request's Presidio language and masks what the model found, except
    organisation names. Presidio then masks the rest, so it remains the
    baseline; on any model failure the request continues with Presidio alone.
  - Enable it with `PII_ASSIST_API_BASE`, `PII_ASSIST_API_KEY`, and
    `PII_ASSIST_VLLM_MODEL` (the served model name, default `gemma4`) in
    `.env`; the gateways add it as `hosted_vllm/<name>`. They accept only
    `host.docker.internal`, a Compose service, or a private address, and
    require the vLLM server's API key, because the model reads prompts
    unmasked. They reach the Docker host through
    `extra_hosts: host.docker.internal:host-gateway`. Answers are constrained
    to a JSON schema with vLLM's structured output.
    `PII_ASSIST_MAX_CHUNK_CHARS`, `PII_ASSIST_MAX_CALLS`, and
    `PII_ASSIST_TIMEOUT_SECONDS` bound the cost; results are cached per text.
  - LiteLLM (checked up to 1.111.0-dev.4) ignores the per-request Presidio
    language on chat requests. The module installs a narrow compatibility shim
    that restores it and allows placeholders such as `<LOCATION>` through, so
    the German and French models do not re-mask them. It is skipped with a
    warning if LiteLLM changes the patched method; the upgrade check tests
    German and French analysis and the guardrail order.
  - The prompt and answer schema are in
    `litellm/modules/pii_assist_prompt.json`; only items that occur verbatim
    in the prompt are masked.
  - Approach: the BerriAI Inference Stack has no data protection to compare.
    LiteLLM cannot detect a request's language, so a local model through
    LiteLLM was chosen; D3-mini was considered and not used. The model is
    served by an operator-run vLLM server rather than Ollama, and the stack
    does not run it: an on-host Compose profile like `d3` and the remote GPU
    host were considered. The reference stack deploys vLLM through its
    launcher and registers models at runtime, which this stack's static,
    pinned model configuration does not allow.

- Optional reversible masking (`PII_REVERSIBLE_MASKING=true`). See
  [Reversible masking](docs/presidio-guardrails.md#reversible-masking).
  - `pii-assist` and `presidio-pii` send numbered tokens such as `<PERSON_1>`
    to the provider instead of `<PERSON>`; the same value keeps its token
    across the request's messages.
  - The originals are kept in the request's metadata, encrypted with
    AES-256-GCM under a random key that exists only in the gateway process;
    repeats are found by HMAC-SHA-256. Nothing is decryptable after the
    request, and there is no decryption endpoint or stored key.
  - The new `pii-restore` guardrail (`litellm/modules/pii_vault.py`), listed
    after `presidio-pii` in the policy, decrypts the request's tokens in the
    response after `presidio-pii` has masked what the model produced itself.
    It covers chat completions, streamed (tokens split across chunks
    included) or not, message text and tool-call arguments.
  - Checked end to end with LiteLLM 1.108.9 and 1.111.0-dev.4, the stack's
    Presidio services, and a recording fake provider: the provider received
    only tokens, and the client received its own values back.
  - Approach: the BerriAI Inference Stack has no data protection to compare.
    LiteLLM can neither switch Presidio to its `encrypt` operator nor keep
    tokens apart across messages (its `output_parse_pii` numbers each message
    from 1 and keeps the originals in plain text), so a module wraps its
    Presidio guardrail. Short tokens with an encrypted map were chosen over
    putting AES ciphertext in the prompt, which models corrupt when they copy
    it, and restoring in the response over an admin decryption endpoint.

### Changed

- The `eu-data-protection` policy now runs `pii-assist`, `presidio-pii`, then
  `pii-restore`, and is the default attachment. A new `local-pii-assist`
  policy exempts only the local `pii-assist` model, which must see text unmasked. A repository
  contract allows no other policy attachment, because any other would replace
  the default masking for the requests it matches.
- `PRESIDIO_ANALYZER_MEMORY_LIMIT` defaults to `4g` (was `2g`), and
  `PRESIDIO_SUPPORTED_LANGUAGES` is no longer read: the languages come from
  `presidio/analyzer-engine.yaml`.

### Upgrade notes

- Raise `PRESIDIO_ANALYZER_MEMORY_LIMIT` in `.env` to at least `4g` (prod
  hosts: `5g`) before deploying. With `2g` the analyzer is killed when it loads
  the German and French pipelines, and masking stops.
- Build the new analyzer image (`docker compose build presidio-analyzer`) and
  recreate `presidio-analyzer` and both gateways.
- To use the local-model assist, run a vLLM server with an API key on the
  Docker host or a private network, and set `PII_ASSIST_API_BASE`,
  `PII_ASSIST_API_KEY`, and `PII_ASSIST_VLLM_MODEL`. Without it, nothing else changes: Presidio
  runs alone, in English, unless a client sets the language.

### Fixed

- [Presidio PII masking and guardrails](docs/presidio-guardrails.md) said the
  gateway masks organisation names with a 0.7 threshold. The analyzer has
  never mapped spaCy's `ORG` label, and the upgrade check asserts that it
  does not, so the guide now says the gateway does not mask organisations.
- The Presidio guardrail no longer masks file names, paths, and Rust or C++
  code as personal data. See
  [Code, file names, and paths](docs/presidio-guardrails.md#code-file-names-and-paths).
  On sample coding prompts, detections fell from 39 to 11; the URLs, IP
  addresses, and other personal data in the samples are still masked.
  - `WebUrlRecognizer` replaces Presidio's `UrlRecognizer`, which matched any
    `name.tld`: `.rs`, `.py`, `.md`, and `.sh` are country domains, so
    `main.rs` and `self.name` were masked as URLs. A URL now needs a scheme or
    `www.`. Bare domains such as `example.com` are no longer masked.
  - `IpAddressRecognizer` replaces `IpRecognizer`, whose IPv6 pattern matched
    the `::` in `std::io`. IPv6 now needs two hex groups and a digit, and
    compressed addresses such as `2001:db8::1` are masked whole.
  - `presidio_score_thresholds` ignores `US_DRIVER_LICENSE` below 0.4. Its
    weak pattern matched Rust types (`i64`, `f32`) and compiler codes
    (`E0382`). With a context word such as "license", a real one still scores
    0.65.
  - spaCy can still mask code identifiers as `PERSON` or `NRP` and paths as
    `LOCATION`; the guide lists what remains.
  - Approach: the BerriAI Inference Stack has no data protection to compare.
    Stricter recognizers and one threshold were chosen over a code-aware
    filter in LiteLLM, which would need custom code checked on every upgrade.
- The guide's `apply_guardrail` example used `jane@example.test`, which
  Presidio does not detect as an email address because `.test` is not a
  public top-level domain. It now uses `example.com` and shows the real
  output.

### Security

- `security/exceptions.toml` records time-limited exceptions for the fixable
  Critical findings that no upstream image fixes yet, reviewed on 2026-11-23:
  - Presidio `2.2.362` analyzer and anonymizer, until 2026-12-31: Brotli
    (CVE-2026-111497, on the CISA KEV list), GnuTLS, OpenSSL, Perl, `anyio`,
    and `certifi`. It is the newest Presidio release and Microsoft has not
    rebuilt it.
  - The `gosu` helper in the PostgreSQL `16.16-alpine3.24` and `17.12` images,
    until 2027-02-28: CVE-2025-68121 in Go's `crypto/tls`. `gosu` only drops
    privileges at container start and makes no TLS connections. The current
    upstream rebuilds of both tags still ship it.

  Raw reports still list every finding; the exceptions only clear the policy
  metrics. Remove each entry once a fixed image is pinned.

## [v0.4.1] - 2026-11-23

### Added

- Optional `docs` profile that serves this documentation from the stack at
  `DOCS_HOST`, by default `gateway-deployment-docs.${STACK_DOMAIN}`. The
  `litellm-stack-docs` image runs `zensical serve` on the checked-out revision,
  and every page's banner names that commit (`STACK_REPOSITORY_REVISION`). It
  serves one version without the version selector; the versioned site stays on
  Pages. The container is non-root and read-only on the `edge` network only;
  Traefik answers only `GET` and `HEAD` and adds a same-origin Content Security
  Policy through a `docs-headers` middleware. There is no sign-in. The BerriAI
  Inference Stack has no documentation site to compare with; building the
  sources into the image was chosen over mounting a host checkout or
  redirecting to Pages, so the docs cannot drift from the running stack, and
  `zensical serve` was chosen over a separate static web server. See
  [Documentation site](docs/documentation-site.md#serve-the-site-from-the-stack).

### Changed

- The **Source** links in the [diagram guide](diagrams/README.md) open a
  viewer page that draws the Mermaid source in the browser, instead of
  downloading the `.mmd` file. `scripts/render-diagrams.py` writes the pages
  as `diagrams/NN-name.mmd.html`. They run Mermaid.js 12.3.0 (MIT), which is
  pinned by SHA-256 and served from the documentation site, so the site still
  makes no third-party requests.
- Every diagram page, animated or Mermaid, has zoom buttons (50% to 400%, also
  Ctrl or ⌘ with the wheel, drag to pan) and downloads of the diagram as SVG
  or PNG and of its `.mmd` source. Only the diagram zooms: the architecture
  diagrams' legend now sits in its own SVG below the zoom area.
- The notes in the Xberg and search tool-call flows no longer contain `;`,
  which Mermaid reads as the end of a statement, and the renderer now rejects
  `;` in sequence diagrams.
- Xberg moves from `1.3.10-core` to `1.4.2-core`, still pinned by digest. The
  version table and third-party licence register now list it too.
- The documentation site builds with Zensical `0.1.1` (was `0.1.0`), and the
  OpenSearch tools use psycopg `3.3.9` (was `3.3.6`).

### Fixed

- The Admin UI tab now shows the `LITELLM_FAVICON_URL` favicon instead of
  LiteLLM's own. LiteLLM's UI links its bundled `/favicon.ico` ahead of
  `/get_favicon`, so Traefik now sends `/favicon.ico` on both gateway hosts to
  `/get_favicon`.

## [v0.4.0] - 2026-11-22

### Added

- [Reference stack: BerriAI Inference Stack](docs/reference-inference-stack.md)
  compares this stack with LiteLLM's reference deployment. Feature requests are
  now checked against it, and the requester chooses the approach before it is
  implemented (SKILL.md guardrail 9).
- Optional `d3` profile: D3-mini on the stack host's own NVIDIA GPU, sized for
  a single 16 GB RTX PRO 2000 Blackwell (since removed; see the Unreleased
  notes).
  - It runs on the official `vllm/vllm-openai:v0.33.0` image, pinned by digest.
    Both gateways reach it only on the new internal `d3-local` network, at
    `D3_DECISION_API_BASE=http://d3-mini:8000`.
  - `d3-mini-download` fetches the pinned model revision once. `d3-mini` then
    runs offline, without root, and is never published.
  - New `.env.optional` settings: `D3_MAX_INPUT_TOKENS` (default 4096, range
    512–8192), `D3_GPU_MEMORY_UTILIZATION` (0.90, range 0.50–0.95),
    `D3_GPU_DEVICE_ID`, `D3_CPU_LIMIT`, `D3_MEMORY_LIMIT`, and `D3_SHM_SIZE`.
    `d3-mini-preflight` refuses to start the profile on a value out of range.
  - The host needs NVIDIA driver 580 or newer and the NVIDIA Container Toolkit.
  - Decision record: the reference stack runs models as plain vLLM containers
    with `--max-model-len` (default 4,096). The profile follows it, because
    vLLM reserves memory and checks the cap at start-up. The Semantic Router
    runtime allocates on demand, so an oversized cap would fail on a request.
    The service is declared in Compose instead of started by a launcher that
    holds the Docker socket. The profile has not run on the target card yet.
- `coding-router` and D3-mini telemetry in OpenSearch:
  - LiteLLM's `litellm.routing.*` span attributes (tier, deciding mechanism,
    classifier model, confidence, failure reason, routed model) are now
    filterable fields.
  - With the `d3` profile, Prometheus scrapes D3-mini's vLLM metrics (job
    `d3-mini`). `opensearch-bridge` mirrors them and adds `d3_*` expressions,
    and vLLM sends one OTLP span per decision to Data Prepper. Prometheus and
    Data Prepper join the internal `d3-local` network for this.
  - New **Coding Router and D3-mini** dashboard and **On-host D3-mini is
    unavailable** alert.
- `scripts/compare-coding-router-classifiers.py` compares LiteLLM's heuristic,
  `heuristic_v2`, and any D3 model (such as D3-mini or d3-nano) on your own
  labelled prompts, using LiteLLM's own router code in the pinned prod image.
  It reports accuracy, routing too low or too high, D3 fallbacks, and latency,
  and never prints or stores prompt text. See
  [Compare classifiers on your prompts](docs/claude-routers.md#compare-classifiers-on-your-prompts).

### Changed

- **Breaking:** The project is now the Sovereign LLM Gateway, a region-locked
  gateway. The new required `DATA_SOVEREIGNTY_REGION` (`eu` or `us`) sets where
  every cloud model must process prompts. Cloud models are no longer listed in
  `litellm/config.*.yaml`. They come only from the optional `BEDROCK_MODELS`,
  `AZURE_OPENAI_DEPLOYMENTS`, and `VERTEX_MODELS` lists in `.env`. With none
  set, the gateways serve only their self-hosted models. At startup,
  `prepare_runtime_config.py` wires the configured models into both gateways
  through `litellm/modules/sovereign_models.py`:
  - Bedrock models get the region's geographic inference profile.
  - Azure resource regions and Vertex locations are checked against the region.
  - The gateway refuses to start when a credential is missing or a location
    could process prompts outside the region.
- **Breaking:** `gpt-4o`, `gpt-4o-mini`, and `OPENAI_API_KEY` are removed. No
  model calls the OpenAI API directly.
- **Breaking:** `coding-router` exists only when `CODING_ROUTER_DEFAULT_MODEL`
  names a configured model. Its tiers come from the `CODING_ROUTER_*_MODEL`
  variables.
- `coding-router` can route more efficiently, all set from `.env`:
  - A tier can list several models.
  - `CODING_ROUTER_ADAPTIVE` learns which model in a tier works best.
  - `CODING_ROUTER_SESSION_AFFINITY` keeps a conversation on one model so
    provider prompt caches are reused.
  - `CODING_ROUTER_*_KEYWORDS` send matching prompts straight to a tier.
  - `CODING_ROUTER_CLASSIFIER=heuristic` classifies with no model call.
  - `CODING_ROUTER_STALL_ESCALATION` moves a stuck agent task up a tier.
  - A prompt too long for its tier, or an image sent to a text-only tier, now
    moves to a model that can take it.
- **Breaking:** The D3-mini classifier timeout drops from 15 to 3 seconds
  (`CODING_ROUTER_CLASSIFIER_TIMEOUT_MS`). A failed or slow classification is
  now scored locally instead of going to `CODING_ROUTER_DEFAULT_MODEL`.
- **Breaking:** The gateways refuse to start unless `D3_DECISION_API_BASE` is an
  HTTPS base URL without a path, credentials, or query, or exactly
  `http://d3-mini:8000` for the `d3` profile.
- Provider key files live in `PROVIDER_SECRETS_DIR` (default
  `./litellm/provider-secrets`, ignored by Git), which is mounted read-only into both
  gateways.
- The development `test-model` now returns a mock response and makes no
  provider call.
- `check-litellm-upgrade-compatibility.py` now fails when a static config
  lists a cloud model or the launcher's region lock is missing. See
  [Data sovereignty and regional models](docs/data-sovereignty.md).

## [v0.3.1] - 2026-11-21

### Changed

- Xberg's outbound destinations now come from one file,
  `security/xberg-destinations.toml`. Previously the same list was kept by hand
  in four files with different matching rules. Adding a name to only some of
  them, especially a DNS forward zone without its root delegation, still
  answered `NXDOMAIN`. The four files are now generated from the source by
  `scripts/maintenance.py xberg-allowlist render`, and `xberg-allowlist apply`
  also recreates the running sandbox services, which a plain
  `docker compose up -d` leaves on their old configuration. `doctor` now
  compares the generated text with the source, not just the names, so a
  mismatch between exact-host and subdomain matching is caught. Squid now
  allows `docs.xberg.io` only, not its subdomains, to match Xberg's
  exact-host policy.
- The Xberg healthcheck resolves `XBERG_HEALTHCHECK_DOMAIN` (default
  `docs.xberg.io`) instead of a fixed name, and `doctor` requires it to be an
  allowed destination. Removing `docs.xberg.io` from the list no longer leaves
  Xberg, and with it `litellm-dev`, permanently unhealthy.
- `xberg-egress-proxy` joins the `prod` and `dev` profiles with Xberg, so its
  Internet route no longer runs when Xberg does not.
- The upgrade compatibility check starts its Xberg validator with the
  stack's `security/xberg-config.toml`, as Compose does, instead of Xberg's
  built-in defaults.
- The upgrade compatibility check now validates the runtime config the
  gateways actually load. It starts the candidate through
  `prepare_runtime_config.py` with Langfuse and Lens enabled, instead of
  validating the raw YAML. Lens tracing, which only the launcher adds, is now
  validated too.
- `scripts/maintenance.py up` runs `doctor` and starts the stack only when it
  passes, so contract failures such as Xberg allowlist drift stop a deployment
  instead of surfacing at runtime. The getting-started guide uses it.
- Production LiteLLM moves from `v1.108.2` to the `v1.108.9` LTS patch
  release, still pinned by digest. The 1.108.x LTS line needs no migration or
  configuration change: production already sets `drop_params: true`, which
  1.108.7 requires for Responses-only fields on bridged providers.
- Development LiteLLM follows the nightly channel from `v1.110.0-dev.1` to
  `v1.111.0-dev.4`, still pinned by digest; it passes the upgrade
  compatibility check. Its new `redact_tokens_in_spend_logs` setting now
  defaults to off; both gateways keep `store_prompts_in_spend_logs: false`, so
  spend logs hold no free-form text to scan. Releases from `v1.111.0-dev.3`
  are signed with Sigstore keyless signing instead of `cosign.pub`.
  The image now runs as the non-root user 65532 and replaces
  `docker/prod_entrypoint.sh` with `docker-entrypoint.sh`. Both gateways now
  start whichever of the two launchers the image provides (`docker-entrypoint.sh
  proxy` first), so an image-only upgrade or rollback across v1.111 keeps
  working without editing the command.
- The upgrade compatibility check also proves that the candidate image
  provides a launcher that the `litellm-prod` and `litellm-dev` start commands
  use. Its config validator runs `litellm` directly, so v1.111.0-dev.4 passed
  the check and then failed to start the gateway.
- The upgrade compatibility check gives its config validator 2 GiB of memory
  instead of 512 MiB. LiteLLM 1.111 peaks near 1 GiB while loading the
  configuration and otherwise never printed its policy-engine summary, which
  failed the check for a compatible image.
- The upgrade regression suite's `opensearch-logs` and `logs` checks no
  longer fail for a running service whose container has written no log line;
  they report it instead. Lens logs nothing in normal operation, so both
  checks failed whenever the `lens` profile ran.
- Prometheus `v3.15.1` to `v3.16.0`, Grafana Alloy `v1.21.3` to `v1.22.0`,
  and Data Prepper `2.16.0` to `2.17.0`. Data Prepper's `otel_traces`
  processor no longer copies `gen_ai.*` attributes and token totals onto
  non-GenAI root spans, so the **Model calls by model** trace panel stops
  counting each LiteLLM request's HTTP root span as a second model call. The
  Alloy breaking changes (`loki.enrich`, `prometheus.enrich`, OTel connectors)
  and the Prometheus TLS external-URL default do not affect this stack.
- Optional `grafana` profile: Grafana `13.3.0` to `13.3.1` (six CVE fixes)
  and Loki `3.7.9` to `3.7.10`.
- Optional `langfuse` profile: Langfuse web and worker `4.72.0` to `4.80.0`
  and ClickHouse `26.3.62.3` to `26.3.64.3` (same 26.3 LTS series), with
  rebuilt Redis `7.4.12` and Chainguard MinIO digests. Langfuse runs its
  PostgreSQL and ClickHouse migrations on start. From 4.77 it no longer
  tokenizes generations itself; LiteLLM already reports token usage on every
  span.
- Optional `lens` profile: its ClickHouse `26.9.6.6` to `26.9.29.5`, the
  latest patch of the 26.9 series Lens pins, and a newer
  `cgr.dev/chainguard/wolfi-base` runtime digest for the Lens build.
- The Xberg egress proxy moves from Squid `6.13-25.04_edge`, whose Ubuntu
  25.04 base no longer receives updates, to `7.2-26.04_edge`. The new Ubuntu
  rock runs Squid as its unprivileged `_daemon_` user (584792) without a
  shell, so the service calls the image's entrypoint directly, owns its
  tmpfs mounts as that user, drops all capabilities, and probes its port with
  Perl instead of Bash.
- Traefik `v3.7.17` to `v3.7.19`, which fixes five security advisories. Its
  migration notes (BasicAuth password length, Ingress-NGINX TLS options,
  dot-segments with path parameters) need no change here.
- SearXNG `2026.10.30-ffa88e3ba` to `2026.11.15-2d500cb6b` (rolling release).
- Qdrant `v1.20.0` to `v1.20.1`, which fixes slow HNSW builds on many-core
  hosts.
- Trivy `0.76.1` to `0.76.2` in the image-security monitor, host-mode scans,
  and both CI systems. The release rebuilds Trivy on Alpine 3.24.3 and fixes
  several dependency CVEs.
- Docker CLI and buildx `29.9.2-cli` to `29.9.3-cli` in the image-security
  monitor, and the GitLab CI Docker CLI and Docker-in-Docker images to
  `29.9.3`.
- CI tooling: Ruff `0.17.4` to `0.17.5` on GitHub Actions and GitLab CI, and
  the GitLab release job's `glab` image `v1.128.0` to `v1.130.0`.
- Remote GPU host: the TLS terminator moves from nginx `1.29.5-alpine` to the
  `1.31.7-alpine` mainline release; its configuration passes `nginx -t`
  unchanged. Redeploy the GPU host with `gpu-host/deploy.py` to apply it.
- PostgreSQL `16.15-alpine3.24` to `16.16-alpine3.24` and `17.11` to `17.12`,
  and a rebuilt `pgvector/pgvector:0.8.7-pg16` digest. These minor releases
  need no dump or restore. Their release notes ask for a `REINDEX` of B-tree
  indexes on unconstrained `bpchar` columns and of `gist_trgm_ops` indexes,
  and of GIN indexes suspected of corruption. None of the stack's databases
  has such a B-tree or trigram index, so no `REINDEX` is needed.

## [v0.3.0] - 2026-11-09

### Added

- Two request-flow diagrams that start from the user's prompt and show who
  decides on and runs each tool call: the model's Xberg `extract` call, which
  LiteLLM runs itself, and the model's search call, which the agent runs
  through the native `searxng-search` endpoint.
- Optional `lens` profile with [LiteLLM Lens](docs/lens.md): AI review of agent
  traces, findings, and datasets, embedded in both LiteLLM dashboards. Lens is
  built from the pinned `BerriAI/lens` release-candidate commit
  `b2ac5f8a289c3f77f02b81d67ca1ee075bfead6d` (`v1.108.0-rc.1`) and stores its
  data in its own ClickHouse on the internal `lens-storage` network. A
  preflight job rejects missing or reused secrets, Traefik routes `LENS_HOST`,
  Prometheus probes its readiness, and the **LiteLLM Lens is not ready** alert
  covers a running but unready Lens. The build uses a newer Wolfi runtime base
  than the pinned commit, whose base fails the image release gate with a
  fixable Critical `ca-certificates-bundle` CVE.
- `scripts/lens.py` (also `maintenance.py lens`) generates missing Lens secrets
  without rotating existing ones, checks Lens and each gateway's connection, and
  runs an end-to-end trace smoke test. The upgrade regression suite gains a
  `lens` check.
- Ruff (`ruff.toml`: syntax, Pyflakes, and bugbear rules) and zizmor
  (`.github/zizmor.yml`: workflow and Dependabot security audit) run in CI on
  GitHub Actions and GitLab CI through `scripts/ci/static-checks.sh`.
- An OpenSSF Scorecard workflow reports to code scanning and publishes the
  score behind a new README badge.
- Dependabot updates the image pins in `docker-compose.yml`,
  `compose.optional.yml`, and `gpu-host/compose.yml`, except LiteLLM and major
  versions, and grouping images that must match. Every Dependabot entry waits
  seven days after an upstream release.
- The `master` branch and `v*` release-tag rulesets are kept as code in
  `.github/rulesets/`. The repository-settings guide applies them together
  with immutable releases, a tag-only `release` environment, SHA-pinned
  actions, fork pull request approval, secret push protection, CodeQL default
  setup, and the labels Dependabot uses.
- A "Planned improvements" list in the development workflow guide: a Compose
  smoke test, a release SBOM attestation, dependency review, and a link check.

### Changed

- Both LiteLLM gateways start through `prepare_runtime_config.py` as a launcher.
  It enables the Lens connection only while the `lens` service runs, removes the
  `LITELLM_LENS_*` variables from the gateway process otherwise, and refuses to
  start a gateway whose Lens secrets are missing or invalid while Lens runs.
- The maintenance contracts accept build contexts fetched from Git only when
  they pin a full commit that the image's revision label and the licence
  register record.
- A manual Release run must be started on the release tag itself; the
  `release_tag` input is removed, and a run on a branch fails before any
  check.

### Fixed

- The OpenSearch bridge binds each cycle's evaluation time to its metric and
  usage tasks explicitly instead of through closures over the loop variable.
- Unused imports in three maintenance scripts.

## [v0.2.1] - 2026-11-08

### Changed

- Architecture diagrams are laid out by Graphviz `dot` instead of dashmotion's
  own engine. Connectors are curved and routed between boxes, so they no longer
  trace the dashed boundary rectangles, and each boundary keeps its members
  together. Rendering now needs Graphviz.
- The rendered diagram HTML is no longer committed. The Mermaid sources are the
  only form in the repository; the documentation build in CI renders them,
  installing Graphviz in its image, and fails when one does not render.
  `./scripts/render-diagrams.py` downloads the dashmotion renderer at a pinned
  commit and checks its SHA-256 digests, so the dashmotion skill is no longer
  needed. The `--check` option is removed.
- The Mermaid edges alone decide the rows, as in any Mermaid viewer. The
  `%% @tier` directive is removed from the diagram format and from every
  source.

## [v0.2.0] - 2026-11-07

### Added

- A [component versions](docs/component-versions.md) table lists the version
  of every image, model, and host tool in one place. `doctor` and
  `scripts/ci/validate.sh` fail when it misses an image the stack uses or lists
  one it no longer uses.
- `LITELLM_USE_V2_MIGRATION_RESOLVER` (default `false`) selects LiteLLM's
  database migration resolver for both proxies. LiteLLM 1.108.x cannot verify
  and baseline this stack's fresh Wolfi-backed databases with its default v2
  resolver, so the stack keeps the documented legacy fallback.

### Changed

- Production enables the LiteLLM Chat UI and accepts master-key sign-in to the
  UI, matching development. The promotion register records the Chat UI as
  `prod-canary`.
- Production LiteLLM moves from `v1.106.6` to the `v1.108.2` LTS release.
  Development tracks LiteLLM's nightly channel and moves from `v1.107.0-dev.3`
  to `v1.110.0-dev.1`. Both remain pinned by digest.

### Fixed

- The LiteLLM upgrade compatibility check now waits for the candidate image's
  startup output to settle before reading it. It previously stopped at the
  first success line and could miss the policy summary printed after it,
  wrongly reporting a compatible development image as incompatible.

## [v0.1.1] - 2026-11-06

### Added

- Status badges for every GitHub Actions workflow, the latest release, the
  documentation site, and Dependabot in the README. The documentation site
  drops them so it still makes no third-party requests.
- Security policy, contributing guide, issue and pull request templates,
  release-note categories, and `.editorconfig`.
- A warranty disclaimer and licence notice in the README and in the
  documentation site footer: the stack is published as is, without warranty;
  its own container images are MIT-licensed; every third-party tool keeps its
  own licence.

### Changed

- The documentation site's home page banner and footer are rewritten for a
  published stack. Releases up to `v0.1.0`, whose pages lack the warranty and
  licence notice, are no longer built into the site.
- The OCI `licenses` label of the stack's own images is now `MIT` instead of
  `LicenseRef-Proprietary`.
- The eleven flow diagrams (`diagrams/10`–`20`) are now animated Mermaid
  sequence diagrams that show who sends what to whom, rendered in the
  dashmotion style by the new `scripts/sequence_diagrams.py`. The semantic
  cache sequence no longer shows responses being stored when a request did
  not opt in, matching the cache's `default_off` mode.
- `gpu-host/deploy.py` runs as a uv script (`./deploy.py` or
  `uv run deploy.py`).
- The README says that outside contributions are not accepted at the moment
  and explains how to report a vulnerability privately.

### Fixed

- A release tag now publishes the documentation site through one
  default-branch run, which the `github-pages` environment admits, instead of
  a second, rejected tag deployment.
- The development workflow guide no longer says the documentation site is
  restricted to repository members.

## [v0.1.0] - 2026-11-03

Initial release of the self-hosted LiteLLM gateway stack.

### Gateway and runtime profiles

- Separate LiteLLM `prod` (`v1.106.6`) and `dev` (`v1.107.0-dev.3`) proxies
  behind Traefik, each with its own PostgreSQL database and the
  `postgres-init` one-shot dependency.
- Public hostnames derived from `STACK_DOMAIN`; all on-prem settings
  externalized into `.env` and `.env.optional`, documented in the
  [environment variable reference](docs/environment-variables.md).
- Delivered TLS certificates for on-prem deployment; `mkcert` for private
  workstations only.
- Native LiteLLM admin UI branding and Enterprise virtual-key rotation.

### Models, search, and guardrails

- Remote GPU host stack ([`gpu-host/`](gpu-host/README.md)) serving D3-mini
  semantic routing and the pinned BGE-M3 embedding model behind mkcert TLS,
  trusted from LiteLLM through `GPU_HOST_CA_BUNDLE`.
- Presidio PII masking guardrails, internal-only SearXNG search, and the Xberg
  MCP document extractor with an isolated, DNS-restricted egress path.
- pgvector store with opt-in Xberg auto-indexing, and a development Qdrant
  semantic response cache.

### Observability

- OpenSearch, OpenSearch Dashboards, and Data Prepper as the default
  observability platform for logs, metrics, LiteLLM usage, tracing, alerting,
  and audit trails, with users, roles, and tenants.
- Prometheus with host, container, PostgreSQL, and blackbox exporters, and
  Grafana Alloy as the Docker log collector, scoped to the stack's Compose
  project.
- Optional `grafana` (Grafana and Loki) and `langfuse` profiles, management
  ROI dashboards, and a single alert-rule source in `grafana/alerting/`.

### Security and compliance

- Every image pinned by digest, with Trivy and CISA KEV image scanning,
  reviewed exceptions, SBOMs, licence evidence, and OCI labels on local
  images.
- The locally built images upgrade their Debian packages at build time, and
  the `litellm-pgvector` connector installs patched LiteLLM, FastAPI,
  Starlette, AnyIO, and python-multipart releases over its upstream pins
  (`pgvector/requirements-overrides.txt`), so the release image gate has no
  KEV or fixable Critical findings.
- Edge hardening against DDoS, MITM, and prompt injection: TLS policy, HSTS,
  per-client rate limits, and per-key defaults.
- Least-privilege observability database roles, restricted Docker socket
  access through socket proxies, and resource limits on every service.
- [Third-party licence register](docs/third-party-licences.md) with a drift
  check, [EU technical-control baseline](docs/eu-technical-controls.md), and
  the [dev-to-prod promotion register](docs/dev-to-prod-promotion-register.md).

### Operations

- `uv`-based maintenance scripts that log to the console and a private file,
  covering database backup and restore, LiteLLM upgrade compatibility checks,
  a regression suite, and rollback.
- Quarterly [operations game day](OPERATIONS-GAME-DAY.md) with a preflight
  check, and [hardware sizing](docs/hardware-sizing.md) for two-host
  deployments.

### Delivery and documentation

- Equivalent CI/CD on GitHub Actions and GitLab CI: hermetic validation,
  ShellCheck, Hadolint, Actionlint, Gitleaks, image and dependency
  vulnerability gates, and a development container build.
- Tag-triggered release publication of the source bundle and `SHA256SUMS`.
- Animated architecture diagrams generated from Mermaid sources, and a
  versioned documentation site built with Zensical and published to GitHub
  Pages or GitLab Pages.

[Unreleased]: https://github.com/bella-1337/effective-spoon/compare/v0.15.0...HEAD
[v0.15.0]: https://github.com/bella-1337/effective-spoon/compare/v0.14.1...v0.15.0
[v0.14.1]: https://github.com/bella-1337/effective-spoon/compare/v0.14.0...v0.14.1
[v0.14.0]: https://github.com/bella-1337/effective-spoon/compare/v0.13.0...v0.14.0
[v0.13.0]: https://github.com/bella-1337/effective-spoon/compare/v0.12.0...v0.13.0
[v0.12.0]: https://github.com/bella-1337/effective-spoon/compare/v0.11.0...v0.12.0
[v0.11.0]: https://github.com/bella-1337/effective-spoon/compare/v0.10.0...v0.11.0
[v0.10.0]: https://github.com/bella-1337/effective-spoon/compare/v0.9.1...v0.10.0
[v0.9.1]: https://github.com/bella-1337/effective-spoon/compare/v0.9.0...v0.9.1
[v0.9.0]: https://github.com/bella-1337/effective-spoon/compare/v0.8.0...v0.9.0
[v0.8.0]: https://github.com/bella-1337/effective-spoon/compare/v0.7.1...v0.8.0
[v0.7.1]: https://github.com/bella-1337/effective-spoon/compare/v0.7.0...v0.7.1
[v0.7.0]: https://github.com/bella-1337/effective-spoon/compare/v0.6.0...v0.7.0
[v0.6.0]: https://github.com/bella-1337/effective-spoon/compare/v0.5.1...v0.6.0
[v0.5.1]: https://github.com/bella-1337/effective-spoon/compare/v0.5.0...v0.5.1
[v0.5.0]: https://github.com/bella-1337/effective-spoon/compare/v0.4.1...v0.5.0
[v0.4.1]: https://github.com/bella-1337/effective-spoon/compare/v0.4.0...v0.4.1
[v0.4.0]: https://github.com/bella-1337/effective-spoon/compare/v0.3.1...v0.4.0
[v0.3.1]: https://github.com/bella-1337/effective-spoon/compare/v0.3.0...v0.3.1
[v0.3.0]: https://github.com/bella-1337/effective-spoon/compare/v0.2.1...v0.3.0
[v0.2.1]: https://github.com/bella-1337/effective-spoon/compare/v0.2.0...v0.2.1
[v0.2.0]: https://github.com/bella-1337/effective-spoon/compare/v0.1.1...v0.2.0
[v0.1.1]: https://github.com/bella-1337/effective-spoon/compare/v0.1.0...v0.1.1
[v0.1.0]: https://github.com/bella-1337/effective-spoon/releases/tag/v0.1.0
