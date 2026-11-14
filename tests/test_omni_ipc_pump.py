"""Realtime IPC pump: snapshot start, exchange-pair commit, invalidation.

Design: docs/compose/spec/utterance-ledger-plan-20261011.md §8 + omni-voice
§7-P2 + context-unification §2.1/§2.2. These tests drive the REAL handle_command
path with a scripted fake session, so the pump closure (snapshot wiring,
pair commit, revision invalidation) is covered end-to-end -- the pump logic
lives inline in the IPC handler and has no other test entry point.
"""

from __future__ import annotations

import asyncio
from typing import Any

from sora.ipc.server import CoreContext, handle_command
from sora.protocol.messages import CommandType, Envelope


class _ScriptedSession:
    """Fake realtime session driving the pump with a scripted event stream."""

    profile_id = "omni-realtime"
    _assistant_transcript = ""
    _assistant_done = False
    _snapshot_revision = 7

    def __init__(self, events: list[Any]) -> None:
        self._events = list(events)
        self.started_with: dict[str, Any] | None = None
        self.context_updates: list[str] = []
        self.audio_frames: list[bytes] = []
        self.interrupt_calls = 0
        self.close_calls = 0

    async def start(self, instructions: str | None = None, *, context_revision: int = 0):
        self.started_with = {
            "instructions": instructions,
            "context_revision": context_revision,
        }

    async def send_audio(self, audio: bytes) -> None:
        self.audio_frames.append(audio)

    async def interrupt(self) -> None:
        self.interrupt_calls += 1

    async def update_context(self, delta_text: str) -> None:
        self.context_updates.append(delta_text)

    async def close(self) -> None:
        self.close_calls += 1

    async def events(self):
        for event in self._events:
            yield event
        # Pump exits on session_ended; emulate reader-loop termination.
        from sora.ports.omni_realtime import VoiceEvent

        yield VoiceEvent(kind="session_ended")


class _RecordingRuns:
    def __init__(self) -> None:
        self.exchanges: list[dict] = []

    async def realtime_context_snapshot(self) -> dict:
        return {"instructions": "persona+memory snapshot", "context_revision": 7}

    async def commit_external_exchange(
        self, *, conversation_id, user_text, assistant_text
    ):
        self.exchanges.append(
            {"user": user_text, "assistant": assistant_text}
        )
        # Revision bumps past the session snapshot: invalidation must fire.
        return {"committed": {"revision": 9}}


def _envelope(cmd: CommandType, payload: dict) -> Envelope:
    return Envelope(type=cmd.value, payload=payload)


async def test_pump_starts_with_snapshot_and_commits_pair() -> None:
    from sora.ports.omni_realtime import VoiceEvent

    session = _ScriptedSession(
        [
            VoiceEvent(kind="input_transcript", data="今天怎么样"),
            # 交换边界随事件走（R2）：终态事件自己带 final 标记。
            VoiceEvent(
                kind="assistant_transcript", data="还不错。", payload={"final": True}
            ),
        ]
    )
    session._assistant_transcript = "还不错。"
    runs = _RecordingRuns()
    ctx = make_ctx_for_test(session, runs)

    reply = await handle_command(ctx, _envelope(CommandType.VOICE_OMNI_START, {}))
    assert reply.type == "voice.state"
    assert session.started_with is not None
    assert session.started_with["instructions"] == "persona+memory snapshot"
    assert session.started_with["context_revision"] == 7

    # The pump runs concurrently; give it the beat it needs to drain.
    for _ in range(50):
        await asyncio.sleep(0)
    assert runs.exchanges == [{"user": "今天怎么样", "assistant": "还不错。"}]


def make_ctx_for_test(session, runs, *, events: list | None = None):
    async def health() -> bool:
        return True

    async def emit(kind: str, payload: dict) -> None:
        if events is not None:
            events.append((kind, payload))

    ctx = CoreContext(token="t", data_dir=".", health_fn=health)
    ctx.emit = emit  # type: ignore[method-assign]
    ctx.runs = runs  # type: ignore[assignment]
    ctx._realtime_factory = (lambda: session) if session is not None else None
    return ctx


async def test_invalidation_fires_when_revision_advances() -> None:
    """The exchange commit bumped revision 7 -> 9: the pump must notify the
    session via update_context (context-unification §2.2)."""
    from sora.ports.omni_realtime import VoiceEvent

    session = _ScriptedSession(
        [
            VoiceEvent(kind="input_transcript", data="记一下我喜欢薄荷"),
            VoiceEvent(
                kind="assistant_transcript", data="记住了。", payload={"final": True}
            ),
        ]
    )
    session._assistant_transcript = "记住了。"
    runs = _RecordingRuns()
    ctx = make_ctx_for_test(session, runs)
    await handle_command(ctx, _envelope(CommandType.VOICE_OMNI_START, {}))
    for _ in range(50):
        await asyncio.sleep(0)
    assert session.context_updates, "revision advanced but no update_context"
    assert "9" in session.context_updates[-1]


async def test_no_invalidation_without_exchange() -> None:
    """Assistant speech without a confirmed input transcript commits nothing
    and notifies nothing (nothing entered memory)."""
    from sora.ports.omni_realtime import VoiceEvent

    session = _ScriptedSession(
        [
            VoiceEvent(kind="assistant_transcript", data="我在这呢。"),
        ]
    )
    session._assistant_done = True
    runs = _RecordingRuns()
    ctx = make_ctx_for_test(session, runs)
    await handle_command(ctx, _envelope(CommandType.VOICE_OMNI_START, {}))
    for _ in range(50):
        await asyncio.sleep(0)
    assert runs.exchanges == []
    assert session.context_updates == []

# --- P-161: the lifecycle + downlink contract, driven through the real dispatcher.


async def test_start_refuses_without_a_configured_provider() -> None:
    """Zero Provider is the baseline: the command must say so, not crash."""

    ctx = make_ctx_for_test(None, _RecordingRuns())
    reply = await handle_command(ctx, _envelope(CommandType.VOICE_OMNI_START, {}))
    assert reply.type == "error"
    assert reply.payload["code"] == "unavailable"


async def test_start_refuses_while_a_text_turn_is_running() -> None:
    """Speech authority (model-face-routing §4.4): one voice at a time."""

    class _BusyRuns(_RecordingRuns):
        def has_active_run(self) -> bool:
            return True

    session = _ScriptedSession([])
    ctx = make_ctx_for_test(session, _BusyRuns())
    reply = await handle_command(ctx, _envelope(CommandType.VOICE_OMNI_START, {}))
    assert reply.type == "error"
    assert "语音通话" in reply.payload["message"], reply.payload
    assert "conversation.cancel" in reply.payload["message"], (
        "the refusal must point at the way out"
    )


async def test_start_refuses_a_second_session() -> None:
    first = _ScriptedSession([])
    ctx = make_ctx_for_test(_ScriptedSession([]), _RecordingRuns())
    ctx._realtime = first
    reply = await handle_command(ctx, _envelope(CommandType.VOICE_OMNI_START, {}))
    assert reply.type == "error"
    assert "already active" in reply.payload["message"]


async def test_the_pump_broadcasts_the_documented_downlink_shape() -> None:
    """The audio frame carries what P-160 pinned: encoding + sample rate."""

    from sora.ports.omni_realtime import VoiceEvent

    session = _ScriptedSession(
        [
            VoiceEvent(kind="audio", data="QUJD"),
            VoiceEvent(kind="assistant_transcript", data="我在。"),
            VoiceEvent(kind="input_speech_started"),
            VoiceEvent(kind="input_speech_stopped"),
            VoiceEvent(kind="usage", payload={"total_tokens": 12}),
            VoiceEvent(kind="error", payload={"message": "boom"}),
        ]
    )
    events: list[tuple[str, dict]] = []
    ctx = make_ctx_for_test(session, _RecordingRuns(), events=events)
    reply = await handle_command(ctx, _envelope(CommandType.VOICE_OMNI_START, {}))
    assert reply.type == "voice.state"
    for _ in range(200):
        await asyncio.sleep(0)

    assert all(kind == "voice.state" for kind, _ in events)
    payloads = [payload for _, payload in events]
    audio = next(p for p in payloads if "audio_base64" in p)
    assert audio["audio_base64"] == "QUJD"
    assert audio["encoding"] == "pcm_s16le"
    assert audio["sample_rate"] == 24000
    assert any(p.get("event") == "assistant_transcript" for p in payloads)
    assert any(p.get("event") == "input_speech_started" for p in payloads)
    assert any(p.get("event") == "input_speech_stopped" for p in payloads)
    assert any("usage" in p for p in payloads)
    assert any("error" in p for p in payloads)
    assert any(p.get("event") == "session_ended" for p in payloads)


async def test_send_audio_forwards_the_bytes_and_rejects_bad_base64() -> None:
    import base64

    session = _ScriptedSession([])
    ctx = make_ctx_for_test(session, _RecordingRuns())
    ctx._realtime = session
    good = await handle_command(
        ctx,
        _envelope(
            CommandType.VOICE_OMNI_AUDIO,
            {"audio_base64": base64.b64encode(b"pcm-bytes").decode()},
        ),
    )
    assert good.type == "voice.state"
    assert session.audio_frames == [b"pcm-bytes"]

    bad = await handle_command(
        ctx, _envelope(CommandType.VOICE_OMNI_AUDIO, {"audio_base64": "!!!"})
    )
    assert bad.type == "error"
    assert bad.payload["message"] == "invalid audio encoding"
    assert session.audio_frames == [b"pcm-bytes"], "a bad frame must not be sent"

    # An EMPTY frame is the case validate=True does not catch: b64decode("") is b"",
    # so without an explicit guard the handler would open a WS round trip to send
    # nothing. The guard exists because this assertion failed once without it.
    empty = await handle_command(
        ctx, _envelope(CommandType.VOICE_OMNI_AUDIO, {"audio_base64": ""})
    )
    assert empty.type == "error"
    assert empty.payload["message"] == "invalid audio encoding"
    assert session.audio_frames == [b"pcm-bytes"], "an empty frame must not be sent"


async def test_send_audio_without_a_session_says_so() -> None:
    ctx = make_ctx_for_test(_ScriptedSession([]), _RecordingRuns())
    reply = await handle_command(
        ctx, _envelope(CommandType.VOICE_OMNI_AUDIO, {"audio_base64": "QUJD"})
    )
    assert reply.type == "error"
    assert "not active" in reply.payload["message"]


async def test_interrupt_is_a_no_op_when_idle_and_calls_the_session_when_active() -> None:
    idle = make_ctx_for_test(_ScriptedSession([]), _RecordingRuns())
    reply = await handle_command(idle, _envelope(CommandType.VOICE_OMNI_INTERRUPT, {}))
    assert reply.type == "voice.state"
    assert reply.payload["interrupted"] is True

    session = _ScriptedSession([])
    active = make_ctx_for_test(session, _RecordingRuns())
    active._realtime = session
    await handle_command(active, _envelope(CommandType.VOICE_OMNI_INTERRUPT, {}))
    assert session.interrupt_calls == 1


async def test_close_clears_the_context_and_is_idempotent() -> None:
    session = _ScriptedSession([])
    ctx = make_ctx_for_test(session, _RecordingRuns())
    await handle_command(ctx, _envelope(CommandType.VOICE_OMNI_START, {}))
    assert ctx._realtime is session

    first = await handle_command(ctx, _envelope(CommandType.VOICE_OMNI_CLOSE, {}))
    assert first.type == "voice.state"
    assert first.payload["closed"] is True
    assert ctx._realtime is None
    assert session.close_calls == 1

    second = await handle_command(ctx, _envelope(CommandType.VOICE_OMNI_CLOSE, {}))
    assert second.type == "voice.state"
    assert second.payload["closed"] is True
    assert session.close_calls == 1, "close must not double-close the session"