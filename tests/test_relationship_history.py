"""她记得你们认识多久、一起做成过什么（审计 G-03）。

Design source: docs/persona/character.md 「阶段由三个可数指标推进：
**有效互动轮次 + 相处天数 + 共同完成事项数**」。引擎里**两个半没有实现**：
阶段只看 trust/familiarity 两个浮点数，而它们只在五个正则命中时动——普通聊一千轮
也停在「朋友」；相处天数与共同完成事项数**没有计数实现**（审计 G-03）。

这一片只做「**她知道自己和你的这段关系已经走了多久**」：三个数从**已经存在的行**读
（没有新表、没有补造、没有权限改动），并在提示词里给她一句话。**阶段阈值没有动**——
产品规格 §92 说阶段可以用于表达，但不能由轮数直接推导权限。

本文件钉住：

- **三个数都是真的**（完成过的用户消息 / 第一条消息以来的天数 / status=done 的共同项目）；
- **不是的东西不算**：active / paused / invalidated 的项目不算「一起做成过」；
- **新装的机器什么都不说**（没有历史就没有这一行）；
- **注册在事实之下、可选可丢**；
- **只在对方问起这段关系时出现**：平时的远近由阶段称呼与关系片段表达；
- **真回合**：问到时有那一行，随口一句话没有。

Nothing here runs a Provider.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore
from sora.cognition.relationship import SelfRelationshipStore
from sora.ports.model import ModelChunk
from sora.runtime.contributors import relationship_history
from sora.runtime.prompt import (
    DEFAULT_PROMPT_ASSEMBLY_REGISTRY,
    MEMORY_FACT_PRIORITY,
)
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


async def _user_says(conversations: ConversationStore, engine, when: datetime) -> None:
    existing = await conversations.list_conversations(limit=1)
    if existing:
        conversation_id = str(existing[0]["id"])
    else:
        conversation_id = await conversations.create_conversation(title="对话")
    message_id = await conversations.insert_message(
        conversation_id=conversation_id, role="user", content="在"
    )
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE messages SET created_at = :ts WHERE id = :id"),
            {"ts": when.astimezone(UTC).isoformat(), "id": message_id},
        )


async def _project(engine, project_id: str, status: str) -> None:
    now = datetime.now(UTC).isoformat()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO shared_projects "
                "(project_id, title, kind, status, current_version, created_at, updated_at) "
                "VALUES (:id, :t, 'story', :status, 0, :ts, :ts)"
            ),
            {"id": project_id, "t": f"项目{project_id}", "status": status, "ts": now},
        )


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "relationship-history.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    relationship = SelfRelationshipStore(engine)
    await relationship.ensure_row()
    yield engine, conversations, relationship
    await dispose_engine(engine)


async def test_a_fresh_install_has_nothing_to_report(rig) -> None:
    """**没有历史就没有这一行**（不是「认识第 0 天」）。"""

    _engine, _conversations, relationship = rig
    metrics = await relationship.activity_metrics()
    assert metrics["days_known"] == 0
    assert metrics["effective_turns"] == 0
    assert metrics["shared_done"] == 0
    assert await relationship_history(relationship, "") is None


async def test_the_three_numbers_come_from_real_rows(rig) -> None:
    """**三个数都是真的**：完成的消息、第一条消息以来的天数、done 的项目。"""

    engine, conversations, relationship = rig
    ten_days_ago = datetime.now(UTC) - timedelta(days=10)
    await _user_says(conversations, engine, ten_days_ago)
    await _user_says(conversations, engine, datetime.now(UTC))
    await _user_says(conversations, engine, datetime.now(UTC))
    await _project(engine, "done", "done")
    await _project(engine, "active", "active")
    await _project(engine, "paused", "paused")
    await _project(engine, "invalid", "invalidated")

    metrics = await relationship.activity_metrics()
    assert metrics["days_known"] >= 10
    assert metrics["effective_turns"] == 3
    assert metrics["shared_done"] == 1, "only a done project counts as finished together"

    line = await relationship_history(relationship, "我们认识多久了？聊过多少轮？")
    assert line is not None
    assert f"第 {metrics['days_known'] + 1} 天" in line
    assert "来回聊过 3 轮" in line
    assert "一起做成过 1 件事" in line


async def test_a_deferred_user_row_does_not_count_as_a_turn(rig) -> None:
    """**停车中的消息不是一轮**（delivered 之后才算）。"""

    engine, conversations, relationship = rig
    await _user_says(conversations, engine, datetime.now(UTC))
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE messages SET status = 'deferred'"))
    metrics = await relationship.activity_metrics()
    assert metrics["effective_turns"] == 0


async def test_only_turns_and_no_shared_says_no_shared_clause(rig) -> None:
    """**没有一起做成的事，就不编那一句**。"""

    engine, conversations, relationship = rig
    await _user_says(conversations, engine, datetime.now(UTC))
    line = await relationship_history(relationship, "我们认识多久了？")
    assert line is not None
    assert "第 1 天" in line
    assert "1 轮" in line
    assert "一起做成过" not in line


def test_the_history_line_is_below_the_facts() -> None:
    """**注册在事实之下、可选可丢**。"""

    spec = next(
        (
            item
            for item in DEFAULT_PROMPT_ASSEMBLY_REGISTRY.specs
            if item.id == "relationship.history"
        ),
        None,
    )
    assert spec is not None, "the relationship history contributor is not registered"
    assert spec.required is False
    assert spec.priority == 60
    assert spec.priority < MEMORY_FACT_PRIORITY
    assert spec.section == "relationship"


class _CapturingModel:
    profile_id = "configured-test-model"
    supports_tools = False

    def __init__(self) -> None:
        self.systems: list[str] = []

    async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
        self.systems.append(str(kwargs["system"]))
        yield ModelChunk(text="收到。", done=True)


async def _one_turn(rig, text_value: str) -> str:
    """真回合：返回捕获到的 system prompt。"""

    engine, conversations, relationship = rig
    await _user_says(conversations, engine, datetime.now(UTC))
    model = _CapturingModel()

    async def emit(kind: str, payload: dict) -> None:
        return None

    runs = RunController(conversations, model, emit, relationship=relationship)
    started = await runs.send(conversation_id=None, text=text_value)
    active = runs._active.get(started["run_id"])
    if active is not None:
        await asyncio.wait_for(active.task, timeout=10)
    return model.systems[-1] if model.systems else ""


async def test_a_real_turn_carries_the_history_line(rig) -> None:
    """**真回合**：对方问起时有那一行。"""

    engine, _conversations, _relationship = rig
    await _project(engine, "done", "done")
    system = await _one_turn(rig, "我们认识多久了？")
    assert "相处的事实" in system
    assert "第 1 天" in system
    assert "一起做成过 1 件事" in system


async def test_a_plain_hello_does_not_report_the_numbers(rig) -> None:
    """**随口一句话不报数**：关系统计不是每轮的说话方式。"""

    engine, conversations, relationship = rig
    await _user_says(conversations, engine, datetime.now(UTC))
    await _project(engine, "done", "done")
    assert await relationship_history(relationship, "在吗") is None
    assert await relationship_history(relationship, "今天好累") is None
    assert await relationship_history(relationship, "你回来多久了") is None
    system = await _one_turn(rig, "在吗")
    assert "相处的事实" not in system
    assert "你们认识第" not in system
