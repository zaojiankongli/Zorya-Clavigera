"""称呼会随关系阶段变（审计 G-03 的「称呼」那一列）。

Design source: docs/persona/character.md 的阶段表——
**陌生 → 你／用户昵称、熟悉 → 昵称、好友 → 昵称／偶尔带尾音、亲密 → 自定义称呼**。
引擎此前**只有一句称呼说明**（「对方的称呼：「X」。聊天时自然地用这个称呼，
但不要每句都带」），**与阶段无关**：她对陌生人和对很熟的人**一个口气**。

这一片只补「**称呼的分寸**」：名字仍是静态后缀里的事实（不重复），
阶段那一句走**可丢的**贡献者（风格注记，不压在事实上面）。

本文件钉住：

- **四个阶段各有一句分寸**，且与标尺的倾向一致（陌生不许昵称、亲密允许半句）；
- **阶段换了，那句就换**（用真实 trust/familiarity 推出来）；
- **没有关系库就不说**（不发明亲密度）；
- **注册在事实之下、可选可丢**；
- **真回合的提示词里带着当前阶段那一句**。

Nothing here runs a Provider.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore
from sora.cognition.relationship import (
    STAGE_ACQUAINTANCE,
    STAGE_CLOSE,
    STAGE_FRIEND,
    STAGE_RAPPORT,
    SelfRelationshipStore,
    stage_address_manner,
)
from sora.ports.model import ModelChunk
from sora.runtime.contributors import relationship_address
from sora.runtime.prompt import (
    DEFAULT_PROMPT_ASSEMBLY_REGISTRY,
    MEMORY_FACT_PRIORITY,
)
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine

#: The ruler's four stages -> the phrase its 称呼 column implies.
EXPECTED = {
    STAGE_ACQUAINTANCE: "先别用昵称",
    STAGE_FRIEND: "用昵称",
    STAGE_CLOSE: "尾音",
    STAGE_RAPPORT: "半句",
}

#: (trust, familiarity) that lands on each band.
STAGE_INPUTS = {
    STAGE_ACQUAINTANCE: (0.2, 0.0),
    STAGE_FRIEND: (0.5, 0.1),
    STAGE_CLOSE: (0.7, 0.4),
    STAGE_RAPPORT: (0.8, 0.6),
}


async def _set_stage(engine, stage: str) -> None:
    trust, familiarity = STAGE_INPUTS[stage]
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE relationship_state SET trust = :t, familiarity = :f WHERE id = 1"
            ),
            {"t": trust, "f": familiarity},
        )


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "address.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    relationship = SelfRelationshipStore(engine)
    await relationship.ensure_row()
    yield engine, conversations, relationship
    await dispose_engine(engine)


def test_the_ruler_stage_table_has_a_manner_for_every_stage() -> None:
    """**四个阶段各有一句**，而且方向与标尺一致。"""

    assert set(EXPECTED) == {
        STAGE_ACQUAINTANCE,
        STAGE_FRIEND,
        STAGE_CLOSE,
        STAGE_RAPPORT,
    }
    for stage, phrase in EXPECTED.items():
        manner = stage_address_manner(stage)
        assert manner is not None, f"{stage} has no address manner"
        assert phrase in manner, f"{stage}: {manner!r} does not say {phrase!r}"
        for fenced in ("困", "睡", "累", "身体"):
            assert fenced not in manner
    assert stage_address_manner("陌生人") is None


async def test_each_stage_renders_its_own_manner(rig) -> None:
    """**阶段换了，那句就换**（真实 trust/familiarity 推出来）。"""

    engine, _conversations, relationship = rig
    seen: dict[str, str] = {}
    for stage, phrase in EXPECTED.items():
        await _set_stage(engine, stage)
        line = await relationship_address(relationship, "")
        assert line is not None, stage
        assert line.startswith("称呼的分寸：")
        assert phrase in line, (stage, line)
        seen[stage] = line
    assert len(set(seen.values())) == 4, "two stages rendered the same manner"


async def test_no_relationship_means_no_line() -> None:
    """**没有关系库就不说**：不发明亲密度。"""

    assert await relationship_address(None, "") is None


def test_the_address_line_is_below_the_facts() -> None:
    """**注册在事实之下、可选可丢**（它是风格注记）。"""

    spec = next(
        (
            item
            for item in DEFAULT_PROMPT_ASSEMBLY_REGISTRY.specs
            if item.id == "relationship.address"
        ),
        None,
    )
    assert spec is not None, "the address contributor is not registered"
    assert spec.required is False
    assert spec.priority == 46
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


async def test_a_real_turn_carries_the_stage_manner(rig) -> None:
    """**真回合**：捕获的提示词里带着当前阶段那一句（挚友）。"""

    engine, conversations, relationship = rig
    await _set_stage(engine, STAGE_CLOSE)
    model = _CapturingModel()

    async def emit(kind: str, payload: dict) -> None:
        return None

    runs = RunController(conversations, model, emit, relationship=relationship)
    started = await runs.send(conversation_id=None, text="在吗")
    active = runs._active.get(started["run_id"])
    if active is not None:
        await asyncio.wait_for(active.task, timeout=10)
    system = model.systems[-1] if model.systems else ""
    assert "称呼的分寸" in system
    assert "偶尔带一点尾音" in system
