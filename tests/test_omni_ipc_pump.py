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

    async def start(self, instructions: str | None = None, *, context_revision: int = 0):
        self.started_with = {
            "instructions": instructions,
            "context_revision": context_revision,
        }

    async def send_audio(self, audio: bytes) -> None:
        return None

    async def interrupt(self) -> None:
        return None

    async def update_context(self, delta_text: str) -> None:
        self.context_updates.append(delta_text)

    async def close(self) -> None:
        return None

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
            VoiceEvent(kind="assistant_transcript", data="还不错。"),
        ]
    )
    session._assistant_done = True  # done event already carried the text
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


def make_ctx_for_test(session, runs):
    async def health() -> bool:
        return True

    async def emit(_kind: str, _payload: dict) -> None:
        return None

    ctx = CoreContext(token="t", data_dir=".", health_fn=health)
    ctx.emit = emit  # type: ignore[method-assign]
    ctx.runs = runs  # type: ignore[assignment]
    ctx._realtime_factory = lambda: session
    return ctx


async def test_invalidation_fires_when_revision_advances() -> None:
    """The exchange commit bumped revision 7 -> 9: the pump must notify the
    session via update_context (context-unification §2.2)."""
    from sora.ports.omni_realtime import VoiceEvent

    session = _ScriptedSession(
        [
            VoiceEvent(kind="input_transcript", data="记一下我喜欢薄荷"),
            VoiceEvent(kind="assistant_transcript", data="记住了。"),
        ]
    )
    session._assistant_done = True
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
