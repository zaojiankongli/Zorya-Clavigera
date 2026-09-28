from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from sora.ports.model_profiles import active_profile_id, openai_settings


@dataclass(frozen=True, slots=True)
class ModelChunk:
    text: str
    done: bool = False
    tool_call: dict[str, Any] | None = None


class ModelProviderError(RuntimeError):
    """Safe provider failure for runtime error state, persistence and IPC.

    Only an internal code and numeric HTTP status may cross this boundary;
    never attach response bodies, request URLs, credentials or raw exceptions.
    """

    def __init__(
        self,
        code: Literal[
            "http_error", "timeout", "transport_error", "protocol_error", "provider_error"
        ],
        *,
        status_code: int | None = None,
    ) -> None:
        self.code = code
        self.status_code = status_code
        suffix = f" (HTTP {status_code})" if status_code is not None else ""
        super().__init__(f"model_provider_{code}{suffix}")


class ConversationModel(Protocol):
    profile_id: str

    def stream(
        self,
        *,
        system: str,
        history: list[dict[str, Any]],
        user_text: str,
        tools: list[dict[str, Any]] | None = None,
    ) -> AsyncIterator[ModelChunk]: ...


class OfflineModel:
    profile_id = "offline-v1"
    supports_tools = False

    async def stream(
        self,
        *,
        system: str,
        history: list[dict[str, Any]],
        user_text: str,
        tools: list[dict[str, Any]] | None = None,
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
    supports_tools = False

    def __init__(self) -> None:
        self._agent = None

    async def stream(
        self,
        *,
        system: str,
        history: list[dict[str, Any]],
        user_text: str,
        tools: list[dict[str, Any]] | None = None,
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

    Raises sanitized provider failures (never assistant text); no automatic retries.
    Supports OpenAI function-calling: pass ``tools`` (OpenAI format), stream
    yields ModelChunk(tool_call=...) once a call is fully assembled; ``history``
    may carry prior assistant tool_calls / tool result messages verbatim.
    """

    profile_id = "openai-compatible-default"
    supports_tools = True

    def __init__(
        self,
        settings: dict[str, str],
        *,
        timeout_s: float = 30.0,
        transport: Any = None,  # optional httpx.AsyncBaseTransport, for tests
    ) -> None:
        self._settings = settings
        self._timeout_s = timeout_s
        self._transport = transport

    async def stream(
        self,
        *,
        system: str,
        history: list[dict[str, Any]],
        user_text: str,
        tools: list[dict[str, Any]] | None = None,
    ) -> AsyncIterator[ModelChunk]:
        import json

        import httpx

        messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
        for h in history[-20:]:
            role = h.get("role")
            if role == "user" and h.get("content"):
                messages.append({"role": "user", "content": h["content"]})
            elif role == "assistant" and (h.get("content") or h.get("tool_calls")):
                entry: dict[str, Any] = {"role": "assistant", "content": h.get("content") or None}
                if h.get("tool_calls"):
                    entry["tool_calls"] = h["tool_calls"]
                messages.append(entry)
            elif role == "tool" and h.get("tool_call_id"):
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": h["tool_call_id"],
                        "content": str(h.get("content", "")),
                    }
                )
        if user_text:
            messages.append({"role": "user", "content": user_text})
        payload: dict[str, Any] = {
            "model": self._settings["model"],
            "messages": messages,
            "stream": True,
        }
        if tools:
            payload["tools"] = tools
        headers = {
            "Authorization": f"Bearer {self._settings['api_key']}",
            "Content-Type": "application/json",
        }
        url = self._settings["base_url"].rstrip("/") + "/chat/completions"
        try:
            client_kwargs: dict[str, Any] = {"timeout": self._timeout_s}
            if self._transport is not None:
                client_kwargs["transport"] = self._transport
            async with httpx.AsyncClient(**client_kwargs) as client:
                async with client.stream("POST", url, json=payload, headers=headers) as resp:
                    if not resp.is_success:
                        raise ModelProviderError("http_error", status_code=resp.status_code)
                    finished = False
                    # tool_calls arrive as indexed fragments across deltas
                    pending: dict[int, dict[str, Any]] = {}
                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            finished = True
                            break
                        try:
                            obj = json.loads(data)
                        except json.JSONDecodeError:
                            raise ModelProviderError("protocol_error") from None
                        if not isinstance(obj, dict) or obj.get("error") is not None:
                            raise ModelProviderError("protocol_error")
                        choices = obj.get("choices")
                        if choices == []:
                            # Optional usage-only trailer after the final choice.
                            continue
                        if (
                            not isinstance(choices, list)
                            or not choices
                            or not isinstance(choices[0], dict)
                        ):
                            raise ModelProviderError("protocol_error")
                        choice = choices[0]
                        if choice.get("finish_reason") is not None:
                            finished = True
                        delta = choice.get("delta") or {}
                        if not isinstance(delta, dict):
                            raise ModelProviderError("protocol_error")
                        piece = delta.get("content") or ""
                        if not isinstance(piece, str):
                            raise ModelProviderError("protocol_error")
                        if piece:
                            yield ModelChunk(text=piece, done=False)
                        for frag in delta.get("tool_calls") or []:
                            idx = int(frag.get("index", 0))
                            slot = pending.setdefault(
                                idx, {"id": None, "name": "", "arguments": ""}
                            )
                            if frag.get("id"):
                                slot["id"] = frag["id"]
                            fn = frag.get("function") or {}
                            if fn.get("name"):
                                slot["name"] += fn["name"]
                            if fn.get("arguments"):
                                slot["arguments"] += fn["arguments"]
                    if not finished:
                        # A clean EOF without a terminal marker can still be a
                        # truncated stream: retain partial text but never complete.
                        raise ModelProviderError("protocol_error")
                    for idx in sorted(pending):
                        slot = pending[idx]
                        if not slot["name"]:
                            continue
                        try:
                            args = json.loads(slot["arguments"]) if slot["arguments"] else {}
                        except json.JSONDecodeError:
                            args = {"_raw": slot["arguments"]}
                        if not isinstance(args, dict):
                            args = {"_raw": slot["arguments"]}
                        yield ModelChunk(
                            text="",
                            done=False,
                            tool_call={
                                "id": slot["id"] or f"call_{idx}",
                                "name": slot["name"],
                                "arguments": args,
                            },
                        )
            yield ModelChunk(text="", done=True)
        except ModelProviderError:
            raise
        except httpx.TimeoutException:
            raise ModelProviderError("timeout") from None
        except httpx.HTTPError:
            raise ModelProviderError("transport_error") from None
        except Exception:  # noqa: BLE001 - external errors may contain credentials
            raise ModelProviderError("provider_error") from None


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
