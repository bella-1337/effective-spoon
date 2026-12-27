# Claude Code managed settings

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

[← Back to the README](../README.md#documentation). Run all commands from the repository root.

`tools/claude_code_managed_settings.py` sets up Claude Code in two parts:

| Part | File | Holds |
| --- | --- | --- |
| Machine | `managed-settings.json`, deployed by an administrator | The gateway and the [Claude routers](claude-routers.md), which users cannot override. No key |
| Project folder | `.claude/settings.local.json` in the folder | The command that fetches that folder's key, on Windows from KeePass. Not the key itself |

Each folder has its own virtual key, so spend, budgets, and revocation are per
folder. To set up a folder without managed settings, see
[Claude Code in VS Code](claude-code-vscode.md).

The script needs Python 3.11 or later and nothing else: no `uv` and no
packages. It does not call the gateway or handle a key.

## 1. Create the managed settings

This writes a file to deploy. To set up the machine you are on directly, leave
out `--output`: see [Deploy the managed settings](#2-deploy-the-managed-settings).

```sh
python3 tools/claude_code_managed_settings.py --output managed-settings.json
```

The gateway hostname (`LITELLM_PROD_HOST`) and the enabled routers (those with
a `CLAUDE_ROUTER_*DEFAULT_MODEL`) come from `.env`. Create the file again when
either changes.

| Option | Use |
| --- | --- |
| `--target-os windows` | The system the file is for: `windows`, `macos`, or `linux`. The default is the system you run the script on |
| `--profile dev` | Use the `dev` gateway's hostname |
| `--gateway-url URL` | Use this HTTPS address instead of the `.env` hostname |
| `--routers NAME[,NAME...]` | Offer these routers instead of the ones `.env` enables |
| `--marketplace NAME=URL` | Register this [plugin marketplace](#plugins-and-skills) instead of the gateway's, or `none` |
| `--strict` | Add the [strict lockdown](#strict-lockdown) |
| `--output FILE` | Write this file, or `-` for standard output. The default is the [managed settings path](#2-deploy-the-managed-settings) of the system you run the script on; for another system, `--output` is required |
| `--force` | Replace an existing output file |
| `--api-key-helper COMMAND` | Also set one key command for the whole machine. Off by default, because each folder has its own |

With both `--gateway-url` and `--routers`, the script does not read `.env`, so
you can copy it to a machine without this repository.

## What the file sets

| Setting | Effect |
| --- | --- |
| `ANTHROPIC_BASE_URL`, `allowedProviders: ["customEndpoint"]` | Sends requests to the gateway and refuses any other endpoint, including Anthropic directly |
| `requiredMinimumVersion: "2.1.314"` | Refuses to start older versions, which ignore some of these settings |
| `ANTHROPIC_DEFAULT_<ALIAS>_MODEL` | Maps Haiku, Sonnet, and Opus to the three routers, with labels for the model picker. The alias of a router that is off uses the next cheaper enabled router, or else the cheapest enabled one |
| `availableModels`, `availableModelsMatch: "exact"`, `enforceAvailableModels` | Allows only the enabled routers, also for the Default choice and subagents |
| `model` | Starts sessions on the cheapest enabled router |
| `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC` | Stops telemetry and error reports to Anthropic. It also stops automatic updates, so distribute Claude Code updates yourself |

### Plugins and skills

The file registers the gateway's own marketplace,
`https://<gateway>/claude-code/marketplace.json`, under the name `litellm`.
Claude Code then lists its plugins, and the skills in them, in the **Discover**
tab of `/plugin`; people install one with `/plugin install <name>@litellm`.
Nothing is installed automatically.

An administrator adds plugins in the LiteLLM admin UI under **Skills**; until
then the list is empty. LiteLLM serves only the list. Claude Code downloads
each plugin from its own source, such as GitHub, so the machine must reach that
source. Anyone who can reach the gateway can read the list without a key, so
put nothing confidential in names or descriptions.

For another marketplace, give the name from its `marketplace.json` and an HTTPS
address ending in `.json` (a marketplace file) or `.git` (a repository):

```sh
python3 tools/claude_code_managed_settings.py \
  --marketplace acme-tools=https://git.example.test/tools/plugins.git \
  --output managed-settings.json
```

Without `--strict`, people can still add other marketplaces themselves.

### Security settings

These are always on:

| Setting | Effect | Reason |
| --- | --- | --- |
| `permissions.deny` | Claude's file tools cannot read or change `.env` files, private keys, cloud and registry credentials, or KeePass databases; Claude cannot run KPScript. `.env.example` stays readable | Secrets stay out of prompts |
| `permissions.ask` | Asks before `git push`, `git reset --hard`, `git clean`, publishing packages or images, and Terraform or Kubernetes changes that destroy or apply | A person approves actions that leave the machine or are hard to undo |
| `disableBypassPermissionsMode` | Turns off `--dangerously-skip-permissions` | Approvals cannot be skipped |
| `blockWritesOutsideWorkingDirectories` | The file tools change only the project. Claude's own worktree tools are off | Least privilege |
| `sandbox.enabled` | Isolates shell commands on macOS, Linux, and WSL2. Native Windows has no sandbox, so the Windows file leaves it out | Limits what a misled command can reach |
| `enableAllProjectMcpServers: false`, `disableSideloadFlags`, `disableCommandPluginSources` | Each project MCP server needs approval; plugins cannot be loaded by command-line flag or installed by running a command | Supply chain |
| `disableRemoteControl`, `disableClaudeAiConnectors`, `enableArtifact: false`, `syncClaudeAiSkills` and `syncClaudeAiPlugins: false` | Turns off features that go through claude.ai | Code and prompts stay on the gateway path |
| `cleanupPeriodDays: 14` | Deletes session transcripts, which are plain text, after 14 days; older sessions cannot be resumed | Data minimisation |

Command rules match a command as it is usually written: `git -C . push` is not
matched, and a program that Claude runs can still open a denied file. The
sandbox limits this where it exists. On Windows, use WSL2 for work that needs
that isolation.

### Strict lockdown

`--strict` also allows only what an administrator approves:

| Setting | Effect |
| --- | --- |
| `allowManagedPermissionRulesOnly` | Ignores permission rules in users' and projects' files |
| `allowManagedHooksOnly`, `disableSkillShellExecution` | Runs only managed hooks, and no shell commands inside users' skills |
| `allowManagedMcpServersOnly`, `allowedMcpServers: []` | Blocks every MCP server a user adds |
| `strictKnownMarketplaces` | Allows only the marketplace registered above and blocks every other one, including Anthropic's |
| `disableAutoMode` | Turns off auto mode, so people approve actions themselves |
| `sandbox.failIfUnavailable`, `allowUnsandboxedCommands: false` | On macOS and Linux, Claude Code does not start without the sandbox, and no command runs outside it |

To approve an MCP server, another marketplace, or a hook, add it to the generated
file before you deploy it. For the gateway's own
[MCP tools](entra-sso-and-scim.md#sign-in-to-mcp-tools), set
`allowedMcpServers` to `[{"serverUrl": "https://<LITELLM_PROD_HOST>/*"}]`. Try `--strict` with a small group first.

These settings are controls in the client, not a security boundary: someone
with administrator rights on the machine can remove them. The gateway enforces
the key's allowed models and budget.

## 2. Deploy the managed settings

Claude Code reads managed settings from:

| System | Path |
| --- | --- |
| macOS | `/Library/Application Support/ClaudeCode/managed-settings.json` |
| Linux and WSL | `/etc/claude-code/managed-settings.json` |
| Windows | `C:\Program Files\ClaudeCode\managed-settings.json` |

Use device management for more than one machine. To set up only the machine you
are on, run the script as an administrator without `--output`. It writes to the
path above, creates the folder if needed, and does not replace an existing file
without `--force`. On macOS and Linux:

```sh
sudo python3 tools/claude_code_managed_settings.py
```

On Windows, in an administrator terminal:

```powershell
python tools\claude_code_managed_settings.py
```

If the machine already has a `managed-settings.json`, do not overwrite it. Put
this file in the `managed-settings.d/` folder next to it, for example as
`50-litellm.json`. Claude Code merges the two; lists such as `availableModels`
combine, so check that the existing file does not allow other models.

Two other sources can change the result:

- **Settings from the claude.ai admin console or MDM** rank above the file. By
  default Claude Code then ignores most of the file.
  Deliver these settings through that source instead.
- **`forceLoginMethod` or `forceLoginOrgUUID`** in any managed source blocks
  gateway keys. Remove them.

## 3. Give a folder its key

Create a virtual key for the person and folder, as in
[Create a key for the folder](claude-code-vscode.md#1-create-a-key-for-the-folder).
Deploy the managed settings first: without them, Claude Code sends the folder's
key to Anthropic instead of the gateway.

### KeePass on Windows

Each machine needs KeePass in its default folder,
`C:\Program Files\KeePass Password Safe 2`, and its
[KPScript](https://keepass.info/help/v2_dev/scr_sc_index.html) plugin,
`KPScript.exe`, in the same folder. KPScript is a separate download; get your
organization's approval before installing it.

Each person creates one KeePass database, used only for their Claude Code keys:

1. Save it as `litellm-claude-code.kdbx` in the user profile folder
   (`%USERPROFILE%`).
2. For the master key, select only **Windows user account** (under the expert
   options), with no password or key file.
3. Add one entry per project folder, with the title
   `litellm-claude-code-<folder name>` and that folder's key as its password.

Then set up each folder. For `payments-api`, this uses the entry
`litellm-claude-code-payments-api`:

```powershell
python tools\claude_code_managed_settings.py --folder C:\src\payments-api
```

Use `--keepass-entry TITLE` for another title, for example when two folders
have the same name. Each title must be unique: if several entries match, the
first one KeePass returns is used. To replace a key, edit its entry instead of
adding another.

The command opens this database without a prompt, so any program running as that
user can too. Do not use a personal KeePass database for it. If the Windows
account is deleted the database cannot be opened; create a new key then.

### macOS and Linux

Give the command that prints the folder's key. With the macOS Keychain, the
first command prompts for the key:

```sh
security add-generic-password -a "$USER" -s litellm-claude-code-payments-api -w
python3 tools/claude_code_managed_settings.py --folder ~/src/payments-api \
  --api-key-helper 'security find-generic-password -s litellm-claude-code-payments-api -w'
```

On Linux with Secret Service, use `secret-tool store --label="LiteLLM" service
litellm-claude-code-payments-api` and `secret-tool lookup service
litellm-claude-code-payments-api`.

### What changes in the folder

The script adds `apiKeyHelper` to `.claude/settings.local.json` and keeps the
other settings in it. It stops if the file already holds a key in
`ANTHROPIC_AUTH_TOKEN` or `ANTHROPIC_API_KEY`, because Claude Code would use
that key first: remove it, then run the script again. Add
`.claude/settings.local.json` to the project's `.gitignore`; it holds no key,
but its command is for one person's machine.

## 4. Check the connection

Open the folder in Claude Code and accept the trust prompt; the key command
does not run before that. `/status` shows the gateway as the base URL, the
`apiKeyHelper`, and managed settings among the setting sources. `/model` lists
only the router labels.

A folder without a key cannot use the gateway. If the person is signed in to
claude.ai, Claude Code sends that login to the gateway, which rejects it; sign
out with `/logout`.

## Troubleshooting

- **`Your apiKeyHelper script is failing`:** run the command from
  `.claude/settings.local.json` in a terminal. It must print the key and
  nothing else. With KeePass, check the KPScript location, the database name,
  and the entry title.
- **`401`:** the folder has no key yet, or its key is wrong, expired, or revoked.
- **A certificate error:** the machine does not trust the gateway's
  certificate authority. Add it to the system trust store, or set
  `NODE_EXTRA_CA_CERTS` to its CA file.
- **A context-size warning for a router:** see the
  [VS Code guide](claude-code-vscode.md#troubleshooting).

## Sources

The BerriAI Inference Stack documents no Claude Code setup. The security
settings follow the controls in Claude Code's
[administrator guide](https://code.claude.com/docs/en/admin-setup) and OWASP's
[AI Agent Security Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/AI_Agent_Security_Cheat_Sheet.html);
neither publishes a complete recommended file, so the selection is this
stack's own. The rest follows Claude
Code's [managed settings](https://code.claude.com/docs/en/managed-settings),
[settings reference](https://code.claude.com/docs/en/settings-reference),
[model configuration](https://code.claude.com/docs/en/model-config), and
[LLM gateway rollout](https://code.claude.com/docs/en/llm-gateway-rollout)
documentation, read on 24 December 2026.
