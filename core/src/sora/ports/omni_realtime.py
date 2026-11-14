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
    "function_call",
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


def _function_call_event(obj: dict[str, Any]) -> VoiceEvent | None:
    """把一次工具调用解析成事件；参数不是合法 JSON 时按错误事件上报。

    provider 把名字放在 item 或顶层，参数以 JSON 字符串给出。名称为空的一次调用
    无法执行，也不能被当成正常调用来对待——它按 error 事件上报，泵会把原因写进
    voice.state，读的人能看见「这一次没有执行」。
    """

    item = obj.get("item")
    item = item if isinstance(item, dict) else {}
    name = obj.get("name") or item.get("name")
    call_id = obj.get("call_id") or item.get("call_id") or obj.get("item_id") or ""
    raw_arguments = obj.get("arguments")
    if raw_arguments is None:
        raw_arguments = item.get("arguments")
    if not isinstance(name, str) or not name.strip():
        return VoiceEvent(
            kind="error",
            payload={"message": "function_call_without_name", "call_id": str(call_id)},
        )
    arguments: dict[str, Any] = {}
    if isinstance(raw_arguments, str) and raw_arguments.strip():
        try:
            parsed = json.loads(raw_arguments)
        except (TypeError, ValueError):
            return VoiceEvent(
                kind="error",
                payload={
                    "message": "function_call_arguments_not_json",
                    "call_id": str(call_id),
                    "name": name.strip(),
                },
            )
        if isinstance(parsed, dict):
            arguments = parsed
        else:
            return VoiceEvent(
                kind="error",
                payload={
                    "message": "function_call_arguments_not_object",
                    "call_id": str(call_id),
                    "name": name.strip(),
                },
            )
    return VoiceEvent(
        kind="function_call",
        payload={
            "name": name.strip(),
            "arguments": arguments,
            "call_id": str(call_id),
        },
    )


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

    def __init__(
        self,
        settings: dict[str, str],
        *,
        connect: Any | None = None,
        tool_defs: list[dict[str, Any]] | None = None,
    ) -> None:
        self._settings = settings
        self._connect = connect
        # OpenAI Realtime 形状的工具声明；装配层按工具运行时的可见性给出。
        # 空列表与不声明同义：provider 不会发出任何 function_call。
        self._tool_defs = list(tool_defs or ())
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
    def tool_defs(self) -> list[dict[str, Any]]:
        return list(self._tool_defs)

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
        # 工具声明（G2）：不声明时 provider 不会发出任何 function_call，语音回合
        # 就永远只能说话、不能动手。列表由装配层按工具运行时的可见性给出。
        if self._tool_defs:
            session_config["session"]["tools"] = list(self._tool_defs)
            session_config["session"]["tool_choice"] = "auto"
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
            # Final transcript: the completed utterance text. The boundary RIDES
            # THE EVENT (payload.final). Reading it back from the session object
            # was a cross-task race: the pump may run only after a later
            # response.created has already reset the flags, and then a confirmed
            # exchange was silently dropped -- or paired with the NEXT reply.
            final = obj.get("transcript")
            if isinstance(final, str) and final:
                self._assistant_transcript = final
                self._assistant_done = True
                return VoiceEvent(
                    kind="assistant_transcript", data=final, payload={"final": True}
                )
            return None
        if etype in _AUDIO_DELTA_EVENTS:
            delta = obj.get("delta")
            if isinstance(delta, str) and delta:
                return VoiceEvent(kind="audio", data=delta)
            return None
        if etype == "response.done":
            # A malformed "response" value must not kill the reader task: an
            # AttributeError here ends the whole call through _read_loop's
            # except, which turns one odd frame into session_ended.
            response = obj.get("response")
            usage = response.get("usage") if isinstance(response, dict) else None
            if isinstance(usage, dict):
                return VoiceEvent(kind="usage", payload=usage)
            return None
        if etype == "error":
            message = obj.get("error")
            detail = message.get("message") if isinstance(message, dict) else str(message)
            return VoiceEvent(kind="error", payload={"message": str(detail)})
        if etype == "response.function_call_arguments.done":
            # 工具调用在这里变成一条事件交给泵：解析与执行都属于 Core 的
            # 工具面，端口只负责把 provider 的三段（名字、参数、完成）拼成一条。
            return _function_call_event(obj)
        if etype in (
            "response.function_call_arguments.delta",
            "response.function_call.arguments.delta",
        ):
            return None
        if etype.startswith("response.function_call"):
            logger.debug("omni realtime function call frame: %s", etype)
            return None
        return None

    async def send_audio(self, audio: bytes) -> None:
        """Append raw PCM16 bytes to the input buffer.

        The session declares ``turn_detection: server_vad``, so the provider
        decides where a turn ends. Committing every 85 ms frame HERE (the shape
        this method shipped with) forced one turn per frame: a single sentence
        arrived as a dozen fragments and the model answered fragments. The
        append is the whole job; ``commit_audio()` exists for profiles whose
        turn detection is off.
        """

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

    async def commit_audio(self) -> None:
        """Close the current input turn by hand (turn detection off only)."""

        if self._ws is None or self._closed:
            raise RuntimeError("omni_realtime_not_started")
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

    async def send_tool_result(self, *, call_id: str, output: str) -> None:
        """把一次工具调用的结果回给会话，让它接着说下去。

        不回复结果的工具调用会让会话停在那一次响应上：provider 等一个
        function_call_output，等不到就不再产出音频。"""

        if self._ws is None or self._closed:
            raise RuntimeError("omni_realtime_not_started")
        await self._ws.send(
            json.dumps(
                {
                    "type": "conversation.item.create",
                    "item": {
                        "type": "function_call_output",
                        "call_id": call_id,
                        "output": output,
                    },
                }
            )
        )
        await self._ws.send(json.dumps({"type": "response.create"}))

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
