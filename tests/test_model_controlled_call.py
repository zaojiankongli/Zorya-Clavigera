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
- The thinking-chain switch is opt-in and belongs to the controlled path only:
  a thinking provider bills its chain of thought inside ``completion_tokens``
  and does not bound it with ``max_tokens``, so a booked ceiling is fiction
  until the switch is sent — and inventing that parameter for every gateway
  would break gateways that reject unknown fields.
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


DISABLE_KEY = "SORA_OPENAI_" + "DISABLE_THINKING"


def _opted_in(monkeypatch: pytest.MonkeyPatch, value: str = "1") -> None:
    monkeypatch.setenv(DISABLE_KEY, value)


@pytest.mark.asyncio
async def test_the_thinking_switch_is_absent_unless_the_user_opts_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Default must not add a field: a gateway that rejects unknown parameters
    would fail every controlled call because of one we decided to invent."""

    monkeypatch.delenv(DISABLE_KEY, raising=False)
    transport, seen = recorder(content("片段"), done())
    model = OpenAICompatibleModel(SETTINGS, transport=transport)
    await _collect(model, limits=ModelRequestLimits(max_output_tokens=32))
    assert "enable_thinking" not in seen[0]


@pytest.mark.asyncio
async def test_an_opted_in_ceiling_call_turns_the_chain_of_thought_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Measured: ceiling 32 billed 204 (202 reasoning) without this, 1 with it."""

    _opted_in(monkeypatch)
    transport, seen = recorder(content("片段"), done())
    model = OpenAICompatibleModel(SETTINGS, transport=transport)
    await _collect(model, limits=ModelRequestLimits(max_output_tokens=32))
    assert seen[0]["max_tokens"] == 32
    assert seen[0]["enable_thinking"] is False


@pytest.mark.asyncio
async def test_opting_in_leaves_an_ordinary_chat_call_untouched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only the controlled path promised a ceiling, so only it may alter the model."""

    _opted_in(monkeypatch)
    transport, seen = recorder(content("你好"), done())
    model = OpenAICompatibleModel(SETTINGS, transport=transport)
    await _collect(model)
    assert "enable_thinking" not in seen[0]
    assert "max_tokens" not in seen[0]


@pytest.mark.parametrize(
    "value,expected",
    [
        ("1", True),
        ("true", True),
        ("ON", True),
        (" 1 ", True),
        ("0", False),
        ("", False),
        ("false", False),
    ],
)
def test_the_opt_in_parses_only_truthy_values(
    monkeypatch: pytest.MonkeyPatch, value: str, expected: bool
) -> None:
    from sora.ports.model_profiles import controlled_call_disables_thinking

    monkeypatch.setenv(DISABLE_KEY, value)
    assert controlled_call_disables_thinking() is expected


def test_the_opt_in_also_reads_the_hand_edited_config_file(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The shell injects env, but a hand-edited provider file must resolve the same."""

    from sora.ports.model_profiles import controlled_call_disables_thinking

    monkeypatch.delenv(DISABLE_KEY, raising=False)
    monkeypatch.setenv("SORA_DATA_ROOT", str(tmp_path))
    config = tmp_path / "config"
    config.mkdir()
    (config / "provider-env.json").write_text(
        json.dumps({DISABLE_KEY: "1"}), encoding="utf-8"
    )
    assert controlled_call_disables_thinking() is True


@pytest.mark.asyncio
async def test_a_bill_above_the_ceiling_is_recorded_not_swallowed() -> None:
    """The measured thinking-gateway shape: asked for 32, billed 204 (202 reasoning).

    Nothing errors -- the answer arrives and stops at "stop" -- so silence here is
    how a bounded step quietly becomes an unbounded bill.
    """

    transport, _ = recorder(
        content("收到"),
        sse(
            {
                "choices": [],
                "usage": {
                    "prompt_tokens": 25,
                    "completion_tokens": 204,
                    "completion_tokens_details": {"reasoning_tokens": 202},
                },
            }
        ),
        done(),
    )
    model = OpenAICompatibleModel(SETTINGS, transport=transport)
    assert model.ceiling_breach is None
    _text, usage = await _collect(model, limits=ModelRequestLimits(max_output_tokens=32))
    assert usage is not None and usage.output_tokens == 204
    assert model.ceiling_breach is not None
    assert "204" in model.ceiling_breach and "32" in model.ceiling_breach
    # The refusal a caller will see must say what to do about it.
    assert "SORA_OPENAI_DISABLE_THINKING" in model.ceiling_breach


@pytest.mark.asyncio
async def test_a_ceiling_that_holds_clears_the_recorded_breach() -> None:
    """One bad bill cannot permanently poison a gateway that is fixed by config."""

    def billed(tokens: int) -> list[bytes]:
        return [
            content("收到"),
            sse({"choices": [], "usage": {"prompt_tokens": 15, "completion_tokens": tokens}}),
            done(),
        ]

    bodies = [billed(204), billed(12)]
    index = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        body = bodies[min(index["n"], len(bodies) - 1)]
        index["n"] += 1
        return httpx.Response(
            200, stream=Stream(list(body)), headers={"content-type": "text/event-stream"}
        )

    model = OpenAICompatibleModel(SETTINGS, transport=httpx.MockTransport(handler))
    await _collect(model, limits=ModelRequestLimits(max_output_tokens=32))
    assert model.ceiling_breach is not None
    await _collect(model, limits=ModelRequestLimits(max_output_tokens=32))
    assert model.ceiling_breach is None


@pytest.mark.asyncio
async def test_an_uncontrolled_call_records_no_breach() -> None:
    """A chat call promised no ceiling, so nothing can breach one."""

    transport, seen = recorder(
        content("你好"),
        sse({"choices": [], "usage": {"prompt_tokens": 9, "completion_tokens": 900}}),
        done(),
    )
    model = OpenAICompatibleModel(SETTINGS, transport=transport)
    await _collect(model)
    assert "max_tokens" not in seen[0]
    assert model.ceiling_breach is None


def test_reasoning_tokens_are_a_subset_of_output_not_an_extra_dimension() -> None:
    """The shape SiliconFlow returned: completion 235 of which reasoning 233."""

    from sora.ports.model import _usage_from_payload

    usage = _usage_from_payload(
        {
            "prompt_tokens": 15,
            "completion_tokens": 235,
            "completion_tokens_details": {"reasoning_tokens": 233},
        }
    )
    assert usage is not None
    assert usage.output_tokens == 235
    assert usage.reasoning_tokens == 233
    # Adding the subset would double-book the same tokens against the budget.
    assert usage.encumbers() == 250

    plain = _usage_from_payload({"prompt_tokens": 1, "completion_tokens": 2})
    assert plain is not None and plain.reasoning_tokens is None

    liar = _usage_from_payload(
        {
            "prompt_tokens": 1,
            "completion_tokens": 2,
            "completion_tokens_details": {"reasoning_tokens": True},
        }
    )
    assert liar is not None and liar.reasoning_tokens is None, "bool 不是计数"


def test_cached_input_tokens_are_a_subset_of_input_not_an_extra_dimension() -> None:
    """Prompt-cache hits are reported for observability, never for billing.

    Two provider shapes are in use and both mean "this many input tokens came
    from cache": OpenAI puts them under ``prompt_tokens_details.cached_tokens``,
    DeepSeek puts them at the top level as ``prompt_cache_hit_tokens``. Both are
    *subsets* of prompt_tokens, so reading one must not move ``encumbers()`` --
    the ledger already charged for those tokens once.
    """

    from sora.ports.model import _usage_from_payload

    openai_shaped = _usage_from_payload(
        {
            "prompt_tokens": 1000,
            "completion_tokens": 50,
            "prompt_tokens_details": {"cached_tokens": 900},
        }
    )
    assert openai_shaped is not None
    assert openai_shaped.input_tokens == 1000
    assert openai_shaped.cached_input_tokens == 900
    assert openai_shaped.encumbers() == 1050

    deepseek_shaped = _usage_from_payload(
        {
            "prompt_tokens": 1000,
            "completion_tokens": 50,
            "prompt_cache_hit_tokens": 900,
        }
    )
    assert deepseek_shaped is not None
    assert deepseek_shaped.cached_input_tokens == 900
    assert deepseek_shaped.encumbers() == 1050


def test_absent_cache_count_is_not_a_reported_miss() -> None:
    """None and 0 are different facts, and only 0 licenses a "miss" reading.

    A gateway with no prompt cache and a gateway that missed on every byte of
    this turn both bill the same, so nothing in the ledger separates them. If
    "absent" collapsed into 0, a hit-rate gate would report a total miss for
    every provider that simply does not do caching -- a measurement of nothing.
    """

    from sora.ports.model import _usage_from_payload

    absent = _usage_from_payload({"prompt_tokens": 1000, "completion_tokens": 50})
    assert absent is not None and absent.cached_input_tokens is None

    reported_miss = _usage_from_payload(
        {
            "prompt_tokens": 1000,
            "completion_tokens": 50,
            "prompt_tokens_details": {"cached_tokens": 0},
        }
    )
    assert reported_miss is not None
    assert reported_miss.cached_input_tokens == 0, "0 是「报了且没命中」，不是「没报」"

    for junk in (True, -1, "900", 1.5, None):
        for raw in (
            {"prompt_tokens": 1, "completion_tokens": 2,
             "prompt_tokens_details": {"cached_tokens": junk}},
            {"prompt_tokens": 1, "completion_tokens": 2, "prompt_cache_hit_tokens": junk},
        ):
            usage = _usage_from_payload(raw)
            assert usage is not None
            assert usage.cached_input_tokens is None, f"{junk!r} 不能被读成计数"


@pytest.mark.asyncio
async def test_a_cache_hit_survives_the_real_stream_path() -> None:
    """The parser being right is not the same as the number arriving.

    `test_cached_input_tokens_are_a_subset_of_input_not_an_extra_dimension`
    calls `_usage_from_payload` directly, so it proves the *parser*. The
    terminal chunk is built by the streaming loop, which has TWO places that
    read `usage` (a usage-only trailer, and Zhipu-style final-choice events).
    A field can parse perfectly and still be dropped by the loop -- that is the
    gap these tests close, and it is why they drive SSE bytes through
    `OpenAICompatibleModel.stream` rather than calling the parser.
    """

    transport, _seen = recorder(
        content("好的"),
        sse(
            {
                "choices": [],
                "usage": {
                    "prompt_tokens": 1200,
                    "completion_tokens": 30,
                    "prompt_tokens_details": {"cached_tokens": 1024},
                },
            }
        ),
        done(),
    )
    model = OpenAICompatibleModel(SETTINGS, transport=transport)
    _text, usage = await _collect(model, limits=ModelRequestLimits(max_output_tokens=100))
    assert isinstance(usage, ModelUsage)
    assert usage.cached_input_tokens == 1024, "trailer 里的缓存数在流式循环里被丢了"
    assert usage.input_tokens == 1200
    # The subset rule, end to end: the ledger is unchanged by a cache hit.
    assert usage.encumbers() == 1230


@pytest.mark.asyncio
async def test_a_cache_hit_on_the_final_choice_event_also_survives() -> None:
    """Zhipu (measured) attaches usage to the LAST choice event, not a trailer.

    That is the second read site in the loop. Testing only the trailer would
    leave the more common shape for this gateway family unverified.
    """

    transport, _seen = recorder(
        content("嗯"),
        sse(
            {
                "choices": [{"delta": {}, "finish_reason": "stop"}],
                "usage": {
                    "prompt_tokens": 800,
                    "completion_tokens": 12,
                    "prompt_cache_hit_tokens": 768,
                },
            }
        ),
    )
    model = OpenAICompatibleModel(SETTINGS, transport=transport)
    _text, usage = await _collect(model, limits=ModelRequestLimits(max_output_tokens=64))
    assert isinstance(usage, ModelUsage)
    assert usage.cached_input_tokens == 768, "挂在 final choice 上的缓存数被丢了"
    assert usage.encumbers() == 812


@pytest.mark.asyncio
async def test_a_stream_without_any_cache_field_reports_absent_not_zero() -> None:
    """The end-to-end half of "absent is not a miss".

    A provider with no prompt cache must leave the field None all the way
    through the loop, not be normalised to 0 by anything on the way.
    """

    transport, _seen = recorder(
        content("在"),
        sse({"choices": [], "usage": {"prompt_tokens": 640, "completion_tokens": 8}}),
        done(),
    )
    model = OpenAICompatibleModel(SETTINGS, transport=transport)
    _text, usage = await _collect(model, limits=ModelRequestLimits(max_output_tokens=32))
    assert isinstance(usage, ModelUsage)
    assert usage.cached_input_tokens is None, "没报缓存被读成了 0 次命中"
