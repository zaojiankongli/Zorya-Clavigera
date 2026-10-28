"""Chained TTS/ASR and Omni realtime voice sessions.

Moved verbatim from server.py's if-chain (architecture-evolution §A2, R1).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from itertools import count
from typing import Any

from sora.protocol import (
    CommandType,
    Envelope,
    make_conversation_event,
    make_error,
)

logger = logging.getLogger(__name__)


async def _tts_style_line(ctx) -> str | None:
    """Mood + relationship temperature, one compact line; None = no opinion.

    Reads are best-effort: any failure yields None and synthesis proceeds
    exactly as before -- style is an enrichment, never a dependency.
    """
    mood = None
    relationship = None
    try:
        if ctx.emotion is not None:
            # The style line describes how she sounds RIGHT NOW, so an old row must
            # not colour it (P-338): three days away and the first sentence would be
            # spoken in a tone from three days ago.
            from sora.presence.mood_vocab import mood_if_current

            mood = mood_if_current(await ctx.emotion.current_mood())
    except Exception:  # noqa: BLE001
        mood = None
    try:
        if ctx.relationship is not None:
            relationship = await ctx.relationship.relationship()
    except Exception:  # noqa: BLE001
        relationship = None
    parts: list[str] = []
    if isinstance(mood, dict):
        valence = float(mood.get("valence", 0.0))
        arousal = float(mood.get("arousal", 0.0))
        tone = "平静"
        if valence > 0.2:
            tone = "偏愉快"
        elif valence < -0.2:
            tone = "偏低落"
        if arousal > 0.4:
            tone += "、有活力"
        elif arousal < -0.4:
            tone += "、放松"
        parts.append(f"此刻情绪：{tone}")
    if isinstance(relationship, dict):
        temperature = relationship.get("temperature")
        if isinstance(temperature, (int, float)):
            warmth = "亲近" if float(temperature) >= 0.5 else "自然"
            parts.append(f"关系：{warmth}")
    if not parts:
        return None
    return "语音风格参考（不改动台词本身）：" + "；".join(parts)


# Distinct ledger attempt ids per realtime call session (the pump has no
# session id of its own); one counter per process is enough.
_realtime_call_counter = count(1)


async def voice_profiles(ctx: Any, envelope: Envelope) -> Envelope:
    return make_conversation_event(
        "voice.state",
        {"active_profile": ctx.voice_profile, "profiles": ctx.voice_profiles},
    )


async def voice_speak(ctx: Any, envelope: Envelope) -> Envelope:
    from sora.ports.voice import speak_or_decline, speak_utterance_queue

    if ctx.synthesizer is None:
        return make_error("unavailable", "voice not initialized")
    text = str(envelope.payload.get("text", ""))
    uid = str(envelope.payload.get("utterance_id", "utt"))
    # Context projection "style_line" (context-unification §2.3): one
    # compact line of how this should sound, from the same emotion and
    # relationship state the chat turns read. Unavailable states yield
    # no style line and the payload stays byte-identical with before.
    style = await _tts_style_line(ctx)
    if envelope.payload.get("queue"):
        segments = await speak_utterance_queue(
            ctx.synthesizer,
            text_content=text,
            utterance_id=uid,
            style_instruction=style,
        )
        res = {"utterance_id": uid, "queued": True, "segments": segments}
    else:
        res = await speak_or_decline(
            ctx.synthesizer,
            text=text,
            utterance_id=uid,
            style_instruction=style,
        )
    return make_conversation_event("voice.state", res)


async def voice_transcribe(ctx: Any, envelope: Envelope) -> Envelope:
    from sora.ports.voice import transcribe_or_decline

    if ctx.recognizer is None:
        return make_error("unavailable", "voice not initialized")
    import base64 as _b64

    try:
        audio = _b64.b64decode(str(envelope.payload.get("audio_base64", "")))
    except Exception:  # noqa: BLE001 - malformed base64 from client
        return make_error("voice_error", "invalid audio encoding")
    mime = str(envelope.payload.get("mime_type", "audio/webm"))
    res = await transcribe_or_decline(ctx.recognizer, audio=audio, mime_type=mime)
    return make_conversation_event("voice.state", res)


async def voice_omni_start(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx._realtime_factory is None:
        return make_error("unavailable", "omni realtime not configured")
    if ctx._realtime is not None:
        return make_error("voice_error", "omni realtime session already active")
    # Speech-authority gate the other way (model-face-routing §4.4):
    # starting a call while a chat turn is streaming would play TTS/omni
    # audio and call audio over each other. Refuse with a pointer to the
    # cancel command rather than silently queuing behind the turn.
    # getattr guard: minimal contexts (tests, partial assembly) may hold a
    # runs controller without the tracking surface; refusing to start on a
    # missing method would turn a wiring detail into a user-facing error.
    runs_has_active = getattr(ctx.runs, "has_active_run", None)
    if callable(runs_has_active) and runs_has_active():
        return make_error(
            "voice_error",
            "当前有回复正在生成，暂不能开始语音通话；请先结束该回合（conversation.cancel）再试。",
        )

    async def _broadcast(kind: str, payload: dict) -> None:
        await ctx.emit("voice.state", payload)

    # Bound method creation: keep a reference so the pump can be cancelled.
    session = ctx._realtime_factory()
    if session is None:
        return make_error("unavailable", "omni realtime not configured")
    # Context snapshot (context-unification §2.1): the session's
    # instructions come from the SAME prompt assembly a text turn uses,
    # plus the cognitive revision for invalidation.
    snapshot = {"instructions": None, "context_revision": 0}
    if ctx.runs is not None:
        with contextlib.suppress(Exception):
            snapshot = await ctx.runs.realtime_context_snapshot()
    try:
        await session.start(
            snapshot.get("instructions"),
            context_revision=int(snapshot.get("context_revision") or 0),
        )
    except Exception as exc:  # noqa: BLE001 - sanitized boundary
        logger.warning("omni realtime start failed: %s", type(exc).__name__)
        return make_error("voice_error", "omni realtime start failed")
    ctx._realtime = session

    async def _account_realtime_usage(payload: dict) -> None:
        # Realtime usage enters the SAME chat-scope ledger as text turns
        # (model-face-routing §4.5): one settled row per response.done,
        # the attempt id names this pump instance so replays stay
        # distinct. Best-effort by contract -- accounting must never break
        # the call it is measuring; a refusal here (exhausted) still
        # records the spend and lets the in-flight audio finish, per
        # "never silently choke audio" (the gate belongs at start, not
        # mid-response).
        if ctx.chat_budget is None or ctx.chat_budget_limits is None:
            return
        try:
            from sora.ports.model import ModelUsage, _usage_from_payload

            # Realtime reports OpenAI Realtime field names
            # (input_tokens/output_tokens); the shared parser speaks the
            # chat-completions pair (prompt_tokens/completion_tokens).
            # Normalize first so both wire families parse.
            normalized = dict(payload)
            if "input_tokens" in normalized and "prompt_tokens" not in normalized:
                normalized["prompt_tokens"] = normalized["input_tokens"]
            if "output_tokens" in normalized and "completion_tokens" not in normalized:
                normalized["completion_tokens"] = normalized["output_tokens"]
            usage: ModelUsage | None = _usage_from_payload(normalized)
            if usage is None and isinstance(normalized.get("total_tokens"), int):
                # Realtime shape {"total_tokens": N} only (the shape our
                # own omni test uses): neither token side is known, but
                # the response itself is a fact -- record the request and
                # leave token dimensions at their reservation (unmeasured
                # is not zero). Skipping the row would lose even the
                # request count.
                usage = ModelUsage(request_count=1)
            if usage is None:
                return
            attempt = f"call:{call_seq}:{usage_seq[0]}"
            usage_seq[0] += 1
            await ctx.chat_budget.reserve(
                attempt_id=attempt,
                scope="chat",
                limits=ctx.chat_budget_limits(),
                units={
                    "request_count": 1,
                    "input_tokens": usage.input_tokens or 0,
                    "output_tokens": usage.output_tokens or 0,
                },
            )
            await ctx.chat_budget.settle(attempt_id=attempt, usage=usage)
        except Exception:  # noqa: BLE001 - ledger failure must not kill audio
            logger.warning("realtime usage accounting failed", exc_info=True)

    call_seq = next(_realtime_call_counter)
    usage_seq = [0]

    async def _pump() -> None:
        # VoiceEvent -> voice.state broadcasts. Persistence is exchange-
        # pair based: the realtime model IS the speech authority
        # (voice-architecture §2.2), so Core must not start a second
        # model turn via conversation.send. When an assistant transcript
        # completes, the confirmed input+assistant pair is committed via
        # commit_external_exchange -- same message rows, same cognitive
        # ingest, same fences as a keyboard turn, but no model stream.
        pending_input: list[str] = []

        async for event in session.events():
            if event.kind == "input_transcript":
                text = event.data.strip()
                if text:
                    pending_input.append(text)
            elif event.kind == "audio":
                await _broadcast(
                    "voice.state",
                    {
                        "omni": True,
                        "audio_base64": event.data,
                        "encoding": "pcm_s16le",
                        "sample_rate": 24000,
                    },
                )
            elif event.kind == "assistant_transcript":
                await _broadcast(
                    "voice.state",
                    {"omni": True, "event": "assistant_transcript", "text": event.data},
                )
                # The terminal done event closes the exchange pair; commit
                # only when an input transcript was confirmed before it.
                if session._assistant_done and pending_input and ctx.runs is not None:
                    user_text = pending_input.pop(0)
                    with contextlib.suppress(Exception):
                        result = await ctx.runs.commit_external_exchange(
                            conversation_id=None,
                            user_text=user_text,
                            assistant_text=session._assistant_transcript,
                        )
                        # Context invalidation (context-unification §2.2):
                        # the cognitive commit bumped the revision; the
                        # live session was started at an older snapshot,
                        # so notify it with a compact delta via its
                        # update_context channel. Failure degrades to a
                        # stale-but-working session, never an error.
                        committed_rev = 0
                        if isinstance(result, dict):
                            committed_rev = int(
                                (result.get("committed") or {}).get("revision") or 0
                            )
                        if (
                            committed_rev
                            and getattr(session, "_snapshot_revision", 0)
                            and committed_rev > session._snapshot_revision
                        ):
                            session._snapshot_revision = committed_rev
                            with contextlib.suppress(Exception):
                                await session.update_context(
                                    "（系统提示：刚才的对话已记入长期记忆，"
                                    "认知状态已更新到 revision "
                                    f"{committed_rev}；如相关请自然使用。）"
                                )
            elif event.kind in ("input_speech_started", "input_speech_stopped"):
                await _broadcast(
                    "voice.state",
                    {"omni": True, "event": event.kind},
                )
            elif event.kind == "usage":
                await _account_realtime_usage(event.payload)
                await _broadcast("voice.state", {"omni": True, "usage": event.payload})
            elif event.kind == "error":
                await _broadcast("voice.state", {"omni": True, "error": event.payload})
            elif event.kind == "session_ended":
                break
        ctx._realtime = None
        ctx._realtime_pump = None
        await _broadcast("voice.state", {"omni": True, "event": "session_ended"})

    ctx._realtime_pump = asyncio.create_task(_pump(), name="omni-realtime-pump")
    return make_conversation_event("voice.state", {"omni": True, "started": True})


async def voice_omni_audio(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx._realtime is None:
        return make_error("unavailable", "omni realtime session not active")
    import base64 as _b64o

    try:
        # validate=True, and an empty frame is refused: without it, "!!!" decodes
        # to b"" (the stdlib ignores non-alphabet characters) and we would open a
        # WS round trip to send nothing -- measured while writing the lifecycle
        # tests, which is why this is stricter than the transcribe path above.
        audio = _b64o.b64decode(
            str(envelope.payload.get("audio_base64", "")), validate=True
        )
    except Exception:  # noqa: BLE001
        return make_error("voice_error", "invalid audio encoding")
    if not audio:
        return make_error("voice_error", "invalid audio encoding")
    try:
        await ctx._realtime.send_audio(audio)
    except Exception:  # noqa: BLE001
        return make_error("voice_error", "omni realtime send failed")
    return make_conversation_event("voice.state", {"omni": True, "sent": True})


async def voice_omni_interrupt(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx._realtime is not None:
        await ctx._realtime.interrupt()
    return make_conversation_event("voice.state", {"omni": True, "interrupted": True})


async def voice_omni_close(ctx: Any, envelope: Envelope) -> Envelope:
    session = ctx._realtime
    pump = ctx._realtime_pump
    ctx._realtime = None
    ctx._realtime_pump = None
    if session is not None:
        await session.close()
    if pump is not None:
        pump.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await pump
    return make_conversation_event("voice.state", {"omni": True, "closed": True})


HANDLERS = {
    CommandType.VOICE_PROFILES: voice_profiles,
    CommandType.VOICE_SPEAK: voice_speak,
    CommandType.VOICE_TRANSCRIBE: voice_transcribe,
    CommandType.VOICE_OMNI_START: voice_omni_start,
    CommandType.VOICE_OMNI_AUDIO: voice_omni_audio,
    CommandType.VOICE_OMNI_INTERRUPT: voice_omni_interrupt,
    CommandType.VOICE_OMNI_CLOSE: voice_omni_close,
}
