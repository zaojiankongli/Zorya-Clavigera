from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class ModelChunk:
    text: str
    done: bool = False


class ConversationModel(Protocol):
    profile_id: str

    def stream(
        self, *, system: str, history: list[dict[str, str]], user_text: str
    ) -> AsyncIterator[ModelChunk]: ...


class OfflineModel:
    """Deterministic local model: no network, always available (M1 default)."""

    profile_id = "offline-v1"

    async def stream(
        self, *, system: str, history: list[dict[str, str]], user_text: str
    ) -> AsyncIterator[ModelChunk]:
        reply = (
            f"（离线模式）我听到了：「{user_text}」。"
            "当前没有配置对话模型，我不会联网。"
            "配置 Provider 后，这里会变成真正的持续对话。"
        )
        # Stream in small pieces so cancel is observable.
        buf = reply
        step = 12
        for i in range(0, len(buf), step):
            yield ModelChunk(text=buf[i : i + step], done=False)
            await asyncio.sleep(0.01)
        yield ModelChunk(text="", done=True)


class PydanticAITestModel:
    """Uses Pydantic AI TestModel when framework is present; still no network."""

    profile_id = "pydantic-ai-test"

    def __init__(self) -> None:
        self._agent = None

    async def stream(
        self, *, system: str, history: list[dict[str, str]], user_text: str
    ) -> AsyncIterator[ModelChunk]:
        try:
            from pydantic_ai import Agent
            from pydantic_ai.models.test import TestModel
        except ImportError:
            async for c in OfflineModel().stream(
                system=system, history=history, user_text=user_text
            ):
                yield c
            return

        if self._agent is None:
            self._agent = Agent(TestModel(), system_prompt=system)
        result = await self._agent.run(user_text)
        text = str(result.output)
        for i in range(0, len(text), 16):
            yield ModelChunk(text=text[i : i + 16], done=False)
            await asyncio.sleep(0)
        yield ModelChunk(text="", done=True)


def build_model(profile: str = "offline") -> ConversationModel:
    if profile == "pydantic-ai-test":
        return PydanticAITestModel()  # type: ignore[return-value]
    return OfflineModel()  # type: ignore[return-value]


def new_operation_id() -> str:
    return str(uuid.uuid4())
