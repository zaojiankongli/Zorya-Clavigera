# 记忆强度（市场调研 20261102 §3.1）：提取加固 + 真实时间衰减。
# 计数与检索痕迹同事务；强度在排序时现算；遗忘删除计数。

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.cognition.ranking import (
    DEFAULT_RANKING_SIGNALS,
    ExplicitImportanceRanker,
    MemoryStrengthRanker,
)
from sora.cognition.retrieval import retrieve_assertions
from sora.cognition.store import Assertion, CognitionStore
from sora.store import apply_migrations, create_engine, dispose_engine

_FIXED_NOW = datetime(2026, 11, 2, 12, 0, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


@pytest_asyncio.fixture
async def cog(engine: AsyncEngine):
    return CognitionStore(engine)


def _assertion(
    assertion_id: str,
    *,
    importance: int = 0,
    selected_count: int = 0,
    last_selected_at: str | None = None,
    created_at: str = "2026-11-01T00:00:00+00:00",
) -> Assertion:
    return Assertion(
        id=assertion_id,
        subject="user",
        predicate="likes",
        object="咖啡",
        confidence=1.0,
        status="active",
        source_evidence_id=None,
        created_at=created_at,
        updated_at=created_at,
        importance_level=importance,
        selected_count=selected_count,
        last_selected_at=last_selected_at,
    )


async def _seed_two_eras(cog: CognitionStore) -> None:
    ev1 = await cog.append_evidence(
        content="我喜欢喝咖啡", source="test", occurred_at="2024-03-01T09:00:00+00:00"
    )
    await cog.upsert_assertion(
        subject="user", predicate="likes", object="咖啡",
        source_evidence_id=str(ev1), confidence=1.0,
    )
    ev2 = await cog.append_evidence(
        content="我现在爱喝茶", source="test", occurred_at="2026-06-01T09:00:00+00:00"
    )
    await cog.upsert_assertion(
        subject="user", predicate="likes", object="茶",
        source_evidence_id=str(ev2), confidence=1.0,
    )


async def _stats(engine: AsyncEngine) -> dict[str, tuple[int, str | None]]:
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT assertion_id, selected_count, last_selected_at"
                    " FROM assertion_retrieval_stats"
                )
            )
        ).all()
    return {row[0]: (int(row[1]), row[2]) for row in rows}


# --- 写入路径：加固与痕迹同事务 ---------------------------------------------


async def test_selection_writes_reinforcement(cog: CognitionStore) -> None:
    await _seed_two_eras(cog)
    items, trace_id = await retrieve_assertions(cog._engine, "喜欢什么", limit=8)
    assert trace_id is not None
    stats = await _stats(cog._engine)
    assert set(stats) == {a.id for a in items}
    assert all(count == 1 and at for count, at in stats.values())

    await retrieve_assertions(cog._engine, "喜欢什么", limit=8)
    stats = await _stats(cog._engine)
    assert all(count == 2 for count, _at in stats.values())


async def test_ephemeral_search_does_not_reinforce(cog: CognitionStore) -> None:
    await _seed_two_eras(cog)
    _items, trace_id = await retrieve_assertions(
        cog._engine, "喜欢什么", limit=8, trace_mode="ephemeral"
    )
    assert trace_id is None
    assert await _stats(cog._engine) == {}


async def test_only_selected_facts_are_reinforced(cog: CognitionStore) -> None:
    await _seed_two_eras(cog)
    items, _t = await retrieve_assertions(cog._engine, "咖啡", limit=8)
    assert [a.object for a in items] == ["咖啡"]
    stats = await _stats(cog._engine)
    assert len(stats) == 1
    assert next(iter(stats.values()))[0] == 1


# --- 读取路径：加固改变排序，且负对照证明信号真的起作用 ----------------------


async def test_reinforcement_changes_retrieval_order(cog: CognitionStore) -> None:
    await _seed_two_eras(cog)
    # 负对照：无强度信号时，新事件（茶）排在旧事件（咖啡）前。
    plain, _t = await retrieve_assertions(
        cog._engine,
        "喜欢什么",
        limit=8,
        ranking_signals=(ExplicitImportanceRanker(),),
        trace_mode="ephemeral",
    )
    assert [a.object for a in plain] == ["茶", "咖啡"]

    # 只提咖啡，咖啡被加固一次。
    await retrieve_assertions(cog._engine, "咖啡", limit=8)
    strengthened, _t = await retrieve_assertions(
        cog._engine, "喜欢什么", limit=8, trace_mode="ephemeral"
    )
    assert [a.object for a in strengthened] == ["咖啡", "茶"]


async def test_get_assertions_carries_stats(cog: CognitionStore) -> None:
    await _seed_two_eras(cog)
    items, _t = await retrieve_assertions(cog._engine, "咖啡", limit=8)
    loaded = await cog.get_assertions([items[0].id])
    assert loaded[0].selected_count == 1
    assert loaded[0].last_selected_at is not None


# --- 遗忘闭包 ----------------------------------------------------------------


async def test_forget_removes_reinforcement(cog: CognitionStore) -> None:
    await _seed_two_eras(cog)
    items, _t = await retrieve_assertions(cog._engine, "咖啡", limit=8)
    target = items[0]
    assert await cog.forget_assertion(target.id) is True
    stats = await _stats(cog._engine)
    assert target.id not in stats


# --- 信号本身：固定时钟下的衰减与优先级 --------------------------------------


def test_reinforcement_raises_strength() -> None:
    ranker = MemoryStrengthRanker(now=lambda: _FIXED_NOW)
    used = _assertion(
        "a", selected_count=3, last_selected_at="2026-11-02T08:00:00+00:00"
    )
    unused = _assertion("b")
    assert ranker.score(used) > ranker.score(unused)


def test_strength_decays_with_real_time() -> None:
    ranker = MemoryStrengthRanker(now=lambda: _FIXED_NOW)
    recent = _assertion(
        "a", selected_count=2, last_selected_at="2026-11-02T08:00:00+00:00"
    )
    stale = _assertion(
        "b", selected_count=2, last_selected_at="2026-09-01T00:00:00+00:00"
    )
    assert ranker.score(recent) > ranker.score(stale)


def test_never_selected_facts_stay_neutral() -> None:
    # 从未被选中的事实不参与强度排序：它们的先后由事件时间 tie-break
    # 决定（test_tied_candidates_are_ordered_by_event_recency 钉着）。
    ranker = MemoryStrengthRanker(now=lambda: _FIXED_NOW)
    fresh = _assertion("a", created_at="2026-11-02T08:00:00+00:00")
    old = _assertion("b", created_at="2025-01-01T00:00:00+00:00")
    assert ranker.score(fresh) == 0.0
    assert ranker.score(old) == 0.0


def test_importance_outranks_strength() -> None:
    critical = _assertion("a", importance=2)
    used = _assertion(
        "b",
        selected_count=50,
        last_selected_at=_FIXED_NOW.isoformat(),
    )
    ordered = sorted(
        [used, critical],
        key=lambda a: tuple(-signal.score(a) for signal in DEFAULT_RANKING_SIGNALS),
    )
    assert ordered[0].id == "a"


def test_clock_skew_does_not_produce_negative_age() -> None:
    ranker = MemoryStrengthRanker(now=lambda: _FIXED_NOW)
    future = _assertion(
        "a",
        selected_count=1,
        last_selected_at=(_FIXED_NOW + timedelta(hours=5)).isoformat(),
    )
    assert ranker.score(future) == pytest.approx(0.6931471805599453)


def test_invalid_decay_is_refused() -> None:
    with pytest.raises(ValueError, match="decay"):
        MemoryStrengthRanker(decay=0.0)


def test_naive_timestamps_are_read_as_utc() -> None:
    ranker = MemoryStrengthRanker(now=lambda: _FIXED_NOW)
    naive = _assertion(
        "a", selected_count=1, last_selected_at="2026-11-02T08:00:00"
    )
    aware = _assertion(
        "b", selected_count=1, last_selected_at="2026-11-02T08:00:00+00:00"
    )
    assert ranker.score(naive) == ranker.score(aware)


def test_usage_stats_are_not_fact_identity() -> None:
    before = _assertion("a")
    after = _assertion(
        "a", selected_count=3, last_selected_at="2026-11-02T08:00:00+00:00"
    )
    assert before == after


def test_one_ranking_pass_shares_one_clock_reading() -> None:
    """同一批被选中的断言锚点相同，强度必须逐位相等。

    逐条现读时钟会让两条相同锚点的断言相差纳秒级，先后由「谁先被评分」
    决定——实测同一份数据连续两次检索约 10% 概率顺序不同
    （output/probe-retrieval-order.py）。真实时钟下重复 50 次仍必须相等。
    """

    ranker = MemoryStrengthRanker()
    anchor = "2026-11-02T08:00:00+00:00"
    left = _assertion("a", selected_count=2, last_selected_at=anchor)
    right = _assertion("b", selected_count=2, last_selected_at=anchor)
    for _ in range(50):
        assert ranker.score(left) == ranker.score(right)


def test_an_injected_clock_is_read_every_time() -> None:
    """注入时钟属于调用方：两次调用之间推进了就要读到推进后的值。"""

    readings = [0]

    def clock():
        from datetime import timedelta

        value = _FIXED_NOW + timedelta(hours=readings[0])
        readings[0] += 1
        return value

    ranker = MemoryStrengthRanker(now=clock)
    assertion = _assertion(
        "a", selected_count=1, last_selected_at="2026-11-02T08:00:00+00:00"
    )
    first = ranker.score(assertion)
    second = ranker.score(assertion)
    assert second != first