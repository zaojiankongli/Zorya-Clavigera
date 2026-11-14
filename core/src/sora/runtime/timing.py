"""Content-free runtime stage timing for one AI conversation turn.

The registry is deliberately static and allow-listed.  It describes the
observable stages of a turn; it does not discover callbacks, load user
configuration, or execute plugins.  ``RunController`` owns the adapter that
binds those stage IDs to real work.

Timing is relative to the runtime turn and uses a monotonic clock.  The trace
therefore remains useful for same-process comparisons without leaking prompt
text, history, model output, or wall-clock timestamps.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from statistics import median
from time import perf_counter_ns
from typing import Any, Literal

RuntimeTimingOutcome = Literal["complete", "cancelled", "error", "unknown"]
RuntimeStageStatus = Literal[
    "complete",
    "not_observed",
    "error",
    "aborted",
]


@dataclass(frozen=True, slots=True)
class RuntimeStageSpec:
    """One allow-listed stage in the runtime timing profile."""

    id: str
    order: int
    component: str
    description: str

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise ValueError("runtime stage ids must be non-empty")
        if isinstance(self.order, bool) or not isinstance(self.order, int) or self.order < 0:
            raise ValueError("runtime stage orders must be non-negative integers")
        if not self.component.strip():
            raise ValueError("runtime stage components must be non-empty")
        if not self.description.strip():
            raise ValueError("runtime stage descriptions must be non-empty")


@dataclass(frozen=True, slots=True)
class RuntimeStageRegistry:
    """Immutable, ordered registry of runtime timing stages."""

    specs: tuple[RuntimeStageSpec, ...]

    def __post_init__(self) -> None:
        normalized = tuple(self.specs)
        ids = [spec.id for spec in normalized]
        if len(ids) != len(set(ids)):
            raise ValueError("runtime stage ids must be unique")
        orders = [spec.order for spec in normalized]
        if len(orders) != len(set(orders)):
            raise ValueError("runtime stage orders must be unique")
        object.__setattr__(self, "specs", tuple(sorted(normalized, key=lambda item: item.order)))

    @classmethod
    def from_specs(cls, specs: Iterable[RuntimeStageSpec]) -> RuntimeStageRegistry:
        return cls(tuple(specs))

    def register(self, spec: RuntimeStageSpec) -> RuntimeStageRegistry:
        """Return a new registry without mutating the existing profile."""

        return type(self)(self.specs + (spec,))

    def select(
        self,
        ids: Sequence[str] | None = None,
    ) -> tuple[RuntimeStageSpec, ...]:
        """Select an allow-listed stage profile, preserving requested order."""

        requested = None if ids is None else tuple(ids)
        if requested is not None and len(requested) != len(set(requested)):
            raise ValueError("runtime stage ids must be unique")
        if requested is None:
            return self.specs
        by_id = {spec.id: spec for spec in self.specs}
        unknown = [stage_id for stage_id in requested if stage_id not in by_id]
        if unknown:
            raise ValueError(f"unknown runtime stage: {unknown[0]}")
        return tuple(by_id[stage_id] for stage_id in requested)

    def get(self, stage_id: str) -> RuntimeStageSpec:
        return self.select((stage_id,))[0]


DEFAULT_RUNTIME_STAGE_REGISTRY = RuntimeStageRegistry.from_specs(
    (
        RuntimeStageSpec(
            "run.preparation",
            5,
            "lifecycle",
            "persist the user turn and prepare the stream task",
        ),
        RuntimeStageSpec(
            "prompt.nickname",
            10,
            "prompt",
            "resolve the persona nickname before prompt assembly",
        ),
        RuntimeStageSpec(
            "prompt.source_assembly",
            20,
            "prompt",
            "read registered context contributors",
        ),
        RuntimeStageSpec(
            "retrieval.rewrite",
            30,
            "retrieval",
            "classify and rewrite a semantic memory query",
        ),
        RuntimeStageSpec(
            "retrieval.lexical",
            40,
            "retrieval",
            "run the primary SQLite memory retrieval",
        ),
        RuntimeStageSpec(
            "retrieval.reuse",
            45,
            "retrieval",
            "reuse the committed turn retrieval for prompt context",
        ),
        RuntimeStageSpec(
            "retrieval.vector",
            50,
            "retrieval",
            "embed, rank, and fuse the bounded vector candidate scope",
        ),
        RuntimeStageSpec(
            "retrieval.triggers",
            55,
            "retrieval",
            "match recent dialogue keywords against active facts",
        ),
        RuntimeStageSpec(
            "context.auxiliary",
            60,
            "context",
            "load entity and shared-episode context candidates",
        ),
        RuntimeStageSpec(
            "context.preselection",
            70,
            "context",
            "select registered prompt contributors before retrieval",
        ),
        RuntimeStageSpec(
            "context.selection",
            80,
            "context",
            "select the final bounded prompt context",
        ),
        RuntimeStageSpec(
            "history.load",
            90,
            "history",
            "load model-visible conversation history",
        ),
        RuntimeStageSpec(
            "model.first_delta",
            100,
            "model",
            "wait for the first model text delta",
        ),
        RuntimeStageSpec(
            "stream.persistence",
            110,
            "persistence",
            "persist bounded streamed assistant content",
        ),
        RuntimeStageSpec(
            "run.finalization",
            120,
            "lifecycle",
            "persist terminal state and publish terminal events",
        ),
    )
)

DEFAULT_RUNTIME_STAGE_IDS = tuple(spec.id for spec in DEFAULT_RUNTIME_STAGE_REGISTRY.specs)
PROMPT_SOURCE_STAGE_PREFIX = "prompt.source."


def prompt_source_stage_id(step_id: str) -> str:
    """Return the stable timing stage ID for one registered prompt source."""

    if not step_id.strip():
        raise ValueError("prompt source step ids must be non-empty")
    return f"{PROMPT_SOURCE_STAGE_PREFIX}{step_id}"


def register_prompt_source_stages(
    registry: RuntimeStageRegistry,
    step_ids: Sequence[str],
) -> RuntimeStageRegistry:
    """Extend a timing profile with statically declared prompt source stages.

    Prompt sources are already allow-listed by ``PromptAssemblyRegistry``.  This
    helper only adds their deterministic timing seams; it never discovers code
    or loads a user-writable plugin.
    """

    extended = registry
    existing = {spec.id for spec in registry.specs}
    for index, step_id in enumerate(step_ids, start=1):
        stage_id = prompt_source_stage_id(step_id)
        if stage_id in existing:
            continue
        extended = extended.register(
            RuntimeStageSpec(
                stage_id,
                20_000 + index,
                "prompt",
                f"read registered prompt source {step_id}",
            )
        )
        existing.add(stage_id)
    return extended


@dataclass(slots=True)
class _StageOccurrence:
    stage_id: str
    started_ns: int
    ended_ns: int | None = None
    status: RuntimeStageStatus = "complete"


class RuntimeStageHandle:
    """Idempotent handle for a stage occurrence."""

    __slots__ = ("_recorder", "_index", "_stopped")

    def __init__(self, recorder: RuntimeTimingRecorder, index: int) -> None:
        self._recorder = recorder
        self._index = index
        self._stopped = False

    def stop(self, *, status: RuntimeStageStatus = "complete") -> None:
        if self._stopped:
            return
        self._stopped = True
        self._recorder._stop(self._index, status=status)


class RuntimeTimingRecorder:
    """Collect one content-free stage trace for a runtime turn."""

    def __init__(
        self,
        *,
        registry: RuntimeStageRegistry = DEFAULT_RUNTIME_STAGE_REGISTRY,
        run_id: str | None = None,
        model_profile: str | None = None,
    ) -> None:
        self._registry = registry
        self._started_ns = perf_counter_ns()
        self._occurrences: list[_StageOccurrence] = []
        self._counters: dict[str, int] = {}
        self._run_id = run_id
        self._model_profile = model_profile
        self._context_profile_id: str | None = None
        self._sp_base_digest: str = ""
        self._closed = False
        self._cached_trace: dict[str, Any] | None = None

    def start(self, stage_id: str) -> RuntimeStageHandle:
        """Start one registered occurrence and return an idempotent handle."""

        self._registry.get(stage_id)
        occurrence = _StageOccurrence(stage_id=stage_id, started_ns=perf_counter_ns())
        self._occurrences.append(occurrence)
        return RuntimeStageHandle(self, len(self._occurrences) - 1)

    def attach_run_id(self, run_id: str) -> None:
        """Bind the run id once the run row exists (preparation measurement).

        The recorder is created before the user turn is persisted, so the run
        id does not exist yet; the first attach wins and later ones are
        ignored (one trace per run).
        """

        if self._run_id is None:
            self._run_id = run_id

    @contextmanager
    def measure(self, stage_id: str) -> Iterator[None]:
        """Measure a synchronous block that may contain awaited work."""

        handle = self.start(stage_id)
        try:
            yield
        except BaseException:
            handle.stop(status="error")
            raise
        else:
            handle.stop()

    def increment(self, counter: str, amount: int = 1) -> None:
        """Increment an allow-listed, content-free counter."""

        if not counter.strip():
            raise ValueError("runtime timing counters must be non-empty")
        if isinstance(amount, bool) or not isinstance(amount, int) or amount < 0:
            raise ValueError("runtime timing counter amounts must be non-negative integers")
        self._counters[counter] = self._counters.get(counter, 0) + amount

    def set_context_profile(self, profile_id: str | None) -> None:
        """Attach the selected bounded-context profile without prompt content."""

        if profile_id is not None and not profile_id.strip():
            raise ValueError("runtime context profile ids must be non-empty")
        self._context_profile_id = profile_id

    def set_stable_prefix_digest(self, digest: str) -> None:
        """Record the sha256 of the stable prefix this turn sent.

        A digest, never the prefix: traces are published content-free and the
        persona text must not become recoverable from one. Read back through
        the ``sp_base_digest`` attribute by the turn-end publisher, so the
        observation bus can compare two turns' prefixes without either of the
        prefixes itself travelling anywhere.
        """

        if not digest.strip():
            raise ValueError("a stable prefix digest must be non-empty")
        self._sp_base_digest = digest

    @property
    def sp_base_digest(self) -> str:
        return self._sp_base_digest

    def bind_run_id(self, run_id: str) -> None:
        """Bind the database run after the preparation stage creates it."""

        if not run_id.strip():
            raise ValueError("runtime run ids must be non-empty")
        if self._run_id is not None and self._run_id != run_id:
            raise ValueError("runtime run id is already bound")
        self._run_id = run_id

    def _stop(self, index: int, *, status: RuntimeStageStatus) -> None:
        if status not in {"complete", "not_observed", "error", "aborted"}:
            raise ValueError(f"unknown runtime stage status: {status}")
        occurrence = self._occurrences[index]
        if occurrence.ended_ns is not None:
            return
        occurrence.ended_ns = perf_counter_ns()
        occurrence.status = status

    def _close_open(self, *, status: RuntimeStageStatus = "aborted") -> None:
        for occurrence in self._occurrences:
            if occurrence.ended_ns is None:
                occurrence.ended_ns = perf_counter_ns()
                occurrence.status = status

    def trace(self, *, outcome: RuntimeTimingOutcome) -> dict[str, Any]:
        """Build a stable trace without copying any prompt or message text."""

        if outcome not in {"complete", "cancelled", "error", "unknown"}:
            raise ValueError(f"unknown runtime timing outcome: {outcome}")
        if not self._closed:
            self._close_open()
            self._closed = True
        if self._cached_trace is not None:
            return self._cached_trace

        now_ns = perf_counter_ns()

        def relative(value: int) -> float:
            return round((value - self._started_ns) / 1_000_000, 3)

        timeline = [
            {
                "stage_id": occurrence.stage_id,
                "started_ms": relative(occurrence.started_ns),
                "ended_ms": relative(occurrence.ended_ns or now_ns),
                "duration_ms": round(
                    ((occurrence.ended_ns or now_ns) - occurrence.started_ns) / 1_000_000,
                    3,
                ),
                "status": occurrence.status,
            }
            for occurrence in sorted(self._occurrences, key=lambda item: item.started_ns)
        ]

        stages: list[dict[str, Any]] = []
        for spec in self._registry.specs:
            occurrences = [
                item
                for item in self._occurrences
                if item.stage_id == spec.id
            ]
            durations = [
                (item.ended_ns or now_ns) - item.started_ns
                for item in occurrences
            ]
            statuses = {item.status for item in occurrences}
            if not occurrences:
                stage_status = "not_run"
            elif "error" in statuses:
                stage_status = "error"
            elif "aborted" in statuses:
                stage_status = "aborted"
            elif "not_observed" in statuses:
                stage_status = "not_observed"
            else:
                stage_status = "complete"
            stages.append(
                {
                    "id": spec.id,
                    "order": spec.order,
                    "component": spec.component,
                    "status": stage_status,
                    "count": len(occurrences),
                    "total_ms": round(sum(durations) / 1_000_000, 3),
                    "occurrences": [
                        item
                        for item in timeline
                        if item["stage_id"] == spec.id
                    ],
                }
            )

        elapsed_ms = round((now_ns - self._started_ns) / 1_000_000, 3)
        trace: dict[str, Any] = {
            "schema_version": 1,
            "trace_type": "runtime-timing",
            "run_id": self._run_id,
            "model_profile": self._model_profile,
            "context_profile_id": self._context_profile_id,
            "outcome": outcome,
            "elapsed_ms": elapsed_ms,
            "counters": dict(sorted(self._counters.items())),
            "stages": stages,
            "timeline": timeline,
        }
        self._cached_trace = trace
        return trace


def summarize_runtime_timing(
    traces: Sequence[dict[str, Any]],
    *,
    registry: RuntimeStageRegistry = DEFAULT_RUNTIME_STAGE_REGISTRY,
) -> dict[str, Any]:
    """Project content-free traces into a stable stage-breakdown artifact.

    The projection intentionally drops run IDs and per-run timelines.  It keeps
    only aggregate stage structure so a performance report can compare local
    work without copying prompts, history, model output, or database text.
    """

    outcome_counts: dict[str, int] = {}
    model_profiles: set[str] = set()
    context_profiles: set[str] = set()
    stage_catalog: dict[str, tuple[int, str]] = {
        spec.id: (spec.order, spec.component) for spec in registry.specs
    }
    stage_values: dict[str, list[float]] = {spec.id: [] for spec in registry.specs}
    stage_occurrences: dict[str, list[int]] = {spec.id: [] for spec in registry.specs}
    stage_statuses: dict[str, dict[str, int]] = {
        spec.id: {} for spec in registry.specs
    }
    counter_values: dict[str, list[int]] = {}

    for trace in traces:
        outcome = trace.get("outcome")
        if isinstance(outcome, str):
            outcome_counts[outcome] = outcome_counts.get(outcome, 0) + 1
        model_profile = trace.get("model_profile")
        if isinstance(model_profile, str) and model_profile.strip():
            model_profiles.add(model_profile)
        context_profile = trace.get("context_profile_id")
        if isinstance(context_profile, str) and context_profile.strip():
            context_profiles.add(context_profile)
        counters = trace.get("counters")
        if isinstance(counters, dict):
            for counter, value in counters.items():
                if (
                    isinstance(counter, str)
                    and isinstance(value, int)
                    and not isinstance(value, bool)
                ):
                    counter_values.setdefault(counter, []).append(value)
        stages = trace.get("stages")
        if not isinstance(stages, Sequence) or isinstance(stages, (str, bytes)):
            continue
        by_id = {
            stage.get("id"): stage
            for stage in stages
            if isinstance(stage, dict) and isinstance(stage.get("id"), str)
        }
        for stage_id, stage in by_id.items():
            if stage_id not in stage_catalog:
                raw_order = stage.get("order")
                order = (
                    raw_order
                    if isinstance(raw_order, int) and not isinstance(raw_order, bool)
                    else 100_000 + len(stage_catalog)
                )
                raw_component = stage.get("component")
                component = (
                    raw_component
                    if isinstance(raw_component, str) and raw_component.strip()
                    else "unknown"
                )
                stage_catalog[stage_id] = (order, component)
                stage_values[stage_id] = []
                stage_occurrences[stage_id] = []
                stage_statuses[stage_id] = {}
            total_ms = stage.get("total_ms")
            count = stage.get("count")
            if isinstance(count, int) and not isinstance(count, bool):
                stage_occurrences[stage_id].append(count)
            status = stage.get("status")
            if status != "not_run" and isinstance(total_ms, (int, float)) and not isinstance(
                total_ms, bool
            ):
                stage_values[stage_id].append(float(total_ms))
            if isinstance(status, str):
                statuses = stage_statuses[stage_id]
                statuses[status] = statuses.get(status, 0) + 1

    stage_rows: list[dict[str, Any]] = []
    for stage_id in sorted(
        stage_catalog,
        key=lambda item: (stage_catalog[item][0], item),
    ):
        order, component = stage_catalog[stage_id]
        values = stage_values[stage_id]
        occurrences = stage_occurrences[stage_id]
        stage_rows.append(
            {
                "id": stage_id,
                "order": order,
                "component": component,
                "samples": len(values),
                "status_counts": dict(sorted(stage_statuses[stage_id].items())),
                "median_total_ms": round(median(values), 3) if values else None,
                "median_occurrences": round(median(occurrences), 3)
                if occurrences
                else None,
            }
        )
    return {
        "schema_version": 1,
        "breakdown_type": "runtime-stage",
        "samples": len(traces),
        "outcomes": dict(sorted(outcome_counts.items())),
        "model_profiles": sorted(model_profiles),
        "context_profiles": sorted(context_profiles),
        "counters": {
            counter: {
                "median": median(values),
                "max": max(values),
            }
            for counter, values in sorted(counter_values.items())
        },
        "stages": stage_rows,
    }
