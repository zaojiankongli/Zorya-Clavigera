from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from sora.cognition.relationship import SelfRelationshipStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    applied = await apply_migrations(eng)
    assert "0010_self_relationship" in applied
    yield eng
    await dispose_engine(eng)


@pytest_asyncio.fixture
async def rel(engine):
    s = SelfRelationshipStore(engine)
    await s.ensure_row()
    return s


async def test_identity_and_default_trust(rel: SelfRelationshipStore) -> None:
    ident = await rel.identity()
    assert "早空" in ident["core_stance"]
    state = await rel.relationship()
    assert state["trust"] == 0.5


async def test_thanks_and_complaint_change_trust(rel: SelfRelationshipStore) -> None:
    r0 = (await rel.relationship())["trust"]
    await rel.ingest_user_signal("谢谢你帮我")
    r1 = (await rel.relationship())["trust"]
    assert r1 > r0
    await rel.ingest_user_signal("你让我很失望")
    r2 = (await rel.relationship())["trust"]
    assert r2 < r1


async def test_declining_a_suggestion_does_not_lower_trust(rel: SelfRelationshipStore) -> None:
    """价值政策 §14：拒绝一个建议是「选择」，不是「抱怨」。"""

    before = (await rel.relationship())["trust"]
    for line in ("算了，下次吧", "这个先不做了", "不用了，谢谢你"):
        await rel.ingest_user_signal(line)
        after = (await rel.relationship())["trust"]
        assert after >= before, f"{line!r} 让 trust 下降了：{before} -> {after}"


async def test_boundary_recorded_without_punishment(rel: SelfRelationshipStore) -> None:
    before = (await rel.relationship())["trust"]
    await rel.ingest_user_signal("别叫我阿策")
    st = await rel.relationship()
    assert "别叫我阿策" in st["boundaries"].get("items", [])
    assert abs(st["trust"] - before) < 1e-9


async def test_repair_increases_trust_and_timestamp(rel: SelfRelationshipStore) -> None:
    await rel.ingest_user_signal("你让我很失望")
    low = (await rel.relationship())["trust"]
    await rel.ingest_user_signal("对不起，我理解了")
    st = await rel.relationship()
    assert st["trust"] > low
    assert st["last_repair_at"] is not None


async def test_prompt_snippet_contains_band(rel: SelfRelationshipStore) -> None:
    # The named stage replaced the raw trust band (companion-life-slice §2):
    # the snippet still states where the relationship is, by name.
    snip = await rel.prompt_snippet()
    assert "关系阶段" in snip
