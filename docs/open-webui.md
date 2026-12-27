# Open WebUI

<span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span>

[← Back to the README](../README.md#documentation). Run all commands from the repository root.

[Open WebUI](https://docs.openwebui.com/) is a chat interface for people who
do not use an API client or a coding agent. The stack runs it as the optional
`openwebui` profile. It reaches the region-locked **production** gateway on the
internal network and shows only the models that its virtual key may use.

The production gateway attaches no PII masking policy (the `pii-policy`
capability is development-only; see
[Presidio PII masking and guardrails](presidio-guardrails.md)), so chats, and
any personal data in them, reach the provider unmasked.

Open WebUI forwards each signed-in person to LiteLLM. LiteLLM's spend logs,
customer budgets, and gateway spans then name the person, not the shared
Open WebUI key. LiteLLM documents this
[Open WebUI integration](https://docs.litellm.ai/docs/tutorials/openweb_ui).

## Architecture

The [Open WebUI profile diagram](../diagrams/README.md#open-webui-profile)
shows these services and the forwarded identity.

| Service | Role | Networks | Data |
| --- | --- | --- | --- |
| `openwebui-preflight` | One-shot check of the profile's secrets, virtual key, and first administrator | none | None |
| `openwebui-db-init` | One-shot creation of the `openwebui` role and database in the shared PostgreSQL; idempotent, and resets the role's password on every start | `internal` | None |
| `openwebui` | Open WebUI web application and API on port 8080 | `edge`, `internal`, `xberg-sandbox` | `openwebui` database in `pg-data`; `openwebui-data` volume |
| `openwebui-xberg` | Xberg REST API on port 8000 that extracts uploaded files ([Uploaded files](#uploaded-files)) | `xberg-sandbox` | None |

- Traefik routes `https://$OPENWEBUI_HOST` to Open WebUI. No host port is
  published.
- Open WebUI calls `http://litellm-prod:4000/v1` directly with
  `OPENWEBUI_LITELLM_API_KEY`, not through Traefik. Ollama and every other
  model source are off.
- `OFFLINE_MODE=true`: no update checks and no Hugging Face downloads. The image
  already contains its document-embedding model
  (`sentence-transformers/all-MiniLM-L6-v2`) and speech-to-text model
  (`faster-whisper-base`), so uploads and voice input run on the host.
  Uploaded files are extracted by `openwebui-xberg`, also on the host.
  Community sharing and telemetry are off.
- The `openwebui` role owns only the `openwebui` database. It cannot connect to
  `litellm_prod` or `litellm_dev`.
- Open WebUI's [tools](#tools) are web search against the stack's SearXNG and
  Xberg extraction through the production gateway's MCP endpoint. Its
  [uploaded files](#uploaded-files) are extracted by `openwebui-xberg` in the
  Xberg sandbox.
- The profile needs `prod`. Open WebUI starts without a healthy gateway and
  lists its models once `litellm-prod` answers. Neither gateway depends on
  Open WebUI.

### Reference stack

The BerriAI Inference Stack (v0.4.2, commit `7fe86fc`, 26 November 2026) has
no Open WebUI and forwards no user identity; its chat interface is LiteLLM's
built-in Chat, which this stack also keeps (`enable_chat_ui`). This profile
follows LiteLLM's own Open WebUI tutorial for the forwarding and adds the
Traefik header strip, which the tutorial does not cover. The reference has no
search or MCP tools either, so the [tools](#tools) are this stack's own. See
[Reference stack](reference-inference-stack.md).

## User forwarding

With `ENABLE_FORWARD_USER_INFO_HEADERS=true`, Open WebUI adds these headers to
every model request:

| Header | Value | LiteLLM use (`user_header_mappings` in `litellm/config.base.yaml`, shared by both gateways) |
| --- | --- | --- |
| `X-OpenWebUI-User-Id` | Open WebUI user ID (a UUID) | `internal_user`: the request's `user` in `LiteLLM_SpendLogs` |
| `X-OpenWebUI-User-Email` | The user's email address | `customer`: the request's `end_user`, created in `LiteLLM_EndUserTable` on first use |
| `X-OpenWebUI-User-Name`, `-Role` | Display name and Open WebUI role | Not mapped |

Unless you [forward each person's Entra token](#forward-each-persons-entra-token),
the key still decides what a request may do. Its model list, budget, and rate
limits apply to every Open WebUI user. The forwarded user only changes how
LiteLLM attributes and logs the request.

- **Per-user spend.** Grafana's **Open WebUI Spend per Person** dashboard, in
  the **Open WebUI** folder, shows each person's spend, requests, and tokens.
  You can also
  filter LiteLLM's spend logs or usage pages by `end_user` (email) or `user`
  (ID). [Xberg tool calls](#tools) carry `end_user` only.
- **Per-person budgets.** Create a LiteLLM customer with the person's email
  and a budget (`POST /customer/new` or the admin UI). That budget applies to
  their Open WebUI requests on top of the key's.
- **Per-person models.** Set `models` on that customer; see
  [Give people models](#give-people-models).
- **LiteLLM teams do not apply.** Every chat counts against Open WebUI's key,
  so the teams that [Microsoft Entra SSO and group sync](entra-sso-and-scim.md)
  creates do not limit Open WebUI.
- **No LiteLLM accounts.** The `internal_user` mapping records the ID on the
  request. It does not create a LiteLLM internal user, so LiteLLM's per-user
  budgets apply only if an administrator creates a user with that same ID.

### Why a client cannot claim another person

LiteLLM trusts these headers from any caller that holds a valid key. Traefik's
`edge-strip-identity-headers` middleware, attached to the `websecure`
entrypoint, therefore removes every `X-OpenWebUI-*` identity header from public
requests before they reach a gateway or Open WebUI. Only containers on the
Compose networks, which reach `litellm-prod` directly, can set them. The
repository contracts fail when a gateway config trusts a header that Traefik
does not strip.

A container on the `internal` network that holds a virtual key can still set
these headers. Give internal services keys of their own, and do not add
services you do not trust to that network.

## Enable Open WebUI

1. Create `.env.optional` if it does not exist. Add `OPENWEBUI_HOST` (default
   `chat.${STACK_DOMAIN}`) to the TLS certificate and to host resolution, as in
   [Getting started](getting-started.md#3-resolve-the-hostnames).
2. On the production gateway, create a virtual key for Open WebUI. Limit it to
   the models people may chat with, and give it a budget and rate limits sized
   for all Open WebUI users together. Grant it the `xberg` MCP server for the
   [extraction tool](#tools). Use the LiteLLM admin UI, or run:

   ```sh
   eval "$(python3 scripts/maintenance.py env)"
   curl --fail -sS "https://$LITELLM_PROD_HOST/key/generate" \
     -H "Authorization: Bearer $LITELLM_MASTER_KEY" -H 'Content-Type: application/json' \
     -d '{"key_alias": "open-webui", "models": ["claude-router"], "max_budget": 200, "budget_duration": "30d",
          "object_permission": {"mcp_servers": ["xberg"]}}'
   ```

   Keys get no MCP server unless granted one. Leave out `object_permission`
   to offer chat without the extraction tool.

3. Set the profile's values in `.env.optional`. The preflight refuses to start
   until all of them are valid:

   | Variable | Value |
   | --- | --- |
   | `OPENWEBUI_SECRET_KEY` | `openssl rand -hex 32` |
   | `OPENWEBUI_DATABASE_PASSWORD` | `openssl rand -hex 32` (letters, digits, `_`, and `-` only) |
   | `OPENWEBUI_LITELLM_API_KEY` | The `sk-...` key from step 2, never `LITELLM_MASTER_KEY`; letters, digits, `_`, and `-` only |
   | `OPENWEBUI_ADMIN_EMAIL`, `OPENWEBUI_ADMIN_PASSWORD` | First administrator; password 16-512 characters |

4. Validate and start the profile with the production gateway:

   ```sh
   docker compose --env-file .env --env-file .env.optional \
     --profile prod --profile openwebui config --quiet
   ./scripts/maintenance.py up --profile prod --profile openwebui -d --wait
   ```

   Recreate `traefik` too if it ran before this release, so that its
   entrypoint gets the identity-header strip, and recreate `litellm-prod` so
   that it loads the header mappings.

5. Sign in at `https://$OPENWEBUI_HOST` as the first administrator and change
   the password.

## Accounts and sign-up

On its first start, Open WebUI creates the administrator from
`OPENWEBUI_ADMIN_EMAIL` and `OPENWEBUI_ADMIN_PASSWORD`. Then nobody can take
over a new instance by signing up first. Open WebUI turns sign-up **off** when
it creates that account.

To let people request accounts, open **Admin Panel → Settings → General** and
turn on **Enable New Sign Ups**. Leave **Default User Role** at `pending`
(`DEFAULT_USER_ROLE`). A new account then cannot chat until an administrator
approves it under **Admin Panel → Users**. Approve only addresses you
recognise: the email an account signs up with becomes its LiteLLM customer ID,
and Open WebUI does not verify that the person owns that address.

Open WebUI stores these settings in its database, so the Admin Panel is the
source of truth after the first start. Changing the administrator variables
later has no effect; they only matter on an empty database.

## Single sign-on with Microsoft Entra ID

Open WebUI can sign people in with Microsoft Entra ID (OAuth 2.0 and OpenID
Connect) instead of, or next to, its own passwords. This is separate from
LiteLLM's [Entra SSO and group sync](entra-sso-and-scim.md): it needs its own
app registration and no LiteLLM Enterprise licence. Sign-in through Entra
also makes the email that Open WebUI forwards as the
[LiteLLM customer ID](#user-forwarding) the one Entra holds for the person,
rather than an address someone typed at sign-up.

SSO is off until you set the three `OPENWEBUI_MICROSOFT_*` values in
`.env.optional`: Open WebUI offers the **Microsoft** button only when the
client ID, secret, and tenant ID are all set. The settings and defaults below
were checked against Open WebUI's
[SSO guide](https://docs.openwebui.com/features/authentication-access/auth/sso#microsoft)
and the source of the pinned image (`v0.14.3`); check them again when you
upgrade Open WebUI.

### 1. Register Open WebUI in Entra

1. In the Entra admin centre, open **App registrations → New registration**.
   Choose **Accounts in this organizational directory only**: Open WebUI
   supports a single tenant.
2. Add a **Web** platform with the redirect URI
   `https://$OPENWEBUI_HOST/oauth/microsoft/callback`. The stack sets
   `MICROSOFT_REDIRECT_URI` to exactly this, so it changes with
   `OPENWEBUI_HOST`; register the new address before you change the host.
3. Under **Certificates & secrets**, create a client secret and copy its
   **Value**, not its **Secret ID**. Record its expiry: sign-in fails once
   it expires, so rotate it before then.
4. Note the **Application (client) ID** and the **Directory (tenant) ID**.
5. For [role](#roles-from-entra-app-roles) or
   [group](#groups-from-entra-groups) sync, add app roles or the groups claim
   (**Token configuration → Add groups claim**) now.

### 2. Set the variables

Set these in `.env.optional`. `openwebui-preflight` refuses to start the
profile when they are invalid: the three Entra values must be all set or all
empty, the IDs must be GUIDs, the tenant must not be the personal Microsoft
accounts tenant (`9188040d-6c67-4c5b-b112-36a304b66dad`), and each switch
must be `true` or `false`.

| `.env.optional` | Open WebUI setting | Value | Stack default |
| --- | --- | --- | --- |
| `OPENWEBUI_MICROSOFT_CLIENT_ID` | `MICROSOFT_CLIENT_ID` | Application (client) ID | Empty: SSO off |
| `OPENWEBUI_MICROSOFT_CLIENT_SECRET` | `MICROSOFT_CLIENT_SECRET` | The client secret's **Value** | Empty: SSO off |
| `OPENWEBUI_MICROSOFT_TENANT_ID` | `MICROSOFT_CLIENT_TENANT_ID` | Directory (tenant) ID | Empty: SSO off |
| `OPENWEBUI_OAUTH_SIGNUP` | `ENABLE_OAUTH_SIGNUP` | `true` creates a `pending` account on a person's first Entra sign-in | `false` |
| `OPENWEBUI_OAUTH_MERGE_ACCOUNTS_BY_EMAIL` | `OAUTH_MERGE_ACCOUNTS_BY_EMAIL` | `true` links a sign-in to an existing account with the same email; see the warning below | `false` |
| `OPENWEBUI_OAUTH_ROLE_MANAGEMENT`, `OPENWEBUI_OAUTH_ALLOWED_ROLES`, `OPENWEBUI_OAUTH_ADMIN_ROLES` | `ENABLE_OAUTH_ROLE_MANAGEMENT`, `OAUTH_ALLOWED_ROLES`, `OAUTH_ADMIN_ROLES` | See [Roles from Entra app roles](#roles-from-entra-app-roles) | `false`, `user,admin`, `admin` |
| `OPENWEBUI_OAUTH_GROUP_MANAGEMENT`, `OPENWEBUI_OAUTH_GROUP_CREATION` | `ENABLE_OAUTH_GROUP_MANAGEMENT`, `ENABLE_OAUTH_GROUP_CREATION` | See [Groups from Entra groups](#groups-from-entra-groups) | `false`, `false` |

Then validate and recreate Open WebUI:

```sh
docker compose --env-file .env --env-file .env.optional \
  --profile prod --profile openwebui config --quiet
./scripts/maintenance.py up --profile prod --profile openwebui -d --wait
```

`compose.optional.yml` also sets these fixed values, which the repository
contracts check:

| Open WebUI setting | Value | Why |
| --- | --- | --- |
| `MICROSOFT_REDIRECT_URI` | `https://$OPENWEBUI_HOST/oauth/microsoft/callback` | The callback stays on the public HTTPS host |
| `MICROSOFT_OAUTH_SCOPE` | `openid email profile offline_access` | Open WebUI's default omits `offline_access`, so it would get no refresh token |
| `ENABLE_OAUTH_PERSISTENT_CONFIG` | `false` | Compose, not the database, stays the source of truth for OAuth |
| `ENABLE_OAUTH_ID_TOKEN_COOKIE` | `false` | Open WebUI recommends turning off this legacy cookie |

The stack already sets the two values every OAuth sign-in needs:
`WEBUI_URL` (`https://$OPENWEBUI_HOST`), which brings the browser back after
the callback, and `WEBUI_SECRET_KEY` (`OPENWEBUI_SECRET_KEY`), which
signs sessions and, through `OAUTH_SESSION_TOKEN_ENCRYPTION_KEY`, encrypts the
OAuth tokens Open WebUI stores. Keep `OPENWEBUI_SECRET_KEY` unchanged: a new
value signs everyone out and the stored tokens can no longer be read.

`OPENID_PROVIDER_URL` is not needed for Microsoft: Open WebUI builds the
discovery address from the tenant ID. Entra access tokens last about an
hour; without `offline_access` features that use the person's provider token
stop working after that hour. Entra needs no extra configuration for
`offline_access`. Keep `JWT_EXPIRES_IN`, Open WebUI's own session lifetime,
shorter than Entra's refresh-token idle lifetime.

Unlike the [settings owned by the database](#settings-owned-by-the-database),
the OAuth settings come from the environment while
`ENABLE_OAUTH_PERSISTENT_CONFIG` is `false`, and **Admin Panel → Settings →
Authentication** shows them read-only. Change them in `.env.optional` and
recreate `openwebui`.

**Egress.** Open WebUI's own calls to Entra (discovery, the token exchange)
leave through `HTTPS_PROXY`, the Xberg egress proxy, like its page fetches.
In the default `denylist` mode of the [egress policy](xberg-egress-policy.md)
they need no change. In `allowlist` mode, add `login.microsoftonline.com` as
a `[[destination]]`, and `graph.microsoft.com` if you want profile pictures;
Xberg may then fetch those hosts too. The person's browser talks to Entra
directly.

### Forward each person's Entra token

By default Open WebUI calls LiteLLM with one shared key. It can instead send
each signed-in person's Entra access token, which LiteLLM checks itself. Entra
only proves who the person is; **LiteLLM alone decides which models they may
use**, by team or by person, as in [Give people models](#give-people-models).
Groups, roles, and other claims in the token grant nothing.

This follows LiteLLM's
[Open WebUI for Organizations](https://docs.litellm.ai/docs/tutorials/openwebui_org_rollout)
guide, except that team membership comes from LiteLLM instead of the token's
groups, and adds its
[JWT to virtual key mapping](https://docs.litellm.ai/docs/proxy/jwt_key_mapping)
for single people. The BerriAI Inference Stack has no Open WebUI and no token
sign-in.

It needs the Entra sign-in set up above and a **LiteLLM Enterprise licence**.
The licence can come last: everything else can be set up and running first, and
LiteLLM refuses every token with HTTP 403 until the licence is there. Chats do
not fall back to the shared key, so nobody can chat in the meantime. On an
Open WebUI that people already use, leave steps 5 to 7 until you have it.

1. In Entra, create a **second** app registration for the gateway's API, for
   example `LiteLLM API`, for this organisation only. A separate registration
   keeps tokens meant for Open WebUI itself from being accepted by the gateway.
   - **Expose an API:** accept the default Application ID URI
     `api://<client ID>`, and add a scope named exactly `access_as_user`.
   - **Authorized client applications:** add Open WebUI's client ID with that
     scope, so people are not asked to consent.
   - **Manifest:** set `api.requestedAccessTokenVersion` to `2`. With
     version 1 tokens the issuer differs and LiteLLM refuses them.
   - **Token configuration:** add the optional claim `email` to the **access**
     token.
   - Under **Enterprise applications**, turn on **Assignment required** and
     assign the people or groups who may use the gateway.
2. In `.env.optional`, set `OPENWEBUI_LITELLM_API_CLIENT_ID` to the new
   registration's application (client) ID.
3. Create the teams in LiteLLM and put people in them, as in
   [Give people models](#give-people-models). This works before the switch, so
   nobody is locked out by it.
4. Recreate both services:

   ```sh
   ./scripts/maintenance.py up --profile prod --profile openwebui -d --wait
   ```

   Without the licence, `litellm-prod` logs that tokens are `configured, but
   refused until LITELLM_LICENSE is set`. Its virtual keys keep working.
5. If Open WebUI has started before, its database still says to use the shared
   key. Open **Admin Panel → Settings → Connections**, edit the
   `http://litellm-prod:4000/v1` connection, change **Auth** from **Bearer** to
   **OAuth**, and save. Then do the same for the Xberg tool: under
   **Settings → Integrations → Tools**, edit **Xberg extraction**, change its
   **Auth** to **OAuth**, and clear the key.
6. Everyone signs out and in again with Microsoft: a session from before the
   change holds a token for Microsoft Graph, which LiteLLM refuses.
7. Add the licence: set `LITELLM_LICENSE` in `.env`, and run the command from
   step 4 again. `litellm-prod` then logs `accepted if the licence is valid`.
   To keep the licence out of `.env`, let your secrets manager put it in the
   environment of that command instead, on every later `up` too: a run without
   it recreates the gateway without the licence.

What changes for people:

- **Their own entitlements.** Chats use the models, budget, and rate limits of
  the person's team or own key. The shared key's model list no longer applies.
- **No team and no key, no access.** LiteLLM answers HTTP 403 and the person
  sees no gateway models. Their first attempt still adds them to LiteLLM's user
  list, so an administrator can put them in a team.
- **Email identifies people** who have their own key or whose user was created
  before their first chat, so only your Entra administrators may be able to
  change email addresses. When an address changes, or passes to someone else,
  update that person's LiteLLM user and delete the old key mapping.
- **Password accounts** have no Entra token, so they can sign in but cannot
  chat, the first administrator included.
- **Xberg extraction** uses the person's token too, so it needs a grant of
  their own; see [Give people the Xberg tool](#give-people-the-xberg-tool).
- **The shared key** is no longer used for models or this tool, but the
  preflight still requires
  `OPENWEBUI_LITELLM_API_KEY`, and going back needs it.
- **Spend dashboards** still work: the email stays the request's `end_user`.
  The `X-OpenWebUI-User-Id` mapping is removed while tokens are accepted,
  because LiteLLM would otherwise charge that ID instead of the key's owner.
- **Profile pictures** from Microsoft Graph no longer load.

The gateway also accepts these tokens on its public address, from anyone
assigned to the API registration. `litellm-prod` needs outbound HTTPS to
`login.microsoftonline.com` for the signing keys.

To go back, empty `OPENWEBUI_LITELLM_API_CLIENT_ID`, recreate both services,
and set both connections, for models and for the Xberg tool, back to **Bearer**
with the shared key.

Checked with a licensed LiteLLM `v1.108.35`, Open WebUI `v0.14.3`, a local model,
and a mock Entra: sign-in, chat, team access, own keys, blocking and removal,
token refresh, spend per person and team, and refusal of forged group, role, and
administrator claims. A real Entra tenant has not been tested, and neither have
Xberg calls with a person's token on a licensed gateway.

### Give people the Xberg tool

With [token forwarding](#forward-each-persons-entra-token) on, a person gets the
Xberg tool from the same place as their models: their own key if one is mapped
to their email, or else their team. Without a grant there, a chat with the tool
turned on gets no Xberg tools. In the Admin UI, edit the team or key and add
`xberg` under its MCP servers, or use the command in
[Sign in to MCP tools](entra-sso-and-scim.md#sign-in-to-mcp-tools). The same team
grant also covers people who sign in from an MCP client.

Someone in several teams gets the tools of the first team only, which is
another reason to keep people in one team.

### Give people models

LiteLLM is the only place that decides who may use which model. Open WebUI's own
model permissions are off (`BYPASS_MODEL_ACCESS_CONTROL=true`): it shows
everyone what LiteLLM returns for them, and its groups no longer affect models.
Custom models that people build in its **Workspace** are therefore visible to
everyone too; do not put confidential prompts in them.

With [token forwarding](#forward-each-persons-entra-token) on, LiteLLM uses the
first of these that applies:

| In LiteLLM | The person gets |
| --- | --- |
| Their own key, mapped to their email | That key's models, budget, and limits, instead of any team's |
| Membership of a team | The team's models, budget, and limits |
| Neither | Nothing |

**By team.** In the LiteLLM Admin UI, open **Teams**, create a team, choose its
models and budget, and add people as members.

- **Always choose models.** LiteLLM reads an empty model list as *every* model.
  Use `no-default-models` for a team that should have none.
- **One team per person.** In several teams, a person may use every team's
  models, but LiteLLM lists only the first team's, so Open WebUI shows only
  those. Give someone who needs a mix a key of their own.

**By person.** This creates a LiteLLM user with a key and maps the person's
email to that key. Set the models and budget you want. It never prints the key:

```sh
GW=https://llm.example.test
EMAIL='person@example.test'
curl --fail -sS "$GW/user/new" -H "Authorization: Bearer $LITELLM_MASTER_KEY" -H 'Content-Type: application/json' \
  -d "{\"user_email\": \"$EMAIL\", \"key_alias\": \"openwebui-$EMAIL\", \"models\": [\"MODEL_NAME\"], \"max_budget\": 50, \"budget_duration\": \"30d\", \"send_invite_email\": false}" |
python3 -c 'import json, sys; print(json.dumps({"jwt_claim_name": "email", "jwt_claim_value": sys.argv[1], "key": json.load(sys.stdin)["key"]}))' "$EMAIL" |
curl --fail -sS "$GW/jwt/key/mapping/new" -H "Authorization: Bearer $LITELLM_MASTER_KEY" -H 'Content-Type: application/json' -d @-
```

- **Change someone's models** in two places in the Admin UI: on their key under
  **Virtual Keys**, and on the person under **Internal Users**. Both must allow a
  model. A change on the person takes up to about a minute.
- **The email must match the token exactly, capitals included.** Otherwise the
  mapping is ignored and the person's team applies.
- **Someone who already has a LiteLLM user:** `/user/new` refuses a second user
  with the same email. Set the models on the existing user and create a key for
  them in the LiteLLM Admin UI, then send only the last request with
  `jwt_claim_name`, `jwt_claim_value`, and that `key`.
- **People start without models of their own** (`no-default-models`), so that
  LiteLLM's built-in Chat page gives nothing away. Team models work regardless.

**Remove access** by removing the person from their team, and blocking their own
key if they have one. Do not delete only the key mapping: their team would then
apply. Both take effect on the next chat. Also remove their assignment in Entra
when they leave.

**A fix at start-up.** Open WebUI keeps one model list for everybody. When people
have different models, a chat could fail with "Model not found" after someone
else loaded their list. While tokens are forwarded, `openwebui/per_user_models.py`
corrects three lines before Open WebUI starts. If an Open WebUI upgrade changes
those lines, the container stops and its log says `per-user model list`: update
the script for the new version, or go back to the previous image.

**Without a licence** Open WebUI uses the shared key, and everyone sees every
model that key allows. To limit one person, set the models on their LiteLLM
customer record. Models outside the list still appear but are refused:

```sh
curl --fail -sS "$GW/customer/new" -H "Authorization: Bearer $LITELLM_MASTER_KEY" -H 'Content-Type: application/json' \
  -d "{\"user_id\": \"$EMAIL\", \"models\": [\"MODEL_NAME\"]}"
```

If the person has already chatted, their record exists: use `/customer/update`.

### New accounts and existing accounts

With `ENABLE_OAUTH_SIGNUP=true`, a person's first Entra sign-in creates their
account with the **Default User Role**, which this stack leaves at `pending`,
so an administrator still approves each account under **Admin Panel →
Users**. `ENABLE_OAUTH_SIGNUP` is separate from **Enable New Sign Ups**,
which governs password sign-up only.

`OAUTH_MERGE_ACCOUNTS_BY_EMAIL=true` links an Entra sign-in to an existing
account with the same email, including the administrator created from
`OPENWEBUI_ADMIN_EMAIL`. Open WebUI warns that this is unsafe when the
provider does not verify emails. Turn it on only for a single-tenant
registration whose email addresses your own Entra administrators control,
and only for as long as accounts created before SSO still need linking.

The password form stays on, so the administrator from
`OPENWEBUI_ADMIN_EMAIL` can always sign in. To make Entra the only way in,
add `ENABLE_LOGIN_FORM=false` to the `openwebui` service as a reviewed change;
with that and exactly one provider, `OAUTH_AUTO_REDIRECT=true` skips the
sign-in button. Before you hide the form, make sure an administrator can
sign in through Entra.

### Roles from Entra app roles

With `OPENWEBUI_OAUTH_ROLE_MANAGEMENT=true` (`ENABLE_OAUTH_ROLE_MANAGEMENT`),
Open WebUI sets each person's role from the token's `roles` claim on every
sign-in:

| `.env.optional` | Open WebUI setting | Meaning | Default |
| --- | --- | --- | --- |
| `OPENWEBUI_OAUTH_ALLOWED_ROLES` | `OAUTH_ALLOWED_ROLES` | Comma-separated roles that may sign in as a user; `*` allows any | `user,admin` |
| `OPENWEBUI_OAUTH_ADMIN_ROLES` | `OAUTH_ADMIN_ROLES` | Roles that make a person an administrator; admin wins over user | `admin` |

Define matching app roles in the registration and assign people or groups to
them in **Enterprise applications → Users and groups**. Make
`OAUTH_ALLOWED_ROLES` and `OAUTH_ADMIN_ROLES` match the app roles' **Value**
fields. A person whose roles match neither list is refused with HTTP 403; a
token with no roles claim leaves the person's role unchanged. A changed role
takes effect at the next sign-in.

### Groups from Entra groups

With `OPENWEBUI_OAUTH_GROUP_MANAGEMENT=true` (`ENABLE_OAUTH_GROUP_MANAGEMENT`),
Open WebUI makes a person's groups match the token's `groups` claim on every
sign-in. These groups can limit Open WebUI features such as tools and shared
knowledge. They do not affect models; see
[Give people models](#give-people-models). `OPENWEBUI_OAUTH_GROUP_CREATION=true`
(`ENABLE_OAUTH_GROUP_CREATION`) creates a group that does not exist yet.
Open WebUI also offers `OAUTH_BLOCKED_GROUPS`, groups that sync never adds or
removes; the stack does not set it.

The sync is strict: when the claim is present and not empty, groups added by
hand in Open WebUI are removed unless they are blocked. An absent or empty
claim leaves memberships unchanged.

Entra puts group object IDs, not names, in the `groups` claim of a
cloud-only group, so name the Open WebUI groups after those IDs or leave
`ENABLE_OAUTH_GROUP_CREATION` off and create them yourself. Limit the claim
to **Groups assigned to the application**: a person in more groups than a
token can carry gets no `groups` claim at all, and sync then changes nothing
for them.

## Tools

Open WebUI offers two of the stack's tools to every approved user. Both are
set in `compose.optional.yml` and copied into Open WebUI's database on the
first start.

| Tool | Path | Turn it on in a chat |
| --- | --- | --- |
| Web search | Open WebUI → `http://searxng:8080/search` on the `internal` network | **Web Search** in the message box's tools menu |
| Xberg extraction (`extract`, `detect_mime_type`, `get_version`, `list_formats`) | Open WebUI → `http://litellm-prod:4000/xberg/mcp` with `OPENWEBUI_LITELLM_API_KEY`, or the person's Entra token while [tokens are forwarded](#forward-each-persons-entra-token) → Xberg | **Xberg extraction** in the message box's tools menu |

Xberg is the only MCP server the stack registers. The repository contracts
fail when a seeded tool server bypasses `litellm-prod`, or does not use the same
credential as models: the shared key, or each person's token.

**Web search.** Open WebUI searches the stack's SearXNG itself. Its search
client cannot call LiteLLM's `/v1/search` endpoint, so these queries skip the
gateway: LiteLLM does not log them, attribute them to a user, or apply a key
permission to them. What happens next depends on the chat's **Function
Calling** mode:

- **Native** (the default): with web search switched on in the message box,
  the model gets Open WebUI's built-in `search_web` and `fetch_url` tools. It
  searches, then reads whole result pages with `fetch_url`, and can repeat
  both before it answers. This is Open WebUI's research loop; there is no
  separate deep-research mode.
- **Legacy**: Open WebUI writes the search queries, runs them, and feeds only
  the result snippets to the model (`BYPASS_WEB_SEARCH_WEB_LOADER=true`). It
  does not fetch the result pages, so answers rest on snippets alone.

Turn web search off for everyone in **Admin Panel → Settings → Web Search**,
or for a group in **Admin Panel → Users → Groups → Permissions → Features**.

**Xberg extraction.** Every tool call goes through the production gateway, as
a chat request does:

- The key must hold `object_permission.mcp_servers: ["xberg"]`. Without it the
  gateway refuses the tools and Open WebUI lists none. With token forwarding,
  each person needs the grant instead; see
  [Give people the Xberg tool](#give-people-the-xberg-tool).
- Open WebUI forwards the signed-in user's headers on tool calls too. The
  gateway records each call's `end_user` as the person's email, as in
  [User forwarding](#user-forwarding), but leaves `user` empty: LiteLLM
  applies the `X-OpenWebUI-User-Id` mapping to model requests only. Filter
  tool calls in `LiteLLM_SpendLogs` by `end_user`, with
  `call_type = 'call_mcp_tool'`.
- `detect_mime_type` takes only a local file path, which Xberg refuses on its
  MCP HTTP transport, so it always returns an error. Use `extract` for
  documents and pages.
- Xberg fetches remote URLs under its
  [egress policy](xberg-egress-policy.md).
  Every approved user can make it fetch a page, so keep that policy strict.

**Web pages.** A chat reads a web page in one of two ways:

| Way | Fetched by | Controls |
| --- | --- | --- |
| The Xberg tool, for example "Extract https://example.org/ with Xberg" | Xberg, through the production gateway and the Xberg egress proxy | `https://` only; the egress proxy refuses private, link-local, and internal addresses, and the sandbox resolver refuses denied domains; the gateway logs each call against the user |
| `fetch_url` in Native mode, a URL added with `#`, or **Attach Webpage** | Open WebUI, through the same Xberg egress proxy | The same Squid rules and deny lists as Xberg; LiteLLM does not log the fetch |

With both web search and the Xberg tool on, the model usually picks
`fetch_url`. Xberg's REST API extracts only uploaded files, so it cannot serve
as Open WebUI's external web loader.

Open WebUI's page fetches go through Xberg's
[egress policy](xberg-egress-policy.md), set in
`compose.optional.yml`:

- `HTTP_PROXY` and `HTTPS_PROXY` send them to `xberg-egress-proxy`. Squid
  allows only HTTPS `CONNECT` tunnels to port 443, so `http://` pages fail. It
  resolves names through the sandbox resolver, so denied domains and internal
  service names fail, and it refuses private, loopback, link-local, and IP-address
  destinations.
- `ENABLE_LOCAL_WEB_FETCH=true` turns off Open WebUI's own private-address
  check. That check also refused the proxy, whose address is private, so
  Squid takes its place.
- `NO_PROXY` lists the stack services Open WebUI calls directly: `litellm-prod`,
  `searxng`, `openwebui-xberg`, `alloy`, `postgres`, and loopback.
  `WEB_FETCH_FILTER_LIST` refuses each of them as a page to fetch. The
  repository contracts fail when a `NO_PROXY` entry is not blocked.
- Keep **Trust Proxy Environment** on under
  **Admin Panel → Settings → Web Search**. Turned off, Open WebUI ignores the
  proxy and fetches pages directly, with no private-address check. The
  `openwebui` container keeps a direct route to the internet through `edge`,
  which Traefik needs.

The model must support tool calling. Open WebUI's **Function Calling** mode is
**Native** by default, which uses the model's own tool calls; **Legacy** works
with more models by calling the tools once before the reply.

To restrict the extraction tool to some users, open
**Admin Panel → Settings → Integrations → Tools**, edit **Xberg extraction**, and
replace the public access with a group. To remove it, delete the connection
there, or revoke the key's MCP grant with `POST /key/update` and
`"object_permission": {"mcp_servers": []}`. With token forwarding, the LiteLLM
grants decide, so remove the person's or team's grant instead.

## Uploaded files

Open WebUI's **Content Extraction Engine** is `external`, pointed at
`openwebui-xberg` (`http://openwebui-xberg:8000`). Xberg's API answers Open
WebUI's external-loader contract itself (`PUT /process`), so there is no
adapter. Open WebUI sends each uploaded file there, then chunks and embeds the
text with its bundled model as before. Xberg reads PDF, Office, HTML, e-mail,
image, and many other formats, and runs Tesseract OCR on scanned pages and
images. The `core` image ships English OCR language data only.

`openwebui-xberg` is a second process of the sandboxed Xberg, not the `xberg`
MCP container: `xberg serve` and `xberg mcp` are separate commands. It runs
the same pinned image with the same SSRF policy file
(`security/xberg-config.toml`), sandbox resolver, and egress proxy, on the
internal `xberg-sandbox` network only. Open WebUI joins that network to reach
it; the network has no route out, so this gives Open WebUI no new egress.

- **Token and network.** Every route except `/health` needs
  `XBERG_API_TOKEN`, which Open WebUI sends as its external-loader key. Only
  services on `xberg-sandbox` can reach the API; nothing on `edge` or
  `internal` can. It allows no other browser origin (`XBERG_CORS_ORIGINS`).
- **Not through LiteLLM.** Uploads go straight from Open WebUI to Xberg, so
  LiteLLM does not log them. Open WebUI records who uploaded each file.
- **The whole API is reachable on the sandbox.** Besides `/process`, it serves
  `/extract` (which can fetch `https://` URLs through the egress policy) and
  the cache endpoints that the MCP server leaves out. Any service on
  `xberg-sandbox` that holds the token can call them.
- **Size limit.** `XBERG_MAX_REQUEST_BODY_BYTES` (10 MiB by default) caps each
  upload's extraction; it applies to both Xberg processes.
- **Joining the sandbox.** Open WebUI can also reach the `xberg` MCP server on
  port 8001 with the same token, and no LiteLLM key. Its tool server still
  uses the gateway, and the contracts require that, but an Open WebUI
  administrator can see the token under **Settings → Documents** and could add
  a direct connection. Restrict administrator accounts accordingly.

To go back to Open WebUI's built-in loaders, set **Content Extraction Engine**
to **Default** under **Admin Panel → Settings → Documents**. To change the
engine for new deployments, edit the `CONTENT_EXTRACTION_ENGINE` and
`EXTERNAL_DOCUMENT_LOADER_*` lines in `compose.optional.yml`.

## Data protection

| Data | Where | Notes |
| --- | --- | --- |
| Accounts, chats, prompts, and replies | `openwebui` database in `pg-data` | Open WebUI keeps full chat history. LiteLLM does not: the gateway still stores no prompts (`store_prompts_in_spend_logs: false`, `turn_off_message_logging: true`) |
| Uploaded files and their vector index | `openwebui-data` volume | Extracted on the host by `openwebui-xberg` and embedded with the bundled model; nothing is sent to Hugging Face |
| User ID and email | LiteLLM `LiteLLM_SpendLogs` (`user`, `end_user`) and `LiteLLM_EndUserTable` | Personal data: kept for `maximum_spend_logs_retention_period` (180 days) and in database backups. Every Grafana user sees the emails on the **Open WebUI Spend per Person** dashboard |
| Web search queries | Sent from Open WebUI to SearXNG, which forwards them to its public search engines | Not logged by LiteLLM; see [Search-engine terms of use](search-extraction-and-caching.md#search-engine-terms-of-use) |
| Pages read with `fetch_url`, `#`, or **Attach Webpage** | Fetched by Open WebUI through the Xberg egress proxy | Not logged by LiteLLM; the proxy logs the host name of each request |

Requests from Open WebUI pass the same Presidio guardrails and region lock as
any other production request. Administrators can read every user's chats in
Open WebUI by default (`ENABLE_ADMIN_CHAT_ACCESS`). Tell your users, or set it
to `false` in `compose.optional.yml` if your policy forbids it.

## Operate Open WebUI

| Task | Command or location |
| --- | --- |
| Health through Traefik | `curl --fail "https://$OPENWEBUI_HOST/health"` |
| Logs | Grafana Explore on Loki `{compose_service="openwebui"}`; `docker compose logs --tail=100 openwebui` |
| Monitoring | Grafana folder **Open WebUI**: the **Open WebUI** dashboard (OpenTelemetry metrics through Alloy, job `open-webui`, plus request spans and warnings in Loki), the **Open WebUI Spend per Person** dashboard, and the alert **Open WebUI is not ready** (warning), which fires after five minutes of failed blackbox `/health` probes (job `openwebui`); see [Observability](observability.md#optional-open-webui-profile) |
| Forwarded users | Grafana **Open WebUI Spend per Person** dashboard (spend, requests, and tokens by email); LiteLLM admin UI usage pages, filtered by customer (email) |

The `openwebui` Prometheus target exists only while the `openwebui` service
resolves, so stopping the profile raises no alert.

### Settings owned by the database

Open WebUI reads its tool, web-search, and connection settings from the
environment only on its **first** start. After that, the database wins, and
editing `compose.optional.yml` changes nothing on a running instance. Change
them in the Admin Panel:

| Setting | Admin Panel |
| --- | --- |
| Web search engine and SearXNG URL | **Settings → Web Search** |
| Xberg tool server, its key or each person's Entra token, and who may use it | **Settings → Integrations → Tools** |
| Gateway key for models, or each person's Entra token | **Settings → Connections** |
| Content extraction engine, its URL, and its key (`XBERG_API_TOKEN`) | **Settings → Documents** |

To rotate `OPENWEBUI_LITELLM_API_KEY`, generate a new key with the same models
and MCP grant, set it in `.env.optional`, and enter it under both
**Connections** and **Integrations → Tools**. Then check that models and tools
still load, and delete the old key.

### Back up and restore

Open WebUI state is the `openwebui` database, the `openwebui-data` volume,
and `OPENWEBUI_SECRET_KEY`.

`./scripts/maintenance.py db backup` dumps the `openwebui` database with the
LiteLLM databases whenever it exists, and `./scripts/maintenance.py db restore`
restores it as the `openwebui` role; see
[Back up and restore the databases](backup-and-restore.md). Keep
`OPENWEBUI_SECRET_KEY` with your other secrets.

The script does not copy the `openwebui-data` volume (uploads and the vector
index). To keep it consistent with the database, stop the service, then dump
the database and archive the volume together:

```sh
docker compose --env-file .env --env-file .env.optional --profile openwebui stop openwebui
mkdir -p backups && umask 077
docker compose exec -T postgres pg_dump -U "${PG_USER:-litellm}" -Fc openwebui \
  > "backups/openwebui-$(date -u +%Y%m%dT%H%M%SZ).dump"
docker run --rm -v "${COMPOSE_PROJECT_NAME:-litellm-stack}_openwebui-data:/data:ro" \
  -v "$PWD/backups:/backup" alpine:3 \
  tar -czf "/backup/openwebui-data-$(date -u +%Y%m%dT%H%M%SZ).tar.gz" -C /data .
docker compose --env-file .env --env-file .env.optional --profile prod --profile openwebui up -d --wait openwebui
```

To restore, stop `openwebui`, restore the database with
`./scripts/maintenance.py db restore` (or this manual dump with
`pg_restore --clean --if-exists --no-owner --role openwebui -U "${PG_USER:-litellm}" -d openwebui`),
extract the archive into the emptied volume, and start the service with the
same `OPENWEBUI_SECRET_KEY`.

### Upgrade Open WebUI

1. Read the [release notes](https://github.com/open-webui/open-webui/releases)
   between the pinned and the new version, especially database migrations and
   renamed environment variables.
2. Back up as above. Open WebUI migrates its database at start and cannot
   downgrade it.
3. Change the tag and digest of `openwebui` in `compose.optional.yml`, and the
   rows in [Component versions](component-versions.md) and the
   [licence register](third-party-licences.md) in the same change.
4. Check that the image still names the forwarded headers
   `X-OpenWebUI-User-*` (`FORWARD_USER_INFO_HEADER_*` in
   `open_webui/env.py`). If they change, update `user_header_mappings` and
   `edge-strip-identity-headers` together.
5. Recreate `openwebui`, sign in, send a chat, and confirm that the request's
   `end_user` in LiteLLM is your email.

### Disable or remove Open WebUI

```sh
docker compose --env-file .env --env-file .env.optional --profile openwebui stop openwebui
```

Revoke `OPENWEBUI_LITELLM_API_KEY` on the gateway. The data stays in the
`openwebui` database and the `openwebui-data` volume. To erase it, drop the
database (`DROP DATABASE openwebui; DROP ROLE openwebui;`) and delete the
volume. The header mappings in `config.base.yaml` are harmless without Open
WebUI, because Traefik strips the headers.

## Branding

Open WebUI takes its name from `BRAND_COMPANY_NAME` in `.env`. `WEBUI_NAME` is
set to `<BRAND_COMPANY_NAME> AI Chat`, and Open WebUI itself appends
`(Open WebUI)`, so the example shows **Foo-Bar AI Chat (Open WebUI)** in the
browser tab, on the sign-in page, and in the sidebar. The profile does not
start without `BRAND_COMPANY_NAME`. Change the name, then recreate the service:

```sh
docker compose --env-file .env --env-file .env.optional \
  --profile prod --profile openwebui up -d --force-recreate --no-deps openwebui
```

The logo, favicon, and splash screen stay Open WebUI's. The stack brands only
through each application's own settings, as it does for LiteLLM. Open WebUI has
no setting for these images, and it restores its own copies at every start. The
repository contracts fail when `compose.optional.yml` mounts anything over
`/app/build` or `/app/backend/open_webui/static`, or sets `CUSTOM_NAME`, which
downloads branding from `api.openwebui.com`.

Replacing those images is allowed only under the conditions in
[Licence](#licence). If your deployment qualifies, record which condition
applies before you change this.

Administrators can still add announcement banners under
**Admin Panel → Settings → Interface**. Those are content, not branding.

## Licence

Open WebUI is distributed under the **Open WebUI License**, a BSD-3-Clause
licence with an added branding clause. You may not alter, remove, or replace
the "Open WebUI" name, logo, or other identifiers. This applies unless the
deployment has 50 or fewer end users in every 30-day period, or you hold
written permission or an enterprise licence. The stack is sized for about 200
users, so it adds your name next to Open WebUI's and keeps its logo. See
[Branding](#branding) and the [licence register](third-party-licences.md).

## Troubleshooting

| Symptom | Check and action |
| --- | --- |
| `openwebui-preflight` exits with code 64 | Its log names the missing or invalid variable in `.env.optional` |
| No **Microsoft** button on the sign-in page | One of `OPENWEBUI_MICROSOFT_CLIENT_ID`, `_CLIENT_SECRET`, or `_TENANT_ID` is empty in the running container: set all three and recreate `openwebui` |
| Entra shows `AADSTS50011` (redirect URI mismatch) | The app registration lacks `https://$OPENWEBUI_HOST/oauth/microsoft/callback` exactly, as a **Web** platform URI |
| Entra sign-in fails after the Microsoft page, with `TCP_DENIED` for `login.microsoftonline.com` in `docker compose logs xberg-egress-proxy` | The egress policy is in `allowlist` mode: add `login.microsoftonline.com` as a `[[destination]]`; see [Egress](#2-set-the-variables) |
| Entra sign-in works but no account is created | `OPENWEBUI_OAUTH_SIGNUP` is `false`, and no account with that email exists |
| A person gets HTTP 403 after signing in | Role management is on and their app roles match neither `OPENWEBUI_OAUTH_ALLOWED_ROLES` nor `OPENWEBUI_OAUTH_ADMIN_ROLES` |
| No models in Open WebUI | `litellm-prod` is unhealthy, or the key has no models: check `GET /key/info` for `OPENWEBUI_LITELLM_API_KEY`. With token forwarding, the person is in no LiteLLM team and has no key: see [Give people models](#give-people-models) |
| Open WebUI restarts, and its log says `per-user model list: ... does not match` | The image changed the lines that `openwebui/per_user_models.py` corrects: see [Give people models](#give-people-models) |
| A person sees only some of their models | They are in several LiteLLM teams, and only the first one is listed: see [Give people models](#give-people-models) |
| Spend shows no `end_user` | `litellm-prod` still runs a config without `user_header_mappings`: recreate it |
| A user cannot chat after signing up | Their account is `pending`: approve it under **Admin Panel → Users** |
| **Xberg extraction** is missing or lists no tools | The key lacks the MCP grant: check `object_permission` in `GET /key/info`, then press **Verify Connection** on the connection under **Admin Panel → Settings → Integrations → Tools**. With token forwarding, the person's team or own key lacks the grant, or they signed in with a password: see [Give people the Xberg tool](#give-people-the-xberg-tool) |
| The model never calls a tool | The model does not support tool calling: try **Function Calling** **Legacy** in the chat's advanced parameters, or another model |
| Every reply is a fixed "mock response", Xberg is never called, and attached files are ignored | The chat uses a mock model, such as a `test-model` with `mock_response` added in the LiteLLM Admin UI. It makes no provider call, so it cannot call tools or read files. Choose a region-locked provider model from `.env`; the Xberg tool and upload extraction need nothing else |
| The Xberg tool returns `ssrf_policy_violation` or `error sending request` | The URL is `http://`, an internal or private address, or a denied domain, or the egress proxy cannot reach the site: check `docker compose logs xberg-egress-proxy` for `TCP_DENIED` or a `503`, and see [Xberg egress policy](xberg-egress-policy.md) |
| A web page fails to load with `fetch_url`, `#`, or **Attach Webpage**, or loads as Squid's "The requested URL could not be retrieved" page | The URL is `http://`, an internal or private address, or a denied domain, or the proxy cannot reach the site: check `docker compose logs xberg-egress-proxy` for `TCP_DENIED` or a `503`. If no request reaches the proxy, check that **Trust Proxy Environment** is on under **Admin Panel → Settings → Web Search** |
| Web search returns nothing | `docker compose logs searxng`; check the SearXNG URL under **Admin Panel → Settings → Web Search** |
| An upload fails with `Error loading document: 401` | Open WebUI's database holds an old extraction key. Enter `XBERG_API_TOKEN` as the external loader's key under **Admin Panel → Settings → Documents** |
| An upload fails with another `Error loading document` | `docker compose logs openwebui-xberg`. A file larger than `XBERG_MAX_REQUEST_BODY_BYTES` is refused; if `openwebui-xberg` is down, start it with the profile |
| Changed tool or search settings in `compose.optional.yml` have no effect | The database owns them after the first start: see [Settings owned by the database](#settings-owned-by-the-database) |
| `openwebui-db-init` fails with an authentication error | `PG_USER` and `PG_PASSWORD` in `.env` no longer match the `postgres` volume |
