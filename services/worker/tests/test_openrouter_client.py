"""Tests for OpenRouterClient's request/retry behavior."""

import json

import httpx

from services.worker.router.clients.openrouter import (
    OPENROUTER_BASE_URL,
    OpenRouterClient,
)


def _mock_client(handler) -> httpx.Client:
    return httpx.Client(
        base_url=OPENROUTER_BASE_URL, transport=httpx.MockTransport(handler)
    )


def _completion_response(text: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "gen-1",
            "model": "test-model",
            "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 5},
        },
    )


def test_translate_retries_with_reasoning_enabled_when_provider_requires_it():
    """Regression: x-ai/grok-4.6, google/gemini-3.7-flash, and
    qwen/qwen3.8-2.4t-a95b all 400 with 'Reasoning is mandatory for this
    endpoint and cannot be disabled' when reasoning.enabled=false is sent -
    which the client sends on every call by default (REASONING_ENABLED=false).
    Every request to these models failed until the client learned to retry
    once with reasoning left on instead of disabling it unconditionally."""
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        calls.append(payload)
        if payload.get("reasoning") == {"enabled": False}:
            return httpx.Response(
                400,
                json={
                    "error": {
                        "message": "Reasoning is mandatory for this endpoint and cannot be disabled.",
                        "code": 400,
                    }
                },
            )
        return _completion_response("Bonjour le monde.")

    client = OpenRouterClient(api_key="fake-key")
    client.client = _mock_client(handler)

    result = client.translate(
        model="x-ai/grok-4.6",
        system_prompt="Translate to French.",
        user_prompt="Hello world.",
    )

    assert result.text == "Bonjour le monde."
    assert len(calls) == 2
    assert calls[0]["reasoning"] == {"enabled": False}
    assert "reasoning" not in calls[1]


def test_translate_does_not_retry_other_400s_with_reasoning_enabled():
    """A 400 for an unrelated reason (bad model id, malformed request) must
    not be reinterpreted as the mandatory-reasoning case - only the exact
    provider message should flip the reasoning flag."""
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content))
        return httpx.Response(
            400, json={"error": {"message": "model not found", "code": 400}}
        )

    client = OpenRouterClient(api_key="fake-key")
    client.client = _mock_client(handler)

    try:
        client.translate(
            model="not/a-real-model",
            system_prompt="Translate to French.",
            user_prompt="Hello world.",
            max_retries=0,
        )
        raised = False
    except Exception:
        raised = True

    assert raised
    assert len(calls) == 1
    assert calls[0]["reasoning"] == {"enabled": False}
