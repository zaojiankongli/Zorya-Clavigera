"""独立验收：自建夹具经公共检索入口与真实运行时回合核对记忆查询理解。"""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.conversation import ConversationStore
from sora.cognition.candidate_scope import VectorCandidateScope
from sora.cognition.indexing import EmbeddingIndexStore
from sora.cognition.object_scope import GranularityGap, granularity_gap
from sora.cognition.retrieval import encode_query_for_embedding, retrieve_assertions
from sora.cognition.store import CognitionStore
from sora.cognition.world import Metacognition
from sora.ports.model import ModelChunk
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine

FACTS = (
    ("name", "阿策"),
    ("lives_in", "杭州"),
    ("works_as", "后端工程师"),
    ("has_pet", "一只叫年糕的猫"),
    ("pet_name", "年糕"),
    ("upcoming_plan", "今年把日语考过 N2"),
    ("likes", "冰美式"),
    ("likes", "半糖奶茶"),
    ("likes", "乌龙茶"),
    ("likes", "咖啡"),
    ("likes", "跑步"),
    ("likes", "火锅"),
    ("likes", "蓝色"),
    ("likes", "钢琴"),
    ("dislikes", "香菜"),
    ("dislikes", "加班"),
    ("dislikes", "拥挤的地铁"),
)

LIKE_VALUES = {value for predicate, value in FACTS if predicate == "likes"}
DISLIKE_VALUES = {value for predicate, value in FACTS if predicate == "dislikes"}
DRINK_VALUES = {"冰美式", "半糖奶茶", "乌龙茶", "咖啡"}

DAILY_QUESTIONS = (
    ("我叫什么", {"阿策"}),
    ("我住在哪儿", {"杭州"}),
    ("我住在哪个城市", {"杭州"}),
    ("我做什么工作的", {"后端工程师"}),
    ("我养了什么", {"一只叫年糕的猫"}),
    ("我家猫叫什么", {"年糕"}),
    ("我最近有什么计划", {"今年把日语考过 N2"}),
    ("我喜欢什么", LIKE_VALUES),
    ("我喜欢喝什么", DRINK_VALUES),
    ("我喜欢吃什么", {"火锅"}),
    ("我平时喜欢喝什么", DRINK_VALUES),
    ("我平时喜欢吃什么", {"火锅"}),
    ("我讨厌什么", DISLIKE_VALUES),
    ("我讨厌吃什么", {"香菜"}),
    ("我不喜欢什么", DISLIKE_VALUES),
    ("我不喜欢吃什么", {"香菜"}),
    ("我最近喜欢喝什么", DRINK_VALUES),
    ("我想喝点什么", DRINK_VALUES),
)


async def _seed(store: CognitionStore, facts: tuple[tuple[str, str], ...]) -> None:
    for predicate, value in facts:
        evidence = await store.append_evidence(content=f"我说过 {value}", source="test")
        await store.upsert_assertion(
            subject="user",
            predicate=predicate,
            object=value,
            source_evidence_id=evidence,
        )


@pytest_asyncio.fixture
async def memory_env(tmp_path: Path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    store = CognitionStore(engine)
    await _seed(store, FACTS)
    yield engine, store
    await dispose_engine(engine)


@pytest.mark.parametrize(("query", "expected"), DAILY_QUESTIONS)
async def test_every_daily_question_returns_its_answer_first(
    memory_env, query: str, expected: set[str]
) -> None:
    _engine, store = memory_env
    hits = await store.search_active(query, limit=8)

    assert hits, query
    assert hits[0].object in expected, (query, [item.object for item in hits])


@pytest.mark.parametrize(
    "query",
    ["我喜欢喝什么", "我平时喜欢喝什么", "我最近喜欢喝什么", "我想喝点什么"],
)
async def test_drink_questions_keep_the_unmarked_iced_americano(memory_env, query: str) -> None:
    _engine, store = memory_env
    hits = await store.search_active(query, limit=8)

    assert "冰美式" in {item.object for item in hits}, query
    assert hits[0].object in DRINK_VALUES, (query, hits[0].object)


async def test_color_question_rejects_non_color_objects(memory_env) -> None:
    engine, _store = memory_env
    selected, _trace_id = await retrieve_assertions(
        engine, "我喜欢什么颜色", limit=8, trace_mode="ephemeral"
    )

    assert [item.object for item in selected] == ["蓝色"]


def test_drink_and_food_queries_encode_differently() -> None:
    drink = encode_query_for_embedding("我喜欢喝什么")
    food = encode_query_for_embedding("我喜欢吃什么")
    plain = encode_query_for_embedding("我喜欢什么")

    assert drink != plain
    assert food != plain
    assert drink != food
    assert "喝" in drink
    assert "吃" in food


@pytest.mark.parametrize(
    ("query", "object_value", "expected"),
    [
        ("我住在哪个城市", "杭州", None),
        ("我住在哪个小区", "杭州", GranularityGap(asked_level="neighborhood", recorded_level=None)),
        ("我住在哪个城市", "阳光小区", None),
    ],
)
def test_granularity_gap_only_marks_an_unrecorded_asked_level(
    query: str, object_value: str, expected: GranularityGap | None
) -> None:
    assert granularity_gap("lives_in", query, object_value) == expected


class PromptCapturingModel:
    profile_id = "independent-acceptance-model"
    supports_tools = False

    def __init__(self) -> None:
        self.systems: list[str] = []

    async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
        self.systems.append(str(kwargs["system"]))
        yield ModelChunk(text="收到。", done=True)


@asynccontextmanager
async def _runtime(tmp_path: Path, facts: tuple[tuple[str, str], ...]):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    cog = CognitionStore(engine)
    model = PromptCapturingModel()

    async def emit(_kind: str, _payload: dict) -> None:
        return None

    runs = RunController(
        conversations,
        model,
        emit,
        cognition=cog,
        metacog=Metacognition(engine),
    )
    await _seed(cog, facts)
    try:
        yield runs, model, cog
    finally:
        for run_id in list(runs._active):
            await runs.cancel(run_id)
        await dispose_engine(engine)


async def _send(runs: RunController, text: str) -> None:
    started = await runs.send(conversation_id=None, text=text)
    active = runs._active.get(started["run_id"])
    if active:
        await asyncio.wait_for(active.task, timeout=15)


def _memory_facts(system: str) -> list[dict[str, object]]:
    facts: list[dict[str, object]] = []
    for line in system.splitlines():
        stripped = line.strip()
        if stripped.startswith('{"s":'):
            facts.append(json.loads(stripped))
    return facts


async def test_runtime_prompt_marks_only_the_unknown_neighborhood_level(tmp_path: Path) -> None:
    async with _runtime(tmp_path / "home", (("lives_in", "杭州"),)) as (runs, model, _cog):
        await _send(runs, "我住在哪个城市")
        city_facts = [
            item for item in _memory_facts(model.systems[-1]) if item.get("p") == "lives_in"
        ]
        assert city_facts and "g" not in city_facts[-1]

        await _send(runs, "我住在哪个小区")
        neighborhood_facts = [
            item for item in _memory_facts(model.systems[-1]) if item.get("p") == "lives_in"
        ]
        assert neighborhood_facts
        gap_text = str(neighborhood_facts[-1]["g"])
        assert "未记录到『小区』级" in gap_text
        assert "记录值没有声明层级" in gap_text
        assert "记录粒度" not in gap_text


async def test_runtime_prompt_has_no_gap_when_recorded_value_is_finer(tmp_path: Path) -> None:
    async with _runtime(tmp_path / "finer", (("lives_in", "阳光小区"),)) as (runs, model, _cog):
        await _send(runs, "我住在哪个城市")
        facts = [item for item in _memory_facts(model.systems[-1]) if item.get("p") == "lives_in"]
        assert facts and "g" not in facts[-1]


async def test_three_absences_reach_the_turn_prompt_as_three_policies(tmp_path: Path) -> None:
    async with _runtime(tmp_path / "absences", (("likes", "冰美式"),)) as (runs, model, _cog):
        await _send(runs, "我养了什么")
        await _send(runs, "她血压多少")
        await _send(runs, "我喜欢喝什么")

        slot_missing, reading_missing, qualifier = model.systems[-3:]
        assert "这类记忆没有记录，明确说没记过，不要编造，也不要反问" in slot_missing
        assert "先向用户确认在问哪一类记忆，不要凭相似内容猜测" in reading_missing
        assert "用这一组事实回答，并说明限定词没有记录" in qualifier
        assert "冰美式" in qualifier
        assert len({slot_missing, reading_missing, qualifier}) == 3


async def test_unanswerable_slot_with_existing_rows_asks_for_clarification(
    tmp_path: Path,
) -> None:
    async with _runtime(tmp_path / "unanswerable", (("likes", "跑步"),)) as (runs, model, cog):
        await _send(runs, "我喜欢什么运动")

        prompt = model.systems[-1]
        assert "没记过" not in prompt
        assert "问句没有被读成可答的槽位" in prompt
        assert "也不要说没有记录" in prompt

        result = await cog.search_active_with_diagnosis("我喜欢什么运动")
        assert result.selected == ()
        assert result.diagnosis.predicate == "likes"
        assert result.diagnosis.predicate_row_count == 1
        assert result.diagnosis.answerable_row_count == 0


class FixedEmbedding:
    """确定性向量表的端口替身：按文本包含的词返回固定向量。"""

    def __init__(self, table: dict[str, list[float]]) -> None:
        self._table = table

    async def embed(self, text_value: str) -> list[float]:
        for needle, vector in self._table.items():
            if needle in text_value:
                return vector
        return [0.0, 1.0]

    async def embed_many(self, texts: list[str]) -> list[list[float]]:
        return [await self.embed(text) for text in texts]

    async def aclose(self) -> None:
        return None


async def test_vector_active_space_cannot_bypass_a_complete_color_scope(
    tmp_path: Path,
) -> None:
    from sora.config import PROVIDER_STATUS

    engine = await create_engine(tmp_path / "vector.db")
    await apply_migrations(engine)
    try:
        cog = CognitionStore(engine)
        embedding = FixedEmbedding(
            {"咖啡": [1.0, 0.0], "跑步": [0.95, 0.05], "蓝色": [0.8, 0.2]}
        )
        index = EmbeddingIndexStore(engine, cognition=cog, embedding=embedding)
        await index.ensure_space()
        ids: dict[str, str] = {}
        for value in ("咖啡", "跑步", "蓝色"):
            evidence = await cog.append_evidence(content=f"我喜欢{value}", source="test")
            assertion = await cog.upsert_assertion(
                subject="user",
                predicate="likes",
                object=value,
                source_evidence_id=evidence,
            )
            assert assertion is not None
            ids[value] = assertion.id

        PROVIDER_STATUS["embedding"] = "configured"
        try:
            await index.enqueue_from_assertions(list(ids.values()))
            await index.drain_outbox()
            hits = await index.vector_candidate_hits(
                "我喜欢什么颜色",
                candidate_scope=VectorCandidateScope.active_space(),
                query_vector=[1.0, 0.0],
            )
        finally:
            PROVIDER_STATUS["embedding"] = "disabled"

        assert [hit.id for hit in hits] == [ids["蓝色"]]
    finally:
        await dispose_engine(engine)
