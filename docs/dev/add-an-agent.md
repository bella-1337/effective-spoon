# Add an agent and offer it in Open WebUI

<span class="profile profile-dev">dev</span> <span class="profile profile-openwebui">openwebui</span> <span class="profile profile-agents">agents</span>

[← Back to the Dev environment](README.md)

This guide adds any A2A agent to the stack behind LiteLLM's agent gateway and
offers it to Open WebUI users, with each request tied to one person from the
chat to the agent's own model calls. The [weather agent](agents.md) is the
worked example: every step below has a counterpart there. In the commands,
replace these placeholders:

| Placeholder | Meaning | Weather agent |
| --- | --- | --- |
| `<agent>` | The agent's name in LiteLLM and its Compose service name: letters, digits, `-` and `_` | `weather-agent` |
| `<Card name>` | The display name in the agent card; LiteLLM builds the `/a2a` model name from it | `Weather Agent` |
| `<port>` | The agent's port on the `internal` network | `9999` |
| `<PREFIX>` | The prefix of the agent's environment variables | `WEATHER_AGENT` |

Agents run only on `litellm-dev` for now (register entry `D2P-024`).

## How an agent fits

```text
Open WebUI ──(A2A agents pipe)──► LiteLLM /a2a/<agent> ──► <agent> ──► LiteLLM /v1/chat/completions ──► model
           Open WebUI's key                agent grant, spend log,      agent's own key,
           + user ID and email             trace ID, user's email       same trace ID and email
```

- **Nothing calls the agent directly.** The agent has no Traefik route and no
  host port, and it accepts a call only with a secret that LiteLLM holds.
  LiteLLM checks the caller's agent grant, logs the call, and forwards it.
- **The agent never holds a user's key.** It calls models through LiteLLM
  with its own virtual key, a service key limited to its model and budget.
- **The person travels with the request.** LiteLLM forwards the caller's
  `X-LiteLLM-Trace-Id` and `X-OpenWebUI-User-Email` to the agent, and the agent
  copies only those two headers onto its own model calls. The
  `user_header_mappings` in `litellm/config.base.yaml` record the email as
  each call's end user, and every row shares the trace (`session_id` in the
  spend log).

## Write the agent

Any language works, as long as the agent:

1. **Speaks A2A JSON-RPC.** Serve the agent card at
   `/.well-known/agent-card.json` and JSON-RPC `message/send` at `/`. The
   weather agent uses the A2A Python SDK with protocol 1.0 and also accepts
   0.3 requests (`enable_v0_3_compat=True`).
2. **Requires the gateway's secret.** Reject every request except `GET` of the
   agent card unless it carries `Authorization: Bearer <secret>`, compared in
   constant time. LiteLLM reads the card without the secret when the agent is
   registered.
3. **Forwards identity, and nothing else.** Copy only `x-litellm-trace-id`
   and `x-openwebui-user-email` from the incoming request onto the agent's own
   model calls, after checking each value is short printable ASCII. Never copy
   `Authorization`, and never use the email to decide access: it is a label
   for the spend log.
4. **Calls models only through LiteLLM**, at `http://litellm-dev:4000/v1`,
   with its own key.
5. **Bounds its work.** Limit the input length, tool rounds, output tokens,
   concurrent tasks, and timeouts. Give tools strict argument schemas and
   fixed destinations, so the model never chooses a URL or a command.
6. **Fails quietly.** Return generic errors to the caller, and log the trace
   ID, never the email, a key, the secret, or the user's text.
7. **Reads its settings from the environment** and refuses to start when one
   is missing or the secret is shorter than 32 characters.

Keep the agent's code, `requirements.in`, hash-locked `requirements.txt`
(`uv pip compile --universal --generate-hashes`), and `Dockerfile` in
`agents/<agent>/`. Build from the stack's pinned Python base image, install
with `pip install --require-hashes`, and run as a non-root user.

## Add it to the stack

1. **Compose service.** Add the service to `compose.optional.yml` under the
   `agents` profile, as `weather-agent` is:
   - `profiles: [agents]`, a local image name with a version, and the
     `own-image-labels` build labels;
   - `networks: [internal]`, no `ports`, no Traefik labels;
   - `read_only: true`, `cap_drop: [ALL]`, `no-new-privileges`, a `tmpfs` for
     `/tmp`, a resource limit, and a health check of the agent card;
   - `LITELLM_API_BASE: http://litellm-dev:4000/v1` and its own
     `<PREFIX>_*` variables.
2. **Build context.** Allow the agent's files in `.dockerignore`, which
   ignores everything not listed.
3. **Settings.** Add the `<PREFIX>_*` variables, empty, to
   `.env.optional.example` and to
   [Dev environment variables](environment-variables.md#optional-agents-profile).
4. **Monitoring.** Add the service to the "Service status: Guardrails and
   tools" panels in `grafana/dashboards/stack-health/stack-health.json`; a
   repository contract fails until it is there.
5. **Records.** Add the image to [Component versions](../component-versions.md)
   and its packages' licences to
   [Third-party licences](../third-party-licences.md), with any external
   service it calls and that service's terms.
6. **Diagram.** Add the agent to `diagrams/30-agents-profile.mmd`, or give it
   its own diagram in [Dev diagrams](diagrams.md).

Then validate the change as in [SKILL.md](../../SKILL.md) (Compose
configuration with `--profile agents`, the unit tests, and the repository
contracts).

## Connect it to LiteLLM

Run these against `litellm-dev` from a container on the `internal` network,
or with the dev hostname instead of `litellm-dev:4000`. They need the master
key once.

1. **The agent's key.** Create a virtual key allowed only the agent's model,
   with a budget. Give it the alias `<agent>`; the alias is unique, and the
   [personal data](#decide-on-personal-data) exemption relies on it.

   ```sh
   curl -sS http://litellm-dev:4000/key/generate \
     -H "Authorization: Bearer $LITELLM_MASTER_KEY" -H "Content-Type: application/json" \
     -d '{"key_alias": "<agent>", "models": ["<model>"], "max_budget": 5}'
   ```

   Put the key, the model, and a random secret (`openssl rand -hex 32`) in
   `.env.optional`, then start the agent:

   ```sh
   docker compose --env-file .env --env-file .env.optional \
     --profile dev --profile agents up -d --build <agent>
   ```

2. **Register the agent.**

   ```sh
   curl -sS http://litellm-dev:4000/v1/agents \
     -H "Authorization: Bearer $LITELLM_MASTER_KEY" -H "Content-Type: application/json" \
     -d '{
       "agent_name": "<agent>",
       "agent_card_params": {"name": "<Card name>", "url": "http://<agent>:<port>/", "protocolVersion": "1.0"},
       "litellm_params": {"api_key": "<secret>"},
       "extra_headers": ["x-openwebui-user-email"]
     }'
   ```

   - Put the secret in `litellm_params.api_key`, not `static_headers`:
     `litellm-dev` sends static headers on the `/a2a` route only.
   - `extra_headers` names the caller's headers that LiteLLM forwards. Add
     none that carry credentials.
   - The secret is stored in the `litellm_dev` database, and the admin API
     returns it to administrators.

3. **Grant the agent to Open WebUI.** Add it to the agent list of Open WebUI's
   key (`OPENWEBUI_LITELLM_API_KEY`) or team. The list replaces the previous
   one, so include every agent Open WebUI should keep:

   ```sh
   curl -sS http://litellm-dev:4000/key/update \
     -H "Authorization: Bearer $LITELLM_MASTER_KEY" -H "Content-Type: application/json" \
     -d '{"key": "<OPENWEBUI_LITELLM_API_KEY>", "object_permission": {"agents": ["<agent>"]}}'
   ```

### Access control

- A key or team with an agent list can call only the listed agents, on both
  routes; any other agent returns HTTP 403.
- **A key with no agent list can call every registered agent.** LiteLLM treats
  an empty list as no restriction. Give every key that should not use agents
  an explicit list, or limit agents through teams.
- The agent's own key needs no agent grant.
- Traefik's `edge-strip-identity-headers` removes forged identity headers from
  public requests, as described in
  [Open WebUI](../open-webui.md#why-a-client-cannot-claim-another-person).

## Decide on personal data

The dev [PII masking policy](pii-policy.md) masks every request, including
calls into an agent and the agent's own model calls. An agent whose job needs
a masked category (the weather agent needs place names, `LOCATION`) cannot
work masked. Choose one:

- **Keep it masked.** Nothing to do. The agent sees tokens such as
  `<LOCATION_1>`.
- **Exempt this agent only.** Add its names to the `agent-pii-exempt`
  attachments in `litellm/modules/policies/eu-data-protection.yaml`:

  ```yaml
    - policy: agent-pii-exempt
      models: ["a2a/<agent>", "a2a_agent/<Card name>"]
    - policy: agent-pii-exempt
      keys: ["<agent>"]
      tags: ["agent-pii-exempt"]
  ```

  and give the agent's key the tag:

  ```sh
  curl -sS http://litellm-dev:4000/key/update \
    -H "Authorization: Bearer $LITELLM_MASTER_KEY" -H "Content-Type: application/json" \
    -d '{"key": "<agent key>", "metadata": {"tags": ["agent-pii-exempt"]}}'
  ```

  Add the same names to `AGENT_PII_EXEMPT_MODELS` and `AGENT_PII_EXEMPT_KEYS`
  in `scripts/stack_contracts/gateway.py`; the contract rejects any attachment
  it does not list, and any wildcard.

Why both conditions on the agent's own calls: LiteLLM lets every caller add
tags to a request, so a tag alone would let any user switch masking off. The
key alias cannot be forged, so the exemption needs the tag **and** the alias.
A user who sends the tag is still masked.

| Request | Masked |
| --- | --- |
| A user's request to any model, with or without the tag | Yes |
| A call into the agent (`a2a/<agent>` or `a2a_agent/<Card name>`) | No |
| The agent's own model calls (tag and alias `<agent>`) | No |

Whatever users write to an exempt agent reaches the agent and its model
unmasked. Record the decision in the agent's register entry.

## Offer it in Open WebUI

Open WebUI speaks only OpenAI-style chat completions; it has no A2A client.
There are two ways to reach an agent, both through LiteLLM:

| In Open WebUI | Route | Person and trace on the agent's own calls |
| --- | --- | --- |
| **The A2A agents pipe** (recommended) | `/a2a/<agent>` | Yes |
| The model `a2a/<agent>`, listed when Open WebUI's key allows it | `/v1/chat/completions` | No: on this route `litellm-dev` sends the agent no trace ID and no forwarded headers |

### Install the A2A agents pipe

`agents/openwebui/a2a_agents_pipe.py` is an Open WebUI Pipe function. It
offers each agent you list as a model. For each message it sends the user's
last message as A2A `message/send` to `/a2a/<agent>` with Open WebUI's key
and the signed-in user's `X-OpenWebUI-User-Id` and `X-OpenWebUI-User-Email`,
the same headers Open WebUI sends on model calls. It then shows the text of
the agent's reply. It calls only agents in its list and never an agent
directly.

1. In Open WebUI, open **Admin Panel → Functions**, import the file, and
   enable it. Install it once for all agents.
2. Open its **Valves** and set:

   | Valve | Value |
   | --- | --- |
   | `LITELLM_BASE_URL` | `http://litellm-dev:4000` |
   | `LITELLM_API_KEY` | Open WebUI's LiteLLM key, with a grant for each agent |
   | `AGENTS` | Comma-separated `name=Display name`, for example `weather-agent=Weather Agent` |
   | `TIMEOUT_SECONDS` | How long to wait for an answer; 120 by default |

   Valves are visible only to administrators, but the key is stored in Open
   WebUI's database.
3. Each agent appears in the model list as **A2A: Display name**. Pipe models
   are visible to administrators only; to offer one to users, open
   **Admin Panel → Settings → Models**, select it, and set its access to the
   users or groups who should have it.

To add another agent later, grant it to Open WebUI's key and append it to
`AGENTS`.

## Verify traceability

Ask the agent a question in Open WebUI, then read the spend log:

```sh
docker compose --env-file .env --env-file .env.optional exec postgres \
  psql -U "$PG_USER" -d litellm_dev -c "
    SELECT \"startTime\", call_type, model, metadata->>'user_api_key_alias' AS key_alias,
           \"user\", end_user, session_id
    FROM \"LiteLLM_SpendLogs\"
    WHERE \"startTime\" > now() - interval '10 minutes'
    ORDER BY \"startTime\";"
```

Expect:

- one `asend_message` row for model `a2a_agent/<Card name>`, with Open WebUI's
  key, the Open WebUI user ID in `user`, and the email in `end_user`;
- one or more rows for the agent's model with key alias `<agent>`, the same
  `end_user`, and the same `session_id`.

On `v1.114.0-dev.2` the `asend_message` row was sometimes missing, with no
error logged; the agent's rows were always written. Check again after a
LiteLLM upgrade.

## Promote an agent

Before an agent runs on `litellm-prod`:

1. Confirm in the dev spend log that both rows carry the person.
2. Review its personal data decision for production.
3. Send its outbound calls through a destination-filtering proxy, and check
   the terms of every external service it uses.
4. Give every production key that must not call agents an explicit agent
   list.
5. Move the service to a production profile, register the agent on
   `litellm-prod`, and point the pipe's `LITELLM_BASE_URL` at
   `http://litellm-prod:4000`.
6. Record the move in the [promotion register](../dev-to-prod-promotion-register.md).
