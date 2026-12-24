"""One async client for the scout loop, whichever company serves the model.

The loop speaks the Anthropic message format. When OPENAI_API_KEY is set, the
same call goes to OpenAI's Responses API instead, and the answer comes back in
the shape the loop already reads. With no OpenAI key, calls go to Anthropic as
before.
"""

from __future__ import annotations

import json
import os
from types import SimpleNamespace
from typing import Any

from anthropic import AsyncAnthropic
from openai import AsyncOpenAI

ANTHROPIC_MODEL = "claude-sonnet-4-6"
OPENAI_MODEL = "gpt-6.2-sol"

# OpenAI counts reasoning tokens against the output cap, and this model always
# reasons. The loop sets its cap for the visible answer, so add room for it.
REASONING_ROOM = 8000


def _tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "name": tool["name"],
            "description": tool["description"],
            "parameters": tool["input_schema"],
            # The schemas have optional fields, which strict mode does not allow.
            "strict": False,
        }
        for tool in tools
    ]


def _input_items(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for message in messages:
        content = message["content"]
        if isinstance(content, str):
            items.append({"role": message["role"], "content": content})
            continue
        replay = [block for block in content if block["type"] == "replay"]
        if replay:
            # The model's own turn, sent back exactly as it came.
            items.extend(replay[0]["items"])
            continue
        for block in content:
            if block["type"] == "tool_result":
                items.append(
                    {
                        "type": "function_call_output",
                        "call_id": block["tool_use_id"],
                        "output": block["content"],
                    }
                )
            elif block["type"] == "text":
                items.append({"role": message["role"], "content": block["text"]})
    return items


def _arguments(raw: str) -> dict[str, Any]:
    try:
        parsed = json.loads(raw)
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _content(response: Any) -> list[SimpleNamespace]:
    # A response cut off by the cap holds half an answer, so return none. The
    # agent treats that as an empty report and tries once more.
    if response.status != "completed":
        return []
    blocks = [
        SimpleNamespace(
            type="tool_use", id=item.call_id, name=item.name, input=_arguments(item.arguments)
        )
        for item in response.output
        if item.type == "function_call"
    ]
    if response.output_text:
        blocks.append(SimpleNamespace(type="text", text=response.output_text))
    # Nothing is stored on OpenAI's side, so every output item, reasoning
    # included, has to go back with the tool results.
    blocks.append(
        SimpleNamespace(type="replay", items=[item.to_dict() for item in response.output])
    )
    return blocks


class OpenAIMessages:
    def __init__(self, inner: Any) -> None:
        self._inner = inner

    async def create(
        self, *, model, max_tokens, system, tools, messages, timeout, tool_choice=None, temperature=None
    ):
        # temperature is accepted and dropped: this model does not support it.
        kwargs = {"tool_choice": tool_choice["type"]} if tool_choice else {}
        response = await self._inner.responses.create(
            model=model,
            instructions=system,
            input=_input_items(messages),
            tools=_tools(tools),
            reasoning={"effort": "low"},
            max_output_tokens=max_tokens + REASONING_ROOM,
            store=False,
            timeout=timeout,
            **kwargs,
        )
        return SimpleNamespace(content=_content(response))


def make_client() -> tuple[Any, str]:
    """The client and the model name to use with it."""
    if os.getenv("OPENAI_API_KEY", "").strip():
        return SimpleNamespace(messages=OpenAIMessages(AsyncOpenAI())), OPENAI_MODEL
    return AsyncAnthropic(api_key=os.getenv("ANTHROPIC_API_KEY")), ANTHROPIC_MODEL
