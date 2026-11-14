# G2：链式语音的有界并发合成。

# 串行合成时一条九句的回复要九次往返，「整段说完」的时刻被拉长。并发之后首句仍然
# 最早出声，后面的句子在上游合成。这里钉两件事：并发真的发生，且帧仍然按句子顺序
# 发出（壳侧不需要重排）。

from __future__ import annotations

import asyncio

import pytest

from sora.runtime.speech import SpeechPipeline


class SlowSynth:
    """记录同时在飞的峰值；每句睡一小会儿再返回。"""

    profile_id = "slow-tts"
    audio_encoding = "pcm_s16le"
    audio_sample_rate = 24000

    def __init__(self, *, delay_s: float = 0.02) -> None:
        self._delay_s = delay_s
        self.running = 0
        self.peak = 0
        self.calls: list[str] = []

    async def synthesize(self, *, text: str) -> bytes:
        self.calls.append(text)
        self.running += 1
        self.peak = max(self.peak, self.running)
        try:
            await asyncio.sleep(self._delay_s)
        finally:
            self.running -= 1
        return b"\x01\x02" * 4


class FailingSynth:
    profile_id = "failing-tts"
    audio_encoding = "pcm_s16le"
    audio_sample_rate = 24000

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def synthesize(self, *, text: str) -> bytes:
        self.calls.append(text)
        if "坏" in text:
            raise RuntimeError("tts_down")
        return b"\x01\x02" * 4


def _collector() -> tuple[list[tuple[str, dict]], object]:
    events: list[tuple[str, dict]] = []

    async def emit(kind: str, payload: dict) -> None:
        events.append((kind, payload))

    return events, emit


async def _run(pipeline: SpeechPipeline, sentences: list[str], emit: object) -> None:
    del emit
    pipeline.start(run_id="run-c", conversation_id="conv-c")
    for sentence in sentences:
        await pipeline.feed(sentence, message_id="msg-00000001")
    pipeline.close()
    await pipeline.wait()


def test_the_default_window_is_bounded() -> None:
    pipeline = SpeechPipeline(object(), lambda *a: None)
    assert pipeline._max_inflight == 3


def test_a_non_positive_window_is_refused() -> None:
    with pytest.raises(ValueError, match="max_inflight must be positive"):
        SpeechPipeline(object(), lambda *a: None, max_inflight=0)
    with pytest.raises(ValueError, match="max_inflight must be an integer"):
        SpeechPipeline(object(), lambda *a: None, max_inflight=True)


async def test_sentences_are_synthesized_concurrently() -> None:
    synth = SlowSynth()
    _events, emit = _collector()
    pipeline = SpeechPipeline(synth, emit, min_len=1, max_inflight=3)
    await _run(pipeline, ["第一句够长了。", "第二句够长了。", "第三句够长了。"], emit)

    # 串行实现的峰值恒为 1；并发窗口为 3 时峰值至少到 2。
    assert synth.peak >= 2, synth.peak
    assert synth.peak <= 3, synth.peak


async def test_frames_still_leave_in_sentence_order() -> None:
    synth = SlowSynth(delay_s=0.01)
    events, emit = _collector()
    pipeline = SpeechPipeline(synth, emit, min_len=1, max_inflight=3)
    sentences = [f"第{index}句够长了。" for index in range(5)]
    await _run(pipeline, sentences, emit)

    audio = [payload for kind, payload in events if kind == "voice.audio"]
    # 发帧序号从 0 起逐个递增：壳按到达顺序 append 就能播。
    assert [payload["sequence"] for payload in audio] == list(range(len(audio)))
    # 句子的合成序号也按喂入顺序发出，即便它们的合成完成顺序可能是乱的。
    dispatched = [int(payload["utterance_id"].rsplit("-", 1)[1]) for payload in audio]
    assert dispatched == list(range(len(dispatched)))


async def test_one_failing_sentence_does_not_stop_the_rest() -> None:
    synth = FailingSynth()
    events, emit = _collector()
    pipeline = SpeechPipeline(synth, emit, min_len=1, max_inflight=2)
    await _run(pipeline, ["第一句够长了。", "这一句是坏的。", "第三句够长了。"], emit)

    audio = [payload for kind, payload in events if kind == "voice.audio"]
    assert len(audio) == 2
    assert "tts_down" in (pipeline.failure or "")


async def test_cancel_takes_the_in_flight_synthesis_with_it() -> None:
    synth = SlowSynth(delay_s=0.2)
    _events, emit = _collector()
    pipeline = SpeechPipeline(synth, emit, min_len=1, max_inflight=3)
    pipeline.start(run_id="run-x", conversation_id="conv-x")
    for index in range(3):
        await pipeline.feed(f"第{index}句够长了。", message_id="msg-00000001")
    await asyncio.sleep(0.01)
    pipeline.cancel()
    await pipeline.wait()

    # 取消之后不留悬空任务：再等一轮事件循环，没有任何补偿性发帧。
    await asyncio.sleep(0.05)
    assert pipeline._inflight == set()
    assert synth.running == 0
