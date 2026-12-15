# Agents behind the agent gateway

<span class="profile profile-dev">dev</span> <span class="profile profile-agents">agents</span>

[← Back to the Dev environment](README.md)

The optional `agents` profile runs an example A2A agent, `weather-agent`,
behind the development gateway's agent gateway. It shows how an agent fits
this stack so that each request stays tied to one person from the chat
interface to the agent's own model calls. Production does not run it yet
(register entry `D2P-024`).

To add your own agent and offer it in Open WebUI, follow
[Add an agent](add-an-agent.md); this page records the example's own values.

## How it fits

The [agents profile diagram](diagrams.md#agents-profile) shows the services
and the identity flow, which [Add an agent](add-an-agent.md#how-an-agent-fits)
explains. Specific to this agent:

- It accepts a JSON-RPC call only with
  `Authorization: Bearer <WEATHER_AGENT_SHARED_SECRET>`.
- It fetches weather only from Open-Meteo's two fixed URLs, and the model never
  chooses a URL. Open-Meteo's free API is for non-commercial use only.

| Service | Role | Networks | Data |
| --- | --- | --- | --- |
| `weather-agent` | A2A JSON-RPC server (protocol 1.0, with 0.3 compatibility) built from `agents/weather/` with the A2A Python SDK | `internal` | None; tasks are kept in memory |

## Start the profile

Follow [Connect it to LiteLLM](add-an-agent.md#connect-it-to-litellm) with
these values:

| Setting | Value |
| --- | --- |
| Agent name and key alias | `weather-agent` |
| Card name | `Weather Agent` |
| URL | `http://weather-agent:9999/` |
| Settings in `.env.optional` | `WEATHER_AGENT_LITELLM_KEY`, `WEATHER_AGENT_MODEL` (a model that supports tool calls), `WEATHER_AGENT_SHARED_SECRET` ([Dev environment variables](environment-variables.md#optional-agents-profile)) |
| Start | `docker compose --env-file .env --env-file .env.optional --profile dev --profile agents up -d --build weather-agent` |

## Personal data

Presidio masks place names as `LOCATION`, so masked, the agent would receive
`<LOCATION_1>` instead of the city. The stack therefore exempts this agent, as
described in [Decide on personal data](add-an-agent.md#decide-on-personal-data):

- calls into it, by the models `a2a/weather-agent` and
  `a2a_agent/Weather Agent`;
- its own model calls, by the tag `agent-pii-exempt` together with the key
  alias `weather-agent`.

Every other user request, including one that sends the tag, stays masked.

## Offer it in Open WebUI

Install the [A2A agents pipe](add-an-agent.md#install-the-a2a-agents-pipe)
with `AGENTS` set to `weather-agent=Weather Agent`, and grant `weather-agent`
to Open WebUI's key. Users then pick **A2A: Weather Agent**.

## Limits

- At most 2,000 characters per question, 3 tool rounds, 500 output tokens,
  and 8 tasks at once.
- Timeouts: 60 seconds per model call and 10 seconds per weather call.
- Clients get a generic error message. The agent's log records only the trace
  ID, never the email, a key, or the secret.

## Promotion

Follow [Promote an agent](add-an-agent.md#promote-an-agent). This agent also
needs a weather provider whose terms allow the deployment, because
Open-Meteo's free API is for non-commercial use only.
