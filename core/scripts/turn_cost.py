"""End-to-end turn cost summary for the polish pass.

Run: uv run --project core --directory core python scripts/turn_cost.py

Reports, for three provider speeds, how much of a turn is our code and how much is
waiting on the model. This is the number to quote when asked "is the local side
fast enough": it separates the part we control from the part we do not.

It uses a stand-in model with a fixed per-delta latency, so no Provider is
contacted. Wall-clock figures come from a shared desktop and are indicative; the
statement counts printed by perf_baseline.py are the machine-independent figures.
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

SCENARIOS = (
    ("instant", "instant model (pure local work)", 6, 0.0),
    ("provider-like-10ms", "provider-like (10 ms x 30 deltas)", 30, 0.010),
    ("slow-provider-60ms", "slow provider (60 ms x 20 deltas)", 20, 0.060),
)


class TimedModel:
    """Times how long the stream spends inside the model."""

    profile_id = "offline-v1"
    supports_tools = False

    def __init__(self, deltas: int, latency: float) -> None:
        self._deltas = deltas
        self._latency = latency
        self.provider_s = 0.0

    async def stream(self, *, system, history, user_text, tools=None):  # noqa: ANN001
        from sora.ports.model import ModelChunk

        started = time.perf_counter()
        for i in range(self._deltas):
            if self._latency:
                await asyncio.sleep(self._latency)
            yield ModelChunk(text=f"片段{i}。", done=False)
        yield ModelChunk(text="", done=True)
        self.provider_s += time.perf_counter() - started


async def measure(label: str, deltas: int, latency: float) -> dict[str, object]:
    pin_scratch_root_or_force()
    from sora.application.conversation import ConversationStore
    from sora.cognition.commit import CognitiveCommitter
    from sora.cognition.emotion import AppraisalEmotionStore
    from sora.cognition.relationship import SelfRelationshipStore
    from sora.cognition.store import CognitionStore
    from sora.runtime.runs import RunController
    from sora.store import apply_migrations, create_engine, dispose_engine

    tmp = Path(tempfile.mkdtemp(prefix="sora-cost-"))
    engine = await create_engine(tmp / "c.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    model = TimedModel(deltas, latency)
    all_timing_traces: list[dict[str, object]] = []
    controller = RunController(
        store,
        model,
        emit=lambda *a, **k: asyncio.sleep(0),
        cognition=CognitionStore(engine),
        emotion=AppraisalEmotionStore(engine),
        relationship=SelfRelationshipStore(engine),
        committer=CognitiveCommitter(engine),
        runtime_timing_sink=all_timing_traces.append,
    )
    cid = await store.create_conversation()
    send_ms, stream_ms, provider_ms = [], [], []
    for i in range(8):
        before = model.provider_s
        t0 = time.perf_counter()
        result = await controller.send(conversation_id=cid, text=f"你好 {i}")
        t1 = time.perf_counter()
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
        t2 = time.perf_counter()
        send_ms.append((t1 - t0) * 1000.0)
        stream_ms.append((t2 - t1) * 1000.0)
        provider_ms.append((model.provider_s - before) * 1000.0)
    send_ms, stream_ms, provider_ms = send_ms[3:], stream_ms[3:], provider_ms[3:]
    local = statistics.median(stream_ms) - statistics.median(provider_ms)
    print(label)
    send_median = statistics.median(send_ms)
    provider_median = statistics.median(provider_ms)
    total_local = send_median + local
    print(f"   commit + context assembly (ours): {send_median:7.1f} ms")
    print(f"   inside the model (measured):      {provider_median:7.1f} ms")
    print(f"   our work during streaming:        {local:7.1f} ms")
    print(f"   total local work:                 {total_local:7.1f} ms")
    await dispose_engine(engine)
    shutil.rmtree(tmp, ignore_errors=True)
    return {
        "commit_context_ms": send_median,
        "model_ms": provider_median,
        "streaming_local_ms": local,
        "total_local_ms": total_local,
        "samples": len(send_ms),
        "stage_breakdown": summarize_runtime_timing(all_timing_traces[3:]),
    }


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json-out", type=Path, help="optional metric report destination")
    args = parser.parse_args()

    metrics: list[dict[str, object]] = []
    for case_id, label, deltas, latency in SCENARIOS:
        values = await measure(label, deltas, latency)
        metrics.append({"id": case_id, "label": label, **values})
    print()
    if args.json_out is not None:
        report = build_performance_metric_report(
            "turn-cost",
            {
                "units": "milliseconds",
                "basis": "same-process offline stand-in wall clock",
                "scenarios": metrics,
            },
        )
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"JSON {args.json_out.resolve()}")
    print("TURN_COST_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
