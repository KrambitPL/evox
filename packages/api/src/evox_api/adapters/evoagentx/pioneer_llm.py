"""EvoAgentX BaseLLM implementation backed exclusively by Pioneer."""

from __future__ import annotations

import asyncio
import os
import threading
from collections.abc import Coroutine
from typing import Any

from evoagentx.models.base_model import BaseLLM
from evoagentx.models.model_configs import LLMConfig

from evox_api.adapters.pioneer.gateway import PioneerModelGateway, PioneerResponse
from evox_api.domain.errors import IntegrationUnavailable


class PioneerEvoAgentXLLM(BaseLLM):
    """Preserve EvoAgentX chat messages while using Pioneer's reviewed route."""

    def __init__(self, *, gateway: PioneerModelGateway, model: str) -> None:
        if not model.strip():
            raise IntegrationUnavailable("pioneer")
        self._gateway = gateway
        self._model = model
        self._model_verified = False
        self._receipts: list[PioneerResponse] = []
        self._receipt_lock = threading.Lock()
        super().__init__(config=LLMConfig(llm_type="Pioneer", model=model))

    @classmethod
    def from_environment(cls, gateway: PioneerModelGateway) -> PioneerEvoAgentXLLM:
        model = os.environ.get("PIONEER_MODEL", "")
        if not model.strip():
            raise IntegrationUnavailable("pioneer")
        return cls(gateway=gateway, model=model)

    @property
    def receipts(self) -> tuple[PioneerResponse, ...]:
        with self._receipt_lock:
            return tuple(self._receipts)

    def init_model(self) -> None:
        """BaseLLM hook; the live model is verified before the first request."""

    def formulate_messages(
        self, prompts: list[str], system_messages: list[str] | None = None
    ) -> list[list[dict[str, str]]]:
        systems = system_messages or [""] * len(prompts)
        formulated: list[list[dict[str, str]]] = []
        for prompt, system_message in zip(prompts, systems, strict=True):
            messages: list[dict[str, str]] = []
            if system_message:
                messages.append({"role": "system", "content": system_message})
            messages.append({"role": "user", "content": prompt})
            formulated.append(messages)
        return formulated

    def single_generate(self, messages: list[dict[str, Any]], **kwargs: Any) -> str:
        return _run_sync(self._generate(messages, correlation_id=kwargs.get("correlation_id")))

    def batch_generate(
        self, batch_messages: list[list[dict[str, Any]]], **kwargs: Any
    ) -> list[str]:
        return [self.single_generate(messages, **kwargs) for messages in batch_messages]

    async def single_generate_async(
        self, messages: list[dict[str, Any]], **kwargs: Any
    ) -> str:
        return await self._generate(messages, correlation_id=kwargs.get("correlation_id"))

    async def _generate(
        self, messages: list[dict[str, Any]], *, correlation_id: str | None
    ) -> str:
        if not self._model_verified:
            health = await self._gateway.health_check()
            if not health.healthy or self._model not in health.models:
                raise IntegrationUnavailable("pioneer")
            self._model_verified = True
        response = await self._gateway.generate_messages_response(
            model=self._model,
            messages=[dict(message) for message in messages],
            correlation_id=correlation_id,
        )
        with self._receipt_lock:
            self._receipts.append(response)
        return response.content


def _run_sync(operation: Coroutine[Any, Any, str]) -> str:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(operation)
    raise RuntimeError(
        "Synchronous Pioneer generation cannot run on an active event loop; "
        "use single_generate_async or execute EvoAgentX generation in a worker thread."
    )
