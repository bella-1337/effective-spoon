# Claude Code in VS Code

[← Back to the README](../README.md#documentation)

This guide shows how to use Claude Code in Visual Studio Code with this stack's
LiteLLM gateway instead of an Anthropic account. Your prompts go to the
gateway, which sends them to the regional models your organisation allows. The
gateway checks your key, applies the budget and the data-protection
guardrails, and records the spend.

Each project folder gets its own virtual key. This keeps spend, budgets, and
logs separate per project, and you can revoke one project's key without
touching the others. One command sets up a folder for you. Doing it by hand is
also covered below.

## What you get

Claude Code has three model sizes: Haiku, Sonnet, and Opus. In a folder set up
with this guide, each size uses one of the stack's
[Claude routers](data-sovereignty.md#claude-routers). A router reads each
request and sends it to the cheapest model that can handle it.

| In Claude Code | Uses this router | Good for |
| --- | --- | --- |
| Default model | `claude-router` | Everyday coding at the lowest cost |
| Haiku, and background tasks such as titles and summaries | `claude-router` | Quick, small requests |
| Sonnet (`/model sonnet`) | `claude-router-high-complexity` | Larger changes that need more thought |
| Opus (`/model opus`) | `claude-router-max-complexity` | The hardest work, where Opus is worth its price |

A new conversation starts on `claude-router`. Switch with `/model sonnet` or
`/model opus` when a task needs more, and back with `/model claude-router`.

If the gateway does not offer all three routers, the setup uses the closest
one it does offer. For example, without `claude-router-max-complexity`, Opus
uses `claude-router-high-complexity`. If it offers none, the setup stops and
tells you to ask your administrator (see
[For administrators](#for-administrators)).

## Before you start

You need:

- **VS Code** with the **Claude Code** extension from the Marketplace.
- **uv**, which runs the setup script. On Windows, in PowerShell:

    ```powershell
    winget install --id=astral-sh.uv -e
    ```

    On macOS or Linux, see the
    [uv installation page](https://docs.astral.sh/uv/getting-started/installation/).
    The script installs its own Python and libraries the first time it runs.
- **Git for Windows** on Windows, which Claude Code needs anyway.
- A copy of this repository, or just its `clients/claude-code-vscode.py` and
  `clients/claude-code-vscode.py.lock` files.
- **From your administrator:**
    - The gateway address, for example `https://llm.ai.corp.example` for
      production or `https://llm-dev.ai.corp.example` for development.
    - Either a virtual key for the project, or your own LiteLLM key that may
      create keys (see [Option B](#option-b-create-the-folders-key-yourself)).
    - If the gateway uses a certificate from an internal or `mkcert` authority:
      that authority's public certificate, for example `rootCA.pem`. You never
      need its private key.

## Set up a project folder

Close the folder in VS Code first. Then open PowerShell (or a terminal on macOS
or Linux) in the repository folder and run one of the two options below.

### Option A: use a key you were given

```powershell
uv run clients\claude-code-vscode.py setup C:\code\my-project --gateway https://llm.ai.corp.example
```

The script asks for the key. What you type is hidden.

### Option B: create the folder's key yourself

If your LiteLLM user may create keys, the script can make a new key just for
this folder:

```powershell
uv run clients\claude-code-vscode.py setup C:\code\my-project --gateway https://llm.ai.corp.example --create-key --max-budget 50 --budget-duration 30d
```

The script asks for your own LiteLLM key, uses it once to create the folder's
key, and does not store it. The new key:

- can use only the Claude routers, nothing else on the gateway;
- has a budget, 50 USD every 30 days unless you set `--max-budget` and
  `--budget-duration`;
- is named after the folder, for example `claude-code-my-project-3f9c2a1b7d4e`,
  so it is easy to find in the LiteLLM Admin UI.

Add `--team-id <team>` to charge the key to a LiteLLM team. With an admin key,
`--user-id <user>` sets who owns it.

### If the gateway's certificate is internal

Add the authority's certificate, so that both the script and Claude Code trust
the gateway:

```powershell
uv run clients\claude-code-vscode.py setup C:\code\my-project --gateway https://llm.ai.corp.example --ca-file C:\certs\rootCA.pem
```

If you see "the gateway's TLS certificate is not trusted", this is the fix.
Never turn certificate checks off instead.

### What the script does

1. Checks the key with the gateway and finds which routers it may use.
2. Sends one short test request ("Reply with the word ready.") through
   `claude-router`. Skip this with `--no-test`.
3. Stores the key in your computer's credential store: **Windows Credential
   Manager** on Windows, Keychain on macOS, or the Secret Service on Linux.
   The key is not written into the project folder.
4. Copies itself to a fixed place in your user profile
   (`%LOCALAPPDATA%\litellm-claude-code\` on Windows), so it keeps working when
   you move or update the repository.
5. Writes the folder's Claude Code settings, `.claude\settings.local.json`:
    - the gateway address;
    - the router for each model size;
    - an `apiKeyHelper` command, through which Claude Code reads the key from
      the credential store when it needs it;
    - `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`, so Claude Code sends no
      telemetry or error reports to Anthropic and only the gateway sees your
      work. It also stops Claude Code's own update checks; the VS Code
      Marketplace still updates the extension.

    Anything else already in that file stays as it was.
6. Tells Git to ignore `.claude/settings.local.json`, in the clone's own
   `.git/info/exclude`, so it is never committed. Your `.gitignore` is not
   changed.
7. Sets `"claudeCode.disableLoginPrompt": true` in the folder's
   `.vscode\settings.json`, so the extension does not ask you to sign in to
   Anthropic. Skip this with `--no-vscode-settings`. If that file has comments,
   the script leaves it alone and tells you to add the line yourself.

If no credential store is available (for example on a Linux server without a
desktop), the key goes into `settings.local.json` itself, readable only by
you. You can choose this on purpose with `--key-store file`.

## Check that it works

1. Open the folder in VS Code (**File > Open Folder**).
2. Open Claude Code and trust the folder when it asks.
3. Type `/status`. It should show the gateway address as the Anthropic base
   URL, and `claude-router` as the model.
4. Ask something small, such as "What does this project do?"

From PowerShell you can also see the routers, the key's name, and the spend so
far:

```powershell
uv run clients\claude-code-vscode.py status C:\code\my-project
```

```text
Folder:   C:\code\my-project
Gateway:  https://llm.ai.corp.example
Default:  claude-router
Haiku:    claude-router
Sonnet:   claude-router-high-complexity
Opus:     claude-router-max-complexity
Key:      claude-code-my-project-3f9c2a1b7d4e in Windows Credential Manager
Routers:  claude-router, claude-router-high-complexity, claude-router-max-complexity
Spend:    1.50 USD of 50.0 USD per 30d
```

## More projects

Run `setup` once for each folder. Every folder gets its own key and settings.
Settings apply to the folder you open in VS Code, so open the project folder
itself, not a parent folder that contains several projects.

## Change or remove a folder's setup

- **New key or a different gateway:** run `setup` again for the folder. It
  replaces the stored key and its own settings.
- **Remove the setup:** this deletes the stored key and the gateway settings,
  and keeps your other settings:

    ```powershell
    uv run clients\claude-code-vscode.py remove C:\code\my-project
    ```

- **Remove and revoke the key on the gateway**, for example when a project
  ends. The script asks for your LiteLLM key to do this:

    ```powershell
    uv run clients\claude-code-vscode.py remove C:\code\my-project --revoke
    ```

## Set up by hand

If you cannot run the script, create `.claude\settings.local.json` in the
project folder yourself. Replace the address and the key:

```json
{
  "model": "claude-router",
  "env": {
    "ANTHROPIC_BASE_URL": "https://llm.ai.corp.example",
    "ANTHROPIC_AUTH_TOKEN": "<the folder's virtual key>",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL": "claude-router",
    "ANTHROPIC_DEFAULT_SONNET_MODEL": "claude-router-high-complexity",
    "ANTHROPIC_DEFAULT_OPUS_MODEL": "claude-router-max-complexity",
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"
  }
}
```

For an internal certificate, also add
`"NODE_EXTRA_CA_CERTS": "C:\\certs\\rootCA.pem"` to `env`. Then add
`.claude/settings.local.json` to the project's `.gitignore`, so the key is
never committed. Never put the key in `.claude\settings.json`, which is meant
to be shared.

## Troubleshooting

| What you see | What to do |
| --- | --- |
| `HTTP 401` from the script, or an authentication error in Claude Code | The key is wrong, expired, or revoked. Run `setup` again with a valid key. |
| Claude Code still asks you to sign in | Check that `.vscode\settings.json` has `"claudeCode.disableLoginPrompt": true`, or add it to your VS Code user settings. Reload the window. |
| `/status` does not show the gateway | You opened a different folder from the one you set up. Open the project folder itself. |
| A warning that `ANTHROPIC_AUTH_TOKEN` or `ANTHROPIC_API_KEY` is set | One of these in your Windows environment overrides the folder's key. Remove it under **Edit environment variables for your account**, then restart VS Code. |
| "There's an issue with the selected model" | The key may not use that router. Run `status`, and ask your administrator to allow the router or to turn it on. |
| `the gateway's TLS certificate is not trusted` | Run `setup` again with `--ca-file`. |
| `budget exceeded` from the gateway | The folder's budget is used up for this period. Wait for the period to end, or ask for a larger budget. |
| The key cannot be read after you cleaned uv's cache | Run any `uv run clients\claude-code-vscode.py` command once with network access, or run `setup` again. |
| `uv is not on PATH` | Reinstall uv and open a new terminal, or use `--key-store file`. |

## For administrators

- **Turn the routers on.** A router exists only when its
  `CLAUDE_ROUTER_*DEFAULT_MODEL` is set in `.env`. See
  [Claude router](data-sovereignty.md#claude-routers) for the tiers and a
  cost-effective example.
- **Hand out keys.** Either create one key per project in the Admin UI
  (**Virtual Keys > Create New Key**) and limit it to the three routers, or
  let developers create their own with `--create-key`. A LiteLLM internal user
  can create keys for themselves; their keys count against their own budget
  (`default_internal_user_params` in `litellm/config.base.yaml`). Keys created
  without limits get the defaults in `default_key_generate_params`.
- **Follow spend per project.** Keys made by the script are named
  `claude-code-<folder>-<hash>`, carry `created_by: claude-code-vscode` in
  their metadata, and show up under that name in the Admin UI and the LiteLLM
  cost dashboard in Grafana. Only the folder name is sent to the gateway,
  never its full path.
- **Revoke a key** in the Admin UI, or have its owner run `remove --revoke`.
- **Production or development.** Give developers the production gateway
  (`LITELLM_PROD_HOST`) for real work. The development gateway
  (`LITELLM_DEV_HOST`) has its own database and keys, so a production key does
  not work there.
- **Data protection still applies.** Prompts from Claude Code pass the same
  Presidio and prompt-injection guardrails, region lock, and logging rules as
  any other request (see [Presidio guardrails](presidio-guardrails.md)).
- **Reference stack.** BerriAI's Inference Stack (v0.4.0) has no Claude Code
  or editor setup; it only says to create a key in the LiteLLM UI. This stack
  adds a standalone uv script, so developers can set up their own computers,
  including Windows ones, without access to the stack host.
