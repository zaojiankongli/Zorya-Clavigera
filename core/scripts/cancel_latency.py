"""Cancellation latency, residual output, and post-cancel silence.

Run: uv run --project core --directory core python scripts/cancel_latency.py

The architecture contract's measurement table (§11.3) asks for "首个文本/首音、
取消后的残留输出", with network time separated from local processing and reported
as p50/p95. Voice is not implemented, so this covers the text side. It reports:

* cancel latency: how long cancel() takes to return;
* residual deltas: how many deltas the model produced between the cancel request
  and the point it actually stopped;
* post-cancel silence: whether anything is written or emitted after cancel returns.

No Provider is contacted: a local stand-in streams at a fixed rate. Wall-clock
figures come from a shared desktop, so the p50/p95 here are indicative, not a
published performance promise.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

from sora.scratch import pin_scratch_root_or_force

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sora.performance import build_performance_metric_report  # noqa: E402

CASES = (
    ("fast-10ms-300ms", "fast stream (10 ms/delta), cancel at 300 ms", 0.010, 0.30),
    ("slow-60ms-300ms", "slow stream (60 ms/delta), cancel at 300 ms", 0.060, 0.30),
    ("fast-10ms-1s", "fast stream (10 ms/delta), cancel at 1 s", 0.010, 1.00),
    ("very-fast-2ms-300ms", "very fast (2 ms/delta), cancel at 300 ms", 0.002, 0.30),
)
REPEATS = 7


class Steady:
    """Streams forever at a fixed rate, like a provider mid-generation."""

    profile_id = "offline-v1"
    supports_tools = False

    def __init__(self, per_delta_s: float) -> None:
        self._per_delta = per_delta_s
        self.deltas = 0

    async def stream(self, *, system, history, user_text, tools=None):  # noqa: ANN001
        from sora.ports.model import ModelChunk

        i = 0
        while True:
            await asyncio.sleep(self._per_delta)
            self.deltas += 1
            i += 1
            yield ModelChunk(text=f"[{i}]", done=False)


async def one_case(per_delta: float, wait: float) -> tuple[float, int, int, str, str, int]:
    pin_scratch_root_or_force()
    from sqlalchemy import event

    from sora.application.conversation import ConversationStore
    from sora.cognition.commit import CognitiveCommitter
    from sora.cognition.emotion import AppraisalEmotionStore
    from sora.cognition.relationship import SelfRelationshipStore
    from sora.cognition.store import CognitionStore
    from sora.runtime.runs import RunController
    from sora.store import apply_migrations, create_engine, dispose_engine

    tmp = Path(tempfile.mkdtemp(prefix="sora-cancel-"))
    engine = await create_engine(tmp / "c.db")
    await apply_migrations(engine)
    try:
        store = ConversationStore(engine)
        model = Steady(per_delta)
        late: list[str] = []
        sql_statements = {"count": 0}

        def count_sql(*_args, **_kwargs) -> None:
            sql_statements["count"] += 1

        event.listen(engine.sync_engine, "before_cursor_execute", count_sql)
        # Set only AFTER cancel returns. An earlier version set this flag before
        # calling cancel, which counted deltas emitted during the cancel itself as
        # "late" and produced a false positive (up to 23 per run).
        returned = {"at": float("inf")}

        async def emit(kind: str, payload: dict) -> None:
            if (
                kind == "conversation.delta"
                and payload.get("done") is False
                and time.perf_counter() > returned["at"]
            ):
                late.append(kind)

        controller = RunController(
            store,
            model,
            emit=emit,
            cognition=CognitionStore(engine),
            emotion=AppraisalEmotionStore(engine),
            relationship=SelfRelationshipStore(engine),
            committer=CognitiveCommitter(engine),
        )
        cid = await store.create_conversation()
        result = await controller.send(conversation_id=cid, text="讲个长故事")
        run_id = result["run_id"]
        await asyncio.sleep(wait)
        deltas_before = model.deltas
        sql_before_cancel = sql_statements["count"]
        started = time.perf_counter()
        await controller.cancel(run_id)
        latency_ms = (time.perf_counter() - started) * 1000.0
        cancel_sql = sql_statements["count"] - sql_before_cancel
        returned["at"] = time.perf_counter()
        # Everything from here on is after cancel returned.
        await asyncio.sleep(0.40)
        residual = model.deltas - deltas_before
        run = await store.get_run(run_id)
        rows = await store.history(cid, limit=10)
        message = next(m for m in rows if m.id == result["assistant_message_id"])
        return (
            latency_ms,
            residual,
            len(late),
            run.status if run else "missing",
            message.status,
            cancel_sql,
        )
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", count_sql)
        await dispose_engine(engine)
        shutil.rmtree(tmp, ignore_errors=True)


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json-out", type=Path, help="optional metric report destination")
    args = parser.parse_args()

    print(
        f"{'case':<44} {'p50 ms':>8} {'p95 ms':>8} "
        f"{'cancel SQL':>10} {'resid':>6} {'late':>5} {'run':>10}"
    )
    all_clean = True
    metric_cases: list[dict[str, object]] = []
    for case_id, label, per_delta, wait in CASES:
        latencies, residuals, lates, cancel_sql_counts = [], [], [], []
        run_status = set()
        for _ in range(REPEATS):
            latency, residual, late, rstat, _mstat, cancel_sql = await one_case(
                per_delta, wait
            )
            latencies.append(latency)
            residuals.append(residual)
            lates.append(late)
            cancel_sql_counts.append(cancel_sql)
            run_status.add(rstat)
        latencies.sort()
        p50 = statistics.median(latencies)
        p95 = latencies[min(len(latencies) - 1, int(len(latencies) * 0.95))]
        worst_late = max(lates)
        if worst_late:
            all_clean = False
        metric_cases.append(
            {
                "id": case_id,
                "label": label,
                "samples": len(latencies),
                "p50_ms": p50,
                "p95_ms": p95,
                "cancel_sql_statements_median": statistics.median(cancel_sql_counts),
                "cancel_sql_statements_max": max(cancel_sql_counts),
                "residual_deltas_median": statistics.median(residuals),
                "late_events_worst": worst_late,
                "run_statuses": sorted(run_status),
            }
        )
        print(
            f"{label:<44} {p50:>8.1f} {p95:>8.1f} "
            f"{statistics.median(cancel_sql_counts):>10.0f} "
            f"{statistics.median(residuals):>6.0f} {worst_late:>5} "
            f"{'/'.join(sorted(run_status)):>10}",
            flush=True,
        )
    print()
    print("resid = deltas the model produced between the cancel request and stopping")
    print("late  = delta events emitted after cancel returned (must be 0)")
    if args.json_out is not None:
        report = build_performance_metric_report(
            "cancel-latency",
            {
                "repeats": REPEATS,
                "units": "milliseconds/deltas",
                "basis": "same-process offline stand-in wall clock",
                "cases": metric_cases,
                "post_cancel_silence": all_clean,
            },
        )
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"JSON {args.json_out.resolve()}")
    print("CANCEL_OK" if all_clean else "CANCEL_HAS_LATE_OUTPUT")
    return 0 if all_clean else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
