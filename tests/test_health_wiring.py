# 健康看板接线：模型 / 索引 / 语音 / 网关四个部件真实上报。
#
# HealthBoard 此前只有 runtime 一个部件在报表（生活 pump 心跳），
# 其余四个名字已经声明，但它们失败的地方全部是
# `except Exception: pass` —— 从外面看和一个健康的部件一模一样。
# 这些测试打真实路径，不碰看板内部实现。

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest_asyncio

from sora.application.conversation import ConversationStore
from sora.cognition.indexing import EmbeddingIndexStore
from sora.health import (
    FAILURES_BEFORE_FAILING,
    STATE_DEGRADED,
    STATE_FAILING,
    STATE_OK,
    HealthBoard,
)
from sora.ipc.handlers.voice import voice_speak, voice_transcribe
from sora.ipc.server import CoreContext
from sora.ports.model import ModelChunk, ModelProviderError
from sora.protocol import Envelope
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


def _board() -> HealthBoard:
    return HealthBoard(now=lambda: datetime(2026, 11, 3, 9, 0, tzinfo=UTC))


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    db = await create_engine(tmp_path / "health.db")
    await apply_migrations(db)
    yield db
    await dispose_engine(db)


@pytest_asyncio.fixture
async def store(engine):
    cs = ConversationStore(engine)
    await cs.ensure_schema()
    return cs


class _BrokenModel:
    """Provider down: the stream raises before any text arrives."""

    profile_id = "broken-provider"

    async def stream(self, **_kwargs):
        raise ModelProviderError("timeout")
        yield ModelChunk(text="", done=True)  # pragma: no cover - unreachable


async def test_a_failing_model_turn_shows_as_degraded_then_failing(store) -> None:
    board = _board()
    out: list[tuple[str, dict]] = []

    async def emit(type_: str, payload: dict) -> None:
        out.append((type_, payload))

    runs = RunController(store, _BrokenModel(), emit=emit, health=board)
    for _ in range(FAILURES_BEFORE_FAILING):
        started = await runs.send(conversation_id=None, text="你在吗")
        await runs._active[started["run_id"]].task

    assert board.state_of("models") == STATE_FAILING
    snapshot = board.snapshot()
    assert "models" in snapshot["failing"]
    assert "timeout" in snapshot["failing"]["models"]["last_error"]
    # The turn still failed honestly: the run ended in error, not silently.
    assert any(
        payload.get("status") == "error" for t, payload in out if t == "conversation.run_state"
    )


async def test_a_successful_turn_clears_the_model_streak(store) -> None:
    from sora.ports.model import OfflineModel

    board = _board()
    board.report_failure("models", "timeout")
    board.report_failure("models", "timeout")
    assert board.state_of("models") == STATE_DEGRADED

    async def emit(_type: str, _payload: dict) -> None:
        return None

    runs = RunController(store, OfflineModel(), emit=emit, health=board)
    started = await runs.send(conversation_id=None, text="你好")
    await runs._active[started["run_id"]].task
    assert board.state_of("models") == STATE_OK


async def test_a_cancelled_turn_is_not_a_broken_model(store) -> None:
    """用户按下停止不是模型故障：取消不进看板。"""

    class _SlowModel:
        profile_id = "slow"

        async def stream(self, **_kwargs):
            yield ModelChunk(text="慢慢说", done=False)
            await asyncio.sleep(5)
            yield ModelChunk(text="", done=True)

    board = _board()
    out: list[tuple[str, dict]] = []

    async def emit(type_: str, payload: dict) -> None:
        out.append((type_, payload))

    runs = RunController(store, _SlowModel(), emit=emit, health=board)
    started = await runs.send(conversation_id=None, text="说点什么")
    await asyncio.sleep(0.05)
    # cancel() 自己会 await 那个任务并清理 _active 条目。
    assert await runs.cancel(started["run_id"]) is True
    assert board.state_of("models") == STATE_OK


async def test_a_failed_index_catch_up_reaches_the_board(engine) -> None:
    class _BrokenIndexer(EmbeddingIndexStore):
        async def catch_up(self, space_id: str = "assertions-v1"):
            raise RuntimeError("vector store offline")

    board = _board()
    indexer = _BrokenIndexer(engine)

    async def emit(_type: str, _payload: dict) -> None:
        return None

    from sora.ports.model import OfflineModel

    runs = RunController(
        ConversationStore(engine), OfflineModel(), emit=emit, indexing=indexer, health=board
    )
    await runs._index_assertions([])
    assert board.state_of("indexing") == STATE_DEGRADED
    assert "vector store offline" in board.snapshot()["degraded"]["indexing"]["last_error"]


async def test_a_silent_index_is_reported_healthy(engine) -> None:
    board = _board()
    board.report_failure("indexing", "old failure")

    async def emit(_type: str, _payload: dict) -> None:
        return None

    from sora.ports.model import OfflineModel

    runs = RunController(
        ConversationStore(engine),
        OfflineModel(),
        emit=emit,
        indexing=EmbeddingIndexStore(engine),
        health=board,
    )
    await runs._index_assertions([])
    assert board.state_of("indexing") == STATE_OK


class _BrokenSynthesizer:
    profile_id = "mimo-tts-template"

    async def synthesize(self, *, text: str) -> bytes:
        raise RuntimeError("tts_gateway_error 503")


class _BrokenRecognizer:
    profile_id = "broken-asr"

    async def transcribe(self, *, audio: bytes) -> str:
        raise RuntimeError("asr_timeout")


async def test_tts_failure_reaches_the_board() -> None:
    board = _board()

    async def healthy() -> bool:
        return True

    ctx = CoreContext(
        token="t",
        data_dir=".",
        health_fn=healthy,
        synthesizer=_BrokenSynthesizer(),
        voice_profile="mimo-tts-template",
        voice_profiles=[],
        health=board,
    )
    await voice_speak(ctx, Envelope(type="voice.speak", payload={"text": "你好"}))
    assert board.state_of("voice") == STATE_DEGRADED
    assert "tts_gateway_error" in board.snapshot()["degraded"]["voice"]["last_error"]


async def test_disabled_voice_is_configuration_not_a_failure() -> None:
    from sora.ports.voice import DisabledSynthesizer

    board = _board()

    async def healthy() -> bool:
        return True

    ctx = CoreContext(
        token="t",
        data_dir=".",
        health_fn=healthy,
        synthesizer=DisabledSynthesizer(),
        voice_profile="disabled",
        voice_profiles=[],
        health=board,
    )
    await voice_speak(ctx, Envelope(type="voice.speak", payload={"text": "你好"}))
    assert board.state_of("voice") == STATE_OK, "未配置语音不是部件故障"


async def test_asr_failure_reaches_the_board() -> None:
    import base64

    board = _board()

    async def healthy() -> bool:
        return True

    ctx = CoreContext(
        token="t",
        data_dir=".",
        health_fn=healthy,
        recognizer=_BrokenRecognizer(),
        health=board,
    )
    await voice_transcribe(
        ctx,
        Envelope(
            type="voice.transcribe",
            payload={"audio_base64": base64.b64encode(b"clip").decode("ascii")},
        ),
    )
    assert board.state_of("voice") == STATE_DEGRADED
