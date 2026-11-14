from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.conversation import ConversationStore
from sora.ports.model import ModelChunk, ModelUsage
from sora.runtime.runs import RunController
from sora.runtime.timing import (
    DEFAULT_RUNTIME_STAGE_REGISTRY,
    RuntimeStageSpec,
    RuntimeTimingRecorder,
    prompt_source_stage_id,
    register_prompt_source_stages,
    summarize_runtime_timing,
)
from sora.store import apply_migrations, create_engine, dispose_engine


def test_runtime_stage_registry_is_ordered_and_immutable() -> None:
    assert DEFAULT_RUNTIME_STAGE_REGISTRY.specs[0].id == "run.preparation"
    assert DEFAULT_RUNTIME_STAGE_REGISTRY.specs[1].id == "prompt.nickname"
    assert DEFAULT_RUNTIME_STAGE_REGISTRY.specs[-1].id == "run.finalization"

    extra = RuntimeStageSpec("custom.stage", 130, "custom", "test-only stage")
    extended = DEFAULT_RUNTIME_STAGE_REGISTRY.register(extra)

    assert all(spec.id != extra.id for spec in DEFAULT_RUNTIME_STAGE_REGISTRY.specs)
    assert extended.specs[-1] is extra
    assert extended.select(("custom.stage",)) == (extra,)
    with pytest.raises(ValueError, match="runtime stage ids must be unique"):
        extended.select(("custom.stage", "custom.stage"))
    with pytest.raises(ValueError, match="unknown runtime stage"):
        extended.select(("missing",))


def test_prompt_source_stages_extend_the_static_registry() -> None:
    extended = register_prompt_source_stages(
        DEFAULT_RUNTIME_STAGE_REGISTRY,
        ("care.prompt_context", "custom.context"),
    )

    assert all(
        prompt_source_stage_id(step_id) in {spec.id for spec in extended.specs}
        for step_id in ("care.prompt_context", "custom.context")
    )
    assert all(
        prompt_source_stage_id(step_id)
        not in {spec.id for spec in DEFAULT_RUNTIME_STAGE_REGISTRY.specs}
        for step_id in ("care.prompt_context", "custom.context")
    )


def test_runtime_timing_recorder_is_content_free_and_idempotent() -> None:
    recorder = RuntimeTimingRecorder(run_id="run-1", model_profile="offline-v1")
    first = recorder.start("model.first_delta")
    first.stop()
    first.stop(status="error")
    second = recorder.start("stream.persistence")
    second.stop()
    trace = recorder.trace(outcome="complete")

    assert trace["trace_type"] == "runtime-timing"
    assert trace["run_id"] == "run-1"
    assert trace["outcome"] == "complete"
    assert trace["counters"] == {}
    assert trace["stages"]
    first_stage = next(
        stage for stage in trace["stages"] if stage["id"] == "model.first_delta"
    )
    assert first_stage["count"] == 1
    assert first_stage["status"] == "complete"
    assert first_stage["total_ms"] >= 0
    assert trace["timeline"]
    assert "content" not in trace
    assert all("text" not in item for item in trace["timeline"])


def test_runtime_timing_summary_keeps_stage_shape_without_run_content() -> None:
    first = RuntimeTimingRecorder(run_id="one", model_profile="offline-v1")
    first.start("history.load").stop()
    second = RuntimeTimingRecorder(run_id="two", model_profile="offline-v1")
    second.start("history.load").stop()

    summary = summarize_runtime_timing(
        [
            first.trace(outcome="complete"),
            second.trace(outcome="cancelled"),
        ]
    )

    assert summary["samples"] == 2
    assert summary["outcomes"] == {"cancelled": 1, "complete": 1}
    assert summary["model_profiles"] == ["offline-v1"]
    history = next(stage for stage in summary["stages"] if stage["id"] == "history.load")
    assert history["samples"] == 2
    assert history["median_occurrences"] == 1
    assert "run_id" not in str(summary)


class _CaptureModel:
    profile_id = "runtime-timing-test"
    supports_tools = False

    async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
        del kwargs
        yield ModelChunk(text="收到。", done=False)
        yield ModelChunk(text="", done=True)


@pytest_asyncio.fixture
async def runtime_timing_fixture(tmp_path: Path):
    engine = await create_engine(tmp_path / "timing.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    traces: list[dict[str, object]] = []
    controller = RunController(
        store,
        _CaptureModel(),
        emit=lambda _kind, _payload: asyncio.sleep(0),
        runtime_timing_sink=traces.append,
    )
    try:
        yield controller, traces
    finally:
        for run_id in list(controller._active):
            await controller.cancel(run_id)
        await dispose_engine(engine)


@pytest.mark.asyncio
async def test_run_preparation_stage_is_observed_before_prompt_stages(
    runtime_timing_fixture,
) -> None:
    controller, traces = runtime_timing_fixture
    started = await controller.send(conversation_id=None, text="准备阶段要有计时")
    await controller._active[started["run_id"]].task

    assert len(traces) == 1  # one recorder per turn, published exactly once
    trace = traces[0]
    assert trace["outcome"] == "complete"
    stage_order = [item["stage_id"] for item in trace["timeline"]]
    # Preparation is the first observed stage of the turn (this fixture has no
    # cognition, so prompt.nickname never runs here).
    assert stage_order[0] == "run.preparation"
    stages = {stage["id"]: stage for stage in trace["stages"]}
    preparation = stages["run.preparation"]
    assert preparation["count"] == 1
    assert preparation["status"] == "complete"
    assert "准备阶段要有计时" not in str(trace)


@pytest.mark.asyncio
async def test_cancelled_turn_closes_preparation_in_single_trace(
    runtime_timing_fixture,
) -> None:
    controller, traces = runtime_timing_fixture
    started = await controller.send(conversation_id=None, text="取消也不要留尾巴")
    run_id = started["run_id"]
    task_entry = controller._active.get(run_id)
    await controller.cancel(run_id)
    if task_entry is not None:
        try:
            await task_entry.task
        except asyncio.CancelledError:
            pass

    assert len(traces) == 1
    trace = traces[0]
    assert trace["outcome"] == "cancelled"
    preparation = next(
        stage for stage in trace["stages"] if stage["id"] == "run.preparation"
    )
    assert preparation["status"] in {"complete", "cancelled"}


@pytest.mark.asyncio
async def test_preparation_failure_publishes_closed_error_trace(
    runtime_timing_fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    controller, traces = runtime_timing_fixture

    async def broken_insert_evidence(**kwargs):  # type: ignore[no-untyped-def]
        raise RuntimeError("evidence store unavailable")

    monkeypatch.setattr(controller._store, "insert_evidence", broken_insert_evidence)
    with pytest.raises(RuntimeError, match="evidence store unavailable"):
        await controller.send(conversation_id=None, text="准备失败也要收口")

    assert len(traces) == 1
    trace = traces[0]
    assert trace["outcome"] == "error"
    preparation = next(
        stage for stage in trace["stages"] if stage["id"] == "run.preparation"
    )
    assert preparation["status"] == "error"


@pytest.mark.asyncio
async def test_model_error_publishes_single_trace_with_closed_preparation(
    tmp_path: Path,
) -> None:
    class _FailingModel:
        profile_id = "runtime-timing-failing"
        supports_tools = False

        async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
            del kwargs
            raise RuntimeError("model unavailable")
            yield ModelChunk(text="", done=True)

    engine = await create_engine(tmp_path / "timing-fail.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    traces: list[dict[str, object]] = []
    controller = RunController(
        store,
        _FailingModel(),
        emit=lambda _kind, _payload: asyncio.sleep(0),
        runtime_timing_sink=traces.append,
    )
    try:
        started = await controller.send(conversation_id=None, text="模型挂掉也要一条 trace")
        try:
            await controller._active[started["run_id"]].task
        except RuntimeError:
            pass
    finally:
        for run_id in list(controller._active):
            await controller.cancel(run_id)
        await dispose_engine(engine)

    assert len(traces) == 1
    trace = traces[0]
    assert trace["outcome"] == "error"
    preparation = next(
        stage for stage in trace["stages"] if stage["id"] == "run.preparation"
    )
    assert preparation["status"] == "complete"


@pytest.mark.asyncio
async def test_run_controller_publishes_runtime_stage_trace(runtime_timing_fixture) -> None:
    controller, traces = runtime_timing_fixture
    started = await controller.send(conversation_id=None, text="不要把正文写进 trace")
    await controller._active[started["run_id"]].task

    assert len(traces) == 1
    trace = traces[0]
    assert trace["outcome"] == "complete"
    assert trace["model_profile"] == "runtime-timing-test"
    stages = {stage["id"]: stage for stage in trace["stages"]}
    assert stages["prompt.source_assembly"]["status"] == "complete"
    assert stages["prompt.source.care.prompt_context"]["count"] == 1
    assert stages["context.preselection"]["count"] == 1
    assert stages["context.selection"]["count"] == 1
    assert stages["history.load"]["status"] == "complete"
    assert stages["model.first_delta"]["status"] == "complete"
    # A short successful reply is persisted by the atomic terminal write, so
    # there is no intermediate append to observe in stream.persistence.
    assert stages["stream.persistence"]["status"] == "not_run"
    assert stages["run.finalization"]["status"] == "complete"
    assert "不要把正文写进 trace" not in str(trace)
    assert "收到。" not in str(trace)


@pytest.mark.asyncio
async def test_the_observation_window_reads_the_turns_elapsed_ms(
    runtime_timing_fixture,
) -> None:
    """观测窗口的 at_ms 就是 timing trace 已经量好的 elapsed_ms。

    窗口回答「这一回合花了多久」；发布点不带这个数时，每一回合都以 0.0
    进窗口，诊断页读到的是一个恒定的假读数。
    """

    from sora.runtime.turn_diagnostics import TurnDiagnosticsWindow
    from sora.runtime.turn_observation import DEFAULT_TURN_OBSERVATIONS

    controller, traces = runtime_timing_fixture
    window = TurnDiagnosticsWindow()
    window.subscribe_to(DEFAULT_TURN_OBSERVATIONS)
    started = await controller.send(conversation_id=None, text="回合耗时要进观测窗口")
    await controller._active[started["run_id"]].task

    assert len(traces) == 1
    snapshot = window.snapshot()
    assert snapshot["turns_seen"] == 1
    turn = snapshot["turns"][0]
    assert turn["run_id"] == started["run_id"]
    assert turn["at_ms"] == traces[0]["elapsed_ms"]
    assert turn["at_ms"] > 0


@pytest.mark.asyncio
async def test_runtime_timing_sink_failure_does_not_fail_turn(runtime_timing_fixture) -> None:
    controller, _traces = runtime_timing_fixture
    controller._runtime_timing_sink = lambda _trace: (_ for _ in ()).throw(
        RuntimeError("telemetry unavailable")
    )

    started = await controller.send(conversation_id=None, text="你好")
    await controller._active[started["run_id"]].task

    run = await controller._store.get_run(started["run_id"])
    assert run is not None
    assert run.status == "complete"

class _UsageModel:
    """Terminal chunk carries usage; the cached count is what we watch."""

    profile_id = "runtime-timing-test"
    supports_tools = False

    def __init__(self, cached: int | None) -> None:
        self._cached = cached

    async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
        del kwargs
        yield ModelChunk(text="收到。", done=False)
        yield ModelChunk(
            text="",
            done=True,
            usage=ModelUsage(
                input_tokens=1200,
                output_tokens=40,
                tokens_are_exact=True,
                cached_input_tokens=self._cached,
            ),
        )


async def _timing_trace_for(cached: int | None) -> dict[str, object]:
    engine = await create_engine(
        Path(tempfile.mkdtemp(prefix="sora-timing-cache-")) / "timing.db"
    )
    await apply_migrations(engine)
    store = ConversationStore(engine)
    traces: list[dict[str, object]] = []
    controller = RunController(
        store,
        _UsageModel(cached),
        emit=lambda _kind, _payload: asyncio.sleep(0),
        runtime_timing_sink=traces.append,
    )
    try:
        started = await controller.send(conversation_id=None, text="缓存计数要进 trace")
        await controller._active[started["run_id"]].task
        assert len(traces) == 1
        return traces[0]
    finally:
        await dispose_engine(engine)


@pytest.mark.asyncio
async def test_prompt_cache_hit_count_reaches_the_timing_trace() -> None:
    """A provider that reports cache hits publishes them, and only as counters."""

    trace = await _timing_trace_for(cached=1000)
    counters = trace["counters"]
    assert isinstance(counters, dict)
    assert counters["prompt_cache_reported"] == 1
    assert counters["prompt_cache_hit_tokens"] == 1000
    assert counters["prompt_cache_hit_rounds"] == 1


@pytest.mark.asyncio
async def test_reported_miss_is_not_the_same_trace_as_no_report() -> None:
    """The distinction that keeps a hit-rate gate honest.

    ``prompt_cache_reported`` is the denominator: it counts the rounds whose
    provider actually told us a cached-token number. A reported miss raises the
    denominator with no numerator; an unreporting provider raises neither, so
    "no cache to hit" can never be read as "cache missed every time".
    """

    miss = await _timing_trace_for(cached=0)
    miss_counters = miss["counters"]
    assert isinstance(miss_counters, dict)
    assert miss_counters["prompt_cache_reported"] == 1
    assert "prompt_cache_hit_tokens" not in miss_counters
    assert "prompt_cache_hit_rounds" not in miss_counters

    silent = await _timing_trace_for(cached=None)
    silent_counters = silent["counters"]
    assert isinstance(silent_counters, dict)
    assert "prompt_cache_reported" not in silent_counters
    assert "prompt_cache_hit_tokens" not in silent_counters
