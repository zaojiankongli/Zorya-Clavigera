from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio

from sora.memory.contract import (
    ForgetRequest,
    MemoryCandidate,
    MemoryEvent,
    MemoryQuery,
)
from sora.memory.providers.independent.provider import IndependentMemoryProvider
from sora.memory.scope import AccessContext

SCENARIOS = json.loads(
    (Path(__file__).parent / "fixtures" / "memory_contract_scenarios.json").read_text(
        encoding="utf-8"
    )
)


@pytest_asyncio.fixture
async def memory(tmp_path):
    provider = IndependentMemoryProvider(tmp_path / "memory.db")
    await provider.open()
    yield provider
    await provider.close()


async def test_spoken_short_question_finds_the_fact(memory: IndependentMemoryProvider) -> None:
    """「我喜欢什么」要能取回「user喜欢咖啡」；闲聊句保持零命中。"""

    await memory.remember(
        MemoryCandidate(
            type="fact",
            scope="private",
            privacy="private",
            claim={"subject": "user", "predicate": "likes", "object": "咖啡", "value": "咖啡"},
            narrative="user喜欢咖啡",
            source="user",
        )
    )
    found = await memory.recall(MemoryQuery(text="我喜欢什么", budget=8))
    assert [str(hit.item["id"]) for hit in found.hits]

    for chatter in ("在吗", "哦", "嗯嗯", "你好"):
        result = await memory.recall(MemoryQuery(text=chatter, budget=8))
        assert not result.hits, chatter


async def test_numbered_fact_query_does_not_flood(memory: IndependentMemoryProvider) -> None:
    """50 条「用户喜欢食物N」时「食物0」只取精确的那一条。"""

    for index in range(50):
        await memory.remember(
            MemoryCandidate(
                type="fact",
                scope="private",
                privacy="private",
                claim={
                    "subject": "用户",
                    "predicate": "likes",
                    "object": f"食物{index}",
                    "value": f"食物{index}",
                },
                narrative=f"用户喜欢食物{index}",
                source="user",
            )
        )
    result = await memory.recall(MemoryQuery(text="食物0", budget=8))
    assert [str(hit.item["id"]) for hit in result.hits]


async def test_confidence_breaks_the_tie_between_equal_text_matches(memory) -> None:
    """同一条内容、同样的强度与时间，置信度高的排在前面。

    视频总结写进来的条目是 0.5，用户自己说的是 1.0；文本重合一样时，
    后者必须先被读到。这里用多值谓词 `likes`：单值槽位换值会让旧条目退场，
    那是另一条规则（见 `test_a_single_valued_slot_retires_its_old_value`）。
    """

    low = await memory.remember(
        MemoryCandidate(
            type="fact",
            scope="world",
            privacy="public",
            claim={"subject": "用户", "predicate": "likes", "object": "面包", "value": "面包"},
            narrative="用户喜欢面包",
            source="shared_video",
            confidence=0.5,
        )
    )
    high = await memory.remember(
        MemoryCandidate(
            type="fact",
            scope="world",
            privacy="public",
            claim={"subject": "用户", "predicate": "likes", "object": "米饭", "value": "米饭"},
            narrative="用户喜欢米饭",
            source="user",
            confidence=1.0,
        )
    )
    assert low != high

    result = await memory.recall(MemoryQuery(text="用户喜欢", budget=4))
    ids = [str(hit.item["id"]) for hit in result.hits]
    assert ids[0] == high
    assert low in ids
    assert result.hits[0].score > result.hits[1].score


@pytest.mark.asyncio
async def test_shared_contract_scenarios(memory: IndependentMemoryProvider) -> None:
    for scenario in SCENARIOS["scenarios"]:
        evidence_id = ""
        for event in scenario["events"]:
            payload = dict(event)
            if isinstance(payload.get("occurred_at"), str):
                payload["occurred_at"] = datetime.fromisoformat(
                    payload["occurred_at"]
                )
            evidence_id = await memory.observe(MemoryEvent(**payload))
        remembered: list[str] = []
        for item in scenario.get("remember", []):
            payload = dict(item)
            if isinstance(payload.get("occurred_at"), str):
                payload["occurred_at"] = datetime.fromisoformat(
                    payload["occurred_at"]
                )
            payload.setdefault("source", evidence_id)
            item_id = await memory.remember(MemoryCandidate(**payload))
            if item_id is not None:
                remembered.append(item_id)
        forget_action = scenario.get("forget")
        if forget_action:
            ids = tuple(
                remembered
                if forget_action["ids"] == ["__last__"]
                else forget_action["ids"]
            )
            await memory.forget(ForgetRequest(ids=ids))
        if scenario.get("consolidate"):
            await memory.consolidate(
                scenario["consolidate"]["scope"], datetime.now(UTC)
            )
        if scenario.get("decay"):
            await memory.decay(datetime.now(UTC))
        for query in scenario["queries"]:
            access = (
                AccessContext(**query["access"])
                if query.get("access")
                else None
            )
            result = await memory.recall(
                MemoryQuery(
                    text=query["text"], scope=query.get("scope"), access=access
                )
            )
            texts = [str(hit.item["narrative"]) for hit in result.hits]
            if query.get("expect_hit"):
                terms = query.get("expect_all") or [query["expect"]]
                for term in terms:
                    assert any(
                        term in text for text in texts
                    ), f"{scenario['name']}: {texts}"
            else:
                assert not texts, f"{scenario['name']}: {texts}"

async def test_a_single_valued_slot_retires_its_old_value(memory) -> None:
    """「用户住在杭州」之后说「用户住在上海」，旧城市必须退场。

    单值谓词的 object 换了值，按 subject + predicate 找前一条才对。按
    subject + predicate + object 找会让两个城市同时 active：2026-11-21 的复测里
    native 返回 0 条旧值，independent 仍返回旧值。
    """

    await memory.remember(
        MemoryCandidate(
            type="fact",
            scope="private",
            privacy="private",
            claim={"subject": "用户", "predicate": "lives_in", "object": "杭州", "value": "杭州"},
            narrative="用户住在杭州",
            source="user",
            confidence=0.9,
        )
    )
    await memory.remember(
        MemoryCandidate(
            type="fact",
            scope="private",
            privacy="private",
            claim={"subject": "用户", "predicate": "lives_in", "object": "上海", "value": "上海"},
            narrative="用户住在上海",
            source="user",
            confidence=0.9,
        )
    )

    stale = await memory.recall(MemoryQuery(text="杭州", scope="private"))
    assert [str(hit.item["narrative"]) for hit in stale.hits] == []

    current = await memory.recall(MemoryQuery(text="上海", scope="private"))
    assert [str(hit.item["narrative"]) for hit in current.hits] == ["用户住在上海"]


async def test_a_multi_valued_predicate_keeps_both_values(memory) -> None:
    """多值谓词照旧并存：喜欢咖啡与喜欢茶是两条真事实。"""

    for text in ("用户喜欢喝咖啡", "用户喜欢喝茶"):
        await memory.remember(
            MemoryCandidate(
                type="fact",
                scope="private",
                privacy="private",
                claim={
                    "subject": "用户",
                    "predicate": "likes",
                    "object": text,
                    "value": text,
                },
                narrative=text,
                source="user",
                confidence=0.9,
            )
        )

    result = await memory.recall(MemoryQuery(text="用户喜欢喝", scope="private", budget=4))
    assert sorted(str(hit.item["narrative"]) for hit in result.hits) == [
        "用户喜欢喝咖啡",
        "用户喜欢喝茶",
    ]

async def test_a_world_claim_does_not_supersede_its_neighbours(memory) -> None:
    """世界主张每条都是独立事实：subject 与 predicate 都一样，不能按单值槽位处理。

    「claim」如果不在多值表里，第二条主张会把第一条顶掉，分享里的三句话只剩最后一条
    （2026-11-22 复测：test_share_learning 两条用例因此变红）。
    """

    for text in ("茶是温性的饮料", "泡茶的水温影响口感", "绿茶不适合长时间浸泡"):
        await memory.remember(
            MemoryCandidate(
                type="fact",
                scope="world",
                privacy="public",
                claim={"subject": "world", "predicate": "claim", "object": text, "value": text},
                narrative=text,
                source="shared_video",
                confidence=0.7,
            )
        )

    result = await memory.recall(MemoryQuery(text="茶", scope="world", budget=8))
    assert {str(hit.item["narrative"]) for hit in result.hits} == {
        "茶是温性的饮料",
        "泡茶的水温影响口感",
        "绿茶不适合长时间浸泡",
    }