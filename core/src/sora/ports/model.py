from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Protocol

from sora.ports.model_profiles import active_profile_id, openai_settings


@dataclass(frozen=True, slots=True)
class ModelChunk:
    text: str
    done: bool = False
    tool_call: dict[str, Any] | None = None


class ConversationModel(Protocol):
    profile_id: str

    def stream(
        self, *, system: str, history: list[dict[str, str]], user_text: str
    ) -> AsyncIterator[ModelChunk]: ...


class OfflineModel:
    profile_id = "offline-v1"

    async def stream(
        self, *, system: str, history: list[dict[str, str]], user_text: str
    ) -> AsyncIterator[ModelChunk]:
        reply = (
            f"（离线模式）我听到了：「{user_text}」。"
            "当前没有配置对话模型，我不会联网。"
            "配置 Provider 后，这里会变成真正的持续对话。"
        )
        buf = reply
        step = 12
        for i in range(0, len(buf), step):
            yield ModelChunk(text=buf[i : i + step], done=False)
            await asyncio.sleep(0.01)
        yield ModelChunk(text="", done=True)


class PydanticAITestModel:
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


class OpenAICompatibleModel:
    """OpenAI-compatible chat completions via httpx. No SDK required.

    Degrades clearly when key missing or request fails; never infinite-retries.
    """

    profile_id = "openai-compatible-default"

    def __init__(self, settings: dict[str, str], *, timeout_s: float = 30.0) -> None:
        self._settings = settings
        self._timeout_s = timeout_s

    async def stream(
        self, *, system: str, history: list[dict[str, str]], user_text: str
    ) -> AsyncIterator[ModelChunk]:
        import json

        import httpx

        messages: list[dict[str, str]] = [{"role": "system", "content": system}]
        for h in history[-20:]:
            if h.get("role") in {"user", "assistant"} and h.get("content"):
                messages.append({"role": h["role"], "content": h["content"]})
        messages.append({"role": "user", "content": user_text})
        payload = {
            "model": self._settings["model"],
            "messages": messages,
            "stream": True,
        }
        headers = {
            "Authorization": f"Bearer {self._settings['api_key']}",
            "Content-Type": "application/json",
        }
        url = self._settings["base_url"].rstrip("/") + "/chat/completions"
        try:
            async with httpx.AsyncClient(timeout=self._timeout_s) as client:
                async with client.stream("POST", url, json=payload, headers=headers) as resp:
                    if resp.status_code >= 400:
                        body = (await resp.aread()).decode("utf-8", errors="replace")[:200]
                        yield ModelChunk(
                            text=f"（模型网关错误 {resp.status_code}）{body}",
                            done=True,
                        )
                        return
                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        try:
                            obj = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        delta = obj.get("choices", [{}])[0].get("delta", {})
                        piece = delta.get("content") or ""
                        if piece:
                            yield ModelChunk(text=piece, done=False)
            yield ModelChunk(text="", done=True)
        except Exception as exc:  # noqa: BLE001
            yield ModelChunk(
                text=f"（无法连接模型网关：{exc}。请检查网络与配置。）",
                done=True,
            )


def build_model(profile: str | None = None) -> ConversationModel:
    pid = profile or active_profile_id()
    if pid == "pydantic-ai-test":
        return PydanticAITestModel()  # type: ignore[return-value]
    if pid == "openai-compatible-default":
        settings = openai_settings()
        if settings is None:
            return OfflineModel()
        return OpenAICompatibleModel(settings)  # type: ignore[return-value]
    return OfflineModel()


def new_operation_id() -> str:
    return str(uuid.uuid4())
