"""规格 §2.1：情绪由事件的意义驱动，不是每轮随机更换标签；事件要有来源。"""

from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from sora.cognition.emotion import AppraisalEmotionStore
from sora.store import apply_migrations, create_engine, dispose_engine

REPO = Path(__file__).resolve().parents[1]
EMOTION_SOURCE = REPO / "core" / "src" / "sora" / "cognition" / "emotion.py"


@pytest_asyncio.fixture
async def em(tmp_path: Path):
    engine = await create_engine(tmp_path / "emotion-drive.db")
    await apply_migrations(engine)
    yield AppraisalEmotionStore(engine)
    await dispose_engine(engine)


def test_the_emotion_module_does_not_roll_dice() -> None:
    """同一句话得到同一种情绪：随机标签就是「每轮换一个心情」。"""

    source = EMOTION_SOURCE.read_text(encoding="utf-8")
    for word in ("import random", "random.", "choice(", "shuffle("):
        assert word not in source, f"情绪层出现了随机来源：{word!r}"


async def test_the_same_kind_of_event_produces_the_same_emotion(em) -> None:
    """同一类事件给出同一组标签与同一强度，句子长短不参与决定。"""

    first = await em.record_user_affect_statement(content="我很开心", event_ref="m1")
    second = await em.record_user_affect_statement(
        content="我今天真的很开心啊", event_ref="m2"
    )
    assert first is not None and second is not None
    assert first["emotion"]["labels"] == second["emotion"]["labels"]
    assert first["emotion"]["valence"] == second["emotion"]["valence"]


async def test_every_emotion_points_at_the_appraisal_that_caused_it(em) -> None:
    """没有触发来源的情绪无法回答「为什么会这样」。"""

    result = await em.record_user_affect_statement(content="我很生气", event_ref="m3")
    assert result is not None
    assert result["emotion"]["trigger_appraisal_id"] == result["appraisal_id"]

    episodes = await em.recent_emotions(limit=10)
    assert episodes
    assert all(episode["trigger_appraisal_id"] for episode in episodes)


async def test_a_line_without_affect_words_makes_no_emotion(em) -> None:
    assert await em.record_user_affect_statement(content="今天星期三", event_ref="m4") is None
