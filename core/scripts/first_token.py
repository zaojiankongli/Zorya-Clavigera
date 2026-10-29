"""First-token latency: how long from send() until the user sees the first character?

The architecture contract's measurement table (§11.3) asks for "首个文本/首音", with
network time separated from local processing. This measures the gap between
send() returning and the first conversation.delta reaching the shell, and breaks it
into the local pre-stream work (commit + context assembly + history) versus time
spent waiting for the model's first delta.

No Provider is contacted: a local stand-in with a configurable time-to-first-token.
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
from sora.runtime.timing import summarize_runtime_timing  # noqa: E402

# (label, time to first token, per-delta time, delta count)
CASES = (
    ("instant", "instant first token, 6 deltas", 0.0, 0.0, 6),
    ("provider-like-300ms", "provider-like TTFT 300 ms", 0.300, 0.010, 30),
    ("slow-1s", "slow TTFT 1 s", 1.000, 0.020, 30),
    ("empty-reply", "no deltas at all (empty reply)", 0.0, 0.0, 0),
)
REPEATS = 7


class Ttft:
    """Waits a configurable time before the first token, then streams."""

    profile_id = "offline-v1"
    supports_tools = False

    def __init__(self, ttft: float, per_delta: float, count: int) -> None:
        self._ttft = ttft
        self._per_delta = per_delta
        self._count = count
        self.first_token_at: float | None = None

    async def stream(self, *, system, history, user_text, tools=None):  # noqa: ANN001
        from sora.ports.model import ModelChunk

        if self._ttft:
            await asyncio.sleep(self._ttft)
        for i in range(self._count):
            if self._per_delta:
                await asyncio.sleep(self._per_delta)
            if self.first_token_at is None:
                self.first_token_at = time.perf_counter()
            yield ModelChunk(text=f"片段{i}。", done=False)
        yield ModelChunk(text="", done=True)


async def one_case(
    ttft: float,
    per_delta: float,
    count: int,
) -> tuple[float, float, float, dict[str, object] | None]:
    pin_scratch_root_or_force()
    from sora.application.conversation import ConversationStore
    from sora.cognition.commit import CognitiveCommitter
    from sora.cognition.emotion import AppraisalEmotionStore
    from sora.cognition.relationship import SelfRelationshipStore
    from sora.cognition.store import CognitionStore
    from sora.runtime.runs import RunController
    from sora.store import apply_migrations, create_engine, dispose_engine

    tmp = Path(tempfile.mkdtemp(prefix="sora-ttft-"))
    engine = await create_engine(tmp / "t.db")
    await apply_migrations(engine)
    try:
        store = ConversationStore(engine)
        model = Ttft(ttft, per_delta, count)
        first_delta: list[float] = []
        sent: list[float] = []
        timing_traces: list[dict[str, object]] = []

        async def emit(kind: str, payload: dict) -> None:
            if kind == "conversation.delta" and payload.get("done") is False:
                first_delta.append(time.perf_counter())

        controller = RunController(
            store,
            model,
            emit=emit,
            cognition=CognitionStore(engine),
            emotion=AppraisalEmotionStore(engine),
            relationship=SelfRelationshipStore(engine),
            committer=CognitiveCommitter(engine),
            runtime_timing_sink=timing_traces.append,
        )
        cid = await store.create_conversation()
        t0 = time.perf_counter()
        result = await controller.send(conversation_id=cid, text="你好")
        sent.append(time.perf_counter())
        run_id = result["run_id"]
        active = controller._active.get(run_id)
        if active is not None:
            await active.task
        else:
            while True:
                run = await store.get_run(run_id)
                if run is not None and run.status in {"complete", "cancelled", "error"}:
                    break
                await asyncio.sleep(0.001)
        timing_trace = timing_traces[-1] if timing_traces else None
        if not first_delta:
            return float("nan"), (sent[0] - t0) * 1000.0, float("nan"), timing_trace
        local = (sent[0] - t0) * 1000.0
        to_first = (first_delta[0] - sent[0]) * 1000.0
        return to_first, local, (first_delta[0] - t0) * 1000.0, timing_trace
    finally:
        await dispose_engine(engine)
        shutil.rmtree(tmp, ignore_errors=True)


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json-out", type=Path, help="optional metric report destination")
    args = parser.parse_args()

    print(f"{'case':<34} {'local pre':>10} {'wait first':>11} {'total first':>12}")
    metric_cases: list[dict[str, object]] = []
    for case_id, label, ttft, per_delta, count in CASES:
        rows = []
        traces: list[dict[str, object]] = []
        for _ in range(REPEATS):
            row = await one_case(ttft, per_delta, count)
            rows.append(row[:3])
            if row[3] is not None:
                traces.append(row[3])
        rows = [r for r in rows if r[0] == r[0]]  # drop NaN (no deltas)
        stage_breakdown = summarize_runtime_timing(traces)
        if not rows:
            print(f"{label:<34} {'(no delta emitted)':>36}")
            metric_cases.append(
                {
                    "id": case_id,
                    "label": label,
                    "samples": 0,
                    "no_delta": True,
                    "stage_breakdown": stage_breakdown,
                }
            )
            continue
        local = statistics.median(r[1] for r in rows)
        wait = statistics.median(r[0] for r in rows)
        total = statistics.median(r[2] for r in rows)
        print(f"{label:<34} {local:>9.1f}ms {wait:>10.1f}ms {total:>11.1f}ms")
        metric_cases.append(
            {
                "id": case_id,
                "label": label,
                "samples": len(rows),
                "local_pre_ms": local,
                "wait_first_ms": wait,
                "total_first_ms": total,
                "no_delta": False,
                "stage_breakdown": stage_breakdown,
            }
        )
    print()
    print("local pre = send() until it returns (commit + context assembly)")
    print("wait first = send() returned until the first delta reaches the shell")
    print("total first = from send() call to the user seeing the first character")
    if args.json_out is not None:
        report = build_performance_metric_report(
            "first-token",
            {
                "repeats": REPEATS,
                "units": "milliseconds",
                "basis": "same-process offline stand-in wall clock",
                "cases": metric_cases,
            },
        )
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"JSON {args.json_out.resolve()}")
    print("TTFT_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
