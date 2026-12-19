"""Проверка настоящего SDK с учебными ответами HTTP без доступа к сети."""

import json
from contextlib import ExitStack
from time import time

import httpx
import pytest

from radar.analysis.llm import LLMRateLimitError
from radar.core.config import Settings
from radar.product.gigachat import create_llm


@pytest.mark.parametrize(
    ("retry_after", "delay"),
    [(None, 60), ("invalid", 60), ("12", 12), ("Thu, 01 Jan 1970 00:02:00 GMT", 20)],
)
def test_cooldown_and_sdk_reuse(monkeypatch, retry_after, delay):
    now = 100
    events = []
    clients = []
    monkeypatch.setenv("GIGACHAT_CREDENTIALS", "ZGVtbzpkZW1v")
    monkeypatch.delenv("GIGACHAT_MODEL", raising=False)
    monkeypatch.delenv("GIGACHAT_CA_BUNDLE_FILE", raising=False)
    monkeypatch.delenv("GIGACHAT_ACCESS_TOKEN", raising=False)
    monkeypatch.setattr("radar.product.gigachat.monotonic", lambda: now)
    monkeypatch.setattr("radar.product.gigachat.time", lambda: now)

    def handle(transport, request):
        events.append(request.url.path)
        if request.url.path == "/api/v2/oauth":
            return httpx.Response(
                200,
                json={
                    "access_token": "demo-token",
                    "expires_at": int(time() + 1800) * 1000,
                },
            )
        assert request.url.path == "/v1/chat/completions"
        assert json.loads(request.content)["model"] == "GigaChat-3-Ultra"
        assert request.headers["authorization"] == "Bearer demo-token"
        if len(events) == 2:
            headers = {"retry-after": retry_after} if retry_after else {}
            return httpx.Response(
                429, headers=headers, json={"message": "Too Many Requests"}
            )
        payload = {
            "decision": "irrelevant",
            "reason": "Учебный пример",
            "topic": "Монеты",
            "confidence": 1,
        }
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": json.dumps(payload),
                        },
                    }
                ],
                "created": 100,
                "model": "GigaChat-3-Ultra",
                "object": "chat.completion",
                "usage": {
                    "prompt_tokens": 1,
                    "completion_tokens": 1,
                    "total_tokens": 2,
                },
            },
        )

    def record(client, request, **kwargs):
        clients.append(client)
        return original(client, request, **kwargs)

    original = httpx.Client.send
    monkeypatch.setattr(httpx.Client, "send", record)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    with ExitStack() as resources:
        llm = create_llm(resources, Settings(_env_file=None))
        prompts = {"system_prompt": "Учебная проверка", "user_prompt": "Монеты"}
        with pytest.raises(LLMRateLimitError):
            llm.classify(**prompts)
        assert llm.retry_after == delay
        now += delay - 1
        assert llm.retry_after == 1
        with pytest.raises(LLMRateLimitError):
            llm.map_clauses(**prompts)
        assert events == ["/api/v2/oauth", "/v1/chat/completions"]
        now += 1
        assert llm.retry_after == 0
        assert llm.classify(**prompts).decision == "irrelevant"
        assert events == [
            "/api/v2/oauth",
            "/v1/chat/completions",
            "/v1/chat/completions",
        ]
        assert clients[1] is clients[2] and not clients[1].is_closed
    assert all(client.is_closed for client in clients)
