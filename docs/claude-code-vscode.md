# Claude Code in VS Code

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

[← Back to the README](../README.md#documentation). Run all commands from the repository root.

Commands that use hostname variables such as `$LITELLM_PROD_HOST` expect them
to be loaded first with `eval "$(python3 scripts/maintenance.py env)"`;
see [Public hostnames and `STACK_DOMAIN`](getting-started.md#public-hostnames-and-stack_domain).

The Claude Code extension for VS Code can send all of its requests through the
gateway instead of to Anthropic. Each project folder gets its own virtual key
and its own settings file, so spend, budgets, and revocation are per folder,
and the three [Claude routers](claude-routers.md) take the places of Haiku,
Sonnet, and Opus in the extension's model picker.

The [coding request path diagram](../diagrams/README.md#coding-request-path)
shows the route a request takes.

## How it fits together

| Piece | Where | Holds |
| --- | --- | --- |
| Virtual key | LiteLLM, one per folder | Allowed models (the three routers only), budget, expiry |
| `.claude/settings.local.json` | The project folder, never committed | Gateway URL, the folder's key, and the model mapping |
| `.vscode/settings.json` | The project folder | `claudeCode.disableLoginPrompt`, no secrets |

The extension reads the same settings files as the Claude Code CLI. The
`.local` file applies to that folder only and wins over the shared
`.claude/settings.json` and the user's `~/.claude/settings.json`; only managed
settings and command-line flags rank above it. Do not put the gateway or key in
`~/.claude/settings.json`: every folder would then share one key.

| Picker entry | Gateway model | For |
| --- | --- | --- |
| Haiku | `claude-router` | Everyday coding, at the lowest cost; also Claude Code's background tasks |
| Sonnet | `claude-router-high-complexity` | Larger changes that need deeper thinking |
| Opus | `claude-router-max-complexity` | The hardest work; also the planning half of `opusplan` |

Each router still classifies every request and picks the model for its tier,
as described in [How the routers work](claude-routers.md#how-the-routers-work).
A router that is not configured does not exist on the gateway, so map only the
routers your `.env` enables.

## 1. Create a key for the folder

An administrator creates one key per person and folder on the production
gateway, limited to the router names. The routers choose their tier models
inside the gateway, so the key needs only the router names. In the admin UI,
use **Virtual Keys** and **Create New Key**, or the API:

```sh
read -rs LITELLM_MASTER_KEY   # paste the master key; it is not echoed
curl --fail --silent "https://$LITELLM_PROD_HOST/key/generate" \
  -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "key_alias": "claude-code-alice-payments-api",
    "models": ["claude-router", "claude-router-high-complexity", "claude-router-max-complexity"],
    "metadata": {"tags": ["claude-code", "project:payments-api"]},
    "max_budget": 50,
    "budget_duration": "30d",
    "duration": "90d"
  }'
unset LITELLM_MASTER_KEY
```

Name the alias after the person and the folder, so spend logs and the
[cost dashboard](observability.md) show which folder spent what. Keys created
without explicit limits get the stack's defaults (`max_parallel_requests: 32`,
`rpm_limit: 1200`, from `default_key_generate_params`), well above a busy
coding agent. Hand the key over through your secrets channel, never in a chat
message or ticket, and revoke it when the folder is retired.

## 2. Write the folder's settings

In the project folder, write `.claude/settings.local.json` with the key read
from the terminal, so it never appears in shell history:

```sh
cd ~/src/payments-api
mkdir -p .claude
read -rs CLAUDE_FOLDER_KEY   # paste the folder's key; it is not echoed
( umask 077; jq -n \
  --arg url "https://$LITELLM_PROD_HOST" \
  --arg key "$CLAUDE_FOLDER_KEY" \
  '{
    env: {
      ANTHROPIC_BASE_URL: $url,
      ANTHROPIC_AUTH_TOKEN: $key,
      ANTHROPIC_DEFAULT_HAIKU_MODEL: "claude-router",
      ANTHROPIC_DEFAULT_HAIKU_MODEL_NAME: "Claude router",
      ANTHROPIC_DEFAULT_HAIKU_MODEL_DESCRIPTION: "Everyday coding, lowest cost",
      ANTHROPIC_DEFAULT_SONNET_MODEL: "claude-router-high-complexity",
      ANTHROPIC_DEFAULT_SONNET_MODEL_NAME: "Claude router, high complexity",
      ANTHROPIC_DEFAULT_SONNET_MODEL_DESCRIPTION: "Larger changes, deeper thinking",
      ANTHROPIC_DEFAULT_OPUS_MODEL: "claude-router-max-complexity",
      ANTHROPIC_DEFAULT_OPUS_MODEL_NAME: "Claude router, max complexity",
      ANTHROPIC_DEFAULT_OPUS_MODEL_DESCRIPTION: "Hardest work, uses Opus",
      CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC: "1"
    },
    model: "haiku"
  }' > .claude/settings.local.json )
unset CLAUDE_FOLDER_KEY
grep -qxF '.claude/settings.local.json' .gitignore 2>/dev/null \
  || echo '.claude/settings.local.json' >> .gitignore
```

On a machine with [managed settings](claude-code-managed-settings.md), the
gateway and routers are already set. Do not store the key in this file there:
[give the folder a key command](claude-code-managed-settings.md#3-give-a-folder-its-key)
instead, which reads the key from KeePass on Windows.

What each setting does:

- `ANTHROPIC_BASE_URL` sends every request to the gateway's `/v1/messages`.
- `ANTHROPIC_AUTH_TOKEN` sends the folder's key as `Authorization: Bearer`,
  which LiteLLM accepts.
- `ANTHROPIC_DEFAULT_<ALIAS>_MODEL` maps each picker entry to a router, and
  the `_NAME` and `_DESCRIPTION` variables label it in the picker.
- `model: "haiku"` starts new sessions on `claude-router`; pick another entry
  with `/model` or the model name in the prompt box.
- `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC` stops telemetry, error reports,
  and update checks going to Anthropic, so prompts and code reach only the
  gateway. It also turns off the extension's automatic updates; update it
  from VS Code instead.

Claude Code adds `.claude/settings.local.json` to your global Git excludes
only when it writes the file itself; the last line above also adds it to the
project's `.gitignore`. Never put the key in the shared `.claude/settings.json`
or in VS Code's `claudeCode.environmentVariables`, which can be committed or
synced.

## 3. Stop the login prompt

Settings in a project folder apply only after the folder is trusted, so the
extension can ask you to sign in to Anthropic first. Turn that off for this
folder in `.vscode/settings.json`:

```json
{
  "claudeCode.disableLoginPrompt": true
}
```

Open the folder in VS Code, open Claude Code, and accept the trust prompt for
the folder.

## 4. Check the connection

In the Claude Code panel, run `/status`: it shows the gateway as the base URL
and `.claude/settings.local.json` among the settings sources. Open the model
picker (click the model name in the prompt box, or type `/model`) and check
that the three router labels are listed.

From a terminal, the same key and router answer on the Messages API:

```sh
read -rs CLAUDE_FOLDER_KEY
curl --fail --silent "https://$LITELLM_PROD_HOST/v1/messages" \
  -H "Authorization: Bearer $CLAUDE_FOLDER_KEY" \
  -H "anthropic-version: 2023-06-01" \
  -H "Content-Type: application/json" \
  -d '{"model": "claude-router", "max_tokens": 64,
       "messages": [{"role": "user", "content": "Reply with OK."}]}'
unset CLAUDE_FOLDER_KEY
```

The key's spend then appears under its alias in LiteLLM and in the Grafana
cost dashboard.

## Data protection

The production gateway attaches no PII masking policy (see
[Presidio PII masking and guardrails](presidio-guardrails.md)), so code and
prompts reach the regional provider unmasked. On the `dev` gateway, masked
tokens are not restored on `/v1/messages`, the API Claude Code uses, so
answers can contain tokens such as `<PERSON_1>`. Every request still stays
inside `DATA_SOVEREIGNTY_REGION`: the routers only choose between models that
passed the [region check](data-sovereignty.md#claude-routers).

## Troubleshooting

- **The extension still asks you to sign in:** check `.vscode/settings.json`
  and that the folder is trusted; reload the window.
- **`401` or `Authentication Error`:** the key is wrong, expired, or revoked.
  `/status` shows which settings file supplied it.
- **`key not allowed to access model`:** the picker entry names a router your
  `.env` does not enable, or the key lacks it. Map only enabled routers.
- **`Unexpected value(s)` or `Extra inputs are not permitted`:** the gateway
  rejected a pre-release Anthropic feature. Add
  `"CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS": "1"` to the `env` block.
- **A context-size warning for a router:** Claude Code does not recognise the
  router names and assumes a 1M-token window. Set `CLAUDE_CODE_MAX_CONTEXT_TOKENS`
  in the `env` block to the smallest context window of the models the routers
  use.

The Claude Code documentation covers these settings in
[Settings](https://code.claude.com/docs/en/settings),
[LLM gateway](https://code.claude.com/docs/en/llm-gateway-connect),
[Model configuration](https://code.claude.com/docs/en/model-config), and
[VS Code](https://code.claude.com/docs/en/vs-code); LiteLLM's side is in its
[Claude Code quickstart](https://docs.litellm.ai/docs/tutorials/claude_responses_api).
