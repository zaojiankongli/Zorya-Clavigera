from __future__ import annotations

import asyncio
import logging
import os
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from sora.ports.model_profiles import (
    active_profile_id,
    controlled_call_disables_thinking,
    openai_settings,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ModelUsage:
    """Token/request accounting for one completed model call.

    ``tokens_are_exact`` is the load-bearing field. A provider that does not
    return usage still produced output, so the caller must record the estimate
    *as an estimate* and keep the budget occupied (design §7): writing 0 for an
    unmeasured call would silently refund a charge that may have happened.
    """

    request_count: int = 1
    input_tokens: int | None = None
    output_tokens: int | None = None
    tokens_are_exact: bool = False
    # A *subset* of output_tokens, reported by thinking providers (measured on
    # SiliconFlow Qwen3.5-27B: completion 204 of which reasoning 202). It is not
    # additive, so budget dimensions stay request_count/input/output. Its only
    # job is to make an over-ceilied call explainable instead of mysterious.
    reasoning_tokens: int | None = None
    # A *subset* of input_tokens that the provider served from its prompt
    # cache (OpenAI-shaped: prompt_tokens_details.cached_tokens; DeepSeek:
    # prompt_cache_hit_tokens). Like reasoning_tokens it is not additive, so it
    # never enters a budget dimension -- its only job is to make the cache
    # prefix observable. None means "the provider did not report it", which is
    # NOT the same as zero cache hits: an adapter whose provider has no cache
    # and one that hit nothing on this turn are different facts, and the
    # difference is what decides whether a hit-rate gate would be measuring
    # anything at all.
    cached_input_tokens: int | None = None

    def encumbers(self) -> int:
        """Units to hold for this call when nothing better is known.

        With unknown token counts the only honest number is a floor of the
        reservation, which the caller already sized; report 0 here and let the
        budget store keep the existing reservation instead of refunding it.
        """

        if self.tokens_are_exact:
            return int(self.input_tokens or 0) + int(self.output_tokens or 0)
        return 0


@dataclass(frozen=True, slots=True)
class ModelRequestLimits:
    """Per-request ceilings for a *controlled* call (design §8).

    Optional everywhere so existing chat keeps working unchanged. A caller that
    needs a guarantee (an autonomous or otherwise unattended step) must pass
    these AND check that the adapter declares support — an adapter that silently
    ignores them is worse than one that refuses, because the caller's budget
    accounting would then be fiction.
    """

    max_output_tokens: int | None = None
    deadline_s: float | None = None
    # Zero implicit re-dispatch. A retry is a new attempt with a fresh
    # reservation, never a hidden second request on one budget.
    max_transport_attempts: int = 1


@dataclass(frozen=True, slots=True)
class ModelAdapterCapabilities:
    """What an adapter actually enforces, declared by the adapter itself.

    Kept as data rather than a `hasattr` probe so a claim can be tested and so
    adding a field cannot be silently ignored by an older implementation.
    """

    supports_request_limits: bool = False
    reports_usage: bool = False

    def missing_for(self, *, needs_usage: bool) -> str | None:
        """Return why this adapter may not run a controlled call, or None."""

        if not self.supports_request_limits:
            return "adapter does not enforce request limits"
        if needs_usage and not self.reports_usage:
            return "adapter does not report usage"
        return None


@dataclass(frozen=True, slots=True)
class ModelChunk:
    text: str
    done: bool = False
    tool_call: dict[str, Any] | None = None
    # Present on the terminal chunk when the provider reported usage. Absent
    # means "not reported", which is NOT the same as zero.
    usage: ModelUsage | None = None
    # Omni voice models (ports/omni.py) return speech alongside the text
    # transcript; the terminal chunk carries the whole utterance audio
    # (base64). Absent on every text-model chunk -- the field existing is
    # what tells the runtime "speech already exists, skip chained TTS".
    audio_base64: str | None = None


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
        limits: ModelRequestLimits | None = None,
    ) -> AsyncIterator[ModelChunk]: ...


class OfflineModel:
    profile_id = "offline-v1"
    supports_tools = False
    # Offline produces canned text and reaches no network, so it honours no
    # ceiling and reports no usage. It must never satisfy a controlled call.
    capabilities = ModelAdapterCapabilities()

    async def stream(
        self,
        *,
        system: str,
        history: list[dict[str, Any]],
        user_text: str,
        tools: list[dict[str, Any]] | None = None,
        limits: ModelRequestLimits | None = None,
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
    # A test double: it enforces no ceiling and returns no usage, so it is
    # refused on any paid/unattended path by the capability check.
    capabilities = ModelAdapterCapabilities()

    def __init__(self) -> None:
        self._agent = None

    async def stream(
        self,
        *,
        system: str,
        history: list[dict[str, Any]],
        user_text: str,
        tools: list[dict[str, Any]] | None = None,
        limits: ModelRequestLimits | None = None,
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


#: Streaming read timeout for one chat call. Measured 2026-10-19 on the configured
#: OpenAI-compatible gateway: a cold call's first chunk took 13.28 s, and a real
#: packaged run failed after 30.87 s with zero chunks (`model_provider_timeout`),
#: i.e. the gateway sometimes sends nothing for over 30 s. 60 s matches the
#: gateway's own default deadline (SORA_GATEWAY_TIMEOUT_S) and leaves room above the
#: measured cold path. Override with SORA_OPENAI_TIMEOUT_S (1..600 s).
DEFAULT_MODEL_TIMEOUT_S = 60.0


def model_timeout_s(settings: dict[str, str]) -> float:
    """Resolve the streaming timeout: explicit setting, then env, then the default.

    Bad values fall back instead of failing the adapter: a hand-edited config file
    with `"0"` must not make every turn crash.
    """
    raw = settings.get("timeout_s") or os.environ.get("SORA_OPENAI_TIMEOUT_S") or ""
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return DEFAULT_MODEL_TIMEOUT_S
    if not 1.0 <= value <= 600.0:
        return DEFAULT_MODEL_TIMEOUT_S
    return value


class OpenAICompatibleModel:
    """OpenAI-compatible chat completions via httpx. No SDK required.

    Raises sanitized provider failures (never assistant text); no automatic retries.
    Supports OpenAI function-calling: pass ``tools`` (OpenAI format), stream
    yields ModelChunk(tool_call=...) once a call is fully assembled; ``history``
    may carry prior assistant tool_calls / tool result messages verbatim.
    """

    profile_id = "openai-compatible-default"
    supports_tools = True
    # Declared, and enforced below: the output ceiling is mapped onto the
    # wire parameter and usage is requested from the stream. This is the only
    # adapter allowed on the controlled path, and only because these two are
    # real rather than aspirational.
    capabilities = ModelAdapterCapabilities(
        supports_request_limits=True, reports_usage=True
    )

    def __init__(
        self,
        settings: dict[str, str],
        *,
        timeout_s: float | None = None,
        transport: Any = None,  # optional httpx.AsyncBaseTransport, for tests
    ) -> None:
        self._settings = settings
        # Resolved here, not at the two construction sites: build_model() and the
        # capability registry both build this adapter, and a timeout that depends on
        # which one you came through is the kind of difference nobody finds twice.
        self._timeout_s = timeout_s if timeout_s is not None else model_timeout_s(settings)
        self._transport = transport
        # Set by the last controlled call whose billed output exceeded the ceiling
        # we asked for. Read before dispatch by the step executor.
        self.ceiling_breach: str | None = None

    # Runtime probe: the chat budget asks for stream usage only when the
    # adapter can request it, so doubles and the offline model keep their
    # exact call shape.
    supports_usage_request = True

    async def stream(
        self,
        *,
        system: str,
        history: list[dict[str, Any]],
        user_text: str,
        tools: list[dict[str, Any]] | None = None,
        limits: ModelRequestLimits | None = None,
        want_usage: bool = False,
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
        # Controlled calls get the ceiling on the wire and usage in the stream.
        # Without this the ceiling would exist only in our bookkeeping, which is
        # exactly the "the budget is fiction" failure the design forbids.
        # Plain chat asks for usage too when the caller explicitly wants it
        # (F1 chat guard settles per-request ledger rows); without that ask the
        # request stays minimal -- a gateway that rejects unknown fields must
        # not break over an unrequested stream_options.
        wants_usage = limits is not None or bool(want_usage)
        if limits is not None and limits.max_output_tokens is not None:
            payload["max_tokens"] = int(limits.max_output_tokens)
            # A thinking provider bills its chain of thought inside
            # completion_tokens and does NOT bound it with max_tokens (measured:
            # ceiling 32, billed 204, of which 202 were reasoning). Only the
            # user's explicit opt-in adds the switch, because a gateway that
            # rejects unknown body fields would fail the whole call over it.
            if controlled_call_disables_thinking():
                payload["enable_thinking"] = False
        if wants_usage:
            payload["stream_options"] = {"include_usage": True}
        headers = {
            "Authorization": f"Bearer {self._settings['api_key']}",
            "Content-Type": "application/json",
        }
        url = self._settings["base_url"].rstrip("/") + "/chat/completions"
        # A per-call deadline overrides the client default; the client timeout
        # stays as the outer bound for the whole exchange.
        timeout = self._timeout_s
        if limits is not None and limits.deadline_s is not None:
            timeout = max(0.1, float(limits.deadline_s))
        usage: ModelUsage | None = None
        try:
            # trust_env=False：网关地址由用户显式配置，环境代理不该截走它
            #（P-388 在 media_fetch 建立的同一纪律）。
            client_kwargs: dict[str, Any] = {"timeout": timeout, "trust_env": False}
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
                        # A usage-only trailer carries no choices; record it
                        # instead of rejecting it as a malformed chunk.
                        if obj.get("usage") is not None and obj.get("choices") in (None, []):
                            usage = _usage_from_payload(obj.get("usage"))
                            continue
                        choices = obj.get("choices")
                        if choices == []:
                            # Optional usage-only trailer after the final choice.
                            continue
                        # Some gateways (measured on Zhipu bigmodel) attach the
                        # usage object to the FINAL choice event instead of a
                        # separate trailer. Read it wherever it arrives; the
                        # terminal chunk carries whichever usage was seen last.
                        if obj.get("usage") is not None:
                            usage = _usage_from_payload(obj.get("usage"))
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
            # The terminal chunk carries usage when the provider sent it. An
            # absent usage here is reported as absent, never as zero, so the
            # caller keeps its reservation instead of refunding a real charge.
            ceiling = limits.max_output_tokens if limits is not None else None
            if ceiling is not None and usage is not None and usage.output_tokens is not None:
                billed = int(usage.output_tokens)
                if billed > int(ceiling):
                    # Measured on a thinking gateway: ceiling 32 billed 204, because
                    # the chain of thought is neither returned as text nor bounded by
                    # max_tokens. Nothing errored, so this is recorded rather than
                    # raised -- the next step refuses before it holds budget.
                    self.ceiling_breach = (
                        f"billed {billed} output tokens against a requested ceiling of "
                        f"{ceiling}; a thinking gateway honours the ceiling only with "
                        f"SORA_OPENAI_DISABLE_THINKING=1"
                    )
                else:
                    self.ceiling_breach = None
            yield ModelChunk(text="", done=True, usage=usage)
        except ModelProviderError:
            raise
        except httpx.TimeoutException:
            raise ModelProviderError("timeout") from None
        except httpx.HTTPError:
            raise ModelProviderError("transport_error") from None
        except Exception as exc:  # noqa: BLE001 - external errors may contain credentials
            # 只记异常类型：外部错误的正文可能带密钥或 URL，绝不能进日志；
            # 但「provider_error」这四个字如果没有类型，排查就只剩猜测。
            logger.warning("model provider call failed: %s", type(exc).__name__)
            raise ModelProviderError("provider_error") from None


def _usage_from_payload(raw: Any) -> ModelUsage | None:
    """Read an OpenAI-shaped usage object, or None when it is unusable.

    A partially reported usage block is still worth returning: a provider that
    counted only output tokens has told us something true, and the caller keeps
    the rest of its reservation for the missing dimension.
    """

    if not isinstance(raw, dict):
        return None
    prompt = raw.get("prompt_tokens")
    completion = raw.get("completion_tokens")
    if not isinstance(prompt, int) and not isinstance(completion, int):
        return None
    details = raw.get("completion_tokens_details")
    reasoning = details.get("reasoning_tokens") if isinstance(details, dict) else None
    # bool is an int subclass, so a provider reporting ``true`` is not a count.
    counted_reasoning = (
        reasoning if isinstance(reasoning, int) and not isinstance(reasoning, bool) else None
    )
    return ModelUsage(
        request_count=1,
        input_tokens=prompt if isinstance(prompt, int) else None,
        output_tokens=completion if isinstance(completion, int) else None,
        # A missing side means the number is not fully known, so the pair must
        # not be reported as exact.
        tokens_are_exact=isinstance(prompt, int) and isinstance(completion, int),
        reasoning_tokens=counted_reasoning,
        cached_input_tokens=_cached_input_tokens(raw),
    )


def _cached_input_tokens(raw: dict[str, Any]) -> int | None:
    """Read a provider's prompt-cache hit count, or None when it reported none.

    Two shapes are in use and both are read, because "which field a gateway
    fills" is a property of the gateway, not of the caller:

    * OpenAI-shaped ``prompt_tokens_details.cached_tokens`` -- served from an
      automatic prefix cache;
    * DeepSeek-shaped ``prompt_cache_hit_tokens`` -- a top-level sibling of
      ``prompt_tokens`` that *is* already included in it.

    Both are reported as a subset of input tokens, so the result is never
    added to anything: it exists to be compared against input_tokens.

    A negative or non-integer reading is discarded rather than clamped, for the
    same reason a partial usage block is kept: an unusable number and a missing
    number are both "not reported", and neither may be mistaken for a miss.
    """

    candidates: list[Any] = [raw.get("prompt_cache_hit_tokens")]
    details = raw.get("prompt_tokens_details")
    if isinstance(details, dict):
        candidates.append(details.get("cached_tokens"))
    for candidate in candidates:
        if isinstance(candidate, int) and not isinstance(candidate, bool) and candidate >= 0:
            return candidate
    return None


def build_model(profile: str | None = None) -> ConversationModel:
    pid = profile or active_profile_id()
    if pid == "pydantic-ai-test":
        return PydanticAITestModel()  # type: ignore[return-value]
    if pid == "openai-compatible-default":
        settings = openai_settings()
        if settings is None:
            return OfflineModel()
        return OpenAICompatibleModel(settings)  # type: ignore[return-value]
    if pid == "omni-compatible":
        from sora.ports.omni import OmniChatModel, omni_settings_from_env

        settings = omni_settings_from_env()
        if settings is None:
            return OfflineModel()  # zero-provider: unconfigured omni never connects
        return OmniChatModel(settings)  # type: ignore[return-value]
    return OfflineModel()


def new_operation_id() -> str:
    return str(uuid.uuid4())
