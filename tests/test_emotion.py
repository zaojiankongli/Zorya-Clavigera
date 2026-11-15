from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from sora.cognition.emotion import AppraisalEmotionStore, presentation_from_mood
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    applied = await apply_migrations(eng)
    assert "0009_appraisal_emotion" in applied
    yield eng
    await dispose_engine(eng)


async def test_user_affect_creates_appraisal_and_emotion(engine) -> None:
    em = AppraisalEmotionStore(engine)
    res = await em.record_user_affect_statement(content="我今天很开心", event_ref="m1")
    assert res is not None
    assert res["emotion"]["trigger_appraisal_id"] == res["appraisal_id"]
    assert res["emotion"]["valence"] > 0
    assert "joy" in res["emotion"]["labels"]
    mood = await em.current_mood()
    assert mood and mood["valence"] > 0


async def test_negative_affect_and_mood_decay(engine) -> None:
    em = AppraisalEmotionStore(engine)
    r1 = await em.record_user_affect_statement(content="我很生气", event_ref="m2")
    assert r1 is not None
    assert r1["emotion"]["valence"] < 0
    assert "anger" in r1["emotion"]["labels"]
    # subsequent mild positive pulls mood toward zero
    await em.update_mood(valence=0.0, arousal=0.2, alpha=0.5)
    m = await em.current_mood()
    assert m is not None
    assert abs(m["valence"]) < abs(r1["emotion"]["valence"])


async def test_tool_outcome_and_no_invent_without_words(engine) -> None:
    em = AppraisalEmotionStore(engine)
    ok = await em.record_tool_outcome(tool_name="save_note", ok=True)
    assert ok["emotion"]["valence"] > 0
    fail = await em.record_tool_outcome(tool_name="open_link", ok=False, error="denied")
    assert fail["emotion"]["valence"] < 0
    # no affect words -> no appraisal
    assert await em.record_user_affect_statement(content="今天星期三", event_ref="x") is None
    episodes = await em.recent_emotions(limit=10)
    assert all(e["trigger_appraisal_id"] for e in episodes)




async def test_repeating_the_same_affect_never_pushes_mood_past_one_event(engine) -> None:
    """规格 §7：反应有延续，但同一情绪不会被无限放大。"""

    em = AppraisalEmotionStore(engine)
    first = await em.record_user_affect_statement(content="我很生气", event_ref="m1")
    assert first is not None
    single_event = abs(first["emotion"]["valence"])

    for index in range(20):
        await em.record_user_affect_statement(content="我很生气", event_ref=f"m{index + 2}")
    repeated = await em.current_mood()
    assert repeated is not None
    # 心情向单次事件的方向收敛，永远不会比那一次更强。
    assert abs(repeated["valence"]) <= single_event + 1e-9
    # 拉回中性时立刻回落，而不是卡在情绪里。
    await em.update_mood(valence=0.0, arousal=0.0, alpha=1.0)
    settled = await em.current_mood()
    assert settled is not None and abs(settled["valence"]) < 1e-9


def test_presentation_mapping() -> None:
    assert presentation_from_mood({"valence": 0.6, "arousal": 0.3}) == "happy"
    assert presentation_from_mood({"valence": 0.6, "arousal": 0.9}) == "excited"
    assert presentation_from_mood({"valence": -0.5, "arousal": 0.3}) == "embarrassed"
    assert presentation_from_mood({"valence": -0.7, "arousal": 0.3}) == "sad"
    assert presentation_from_mood({"valence": -0.9, "arousal": 0.1}) == "sad"
    # 唤醒度高而愉悦度中性：觉得好笑、兴味被勾起来的那个区域。
    assert presentation_from_mood({"valence": 0.0, "arousal": 0.8}) == "amused"
    assert presentation_from_mood(None) is None
