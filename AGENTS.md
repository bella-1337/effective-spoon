# Agent instructions

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

Follow [SKILL.md](SKILL.md) for every change to this stack.

Before implementing a feature request, compare it with
[BerriAI Inference Stack](https://github.com/BerriAI/inference-stack). Then,
whether or not the reference has such a capability, research the current best
practice from primary sources (upstream documentation, OWASP, CIS, SRE
guidance). Then ask the user which approach to implement, following
[Reference stack](docs/reference-inference-stack.md#feature-requests).

Where an instruction for working on this repository calls for Claude Opus 5.5,
a Claude Code session may use the `opusplan` model setting instead: Opus while
planning, Sonnet while carrying out the plan. This applies to the agent's own
model only, not to the gateway's model names, such as `BEDROCK_MODELS` or
`MODEL_EFFORT_VARIANTS`.

Release only with `./scripts/maintenance.py release`, as in
[Cut a release](docs/development-workflow.md#cut-a-release): run
`./scripts/maintenance.py release prepare`, merge its pull request, then run
`./scripts/maintenance.py release tag` on the merged `master`. Never
create, move, or push a release tag with `git tag` or `git push`; a tag cut
before the changelog change is merged publishes a release whose changelog does
not record it, and a published tag can never be moved.

To make, change, export, or stitch the stack's demo videos, follow
[Demo videos](docs/demo-videos.md).

To give the documentation site a company's name, logo, or colours, follow
[Match the documentation site to company colours](docs/company-colours.md).

Keep the diagrams current. When a change adds, removes, renames, or reconnects
a service, network, profile, data store, external dependency, or flow step,
update the affected Mermaid sources in [diagrams/](diagrams/README.md) in the
same change. Use standard Mermaid syntax: the documentation site draws the
sources itself, and a new diagram also gets a section in `diagrams/README.md`,
or in `docs/dev/diagrams.md` when it shows only the development profile.

Keep the [visual guides](docs/visual-guides/README.md) current in the same way.
When a feature adds a service, profile, or request path, or changes what an end
user sees or should watch out for, follow
[Maintain the visual guides](docs/visual-guides/maintaining.md).

The documentation describes the production deployment. Put content that
applies only to the `dev` profile or its sub-profiles in `docs/dev/` (the
site's **Dev environment** tab), not in the production guides, as described
in [Dev environment pages](docs/documentation-site.md#dev-environment-pages).
Preview with `./scripts/maintenance.py docs serve`.

The Markdown guides are the reference text for agents and AI models. Five
core guides also have a plainer reader version in `docs-site/human/` at the
same path, which the site shows in their place: `README.md`, `docs/getting-started.md`, `OPERATIONS-GAME-DAY.md`,
`docs/presidio-guardrails.md`, and `docs/backup-and-restore.md`. When you change one of
them, update its reader version with the same facts, keep every heading, and
stamp it, as described in
[Reader versions](docs/documentation-site.md#reader-versions-and-copy-for-llm):

```sh
./scripts/maintenance.py docs human-stamp <path-of-changed-guide>
./scripts/maintenance.py docs human-status
```

Other guides have no reader version; do not add one.
