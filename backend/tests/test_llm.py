"""The OpenAI path, checked on the wire with the real library and a fake server."""

import json

import httpx
import openai
import pytest

from agents import llm
from agents.scout import EmptyReportError, ScoutAgent

_REPORT = {
    "player_name": "Test Player",
    "confidence": 0.9,
    "stats": {"pts": 10.0},
    "strengths": ["scores"],
    "sources": [],
}

_REASONING = {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "sealed"}


def _call(i: int, arguments: str | None = None) -> dict:
    return {
        "type": "function_call",
        "id": f"fc_{i}",
        "call_id": f"call_{i}",
        "name": "web_search",
        "arguments": arguments or json.dumps({"query": f"query {i}"}),
        "status": "completed",
    }


def _message(text: str) -> dict:
    return {
        "type": "message",
        "id": "msg_1",
        "role": "assistant",
        "status": "completed",
        "content": [{"type": "output_text", "text": text, "annotations": []}],
    }


def _agent(monkeypatch, *turns, status="completed"):
    monkeypatch.setenv("OPENAI_API_KEY", "not-a-real-key")
    sent: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        body = {
            "id": "resp_1",
            "object": "response",
            "created_at": 0,
            "model": llm.OPENAI_MODEL,
            "status": status,
            "output": turns[len(sent) - 1],
            "parallel_tool_calls": True,
            "tool_choice": "auto",
            "tools": [],
        }
        return httpx.Response(200, json=body)

    agent = ScoutAgent()
    agent.client.messages = llm.OpenAIMessages(
        openai.AsyncOpenAI(
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
            max_retries=0,
        )
    )
    ran: list[dict] = []

    async def fake_run_tool_inner(tool_name: str, tool_input: dict):
        ran.append(tool_input)
        agent.tool_call_counts[tool_name] += 1
        return [{"title": "t", "url": "https://www.espn.com/x", "snippet": "s"}]

    agent._run_tool_inner = fake_run_tool_inner
    return agent, sent, ran


def test_the_key_decides_who_answers(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    assert ScoutAgent().model == llm.ANTHROPIC_MODEL
    # An unset GitHub secret arrives as an empty string.
    monkeypatch.setenv("OPENAI_API_KEY", "")
    assert ScoutAgent().model == llm.ANTHROPIC_MODEL
    monkeypatch.setenv("OPENAI_API_KEY", "not-a-real-key")
    assert ScoutAgent().model == llm.OPENAI_MODEL


@pytest.mark.asyncio
async def test_a_report_with_one_round_of_tools(monkeypatch):
    first = [_REASONING, _call(0), _call(1)]
    agent, sent, ran = _agent(monkeypatch, first, [_message(json.dumps(_REPORT))])

    report = await agent._generate_once("Test Player")

    assert report["player_name"] == "Test Player"
    assert ran == [{"query": "query 0"}, {"query": "query 1"}]

    opening = sent[0]
    assert opening["model"] == llm.OPENAI_MODEL
    assert opening["store"] is False
    assert opening["instructions"] == agent._system_prompt()
    assert "temperature" not in opening
    assert opening["max_output_tokens"] > 2000
    assert {t["name"] for t in opening["tools"]} == set(agent.tool_call_counts)
    assert all(t["type"] == "function" and t["strict"] is False for t in opening["tools"])

    # The second call repeats the first turn exactly, reasoning included, and
    # then answers each tool call by its id.
    second = sent[1]["input"]
    assert second[: len(opening["input"])] == opening["input"]
    assert second[1:4] == first
    answers = second[4:]
    assert [a["call_id"] for a in answers] == ["call_0", "call_1"]
    assert all(a["type"] == "function_call_output" for a in answers)
    assert all("UNTRUSTED RETRIEVED CONTENT" in a["output"] for a in answers)


@pytest.mark.asyncio
async def test_the_tool_budget_holds(monkeypatch):
    agent, sent, ran = _agent(
        monkeypatch, [_call(i) for i in range(7)], [_message(json.dumps(_REPORT))]
    )

    await agent._generate_once("Test Player")

    assert len(ran) == ScoutAgent.MAX_TOOL_CALLS == 5
    last = sent[-1]
    assert last["tool_choice"] == "none"
    answers = [i for i in last["input"] if i.get("type") == "function_call_output"]
    assert len(answers) == 7
    assert last["input"][-1]["role"] == "user"
    assert "budget exhausted" in last["input"][-1]["content"].lower()


@pytest.mark.asyncio
async def test_a_cut_off_answer_is_not_a_report(monkeypatch):
    agent, _, _ = _agent(monkeypatch, [_message(json.dumps(_REPORT))], status="incomplete")
    with pytest.raises(EmptyReportError):
        await agent._generate_once("Test Player")


@pytest.mark.asyncio
@pytest.mark.parametrize("arguments", ["{not json", "[1, 2]"])
async def test_bad_tool_arguments_do_not_crash_the_run(monkeypatch, arguments):
    agent, _, ran = _agent(
        monkeypatch, [_call(0, arguments)], [_message(json.dumps(_REPORT))]
    )
    report = await agent._generate_once("Test Player")
    assert ran == [{}]
    assert report["player_name"] == "Test Player"
