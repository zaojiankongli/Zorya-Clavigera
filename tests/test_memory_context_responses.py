from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager

import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore
from sora.cognition.store import CognitionStore
from sora.cognition.world import Metacognition
from sora.ports.model import ModelChunk
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


class _CapturingModel:
    profile_id = "memory-response-test"
    supports_tools = False

    def __init__(self) -> None:
        self.systems: list[str] = []

    async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
        self.systems.append(str(kwargs["system"]))
        yield ModelChunk(text="收到。", done=True)


class _PickPredicate:
    """决策模型替身：总是选中测试给定的谓词。"""

    def __init__(self, predicate: str) -> None:
        self.predicate = predicate

    async def decide(self, _query: str, questions: list[dict]) -> list[list[float]]:
        options = questions[0]["options"]
        return [[1.0 if option == self.predicate else 0.0 for option in options]]


@asynccontextmanager
async def _runs_with_facts(tmp_path, facts: tuple[tuple[str, str], ...]):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    cog = CognitionStore(engine)
    model = _CapturingModel()

    async def emit(_kind: str, _payload: dict) -> None:
        return None

    runs = RunController(
        store,
        model,
        emit,
        cognition=cog,
        metacog=Metacognition(engine),
    )
    for predicate, obj in facts:
        evidence = await cog.append_evidence(content=f"我喜欢{obj}", source="test")
        await cog.upsert_assertion(
            subject="user",
            predicate=predicate,
            object=obj,
            source_evidence_id=evidence,
        )
    try:
        yield engine, store, cog, model, runs
    finally:
        for rid in list(runs._active):
            await runs.cancel(rid)
        await dispose_engine(engine)


@pytest_asyncio.fixture
async def env(tmp_path):
    async with _runs_with_facts(tmp_path, (("likes", "冰美式"),)) as built:
        yield built


@pytest_asyncio.fixture
async def running_env(tmp_path):
    async with _runs_with_facts(tmp_path, (("likes", "跑步"),)) as built:
        yield built


async def _send(runs: RunController, text: str) -> None:
    started = await runs.send(conversation_id=None, text=text)
    active = runs._active.get(started["run_id"])
    if active:
        await asyncio.wait_for(active.task, timeout=5)


def _context_of(trace_json: str) -> dict:
    return json.loads(trace_json)[-1]["context"]


async def _latest_context(engine, query: str) -> dict:
    async with engine.connect() as conn:
        trace_json = (
            await conn.execute(
                text(
                    "SELECT candidates_json FROM memory_retrieval_traces "
                    "WHERE query = :q AND candidates_json LIKE '%\"context\"%' "
                    "ORDER BY rowid DESC LIMIT 1"
                ),
                {"q": query},
            )
        ).scalar_one()
    return _context_of(trace_json)


async def test_three_absences_get_three_different_prompt_policies(env) -> None:
    _, _, _, model, runs = env

    await _send(runs, "我养了什么")
    await _send(runs, "她血压多少")
    await _send(runs, "我喜欢喝什么")

    slot_missing, reading_missing, qualifier = model.systems[-3:]
    assert "这类记忆没有记录，明确说没记过，不要编造，也不要反问" in slot_missing
    assert "先向用户确认在问哪一类记忆，不要凭相似内容猜测" in reading_missing
    assert "用这一组事实回答，并说明限定词没有记录" in qualifier
    assert "冰美式" in qualifier


async def test_empty_slot_opens_the_decision_channel_and_retry_fills_context(env) -> None:
    engine, _, _, model, runs = env
    runs._decision = _PickPredicate("likes")

    await _send(runs, "我讨厌吃什么")

    assert "冰美式" in model.systems[-1]
    async with engine.connect() as conn:
        trace_json = (
            await conn.execute(
                text(
                    "SELECT candidates_json FROM memory_retrieval_traces "
                    "WHERE query = :q ORDER BY rowid DESC LIMIT 1"
                ),
                {"q": "我讨厌吃什么"},
            )
        ).scalar_one()
    context = _context_of(trace_json)
    assert context["diagnosis"]["predicate"] == "likes"
    assert context["diagnosis"]["predicate_row_count"] >= 1
    assert context["diagnosis"]["answerable_row_count"] >= 1


async def test_search_active_with_diagnosis_reports_empty_slots_and_qualifiers(env) -> None:
    _, _, cog, _, _ = env

    empty = await cog.search_active_with_diagnosis("我养了什么")
    assert empty.selected == ()
    assert empty.diagnosis.predicate == "has_pet"
    assert empty.diagnosis.predicate_row_count == 0

    qualified = await cog.search_active_with_diagnosis("我喜欢喝什么")
    assert [item.object for item in qualified.selected] == ["冰美式"]
    assert qualified.diagnosis.qualifier_present is True
    assert qualified.diagnosis.qualifier_unverifiable is True


async def test_unanswerable_slot_with_existing_rows_asks_for_clarification(
    running_env,
) -> None:
    engine, _, _, model, runs = running_env

    await _send(runs, "我喜欢什么运动")

    prompt = model.systems[-1]
    assert "没记过" not in prompt
    assert "问句没有被读成可答的槽位" in prompt
    context = await _latest_context(engine, "我喜欢什么运动")
    assert context["diagnosis"]["predicate_row_count"] == 1
    assert context["diagnosis"]["answerable_row_count"] == 0


async def test_empty_retry_keeps_first_reading_and_records_the_second(
    running_env,
) -> None:
    engine, _, _, _, runs = running_env
    runs._decision = _PickPredicate("works_as")

    await _send(runs, "我讨厌吃什么")

    context = await _latest_context(engine, "我讨厌吃什么")
    assert context["interpreted_as"] is None
    assert context["retry_interpreted_as"] == "做什么工作"
    assert context["query_intent"]["profile_id"] == "lexical"
    assert context["diagnosis"]["predicate"] == "dislikes"
    assert context["diagnosis"]["predicate_only"] is True
    assert context["diagnosis"]["predicate_row_count"] == 0
    assert context["facts"] == []
