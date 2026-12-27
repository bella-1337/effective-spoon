# Microsoft Entra SSO and group sync

<span class="profile profile-prod">prod</span>

[← Back to the README](../README.md#documentation). Run all commands from the repository root.

This guide signs people in to the production gateway's admin UI with
Microsoft Entra ID and keeps LiteLLM users and teams in step with Entra groups.
It is written for a host that is reachable only from the company network or
VPN, Traefik included, so nothing on the host may be opened to the internet.

Sign-in and group sync are separate. **Sign-in** alone needs steps 1 and 2. It
works without a licence while LiteLLM has at most five users, counting every
LiteLLM user and not only those who sign in; beyond that it needs a **LiteLLM
Enterprise licence**. **Group sync** always needs the licence, and steps 3 and
4.

### What programmers can do

A programmer signs in at `https://<LITELLM_PROD_HOST>/ui` and gets the LiteLLM
role `internal_user_viewer`, with the default budget of 50 USD per 30 days.

| Action | Programmer | Administrator |
| --- | --- | --- |
| See their own keys, models, and spend | Yes | Yes |
| Use a key an administrator made for them | Yes | Yes |
| Create, change, regenerate, or delete keys | No | Yes |
| Sign in with the `lite login` command | No | No |
| Sign in to the MCP tools their team has | Yes | Yes |

- **Give a programmer a key:** in the Admin UI, open **Virtual Keys → Create
  New Key**, choose the person as the owner, and set the models and budget. The
  secret is shown once; pass it on through your password manager. The person
  sees the key's details, never its secret.
- **Key creation stays with administrators** even for someone whose role is
  raised to `internal_user`, and for team members and team administrators.
- **`lite login` is blocked** because it gives anyone who signs in a credential
  without an administrator. LiteLLM has no switch for it, so Traefik answers
  HTTP 403 on `/sso/cli` and, for `lite login --pkce`, on `/authorize`.
- **MCP tools need no key.** People sign in from their MCP client and get the
  tools of their LiteLLM team; see
  [Sign in to MCP tools](#sign-in-to-mcp-tools).
- **The built-in Chat works without a key,** with the models set on the person's
  LiteLLM user. New people start with none (`no-default-models`). A person whose
  user was created earlier with an empty list can use every gateway model there:
  set their models under **Internal Users**. It applies from their next sign-in.

The behaviour described here was checked in the source of LiteLLM v1.108.9, an
earlier patch of the LTS line in `docker-compose.yml`, and in Microsoft Learn's
[on-premises SCIM provisioning](https://learn.microsoft.com/en-us/entra/identity/app-provisioning/on-premises-scim-provisioning)
guide. Re-check it when you upgrade LiteLLM.

## Requirements

| Requirement | Why |
| --- | --- |
| LiteLLM Enterprise licence (`LITELLM_LICENSE`) | Sign-in with more than five LiteLLM users, and the SCIM API |
| Microsoft Entra ID P1, or P2 or EMS E3/E5 | The on-premises provisioning agent. Microsoft 365 E3, E5, F1, F3, and Business Premium include P1; Office 365 plans and Microsoft 365 Business Basic and Standard do not |
| A Windows Server 2016 or later VM with at least 3 GB of RAM, inside the company network | Runs the Microsoft Entra provisioning agent. Microsoft documents no Linux agent |
| Entra roles: Application Administrator; Hybrid Identity Administrator | Creating the applications; installing the agent |
| Outbound HTTPS from `litellm-prod` to `login.microsoftonline.com` and `graph.microsoft.com` | Sign-in token exchange, the user's profile, and group membership |
| Outbound HTTPS from the VM to `login.microsoftonline.com` and Microsoft's online and Azure services, and HTTPS from the VM to `LITELLM_PROD_HOST` | The agent's connection to Entra, and its SCIM calls to LiteLLM |

## How it fits together

Two separate mechanisms are involved, and neither needs an inbound connection
from the internet.

**Sign-in (SSO).** Microsoft never calls the host. After the person signs in,
Microsoft redirects their **browser** to `https://$LITELLM_PROD_HOST/sso/callback`,
and the browser is on the company network. `litellm-prod` then calls
Microsoft outward to exchange the code for tokens and to read the person's
profile and groups.

**Group sync (SCIM).** Entra provisioning runs in Microsoft's cloud and pushes
changes to a SCIM endpoint, which it cannot reach on a VPN-only host. The
Microsoft Entra provisioning agent closes that gap: it runs inside the network,
keeps an outbound connection to Entra, and makes the SCIM calls to LiteLLM
itself.

```text
Entra provisioning service (cloud)
        ▲  outbound HTTPS only (agent connects out to Microsoft)
        │
Windows Server VM with the Entra provisioning agent   ← inside the VPN network
        │  internal HTTPS, admin key for LiteLLM's SCIM
        ▼
Traefik (internal) → litellm-prod /scim/v2 → LiteLLM users and teams
```

| | SSO sign-in | SCIM through the agent |
| --- | --- | --- |
| When | Each time a person signs in to the admin UI | On Entra's provisioning schedule |
| Users | Links the sign-in to an existing user, or creates one | Creates users before they first sign in |
| Teams | Adds the person to existing teams whose team ID is one of their group IDs; **never removes** | Creates a team per assigned group, adds **and removes** members, deletes the team with the group |
| Role | Set from the person's Entra app role, when they have one | Not set |

Traefik already routes every path of `LITELLM_PROD_HOST` to `litellm-prod`, so
sign-in and `/scim/v2` need no new route. Only `/sso/cli` and `/authorize` are
refused.

## 1. Register LiteLLM in Entra

In the Microsoft Entra admin center:

1. **App registrations → New registration.** Name it after the gateway, for
   example `LiteLLM`. Add a **Web** redirect URI
   `https://<LITELLM_PROD_HOST>/sso/callback`. An internal HTTPS hostname is
   accepted. Then, under **Enterprise applications**, turn on **Assignment
   required** and assign the programmers' group, or everyone in the
   organisation can sign in and gets the default budget.
2. **Certificates & secrets:** create a client secret. Note it with the
   application (client) ID and the directory (tenant) ID.
3. **API permissions:** grant Microsoft Graph delegated permissions to read
   the signed-in user's profile (`User.Read`) and their group memberships
   (`GroupMember.Read.All`, which `/me/memberOf` accepts), then **Grant admin
   consent**.
4. **App roles (optional):** to set LiteLLM roles from Entra, create app roles
   whose values are LiteLLM role names, such as `proxy_admin`,
   `proxy_admin_viewer`, `internal_user`, and `internal_user_viewer`, and
   assign them in the matching enterprise application. At least your
   administrators need `proxy_admin`. A person with several
   roles gets the highest. Without an app role, an existing user keeps their
   role, and a new user gets `default_internal_user_params`.

## 2. Wire the settings into the stack

Set the values from step 1 in `.env`, all three or none:

```sh
LITELLM_MICROSOFT_CLIENT_ID=<application (client) ID>
LITELLM_MICROSOFT_CLIENT_SECRET=<the secret's Value>
LITELLM_MICROSOFT_TENANT_ID=<directory (tenant) ID>
```

They apply to the production gateway only. `litellm-prod` refuses to start when
one is missing or malformed. This registration must differ from the ones
[Open WebUI](open-webui.md#forward-each-persons-entra-token) uses.

Set `LITELLM_MICROSOFT_EMAIL_ATTRIBUTE=mail` when people's user principal name
is not their real email address. The email is how LiteLLM finds users that
existed before SSO, and it should match the email Open WebUI forwards.

Leave `MICROSOFT_SERVICE_PRINCIPAL_ID` unset. It makes LiteLLM create teams
from the application's assigned groups at sign-in, which SCIM already does.

Apply the change:

```sh
./scripts/maintenance.py up --profile prod -d --wait
```

`litellm-prod` logs `Entra sign-in to LiteLLM: on`.

Open `https://<LITELLM_PROD_HOST>/sso/debug/login` and sign in. It shows what
LiteLLM received: the email, the user ID (the Entra object ID by default),
`graph_api_user_groups` (the group object IDs), and `app_roles`. Then sign in
normally at `https://<LITELLM_PROD_HOST>/ui`.

### Users that existed before SSO

At each sign-in, LiteLLM looks for the user in this order:

1. a user whose `user_id` is the Entra user ID;
2. a user whose stored `sso_user_id` is the Entra user ID;
3. a user whose `user_email` equals the sign-in email, ignoring case. LiteLLM
   then stores the Entra ID as that user's `sso_user_id`.

A user it finds keeps their role, `user_id`, keys, spend, budget, models, and teams.
LiteLLM updates only the email, an empty display name, and the role when an
app role supplies one. A sign-in that matches no user creates a new one, and
the old user stays separate with its keys still working.

Before switching, make each existing user's `user_email` the address Entra
sends, and remove duplicates, which LiteLLM would match arbitrarily:

```sql
SELECT lower(user_email), count(*) FROM "LiteLLM_UserTable"
WHERE user_email IS NOT NULL GROUP BY 1 HAVING count(*) > 1;
```

Passwords set from invitation links keep working at `/fallback/login` while
SSO is on. Keep that page for break-glass access by administrators.

## Sign in to MCP tools

People use the gateway's MCP tools, such as Xberg extraction, by signing in
with Microsoft from their MCP client. They need no virtual key and never see
`XBERG_API_TOKEN`. LiteLLM is the authorization server that the
[MCP authorization specification](https://modelcontextprotocol.io/specification/latest/basic/authorization)
asks for, and hands the sign-in itself to Entra. It needs steps 1 and 2 above
and no further app registration.

**Entra only proves who someone is; LiteLLM decides which tools they get.**

1. Give the person's LiteLLM team the MCP server. In the Admin UI, open
   **Teams**, edit the team, and add `xberg` under its MCP servers, or:

   ```sh
   curl --fail -sS "https://$LITELLM_PROD_HOST/team/update" \
     -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
     -H 'Content-Type: application/json' \
     -d '{"team_id": "TEAM_ID", "object_permission": {"mcp_servers": ["xberg"]}}'
   ```

   For a team that should have tools and no models, choose
   `no-default-models`: LiteLLM reads an empty model list as every model.
2. Each person adds the gateway to their MCP client. In Claude Code:

   ```sh
   claude mcp add --transport http --scope user company-tools https://<LITELLM_PROD_HOST>/mcp
   claude mcp login company-tools
   ```

   The browser opens, they sign in with Microsoft, and finish on LiteLLM's
   connect page. `/mcp` offers every server the person has; use
   `/xberg/mcp` for Xberg alone. Other clients that support MCP sign-in need
   only the same address.

A person without a grant can sign in but gets no tools, so a new person starts
with none.

| Property | Value |
| --- | --- |
| Works for | MCP tools only. Models, key management, and the Admin UI's API refuse the token |
| Lifetime | One hour, renewed by the client without a new sign-in. A sign-in unused for 14 days ends |
| Take away a tool | Remove the grant or the team membership; the next tool call is refused |
| End the access of someone who leaves | Delete their LiteLLM user, or let [group sync](#3-create-the-scim-key) deactivate it. **Disabling them in Entra alone does not end a sign-in that keeps renewing** |

- **Do not configure the client with an `Authorization` header.** Claude Code
  then sends the header and does not offer sign-in.
- **Claude Code with [strict lockdown](claude-code-managed-settings.md#strict-lockdown)**
  blocks every MCP server until you add this one to the generated file.
- **Certificates:** the client must trust the authority behind
  `TRAEFIK_TLS_CERT_FILE`. For Claude Code, set `NODE_EXTRA_CA_CERTS` to that
  authority's file when the system does not trust it.
- **Open WebUI's Xberg tool** uses the same team grant while Open WebUI
  [forwards each person's token](open-webui.md#give-people-the-xberg-tool), and
  otherwise its shared key.
- **Scripts and services** keep using a virtual key with an MCP grant.
- **`litellm-dev` has no Entra sign-in.** Use a virtual key there.

## 3. Create the SCIM key

The agent authenticates to LiteLLM's SCIM API with a LiteLLM key. As a proxy
admin, create a key used only for SCIM, for example with the alias
`entra-scim`, and keep it out of every other client. Do not use
`LITELLM_MASTER_KEY`. Rotate it like any other key, and update the
provisioning settings when you do.

## 4. Install the provisioning agent and connect it

In the Microsoft Entra admin center, as at least an Application Administrator:

1. **Entra ID → Enterprise apps → New application.** Search for
   **On-premises SCIM app**, name it, for example `LiteLLM SCIM`, and select
   **Create**.
2. Open **Provisioning → Get started** and set **Provisioning Mode** to
   **Automatic**.
3. Under **On-Premises Connectivity**, select **Download and install** and
   accept the terms. On the Windows Server VM, run the installer as a Hybrid
   Identity Administrator and choose **On-premises application
   provisioning**.
4. Back on the application, select the agent and **Assign Agent(s)**. Restart
   the agent service, or wait 10 minutes.
5. Enter the connection:
   - **Tenant URL:** `https://<LITELLM_PROD_HOST>/scim/v2`
   - **Secret Token:** the `entra-scim` key from step 3

   Select **Test Connection**, then **Save**.
6. Check **Mappings**: keep group provisioning enabled, and make sure user
   email maps to the address people sign in with.
7. **Users and groups:** assign the groups whose members should have LiteLLM
   accounts. Assign the groups people are direct members of: nested groups
   are not provisioned. Group display names must be unique.
8. Use **Provision on demand** for one test user and one small group, confirm
   the user and team appear in LiteLLM, then **Start provisioning**.

The VM must resolve `LITELLM_PROD_HOST` to the gateway's internal address and
must trust the certificate authority that issued the certificate in
`TRAEFIK_TLS_CERT_FILE`. Import that authority into the VM's **Local
Computer → Trusted Root Certification Authorities** store. Microsoft's guide
uses an HTTPS tenant URL and does not say whether an internal authority is
accepted, so confirm it with **Test Connection**. A `mkcert` certificate is
for local testing only; see [Getting started](getting-started.md).

## What lands in LiteLLM

| Entra change | LiteLLM result |
| --- | --- |
| User assigned to the application | User created with the default role, `internal_user_viewer` and no models while sign-in is on, and `max_budget` 50 USD per 30 days |
| Group assigned | Team created; team ID is the group's SCIM `id` or `externalId`, team name its display name; `default_team_params`: `max_budget` 500 USD per 30 days, 6,000 requests per minute |
| Member added to or removed from a group | Added to or removed from the team |
| Group deleted | Team deleted, and removed from its members' team lists |
| Person signs in | Linked to their SCIM-created user by Entra ID or email; added to any team whose team ID is one of their group IDs |

The defaults come from `litellm/config.base.yaml`; see
[Edge and abuse protection](edge-and-abuse-protection.md#litellm). Change a
team's budget in LiteLLM after the team is created.

Sign-in and SCIM agree on teams only if the team ID is the group's object ID.
Entra's default mapping sends the object ID as `externalId`. Confirm it once:
compare a SCIM-created team's ID with `graph_api_user_groups` on
`/sso/debug/login`. If they differ, sign-in cannot add anyone to those teams,
and SCIM alone manages membership.

## Open WebUI and model access

By default, Open WebUI calls `litellm-prod` with its own virtual key, and every chat counts
against that key, not against a person's teams. LiteLLM teams and their budgets
therefore do not limit Open WebUI. Limit a person's models and budget on their
LiteLLM customer record, by email; see
[Give people models](open-webui.md#give-people-models). Open WebUI can sign in with Entra
too, through an app registration of its own, and can keep its roles and
groups in step with the token's claims; see
[Single sign-on with Microsoft Entra ID](open-webui.md#single-sign-on-with-microsoft-entra-id),
including when `OAUTH_MERGE_ACCOUNTS_BY_EMAIL=true` is safe for keeping
accounts created before SSO.

With the Enterprise licence, Open WebUI can also
[forward each person's Entra token](open-webui.md#forward-each-persons-entra-token).
Chats then use the models and limits of the person's own key or, without one, of
their LiteLLM team.

**To assign models only in LiteLLM, do not set up group sync** (steps 3 and 4).
It makes Entra groups decide who is in which team, and so who gets which models.
Create the teams in LiteLLM instead: sign-in never adds anyone to them, because
their IDs are not Entra group IDs. While token forwarding is on, a team that
group sync creates starts with no models.

## Limits

- Microsoft's on-premises SCIM guide describes users only. Its general SCIM
  guide supports groups and membership changes, which LiteLLM implements.
  Prove group provisioning with a test group before you depend on it.
- Microsoft documents no provisioning interval for on-premises applications.
  An application in quarantine is provisioned at most once a day.
- Sign-in only adds team memberships. Removals reach LiteLLM through SCIM,
  on the next provisioning cycle.
- If the licence lapses, sign-in fails once more than five users exist, and
  the SCIM API stops answering.
- Each team created from a group starts with the default team budget.

## Alternatives considered

| Option | Why not chosen |
| --- | --- |
| Open `/scim/v2` to the internet, limited to Microsoft's address ranges | The host must stay reachable only over VPN |
| Keycloak between Entra and LiteLLM | Keycloak signs people in, but it has no built-in SCIM push to LiteLLM, and it learns a person's Entra groups only when they sign in through it. It adds a stateful service without solving group sync |
| A scheduled job inside the network that reads Microsoft Graph and updates LiteLLM teams | Needs no Entra P1 and no SCIM, but is code to own and is not real-time. Prefer it when Entra P1 is not available |

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Sign-in says SSO needs Enterprise for more than five users | `LITELLM_LICENSE` is unset or invalid in `litellm-prod` (`docker compose exec litellm-prod test -s /run/secrets/LITELLM_LICENSE && echo set`) |
| `litellm-prod` does not start after the change | Its log names the setting that is missing or malformed |
| `lite login` answers `Forbidden` | Intended: administrators issue keys |
| An MCP client opens a page that says `Forbidden` | The client uses `/authorize`, which is refused, instead of the address LiteLLM publishes for MCP. Check that its URL ends in `/mcp`, and update it |
| An MCP client signs in but lists no tools | The person's team has no MCP grant, or they are in no team |
| Sign-in creates a second user for someone | Their old user's `user_email` differs from the email on `/sso/debug/login`; fix the email and remove the duplicate |
| `graph_api_user_groups` is empty | The application lacks the group permission or admin consent |
| **Test Connection** fails | From the VM, `LITELLM_PROD_HOST` resolution and the certificate chain; the SCIM key's validity; the agent's assignment to the application |
| A group's team never appears | The group is nested, or not assigned to the application; the provisioning logs in Entra name the failing request |
