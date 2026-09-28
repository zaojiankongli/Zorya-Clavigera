from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.conversation import ConversationStore
from sora.cognition.store import Assertion
from sora.ports.model import ModelChunk
from sora.runtime.context import ContextBudgetProfile, ContextBudgetProfileRegistry
from sora.runtime.prompt import PromptAssemblyRegistry
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


class _CapturingModel:
    profile_id = "runtime-context-test-model"
    supports_tools = False

    def __init__(self) -> None:
        self.systems: list[str] = []

    async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
        self.systems.append(str(kwargs["system"]))
        yield ModelChunk(text="收到。", done=True)


class _FakeCognition:
    def __init__(self, assertions: list[Assertion]) -> None:
        self.assertions = assertions

    async def prompt_nickname(self, fallback: str | None) -> str | None:
        return fallback

    async def search_active_with_trace(
        self,
        _query: str,
        limit: int = 8,
        *,
        interpreted_as: str | None = None,
    ) -> tuple[list[Assertion], None]:
        del interpreted_as
        return self.assertions[:limit], None


@pytest_asyncio.fixture
async def runtime_context(tmp_path: Path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    model = _CapturingModel()
    traces: list[dict[str, object]] = []
    assertions = [
        Assertion(
            id="important",
            subject="user",
            predicate="likes",
            object="茶",
            confidence=0.95,
            status="active",
            source_evidence_id="evidence-important",
            created_at="2026-01-01T00:00:00+00:00",
            updated_at="2026-01-01T00:00:00+00:00",
            importance_level=1,
        ),
        Assertion(
            id="routine",
            subject="user",
            predicate="likes",
            object="水",
            confidence=0.5,
            status="active",
            source_evidence_id="evidence-routine",
            created_at="2026-01-01T00:00:00+00:00",
            updated_at="2026-01-01T00:00:00+00:00",
            importance_level=0,
        ),
    ]
    runs = RunController(
        store,
        model,
        lambda _kind, _payload: asyncio.sleep(0),
        cognition=_FakeCognition(assertions),
        prompt_registry=PromptAssemblyRegistry.from_specs(()),
        # Budget must land between "base + memory.policy + important" (~171 est.
        # tokens with the current persona prompt) and the same plus "routine"
        # (~193). The persona prompt feeds the base cost, so prompt rewrites
        # may need this number rebalanced.
        context_profile_registry=ContextBudgetProfileRegistry.from_profiles(
            (ContextBudgetProfile("runtime-test", 180),)
        ),
        context_profile_id="runtime-test",
        context_trace_sink=traces.append,
    )
    try:
        yield runs, model, traces
    finally:
        for run_id in list(runs._active):
            await runs.cancel(run_id)
        await dispose_engine(engine)


@pytest.mark.asyncio
async def test_run_controller_publishes_content_free_final_context_trace(runtime_context) -> None:
    runs, model, traces = runtime_context
    started = await runs.send(conversation_id=None, text="我喜欢什么？")
    active = runs._active.get(started["run_id"])
    if active is not None:
        await asyncio.wait_for(active.task, timeout=5)

    assert model.systems
    assert traces
    trace = traces[-1]
    assert trace["profile_id"] == "runtime-test"
    assert "memory.policy" in trace["included_ids"]
    assert "assertion:important" in trace["included_ids"]
    assert "assertion:routine" in trace["dropped_ids"]
    assert trace["budget_status"] in {"within_budget", "required_overflow"}
    assert all("content" not in item for item in trace["items"])


@pytest.mark.asyncio
async def test_context_trace_sink_failure_does_not_fail_the_turn(runtime_context) -> None:
    runs, model, _traces = runtime_context
    runs._context_trace_sink = lambda _trace: (_ for _ in ()).throw(
        RuntimeError("telemetry unavailable")
    )

    started = await runs.send(conversation_id=None, text="你好")
    active = runs._active.get(started["run_id"])
    if active is not None:
        await asyncio.wait_for(active.task, timeout=5)

    assert model.systems
