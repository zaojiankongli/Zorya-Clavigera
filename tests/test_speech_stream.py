from __future__ import annotations

import asyncio
import base64
import shutil
import tempfile
from pathlib import Path

import pytest

from sora.ports.voice import (
    StreamingSentenceSplitter,
    split_into_utterances,
    stream_synthesis,
)
from sora.runtime.speech import SpeechPipeline


class FakeSynth:
    profile_id = "fake-tts"
    audio_encoding = "pcm_s16le"
    audio_sample_rate = 24000

    def __init__(self, *, delay_s: float = 0.0, fail_on: str = "") -> None:
        self.calls: list[str] = []
        self._delay_s = delay_s
        self._fail_on = fail_on

    async def synthesize(self, *, text: str) -> bytes:
        self.calls.append(text)
        if self._delay_s:
            await asyncio.sleep(self._delay_s)
        if self._fail_on and self._fail_on in text:
            raise RuntimeError("tts_down")
        return b"\x01\x02" * 8


class ChunkedSynth(FakeSynth):
    async def synthesize_stream(self, *, text: str, utterance_id: str):
        del utterance_id
        self.calls.append(text)
        yield b"\x01\x02" * 4
        yield b"\x03\x04" * 4


def _collector() -> tuple[list[tuple[str, dict]], object]:
    events: list[tuple[str, dict]] = []

    async def emit(kind: str, payload: dict) -> None:
        events.append((kind, payload))

    return events, emit


# --- splitter ---


def test_streaming_splitter_releases_the_first_sentence_before_the_rest() -> None:
    splitter = StreamingSentenceSplitter(min_len=6)
    assert splitter.feed("今天有点冷，我们") == []
    assert splitter.feed("出去走走吧。") == ["今天有点冷，我们出去走走吧。"]
    assert splitter.feed("后面这句") == []
    assert splitter.flush() == ["后面这句"]


def test_streaming_splitter_merges_a_very_short_clause_forward() -> None:
    splitter = StreamingSentenceSplitter(min_len=6)
    # 两个字的句子不单独成段：它跟下一句合起来够长了才放出去。
    assert splitter.feed("嗯。") == []
    assert splitter.feed("我在想一件事。") == ["嗯。我在想一件事。"]


def test_batch_split_merges_more_than_the_streaming_rule() -> None:
    """Two rules, one punctuation table: batch merges for cost, streaming for latency."""

    text = "好的。我在这呢！今天想做什么？"
    splitter = StreamingSentenceSplitter(max_len=80)
    streamed = splitter.feed(text) + splitter.flush()
    batched = split_into_utterances(text)
    assert "".join(batched) == text
    assert "".join(streamed) == text
    assert len(batched) < len(streamed)


def test_batch_split_keeps_long_text_whole_in_its_sum() -> None:
    long_text = "这是一个非常长的句子没有标点" * 20 + "。短句。"
    pieces = split_into_utterances(long_text, max_len=80)
    assert len(pieces) >= 2
    assert "".join(pieces) == long_text


def test_splitter_rejects_impossible_bounds() -> None:
    with pytest.raises(ValueError):
        StreamingSentenceSplitter(max_len=0)
    with pytest.raises(ValueError):
        StreamingSentenceSplitter(min_len=-1)
    with pytest.raises(ValueError):
        StreamingSentenceSplitter(max_len=10, min_len=11)


# --- frames ---


@pytest.mark.asyncio
async def test_stream_synthesis_wraps_a_whole_utterance_adapter() -> None:
    frames = [
        frame
        async for frame in stream_synthesis(
            FakeSynth(), text="一句话。", utterance_id="u1"
        )
    ]
    assert len(frames) == 1
    assert frames[0].is_final is True
    assert frames[0].sequence == 0
    assert frames[0].sample_rate == 24000
    assert frames[0].pcm == b"\x01\x02" * 8


@pytest.mark.asyncio
async def test_stream_synthesis_uses_the_streaming_interface_when_present() -> None:
    frames = [
        frame
        async for frame in stream_synthesis(
            ChunkedSynth(), text="一句话。", utterance_id="u1"
        )
    ]
    assert [frame.sequence for frame in frames] == [0, 1]
    assert [frame.is_final for frame in frames] == [False, True]


# --- pipeline ---


@pytest.mark.asyncio
async def test_pipeline_emits_one_frame_per_sentence_in_order() -> None:
    events, emit = _collector()
    synth = FakeSynth()
    pipeline = SpeechPipeline(synth, emit, min_len=6)
    pipeline.start(run_id="r1", conversation_id="c1")
    await pipeline.feed("第一句已经够长了。", message_id="m1")
    await pipeline.feed("第二句也够长了。", message_id="m1")
    pipeline.close()
    await pipeline.wait()

    audio = [payload for kind, payload in events if kind == "voice.audio"]
    assert [payload["sequence"] for payload in audio] == [0, 1]
    assert [base64.b64decode(payload["audio_base64"]) for payload in audio] == [
        b"\x01\x02" * 8,
        b"\x01\x02" * 8,
    ]
    assert all(payload["is_final"] for payload in audio)
    assert all(payload["run_id"] == "r1" for payload in audio)
    assert all(payload["message_id"] == "m1" for payload in audio)
    assert synth.calls == ["第一句已经够长了。", "第二句也够长了。"]


@pytest.mark.asyncio
async def test_pipeline_releases_a_buffered_clause_on_flush() -> None:
    events, emit = _collector()
    pipeline = SpeechPipeline(FakeSynth(), emit, min_len=12)
    pipeline.start(run_id="r1", conversation_id="c1")
    await pipeline.feed("嗯。", message_id="m1")
    assert [payload for kind, payload in events if kind == "voice.audio"] == []
    await pipeline.flush(message_id="m1")
    pipeline.close()
    await pipeline.wait()
    audio = [payload for kind, payload in events if kind == "voice.audio"]
    assert len(audio) == 1
    assert audio[0]["sequence"] == 0


@pytest.mark.asyncio
async def test_pipeline_cancel_drops_queued_sentences() -> None:
    events, emit = _collector()
    synth = FakeSynth(delay_s=0.05)
    pipeline = SpeechPipeline(synth, emit, min_len=4)
    pipeline.start(run_id="r1", conversation_id="c1")
    await pipeline.feed("第一句。", message_id="m1")
    await pipeline.feed("第二句。", message_id="m1")
    await asyncio.sleep(0)
    pipeline.cancel()
    await asyncio.sleep(0.2)
    audio = [payload for kind, payload in events if kind == "voice.audio"]
    assert len(audio) <= 1


@pytest.mark.asyncio
async def test_pipeline_survives_a_dead_synthesizer() -> None:
    events, emit = _collector()
    pipeline = SpeechPipeline(FakeSynth(fail_on="坏"), emit, min_len=4)
    pipeline.start(run_id="r1", conversation_id="c1")
    await pipeline.feed("这一句是坏的。", message_id="m1")
    await pipeline.feed("这一句是好的。", message_id="m1")
    pipeline.close()
    await pipeline.wait()

    audio = [payload for kind, payload in events if kind == "voice.audio"]
    assert len(audio) == 1
    assert "tts_down" in (pipeline.failure or "")
    assert pipeline.synthesized == 1


@pytest.mark.asyncio
async def test_pipeline_refuses_to_start_twice() -> None:
    _events, emit = _collector()
    pipeline = SpeechPipeline(FakeSynth(), emit, min_len=4)
    pipeline.start(run_id="r1", conversation_id="c1")
    with pytest.raises(RuntimeError):
        pipeline.start(run_id="r2", conversation_id="c1")
    pipeline.cancel()


@pytest.mark.asyncio
async def test_pipeline_ignores_text_after_close() -> None:
    events, emit = _collector()
    pipeline = SpeechPipeline(FakeSynth(), emit, min_len=4)
    pipeline.start(run_id="r1", conversation_id="c1")
    pipeline.close()
    await pipeline.feed("关掉之后不该再开口。", message_id="m1")
    await pipeline.wait()
    assert [payload for kind, payload in events if kind == "voice.audio"] == []


# --- runtime: one real turn through the pipeline ---


class TurnModel:
    profile_id = "speech-stream-test"
    supports_tools = False

    async def stream(self, *, system, history, user_text, tools=None):  # noqa: ANN001
        from sora.ports.model import ModelChunk

        yield ModelChunk(text="第一句已经够长了。", done=False)
        yield ModelChunk(text="第二句也够长了。", done=True)


@pytest.mark.asyncio
async def test_a_turn_speaks_before_the_bubble_closes() -> None:
    from sora.application.conversation import ConversationStore
    from sora.cognition.commit import CognitiveCommitter
    from sora.cognition.emotion import AppraisalEmotionStore
    from sora.cognition.relationship import SelfRelationshipStore
    from sora.cognition.store import CognitionStore
    from sora.runtime.runs import RunController
    from sora.store import apply_migrations, create_engine, dispose_engine

    tmp = Path(tempfile.mkdtemp(prefix="sora-speech-stream-"))
    engine = await create_engine(tmp / "t.db")
    await apply_migrations(engine)
    try:
        store = ConversationStore(engine)
        events: list[tuple[str, dict]] = []

        async def emit(kind: str, payload: dict) -> None:
            events.append((kind, payload))

        synth = FakeSynth()
        controller = RunController(
            store,
            TurnModel(),
            emit=emit,
            cognition=CognitionStore(engine),
            emotion=AppraisalEmotionStore(engine),
            relationship=SelfRelationshipStore(engine),
            committer=CognitiveCommitter(engine),
            burst_pause_s=0.0,
            burst_long_pause_s=0.0,
            synthesizer=synth,
        )
        conversation_id = await store.create_conversation()
        result = await controller.send(conversation_id=conversation_id, text="你好")
        run_id = result["run_id"]
        for _ in range(400):
            run = await store.get_run(run_id)
            if run is not None and run.status in {"complete", "cancelled", "error"}:
                break
            await asyncio.sleep(0.01)
        for _ in range(400):
            if [p for k, p in events if k == "voice.audio"]:
                break
            await asyncio.sleep(0.01)
        audio = [p for k, p in events if k == "voice.audio"]
        assert audio, "a configured synthesizer must produce voice.audio frames"
        assert audio[0]["sequence"] == 0
        terminal = [p for k, p in events if k == "conversation.delta" and p.get("done")]
        assert terminal and terminal[0].get("speech") == "core"
    finally:
        await dispose_engine(engine)
        shutil.rmtree(tmp, ignore_errors=True)


@pytest.mark.asyncio
async def test_a_text_only_surface_never_synthesizes() -> None:
    """桥接通道只送文字：同一个合成器在 speak=False 的回合上不该被调用。

    负对照是上面那条测试：默认的版面（桌面壳）确实发出了 voice.audio。
    这里少的唯一一件事就是 speak=False。
    """

    from sora.application.conversation import ConversationStore
    from sora.cognition.commit import CognitiveCommitter
    from sora.cognition.emotion import AppraisalEmotionStore
    from sora.cognition.relationship import SelfRelationshipStore
    from sora.cognition.store import CognitionStore
    from sora.runtime.runs import RunController
    from sora.store import apply_migrations, create_engine, dispose_engine

    tmp = Path(tempfile.mkdtemp(prefix="sora-speech-stream-"))
    engine = await create_engine(tmp / "t.db")
    await apply_migrations(engine)
    try:
        store = ConversationStore(engine)
        events: list[tuple[str, dict]] = []

        async def emit(kind: str, payload: dict) -> None:
            events.append((kind, payload))

        synth = FakeSynth()
        controller = RunController(
            store,
            TurnModel(),
            emit=emit,
            cognition=CognitionStore(engine),
            emotion=AppraisalEmotionStore(engine),
            relationship=SelfRelationshipStore(engine),
            committer=CognitiveCommitter(engine),
            burst_pause_s=0.0,
            burst_long_pause_s=0.0,
            synthesizer=synth,
        )
        conversation_id = await store.create_conversation()
        result = await controller.send(conversation_id=conversation_id, text="你好", speak=False)
        run_id = result["run_id"]
        for _ in range(400):
            run = await store.get_run(run_id)
            if run is not None and run.status in {"complete", "cancelled", "error"}:
                break
            await asyncio.sleep(0.01)
        assert [p for k, p in events if k == "voice.audio"] == []
        assert synth.calls == []
        terminal = [p for k, p in events if k == "conversation.delta" and p.get("done")]
        assert terminal and terminal[0].get("speech") != "core"
    finally:
        await dispose_engine(engine)
        shutil.rmtree(tmp, ignore_errors=True)
