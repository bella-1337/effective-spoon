# Open WebUI

[← Back to the README](../README.md#documentation). Run all commands from the repository root.

[Open WebUI](https://docs.openwebui.com/) is a chat interface for people who
do not use an API client or a coding agent. The stack runs it as the optional
`openwebui` profile. It reaches the region-locked **production** gateway on the
internal network and shows only the models that its virtual key may use.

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
| `openwebui` | Open WebUI web application and API on port 8080 | `edge`, `internal` | `openwebui` database in `pg-data`; `openwebui-data` volume |

- Traefik routes `https://$OPENWEBUI_HOST` to Open WebUI. No host port is
  published.
- Open WebUI calls `http://litellm-prod:4000/v1` directly with
  `OPENWEBUI_LITELLM_API_KEY`, not through Traefik. Ollama and every other
  model source are off.
- `OFFLINE_MODE=true`: no update checks and no Hugging Face downloads. The image
  already contains its document-embedding model
  (`sentence-transformers/all-MiniLM-L6-v2`) and speech-to-text model
  (`faster-whisper-base`), so uploads and voice input run on the host.
  Community sharing and telemetry are off.
- The `openwebui` role owns only the `openwebui` database. It cannot connect to
  `litellm_prod` or `litellm_dev`.
- The profile needs `prod`. Open WebUI starts without a healthy gateway and
  lists its models once `litellm-prod` answers. Neither gateway depends on
  Open WebUI.

### Reference stack

The BerriAI Inference Stack (v0.4.2, commit `7fe86fc`, 26 November 2026) has
no Open WebUI and forwards no user identity; its chat interface is LiteLLM's
built-in Chat, which this stack also keeps (`enable_chat_ui`). This profile
follows LiteLLM's own Open WebUI tutorial for the forwarding and adds the
Traefik header strip, which the tutorial does not cover. See
[Reference stack](reference-inference-stack.md).

## User forwarding

With `ENABLE_FORWARD_USER_INFO_HEADERS=true`, Open WebUI adds these headers to
every model request:

| Header | Value | LiteLLM use (`user_header_mappings` in `litellm/config.prod.yaml`) |
| --- | --- | --- |
| `X-OpenWebUI-User-Id` | Open WebUI user ID (a UUID) | `internal_user`: the request's `user` in `LiteLLM_SpendLogs` |
| `X-OpenWebUI-User-Email` | The user's email address | `customer`: the request's `end_user`, created in `LiteLLM_EndUserTable` on first use |
| `X-OpenWebUI-User-Name`, `-Role` | Display name and Open WebUI role | Not mapped |

The key still decides what a request may do. Its model list, budget, and rate
limits apply to every Open WebUI user. The forwarded user only changes how
LiteLLM attributes and logs the request.

- **Per-user spend.** Filter LiteLLM's spend logs or usage pages by `end_user`
  (email) or `user` (ID).
- **Per-person budgets.** Create a LiteLLM customer with the person's email
  and a budget (`POST /customer/new` or the admin UI). That budget applies to
  their Open WebUI requests on top of the key's.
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
   for all Open WebUI users together. Use the LiteLLM admin UI, or run:

   ```sh
   eval "$(python3 scripts/maintenance.py stack-env)"
   curl --fail -sS "https://$LITELLM_PROD_HOST/key/generate" \
     -H "Authorization: Bearer $LITELLM_MASTER_KEY" -H 'Content-Type: application/json' \
     -d '{"key_alias": "open-webui", "models": ["claude-router"], "max_budget": 200, "budget_duration": "30d"}'
   ```

3. Set the profile's values in `.env.optional`. The preflight refuses to start
   until all of them are valid:

   | Variable | Value |
   | --- | --- |
   | `OPENWEBUI_SECRET_KEY` | `openssl rand -hex 32` |
   | `OPENWEBUI_DATABASE_PASSWORD` | `openssl rand -hex 32` (letters, digits, `_`, and `-` only) |
   | `OPENWEBUI_LITELLM_API_KEY` | The `sk-...` key from step 2, never `LITELLM_MASTER_KEY` |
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

## Data protection

| Data | Where | Notes |
| --- | --- | --- |
| Accounts, chats, prompts, and replies | `openwebui` database in `pg-data` | Open WebUI keeps full chat history. LiteLLM does not: the gateway still stores no prompts (`store_prompts_in_spend_logs: false`, `turn_off_message_logging: true`) |
| Uploaded files and their vector index | `openwebui-data` volume | Embedded on the host with the bundled model; nothing is sent to Hugging Face |
| User ID and email | LiteLLM `LiteLLM_SpendLogs` (`user`, `end_user`) and `LiteLLM_EndUserTable` | Personal data: kept for `maximum_spend_logs_retention_period` (180 days) and in database backups |

Requests from Open WebUI pass the same Presidio guardrails and region lock as
any other production request. Administrators can read every user's chats in
Open WebUI by default (`ENABLE_ADMIN_CHAT_ACCESS`). Tell your users, or set it
to `false` in `compose.optional.yml` if your policy forbids it.

## Operate Open WebUI

| Task | Command or location |
| --- | --- |
| Health through Traefik | `curl --fail "https://$OPENWEBUI_HOST/health"` |
| Logs | Grafana Explore on Loki `{compose_service="openwebui"}`; `docker compose logs --tail=100 openwebui` |
| Monitoring | Prometheus job `openwebui` probes `/health` through blackbox while the profile runs; alert **Open WebUI is not ready** (warning) fires after five minutes of failure |
| Forwarded users | LiteLLM admin UI usage pages, filtered by customer (email) |

The `openwebui` Prometheus target exists only while the `openwebui` service
resolves, so stopping the profile raises no alert.

### Back up and restore

`./scripts/maintenance.py backup` dumps only the LiteLLM and vector-store
databases. Open WebUI state is the `openwebui` database, the `openwebui-data`
volume, and `OPENWEBUI_SECRET_KEY`. Stop the service, dump the database, and
archive the volume:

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

To restore, stop `openwebui`, restore the dump with
`pg_restore --clean --if-exists -U "${PG_USER:-litellm}" -d openwebui`, extract the
archive into the emptied volume, and start the service with the same
`OPENWEBUI_SECRET_KEY`.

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
volume. The header mappings in `config.prod.yaml` are harmless without Open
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
| No models in Open WebUI | `litellm-prod` is unhealthy, or the key has no models: check `GET /key/info` for `OPENWEBUI_LITELLM_API_KEY` |
| Spend shows no `end_user` | `litellm-prod` still runs a config without `user_header_mappings`: recreate it |
| A user cannot chat after signing up | Their account is `pending`: approve it under **Admin Panel → Users** |
| `openwebui-db-init` fails with an authentication error | `PG_USER` and `PG_PASSWORD` in `.env` no longer match the `postgres` volume |
