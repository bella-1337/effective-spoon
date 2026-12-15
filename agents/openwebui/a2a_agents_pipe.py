"""
title: A2A agents through LiteLLM
description: Offers each configured LiteLLM A2A agent as a model and calls it on the gateway's /a2a route as the signed-in user, so LiteLLM records the same person and trace on the call and on the agent's own model calls.
version: 0.2.0
licence: MIT
"""

# An Open WebUI "Pipe" (manifold) function. Install it under Admin Panel →
# Functions, then set its valves: the gateway's base URL, Open WebUI's own
# LiteLLM virtual key (which needs a grant for each agent), and the agents to
# offer. Each agent appears in the model list under its display name. See
# docs/dev/add-an-agent.md.
#
# It never talks to an agent directly: every call goes to LiteLLM, which
# checks the key's agent grant, logs the call, and forwards it to the agent.

import re
import uuid
from typing import Any

import httpx
from pydantic import BaseModel, Field, field_validator

# A LiteLLM agent name, as registered with /v1/agents; it becomes a URL path
# segment, so nothing else is allowed.
AGENT_NAME = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
# The identity headers Open WebUI's ENABLE_FORWARD_USER_INFO_HEADERS sends on
# model calls, which the gateway maps through user_header_mappings.
HEADER_VALUE = re.compile(r"^[\x20-\x7e]{1,254}$")  # printable ASCII, no CR/LF
MAX_INPUT_CHARS = 2000


def parse_agents(spec: str) -> dict[str, str]:
    """'name=Display name, other' -> {name: display name}; rejects bad names."""
    agents: dict[str, str] = {}
    for item in (part.strip() for part in spec.split(",")):
        if not item:
            continue
        name, _, label = (piece.strip() for piece in item.partition("="))
        if not AGENT_NAME.match(name):
            raise ValueError(f"invalid agent name: {name[:64]!r}")
        agents[name] = (label or name)[:64]
    return agents


class Pipe:
    class Valves(BaseModel):
        LITELLM_BASE_URL: str = Field(default="http://litellm-dev:4000", description="Gateway base URL, inside the Compose network.")
        LITELLM_API_KEY: str = Field(default="", description="Open WebUI's LiteLLM virtual key; it needs a grant for each agent below.")
        AGENTS: str = Field(default="", description="Agents to offer, comma-separated: name=Display name (for example weather-agent=Weather Agent).")
        TIMEOUT_SECONDS: float = Field(default=120.0, ge=5, le=600)

        @field_validator("AGENTS")
        @classmethod
        def _valid_agents(cls, value: str) -> str:
            parse_agents(value)
            return value

    def __init__(self) -> None:
        self.type = "manifold"
        self.name = "A2A: "
        self.valves = self.Valves()

    def pipes(self) -> list[dict[str, str]]:
        return [{"id": name, "name": label} for name, label in parse_agents(self.valves.AGENTS).items()]

    async def pipe(self, body: dict[str, Any], __user__: dict[str, Any] | None = None) -> str:
        if not self.valves.LITELLM_API_KEY:
            return "This agent function has no LiteLLM key yet. An administrator must set its valves."
        # Open WebUI names the model "<function id>.<pipe id>"; the pipe id is
        # the agent name. Only configured agents are called.
        agent = str(body.get("model", "")).split(".", 1)[-1]
        if agent not in parse_agents(self.valves.AGENTS):
            return "This agent is not offered here."
        question = _last_user_text(body.get("messages") or [])
        if not question or len(question) > MAX_INPUT_CHARS:
            return f"Please ask a question of up to {MAX_INPUT_CHARS} characters."

        headers = {"Authorization": f"Bearer {self.valves.LITELLM_API_KEY}", "Content-Type": "application/json"}
        user = __user__ or {}
        for header, field in (("X-OpenWebUI-User-Id", "id"), ("X-OpenWebUI-User-Email", "email")):
            value = user.get(field)
            if isinstance(value, str) and HEADER_VALUE.match(value):
                headers[header] = value

        request = {
            "jsonrpc": "2.0",
            "id": str(uuid.uuid4()),
            "method": "message/send",
            "params": {"message": {"role": "user", "messageId": str(uuid.uuid4()), "parts": [{"kind": "text", "text": question}]}},
        }
        url = f"{self.valves.LITELLM_BASE_URL.rstrip('/')}/a2a/{agent}"
        try:
            async with httpx.AsyncClient(timeout=self.valves.TIMEOUT_SECONDS, follow_redirects=False) as client:
                response = await client.post(url, json=request, headers=headers)
        except httpx.HTTPError:
            return "The agent could not be reached. Try again later."
        if response.status_code == 403:
            return "Your Open WebUI key is not allowed to use this agent."
        if response.status_code != 200:
            return f"The agent returned an error (HTTP {response.status_code})."
        try:
            reply = response.json()
        except ValueError:
            return "The agent returned an unreadable answer."
        return _answer_text(reply) or "The agent returned no answer."


def _last_user_text(messages: list[Any]) -> str:
    for message in reversed(messages):
        if isinstance(message, dict) and message.get("role") == "user":
            content = message.get("content")
            if isinstance(content, str):
                return content.strip()
            if isinstance(content, list):
                return " ".join(
                    part.get("text", "") for part in content if isinstance(part, dict) and part.get("type") == "text"
                ).strip()
    return ""


def _answer_text(reply: Any) -> str:
    """Text of the agent's artifacts (a task) or of its message."""
    if not isinstance(reply, dict) or "error" in reply:
        return ""
    result = reply.get("result")
    if not isinstance(result, dict):
        return ""
    task = result.get("task")
    source = task if isinstance(task, dict) else result
    sources = source.get("artifacts") or [source]
    texts = [
        part.get("text", "")
        for source in sources if isinstance(source, dict)
        for part in source.get("parts") or [] if isinstance(part, dict)
    ]
    return "\n".join(text for text in texts if text).strip()
