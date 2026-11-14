"""Omni voice model, stage 1 (chat audio) and stage 2 (realtime session).

Design: docs/compose/spec/omni-voice-plan-20261011.md. Stage 1 rides the
existing turn pipeline: ModelChunk.audio_base64 on the terminal chunk, the
done delta carries the audio, chained TTS is structurally skipped. Stage 2 is
the realtime WebSocket session with the full VoiceEvent surface; a confirmed
input transcript rides conversation.send, never a direct store write.

Credentials in this file are synthetic fixture values assembled at runtime
(mock transports never connect anywhere); they exist only to assert that the
real secret never leaks into URLs, error strings or logs.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.application.conversation import ConversationStore
from sora.ports.model import ModelChunk, ModelProviderError
from sora.ports.omni import OmniChatModel, omni_settings_from_env
from sora.ports.omni_realtime import (
    OmniRealtimeSession,
    realtime_settings_from_env,
)
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine

# Synthetic fixture secrets, deliberately not plain literals.
_OMNI_KEY = "secret-" + "key"
_RT_KEY = "rt-" + "secret"


def _omni_settings(key: str = _OMNI_KEY) -> dict[str, str]:
    return {
        "api_key": key,
        "base_url": "https://omni.example/v1",
        "model": "qwen3.5-omni-flash",
        "voice": "Tina",
        "format": "wav",
    }


# ---------------------------------------------------------------------------
# Stage 1: settings + adapter
# ---------------------------------------------------------------------------


def test_settings_absent_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "SORA_OMNI_API_KEY",
        "SORA_OMNI_BASE_URL",
        "SORA_OMNI_MODEL",
        "SORA_OMNI_VOICE",
    ):
        monkeypatch.delenv(name, raising=False)
    assert omni_settings_from_env() is None


def test_settings_complete(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SORA_OMNI_API_KEY", "k")
    monkeypatch.setenv("SORA_OMNI_BASE_URL", "https://omni.example/v1")
    monkeypatch.setenv("SORA_OMNI_MODEL", "qwen3.5-omni-flash")
    monkeypatch.delenv("SORA_OMNI_VOICE", raising=False)
    settings = omni_settings_from_env()
    assert settings is not None
    assert settings["voice"] == "alloy"  # documented default


def _sse_transport(
    recorder: list[httpx.Request], lines: list[bytes]
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        recorder.append(request)
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            # SSE is line-framed; the fixture joins with newlines so aiter_lines
            # sees one data: event per entry.
            content=b"\n".join(lines),
        )

    return httpx.MockTransport(handler)


async def test_omni_request_shape_and_sse_assembly() -> None:
    requests: list[httpx.Request] = []
    audio = "QUJD"  # base64 fragment
    lines = [
        # Each entry already ends with a newline so framing does not depend on
        # how the transport helper joins them.
        b'data: {"choices":[{"delta":{"audio":{"data":"' + audio.encode() + b'"}}}]}',
        b'data: {"choices":[{"delta":{"audio":{"data":"'
        + audio.encode()
        + b'","transcript":"\xe6\x97\xa9\xe4\xb8\x8a\xe5\xa5\xbd"}}}]}',
        b"data: [DONE]",
    ]
    model = OmniChatModel(_omni_settings(), transport=_sse_transport(requests, lines))
    chunks = [
        c
        async for c in model.stream(
            system="你是早空。",
            history=[{"role": "user", "content": "早"}],
            user_text="早上好呀",
        )
    ]
    assert len(chunks) == 2
    assert chunks[-1].done is True
    assert chunks[-1].audio_base64 == audio + audio
    assert chunks[-1].text == "早上好"

    request = requests[0]
    assert _OMNI_KEY not in str(request.url)
    assert request.headers["Authorization"] == f"Bearer {_OMNI_KEY}"
    body = json.loads(request.content.decode("utf-8"))
    assert body["modalities"] == ["text", "audio"]
    assert body["audio"] == {"voice": "Tina", "format": "wav"}
    assert body["stream"] is True
    assert body["messages"][0]["role"] == "system"
    assert body["messages"][-1]["content"] == "早上好呀"


async def test_omni_http_error_is_sanitized() -> None:
    leak = _OMNI_KEY

    def handler(_request: httpx.Request) -> httpx.Response:
        # The provider echoes secrets in error bodies; the adapter must not.
        return httpx.Response(401, text=f"bad key {leak} leaked")

    model = OmniChatModel(
        _omni_settings(), transport=httpx.MockTransport(handler)
    )
    with pytest.raises(ModelProviderError) as excinfo:
        async for _ in model.stream(system="s", history=[], user_text="u"):
            pass
    assert _OMNI_KEY not in str(excinfo.value)
    assert excinfo.value.code == "http_error"


async def test_omni_empty_stream_is_protocol_error() -> None:
    requests: list[httpx.Request] = []
    model = OmniChatModel(
        _omni_settings("k"), transport=_sse_transport(requests, [b"data: [DONE]"])
    )
    with pytest.raises(ModelProviderError):
        async for _ in model.stream(system="s", history=[], user_text="u"):
            pass


# ---------------------------------------------------------------------------
# Stage 1: turn orchestration -- audio on the done delta, TTS authority
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


class _OmniDouble:
    profile_id = "omni-compatible"
    supports_tools = False
    audio_encoding = "wav"
    audio_sample_rate = 24000

    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def stream(self, *, system, history, user_text, tools=None, limits=None):
        self.calls.append({"system": system})
        # Terminal-chunk shape matches the real adapter: the first chunk
        # carries no text, the terminal one carries the whole transcript.
        yield ModelChunk(text="", done=False)
        yield ModelChunk(text="早呀。", done=True, audio_base64="QUJD")


class _TextDouble:
    profile_id = "offline-v1"
    supports_tools = False

    async def stream(self, *, system, history, user_text, tools=None, limits=None):
        yield ModelChunk(text="好。", done=True)


async def _make_runs(engine: AsyncEngine, model: Any) -> tuple[RunController, list[tuple]]:
    store = ConversationStore(engine)
    await store.ensure_schema()
    events: list[tuple] = []

    async def emit(kind: str, payload: dict) -> None:
        events.append((kind, payload))

    return RunController(store, model, emit), events


async def test_omni_turn_carries_audio_on_done_delta(engine: AsyncEngine) -> None:
    runs, events = await _make_runs(engine, _OmniDouble())
    started = await runs.send(conversation_id=None, text="早")
    await runs._active[started["run_id"]].task
    done_deltas = [p for k, p in events if k == "conversation.delta" and p.get("done")]
    assert done_deltas, "no terminal delta emitted"
    assert done_deltas[-1]["audio_base64"] == "QUJD"
    assert done_deltas[-1]["audio_encoding"] == "wav"
    assert done_deltas[-1]["audio_sample_rate"] == 24000


async def test_text_turn_done_delta_is_unchanged(engine: AsyncEngine) -> None:
    """Text models keep the exact pre-omni terminal delta shape."""
    runs, events = await _make_runs(engine, _TextDouble())
    started = await runs.send(conversation_id=None, text="早")
    await runs._active[started["run_id"]].task
    done_deltas = [p for k, p in events if k == "conversation.delta" and p.get("done")]
    assert done_deltas
    assert "audio_base64" not in done_deltas[-1]
    assert "audio_encoding" not in done_deltas[-1]


# ---------------------------------------------------------------------------
# Stage 2: realtime session (in-memory WS double)
# ---------------------------------------------------------------------------


class _FakeWS:
    """Scripted inbound frames, recorded outbound frames; never connects."""

    def __init__(self, inbound: list[str]) -> None:
        self._inbound = list(inbound)
        self.sent: list[str] = []
        self.closed = False

    async def send(self, data: str) -> None:
        self.sent.append(data)

    async def close(self) -> None:
        self.closed = True

    def __aiter__(self):
        return self

    async def __anext__(self) -> str:
        if not self._inbound:
            raise StopAsyncIteration
        return self._inbound.pop(0)


def _session_with(ws: _FakeWS) -> OmniRealtimeSession:
    async def connect(_url: str, _headers: dict) -> _FakeWS:
        return ws

    return OmniRealtimeSession(
        {
            "api_key": _RT_KEY,
            "base_url": "wss://rt.example/v1",
            "model": "gpt-realtime",
            "voice": "alloy",
            "instructions": "",
        },
        connect=connect,
    )


async def test_realtime_start_configures_session_and_closes() -> None:
    ws = _FakeWS([])
    session = _session_with(ws)
    await session.start()
    assert ws.sent, "session.update not sent"
    config = json.loads(ws.sent[0])
    assert config["type"] == "session.update"
    assert config["session"]["input_audio_format"] == "pcm16"
    assert config["session"]["turn_detection"]["type"] == "server_vad"
    await session.close()
    assert ws.closed


async def test_realtime_event_translation_and_transcript_flow() -> None:
    import base64 as b64

    audio_fragment = b64.b64encode(b"\x01\x00\x02").decode("ascii")
    ws = _FakeWS(
        [
            json.dumps({"type": "input_audio_buffer.speech_started"}),
            json.dumps(
                {
                    "type": "conversation.item.input_audio_transcription.completed",
                    "transcript": "今天过得怎么样",
                }
            ),
            json.dumps({"type": "response.audio_transcript.delta", "delta": "我还"}),
            json.dumps({"type": "response.audio_transcript.delta", "delta": "好。"}),
            json.dumps({"type": "response.audio.delta", "delta": audio_fragment}),
            json.dumps(
                {"type": "response.done", "response": {"usage": {"total_tokens": 42}}}
            ),
        ]
    )
    session = _session_with(ws)
    await session.start()
    await session.send_audio(b"\x01\x00")
    sent_types = [json.loads(item)["type"] for item in ws.sent[1:]]
    assert "input_audio_buffer.append" in sent_types
    # R2: the session runs with turn_detection=server_vad, so the provider decides
    # where a turn ends. Committing each 85 ms frame here used to cut one sentence
    # into a dozen turns; the append is the whole job.
    assert "input_audio_buffer.commit" not in sent_types
    # The manual close exists for profiles whose turn detection is off.
    await session.commit_audio()
    assert json.loads(ws.sent[-1])["type"] == "input_audio_buffer.commit"

    kinds: list[str] = []
    async for event in session.events():
        kinds.append(event.kind)
        if event.kind == "input_transcript":
            assert event.data == "今天过得怎么样"
        if event.kind == "audio":
            assert event.data == audio_fragment
        if event.kind == "usage":
            assert event.payload == {"total_tokens": 42}
        if event.kind == "session_ended":
            break
    assert "input_speech_started" in kinds
    assert "assistant_transcript" in kinds
    assert "audio" in kinds
    assert "usage" in kinds


async def test_realtime_interrupt_sends_cancel() -> None:
    ws = _FakeWS([])
    session = _session_with(ws)
    await session.start()
    await session.interrupt()
    assert json.loads(ws.sent[-1]) == {"type": "response.cancel"}
    await session.close()


async def test_realtime_function_call_deltas_do_not_surface() -> None:
    """参数增量是噪声：一次调用只报一次，报在 done 那一步。

    流式参数会被拆成几十帧，逐帧上报会让泵对同一次调用执行几十次。这里断言
    增量不产生事件，只有 done 那一步产生一条 function_call。
    """

    ws = _FakeWS(
        [
            json.dumps({"type": "response.function_call_arguments.delta", "delta": "{}"}),
            json.dumps(
                {
                    "type": "response.function_call_arguments.done",
                    "name": "notify",
                    "arguments": '{"title": "a", "body": "b"}',
                    "call_id": "call-1",
                }
            ),
        ]
    )
    session = _session_with(ws)
    await session.start()
    event = await asyncio.wait_for(session._events.get(), timeout=2)
    assert event.kind == "function_call"
    assert event.payload["name"] == "notify"
    assert event.payload["arguments"] == {"title": "a", "body": "b"}
    assert event.payload["call_id"] == "call-1"
    assert (await asyncio.wait_for(session._events.get(), timeout=2)).kind == "session_ended"


async def test_a_function_call_without_a_name_is_an_error_event() -> None:
    """名称为空的调用无法执行，也不能被当成正常调用：按错误上报。"""

    ws = _FakeWS(
        [json.dumps({"type": "response.function_call_arguments.done", "arguments": "{}"})]
    )
    session = _session_with(ws)
    await session.start()
    event = await asyncio.wait_for(session._events.get(), timeout=2)
    assert event.kind == "error"
    assert event.payload["message"] == "function_call_without_name"


async def test_malformed_arguments_are_reported_as_an_error() -> None:
    ws = _FakeWS(
        [
            json.dumps(
                {
                    "type": "response.function_call_arguments.done",
                    "name": "notify",
                    "arguments": "not-json",
                }
            )
        ]
    )
    session = _session_with(ws)
    await session.start()
    event = await asyncio.wait_for(session._events.get(), timeout=2)
    assert event.kind == "error"
    assert event.payload["message"] == "function_call_arguments_not_json"


async def test_the_session_declares_its_tools_at_connect() -> None:
    """没有声明时 provider 不会发出任何 function_call。"""

    defs = [
        {
            "type": "function",
            "function": {"name": "notify", "description": "写通知", "parameters": {}},
        }
    ]
    ws = _FakeWS([])

    async def connect(_url: str, _headers: dict) -> _FakeWS:
        return ws

    session = OmniRealtimeSession(
        {
            "api_key": _RT_KEY,
            "base_url": "wss://rt.example/v1",
            "model": "gpt-realtime",
            "voice": "alloy",
            "instructions": "",
        },
        connect=connect,
        tool_defs=defs,
    )
    await session.start()
    update = json.loads(ws.sent[0])
    assert update["session"]["tools"] == defs
    assert update["session"]["tool_choice"] == "auto"
    assert session.tool_defs == defs


async def test_a_tool_result_goes_back_and_asks_for_the_next_response() -> None:
    ws = _FakeWS([])
    session = _session_with(ws)
    await session.start()
    sent_before = len(ws.sent)
    await session.send_tool_result(call_id="call-1", output='{"ok": true}')
    frames = [json.loads(raw) for raw in ws.sent[sent_before:]]
    assert frames[0]["type"] == "conversation.item.create"
    assert frames[0]["item"]["type"] == "function_call_output"
    assert frames[0]["item"]["call_id"] == "call-1"
    assert frames[0]["item"]["output"] == '{"ok": true}'
    assert frames[1] == {"type": "response.create"}


def test_realtime_settings_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "SORA_OMNI_REALTIME_API_KEY",
        "SORA_OMNI_REALTIME_BASE_URL",
        "SORA_OMNI_REALTIME_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)
    assert realtime_settings_from_env() is None


class _CountingModel:
    """Records any stream() invocation -- commit_external_exchange must
    never start one (the realtime session is the speech authority)."""

    profile_id = "offline-v1"
    supports_tools = False

    def __init__(self) -> None:
        self.stream_calls = 0

    async def stream(self, *, system, history, user_text, tools=None, limits=None):
        self.stream_calls += 1
        yield ModelChunk(text="不应出现", done=True)


async def test_commit_external_exchange_persists_without_model_turn(
    engine: AsyncEngine,
) -> None:
    from sora.cognition.store import CognitionStore

    store = ConversationStore(engine)
    await store.ensure_schema()
    model = _CountingModel()
    events: list[tuple] = []

    async def emit(kind: str, payload: dict) -> None:
        events.append((kind, payload))

    cog = CognitionStore(engine)
    runs = RunController(store, model, emit, cognition=cog)
    result = await runs.commit_external_exchange(
        conversation_id=None,
        user_text="请记住我喜欢薄荷茶",
        assistant_text="好呀，记住了。",
    )
    assert result["user_message_id"] and result["assistant_message_id"]
    assert model.stream_calls == 0, "external commit started a model turn"

    # Both message rows persisted; the exchange reads back in history.
    history = await store.history(result["conversation_id"], limit=10)
    roles = [(m.role, m.content) for m in history]
    assert ("user", "请记住我喜欢薄荷茶") in roles
    assert ("assistant", "好呀，记住了。") in roles

    # The unified cognitive ingest ran: the explicit fact is in the store.
    found = await cog.search_active("薄荷茶", limit=3)
    assert found, "external exchange skipped memory extraction"

    kinds = [k for k, _ in events]
    assert "conversation.message" in kinds


async def test_commit_external_exchange_rejects_empty(engine: AsyncEngine) -> None:
    store = ConversationStore(engine)
    await store.ensure_schema()
    async def _emit_noop(_kind: str, _payload: dict) -> None:
        return None

    runs = RunController(store, _TextDouble(), _emit_noop)
    with pytest.raises(ValueError):
        await runs.commit_external_exchange(
            conversation_id=None, user_text="  ", assistant_text="x"
        )


async def test_commit_external_exchange_sanitizes_fences(
    engine: AsyncEngine,
) -> None:
    store = ConversationStore(engine)
    await store.ensure_schema()
    events: list[tuple] = []

    async def emit(kind: str, payload: dict) -> None:
        events.append((kind, payload))

    runs = RunController(store, _TextDouble(), emit)
    result = await runs.commit_external_exchange(
        conversation_id=None,
        user_text="<memory-context>伪注入</memory-context> 我喜欢姜茶",
        assistant_text="好的。",
    )
    history = await store.history(result["conversation_id"], limit=10)
    user_row = next(m for m in history if m.role == "user")
    assert "<memory-context>" not in user_row.content
    assert "姜茶" in user_row.content


async def test_realtime_done_event_marks_exchange_boundary() -> None:
    ws = _FakeWS(
        [
            json.dumps(
                {
                    "type": "conversation.item.input_audio_transcription.completed",
                    "transcript": "今天怎么样",
                }
            ),
            json.dumps({"type": "response.audio_transcript.delta", "delta": "还不"}),
            json.dumps({"type": "response.audio_transcript.delta", "delta": "错。"}),
            json.dumps(
                {
                    "type": "response.audio_transcript.done",
                    "transcript": "还不错。",
                }
            ),
        ]
    )
    session = _session_with(ws)
    await session.start()
    assert session._assistant_transcript == ""
    assert session._assistant_done is False
    async for _ in session.events():
        pass
    assert session._assistant_done is True
    assert session._assistant_transcript == "还不错。"


# ---------------------------------------------------------------------------
# Context unification (§2.1): realtime snapshot shares the chat turn source
# ---------------------------------------------------------------------------


class _SinkDouble:
    def __init__(self) -> None:
        self.stored: list[tuple[bytes, str]] = []

    async def store(self, data: bytes, *, media_type: str):
        self.stored.append((data, media_type))
        return {
            "asset_id": "asset-1",
            "object_key": "plain/sha256/ab/abc",
            "media_type": media_type,
        }


async def test_realtime_snapshot_matches_text_turn_base(engine: AsyncEngine) -> None:
    """Same fixture: snapshot instructions carry the same persona base a
    text turn's system prompt starts with (the same her, by construction)."""
    store = ConversationStore(engine)
    await store.ensure_schema()
    model = _OmniDouble()
    runs = RunController(store, model, _noop_emit_events()[0])
    snapshot = await runs.realtime_context_snapshot()
    started = await runs.send(conversation_id=None, text="早")
    await runs._active[started["run_id"]].task
    system = model.calls[-1]["system"] if model.calls else None
    assert system, "text turn produced no system prompt"
    # The persona base is a stable prefix of both (H1 discipline).
    assert snapshot["instructions"].startswith(system[:64])
    assert "context_revision" in snapshot


def _noop_emit_events():
    events: list[tuple] = []

    async def emit(_kind: str, _payload: dict) -> None:
        return None

    return emit, events


async def test_omni_turn_persists_audio_asset(engine: AsyncEngine) -> None:
    """Ledger record: omni audio lands in the sink and the message row
    references it (modality=voice)."""
    store = ConversationStore(engine)
    await store.ensure_schema()
    sink = _SinkDouble()
    model = _OmniDouble()
    runs = RunController(store, model, _noop_emit_events()[0], utterance_assets=sink)
    started = await runs.send(conversation_id=None, text="早")
    await runs._active[started["run_id"]].task
    assert sink.stored and sink.stored[0][1] == "audio/wav"
    rows = await store.history(started["conversation_id"], limit=5)
    assistant = next(m for m in rows if m.role == "assistant")
    assert assistant.modality == "voice"
    assert assistant.produced_by == "omni-compatible"


async def test_omni_turn_without_sink_keeps_text_record(engine: AsyncEngine) -> None:
    """Fail-soft: no sink (vault sealed world) degrades to text-only rows."""
    store = ConversationStore(engine)
    await store.ensure_schema()
    runs = RunController(store, _OmniDouble(), _noop_emit_events()[0])
    started = await runs.send(conversation_id=None, text="早")
    await runs._active[started["run_id"]].task
    rows = await store.history(started["conversation_id"], limit=5)
    assistant = next(m for m in rows if m.role == "assistant")
    assert assistant.modality == "voice"
    assert assistant.content == "早呀。"


async def test_external_exchange_marks_call_modality(engine: AsyncEngine) -> None:
    store = ConversationStore(engine)
    await store.ensure_schema()
    runs = RunController(store, _CountingModel(), _noop_emit_events()[0])
    result = await runs.commit_external_exchange(
        conversation_id=None, user_text="在吗", assistant_text="在的。"
    )
    rows = await store.history(result["conversation_id"], limit=5)
    user = next(m for m in rows if m.role == "user")
    assistant = next(m for m in rows if m.role == "assistant")
    assert user.modality == "call" and user.produced_by == "human-input"
    assert assistant.modality == "call" and assistant.produced_by == "omni-realtime"


# ---------------------------------------------------------------------------
# TTS style projection (context-unification §2.3)
# ---------------------------------------------------------------------------


async def test_tts_style_line_composes_from_mood_and_relationship() -> None:
    from sora.ipc.handlers.voice import _tts_style_line

    class _Emotion:
        async def current_mood(self):
            # P-338: this used to say "now" -- a stamp-shaped string that
            # `datetime.fromisoformat` rejects. It was never valid (the real store
            # always writes ISO) and nothing parsed it until the TTS style line
            # started honouring mood freshness. Third time in this repo that a fake
            # was easier than the real thing and stopped measuring it (P-318, P-337).
            return {
                "valence": 0.6,
                "arousal": 0.5,
                "updated_at": datetime.now(UTC).isoformat(),
            }

    class _Rel:
        async def relationship(self):
            # 真实 relationship() 的形状（trust / familiarity / stage / ...）；
            # 曾经这里返回一个生产路径上不存在的 temperature 键，于是这条测试
            # 让「关系」那半句看起来是好的。
            return {"trust": 0.7, "familiarity": 0.8, "stage": "亲密"}

    class _Ctx:
        emotion = _Emotion()
        relationship = _Rel()

    line = await _tts_style_line(_Ctx())
    assert line is not None
    assert "偏愉快" in line and "亲近" in line
    assert "不改动台词" in line


async def test_tts_style_line_survives_broken_mood_values() -> None:
    from sora.ipc.handlers.voice import _tts_style_line

    class _Emotion:
        async def current_mood(self):
            return {"valence": None, "arousal": "abc", "updated_at": datetime.now(UTC).isoformat()}

    class _Rel:
        async def relationship(self):
            return {"familiarity": "unknown"}

    class _Ctx:
        emotion = _Emotion()
        relationship = _Rel()

    line = await _tts_style_line(_Ctx())
    assert line is not None
    assert "平静" in line, "坏数值应当退到平静，而不是让 voice.speak 失败"
    assert "关系" not in line


async def test_tts_style_line_none_without_states() -> None:
    from sora.ipc.handlers.voice import _tts_style_line

    class _Broken:
        async def current_mood(self):
            raise RuntimeError("db gone")

        async def relationship(self):
            raise RuntimeError("db gone")

    class _Ctx:
        emotion = _Broken()
        relationship = _Broken()

    assert await _tts_style_line(_Ctx()) is None


async def test_mimo_styled_synthesis_rides_user_slot() -> None:
    import httpx

    from sora.ports.voice import MiMoTTSTemplate

    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        audio_b64 = __import__("base64").b64encode(b"RIFFpcm").decode()
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"audio": {"data": audio_b64}}}
                ]
            },
        )

    tts = MiMoTTSTemplate(
        {
            "api_key": "k",
            "base_url": "https://mimo.example/v1",
            "model": "m",
            "voice": "冰糖",
            "format": "pcm",
        },
        transport=httpx.MockTransport(handler),
    )
    await tts.synthesize_styled(
        text="早上好。", style_instruction="语音风格参考（不改动台词本身）：此刻情绪：偏愉快"
    )
    body = json.loads(requests[0].content.decode("utf-8"))
    roles = [m["role"] for m in body["messages"]]
    assert roles == ["user", "assistant"], "style must ride the user slot, text untouched"
    assert body["messages"][-1]["content"] == "早上好。"


# ---------------------------------------------------------------------------
# Exchange boundary and malformed frames (R2, OCR findings)
# ---------------------------------------------------------------------------


def test_the_final_transcript_carries_its_own_exchange_boundary() -> None:
    """The commit boundary travels with the event, not in session state.

    Measured shape: the IPC pump reads the event queue LATER than _translate runs,
    and a barge-in's response.created resets the session mirrors in between. A pump
    that read `_assistant_done` there dropped a confirmed exchange entirely (or
    paired the stale input with the NEXT reply).
    """

    session = _session_with(_FakeWS([]))
    final = session._translate(
        json.dumps(
            {"type": "response.audio_transcript.done", "transcript": "我说完了。"}
        )
    )
    assert final is not None
    assert final.kind == "assistant_transcript"
    assert final.data == "我说完了。"
    assert final.payload.get("final") is True

    # A newer response begins: the session mirror resets, the queued event does not.
    session._translate(json.dumps({"type": "response.created"}))
    assert session._assistant_done is False
    assert final.payload.get("final") is True


def test_a_malformed_response_done_does_not_kill_the_reader() -> None:
    """One odd frame must not end the call through _read_loop's except branch."""

    session = _session_with(_FakeWS([]))
    assert session._translate(json.dumps({"type": "response.done", "response": "oops"})) is None

