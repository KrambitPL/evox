from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field

import httpx
import pytest

from evox_api.adapters.evoagentx import PioneerEvoAgentXLLM
from evox_api.adapters.pioneer.gateway import (
    PioneerHealth,
    PioneerModelGateway,
    PioneerResponse,
    PioneerSettings,
    PioneerUsage,
)
from evox_api.domain.errors import IntegrationUnavailable


@dataclass
class _Gateway:
    available_models: tuple[str, ...] = ("pioneer-evox",)
    messages: list[tuple[dict[str, object], ...]] = field(default_factory=list)
    correlations: list[str] = field(default_factory=list)

    async def health_check(self) -> PioneerHealth:
        return PioneerHealth(healthy=True, models=self.available_models, latency_ms=1.0)

    async def generate_messages_response(
        self,
        *,
        model: str,
        messages: list[dict[str, object]],
        correlation_id: str | None = None,
    ) -> PioneerResponse:
        assert model == "pioneer-evox"
        self.messages.append(tuple(dict(message) for message in messages))
        received_correlation = correlation_id or f"correlation-{len(self.messages)}"
        self.correlations.append(received_correlation)
        return PioneerResponse(
            content=f"answer-{len(self.messages)}",
            model=model,
            correlation_id=received_correlation,
            provider_request_id=f"provider-{len(self.messages)}",
            usage=PioneerUsage(
                prompt_tokens=5,
                completion_tokens=2,
                total_tokens=7,
                cost_usd=0.01,
            ),
            latency_ms=3.0,
        )


def test_pioneer_llm_preserves_chat_history_on_sync_and_async_paths() -> None:
    gateway = _Gateway()
    llm = PioneerEvoAgentXLLM(gateway=gateway, model="pioneer-evox")
    messages = [
        {"role": "system", "content": "Follow the immutable mission."},
        {"role": "user", "content": "Resolve issue 1."},
        {"role": "assistant", "content": "I need the cited context."},
        {"role": "user", "content": "Use the retrieved context."},
    ]

    sync_result = llm.single_generate(messages, correlation_id="sync-run")
    async_result = asyncio.run(
        llm.single_generate_async(messages, correlation_id="async-run")
    )

    assert sync_result == "answer-1"
    assert async_result == "answer-2"
    assert gateway.messages == [tuple(messages), tuple(messages)]
    assert gateway.correlations == ["sync-run", "async-run"]
    assert [receipt.correlation_id for receipt in llm.receipts] == [
        "sync-run",
        "async-run",
    ]


def test_pioneer_llm_requires_the_exact_configured_model() -> None:
    with pytest.raises(IntegrationUnavailable, match="Pioneer"):
        PioneerEvoAgentXLLM(gateway=_Gateway(), model="")

    llm = PioneerEvoAgentXLLM(
        gateway=_Gateway(available_models=("another-model",)), model="pioneer-evox"
    )
    with pytest.raises(IntegrationUnavailable, match="Pioneer"):
        asyncio.run(llm.single_generate_async([{"role": "user", "content": "Resolve"}]))


@pytest.mark.asyncio
async def test_gateway_preserves_messages_and_validates_embedding_dimensions() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/v1/chat/completions":
            return httpx.Response(
                200,
                json={
                    "id": "chat-1",
                    "choices": [
                        {"message": {"role": "assistant", "content": "resolved"}}
                    ],
                    "usage": {
                        "prompt_tokens": 4,
                        "completion_tokens": 1,
                        "total_tokens": 5,
                    },
                },
            )
        return httpx.Response(
            200,
            json={
                "object": "list",
                "data": [{"object": "embedding", "embedding": [0.1, 0.2, 0.3]}],
            },
        )

    gateway = PioneerModelGateway(
        PioneerSettings(api_key="secret", max_attempts=1),
        client=httpx.AsyncClient(
            transport=httpx.MockTransport(handler), base_url="https://api.pioneer.ai/v1"
        ),
    )
    messages = [
        {"role": "system", "content": "System policy"},
        {"role": "user", "content": "Issue"},
        {"role": "assistant", "content": "Prior answer"},
    ]

    response = await gateway.generate_messages_response(
        model="pioneer-evox", messages=messages, correlation_id="run-44"
    )
    vector = await gateway.embed(
        model="pioneer-embed",
        text="outcome",
        expected_dimensions=3,
        correlation_id="embed-44",
    )

    assert response.content == "resolved"
    assert vector == [0.1, 0.2, 0.3]
    assert json.loads(requests[0].content)["messages"] == messages
    assert json.loads(requests[1].content) == {
        "input": "outcome",
        "model": "pioneer-embed",
    }
    with pytest.raises(IntegrationUnavailable, match="Pioneer"):
        await gateway.embed(
            model="pioneer-embed", text="outcome", expected_dimensions=2
        )
