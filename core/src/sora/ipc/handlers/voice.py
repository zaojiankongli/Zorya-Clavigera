"""Chained TTS/ASR and Omni realtime voice sessions.

Moved verbatim from server.py's if-chain (architecture-evolution §A2, R1).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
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
    """The one style line both speech paths use (live-presence R1).

    The body lives in sora.presence.voice_style: the runtime's streaming
    pipeline speaks the same sentences, and two copies of "how she sounds now"
    would drift into two voices.
    """

    from sora.presence.voice_style import tts_style_line

    return await tts_style_line(ctx.emotion, ctx.relationship)


#: 请求侧的空载荷错误码：文本为空、音频为空。它们是调用方给错了东西，
#: 不是 TTS/ASR 部件故障——连续三次空请求不该让看板把语音报成 failing。
_REQUEST_SIDE_VOICE_ERRORS = frozenset({"tts_empty_text", "asr_empty_audio"})


async def _voice_health(
    ctx: Any, ok: bool, error: str | None = None, *, profile_id: str = ""
) -> None:
    """把一次语音调用结果报给健康看板。

    语音失败以前只出现在那一条 `voice.state` 里：用户没点朗读就永远看不到
    「TTS 已经连续失败三次」。未配置语音是配置状态，不是部件故障，所以
    `disabled` 档位不进入看板；看板不存在时同样是空操作。空载荷同样不进入
    计数：请求给错了东西不是部件坏了。
    """

    board = getattr(ctx, "health", None)
    if board is None or profile_id == "disabled":
        return
    if ok:
        board.report_ok("voice")
        return
    reason = error or "voice_failed"
    if reason in _REQUEST_SIDE_VOICE_ERRORS:
        return
    board.report_failure("voice", reason)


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
        if segments:
            # 空队列是请求侧的空载荷（split_into_utterances 只对空文本返回
            # 空表），不是 TTS 部件故障：不进连续失败计数。
            await _voice_health(
                ctx,
                all(bool(segment.get("ok")) for segment in segments),
                "; ".join(
                    str(segment.get("error"))
                    for segment in segments
                    if segment.get("error")
                ),
                profile_id=ctx.synthesizer.profile_id,
            )
    else:
        res = await speak_or_decline(
            ctx.synthesizer,
            text=text,
            utterance_id=uid,
            style_instruction=style,
        )
        await _voice_health(
            ctx,
            bool(res.get("ok")),
            str(res.get("error") or ""),
            profile_id=ctx.synthesizer.profile_id,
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
    await _voice_health(
        ctx,
        bool(res.get("ok")),
        str(res.get("error") or ""),
        profile_id=ctx.recognizer.profile_id,
    )
    return make_conversation_event("voice.state", res)


async def _run_realtime_tool(
    ctx: Any, *, name: str, arguments: dict[str, Any]
) -> tuple[str, bool]:
    """执行一次通话里的工具调用，返回 (给模型看的输出, 是否成功)。

    工具面只有一份：语音回合与文本回合走同一个 ToolRuntime，批准链、幂等与
    证据纪律一条不减。运行时的批准在 dispatch 之前已经问过人；这里传与文本回合
    相同的 tool_approval 标记。

    输出永远是可解析的 JSON 字符串：provider 会把它当成一次函数返回。
    """

    if ctx.tools is None:
        return (
            json.dumps({"ok": False, "error": "tool_runtime_unavailable"}, ensure_ascii=False),
            False,
        )
    try:
        result = await ctx.tools.dispatch(name, dict(arguments), tool_approval="granted")
    except Exception as exc:  # noqa: BLE001 - 一次工具失败不该结束通话
        logger.warning("realtime tool call failed: %s", type(exc).__name__)
        return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), False
    return json.dumps({"ok": True, "result": result}, ensure_ascii=False, default=str), True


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
    # 会话归属（R2）：每次成对提交以前固定传 None，于是每一问一答都落进一个
    # 新会话——历史被打散成一串只有两行的会话。壳启动通话时把当前会话 id 带
    # 上来；没带（旧客户端）就退回原来的建新会话行为。
    requested = envelope.payload.get("conversation_id")
    ctx._realtime_conversation_id = str(requested) if requested else None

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
                # The terminal event closes the exchange pair; commit only when
                # an input transcript was confirmed before it. The boundary comes
                # from the event itself -- reading session._assistant_done here
                # lost the exchange whenever a newer response had already reset it.
                if event.payload.get("final") and pending_input and ctx.runs is not None:
                    user_text = pending_input.pop(0)
                    with contextlib.suppress(Exception):
                        result = await ctx.runs.commit_external_exchange(
                            conversation_id=ctx._realtime_conversation_id,
                            user_text=user_text,
                            assistant_text=event.data,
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
                        # 检索类记忆（R2）：通话开始时还没有用户文本，快照里的
                        # 记忆因此只有常驻基线。每次确认过的一问一答之后，用同一
                        # 个检索问句取一遍，经会话自己的上下文通道补进去。
                        with contextlib.suppress(Exception):
                            memory_note = await ctx.runs.realtime_turn_context(user_text)
                            if memory_note:
                                await session.update_context(memory_note)
            elif event.kind in ("input_speech_started", "input_speech_stopped"):
                await _broadcast(
                    "voice.state",
                    {"omni": True, "event": event.kind},
                )
            elif event.kind == "function_call":
                # 实时会话的工具调用（G2）：与文本回合走同一个工具面、同一条
                # 批准链、同一份证据。执行结果回给会话，让它接着说下去——
                # 不回结果会让 provider 停在那一次响应上等 function_call_output。
                name = str(event.payload.get("name") or "")
                arguments = event.payload.get("arguments") or {}
                call_id = str(event.payload.get("call_id") or "")
                output, ok = await _run_realtime_tool(
                    ctx, name=name, arguments=arguments
                )
                await _broadcast(
                    "voice.state",
                    {
                        "omni": True,
                        "event": "tool_call",
                        "name": name,
                        "ok": ok,
                        "call_id": call_id,
                    },
                )
                with contextlib.suppress(Exception):
                    await session.send_tool_result(call_id=call_id, output=output)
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
    # 会话归属跟着通话一起结束：下一通电话属于哪个会话由那一次的 start 重新声明。
    ctx._realtime_conversation_id = None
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
