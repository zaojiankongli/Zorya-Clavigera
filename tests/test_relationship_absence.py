"""关系会往回走：长期不回来，关系会冷（审计 G-03 的反向那一半）。

Design source: docs/persona/character.md 「**反向也要能发生**：长期冷落、被敷衍、
发生冲突，亲密度会掉。她会察觉并且说出来。」 引擎此前只有显式信号
（抱怨 / 边界 / 道歉），**一个人只是不再回来，信任与熟悉度会一直冻着**——
关系只能往上走。

这一片补的是「**沉默**」这条信号：回来的那一轮，按**距上一条消息**的整天数
扣一次（有宽限、有上限、每次缺席只扣一次）。它不改变任何权限，
也不替她说「你冷落我」——那句话归语料的 `rel.cold_shoulder`（≥48 小时沉默时主动开口）。

本文件钉住：

- **三天的沉默只是暂停**（不扣）；
- **十天的沉默扣一次**（信任 -0.07 / 熟悉 -0.035），**记一条 absence 事件**；
- **一次缺席扣有上限**（信任 -0.15 / 熟悉 -0.10，扣到底不是清零）；
- **阶段真的会往下走**（挚友 → 朋友）；
- **一次缺席只扣一次**（回来的第二句不再扣）。

Nothing here runs a Provider.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore
from sora.cognition.relationship import SelfRelationshipStore, relationship_stage
from sora.ports.model import ModelChunk
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


async def _events(engine, kind: str = "absence") -> list[tuple]:
    async with engine.connect() as conn:
        return (
            await conn.execute(
                text(
                    "SELECT kind, trust_delta, reason, created_at "
                    "FROM relationship_events WHERE kind = :k ORDER BY created_at"
                ),
                {"k": kind},
            )
        ).all()


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "absence.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    relationship = SelfRelationshipStore(engine)
    await relationship.ensure_row()
    yield engine, conversations, relationship
    await dispose_engine(engine)


async def test_a_short_silence_is_not_neglect(rig) -> None:
    """**三天的沉默只是暂停**：不扣，也不记事件。"""

    engine, _conversations, relationship = rig
    assert await relationship.note_absence(gap_days=3) is None
    view = await relationship.relationship()
    assert view["trust"] == 0.5
    assert view["familiarity"] == 0.1
    assert await _events(engine) == []


async def test_a_long_silence_cools_once_and_is_recorded(rig) -> None:
    """**十天**：信任 -0.07 / 熟悉 -0.035，**记一条 absence**。"""

    engine, _conversations, relationship = rig
    result = await relationship.note_absence(gap_days=10)
    assert result is not None
    assert result["gap_days"] == 10
    assert result["trust_delta"] == -0.07
    assert result["familiarity_delta"] == -0.035
    view = await relationship.relationship()
    assert abs(view["trust"] - 0.43) < 1e-9
    assert abs(view["familiarity"] - 0.065) < 1e-9
    events = await _events(engine)
    assert len(events) == 1
    assert events[0][0] == "absence"
    assert "10 天没说话" in str(events[0][2])


async def test_one_absence_is_bounded(rig) -> None:
    """**一次缺席有上限**：扣到底，不是清零。"""

    _engine, _conversations, relationship = rig
    await relationship.note_absence(gap_days=1000)
    view = await relationship.relationship()
    assert abs(view["trust"] - 0.35) < 1e-9
    assert abs(view["familiarity"] - 0.0) < 1e-9


async def test_the_stage_can_go_down(rig) -> None:
    """**反向真的会发生**：挚友扣一次 → 朋友。"""

    engine, _conversations, relationship = rig
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE relationship_state SET trust = 0.7, familiarity = 0.4 WHERE id = 1")
        )
    before = await relationship.relationship()
    assert before["stage"] == relationship_stage(0.7, 0.4) == "挚友"
    await relationship.note_absence(gap_days=30)
    after = await relationship.relationship()
    assert after["stage"] == "朋友"


class _ChunkModel:
    profile_id = "offline-v1"
    supports_tools = False

    async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
        yield ModelChunk(text="在。", done=True)


async def _seed_old_messages(engine, conversations) -> str:
    conversation_id = await conversations.create_conversation(title="对话")
    assistant_id = await conversations.insert_message(
        conversation_id=conversation_id, role="assistant", content="上次说到一半。"
    )
    await conversations.insert_message(
        conversation_id=conversation_id, role="user", content="上次那句"
    )
    ten_days_ago = (datetime.now(UTC) - timedelta(days=10)).isoformat()
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE messages SET created_at = :ts"), {"ts": ten_days_ago}
        )
    assert assistant_id
    return conversation_id


class _WaitTerminal:
    pass


async def test_a_returning_turn_cools_the_relationship_once(rig) -> None:
    """**回来的第一句**扣一次；**第二句**不再扣。"""

    engine, conversations, relationship = rig
    conversation_id = await _seed_old_messages(engine, conversations)
    runs = RunController(
        conversations, _ChunkModel(), lambda *a, **k: asyncio.sleep(0), relationship=relationship
    )

    first = await runs.send(conversation_id=conversation_id, text="我回来了")
    for _ in range(200):
        run = await conversations.get_run(first["run_id"])
        if run is not None and run.status in {"complete", "cancelled", "error"}:
            break
        await asyncio.sleep(0.005)
    view = await relationship.relationship()
    assert view["trust"] < 0.5, "a ten-day silence did not cool the relationship"
    assert len(await _events(engine)) == 1

    second = await runs.send(conversation_id=conversation_id, text="在吗")
    for _ in range(200):
        run = await conversations.get_run(second["run_id"])
        if run is not None and run.status in {"complete", "cancelled", "error"}:
            break
        await asyncio.sleep(0.005)
    assert len(await _events(engine)) == 1, "the second line of the same return decayed again"
