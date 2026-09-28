from __future__ import annotations

import json
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.cognition.prospective import ProspectiveStore
from sora.cognition.retrieval import retrieve_assertions
from sora.cognition.store import CognitionStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def test_trace_records_why_a_candidate_was_filtered(engine) -> None:
    cog = CognitionStore(engine)
    evidence = await cog.append_evidence(content="我喜欢咖啡店", source="test")
    shop = await cog.upsert_assertion(
        subject="user", predicate="likes", object="咖啡店", source_evidence_id=evidence
    )
    assert shop is not None
    selected, _trace_id = await retrieve_assertions(engine, "我喜欢咖啡吗")
    assert all(item.object != "咖啡店" for item in selected)
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT candidates_json FROM memory_retrieval_traces "
                    "ORDER BY rowid DESC LIMIT 1"
                )
            )
        ).scalar_one()
    candidates = json.loads(row)
    shop_row = next(item for item in candidates if item["id"] == shop.id)
    assert shop_row["eligible"] is False
    assert shop_row["filter_reason"] == "object_not_exact"
    assert shop_row["source_evidence_id"] == evidence


async def test_multiday_chinese_eval_rewrite_reference_time_conflict(engine) -> None:
    """Fixed three-day eval. Lexical aliases only; no embedding provider is used."""
    cog = CognitionStore(engine)
    day1 = await cog.append_evidence(content="第一天我叫阿策，喜欢茶", source="day-1")
    await cog.upsert_assertion(
        subject="user", predicate="name", object="阿策", source_evidence_id=day1
    )
    await cog.upsert_assertion(
        subject="user", predicate="likes", object="茶", source_evidence_id=day1
    )
    day2 = await cog.append_evidence(content="第二天改口喜欢咖啡，不住茶馆", source="day-2")
    await cog.upsert_assertion(
        subject="user", predicate="likes", object="咖啡", source_evidence_id=day2
    )
    await cog.upsert_assertion(
        subject="user", predicate="dislikes", object="茶", source_evidence_id=day2
    )
    day3 = await cog.append_evidence(content="第三天改叫小策", source="day-3")
    await cog.upsert_assertion(
        subject="user", predicate="name", object="小策", source_evidence_id=day3
    )

    cases = [
        ("改写", "这个人喜欢的东西是什么", ["咖啡"]),
        ("改写", "他的口味是什么", ["咖啡"]),
        ("指代", "她怎么称呼", ["小策"]),
        ("指代", "那位的名字是什么", ["小策"]),
        ("时序最早", "最早怎么称呼", ["阿策"]),
        ("时序现在", "现在怎么称呼", ["小策"]),
        ("拒绝臆造", "这个人落脚在哪", []),
        ("拒绝臆造", "这个人喜欢什么颜色", []),
    ]
    expected_purpose = {
        "改写": "rewrite",
        "指代": "reference",
        "时序最早": "temporal",
        "时序现在": "temporal",
        "拒绝臆造": "answer",
    }
    for label, query, expected in cases:
        got = [item.object for item in (await retrieve_assertions(engine, query))[0]]
        assert got == expected, f"{label}: {query} -> {got}"
        async with engine.connect() as conn:
            purpose = (
                await conn.execute(
                    text(
                        "SELECT purpose FROM memory_retrieval_traces "
                        "ORDER BY rowid DESC LIMIT 1"
                    )
                )
            ).scalar_one()
        assert purpose == expected_purpose[label], f"{label} trace {purpose}"

    repair, _trace_id = await retrieve_assertions(engine, "现在怎么称呼")
    assert [item.source_evidence_id for item in repair] == [day3]
    active = await cog.search_active("阿策")
    assert all(item.object != "阿策" for item in active)
    tea = await cog.search_active("茶")
    assert all(item.object != "茶" or item.predicate != "likes" for item in tea)


async def test_memory_clock_keeps_earliest_order_when_wall_clock_ticks_repeat(
    engine,
) -> None:
    cog = CognitionStore(engine)
    first_evidence = await cog.append_evidence(content="first name", source="clock-test")
    first = await cog.upsert_assertion(
        subject="user",
        predicate="name",
        object="最早称呼",
        source_evidence_id=first_evidence,
    )
    second_evidence = await cog.append_evidence(content="second name", source="clock-test")
    second = await cog.upsert_assertion(
        subject="user",
        predicate="name",
        object="较新称呼",
        source_evidence_id=second_evidence,
    )
    assert first is not None and second is not None

    selected, _trace_id = await retrieve_assertions(engine, "最早怎么称呼")

    assert [item.id for item in selected] == [first.id]


async def test_intention_stops_after_expiry_completion_or_forget(engine) -> None:
    cog = CognitionStore(engine)
    store = ProspectiveStore(engine)
    now = "2026-09-22T12:00:00+00:00"
    later = "2026-09-23T12:00:00+00:00"
    open_intent = await store.remember(cue="继续故事", action="问要不要写下一章", due_at=later)
    expired = await store.remember(
        cue="继续故事", action="问昨晚的章节", due_at="2026-09-21T00:00:00+00:00"
    )
    done = await store.remember(cue="继续故事", action="已经写完")
    forgotten = await store.remember(cue="继续故事", action="不要再提")
    source = await cog.append_evidence(content="别提醒这个", source="test")
    buried = await store.remember(
        cue="继续故事", action="来自已遗忘证据", source_evidence_id=source
    )
    await cog.forget_assertion(
        (
            await cog.upsert_assertion(
                subject="user", predicate="likes", object="提醒", source_evidence_id=source
            )
        ).id
    )
    await store.complete(done["intention_id"])
    await store.forget(forgotten["intention_id"])

    first = await store.propose(cue="继续故事", now=now)
    assert [item["intention_id"] for item in first] == [open_intent["intention_id"]]
    again = await store.propose(cue="继续故事", now=now)
    assert [item["intention_id"] for item in again] == [open_intent["intention_id"]]
    assert await store.propose(cue="继续故事", now="2026-09-24T00:00:00+00:00") == []
    closed = await store.get(expired["intention_id"])
    buried_row = await store.get(buried["intention_id"])
    assert closed["status"] == "expired"
    assert buried_row["status"] == "forgotten"
