"""她的情绪要进到话里（审计 G-01）。

Design source: docs/persona/system-prompt.md 的【你现在的状态】：
「情绪：{{emotion_label}}（愉悦 {{p}} / 兴奋 {{a}} / 掌控 {{d}}）」。
数据早就在：mood_state 的 valence/arousal 已经喂了 TTS 的语气和 IPC 的
emotion.get，只有「她说的话」没有它——而 committer.snapshot 自己的框却写着
「下方记忆、关系、情绪与关怀附件均来自同一已提交状态」。

本文件钉住：

- **情绪线在、而且排在事实之下**（priority < 70、可选、可丢）；
- **普通的一天什么都不加**（安静纪律：中性不带一行）；
- **过期的情绪不是「现在」**（mood_state 没有衰减路径，12 小时后不再说）；
- **坏行只说不知道**（读不出来就不说，不猜）；
- **真回合里到得了话里**（种一个强情绪，捕获的 system prompt 里有那一行；
  换成中性日，那一行就不在）；
- **词表覆盖所有非中性的带**，且不声称身体或诊状态。

Nothing here runs a Provider.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio

from sora.application.conversation import ConversationStore
from sora.cognition.emotion import AppraisalEmotionStore
from sora.ports.model import ModelChunk
from sora.presence.mood_vocab import (
    MOOD_FRAME,
    MOOD_LINES,
    is_fresh,
    mood_line,
)
from sora.runtime.contributors import mood
from sora.runtime.prompt import (
    DEFAULT_PROMPT_ASSEMBLY_REGISTRY,
    MEMORY_FACT_PRIORITY,
)
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


class _Emotion:
    """A tiny stand-in: one canned mood view, or one failure."""

    def __init__(self, view: object) -> None:
        self._view = view

    async def current_mood(self):  # type: ignore[no-untyped-def]
        if isinstance(self._view, Exception):
            raise self._view
        return self._view


def _view(valence: float, arousal: float, *, hours_ago: float = 0.0) -> dict:
    return {
        "valence": valence,
        "arousal": arousal,
        "updated_at": (
            datetime.now(UTC) - timedelta(hours=hours_ago)
        ).isoformat(),
    }


def test_the_mood_line_is_below_the_facts_and_droppable() -> None:
    """**情绪线在**，**而且排在用户事实之下**（主观的不能压在事实上）。"""

    spec = next(
        (
            item
            for item in DEFAULT_PROMPT_ASSEMBLY_REGISTRY.specs
            if item.id == "persona.mood"
        ),
        None,
    )
    assert spec is not None, "the mood contributor is not registered"
    assert spec.required is False
    assert spec.priority == 44
    assert spec.priority < MEMORY_FACT_PRIORITY
    assert spec.stability == "volatile"
    assert spec.section == "persona"


def test_an_ordinary_day_says_nothing() -> None:
    """**安静纪律**：中性的一天不带一行（否则每轮都在花预算说「正常」）。"""

    for valence, arousal in ((0.0, 0.4), (0.1, 0.2), (0.2, 0.5), (-0.2, 0.45), (0.0, 0.0)):
        assert mood_line(valence, arousal) is None, (valence, arousal)


def test_every_non_neutral_band_has_words() -> None:
    """**词表覆盖所有非中性的带**，而且不声称身体或诊状态。"""

    bands = ("high", "mid", "low")
    quiet = {("mid", "mid"), ("mid", "low")}
    for valence in bands:
        for arousal in bands:
            if (valence, arousal) in quiet:
                assert (valence, arousal) not in MOOD_LINES
            else:
                assert (valence, arousal) in MOOD_LINES, (valence, arousal)
    joined = "\n".join(MOOD_LINES.values())
    for fenced in ("身体", "生病", "发烧", "失眠", "抑郁", "诊断", "累", "困", "饿"):
        assert fenced not in joined, f"mood vocabulary claims a bodily state: {fenced}"


def test_stale_or_broken_stamps_are_not_now() -> None:
    """**过期不是现在**：读不出来的时间戳同样保持安静。"""

    now = datetime(2026, 10, 22, 12, 0, tzinfo=UTC)
    assert is_fresh(now.isoformat(), now=now) is True
    assert is_fresh((now - timedelta(hours=13)).isoformat(), now=now) is False
    assert is_fresh((now - timedelta(minutes=5)).isoformat(), now=now) is True
    # A naive stamp is read as UTC: the writer uses aware ISO, but an old or
    # hand-edited row may not.
    assert is_fresh(now.replace(tzinfo=None).isoformat(), now=now) is True
    assert is_fresh("not-a-date", now=now) is False
    assert is_fresh(None, now=now) is False


async def test_the_contributor_speaks_only_with_a_fresh_strong_mood() -> None:
    """**只有新鲜、且不中性的情绪才说**；坏行与读失败都说不知道。"""

    strong = await mood(_Emotion(_view(0.6, 0.8)), "")
    assert strong is not None
    assert MOOD_FRAME in strong
    assert "愉悦 +0.60" in strong
    assert "兴奋 +0.80" in strong

    assert await mood(_Emotion(_view(0.0, 0.4)), "") is None, "an ordinary day spoke"
    assert await mood(_Emotion(_view(0.6, 0.8, hours_ago=20)), "") is None, (
        "a stale mood was reported as now"
    )
    assert await mood(_Emotion({"valence": "nonsense"}), "") is None
    assert await mood(_Emotion(RuntimeError("store down")), "") is None
    assert await mood(None, "") is None


class _CapturingModel:
    profile_id = "configured-test-model"
    supports_tools = False

    def __init__(self) -> None:
        self.systems: list[str] = []

    async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
        self.systems.append(str(kwargs["system"]))
        yield ModelChunk(text="收到。", done=True)


@pytest_asyncio.fixture
async def runtime_rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "mood.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    emotion = AppraisalEmotionStore(engine)
    model = _CapturingModel()
    events: list[tuple[str, dict]] = []

    async def emit(kind: str, payload: dict) -> None:
        events.append((kind, payload))

    runs = RunController(store, model, emit, emotion=emotion)
    yield runs, model, emotion
    await dispose_engine(engine)


async def _one_turn(runs: RunController, model: _CapturingModel) -> str:
    started = await runs.send(conversation_id=None, text="今天怎么样？")
    active = runs._active.get(started["run_id"])
    if active is not None:
        await asyncio.wait_for(active.task, timeout=10)
    return model.systems[-1] if model.systems else ""


async def test_the_mood_reaches_her_words_in_a_real_turn(runtime_rig) -> None:
    """**真回合**：种一个强情绪 → 捕获的 system prompt 里有那一行；中性日没有。"""

    runs, model, emotion = runtime_rig
    await emotion.update_mood(valence=0.6, arousal=0.8)
    system = await _one_turn(runs, model)
    assert MOOD_FRAME in system, "the seeded mood never reached the prompt"
    assert "愉悦 +0.60" in system

    # Force an ordinary day (alpha=1.0 replaces the EMA instead of blending).
    await emotion.update_mood(valence=0.0, arousal=0.4, alpha=1.0)
    system = await _one_turn(runs, model)
    assert MOOD_FRAME not in system, "an ordinary day still carried a mood line"
