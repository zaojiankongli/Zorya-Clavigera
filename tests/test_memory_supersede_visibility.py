"""P0-3: the supersede chain reaches the model (survey §3.1 P0-3).

"被什么推翻" was recorded (assertions.superseded_by) but never SHOWN: a
historical query answered "她曾经喜欢X" with no way to add "后来改成了Y".
The chain already exists in the database; this slice makes it travel:
projection -> Assertion -> render payload ("sup"), so a time question can be
answered from the fact the model already holds.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.cognition.store import CognitionStore
from sora.runtime.context import render_memory_fact
from sora.store import apply_migrations, create_engine, dispose_engine

REPO = Path(__file__).resolve().parents[1]


def test_columns_expose_superseded_by() -> None:
    """The retrieval projection carries the superseding id."""

    from sora.cognition.retrieval import _COLUMNS

    assert "a.superseded_by" in _COLUMNS, (
        "the projection does not carry the supersede link"
    )


def test_assertion_carries_superseded_by() -> None:
    """The dataclass round-trips it (the model payload needs the value)."""

    import dataclasses

    from sora.cognition.store import Assertion

    fields = {f.name for f in dataclasses.fields(Assertion)}
    assert "superseded_by" in fields


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


@pytest_asyncio.fixture
async def store(engine: AsyncEngine):
    from sora.application.conversation import ConversationStore

    cs = ConversationStore(engine)
    await cs.ensure_schema()
    return cs


@pytest_asyncio.fixture
async def cog(engine: AsyncEngine):
    return CognitionStore(engine)


async def test_a_superseded_answer_names_what_replaced_it(
    store: Any, cog: CognitionStore
) -> None:
    """Historical query: the superseded fact carries its successor's id."""

    ev1 = await cog.append_evidence(content="我住在上海", source="test")
    first = await cog.upsert_assertion(
        subject="user",
        predicate="lives_in",
        object="上海",
        source_evidence_id=str(ev1),
        confidence=1.0,
    )
    assert first is not None
    ev2 = await cog.append_evidence(content="我搬到北京了", source="test")
    second = await cog.upsert_assertion(
        subject="user",
        predicate="lives_in",
        object="北京",
        source_evidence_id=str(ev2),
        confidence=1.0,
    )
    assert second is not None

    from sora.cognition.retrieval import retrieve_assertions

    # Time-ordered queries return exactly ONE fact by design (earliest for
    # 以前/最早): the singular historical answer. The chain must ride on it.
    assertions, _trace = await retrieve_assertions(
        store._engine, "以前落脚在哪", limit=8
    )
    assert len(assertions) == 1, assertions
    old = assertions[0]
    assert old.object == "上海"
    assert old.status == "superseded"
    assert old.superseded_by == second.id, (
        "the superseded fact does not carry what replaced it"
    )


def test_the_model_payload_names_the_successor() -> None:
    """render_memory_fact writes the successor's display into the payload."""

    payload = json.loads(
        render_memory_fact(
            subject="user",
            predicate="likes_drink",
            object_value="咖啡",
            confidence=1.0,
            source_evidence_id="ev1",
            recorded_at="2026-01-01T00:00:00+00:00",
            superseded_by_display="user:likes_drink=茶",
        )
    )
    assert payload.get("sup") == "user:likes_drink=茶"


def test_the_runtime_renders_the_successor_into_facts() -> None:
    """The wiring gate: _render_fact must pass the successor display.

    A perfect helper with no caller is the B4 lesson: the capability exists,
    the product does not. This pins the call, not just the parameter.
    """

    source = (REPO / "core" / "src" / "sora" / "runtime" / "runs.py").read_text(
        encoding="utf-8"
    )
    assert "superseded_by_display=successor" in source, (
        "the runtime renders facts without the supersede chain"
    )
    assert "successor_displays" in source, "no successor display map is built"


def test_an_active_fact_carries_no_successor() -> None:
    """An active fact must not grow a sup field -- absence is the honest shape."""

    payload = json.loads(
        render_memory_fact(
            subject="user",
            predicate="likes_drink",
            object_value="茶",
            confidence=1.0,
            source_evidence_id="ev2",
            recorded_at="2026-01-02T00:00:00+00:00",
        )
    )
    assert "sup" not in payload


class _CapturingModel:
    """Captures the assembled system prompt; replies with one fixed sentence."""

    profile_id = "test"

    def __init__(self) -> None:
        self.systems: list[str] = []

    async def stream(self, *, system, history, user_text, tools=None, **_kw):
        self.systems.append(system)
        from sora.ports.model import ModelChunk

        yield ModelChunk(text="你以前住在上海。", done=True)


async def test_time_ordered_query_names_the_successor_when_it_is_not_in_the_slot(
    store: Any, cog: CognitionStore
) -> None:
    """时间序查询（earliest）只带回被推翻的那条事实，active 后继不在槽内——
    2026-11-06 的修复按 id 补查后继的展示形式，sup 在目标场景才真正产出。
    没有这次补查，sup 在本测试的断言里就是 None（时间序 sup 字段是死代码）。
    """

    from sora.ports.model import ModelChunk
    from sora.runtime.runs import RunController

    ev1 = await cog.append_evidence(content="我住在上海", source="test")
    await cog.upsert_assertion(
        subject="user", predicate="lives_in", object="上海",
        source_evidence_id=str(ev1), confidence=1.0,
    )
    ev2 = await cog.append_evidence(content="我搬到北京了", source="test")
    second = await cog.upsert_assertion(
        subject="user", predicate="lives_in", object="北京",
        source_evidence_id=str(ev2), confidence=1.0,
    )

    class _Model:
        profile_id = "test"
        supports_tools = False

        def __init__(self) -> None:
            self.systems: list[str] = []

        async def stream(self, *, system, history, user_text, tools=None, **_kw):
            self.systems.append(system)
            yield ModelChunk(text="你以前住在上海。", done=True)

    model = _Model()

    async def _emit(_type: str, _payload: dict[str, Any]) -> None:
        return None

    runs = RunController(store, model, emit=_emit, cognition=cog)
    started = await runs.send(conversation_id=None, text="以前落脚在哪")
    await runs._active[started["run_id"]].task

    system_prompt = model.systems[0]
    assert "上海" in system_prompt, "被推翻的事实必须在上下文里"
    # 后继不在检索槽内：sup 的展示形式来自 explain 的按 id 补查。
    assert "user:lives_in=北京" in system_prompt, (
        "时间序查询的后继展示没有经 explain 补查进入 payload"
    )
    assert second.id not in system_prompt
