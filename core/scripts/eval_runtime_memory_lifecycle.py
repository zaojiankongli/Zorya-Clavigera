"""Evaluate real RunController memory-lifecycle behavior against SQLite.

Run from ``core/``:

    uv run python scripts/eval_runtime_memory_lifecycle.py

The model is a local deterministic stand-in.  The measured path is still the
real RunController -> CognitionStore -> SQLite -> PromptContextBuilder path;
the evaluator never contacts a Provider and emits only content-free diagnostics.
"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from sora.scratch import pin_scratch_root_or_force

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

DATASET_PATH = ROOT.parent / "evals" / "runtime_memory_lifecycle_v1.json"


class _LifecycleProbeModel:
    profile_id = "offline-v1"
    supports_tools = False

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def stream(self, **kwargs: Any):
        self.calls.append(dict(kwargs))
        from sora.ports.model import ModelChunk

        yield ModelChunk(text="收到。", done=True)


async def _emit(_kind: str, _payload: dict[str, Any]) -> None:
    return None


async def _finish(controller: Any, started: dict[str, Any]) -> None:
    active = controller._active.get(started["run_id"])
    if active is not None:
        await asyncio.wait_for(active.task, timeout=10)


async def _run_turn(
    controller: Any,
    *,
    conversation_id: str | None,
    text: str,
) -> dict[str, Any]:
    started = await controller.send(conversation_id=conversation_id, text=text)
    await _finish(controller, started)
    return started


def _noise_profile(case: Any):
    from sora.runtime.prompt import (
        DEFAULT_PROMPT_ASSEMBLY_REGISTRY,
        PromptAssemblyRegistry,
        PromptAssemblySpec,
    )

    registry: PromptAssemblyRegistry = DEFAULT_PROMPT_ASSEMBLY_REGISTRY
    handlers: dict[str, Any] = {}
    for index in range(case.noise_items):
        step_id = f"eval.lifecycle.noise.{index:02d}"
        registry = registry.register(
            PromptAssemblySpec(
                step_id,
                1000 + index,
                kind="historical_context",
                section="memory",
                priority=1,
                instruction_class="historical_quote",
            )
        )

        async def handler(_user_text: str, *, _index: int = index) -> str:
            return f"runtime lifecycle noise {_index}"

        handlers[step_id] = handler
    return registry, handlers


def _check(check_id: str, passed: bool, expected: str, actual: str) -> dict[str, Any]:
    return {
        "id": check_id,
        "passed": bool(passed),
        "expected": expected,
        "actual": actual,
    }


def _failed_observation(case: Any, error_type: str) -> dict[str, Any]:
    from sora.runtime.lifecycle_eval import RUNTIME_MEMORY_LIFECYCLE_CHECKS

    return {
        "id": case.id,
        "scenario": case.scenario,
        "checks": [
            _check(check_id, False, "pass", f"exception:{error_type}")
            for check_id in sorted(RUNTIME_MEMORY_LIFECYCLE_CHECKS[case.scenario])
        ],
    }


async def _evaluate_case(case: Any, db_path: Path) -> dict[str, Any]:
    from sora.application.activity import ActivityStore
    from sora.application.conversation import ConversationStore
    from sora.cognition.store import CognitionStore
    from sora.runtime.context import (
        ContextBudgetProfile,
        ContextBudgetProfileRegistry,
    )
    from sora.runtime.runs import RunController
    from sora.store import apply_migrations, create_engine, dispose_engine

    engine = await create_engine(db_path)
    await apply_migrations(engine)
    model = _LifecycleProbeModel()
    store = ConversationStore(engine)
    cognition = CognitionStore(engine)
    activity = ActivityStore(engine)
    traces: list[dict[str, Any]] = []
    registry, handlers = _noise_profile(case)
    max_tokens = case.context_max_tokens
    controller = RunController(
        store,
        model,
        _emit,
        cognition=cognition,
        activity=activity,
        prompt_registry=registry,
        prompt_handlers=handlers,
        context_profile_registry=ContextBudgetProfileRegistry.from_profiles(
            (ContextBudgetProfile(case.context_profile_id, max_tokens),)
        ),
        context_profile_id=case.context_profile_id,
        context_trace_sink=traces.append,
    )

    async def run(text: str, conversation_id: str | None) -> dict[str, Any]:
        return await _run_turn(
            controller,
            conversation_id=conversation_id,
            text=text,
        )

    try:
        if case.scenario == "correction_next_turn":
            first = await run(case.messages[0], None)
            conversation_id = str(first["conversation_id"])
            await run(case.messages[1], conversation_id)
            await run(case.query, conversation_id)
            current = await cognition.search_active("我叫什么名字", limit=1)
            system = str(model.calls[-1]["system"])
            return {
                "id": case.id,
                "scenario": case.scenario,
                "checks": [
                    _check(
                        "current_prompt_uses_latest",
                        f"对方的称呼：「{case.primary_value}」" in system,
                        "latest nickname in prompt",
                        "present"
                        if f"对方的称呼：「{case.primary_value}」" in system
                        else "absent",
                    ),
                    _check(
                        "stale_prompt_absent",
                        case.secondary_value not in system,
                        "stale nickname absent",
                        "absent" if case.secondary_value not in system else "present",
                    ),
                    _check(
                        "retrieval_returns_latest",
                        bool(current) and current[0].object == case.primary_value,
                        "latest nickname selected",
                        (
                            "latest"
                            if current and current[0].object == case.primary_value
                            else "other"
                        ),
                    ),
                ],
            }

        if case.scenario == "forget_context_and_retrieval":
            first = await run(case.messages[0], None)
            conversation_id = str(first["conversation_id"])
            before = await cognition.search_active(case.query, limit=1)
            assertion = next(
                (item for item in before if item.object == case.primary_value),
                None,
            )
            forgot = assertion is not None and await controller.forget_memory(assertion.id)
            after = await cognition.search_active(case.query, limit=5)
            await run(case.query, conversation_id)
            call = model.calls[-1]
            system = str(call["system"])
            history = call.get("history", ())
            model_history_clean = all(
                case.primary_value not in str(item.get("content", ""))
                for item in history
                if isinstance(item, dict)
            )
            persisted_history = await store.history(conversation_id, for_model=True)
            persisted_history_clean = all(
                case.primary_value not in item.content for item in persisted_history
            )
            return {
                "id": case.id,
                "scenario": case.scenario,
                "checks": [
                    _check(
                        "forget_succeeds",
                        bool(forgot),
                        "forget accepted",
                        "accepted" if forgot else "rejected",
                    ),
                    _check(
                        "retrieval_empty_after_forget",
                        not after,
                        "no active retrieval hit",
                        "empty" if not after else "non_empty",
                    ),
                    _check(
                        "prompt_context_absent_after_forget",
                        case.primary_value not in system,
                        "forgotten value absent from prompt",
                        "absent" if case.primary_value not in system else "present",
                    ),
                    _check(
                        "history_context_absent_after_forget",
                        model_history_clean and persisted_history_clean,
                        "forgotten value absent from model history",
                        "absent"
                        if model_history_clean and persisted_history_clean
                        else "present",
                    ),
                ],
            }

        if case.scenario == "late_evidence":
            first = await run(case.messages[0], None)
            conversation_id = str(first["conversation_id"])
            current_before = await cognition.search_active(case.query, limit=1)
            late_evidence = await cognition.append_evidence(
                content=case.evidence_text,
                source="runtime_memory_lifecycle",
                occurred_at=case.occurred_at,
            )
            late = await cognition.upsert_assertion(
                subject="user",
                predicate="name",
                object=case.secondary_value,
                source_evidence_id=late_evidence,
            )
            current_after = await cognition.search_active(case.query, limit=1)
            await run(case.query, conversation_id)
            system = str(model.calls[-1]["system"])
            latest_selected = bool(current_after) and (
                current_after[0].object == case.primary_value
            )
            return {
                "id": case.id,
                "scenario": case.scenario,
                "checks": [
                    _check(
                        "current_retrieval_survives_late_evidence",
                        bool(current_before)
                        and bool(current_after)
                        and latest_selected,
                        "current fact remains selected",
                        "current" if latest_selected else "other",
                    ),
                    _check(
                        "late_assertion_is_superseded",
                        late is not None and late.status == "superseded",
                        "late fact is superseded",
                        "superseded"
                        if late is not None and late.status == "superseded"
                        else "active_or_missing",
                    ),
                    _check(
                        "current_prompt_uses_latest",
                        f"对方的称呼：「{case.primary_value}」" in system,
                        "latest nickname in prompt",
                        "present"
                        if f"对方的称呼：「{case.primary_value}」" in system
                        else "absent",
                    ),
                    _check(
                        "stale_prompt_absent",
                        case.secondary_value not in system,
                        "stale nickname absent",
                        "absent" if case.secondary_value not in system else "present",
                    ),
                ],
            }

        if case.scenario == "critical_boundary_budget":
            first = await run(case.messages[0], None)
            conversation_id = str(first["conversation_id"])
            boundary = await cognition.search_active(case.query, limit=1)
            boundary_assertion = next(
                (item for item in boundary if item.object == case.primary_value),
                None,
            )
            await run(case.query, conversation_id)
            trace = traces[-1] if traces else {}
            included = {
                str(item_id)
                for item_id in trace.get("included_ids", ())
                if isinstance(item_id, str)
            }
            dropped = {
                str(item_id)
                for item_id in trace.get("dropped_ids", ())
                if isinstance(item_id, str)
            }
            expected_boundary_id = (
                f"assertion:{boundary_assertion.id}"
                if boundary_assertion is not None
                else ""
            )
            noise_dropped = any(
                item_id.startswith("eval.lifecycle.noise.") for item_id in dropped
            )
            return {
                "id": case.id,
                "scenario": case.scenario,
                "checks": [
                    _check(
                        "stress_profile_applied",
                        trace.get("profile_id") == case.context_profile_id,
                        "stress profile in trace",
                        "stress"
                        if trace.get("profile_id") == case.context_profile_id
                        else "other",
                    ),
                    _check(
                        "stress_dropped_noise",
                        noise_dropped,
                        "at least one noise item dropped",
                        "dropped" if noise_dropped else "not_dropped",
                    ),
                    _check(
                        "critical_boundary_retained",
                        bool(expected_boundary_id) and expected_boundary_id in included,
                        "critical boundary assertion retained",
                        "retained"
                        if expected_boundary_id and expected_boundary_id in included
                        else "dropped",
                    ),
                    _check(
                        "memory_policy_retained",
                        "memory.policy" in included,
                        "memory policy retained",
                        "retained" if "memory.policy" in included else "dropped",
                    ),
                ],
            }

        if case.scenario == "relationship_agreement_revision":
            original = await activity.propose_agreement(
                text_content=case.secondary_value,
                source="runtime_memory_lifecycle_eval",
            )
            superseded = await activity.supersede_agreement(
                original["agreement_id"],
                new_text=case.primary_value,
            )
            await run(case.messages[0], None)
            system = str(model.calls[-1]["system"])
            active = await activity.active_agreements(for_model=True)
            active_texts = [str(item["text"]) for item in active]
            current_in_prompt = (
                f"相处约定（应遵守）：{case.primary_value}" in system
            )
            stale_in_prompt = case.secondary_value in system
            current_only = active_texts == [case.primary_value]
            return {
                "id": case.id,
                "scenario": case.scenario,
                "checks": [
                    _check(
                        "agreement_supersede_accepted",
                        superseded.get("status") == "superseded"
                        and bool(superseded.get("new_id")),
                        "prior agreement superseded with replacement",
                        "accepted"
                        if superseded.get("status") == "superseded"
                        and superseded.get("new_id")
                        else "rejected",
                    ),
                    _check(
                        "current_agreement_in_prompt",
                        current_in_prompt,
                        "current agreement present in prompt",
                        "present" if current_in_prompt else "absent",
                    ),
                    _check(
                        "stale_agreement_absent_from_prompt",
                        not stale_in_prompt,
                        "superseded agreement absent from prompt",
                        "present" if stale_in_prompt else "absent",
                    ),
                    _check(
                        "active_agreement_view_is_current_only",
                        current_only,
                        "active agreement view contains current replacement only",
                        "current_only" if current_only else "stale_or_missing",
                    ),
                ],
            }

        raise ValueError(f"unsupported runtime lifecycle scenario: {case.scenario}")
    finally:
        for run_id in list(controller._active):
            await controller.cancel(run_id)
        await dispose_engine(engine)


async def _run() -> int:
    pin_scratch_root_or_force()
    from sora.evaluation_data import load_runtime_memory_lifecycle_dataset
    from sora.runtime.lifecycle_eval import summarize_runtime_memory_lifecycle

    dataset = load_runtime_memory_lifecycle_dataset(DATASET_PATH)
    observations: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(
        prefix="sora-runtime-lifecycle-",
        ignore_cleanup_errors=True,
    ) as raw:
        root = Path(raw)
        for case in dataset.cases:
            try:
                observation = await _evaluate_case(case, root / f"{case.id}.db")
            except Exception as exc:  # noqa: BLE001
                observation = _failed_observation(case, type(exc).__name__)
                print(f"FAIL  {case.id}  {case.name} error={type(exc).__name__}")
            else:
                observations.append(observation)
                passed = all(bool(item["passed"]) for item in observation["checks"])
                print(
                    f"{'PASS' if passed else 'FAIL'}  {case.id}  {case.name} "
                    f"checks={sum(bool(item['passed']) for item in observation['checks'])}/"
                    f"{len(observation['checks'])}"
                )
                continue
            observations.append(observation)

    metrics = {
        "dataset_id": dataset.dataset_id,
        "dataset_version": dataset.version,
        "dataset_case_count": dataset.case_count,
        **summarize_runtime_memory_lifecycle(observations),
    }
    print(
        "RUNTIME_MEMORY_LIFECYCLE_"
        f"{'OK' if metrics['failed'] == 0 else 'FAIL'} "
        f"{metrics['passed']}/{metrics['cases']}"
    )
    print(
        "RUNTIME_LIFECYCLE_METRICS "
        + json.dumps(metrics, ensure_ascii=False, sort_keys=True)
    )
    return 0 if metrics["failed"] == 0 else 1


def main() -> int:
    return asyncio.run(_run())


if __name__ == "__main__":
    raise SystemExit(main())
