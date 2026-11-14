"""P0-3 second half: a parametric time window on memory search (survey §3.1 P0-3).

"何时为真" needs more than ordering: 「2024年的事」「去年3月之前」 must be
ANSWERABLE by narrowing the read, not by hoping the ranker sorts right. The
window is parametric (ISO dates on the IPC payload) — natural-language date
parsing is a separate NLU slice and is deliberately NOT here. The window
applies to the fact's event time (occurred_at/recorded_at — when it was true
or said), not the assertion row's revision timestamps.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.cognition.store import CognitionStore
from sora.store import apply_migrations, create_engine, dispose_engine

REPO = Path(__file__).resolve().parents[1]


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


@pytest_asyncio.fixture
async def cog(engine: AsyncEngine):
    return CognitionStore(engine)


async def _seed(cog: CognitionStore, *, old_text: str, new_text: str) -> None:
    # Two ACTIVE facts in different eras: "likes" is multi-valued by design
    # (independent preferences coexist), so both are candidates and a window
    # is the only thing that can separate them. A single-valued slot would
    # supersede the first fact and make the window test the supersede logic
    # instead of the window.
    ev1 = await cog.append_evidence(
        content=old_text, source="test", occurred_at="2024-03-01T09:00:00+00:00"
    )
    await cog.upsert_assertion(
        subject="user", predicate="likes", object="咖啡",
        source_evidence_id=str(ev1), confidence=1.0,
    )
    ev2 = await cog.append_evidence(
        content=new_text, source="test", occurred_at="2026-06-01T09:00:00+00:00"
    )
    await cog.upsert_assertion(
        subject="user", predicate="likes", object="茶",
        source_evidence_id=str(ev2), confidence=1.0,
    )


# --- the store-level window -------------------------------------------------


async def test_search_without_window_returns_both_eras(
    cog: CognitionStore,
) -> None:
    """No window, no behavior change: both eras are candidates."""

    await _seed(cog, old_text="我喜欢喝咖啡", new_text="我现在爱喝茶")
    from sora.cognition.retrieval import retrieve_assertions

    items, _t = await retrieve_assertions(cog._engine, "喜欢什么", limit=8)
    assert any(a.object == "咖啡" for a in items)
    assert any(a.object == "茶" for a in items)


async def test_a_since_window_excludes_older_facts(
    cog: CognitionStore,
) -> None:
    """since=2025 keeps only facts whose event time is on or after it.

    The filter rides the event time (occurred_at/recorded_at) -- when the fact
    was true or said -- NOT the assertion row's revision timestamps.
    """

    await _seed(cog, old_text="我喜欢喝咖啡", new_text="我现在爱喝茶")
    from sora.cognition.retrieval import retrieve_assertions

    items, _t = await retrieve_assertions(
        cog._engine,
        "喜欢什么",
        limit=8,
        time_since="2025-01-01T00:00:00+00:00",
    )
    objects = [a.object for a in items]
    assert "咖啡" not in objects, "a 2024 fact survived a since-2025 window"
    assert "茶" in objects


async def test_an_until_window_excludes_newer_facts(
    cog: CognitionStore,
) -> None:
    """until=2025 keeps only facts at or before it -- the "当年" question."""

    await _seed(cog, old_text="我喜欢喝咖啡", new_text="我现在爱喝茶")
    from sora.cognition.retrieval import retrieve_assertions

    items, _t = await retrieve_assertions(
        cog._engine,
        "喜欢什么",
        limit=8,
        time_until="2025-01-01T00:00:00+00:00",
    )
    objects = [a.object for a in items]
    assert "茶" not in objects, "a 2026 fact survived an until-2025 window"
    assert "咖啡" in objects


async def test_a_malformed_window_is_refused_not_ignored(
    cog: CognitionStore,
) -> None:
    """A bad date must fail loudly, not silently widen to "all time".

    A silently-ignored filter is how "2024年的事" turns into "任何年代的事"
    with nobody the wiser.
    """

    await _seed(cog, old_text="我喜欢喝咖啡", new_text="我现在爱喝茶")
    from sora.cognition.retrieval import retrieve_assertions

    with pytest.raises(ValueError, match="time_since"):
        await retrieve_assertions(
            cog._engine, "喜欢什么", limit=8, time_since="去年三月"
        )


async def test_search_active_threads_the_window(cog: CognitionStore) -> None:
    """The store wrapper forwards the window (the handler's actual call path)."""

    await _seed(cog, old_text="我喜欢喝咖啡", new_text="我现在爱喝茶")
    hits = await cog.search_active(
        "喜欢什么", limit=8, time_since="2025-01-01T00:00:00+00:00"
    )
    assert [a.object for a in hits] == ["茶"]


# --- the IPC layer ----------------------------------------------------------


def test_the_handler_passes_the_window() -> None:
    """memory.search forwards since/until after validating them."""

    source = (REPO / "core" / "src" / "sora" / "ipc" / "handlers" / "memory.py").read_text(
        encoding="utf-8"
    )
    assert "time_since" in source and "time_until" in source, (
        "memory.search does not accept a time window"
    )


async def test_the_handler_forwards_a_valid_window() -> None:
    """A valid window reaches search_active as named parameters."""

    seen: dict[str, Any] = {}

    class _StubCognition:
        async def search_active(self, query: str, limit: int = 8, **kwargs: Any) -> list:
            seen.update(kwargs)
            seen["query"] = query
            return []

    from types import SimpleNamespace

    from sora.ipc.handlers.memory import memory_search
    from sora.protocol import Envelope

    ctx = SimpleNamespace(cognition=_StubCognition())
    envelope = Envelope(
        type="memory.search",
        payload={"query": "落脚在哪", "since": "2025-01-01T00:00:00+00:00"},
    )
    await memory_search(ctx, envelope)
    assert seen.get("time_since") == "2025-01-01T00:00:00+00:00"


async def test_the_ipc_rejects_a_malformed_window() -> None:
    """A bad date answers as a request error, not as an unfiltered search."""

    class _StubCognition:
        async def search_active(self, query: str, limit: int = 8, **kwargs: Any) -> list:
            raise AssertionError("a malformed window must not reach the search")

    from types import SimpleNamespace

    from sora.ipc.handlers.memory import memory_search
    from sora.protocol import Envelope

    ctx = SimpleNamespace(cognition=_StubCognition())
    envelope = Envelope(type="memory.search", payload={"query": "落脚在哪", "since": "三月"})
    reply = await memory_search(ctx, envelope)
    assert reply.type == "error", reply.payload


# --- the conversion agrees with the clock the rows are stored by -------------


@pytest.mark.parametrize(
    "bound",
    [
        "2024-01-01",
        "2024-03-01T09:00:00",
        "2024-03-01T09:00:00+00:00",
        "2024-03-01T09:00:00+08:00",
        "2024-03-01T09:00:00.123456+00:00",
        "2024-03-01T09:00:00.123456",
    ],
)
async def test_the_bound_conversion_matches_sqlite_julianday(
    engine: AsyncEngine, bound: str
) -> None:
    """窗口边界与 event_time_order 必须是同一个数。

    event_time_order 来自 SQLite 的 julianday()：无偏移的时间戳按 UTC 读。
    边界换算若按主机时区解释 naive 输入，每个日期边界都会漂掉一个时区差；
    微秒被丢掉会把亚秒边界向下取整。这里直接拿真实 SQLite 的读数做对照。
    """

    import math

    from sqlalchemy import text

    from sora.cognition.retrieval import _julian_of

    async with engine.connect() as conn:
        stored = (
            await conn.execute(text("SELECT julianday(:v)"), {"v": bound})
        ).scalar_one()
    assert math.isclose(_julian_of(bound, "time_since"), float(stored), abs_tol=1e-9), (
        bound,
        _julian_of(bound, "time_since"),
        stored,
    )


async def test_a_naive_until_bound_keeps_the_fact_it_names(cog: CognitionStore) -> None:
    """until 写到事实发生的那一刻（不带偏移），事实留在窗口内。

    种子的事件时间是 2024-03-01T09:00:00+00:00；naive 边界按 UTC 读恰好相等，
    按主机时区读会提前若干小时，把边界上的事实错误地排除。
    """

    from sora.cognition.retrieval import retrieve_assertions

    await _seed(cog, old_text="我喜欢喝咖啡", new_text="我现在爱喝茶")
    items, _t = await retrieve_assertions(
        cog._engine, "喜欢什么", limit=8, time_until="2024-03-01T09:00:00"
    )
    objects = [a.object for a in items]
    assert "咖啡" in objects, "naive 边界被按主机时区解释，排除了边界上的事实"
    assert "茶" not in objects


async def test_the_window_applies_before_the_route_limit(cog: CognitionStore) -> None:
    """窗口外的显著事实占满路由 LIMIT 时，窗口内的事实仍必须能被检索到。

    70 条带显式重要性的 2024 年事实把 user_predicate 路由的 salience 前 64
    全部占满；窗口内只有一条无显著性的 2026 年事实。窗口若在预取之后过滤，
    候选池里根本没有它，查询返回空——窗口成了「过滤器说谎」的另一种形态。
    """

    from sora.cognition.retrieval import retrieve_assertions
    from sora.cognition.salience import ImportanceBasis, ImportanceLevel, ImportanceSignal

    for index in range(70):
        evidence = await cog.append_evidence(
            content=f"我喜欢饮料{index}",
            source="test",
            occurred_at="2024-01-01T09:00:00+00:00",
        )
        await cog.upsert_assertion(
            subject="user",
            predicate="likes",
            object=f"饮料{index}",
            source_evidence_id=str(evidence),
            confidence=1.0,
            importance=ImportanceSignal(
                level=ImportanceLevel.IMPORTANT,
                basis=ImportanceBasis.EXPLICIT_IMPORTANCE,
            ),
        )
    tea_evidence = await cog.append_evidence(
        content="我现在爱喝茶",
        source="test",
        occurred_at="2026-06-01T09:00:00+00:00",
    )
    await cog.upsert_assertion(
        subject="user",
        predicate="likes",
        object="茶",
        source_evidence_id=str(tea_evidence),
        confidence=1.0,
    )

    items, _t = await retrieve_assertions(
        cog._engine,
        "我喜欢什么",
        limit=8,
        time_since="2025-01-01T00:00:00+00:00",
    )
    objects = [a.object for a in items]
    assert "茶" in objects, "窗口内的事实被路由 LIMIT 截断在候选池之外"
    assert not any(o.startswith("饮料") for o in objects)
