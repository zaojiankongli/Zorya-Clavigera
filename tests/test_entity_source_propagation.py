"""entity 来源传播：名字证据被遗忘后实体不再进上下文（A1 最后一块）。

名字实体在回合后派生（不在认知提交事务里），lineage 记在 alias 行的
``source_evidence_id``（0038）。本片闭包语义与 care 的 trace 闭包不同：
遗忘证据删掉**它派生的别名**，实体只在成为孤儿时关闭。这里钉住四件事：

1. **集成**：带账派生 → forget → 别名删除、孤儿实体 forgotten、label 清空、
   ``candidates_for`` 不再命中、tombstones（entity + entity_alias）落账。
2. **多对多负对照**：实体的第二个别名来自另一条证据 → 遗忘第一条证据
   只删第一个别名，实体仍活——闭包粒度是派生记录，不是整个实体。
3. **无账负对照**：IPC/存量形状的别名（source 为 NULL）遗忘后照活——
   无账可查是登记在案的边界，不是被掩盖的缺口。
4. **注册表**：KNOWN_UNCOVERED_PROPAGATION 为空且 entity 有 source_column 规则。
"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.cognition.lifecycle import forget_assertion
from sora.cognition.sources import (
    KNOWN_UNCOVERED_PROPAGATION,
    SOURCE_PROPAGATION_RULES,
)
from sora.cognition.store import CognitionStore
from sora.cognition.world import EntityRegistry
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "entity-propagation.db")
    applied = await apply_migrations(eng)
    assert "0038_entity_alias_source" in applied
    yield eng
    await dispose_engine(eng)


async def _seed_name_turn(
    engine, *, name: str, extra_names: list[str] | None = None
) -> dict:
    """One committed turn whose name predicates derive entities, as production does."""

    cognition = CognitionStore(engine)
    evidence_id = await cognition.append_evidence(
        content=f"我叫{name}", source="test"
    )
    assertion = await cognition.upsert_assertion(
        subject="user",
        predicate="name",
        object=name,
        source_evidence_id=evidence_id,
    )
    assert assertion is not None
    registry = EntityRegistry(engine)
    derived = []
    for label in [name, *(extra_names or [])]:
        ent = await registry.resolve_or_create(label, source_evidence_id=evidence_id)
        derived.append(ent)
    return {"evidence_id": evidence_id, "assertion_id": assertion.id, "derived": derived}


async def _alias_source(engine, alias: str) -> str | None:
    async with engine.connect() as conn:
        return (
            await conn.execute(
                text("SELECT source_evidence_id FROM entity_aliases WHERE alias = :a"),
                {"a": alias},
            )
        ).scalar()


@pytest.mark.asyncio
async def test_forgotten_name_evidence_closes_the_derived_entity(engine) -> None:
    registry = EntityRegistry(engine)
    seeded = await _seed_name_turn(engine, name="阿策")
    ent = seeded["derived"][0]

    # The derivation account landed on the alias row.
    assert await _alias_source(engine, "阿策") == seeded["evidence_id"]
    assert [item["alias"] for item in await registry.candidates_for("阿策在吗")] == ["阿策"]

    assert await forget_assertion(engine, seeded["assertion_id"], "test_forget") is True

    # Read face: the forgotten name no longer resolves into context.
    assert await registry.candidates_for("阿策在吗") == []
    # The entity row is closed and unlabeled, not silently active.
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT lifecycle_status, canonical_label FROM entities "
                    "WHERE entity_id = :id"
                ),
                {"id": ent["entity_id"]},
            )
        ).first()
        alias_count = (
            await conn.execute(
                text("SELECT COUNT(*) FROM entity_aliases WHERE alias = '阿策'")
            )
        ).scalar_one()
        ent_ts = (
            await conn.execute(
                text(
                    "SELECT COUNT(*) FROM memory_tombstones "
                    "WHERE target_type = 'entity' AND target_id = :id"
                ),
                {"id": ent["entity_id"]},
            )
        ).scalar_one()
        alias_ts = (
            await conn.execute(
                text(
                    "SELECT COUNT(*) FROM memory_tombstones "
                    "WHERE target_type = 'entity_alias' AND target_id = '阿策'"
                )
            )
        ).scalar_one()
    assert row is not None
    assert str(row[0]) == "forgotten"
    assert str(row[1]) == ""
    assert int(alias_count) == 0
    assert int(ent_ts) == 1
    assert int(alias_ts) == 1


@pytest.mark.asyncio
async def test_surviving_alias_keeps_the_entity_alive(engine) -> None:
    """Closure granularity is the derivation record, not the whole entity."""

    registry = EntityRegistry(engine)
    first = await _seed_name_turn(engine, name="阿策")
    # A second alias derived for the same entity from a different evidence
    # (the add_alias shape: the label differs, the entity is shared).
    cognition = CognitionStore(engine)
    evidence2 = await cognition.append_evidence(content="他也叫小策", source="test")
    assertion2 = await cognition.upsert_assertion(
        subject="user",
        predicate="name",
        object="小策",
        source_evidence_id=evidence2,
    )
    assert assertion2 is not None
    entity_id = first["derived"][0]["entity_id"]
    await registry.add_alias(entity_id, "小策", source_evidence_id=evidence2)

    assert await forget_assertion(engine, first["assertion_id"], "test_forget") is True

    # The doomed alias is gone; the entity stays alive through the other alias.
    assert await _alias_source(engine, "阿策") is None
    assert await _alias_source(engine, "小策") == evidence2
    still = await registry.resolve_or_create("小策")
    assert still["entity_id"] == entity_id
    assert still["created"] is False
    hits = [item["alias"] for item in await registry.candidates_for("小策在吗")]
    assert "小策" in hits


@pytest.mark.asyncio
async def test_unaccounted_alias_survives_forget(engine) -> None:
    """Negative control: no lineage, no closure (IPC ENTITY_RESOLVE / pre-0038 rows)."""

    registry = EntityRegistry(engine)
    seeded = await _seed_name_turn(engine, name="阿策")
    # The IPC shape: explicit resolve without a source account.
    manual = await registry.resolve_or_create("花生")

    assert await forget_assertion(engine, seeded["assertion_id"], "test_forget") is True

    assert await registry.candidates_for("花生在吗") != []
    assert await registry.candidates_for("阿策在吗") == []
    assert manual["created"] is True


def test_entity_rule_registered_and_uncovered_list_empty() -> None:
    rules = [r for r in SOURCE_PROPAGATION_RULES if r.target_table == "entity_aliases"]
    assert len(rules) == 1, "entity_aliases needs exactly one closure rule"
    assert rules[0].action == "source_column"
    assert rules[0].source_kind == "evidence"
    assert KNOWN_UNCOVERED_PROPAGATION == {}
