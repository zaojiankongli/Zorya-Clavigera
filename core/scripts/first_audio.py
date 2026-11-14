from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

from sora.scratch import pin_scratch_root_or_force

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sora.performance import build_performance_metric_report  # noqa: E402

# 首音延迟拆成三段，每段有独立的起止时刻：
#   send_to_first_delta    send() 返回到第一个文本 delta 到达（等模型首字）
#   first_delta_to_bubble  第一个文本 delta 到第一个助手气泡落定（架构强制的等待：
#                          现在的自动朗读只在气泡 status=complete 之后才发起合成）
#   bubble_to_audio        气泡落定到第一段音频可用（合成往返，本脚本用替身注入延迟）
# 三者相加就是用户从发出这一句到听见第一个音节的时长。合成延迟用本机记录的 MiMo
# 实测值做替身参数（core/scripts/mimo_tts_eval.py 的五类中文样本，短句 1125 ms、
# 长句 3687 ms），因此这里量的是链路结构而不是某一家 provider 的速度。
CASES = (
    # (case_id, label, ttft_s, per_delta_s, delta_count, bubble_count, synth_s)
    # 每条回复都用同一段 1.2 s 的流式送达（60 个 delta × 20 ms），这样三段读数
    # 各自的量级看得出来：等首字、等气泡、等合成。
    ("streamed-one-bubble", "单气泡、1.2 s 到齐、合成 1125 ms", 0.30, 0.020, 60, 1, 1.125),
    ("streamed-three-bubbles", "三气泡、1.2 s 到齐、每段 1125 ms", 0.30, 0.020, 60, 3, 1.125),
    ("long-synthesis", "单气泡、1.2 s 到齐、合成 3687 ms", 0.30, 0.020, 60, 1, 3.687),
    ("no-synthesis", "合成 0 ms（只量切句与排队本身）", 0.30, 0.020, 60, 3, 0.0),
)
REPEATS = 3

#: 合成器替身返回的音频：10 ms 的 PCM16 静音。这里量的是时刻，不是音频内容。
_SILENCE_PCM16 = b"\x00\x00" * 240


class StandInSynthesizer:
    profile_id = "first-audio-standin"
    audio_encoding = "pcm_s16le"
    audio_sample_rate = 24000

    def __init__(self, call_s: float) -> None:
        self._call_s = call_s

    async def synthesize(self, *, text: str) -> bytes:
        if self._call_s:
            await asyncio.sleep(self._call_s)
        return _SILENCE_PCM16


class StandInModel:
    profile_id = "first-audio-standin"
    supports_tools = False

    def __init__(
        self,
        *,
        ttft_s: float,
        per_delta_s: float,
        delta_count: int,
        bubble_count: int,
    ) -> None:
        self._ttft_s = ttft_s
        self._per_delta_s = per_delta_s
        self._chunks = _chunks(_reply_text(bubble_count), delta_count)
        self.stream_end_at: float | None = None

    async def stream(self, *, system, history, user_text, tools=None):  # noqa: ANN001
        from sora.ports.model import ModelChunk

        if self._ttft_s:
            await asyncio.sleep(self._ttft_s)
        for chunk in self._chunks:
            if self._per_delta_s:
                await asyncio.sleep(self._per_delta_s)
            yield ModelChunk(text=chunk, done=False)
        self.stream_end_at = time.perf_counter()
        yield ModelChunk(text="", done=True)


def _reply_text(bubble_count: int, sentences_per_bubble: int = 3) -> str:
    bubbles = []
    for bubble in range(bubble_count):
        sentences = "".join(
            f"这是第{bubble + 1}段的第{index + 1}句话。" for index in range(sentences_per_bubble)
        )
        bubbles.append(sentences)
    # 气泡分隔符是模型自己写的「§」独立成行（runtime/runs.py 的 _BURST_SPLIT_RE）。
    return "\n§\n".join(bubbles)


def _chunks(text: str, count: int) -> list[str]:
    """Split text into exactly ``count`` pieces (empty pieces included).

    The case table says "1.2 s 到齐 = 60 个 delta × 20 ms"; a size-based切分
    在文本比 delta 数短时会产出 len(text) 个切片，时长模型就跟着变，
    读数与 case 标签对不上。等分才能保证 delta 数就是声明的那个数。
    """

    count = max(1, count)
    total = len(text)
    return [text[index * total // count : (index + 1) * total // count] for index in range(count)]


async def _wait_terminal(controller, store, run_id: str) -> None:  # noqa: ANN001
    active = controller._active.get(run_id)
    if active is not None:
        await asyncio.gather(active.task, return_exceptions=True)
        return
    while True:
        run = await store.get_run(run_id)
        if run is not None and run.status in {"complete", "cancelled", "error"}:
            return
        await asyncio.sleep(0.001)


async def one_case(
    ttft_s: float,
    per_delta_s: float,
    delta_count: int,
    bubble_count: int,
    synth_s: float,
) -> dict[str, float]:
    pin_scratch_root_or_force()
    from sora.application.conversation import ConversationStore
    from sora.cognition.commit import CognitiveCommitter
    from sora.cognition.emotion import AppraisalEmotionStore
    from sora.cognition.relationship import SelfRelationshipStore
    from sora.cognition.store import CognitionStore
    from sora.ports.voice import speak_or_decline, split_into_utterances
    from sora.runtime.runs import RunController
    from sora.store import apply_migrations, create_engine, dispose_engine

    tmp = Path(tempfile.mkdtemp(prefix="sora-first-audio-"))
    engine = await create_engine(tmp / "t.db")
    await apply_migrations(engine)
    try:
        store = ConversationStore(engine)
        model = StandInModel(
            ttft_s=ttft_s,
            per_delta_s=per_delta_s,
            delta_count=delta_count,
            bubble_count=bubble_count,
        )
        synthesizer = StandInSynthesizer(synth_s)
        first_delta: list[float] = []
        first_bubble: list[float] = []
        first_audio: list[float] = []
        last_audio: list[float] = []
        split_ms: list[float] = []
        segments: list[int] = []
        speak_tasks: list[asyncio.Task[None]] = []
        declined: list[str] = []

        async def speak_bubble(text: str) -> None:
            started = time.perf_counter()
            pieces = split_into_utterances(text)
            split_ms.append((time.perf_counter() - started) * 1000.0)
            segments.append(len(pieces))
            for index, piece in enumerate(pieces):
                result = await speak_or_decline(
                    synthesizer, text=piece, utterance_id=f"u{index}"
                )
                if not result.get("ok"):
                    declined.append(str(result.get("error")))
                    return
                now = time.perf_counter()
                if not first_audio:
                    first_audio.append(now)
                last_audio.append(now)

        async def emit(kind: str, payload: dict) -> None:
            if kind == "conversation.delta" and payload.get("done") is False:
                if not first_delta:
                    first_delta.append(time.perf_counter())
                return
            if kind != "conversation.message":
                return
            if payload.get("role") != "assistant":
                return
            if payload.get("status") != "complete":
                return
            text = str(payload.get("content") or "")
            if not text.strip():
                return
            if not first_bubble:
                first_bubble.append(time.perf_counter())
            speak_tasks.append(
                asyncio.get_running_loop().create_task(
                    speak_bubble(text), name="first-audio-speak"
                )
            )

        controller = RunController(
            store,
            model,
            emit=emit,
            cognition=CognitionStore(engine),
            emotion=AppraisalEmotionStore(engine),
            relationship=SelfRelationshipStore(engine),
            committer=CognitiveCommitter(engine),
            # 气泡之间的 1.2 s 停顿是产品选择（human pacing），不是链路延迟：
            # 留着它，量到的是节奏；关掉它，量到的才是从文本到音频的传递。
            burst_pause_s=0.0,
            burst_long_pause_s=0.0,
        )
        conversation_id = await store.create_conversation()
        start = time.perf_counter()
        result = await controller.send(conversation_id=conversation_id, text="你好")
        run_id = result["run_id"]
        await _wait_terminal(controller, store, run_id)
        # 文本侧结束的时刻：合成在气泡落定时就开始了，所以它早于音频。这个读数
        # 单独取，否则 gather 之后取到的是「最后一段音频」，与 all 重复。
        run_end = time.perf_counter()
        if speak_tasks:
            await asyncio.gather(*speak_tasks, return_exceptions=False)
        if declined:
            raise RuntimeError(f"stand-in synthesis declined: {declined[0]}")
        if not first_delta or not first_bubble or not first_audio:
            raise RuntimeError(
                "no delta, no bubble or no audio produced; the case measured nothing"
            )
        if model.stream_end_at is None:
            raise RuntimeError("the model stream never reported its end")
        return {
            "send_to_first_delta_ms": (first_delta[0] - start) * 1000.0,
            "first_delta_to_bubble_ms": (first_bubble[0] - first_delta[0]) * 1000.0,
            "bubble_to_first_audio_ms": (first_audio[0] - first_bubble[0]) * 1000.0,
            "send_to_first_audio_ms": (first_audio[0] - start) * 1000.0,
            "send_to_all_audio_ms": (max(last_audio) - start) * 1000.0,
            "send_to_run_end_ms": (run_end - start) * 1000.0,
            "split_ms_total": sum(split_ms),
            "segments": float(sum(segments)),
            "bubbles": float(len(speak_tasks)),
        }
    finally:
        await dispose_engine(engine)
        shutil.rmtree(tmp, ignore_errors=True)


async def streaming_case(
    *, ttft_s: float, per_delta_s: float, delta_count: int, bubble_count: int, synth_s: float
) -> dict[str, float]:
    """Same reply, but Core drives synthesis from the text stream (R1 path)."""

    pin_scratch_root_or_force()
    from sora.application.conversation import ConversationStore
    from sora.cognition.commit import CognitiveCommitter
    from sora.cognition.emotion import AppraisalEmotionStore
    from sora.cognition.relationship import SelfRelationshipStore
    from sora.cognition.store import CognitionStore
    from sora.runtime.runs import RunController
    from sora.store import apply_migrations, create_engine, dispose_engine

    tmp = Path(tempfile.mkdtemp(prefix="sora-first-audio-stream-"))
    engine = await create_engine(tmp / "t.db")
    await apply_migrations(engine)
    try:
        store = ConversationStore(engine)
        model = StandInModel(
            ttft_s=ttft_s,
            per_delta_s=per_delta_s,
            delta_count=delta_count,
            bubble_count=bubble_count,
        )
        synthesizer = StandInSynthesizer(synth_s)
        first_delta: list[float] = []
        first_bubble: list[float] = []
        audio_at: list[float] = []

        run_errors: list[str] = []

        async def emit(kind: str, payload: dict) -> None:
            if kind == "conversation.run_state" and payload.get("error"):
                run_errors.append(str(payload.get("error")))
                return
            if kind == "voice.audio" and payload.get("is_final"):
                audio_at.append(time.perf_counter())
                return
            if kind == "conversation.delta" and payload.get("done") is False:
                if not first_delta:
                    first_delta.append(time.perf_counter())
                return
            if kind != "conversation.message":
                return
            if payload.get("role") != "assistant" or payload.get("status") != "complete":
                return
            if str(payload.get("content") or "").strip() and not first_bubble:
                first_bubble.append(time.perf_counter())

        controller = RunController(
            store,
            model,
            emit=emit,
            cognition=CognitionStore(engine),
            emotion=AppraisalEmotionStore(engine),
            relationship=SelfRelationshipStore(engine),
            committer=CognitiveCommitter(engine),
            burst_pause_s=0.0,
            burst_long_pause_s=0.0,
            synthesizer=synthesizer,
        )
        conversation_id = await store.create_conversation()
        start = time.perf_counter()
        result = await controller.send(conversation_id=conversation_id, text="你好")
        run_id = result["run_id"]
        await _wait_terminal(controller, store, run_id)
        run_end = time.perf_counter()
        # 合成在回合结束之后自己走完。等的是「这一段回复该有的句子数」全部到齐：
        # 只等静默会在两段合成之间的空档里提前收工，帧数就少算了。
        expected = _reply_text(bubble_count).count("。")
        deadline = time.perf_counter() + 60.0
        while time.perf_counter() < deadline and len(audio_at) < expected:
            await asyncio.sleep(0.02)
        if not first_delta or not first_bubble or not audio_at:
            run = await store.get_run(run_id)
            raise RuntimeError(
                "streaming case produced no delta, bubble or audio; it measured nothing"
                f" (run status: {getattr(run, 'status', '?')},"
                f" error: {getattr(run, 'error', None)}, run errors: {run_errors})"
            )
        return {
            "send_to_first_delta_ms": (first_delta[0] - start) * 1000.0,
            "first_delta_to_bubble_ms": (first_bubble[0] - first_delta[0]) * 1000.0,
            "send_to_first_audio_ms": (audio_at[0] - start) * 1000.0,
            "first_bubble_to_first_audio_ms": (audio_at[0] - first_bubble[0]) * 1000.0,
            "send_to_all_audio_ms": (max(audio_at) - start) * 1000.0,
            "send_to_run_end_ms": (run_end - start) * 1000.0,
            "segments": float(len(audio_at)),
        }
    finally:
        await dispose_engine(engine)
        shutil.rmtree(tmp, ignore_errors=True)


async def cancel_case() -> dict[str, float]:
    pin_scratch_root_or_force()
    from sora.application.conversation import ConversationStore
    from sora.cognition.commit import CognitiveCommitter
    from sora.cognition.emotion import AppraisalEmotionStore
    from sora.cognition.relationship import SelfRelationshipStore
    from sora.cognition.store import CognitionStore
    from sora.runtime.runs import RunController
    from sora.store import apply_migrations, create_engine, dispose_engine

    tmp = Path(tempfile.mkdtemp(prefix="sora-first-audio-cancel-"))
    engine = await create_engine(tmp / "t.db")
    await apply_migrations(engine)
    try:
        store = ConversationStore(engine)
        model = StandInModel(
            ttft_s=0.05, per_delta_s=0.05, delta_count=400, bubble_count=1
        )
        first_delta: list[float] = []
        bubbles_after_cancel: list[float] = []
        cancelled_at: list[float] = []

        async def emit(kind: str, payload: dict) -> None:
            now = time.perf_counter()
            if kind == "conversation.delta" and payload.get("done") is False:
                if not first_delta:
                    first_delta.append(now)
                return
            if (
                kind == "conversation.message"
                and payload.get("role") == "assistant"
                and payload.get("status") == "complete"
                and cancelled_at
            ):
                bubbles_after_cancel.append(now)

        controller = RunController(
            store,
            model,
            emit=emit,
            cognition=CognitionStore(engine),
            emotion=AppraisalEmotionStore(engine),
            relationship=SelfRelationshipStore(engine),
            committer=CognitiveCommitter(engine),
            burst_pause_s=0.0,
            burst_long_pause_s=0.0,
        )
        conversation_id = await store.create_conversation()
        result = await controller.send(conversation_id=conversation_id, text="你好")
        run_id = result["run_id"]
        deadline = time.perf_counter() + 5.0
        while not first_delta and time.perf_counter() < deadline:
            await asyncio.sleep(0.001)
        if not first_delta:
            raise RuntimeError("the cancel case never saw a first delta")
        # 打点紧贴 cancel 调用：这个读数问的是「取消要多久」，窗口起点必须是
        # 取消发起的那一刻，不是首字到达的那一刻。
        cancelled_at.append(time.perf_counter())
        await controller.cancel(run_id)
        terminal_at = time.perf_counter()
        return {
            "cancel_call_to_terminal_ms": (terminal_at - cancelled_at[0]) * 1000.0,
            "bubbles_after_cancel": float(len(bubbles_after_cancel)),
        }
    finally:
        await dispose_engine(engine)
        shutil.rmtree(tmp, ignore_errors=True)


def _median(rows: list[dict[str, float]], key: str) -> float:
    return statistics.median(row[key] for row in rows)


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json-out", type=Path, help="optional metric report destination")
    args = parser.parse_args()
    # 控制台默认编码印不出这些中文标签；JSON 报告才是给机器读的那一份。
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    metric_cases: list[dict[str, object]] = []
    header = (
        f"{'case':<24} {'->delta':>9} {'->bubble':>9} {'->audio':>9} "
        f"{'->all':>9} {'split':>7} {'seg':>4}"
    )
    print(header)
    for case_id, label, ttft_s, per_delta_s, delta_count, bubble_count, synth_s in CASES:
        rows = [
            await one_case(ttft_s, per_delta_s, delta_count, bubble_count, synth_s)
            for _ in range(REPEATS)
        ]
        summary = {
            key: _median(rows, key)
            for key in (
                "send_to_first_delta_ms",
                "first_delta_to_bubble_ms",
                "bubble_to_first_audio_ms",
                "send_to_first_audio_ms",
                "send_to_all_audio_ms",
                "send_to_run_end_ms",
                "split_ms_total",
                "segments",
                "bubbles",
            )
        }
        print(
            f"{label:<24} {summary['send_to_first_delta_ms']:>8.1f}ms "
            f"{summary['first_delta_to_bubble_ms']:>8.1f}ms "
            f"{summary['bubble_to_first_audio_ms']:>8.1f}ms "
            f"{summary['send_to_first_audio_ms']:>8.1f}ms "
            f"{summary['split_ms_total']:>6.2f}ms "
            f"{summary['segments']:>4.0f}"
        )
        metric_cases.append({"id": case_id, "label": label, "samples": len(rows), **summary})

    print()
    print("Core-driven streaming (R1): same replies, synthesized as each sentence completes")
    stream_header = (
        f"{'case':<24} {'->delta':>9} {'->bubble':>9} {'send->audio':>12} "
        f"{'->all':>9} {'frames':>6}"
    )
    print(stream_header)
    streaming_cases: list[dict[str, object]] = []
    for case_id, label, ttft_s, per_delta_s, delta_count, bubble_count, synth_s in CASES:
        rows = [
            await streaming_case(
                ttft_s=ttft_s,
                per_delta_s=per_delta_s,
                delta_count=delta_count,
                bubble_count=bubble_count,
                synth_s=synth_s,
            )
            for _ in range(REPEATS)
        ]
        summary = {
            key: _median(rows, key)
            for key in (
                "send_to_first_delta_ms",
                "first_delta_to_bubble_ms",
                "send_to_first_audio_ms",
                "send_to_all_audio_ms",
                "send_to_run_end_ms",
                "segments",
            )
        }
        print(
            f"{label:<24} {summary['send_to_first_delta_ms']:>8.1f}ms "
            f"{summary['first_delta_to_bubble_ms']:>8.1f}ms "
            f"{summary['send_to_first_audio_ms']:>11.1f}ms "
            f"{summary['send_to_all_audio_ms']:>8.1f}ms "
            f"{summary['segments']:>6.0f}"
        )
        streaming_cases.append(
            {"id": f"stream-{case_id}", "label": label, "samples": len(rows), **summary}
        )

    print()
    print("->delta  = send() called until the first text delta reaches the shell")
    print("->bubble = that delta until the first assistant bubble is COMPLETE")
    print("->audio  = that bubble until the first synthesized segment is back")
    print("->all    = send() until every segment of the reply is back")
    print("split    = total time inside split_into_utterances")
    print("bubble pacing is disabled here (1.2 s pause is a product choice, not link latency)")

    cancel = await cancel_case()
    print()
    print(
        f"cancel: call->terminal {cancel['cancel_call_to_terminal_ms']:.1f}ms, "
        f"bubbles completed after cancel {cancel['bubbles_after_cancel']:.0f}"
    )

    if args.json_out is not None:
        report = build_performance_metric_report(
            "first-audio",
            {
                "repeats": REPEATS,
                "units": "milliseconds",
                "basis": "same-process offline stand-in wall clock",
                "synthesis_latency_source": (
                    "stand-in delays taken from the recorded MiMo readings in "
                    "core/scripts/mimo_tts_eval.py (1125 ms short, 3687 ms long)"
                ),
                "cases": metric_cases,
                "streaming_cases": streaming_cases,
                "cancel": cancel,
            },
        )
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"JSON {args.json_out.resolve()}")
    print("FIRST_AUDIO_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
