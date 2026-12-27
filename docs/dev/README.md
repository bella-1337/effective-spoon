# Dev environment

<span class="profile profile-dev">dev</span>

[← Back to the README](../../README.md#documentation)

The rest of this documentation describes the production deployment. This
section covers the development gateway (`dev` profile) and the features that
run only there. Read it when you run a development host, or when you work on a
capability before it is promoted to production through the
[dev-to-prod promotion register](../dev-to-prod-promotion-register.md).

Do not expose the `dev` profile or its logs to untrusted users: it logs
detailed debug output, and its features are not reviewed for production data.

## What the dev profile adds

| Feature | Guide |
| --- | --- |
| A second gateway, `litellm-dev`, with its own database (`litellm_dev`), hostname (`LITELLM_DEV_HOST`), and debug-oriented configuration | [Dev architecture](architecture.md) |
| Capability modules: embeddings, semantic cache, vector store, MCP tool filter, Xberg indexing, and the PII masking policy | [Capability modules](architecture.md#capability-modules) |
| The `eu-data-protection` policy, which masks PII in every request | [Dev PII masking policy](pii-policy.md) |
| The pgvector knowledge store, semantic MCP tool filtering, the semantic response cache, and Xberg auto-indexing | [Dev retrieval and caching](retrieval-and-caching.md) |
| BGE-M3 embeddings on the host's GPU, in the optional `bge-m3` profile | [On-host BGE-M3](bge-m3-on-host.md) |
| Adding any A2A agent behind the agent gateway and offering it in Open WebUI, with the user traced end to end | [Add an agent](add-an-agent.md) |
| An example A2A agent in the optional `agents` profile | [Example weather agent](agents.md) |
| A web page reader that runs JavaScript, offered as MCP tools, in the optional `browser` profile | [Shared web browser](browser.md) |
| The mock `test-model`, so development needs no GPU model server | [Promotion register](../dev-to-prod-promotion-register.md) |
| Variables used only by these services | [Dev environment variables](environment-variables.md) |
| Diagrams of the development profile and its flows | [Dev diagrams](diagrams.md) |

## Where to go next

The other pages of this tab are in three groups.

### Set up

Prepare and run a development host:

- [Start the dev profile](start.md): its hostname, starting and checking the
  development gateway, and the tested profile combinations.
- [Dev environment variables](environment-variables.md): the variables only
  the development services use.
- [Dev host budget](host-budget.md): CPU, memory, disk, and GPU for the
  development host.
- [Back up the dev databases](backups.md): the pgvector store in backups and
  restores.

### Capabilities

How the development gateway and its features work:

- [Dev architecture](architecture.md): the `dev` and `bge-m3` profiles, the
  development volumes, and the capability modules.
- [Dev PII masking policy](pii-policy.md): the `eu-data-protection` policy
  that masks every development request.
- [Dev retrieval and caching](retrieval-and-caching.md): embeddings, semantic
  MCP tool filtering, the semantic response cache, pgvector storage, and Xberg
  auto-indexing.
- <span class="profile profile-bge-m3">bge-m3</span> [On-host BGE-M3](bge-m3-on-host.md): BGE-M3 embeddings on the
  host's NVIDIA GPU.
- <span class="profile profile-agents">agents</span> [Add an agent](add-an-agent.md): put any A2A agent
  behind the agent gateway, give it keys and grants, decide on personal data,
  and offer it in Open WebUI with the user traced to the agent's own model
  calls. [Example weather agent](agents.md) is the worked example.
- <span class="profile profile-browser">browser</span> [Shared web browser](browser.md): MCP tools that read
  public web pages after running their JavaScript.

### Reference

Look these up as you work:

- [Dev visual guide](visual-guide.md): a short picture guide for people who use
  the development gateway but do not run it.
- [Dev diagrams](diagrams.md): the development profile and its flows.
- [Dev-to-prod promotion register](../dev-to-prod-promotion-register.md): the
  development-only capabilities and their production promotion status.
