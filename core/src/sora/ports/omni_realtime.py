"""Omni realtime voice session port (stage 2): WebSocket, full duplex.

Design: docs/compose/spec/omni-voice-plan-20261011.md §7-P2, contract:
docs/spec/voice-architecture-v1.md §3.2. The event protocol follows OpenAI
Realtime; GLM-Realtime mirrors the event names closely enough that one
adapter serves both (differences are configuration, not code).

Discipline carried over from the rest of the voice stack:

- Zero provider: no settings, no session, no connection attempt.
- The token rides the Authorization header, never the URL (ADR-06).
- The session produces transcripts and audio events; it never writes the
  store -- Core consumes a confirmed transcript like keyboard input.
- Tools inside the realtime session are stage-3 territory: function-call
  events are logged and skipped, never half-honored.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal

from sora.config import provider_env_file_settings

logger = logging.getLogger(__name__)

VoiceEventKind = Literal[
    "input_speech_started",
    "input_speech_stopped",
    "input_transcript",
    "assistant_transcript",
    "audio",
    "usage",
    "error",
    "session_ended",
]

# Both event-name generations exist in the wild (response.audio.delta vs
# response.output_audio.delta); listen to either rather than pinning a date.
_ASSISTANT_TRANSCRIPT_DELTA_EVENTS = (
    "response.audio_transcript.delta",
    "response.output_audio_transcript.delta",
)
_AUDIO_DELTA_EVENTS = (
    "response.audio.delta",
    "response.output_audio.delta",
)


@dataclass(frozen=True, slots=True)
class VoiceEvent:
    """One session event, already normalized (voice-architecture §3.2)."""

    kind: VoiceEventKind
    # audio: base64 pcm16/24k fragment. input/assistant_transcript: text
    # (delta fragments; the completed flag marks the final piece). usage:
    # a compact dict as reported by response.done.
    data: str = ""
    payload: dict[str, Any] = field(default_factory=dict)


def realtime_settings_from_env() -> dict[str, str] | None:
    """Realtime session settings; None = feature stays off entirely."""
    file_settings = provider_env_file_settings()

    def pick(name: str) -> str:
        return os.environ.get(name, "") or file_settings.get(name, "")

    key = pick("SORA_OMNI_REALTIME_API_KEY")
    base = pick("SORA_OMNI_REALTIME_BASE_URL")
    model = pick("SORA_OMNI_REALTIME_MODEL")
    if not key or not base or not model:
        return None
    return {
        "api_key": key,
        # wss://host/v1/realtime?model=... — the query carries the model, the
        # key never does (ADR-06).
        "base_url": base.rstrip("/"),
        "model": model,
        "voice": pick("SORA_OMNI_REALTIME_VOICE") or "alloy",
        "instructions": pick("SORA_OMNI_REALTIME_INSTRUCTIONS"),
    }


class OmniRealtimeSession:
    """One full-duplex realtime voice session over websockets.

    The transport is an injectable ``connect`` async callable returning
    (send, receive) pairs over any frame channel; production uses
    ``websockets.connect``. Tests drive both sides in memory, so the protocol
    logic here is fully covered offline.
    """

    audio_encoding = "pcm_s16le"
    audio_sample_rate = 24000

    def __init__(
        self,
        settings: dict[str, str],
        *,
        connect: Any | None = None,
    ) -> None:
        self._settings = settings
        self._connect = connect
        self._ws: Any = None
        self._events: asyncio.Queue[VoiceEvent] = asyncio.Queue()
        self._reader_task: asyncio.Task[None] | None = None
        self._closed = False
        self._snapshot_revision = 0
        self._assistant_transcript = ""
        # Public commit signals for the IPC pump: _assistant_transcript holds
        # the last completed utterance and _assistant_done flips True on its
        # done event (reset when the next response begins). The pump pairs the
        # completed assistant utterance with the confirmed input before it.
        self._assistant_done = False

    @property
    def profile_id(self) -> str:
        return "omni-realtime"

    async def start(
        self,
        instructions: str | None = None,
        *,
        context_revision: int = 0,
    ) -> None:
        """Connect and configure the session.

        ``instructions`` is the companion context snapshot from
        RunController.realtime_context_snapshot() -- persona, memory,
        relationship, the same source a text turn uses. The env-var
        SORA_OMNI_REALTIME_INSTRUCTIONS (if set) is APPENDED, not replacing:
        an operator override must not silently detach the session from the
        companion context (context-unification-20261011 §2.1).
        ``context_revision`` is remembered for the invalidation hook.
        """
        self._snapshot_revision = context_revision
        if self._ws is not None:
            raise RuntimeError("omni_realtime_already_started")
        url = f"{self._settings['base_url']}/realtime?model={self._settings['model']}"
        headers = {"Authorization": f"Bearer {self._settings['api_key']}"}
        if self._connect is not None:
            self._ws = await self._connect(url, headers)
        else:
            import websockets

            self._ws = await websockets.connect(url, additional_headers=headers)
        session_config: dict[str, Any] = {
            "type": "session.update",
            "session": {
                "voice": self._settings["voice"],
                "input_audio_format": "pcm16",
                "output_audio_format": "pcm16",
                "input_audio_transcription": {"model": "whisper-1"},
                "turn_detection": {
                    "type": "server_vad",
                    "threshold": 0.5,
                    "prefix_padding_ms": 300,
                    "silence_duration_ms": 200,
                    "create_response": True,
                },
            },
        }
        env_extra = self._settings.get("instructions") or ""
        merged = (instructions or "").strip()
        if env_extra.strip():
            merged = (merged + "\n" + env_extra.strip()).strip()
        if merged:
            session_config["session"]["instructions"] = merged
        await self._ws.send(json.dumps(session_config))
        self._reader_task = asyncio.create_task(
            self._read_loop(), name="omni-realtime-reader"
        )

    async def _read_loop(self) -> None:
        try:
            async for raw in self._ws:
                event = self._translate(raw)
                if event is not None:
                    await self._events.put(event)
        except asyncio.CancelledError:
            pass
        except Exception:  # noqa: BLE001 - session ends, never crashes Core
            logger.warning("omni realtime reader stopped", exc_info=True)
        finally:
            if not self._closed:
                self._closed = True
                await self._events.put(VoiceEvent(kind="session_ended"))

    def _translate(self, raw: Any) -> VoiceEvent | None:
        try:
            obj = json.loads(raw if isinstance(raw, str) else raw.decode("utf-8"))
        except (TypeError, ValueError):
            return None
        if not isinstance(obj, dict):
            return None
        etype = str(obj.get("type", ""))
        if etype == "response.created":
            # A new response begins: the previous utterance is complete.
            self._assistant_done = False
            self._assistant_transcript = ""
            return None
        if etype == "input_audio_buffer.speech_started":
            return VoiceEvent(kind="input_speech_started")
        if etype == "input_audio_buffer.speech_stopped":
            return VoiceEvent(kind="input_speech_stopped")
        if etype in (
            "conversation.item.input_audio_transcription.completed",
            "conversation.item.audio_transcription.completed",
        ):
            transcript = obj.get("transcript")
            if isinstance(transcript, str) and transcript.strip():
                return VoiceEvent(kind="input_transcript", data=transcript)
            return None
        if etype in _ASSISTANT_TRANSCRIPT_DELTA_EVENTS:
            delta = obj.get("delta")
            if isinstance(delta, str) and delta:
                self._assistant_transcript += delta
                return VoiceEvent(kind="assistant_transcript", data=delta)
            return None
        if etype in (
            "response.audio_transcript.done",
            "response.output_audio_transcript.done",
        ):
            # Final transcript: the completed utterance text. _assistant_done
            # marks the exchange boundary the IPC pump commits on.
            final = obj.get("transcript")
            if isinstance(final, str) and final:
                self._assistant_transcript = final
                self._assistant_done = True
                return VoiceEvent(kind="assistant_transcript", data=final)
            return None
        if etype in _AUDIO_DELTA_EVENTS:
            delta = obj.get("delta")
            if isinstance(delta, str) and delta:
                return VoiceEvent(kind="audio", data=delta)
            return None
        if etype == "response.done":
            usage = (obj.get("response") or {}).get("usage")
            if isinstance(usage, dict):
                return VoiceEvent(kind="usage", payload=usage)
            return None
        if etype == "error":
            message = obj.get("error")
            detail = message.get("message") if isinstance(message, dict) else str(message)
            return VoiceEvent(kind="error", payload={"message": str(detail)})
        if etype.startswith("response.function_call"):
            # Stage-3 boundary: realtime-side tool calls are observed, not
            # honored -- half-executing a tool call is worse than skipping it.
            logger.info("omni realtime function call event skipped (stage 3): %s", etype)
            return None
        return None

    async def send_audio(self, audio: bytes) -> None:
        """Append raw PCM16 bytes to the input buffer and commit a turn."""
        if self._ws is None or self._closed:
            raise RuntimeError("omni_realtime_not_started")
        await self._ws.send(
            json.dumps(
                {
                    "type": "input_audio_buffer.append",
                    "audio": base64.b64encode(audio).decode("ascii"),
                }
            )
        )
        await self._ws.send(json.dumps({"type": "input_audio_buffer.commit"}))

    async def update_context(self, delta_text: str) -> None:
        """Feed a context update through as a user-side system note."""
        if self._ws is None or self._closed:
            raise RuntimeError("omni_realtime_not_started")
        await self._ws.send(
            json.dumps(
                {
                    "type": "conversation.item.create",
                    "item": {
                        "type": "message",
                        "role": "system",
                        "content": [{"type": "input_text", "text": delta_text}],
                    },
                }
            )
        )

    async def interrupt(self) -> None:
        if self._ws is None or self._closed:
            return
        await self._ws.send(json.dumps({"type": "response.cancel"}))

    async def events(self) -> AsyncIterator[VoiceEvent]:
        while True:
            event = await self._events.get()
            yield event
            if event.kind == "session_ended":
                return

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._reader_task is not None:
            self._reader_task.cancel()
            try:
                await self._reader_task
            except asyncio.CancelledError:
                pass
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:  # noqa: BLE001 - closing must never raise
                logger.debug("omni realtime close raised", exc_info=True)
        await self._events.put(VoiceEvent(kind="session_ended"))


def build_realtime_session(
    *, connect: Any | None = None
) -> OmniRealtimeSession | None:
    """None when unconfigured -- realtime stays off (zero provider)."""
    settings = realtime_settings_from_env()
    if settings is None:
        return None
    return OmniRealtimeSession(settings, connect=connect)
