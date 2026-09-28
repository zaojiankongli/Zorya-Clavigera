"""Offline provider failures must not become completed assistant evidence."""

from __future__ import annotations

import asyncio
import json
import traceback
from collections.abc import AsyncIterator
from dataclasses import asdict, replace
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore
from sora.cognition.commit import CognitiveCommitter
from sora.cognition.relationship import SelfRelationshipStore
from sora.cognition.store import CognitionStore
from sora.ports.model import ModelChunk, OpenAICompatibleModel
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine

SECRET = "synthetic-test-key-never-a-real-credential"
PRIVATE_URL = "https://provider.invalid/internal?token=synthetic-query-secret"
LEAK = f"Authorization: Bearer {SECRET}; request={PRIVATE_URL}"
SETTINGS = {
    "api_key": SECRET,
    "base_url": "https://provider.invalid/v1",
    "model": "test-model",
}
PARTIAL = "只保留已经收到的合成片段。"
RECOVERY = "合成恢复成功。"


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


class Stream(httpx.AsyncByteStream):
    def __init__(self, items):
        self.items = items
        self.closed = False

    async def __aiter__(self):
        for item in self.items:
            if isinstance(item, BaseException):
                raise item
            yield item

    async def aclose(self):
        self.closed = True


def response(*items) -> httpx.Response:
    return httpx.Response(200, stream=Stream(items), headers={"content-type": "text/event-stream"})


def failure(kind: str, request: httpx.Request) -> httpx.Response:
    if kind in {"401", "429"}:
        return httpx.Response(int(kind), json={"error": {"message": LEAK}})
    if kind == "timeout":
        raise httpx.ReadTimeout(LEAK, request=request)
    if kind == "transport":
        raise httpx.ConnectError(LEAK, request=request)
    if kind == "unexpected":
        raise RuntimeError(LEAK)
    if kind == "partial_timeout":
        return response(content(PARTIAL), httpx.ReadTimeout(LEAK, request=request))
    if kind == "partial_transport":
        return response(content(PARTIAL), httpx.ReadError(LEAK, request=request))
    if kind == "partial_eof":
        return response(content(PARTIAL))
    if kind == "partial_error_event":
        return response(content(PARTIAL), sse({"error": {"message": LEAK}}), b"data: [DONE]\n\n")
    if kind == "invalid_json":
        return response(b"data: not-json\n\n", b"data: [DONE]\n\n")
    raise AssertionError("unknown test case")


FAILURES = [
    ("401", "http_error", 401),
    ("429", "http_error", 429),
    ("timeout", "timeout", None),
    ("transport", "transport_error", None),
    ("unexpected", "provider_error", None),
    ("partial_timeout", "timeout", None),
    ("partial_transport", "transport_error", None),
    ("partial_eof", "protocol_error", None),
    ("partial_error_event", "protocol_error", None),
    ("invalid_json", "protocol_error", None),
]


@pytest.mark.parametrize(("kind", "code", "status"), FAILURES)
async def test_provider_raises_safe_typed_error_without_success_chunk(kind, code, status, caplog):
    requests = []

    def handler(request):
        requests.append(request)
        return failure(kind, request)

    model = OpenAICompatibleModel(SETTINGS, transport=httpx.MockTransport(handler))
    chunks = []
    with pytest.raises(RuntimeError) as caught:
        async for chunk in model.stream(system="synthetic", history=[], user_text="synthetic"):
            chunks.append(chunk)
    error = caught.value
    assert type(error).__name__ == "ModelProviderError"
    assert error.code == code
    assert error.status_code == status
    assert str(error).startswith("model_provider_")
    assert len(requests) == 1, "No automatic retries"
    assert not any(chunk.done for chunk in chunks)
    assert "".join(c.text for c in chunks) == (PARTIAL if kind.startswith("partial_") else "")
    rendered = "".join(traceback.format_exception(error)) + caplog.text + repr(error)
    for forbidden in (SECRET, PRIVATE_URL, "synthetic-query-secret", "Authorization:"):
        assert forbidden not in rendered
    assert error.__suppress_context__ or error.__context__ is None


@pytest_asyncio.fixture
async def runtime_store(tmp_path: Path) -> AsyncIterator[ConversationStore]:
    engine = await create_engine(tmp_path / "model-failures.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    await store.ensure_schema()
    try:
        yield store
    finally:
        await dispose_engine(engine)


async def finish_run(controller, store, cid, prompt):
    started = await controller.send(conversation_id=cid, text=prompt)
    task = controller._active[started["run_id"]].task
    try:
        await asyncio.wait_for(asyncio.shield(task), timeout=10)
    finally:
        if not task.done():
            await controller.cancel(started["run_id"])
    run = await store.get_run(started["run_id"])
    rows = await store.history(started["conversation_id"])
    assistant = next(m for m in rows if m.id == started["assistant_message_id"])
    return started, run, assistant


@pytest.mark.parametrize(("kind", "code", "status"), FAILURES)
async def test_run_error_has_message_id_no_success_evidence_and_next_turn_recovers(
    runtime_store,
    kind,
    code,
    status,
    caplog,
):
    store = runtime_store
    events, requests = [], []

    async def emit(kind, payload):
        events.append((kind, payload))

    def handler(request):
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            return failure(kind, request)
        return response(content(RECOVERY), b"data: [DONE]\n\n")

    model = OpenAICompatibleModel(SETTINGS, transport=httpx.MockTransport(handler))
    controller = RunController(store, model, emit=emit)
    started, run, message = await finish_run(controller, store, None, "合成测试输入")
    assert run.status == "error"
    assert message.status == "error"
    assert message.content == (PARTIAL if kind.startswith("partial_") else "")
    assert run.ended_at
    assert run.error.startswith("model_provider_")
    terminal = [
        p for t, p in events if t == "conversation.run_state" and p.get("status") == "error"
    ]
    assert len(terminal) == 1
    assert terminal[0]["run_id"] == started["run_id"]
    assert terminal[0]["message_id"] == message.id
    assert terminal[0]["error"] == run.error
    assert not any(p.get("done") for t, p in events if t == "conversation.delta")
    assert not any(
        p.get("status") == "complete" and p.get("role") == "assistant" for _, p in events
    )
    assert controller.active_run_for(started["conversation_id"]) is None
    async with store._engine.connect() as conn:
        rows = (
            await conn.execute(
                text("SELECT kind, content FROM interaction_evidence WHERE run_id=:rid"),
                {"rid": started["run_id"]},
            )
        ).all()
    assert [row[0] for row in rows] == ["user_turn"]
    assert message.id not in {
        m.id for m in await store.history(started["conversation_id"], for_model=True)
    }
    await store.recover_incomplete_after_restart()
    assert (await store.get_run(started["run_id"])).status == "error"
    assert (await store.snapshot(started["conversation_id"]))["messages"][-1]["status"] == "error"

    recovered, run2, message2 = await finish_run(
        controller, store, started["conversation_id"], "合成恢复输入"
    )
    assert run2.status == message2.status == "complete"
    assert message2.content == RECOVERY
    assert len(requests) == 2
    assert not any(m["role"] == "assistant" for m in requests[1]["messages"])
    assert controller.active_run_for(started["conversation_id"]) is None
    async with store._engine.connect() as conn:
        evidence = (
            (
                await conn.execute(
                    text(
                        "SELECT content FROM interaction_evidence "
                        "WHERE kind='assistant_turn' AND run_id=:rid"
                    ),
                    {"rid": recovered["run_id"]},
                )
            )
            .scalars()
            .all()
        )
    assert evidence == [RECOVERY]
    rendered = (
        json.dumps(events, ensure_ascii=False)
        + repr(asdict(run))
        + repr(asdict(message))
        + caplog.text
    )
    for forbidden in (SECRET, PRIVATE_URL, "synthetic-query-secret", "Authorization:"):
        assert forbidden not in rendered


async def test_failure_body_is_not_learned_as_user_fact_or_relationship(runtime_store):
    store = runtime_store
    engine = store._engine
    cognition = CognitionStore(engine)
    relationship = SelfRelationshipStore(engine)
    before = await relationship.relationship()
    payload = "我叫泄漏名字。我喜欢泄漏食物。谢谢你。" + LEAK
    model = OpenAICompatibleModel(
        SETTINGS,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(429, json={"error": {"message": payload}})
        ),
    )

    async def emit(*args):
        pass

    controller = RunController(
        store,
        model,
        emit,
        cognition=cognition,
        committer=CognitiveCommitter(engine),
        relationship=relationship,
    )
    started, run, message = await finish_run(controller, store, None, "我叫合成星舟。")
    assert run.status == message.status == "error"
    assert message.content == ""
    assert await cognition.search_active("合成星舟"), "Real user input remains legitimate evidence"
    assert not await cognition.search_active("泄漏名字")
    assert not await cognition.search_active("泄漏食物")
    after = await relationship.relationship()
    assert before["trust"] == after["trust"]
    async with engine.connect() as conn:
        count = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM interaction_evidence "
                    "WHERE kind='assistant_turn' AND run_id=:rid"
                ),
                {"rid": started["run_id"]},
            )
        ).scalar_one()
    assert count == 0


async def test_run_deadline_error_includes_assistant_message_id(runtime_store):
    class WaitingModel:
        profile_id = "test-deadline"
        supports_tools = False

        async def stream(self, **kwargs):
            await asyncio.Event().wait()
            yield ModelChunk(text="unreachable")

    events = []

    async def emit(kind, payload):
        events.append((kind, payload))

    controller = RunController(runtime_store, WaitingModel(), emit=emit, stream_timeout_s=0)
    started, run, message = await finish_run(controller, runtime_store, None, "合成超时输入")
    assert run.status == message.status == "error"
    error = next(
        p for t, p in events if t == "conversation.run_state" and p.get("status") == "error"
    )
    assert error["message_id"] == started["assistant_message_id"]
    assert error["error"] == "stream timeout"


async def test_cancellation_remains_cancelled_not_provider_error():
    async def handler(request):
        raise asyncio.CancelledError()

    model = OpenAICompatibleModel(SETTINGS, transport=httpx.MockTransport(handler))
    with pytest.raises(asyncio.CancelledError):
        async for _ in model.stream(system="synthetic", history=[], user_text="synthetic"):
            pass


async def test_finish_reason_then_usage_without_done_is_valid():
    model = OpenAICompatibleModel(
        SETTINGS,
        transport=httpx.MockTransport(
            lambda request: response(
                content(RECOVERY),
                sse({"choices": [{"delta": {}, "finish_reason": "stop"}]}),
                sse({"choices": [], "usage": {"total_tokens": 1}}),
            )
        ),
    )
    chunks = [c async for c in model.stream(system="synthetic", history=[], user_text="synthetic")]
    assert "".join(c.text for c in chunks) == RECOVERY
    assert chunks[-1].done


def test_frozen_chunk_sanitizer_uses_replace():
    original = ModelChunk(text=SECRET)
    sanitized = replace(original, text="[REDACTED]")
    assert original.text == SECRET
    assert sanitized.text == "[REDACTED]"
