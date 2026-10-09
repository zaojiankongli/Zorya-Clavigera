"""care 来源传播：被遗忘的证据关掉「我对 X 敏感」这条偏好（A1 收口）。

care 偏好在认知提交事务里写入，``commit_traces`` 已记录每次插入的 ``pref_id``
与周期证据——与 world/culture/inner 的闭包机制同构。本片给它接上规则、补上
status 列，这里钉住三件事：

1. **集成**：来源被遗忘 → 行 status='forgotten'、偏好文本与敏感词清空、
   tombstone 落账、任何口径的读面都不再返回它。
2. **边界（负对照，也是账）**：提交器未接线的回退写入（无 trace 账）在遗忘后
   照旧存活——这是已知边界，不是被掩盖的缺口；存量行同理（迁移默认 active）。
3. **注册表**：care 摘出 KNOWN_UNCOVERED 后，规则必须真实存在——lifecycle 的
   fail-closed raise 让"摘了清单忘了规则"当场炸出来。
"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.cognition.care_identity import CareStore, add_preference_on
from sora.cognition.commit import CognitiveCommitter
from sora.cognition.lifecycle import forget_assertion
from sora.cognition.sources import KNOWN_UNCOVERED_PROPAGATION, SOURCE_PROPAGATION_RULES
from sora.cognition.store import CognitionStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "care-propagation.db")
    applied = await apply_migrations(eng)
    assert "0037_care_preference_status" in applied
    yield eng
    await dispose_engine(eng)


async def _committed_preference(engine, *, topic: str = "香菜") -> dict:
    """One preference written exactly as the turn commit writes it.

    Memory creates the cycle evidence, care's apply runs in the same commit,
    and the trace records the returned ``pref_id`` against that evidence --
    the production shape, not a hand-made trace row.
    """

    cognition = CognitionStore(engine)
    evidence_id = await cognition.append_evidence(
        content=f"我对{topic}比较敏感", source="test"
    )
    assertion = await cognition.upsert_assertion(
        subject="user",
        predicate="sensitive_to",
        object=topic,
        source_evidence_id=evidence_id,
    )
    assert assertion is not None

    async def apply_care(conn) -> dict:  # type: ignore[no-untyped-def]
        return await add_preference_on(conn, topic=topic, preference=f"用户对{topic}敏感")

    committer = CognitiveCommitter(engine)
    await committer.commit(
        owner="care",
        evidence=[f"evidence:{evidence_id}"],
        change={},
        apply=apply_care,
    )
    return {"evidence_id": evidence_id, "assertion_id": assertion.id, "topic": topic}


@pytest.mark.asyncio
async def test_forgotten_evidence_closes_the_sensitive_preference(engine) -> None:
    care = CareStore(engine)
    seeded = await _committed_preference(engine, topic="香菜")

    async with engine.connect() as conn:
        pref_id = (
            await conn.execute(
                text("SELECT pref_id FROM care_preferences ORDER BY created_at DESC LIMIT 1")
            )
        ).scalar()
    assert pref_id is not None

    # 提交后立即可见（两种口径）。
    assert [p["topic"] for p in await care.list_preferences()] == ["香菜"]
    assert [p["topic"] for p in await care.list_preferences(for_model=True)] == ["香菜"]

    assert await forget_assertion(engine, seeded["assertion_id"], "test_forget") is True

    # 读面（模型口径与全量口径）都不再返回。
    assert await care.list_preferences() == []
    assert await care.list_preferences(for_model=True) == []

    # 行还在，但已封闭且不可读：状态、文本、敏感词三处都清掉。
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT status, preference, topic FROM care_preferences "
                    "WHERE pref_id = :id"
                ),
                {"id": str(pref_id)},
            )
        ).first()
    assert row is not None
    assert str(row[0]) == "forgotten"
    assert str(row[1]) == "" and str(row[2]) == ""

    # tombstone 落账：闭包写的是 care_preference 目标类型。
    async with engine.connect() as conn:
        count = (
            await conn.execute(
                text(
                    "SELECT COUNT(*) FROM memory_tombstones "
                    "WHERE target_type = 'care_preference' AND target_id = :id"
                ),
                {"id": str(pref_id)},
            )
        ).scalar_one()
    assert int(count) == 1


@pytest.mark.asyncio
async def test_a_fallback_written_preference_has_no_lineage_and_survives(engine) -> None:
    """负对照：回退写入没有 trace 账，遗忘关不掉它——钉住边界，不是美化。

    提交器未接线时的独立写入（runs.py 的 fallback）与迁移前存量行同属这一类；
    若日后要覆盖，需要按 created_at 的人工审计，不是自动化传播能做到的。
    """

    care = CareStore(engine)
    seeded = await _committed_preference(engine, topic="香菜")
    await care.add_preference(topic="花生", preference="用户对花生敏感")

    assert await forget_assertion(engine, seeded["assertion_id"], "test_forget") is True

    remaining = {p["topic"] for p in await care.list_preferences()}
    assert remaining == {"花生"}, f"only the untracked row survives: {remaining}"


def test_the_care_rule_is_registered_and_uncovered_entry_is_gone() -> None:
    rule = next(
        (r for r in SOURCE_PROPAGATION_RULES if r.owner == "care"),
        None,
    )
    assert rule is not None, "care left KNOWN_UNCOVERED, so a closure rule must exist"
    assert rule.action == "trace_change_ids"
    assert rule.change_id_key == "pref_id"
    assert "care_preferences" in rule.close_sql
    assert "care" not in KNOWN_UNCOVERED_PROPAGATION
