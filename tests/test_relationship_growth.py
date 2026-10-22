"""关系会随相处长大（审计 G-03 第二步）。

Design source: docs/persona/character.md 「阶段由三个可数指标推进：有效互动轮次 +
相处天数 + 共同完成事项数」；产品规格 §92：阶段只影响**表达**，不解锁权限。

P-104 只让这三个数**可读** ✓；阶段推导仍然只看 trust/familiarity 两个浮点数，
而这两个数只在**五个正则**命中时才动 ✗——普通聊天一千轮，familiarity 停在 0.1，
永远「朋友」。这一片让**普通回合本身**推动熟悉度，但有两条硬边界：

- **时间只抬天花板** ✓：天数/轮次/共同完成数决定 familiarity 能长到哪，
  一个回合只加一小步，不是一次性给到顶；
- **trust 一个字都不动** ✓：一千轮普通聊天可以让她**习惯**你，
  **不能**让她**更信**你（信任仍只由真实信号挣）。

本文件钉住：

- 纯函数的天花板：**有底、有顶、封顶生效**；
- 200 轮普通聊天 → familiarity **+0.1（到 0.2）**，阶段仍**朋友**（trust 没动）；
- **一步很小**：60 天后再聊一轮，熟悉度只 +0.0005，**不是跳到天花板**；
- 1000 轮也**到不了**「挚友」——因为 trust 仍是 0.5；
- 共同完成的事项**抬天花板**（不按轮数补造）。

Nothing here runs a Provider.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore, MessageStatus
from sora.cognition.relationship import (
    ORDINARY_TURN_FAMILIARITY,
    SelfRelationshipStore,
    familiarity_ceiling,
    relationship_stage,
)
from sora.store import apply_migrations, create_engine, dispose_engine


def test_the_ceiling_has_a_floor_a_cap_and_a_lid() -> None:
    """**纯函数的形状**：什么都不发生时有底；天数/轮次封顶；总共封顶。"""

    assert familiarity_ceiling(
        days_known=0, effective_turns=0, shared_done=0
    ) == pytest.approx(0.10)
    # Each dimension stops contributing at its cap.
    assert familiarity_ceiling(
        days_known=10_000, effective_turns=0, shared_done=0
    ) == pytest.approx(0.30)
    assert familiarity_ceiling(
        days_known=0, effective_turns=10_000, shared_done=0
    ) == pytest.approx(0.30)
    assert familiarity_ceiling(
        days_known=0, effective_turns=0, shared_done=10_000
    ) == pytest.approx(0.30)
    # The total is capped.
    assert familiarity_ceiling(
        days_known=10_000, effective_turns=10_000, shared_done=10_000
    ) <= 0.90 + 1e-9


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "growth.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    relationship = SelfRelationshipStore(engine)
    await relationship.ensure_row()
    conversation_id = await conversations.create_conversation()
    yield engine, conversations, relationship, conversation_id
    await dispose_engine(engine)


async def _one_turn(conversations, relationship, conversation_id, at: datetime) -> dict:
    await conversations.insert_message(
        conversation_id=conversation_id,
        role="user",
        content="今天也还好。",
        status=MessageStatus.COMPLETE.value,
    )
    return await relationship.grow_familiarity(now=at)


async def test_two_hundred_ordinary_turns_are_one_quiet_step(rig) -> None:
    """**普通聊天会动，但一步只值 0.0005**：200 轮 → 0.2，阶段仍是朋友。"""

    engine, conversations, relationship, conversation_id = rig
    at = datetime(2026, 10, 23, 12, 0, tzinfo=UTC)
    result = None
    for _ in range(200):
        result = await _one_turn(conversations, relationship, conversation_id, at)
    assert result is not None
    view = await relationship.relationship()
    assert abs(view["familiarity"] - 0.2) < 1e-6, view["familiarity"]
    assert view["trust"] == 0.5, "ordinary turns must not move trust"
    assert view["stage"] == relationship_stage(0.5, 0.2) == "朋友"
    assert abs(result["ceiling"] - 0.2) < 1e-9


async def test_time_raises_the_ceiling_not_the_step(rig) -> None:
    """**60 天只抬天花板**：再聊一轮，熟悉度只加一小步，不是跳到顶。"""

    engine, conversations, relationship, conversation_id = rig
    at = datetime(2026, 10, 23, 12, 0, tzinfo=UTC)
    old = (at - timedelta(days=60)).isoformat()
    await conversations.insert_message(
        conversation_id=conversation_id,
        role="user",
        content="好久没来了。",
        status=MessageStatus.COMPLETE.value,
    )
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE messages SET created_at = :ts"), {"ts": old})
    result = await relationship.grow_familiarity(now=at)
    assert result["ceiling"] > 0.25, result["ceiling"]
    view = await relationship.relationship()
    assert view["familiarity"] <= 0.10 + ORDINARY_TURN_FAMILIARITY + 1e-9
    assert view["stage"] == "朋友"


async def test_a_thousand_turns_cannot_make_her_trust_you_more(rig) -> None:
    """**1000 轮也到不了「挚友」**：熟悉度到它的天花板，可信任没动。"""

    engine, conversations, relationship, conversation_id = rig
    at = datetime(2026, 10, 23, 12, 0, tzinfo=UTC)
    for _ in range(1000):
        await conversations.insert_message(
            conversation_id=conversation_id,
            role="user",
            content="在。",
            status=MessageStatus.COMPLETE.value,
        )
    await relationship.grow_familiarity(now=at)
    view = await relationship.relationship()
    assert view["trust"] == 0.5
    assert view["familiarity"] <= 0.30 + 1e-6
    assert relationship_stage(view["trust"], view["familiarity"]) == "朋友"


async def test_shared_work_raises_the_ceiling(rig) -> None:
    """**一起做成的事抬天花板**（不按轮数补造）。"""

    engine, conversations, relationship, conversation_id = rig
    at = datetime(2026, 10, 23, 12, 0, tzinfo=UTC)
    before = familiarity_ceiling(days_known=0, effective_turns=1, shared_done=0)
    async with engine.begin() as conn:
        for index in range(3):
            await conn.execute(
                text(
                    "INSERT INTO shared_projects (project_id, title, kind, status, "
                    "current_version, created_at, updated_at) VALUES "
                    "(:pid, :title, 'story', 'done', 1, :ts, :ts)"
                ),
                {"pid": f"p{index}", "title": f"一起做的第 {index} 件", "ts": at.isoformat()},
            )
    await conversations.insert_message(
        conversation_id=conversation_id,
        role="user",
        content="继续吧。",
        status=MessageStatus.COMPLETE.value,
    )
    result = await relationship.grow_familiarity(now=at)
    assert result["ceiling"] >= before + 0.05, (before, result["ceiling"])
    assert result["metrics"]["shared_done"] == 3
