"""主动性的上限会随关系阶段变（character.md 的「主动性」列；审计 G-03 收尾）。

Design source: docs/persona/character.md 的阶段表——
**陌生 极少主动 / 熟悉 一天 1–2 次 / 好友 一天 3–5 次 / 亲密 更高频**。
引擎此前是**全阶段同一个日上限 5**（语料的成本政策），于是刚认识的人和
很亲近的人**主动频率一样**。

这里有两份声明在打架，必须有一份赢：成本政策说「一天 5 条」（**预算**），
阶段表说「更高频」（**关系**）。**预算当硬上限赢**——阶段只能**往下压**，
**永不越过标尺 5 条/天**。这样成本承诺仍然是真的，而「不熟」会表现为「话更少」。

本文件钉住：

- **四档各有上限**、顺序与标尺一致、**任何一档都不越过 5**；
- **未知阶段退回标尺上限**（不发明一个更小的数）；
- **挑选器在阶段上限处停下**；
- **真的说话时**：朋友一天 2 条、第 3 条被挡；挚友可以到 4 条。

Nothing here runs a Provider.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore
from sora.application.initiative_speaker import InitiativeSpeaker
from sora.cognition.relationship import SelfRelationshipStore
from sora.persona.initiatives import (
    DAILY_INITIATIVE_CAP,
    STAGE_DAILY_CAP,
    daily_cap_for_stage,
    pick_initiative,
)
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine


def local_at(hour: int, minute: int = 0) -> datetime:
    """The UTC instant whose LOCAL clock reads 2026-10-22 hour:minute."""

    return datetime(2026, 10, 22, hour, minute).astimezone(UTC)


def test_the_stage_table_matches_the_ruler() -> None:
    """**四档、顺序对、都不越过标尺的 5 条/天**。"""

    assert set(STAGE_DAILY_CAP) == {"新识", "朋友", "挚友", "默契"}
    assert (
        STAGE_DAILY_CAP["新识"]
        < STAGE_DAILY_CAP["朋友"]
        < STAGE_DAILY_CAP["挚友"]
        <= STAGE_DAILY_CAP["默契"]
    )
    for stage, cap in STAGE_DAILY_CAP.items():
        assert cap <= DAILY_INITIATIVE_CAP, stage
        assert daily_cap_for_stage(stage) == cap
    # An unknown stage is not a reason to invent a smaller allowance.
    assert daily_cap_for_stage("陌生人") == DAILY_INITIATIVE_CAP


def test_the_picker_stops_at_the_stage_cap() -> None:
    """**挑选器在阶段上限处停下**（同一小时、同一天）。"""

    assert (
        pick_initiative(
            "app.launch",
            "朋友",
            used_today=1,
            current_hour=9,
            daily_cap=daily_cap_for_stage("朋友"),
        )
        is not None
    )
    assert (
        pick_initiative(
            "app.launch",
            "朋友",
            used_today=2,
            current_hour=9,
            daily_cap=daily_cap_for_stage("朋友"),
        )
        is None
    )


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "stage-cap.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    relationship = SelfRelationshipStore(engine)
    await relationship.ensure_row()
    clock = FakeClock(local_at(9, 0))
    speaker = InitiativeSpeaker(conversations, relationship, engine, clock=clock)
    yield speaker, conversations, engine, clock
    await dispose_engine(engine)


async def _set_relationship(engine, *, trust: float, familiarity: float) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE relationship_state SET trust = :t, familiarity = :f WHERE id = 1"),
            {"t": trust, "f": familiarity},
        )


async def test_a_friend_gets_two_lines_then_the_stage_cap_bites(rig) -> None:
    """**朋友一天 2 条**：第 3 条被挡。"""

    speaker, conversations, engine, clock = rig
    await conversations.create_conversation(title="对话")
    await _set_relationship(engine, trust=0.5, familiarity=0.1)  # 朋友

    said = []
    for _ in range(3):
        spoken = await speaker.maybe_speak()
        if spoken is not None:
            said.append(spoken["initiative_id"])
        clock.advance(minutes=60)
    assert len(said) == 2, said
    assert await speaker.maybe_speak() is None


async def test_a_close_friend_gets_more_lines(rig) -> None:
    """**挚友可以到 4 条**——关系近，话更多。"""

    speaker, conversations, engine, clock = rig
    await conversations.create_conversation(title="对话")
    await _set_relationship(engine, trust=0.7, familiarity=0.4)  # 挚友

    said = 0
    for _ in range(5):
        spoken = await speaker.maybe_speak()
        if spoken is not None:
            said += 1
        clock.advance(minutes=60)
    assert said == 4, said
