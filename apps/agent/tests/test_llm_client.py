"""What the OpenAI client actually sends, checked through the real SDK."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from dcode_agent.llm import OpenAILLMClient
from openai import AsyncOpenAI


def _client(model: str, requests: list[dict[str, Any]]) -> OpenAILLMClient:
    """A client whose HTTP layer records the request body and answers locally."""

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        requests.append(body)
        if body.get("stream"):
            chunk = {
                "id": "c",
                "object": "chat.completion.chunk",
                "created": 0,
                "model": model,
                "choices": [{"index": 0, "delta": {"content": "ok [C1]"}, "finish_reason": None}],
            }
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                text=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n",
            )
        message = {"role": "assistant", "content": "Who calls HTTPBasicAuth?"}
        return httpx.Response(
            200,
            json={
                "id": "c",
                "object": "chat.completion",
                "created": 0,
                "model": model,
                "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
            },
        )

    client = OpenAILLMClient(model=model, api_key="test-key")
    client._client = AsyncOpenAI(
        api_key="test-key",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond)),
    )
    return client


async def _run_both_calls(client: OpenAILLMClient) -> tuple[str, str | None]:
    deltas = [
        delta
        async for delta in client.stream(question="q", context="code", response_language="English")
    ]
    rewritten = await client.contextualize(
        question="who calls it?", history=[{"role": "user", "content": "HTTPBasicAuth"}]
    )
    return "".join(deltas), rewritten


@pytest.mark.asyncio
async def test_gpt_6_requests_disable_reasoning_and_use_the_current_limit() -> None:
    requests: list[dict[str, Any]] = []

    answer, rewritten = await _run_both_calls(_client("gpt-6-luna", requests))

    assert (answer, rewritten) == ("ok [C1]", "Who calls HTTPBasicAuth?")
    assert [body["max_completion_tokens"] for body in requests] == [700, 128]
    for body in requests:
        assert body["model"] == "gpt-6-luna"
        assert body["reasoning_effort"] == "none"
        assert "max_tokens" not in body
        assert "temperature" not in body


@pytest.mark.asyncio
@pytest.mark.parametrize("model", ["gpt-4o-mini", "some-openai-compatible-model"])
async def test_other_models_keep_the_original_parameters(model: str) -> None:
    requests: list[dict[str, Any]] = []

    await _run_both_calls(_client(model, requests))

    assert [(body["max_tokens"], body["temperature"]) for body in requests] == [
        (700, 0.1),
        (128, 0.0),
    ]
    for body in requests:
        assert "max_completion_tokens" not in body
        assert "reasoning_effort" not in body
