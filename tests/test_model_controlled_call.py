"""The controlled-call contract on the wire (11.5 R2, design §8).

The budget layer is only honest if the ceiling it books is a ceiling the
provider actually enforces. These tests read the HTTP request the adapter built
rather than trusting that it "passes limits through":

- ``max_tokens`` reaches the payload, so a booked output budget is a real cap
  and not a local annotation.
- ``stream_options.include_usage`` is requested, and a returned usage trailer
  reaches the terminal chunk.
- A usage trailer that carries only some dimensions is passed through as
  partial -- the caller must be able to tell "not reported" from "zero".
- A provider that omits usage entirely yields ``usage=None``, never a
  fabricated zero, because zero is how a real charge gets refunded.
- An ordinary chat call sends no new parameters at all, so existing behaviour
  is byte-identical.
- Credentials never appear in anything the adapter raises (the pre-existing
  sanitised-error contract, re-pinned on the new code path).

No network and no money: the transport is httpx's MockTransport, and an
autouse fixture makes any real socket raise.
"""

from __future__ import annotations

import json

import httpx
import pytest

from sora.ports.model import (
    ModelAdapterCapabilities,
    ModelProviderError,
    ModelRequestLimits,
    ModelUsage,
    OpenAICompatibleModel,
)

SETTINGS = {
    "api_key": "sk-secret-value",
    "base_url": "https://gateway.invalid/v1",
    "model": "test-model",
}


@pytest.fixture(autouse=True)
def forbid_real_http(monkeypatch):
    async def deny_async(*args, **kwargs):
        raise AssertionError("Tests must use MockTransport, never the network")

    def deny_sync(*args, **kwargs):
        raise AssertionError("Tests must use MockTransport, never the network")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", deny_async)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", deny_sync)


def sse(obj: dict) -> bytes:
    return ("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode()


def content(value: str) -> bytes:
    return sse({"choices": [{"delta": {"content": value}}]})


def done() -> bytes:
    return sse({"choices": [{"delta": {}, "finish_reason": "stop"}]})


class Stream(httpx.AsyncByteStream):
    def __init__(self, items):
        self.items = items

    async def __aiter__(self):
        for item in self.items:
            if isinstance(item, BaseException):
                raise item
            yield item

    async def aclose(self):
        return None


def recorder(*items: bytes) -> tuple[httpx.MockTransport, list[dict]]:
    """A transport that records every request body it was handed."""

    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            stream=Stream(list(items)),
            headers={"content-type": "text/event-stream"},
        )

    return httpx.MockTransport(handler), seen


async def _collect(model: OpenAICompatibleModel, **kwargs) -> tuple[str, object]:
    text: list[str] = []
    usage = None
    async for chunk in model.stream(system="sys", history=[], user_text="hello", **kwargs):
        if chunk.usage is not None:
            usage = chunk.usage
        if chunk.text:
            text.append(chunk.text)
    return "".join(text), usage


def test_capabilities_are_declared_and_true() -> None:
    caps = OpenAICompatibleModel(SETTINGS).capabilities
    assert caps.supports_request_limits is True
    assert caps.reports_usage is True
    assert caps.missing_for(needs_usage=True) is None


def test_capability_gaps_are_reported_rather_than_assumed_away() -> None:
    weak = ModelAdapterCapabilities(supports_request_limits=False, reports_usage=True)
    assert weak.missing_for(needs_usage=True) is not None
    no_usage = ModelAdapterCapabilities(supports_request_limits=True, reports_usage=False)
    assert no_usage.missing_for(needs_usage=False) is None
    assert no_usage.missing_for(needs_usage=True) is not None


@pytest.mark.asyncio
async def test_the_output_ceiling_reaches_the_wire() -> None:
    transport, seen = recorder(content("片段"), done())
    model = OpenAICompatibleModel(SETTINGS, transport=transport)
    text, _ = await _collect(
        model, limits=ModelRequestLimits(max_output_tokens=321, deadline_s=5.0)
    )
    assert text == "片段"
    assert seen[0]["max_tokens"] == 321
    # Usage must be requested explicitly or the number never arrives.
    assert seen[0]["stream_options"] == {"include_usage": True}


@pytest.mark.asyncio
async def test_a_chat_call_without_limits_sends_no_ceiling() -> None:
    """Existing chat must be unchanged: no invented parameters."""

    transport, seen = recorder(content("你好"), done())
    model = OpenAICompatibleModel(SETTINGS, transport=transport)
    await _collect(model)
    assert "max_tokens" not in seen[0]
    assert "stream_options" not in seen[0]


@pytest.mark.asyncio
async def test_reported_usage_reaches_the_terminal_chunk() -> None:
    transport, _ = recorder(
        content("片段"),
        sse({"choices": [], "usage": {"prompt_tokens": 120, "completion_tokens": 45}}),
        done(),
    )
    model = OpenAICompatibleModel(SETTINGS, transport=transport)
    _text, usage = await _collect(model, limits=ModelRequestLimits(max_output_tokens=100))
    assert isinstance(usage, ModelUsage)
    assert usage.input_tokens == 120
    assert usage.output_tokens == 45
    assert usage.tokens_are_exact is True


@pytest.mark.asyncio
async def test_a_partial_usage_block_is_passed_through_as_partial() -> None:
    """Only output counted is still a true number about output."""

    transport, _ = recorder(
        content("片段"),
        sse({"choices": [], "usage": {"completion_tokens": 45}}),
        done(),
    )
    model = OpenAICompatibleModel(SETTINGS, transport=transport)
    _text, usage = await _collect(model, limits=ModelRequestLimits(max_output_tokens=100))
    assert isinstance(usage, ModelUsage)
    assert usage.output_tokens == 45
    assert usage.input_tokens is None
    assert usage.tokens_are_exact is False, "缺一侧就不能声称精确"


@pytest.mark.asyncio
async def test_absent_usage_is_none_and_never_zero() -> None:
    """Zero would refund a call that really happened."""

    transport, _ = recorder(content("片段"), done())
    model = OpenAICompatibleModel(SETTINGS, transport=transport)
    _text, usage = await _collect(model, limits=ModelRequestLimits(max_output_tokens=100))
    assert usage is None
    assert ModelUsage().encumbers() == 0


@pytest.mark.asyncio
async def test_a_controlled_call_carries_no_tools() -> None:
    """One text generation per background step; tools are a separate capability."""

    transport, seen = recorder(content("片段"), done())
    model = OpenAICompatibleModel(SETTINGS, transport=transport)
    await _collect(model, limits=ModelRequestLimits(max_output_tokens=100), tools=None)
    assert "tools" not in seen[0]


@pytest.mark.asyncio
async def test_a_provider_failure_never_leaks_the_key_or_url() -> None:
    """The sanitised-error contract, re-pinned on the controlled path."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(
            f"failed to reach {SETTINGS['base_url']} with {SETTINGS['api_key']}",
            request=request,
        )

    model = OpenAICompatibleModel(SETTINGS, transport=httpx.MockTransport(handler))
    with pytest.raises(ModelProviderError) as excinfo:
        await _collect(model, limits=ModelRequestLimits(max_output_tokens=10))
    rendered = str(excinfo.value)
    assert "sk-secret-value" not in rendered
    assert "gateway.invalid" not in rendered


@pytest.mark.asyncio
async def test_a_timeout_is_classified_and_never_retried() -> None:
    """One reservation, one request: a retry must be a new attempt."""

    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        raise httpx.ReadTimeout("slow", request=request)

    model = OpenAICompatibleModel(SETTINGS, transport=httpx.MockTransport(handler))
    with pytest.raises(ModelProviderError) as excinfo:
        await _collect(
            model, limits=ModelRequestLimits(max_output_tokens=10, max_transport_attempts=1)
        )
    assert excinfo.value.code == "timeout"
    assert len(calls) == 1, "适配器层不得自行重发"


def test_offline_and_test_models_declare_no_controlled_capability() -> None:
    """A double must never satisfy the paid-path check."""

    from sora.ports.model import OfflineModel, PydanticAITestModel

    for model in (OfflineModel(), PydanticAITestModel()):
        caps: ModelAdapterCapabilities = model.capabilities
        assert caps.missing_for(needs_usage=True) is not None
        assert caps.missing_for(needs_usage=False) is not None
