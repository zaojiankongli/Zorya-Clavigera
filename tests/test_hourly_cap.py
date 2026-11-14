# G9：stage 每小时开口额度。
#
# 只有当天上限时，前两小时可以说掉大半份额，后面十小时只剩沉默。小时窗把开口
# 摊到整场直播。这里分开钉两件事：机制本身（用一档小额度策略驱动），以及声明值
# 是否真的能起作用（小时额度过大时它永远是死值）。

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.cadence import COMPANION, STAGE, CadencePolicy
from sora.application.conversation import ConversationStore
from sora.application.initiative_speaker import InitiativeSpeaker
from sora.cognition.relationship import SelfRelationshipStore
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine


def local_at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, 12, hour, minute).astimezone(UTC)


# --- 声明值本身 ---


def test_the_stage_hour_window_can_actually_bind() -> None:
    """小时额度必须严格小于冷却允许的一小时上限，否则它永远拦不到任何一句。"""

    assert STAGE.per_hour_cap is not None
    assert STAGE.per_hour_cap < 60 / STAGE.cooldown_min


def test_the_companion_rhythm_has_no_hour_window() -> None:
    """陪伴不该有「这一小时说满了」这种分钟级的节奏。"""

    assert COMPANION.per_hour_cap is None


def test_a_non_positive_hour_cap_is_refused_at_construction() -> None:
    with pytest.raises(ValueError, match="per_hour_cap must be positive"):
        CadencePolicy(
            name="broken",
            daily_cap=5,
            cooldown_min=45,
            poll_interval_s=1.0,
            min_gap_s=90.0,
            per_hour_cap=0,
        )


# --- 机制 ---

#: 测试用的一档小额度：机制与声明值分开验证，读数不依赖 STAGE 的具体数字。
TINY = CadencePolicy(
    name="tiny",
    daily_cap=100,
    cooldown_min=1,
    poll_interval_s=0.2,
    min_gap_s=0.0,
    respects_stage_table=False,
    per_hour_cap=2,
)


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "hour-cap.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    relationship = SelfRelationshipStore(engine)
    await relationship.ensure_row()
    clock = FakeClock(local_at(9, 0))
    speaker = InitiativeSpeaker(
        conversations, relationship, engine, clock=clock, cadence=TINY
    )
    yield speaker, conversations, clock
    await dispose_engine(engine)


async def test_the_third_line_in_one_hour_is_held_back(rig) -> None:
    speaker, conversations, clock = rig
    await conversations.create_conversation(title="对话")

    said = []
    for _ in range(3):
        spoken = await speaker.maybe_speak()
        if spoken is not None:
            said.append(spoken["initiative_id"])
        # 冷却 1 分钟，7 分钟一跳稳稳越过它，也仍然停在同一个小时里。
        clock.advance(minutes=7)

    assert len(said) == 2, said
    assert await speaker.maybe_speak() is None


async def test_the_next_hour_gets_its_own_allowance(rig) -> None:
    speaker, conversations, clock = rig
    await conversations.create_conversation(title="对话")

    for _ in range(2):
        await speaker.maybe_speak()
        clock.advance(minutes=7)
    # 9:14 之后再用满这一小时。
    assert await speaker.maybe_speak() is None
    # 跨到 10 点：小时窗重新计数。
    clock.advance(minutes=60)
    assert await speaker.maybe_speak() is not None


async def test_the_silence_report_names_the_hour_window(rig) -> None:
    speaker, conversations, clock = rig
    await conversations.create_conversation(title="对话")

    for _ in range(3):
        await speaker.maybe_speak()
        clock.advance(minutes=7)
    report = await speaker.silence_report()
    reasons = {item["reason"] for item in report["reasons"]}
    assert "hour_cap" in reasons, report["reasons"]
