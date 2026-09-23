from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from sora.cognition.retrieval import (
    PREDICATE_PROTOTYPES,
    VECTOR_ABSTAIN_MIN_COSINE,
    align_prototype_with_query,
    encode_fact_for_embedding,
    encode_query_for_embedding,
    facts_for_query,
    match_query_prototype,
    nearest_or_abstain,
    query_needs_semantic_rewrite,
    retrieve_assertions,
)
from sora.cognition.store import Assertion, CognitionStore, preprocess_chinese
from sora.store import apply_migrations, create_engine, dispose_engine

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    engine = await create_engine(tmp_path / "retrieval.db")
    await apply_migrations(engine)
    try:
        yield engine
    finally:
        await dispose_engine(engine)


@pytest_asyncio.fixture
async def cog(engine: AsyncEngine) -> CognitionStore:
    return CognitionStore(engine)


async def _remember(
    cog: CognitionStore, predicate: str, value: str, *, subject: str = "user"
) -> Assertion:
    evidence = await cog.append_evidence(content=f"{subject}:{predicate}={value}", source="test")
    assertion = await cog.upsert_assertion(
        subject=subject, predicate=predicate, object=value, source_evidence_id=evidence
    )
    assert assertion is not None
    return assertion


async def _selected(engine: AsyncEngine, query: str, **kwargs) -> list:
    """Selected assertions for a query; the trace id is not under test here."""
    selected, _trace_id = await retrieve_assertions(engine, query, **kwargs)
    return selected


async def _last_trace(engine: AsyncEngine) -> dict:
    async with engine.connect() as conn:
        row = (
            (
                await conn.execute(
                    text("SELECT * FROM memory_retrieval_traces ORDER BY rowid DESC LIMIT 1")
                )
            )
            .mappings()
            .one()
        )
    return {
        **dict(row),
        "candidates": json.loads(row["candidates_json"]),
        "selected": json.loads(row["selected_json"]),
    }


@pytest.mark.parametrize(
    ("query", "predicate", "value"),
    [
        ("我叫什么名字", "name", "阿策"),
        ("你还记得我叫什么？", "name", "阿策"),
        ("请问，我的名字是什么呢？", "name", "阿策"),
        ("我住在哪里", "lives_in", "上海"),
        ("你知道我住在哪儿吗？", "lives_in", "上海"),
        ("我喜欢什么", "likes", "咖啡"),
        ("我有什么爱好？", "likes", "咖啡"),
        ("你还记得我喜欢咖啡吗", "likes", "咖啡"),
        ('你还记得我喜欢“咖啡”吗? (("', "likes", "咖啡"),
        ("你还记得我喜欢iced coffee吗？", "likes", "iced coffee"),
        ("我住在上海吗？", "lives_in", "上海"),
        ("你还记得阿策吗？", "name", "阿策"),
    ],
)
async def test_natural_chinese_queries(
    engine: AsyncEngine, cog: CognitionStore, query: str, predicate: str, value: str
) -> None:
    expected = await _remember(cog, predicate, value)
    await _remember(cog, predicate, value, subject="self")
    hits = await cog.search_active(query)
    if query == "你还记得阿策吗？":
        assert expected.id in {a.id for a in hits}
    else:
        assert [a.id for a in hits] == [expected.id]


@pytest.mark.parametrize(
    "query",
    [
        "你喜欢什么颜色",
        "我喜欢什么颜色",
        "你喜欢咖啡吗",
        "你还记得我喜欢红茶吗",
        "你还记得我喜欢拿铁咖啡吗",
        "你还记得我喜欢咖啡豆吗",
        "你还记得我叫什么名字吗，还是你叫什么名字？",
        "你还记得我住在海口吗",
        "火星基地",
    ],
)
async def test_unknown_queries_abstain(
    engine: AsyncEngine, cog: CognitionStore, query: str
) -> None:
    await _remember(cog, "name", "阿策")
    await _remember(cog, "likes", "咖啡")
    await _remember(cog, "lives_in", "上海")
    assert await cog.search_active(query) == []
    trace = await _last_trace(engine)
    assert trace["purpose"] == "answer"
    assert trace["selected"] == []


async def test_unknown_cue_does_not_fall_back_to_other_user_facts(
    engine: AsyncEngine, cog: CognitionStore
) -> None:
    await _remember(cog, "name", "阿策")
    await _remember(cog, "likes", "咖啡", subject="self")
    assert await cog.search_active("我有什么爱好？") == []


@pytest.mark.parametrize("status", ["superseded", "deleted", "archived"])
@pytest.mark.parametrize("query", ["咖啡", "我喜欢什么", "你还记得我喜欢咖啡吗"])
async def test_inactive_assertions_are_excluded_even_with_stale_fts(
    engine: AsyncEngine, cog: CognitionStore, status: str, query: str
) -> None:
    assertion = await _remember(cog, "likes", "咖啡")
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE assertions SET status = :status WHERE id = :id"),
            {"status": status, "id": assertion.id},
        )
    assert await cog.search_active(query) == []
    assert (await _last_trace(engine))["candidates"] == []


@pytest.mark.parametrize(
    "target_type", ["assertion", "assertion_key", "evidence", "evidence_event"]
)
@pytest.mark.parametrize("query", ["咖啡", "我喜欢什么", "你还记得我喜欢咖啡吗"])
async def test_tombstones_filter_all_routes(
    engine: AsyncEngine, cog: CognitionStore, target_type: str, query: str
) -> None:
    assertion = await _remember(cog, "likes", "咖啡")
    target_id = {
        "assertion": assertion.id,
        "assertion_key": "user:likes",
        "evidence": assertion.source_evidence_id,
        "evidence_event": assertion.source_evidence_id,
    }[target_type]
    assert target_id is not None
    await cog.tombstone(target_type, target_id)
    assert await cog.search_active(query) == []
    assert (await _last_trace(engine))["candidates"] == []


async def test_missing_evidence_cannot_answer(engine: AsyncEngine, cog: CognitionStore) -> None:
    assertion = await _remember(cog, "likes", "咖啡")
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE assertions SET source_evidence_id = 'missing' WHERE id = :id"),
            {"id": assertion.id},
        )
    assert await cog.search_active("我喜欢什么") == []


@pytest.mark.parametrize("value", ["红茶", "咖啡"])
async def test_new_accepted_evidence_outlives_legacy_key_tombstones(
    engine: AsyncEngine, cog: CognitionStore, value: str
) -> None:
    old = await _remember(cog, "likes", "咖啡")
    await cog.tombstone("assertion_key", "user:likes")
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE evidence_events SET recorded_at = '2026-01-01' WHERE id = :id"),
            {"id": old.source_evidence_id},
        )
        await conn.execute(text("UPDATE memory_tombstones SET created_at = '2026-02-01'"))
    assert await cog.search_active("我喜欢什么") == []
    evidence = await cog.append_evidence(content=f"我喜欢{value}", source="test")
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE evidence_events SET recorded_at = '2026-03-01' WHERE id = :id"),
            {"id": evidence},
        )
    accepted = await cog.upsert_assertion(
        subject="user", predicate="likes", object=value, source_evidence_id=evidence
    )
    assert accepted is not None
    for query in (value, "我喜欢什么", f"你还记得我喜欢{value}吗"):
        assert [a.id for a in await cog.search_active(query)] == [accepted.id]
    await cog.tombstone("evidence", evidence)
    assert await cog.search_active("我喜欢什么") == []


@pytest.mark.parametrize("first_action", ["search", "forget"])
async def test_retrieval_and_forget_serialize_candidates_and_traces(
    engine: AsyncEngine, cog: CognitionStore, monkeypatch: pytest.MonkeyPatch, first_action: str
) -> None:
    assertion = await _remember(cog, "likes", "咖啡")
    writer_acquired = asyncio.Event()
    release_writer = asyncio.Event()
    second_started = asyncio.Event()
    original_execute = AsyncConnection.execute
    first_task = second_task = None

    async def execute(conn, statement, *args, **kwargs):
        task = asyncio.current_task()
        if task is second_task:
            second_started.set()
        result = await original_execute(conn, statement, *args, **kwargs)
        sql = "".join(str(statement).split())
        if task is first_task and sql == (
            "UPDATEmemory_context_stateSETrevision=revisionWHEREid=1"
        ):
            writer_acquired.set()
            await release_writer.wait()
        return result

    monkeypatch.setattr(AsyncConnection, "execute", execute)

    async def action(name: str):
        if name == "search":
            return await cog.search_active("我喜欢什么")
        return await cog.forget_assertion(assertion.id)

    try:
        first_task = asyncio.create_task(action(first_action))
        await asyncio.wait_for(writer_acquired.wait(), timeout=3)
        second_task = asyncio.create_task(
            action("forget" if first_action == "search" else "search")
        )
        await asyncio.wait_for(second_started.wait(), timeout=3)
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(asyncio.shield(second_task), timeout=0.05)
        release_writer.set()
        first_result, second_result = await asyncio.wait_for(
            asyncio.gather(first_task, second_task), timeout=3
        )
    finally:
        release_writer.set()
        tasks = [task for task in (first_task, second_task) if task is not None]
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    if first_action == "search":
        assert [a.id for a in first_result] == [assertion.id]
        assert second_result is True
        async with engine.connect() as conn:
            assert (
                await conn.execute(text("SELECT COUNT(*) FROM memory_retrieval_traces"))
            ).scalar_one() == 0
    else:
        assert first_result is True
        assert second_result == []
        trace = await _last_trace(engine)
        assert trace["candidates"] == trace["selected"] == []


async def test_correction_and_forgetting(engine: AsyncEngine, cog: CognitionStore) -> None:
    old = await _remember(cog, "name", "阿策")
    current = await _remember(cog, "name", "小策")
    assert [a.id for a in await cog.search_active("我叫什么名字")] == [current.id]
    assert await cog.search_active(old.object) == []
    await cog.forget_assertion(current.id)
    assert await cog.search_active("你还记得我叫什么？") == []


@pytest.mark.parametrize(
    "query", ['"', "() : * - +", '" OR NOT NEAR ( ) { } : *', "未知' OR 1=1 --", "咖*"]
)
async def test_fts_punctuation_is_never_query_syntax(
    engine: AsyncEngine, cog: CognitionStore, query: str
) -> None:
    expected = await _remember(cog, "likes", "咖啡")
    assert await cog.search_active(query) == []
    assert [a.id for a in await cog.search_active('"咖啡")* :')] == [expected.id]


async def test_fts_operators_and_latin_boundaries_are_literal(
    engine: AsyncEngine, cog: CognitionStore
) -> None:
    operator = await _remember(cog, "label", "OR", subject="project")
    await _remember(cog, "name", "Anna")
    assert [a.id for a in await cog.search_active("OR")] == [operator.id]
    assert await cog.search_active("Ann") == []


async def test_exact_entities_rank_ahead_of_lexical_matches_deterministically(
    engine: AsyncEngine, cog: CognitionStore
) -> None:
    exact = await _remember(cog, "likes", "咖啡")
    also_exact = await _remember(cog, "dislikes", "咖啡", subject="self")
    partial = await _remember(cog, "topic", "咖啡文化", subject="world")
    weak = await _remember(cog, "topic", "咖喱", subject="world:other")
    expected_ids = sorted([exact.id, also_exact.id]) + [partial.id]
    first = await cog.search_active("咖啡")
    second = await cog.search_active("咖啡")
    assert [a.id for a in first] == [a.id for a in second] == expected_ids
    trace = await _last_trace(engine)
    assert trace["query"] == "咖啡"
    assert trace["selected"] == expected_ids
    candidates = {c["id"]: c for c in trace["candidates"]}
    assert candidates[exact.id]["routes"] == ["entity_exact", "fts_literal"]
    assert candidates[exact.id]["source_evidence_id"] == exact.source_evidence_id
    assert candidates[exact.id]["score"] > candidates[partial.id]["score"]
    assert candidates[weak.id]["eligible"] is False
    assert candidates[weak.id]["score"] == 0


async def test_predicate_trace_identifies_its_route(
    engine: AsyncEngine, cog: CognitionStore
) -> None:
    expected = await _remember(cog, "name", "阿策")
    assert [a.id for a in await cog.search_active("我叫什么名字")] == [expected.id]
    trace = await _last_trace(engine)
    assert trace["selected"] == [expected.id]
    assert trace["candidates"][0]["routes"] == ["user_predicate"]
    assert trace["candidates"][0]["scores"]["user_predicate"] > 0


@pytest.mark.parametrize(("limit", "expected"), [(-10, 1), (0, 1), (1, 1), (8, 8), (9999, 50)])
async def test_limit_and_candidate_pool_are_bounded(
    engine: AsyncEngine, cog: CognitionStore, limit: int, expected: int
) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                """
                INSERT INTO assertions
                    (id, subject, predicate, object, confidence, status, created_at, updated_at)
                VALUES (:id, :subject, 'topic', '咖啡', 1.0, 'active', '2026-09-19', '2026-09-19')
                """
            ),
            [{"id": f"a-{i:04}", "subject": f"topic-{i}"} for i in range(200)],
        )
        await conn.execute(
            text(
                """
                INSERT INTO assertion_search (assertion_id, subject, predicate, object)
                VALUES (:id, :subject, 'topic', :object)
                """
            ),
            [
                {"id": f"a-{i:04}", "subject": f"topic-{i}", "object": preprocess_chinese("咖啡")}
                for i in range(200)
            ],
        )
    hits = await cog.search_active("咖啡", limit=limit)
    assert [a.id for a in hits] == [f"a-{i:04}" for i in range(expected)]
    trace = await _last_trace(engine)
    assert expected <= len(trace["candidates"]) <= 128
    assert trace["selected"] == [a.id for a in hits]


@pytest.mark.parametrize("limit", [None, "invalid", float("inf"), float("nan")])
async def test_invalid_limit_uses_bounded_default(
    engine: AsyncEngine, cog: CognitionStore, limit: object
) -> None:
    assertion = await _remember(cog, "likes", "咖啡")
    assert [a.id for a in await cog.search_active("咖啡", limit=limit)] == [assertion.id]


async def test_blank_and_overlong_queries_abstain(engine: AsyncEngine, cog: CognitionStore) -> None:
    await _remember(cog, "likes", "咖啡")
    for query in ("", "  \n\t  ", "\u3000"):
        assert await cog.search_active(query) == []
    async with engine.connect() as conn:
        assert (
            await conn.execute(text("SELECT COUNT(*) FROM memory_retrieval_traces"))
        ).scalar_one() == 0
    assert await cog.search_active("我喜欢什么" + " " * 10000) == []
    trace = await _last_trace(engine)
    assert len(trace["query"]) <= 512
    assert trace["candidates"] == trace["selected"] == []


async def test_facts_for_query_keeps_time_conflict_and_abstain() -> None:
    tea = Assertion(
        id="tea",
        subject="user",
        predicate="likes",
        object="茶",
        confidence=1.0,
        status="superseded",
        source_evidence_id="day-1",
        created_at="2026-09-20T00:00:00+00:00",
        updated_at="2026-09-21T00:00:00+00:00",
    )
    coffee = Assertion(
        id="coffee",
        subject="user",
        predicate="likes",
        object="咖啡",
        confidence=1.0,
        status="active",
        source_evidence_id="day-2",
        created_at="2026-09-21T00:00:00+00:00",
        updated_at="2026-09-21T00:00:00+00:00",
    )
    old_name = Assertion(
        id="old-name",
        subject="user",
        predicate="name",
        object="阿策",
        confidence=1.0,
        status="superseded",
        source_evidence_id="day-1",
        created_at="2026-09-20T00:00:00+00:00",
        updated_at="2026-09-22T00:00:00+00:00",
    )
    new_name = Assertion(
        id="new-name",
        subject="user",
        predicate="name",
        object="小策",
        confidence=1.0,
        status="active",
        source_evidence_id="day-3",
        created_at="2026-09-22T00:00:00+00:00",
        updated_at="2026-09-22T00:00:00+00:00",
    )
    facts = [tea, coffee, old_name, new_name]
    assert [item.object for item in facts_for_query("这个人喜欢的东西是什么", facts)] == ["咖啡"]
    assert [item.object for item in facts_for_query("她怎么称呼", facts)] == ["小策"]
    assert [item.object for item in facts_for_query("最早怎么称呼", facts)] == ["阿策"]
    assert [item.object for item in facts_for_query("现在怎么称呼", facts)] == ["小策"]
    assert facts_for_query("这个人落脚在哪", facts) == []
    assert facts_for_query("这个人喜欢什么颜色", facts) == []
    earliest = encode_query_for_embedding("最早怎么称呼")
    now = encode_query_for_embedding("现在怎么称呼")
    color = encode_query_for_embedding("这个人喜欢什么颜色")
    home = encode_query_for_embedding("这个人落脚在哪")
    likes = encode_query_for_embedding("这个人喜欢的东西是什么")
    assert "时效最早" in earliest and "历史称呼" in earliest
    assert "时效现在" in now and "当前称呼" in now
    assert "颜色" in color
    assert "喜欢" not in color
    assert "时效现在" not in color
    assert "住址" in home and "落脚地" in home
    assert "时效现在" not in home
    assert "喜欢的东西" in likes and "当前喜欢" in likes
    old_text = encode_fact_for_embedding(old_name)
    new_text = encode_fact_for_embedding(new_name)
    tea_text = encode_fact_for_embedding(tea)
    coffee_text = encode_fact_for_embedding(coffee)
    assert "时效最早" in old_text and "阿策" in old_text and "历史称呼" in old_text
    assert "时效现在" in new_text and "小策" in new_text and "当前称呼" in new_text
    assert "时效最早" in tea_text and "历史喜欢" in tea_text
    assert "时效现在" in coffee_text and "咖啡" in coffee_text
    assert VECTOR_ABSTAIN_MIN_COSINE > 0
    low = nearest_or_abstain([1.0, 0.0], {"coffee": [0.0, 1.0]})
    assert low == ("abstain", 0.0)
    hit = nearest_or_abstain([1.0, 0.0], {"coffee": [1.0, 0.0]})
    assert hit[0] == "coffee"
    library = {
        "coffee": [1.0, 0.0, 0.0],
        "job": [0.0, 1.0, 0.0],
        "pet": [0.0, 0.0, 1.0],
        "season": [0.5, 0.5, 0.0],
    }
    far = nearest_or_abstain([0.0, 0.0, 1.0], {"coffee": library["coffee"], "job": library["job"]})
    assert far == ("abstain", 0.0)
    assert query_needs_semantic_rewrite("人家平时怎么叫她")
    assert query_needs_semantic_rewrite("她平常爱吃啥")
    assert query_needs_semantic_rewrite("她做什么工作")
    assert query_needs_semantic_rewrite("她不爱吃啥")
    assert query_needs_semantic_rewrite("她养了什么")
    assert query_needs_semantic_rewrite("她喜欢什么季节")
    open_paraphrases = (
        "她从前对外怎么自称",
        "她户口本上写啥",
        "别人给她取过什么外号",
        "她听什么歌",
        "她对什么上瘾",
        "她开什么车",
        "她过敏什么",
    )
    embed_texts = {text for item in PREDICATE_PROTOTYPES for text in item.embed_texts}
    for query in open_paraphrases:
        assert query_needs_semantic_rewrite(query)
        assert query not in embed_texts
    assert not query_needs_semantic_rewrite("现在怎么称呼")
    assert not query_needs_semantic_rewrite("她今年多大了")
    assert not query_needs_semantic_rewrite("这个人喜欢什么颜色")
    proto = match_query_prototype(
        [1.0, 0.0],
        {
            "name-now": [1.0, 0.0],
            "likes-now": [0.0, 1.0],
            "lives-in": [0.4, 0.4],
        },
    )
    assert proto is not None and proto.id == "name-now"
    assert proto.canonical_query == "现在怎么称呼"
    likes_exemplars = match_query_prototype(
        [0.0, 1.0],
        {
            "likes-now": [[0.1, 0.2], [0.0, 1.0]],
            "color": [0.2, 0.2],
            "job": [0.3, 0.1],
        },
    )
    assert likes_exemplars is not None and likes_exemplars.id == "likes-now"
    dislike_exemplars = match_query_prototype(
        [0.0, 1.0],
        {
            "likes-now": [0.3, 0.4],
            "dislikes-now": [[0.2, 0.2], [0.0, 1.0]],
            "pet": [0.1, 0.1],
        },
    )
    assert dislike_exemplars is not None and dislike_exemplars.id == "dislikes-now"
    pet_hit = match_query_prototype(
        [1.0, 0.0],
        {
            "likes-now": [0.4, 0.3],
            "pet": [[1.0, 0.0], [0.9, 0.1]],
            "season": [0.1, 0.2],
        },
    )
    assert pet_hit is not None and pet_hit.id == "pet" and pet_hit.unrecorded
    likes_proto = next(item for item in PREDICATE_PROTOTYPES if item.id == "likes-now")
    assert "平常爱吃什么" in likes_proto.embed_texts
    assert "喜欢吃什么" in likes_proto.embed_texts
    assert "平常喝什么" in likes_proto.embed_texts
    dislike_proto = next(item for item in PREDICATE_PROTOTYPES if item.id == "dislikes-now")
    assert "不爱吃什么" in dislike_proto.embed_texts
    pet_proto = next(item for item in PREDICATE_PROTOTYPES if item.id == "pet")
    assert pet_proto.unrecorded and "家里养什么" in pet_proto.embed_texts
    job_proto = match_query_prototype(
        [0.0, 0.0, 1.0],
        {
            "job": [0.0, 0.0, 1.0],
            "age": [0.0, 1.0, 0.0],
            "likes-now": [1.0, 0.0, 0.0],
        },
    )
    assert job_proto is not None and job_proto.id == "job" and job_proto.unrecorded
    tied = match_query_prototype(
        [1.0, 1.0],
        {"name-now": [1.0, 0.0], "likes-now": [0.0, 1.0]},
    )
    assert tied is None
    weak = match_query_prototype([1.0, 0.0], {"likes-now": [0.0, 1.0]})
    assert weak is None
    current_name = next(item for item in PREDICATE_PROTOTYPES if item.id == "name-now")
    earliest = align_prototype_with_query("她以前别人怎么叫", current_name)
    assert earliest is not None and earliest.id == "name-earliest"
    now = align_prototype_with_query("人家平时怎么叫她", current_name)
    assert now is not None and now.id == "name-now"
    former = align_prototype_with_query("她从前对外怎么自称", current_name)
    assert former is not None and former.id == "name-earliest"
    song = match_query_prototype(
        [0.0, 1.0],
        {"likes-now": [0.0, 1.0], "color": [1.0, 0.0], "name-now": [0.2, 0.2]},
        query="她听什么歌",
    )
    assert song is None
    eat = match_query_prototype(
        [0.0, 1.0],
        {"likes-now": [0.0, 1.0], "color": [1.0, 0.0]},
        query="她平常爱吃啥",
    )
    assert eat is not None and eat.id == "likes-now"
    nick = match_query_prototype(
        [1.0, 0.0],
        {"name-now": [1.0, 0.0], "likes-now": [0.0, 1.0]},
        query="别人给她取过什么外号",
    )
    assert nick is None
    job = Assertion(
        id="job",
        subject="user",
        predicate="works_as",
        object="工程师",
        confidence=1.0,
        status="active",
        source_evidence_id="day-4",
        created_at="2026-09-22T01:00:00+00:00",
        updated_at="2026-09-22T01:00:00+00:00",
    )
    pet = Assertion(
        id="pet",
        subject="user",
        predicate="has_pet",
        object="金鱼",
        confidence=1.0,
        status="active",
        source_evidence_id="day-4",
        created_at="2026-09-22T01:01:00+00:00",
        updated_at="2026-09-22T01:01:00+00:00",
    )
    library_facts = [*facts, job, pet]
    assert facts_for_query("人家平时怎么叫她", library_facts) == []
    assert facts_for_query("她平常爱吃啥", library_facts) == []
    assert facts_for_query("她今年多大了", library_facts) == []
    assert facts_for_query("这个人喜欢什么颜色", library_facts) == []
    assert facts_for_query("她从前对外怎么自称", library_facts) == []
    assert facts_for_query("她户口本上写啥", library_facts) == []
    assert facts_for_query("别人给她取过什么外号", library_facts) == []
    assert facts_for_query("她听什么歌", library_facts) == []
    assert facts_for_query("她对什么上瘾", library_facts) == []
    assert facts_for_query("她开什么车", library_facts) == []
    assert facts_for_query("她过敏什么", library_facts) == []
    assert [item.object for item in facts_for_query("现在怎么称呼", library_facts)] == ["小策"]


async def test_interpreted_as_rewrites_paraphrase_without_new_regex(
    engine: AsyncEngine, cog: CognitionStore
) -> None:
    day1 = await cog.append_evidence(content="第一天我叫阿策，喜欢茶", source="day-1")
    await cog.upsert_assertion(
        subject="user", predicate="name", object="阿策", source_evidence_id=day1
    )
    await cog.upsert_assertion(
        subject="user", predicate="likes", object="茶", source_evidence_id=day1
    )
    day2 = await cog.append_evidence(content="第二天改口喜欢咖啡，不喜欢茶", source="day-2")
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
    extra = await cog.append_evidence(content="职业是工程师，家里有金鱼", source="day-4")
    await cog.upsert_assertion(
        subject="user", predicate="works_as", object="工程师", source_evidence_id=extra
    )
    await cog.upsert_assertion(
        subject="user", predicate="has_pet", object="金鱼", source_evidence_id=extra
    )
    assert await _selected(engine, "人家平时怎么叫她") == []
    assert await _selected(engine, "她平常爱吃啥") == []
    names = await _selected(
        engine, "人家平时怎么叫她", interpreted_as="现在怎么称呼"
    )
    assert [item.object for item in names] == ["小策"]
    earliest = await _selected(
        engine, "她以前别人怎么叫", interpreted_as="最早怎么称呼"
    )
    assert [item.object for item in earliest] == ["阿策"]
    likes = await _selected(
        engine, "她平常爱吃啥", interpreted_as="喜欢的东西是什么"
    )
    assert [item.object for item in likes] == ["咖啡"]
    assert await _selected(engine, "她今年多大了", interpreted_as="今年几岁") == []
    assert await _selected(engine, "她做什么工作", interpreted_as="做什么工作") == []
    dislikes = await _selected(
        engine, "她不爱吃啥", interpreted_as="不喜欢的东西是什么"
    )
    assert [item.object for item in dislikes] == ["茶"]
    assert await _selected(engine, "她养了什么", interpreted_as="养了什么") == []
    assert await _selected(engine, "她喜欢什么季节", interpreted_as="喜欢什么季节") == []
