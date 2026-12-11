from __future__ import annotations

import json

import pytest
import pytest_asyncio

from sora.cognition.object_scope import GranularityGap, granularity_gap
from sora.cognition.retrieval import encode_query_for_embedding, facts_for_query
from sora.cognition.store import Assertion, CognitionStore
from sora.runtime.context import render_memory_fact
from sora.store import apply_migrations, create_engine, dispose_engine

FACTS = (
    ("name", "阿策"),
    ("likes", "冰美式"),
    ("likes", "半糖奶茶"),
    ("likes", "乌龙茶"),
    ("likes", "跑步"),
    ("likes", "火锅"),
    ("likes", "爵士乐"),
    ("dislikes", "加班"),
    ("dislikes", "开会"),
    ("dislikes", "香菜"),
    ("dislikes", "拥挤的地铁"),
    ("works_as", "后端工程师"),
    ("lives_in", "杭州"),
    ("has_pet", "一只叫年糕的猫"),
    ("pet_name", "一只叫年糕的猫"),
    ("upcoming_plan", "今年把日语考过 N2"),
)

LIKES = {"冰美式", "半糖奶茶", "乌龙茶", "跑步", "火锅", "爵士乐"}
DISLIKES = {"加班", "开会", "香菜", "拥挤的地铁"}

DAILY_QUESTIONS = (
    ("我叫什么", {"阿策"}),
    ("我住在哪儿", {"杭州"}),
    ("我住在哪个城市", {"杭州"}),
    ("我做什么工作的", {"后端工程师"}),
    ("我养了什么", {"一只叫年糕的猫"}),
    ("我家猫叫什么", {"一只叫年糕的猫"}),
    ("我最近有什么计划", {"今年把日语考过 N2"}),
    ("我喜欢什么", LIKES),
    ("我喜欢喝什么", {"冰美式", "半糖奶茶", "乌龙茶"}),
    ("我喜欢吃什么", {"火锅"}),
    ("我平时喜欢喝什么", {"冰美式", "半糖奶茶", "乌龙茶"}),
    ("我平时喜欢吃什么", {"火锅"}),
    ("我讨厌什么", DISLIKES),
    ("我讨厌吃什么", {"香菜"}),
    ("我不喜欢什么", DISLIKES),
    ("我不喜欢吃什么", {"香菜"}),
    ("我最近喜欢喝什么", {"冰美式", "半糖奶茶", "乌龙茶"}),
    ("我想喝点什么", {"冰美式", "半糖奶茶", "乌龙茶"}),
)


@pytest_asyncio.fixture
async def memory_store(tmp_path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    cog = CognitionStore(engine)
    for predicate, value in FACTS:
        evidence = await cog.append_evidence(content=f"我说过 {value}", source="test")
        await cog.upsert_assertion(
            subject="user",
            predicate=predicate,
            object=value,
            source_evidence_id=evidence,
        )
    yield cog
    await dispose_engine(engine)


@pytest.mark.parametrize(("query", "expected"), DAILY_QUESTIONS)
async def test_every_daily_question_selects_its_answer_first(
    memory_store: CognitionStore, query: str, expected: set[str]
) -> None:
    hits = await memory_store.search_active(query, limit=8)

    assert hits, query
    assert hits[0].object in expected, (query, hits[0].object)


@pytest.mark.parametrize(
    "query",
    ["我喜欢喝什么", "我平时喜欢喝什么", "我最近喜欢喝什么", "我想喝点什么"],
)
async def test_drink_questions_keep_the_unmarked_iced_americano(
    memory_store: CognitionStore, query: str
) -> None:
    hits = await memory_store.search_active(query, limit=8)

    assert "冰美式" in {item.object for item in hits}, query


@pytest.mark.parametrize("query", ["我喜欢吃什么", "我平时喜欢吃什么"])
async def test_food_questions_include_hotpot(memory_store: CognitionStore, query: str) -> None:
    hits = await memory_store.search_active(query, limit=8)

    assert "火锅" in {item.object for item in hits}, query


@pytest.mark.parametrize("query", ["我讨厌吃什么", "我不喜欢吃什么"])
async def test_dislike_food_questions_include_cilantro(
    memory_store: CognitionStore, query: str
) -> None:
    hits = await memory_store.search_active(query, limit=8)

    assert "香菜" in {item.object for item in hits}, query


def _fact(key: str, predicate: str, obj: str) -> Assertion:
    return Assertion(
        id=key,
        subject="user",
        predicate=predicate,
        object=obj,
        confidence=1.0,
        status="active",
        source_evidence_id=f"ev-{key}",
        created_at="2026-11-22T00:00:00+00:00",
        updated_at="2026-11-22T00:00:00+00:00",
    )


def test_color_question_still_rejects_non_color_objects() -> None:
    facts = [
        _fact("coffee", "likes", "咖啡"),
        _fact("running", "likes", "跑步"),
        _fact("blue", "likes", "蓝色"),
    ]

    assert [item.id for item in facts_for_query("我喜欢什么颜色", facts)] == ["blue"]


def test_query_encoding_keeps_eating_and_drinking_apart() -> None:
    drink = encode_query_for_embedding("我喜欢喝什么")
    plain = encode_query_for_embedding("我喜欢什么")

    assert drink != plain
    assert "喝" in drink
    assert "喜欢" in plain


def test_city_question_has_no_granularity_gap() -> None:
    gap = granularity_gap("lives_in", "我住在哪个城市", "杭州")

    assert gap is None
    payload = json.loads(
        render_memory_fact(
            subject="user",
            predicate="lives_in",
            object_value="杭州",
            confidence=1.0,
            source_evidence_id="ev-home",
            recorded_at="2026-11-22T00:00:00+00:00",
            granularity_gap=gap,
        )
    )
    assert "g" not in payload


def test_neighborhood_question_marks_the_unknown_recorded_level() -> None:
    gap = granularity_gap("lives_in", "我住在哪个小区", "杭州")

    assert gap == GranularityGap(asked_level="neighborhood", recorded_level=None)
    payload = json.loads(
        render_memory_fact(
            subject="user",
            predicate="lives_in",
            object_value="杭州",
            confidence=1.0,
            source_evidence_id="ev-home",
            recorded_at="2026-11-22T00:00:00+00:00",
            granularity_gap=gap,
        )
    )
    assert "未记录到『小区』级" in payload["g"]
    assert "记录值没有声明层级" in payload["g"]
    assert "记录粒度" not in payload["g"]


async def test_three_absences_carry_distinct_diagnoses(memory_store: CognitionStore) -> None:
    slot_missing = await memory_store.search_active_with_diagnosis("我对什么敏感")
    assert slot_missing.selected == ()
    assert slot_missing.diagnosis.predicate == "sensitive_to"
    assert slot_missing.diagnosis.predicate_row_count == 0

    reading_missing = await memory_store.search_active_with_diagnosis("她血压多少")
    assert reading_missing.selected == ()
    assert reading_missing.diagnosis.predicate is None

    qualified = await memory_store.search_active_with_diagnosis("我喜欢喝什么")
    assert qualified.selected
    assert qualified.diagnosis.qualifier_present is True
    assert qualified.diagnosis.qualifier_unverifiable is True
