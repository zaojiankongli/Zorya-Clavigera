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

import asyncio
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

CASES = (
    ("fast stream (10 ms/delta), cancel at 300 ms", 0.010, 0.30),
    ("slow stream (60 ms/delta), cancel at 300 ms", 0.060, 0.30),
    ("fast stream (10 ms/delta), cancel at 1 s", 0.010, 1.00),
    ("very fast (2 ms/delta), cancel at 300 ms", 0.002, 0.30),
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


async def one_case(per_delta: float, wait: float) -> tuple[float, int, int, str, str]:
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
        started = time.perf_counter()
        await controller.cancel(run_id)
        latency_ms = (time.perf_counter() - started) * 1000.0
        returned["at"] = time.perf_counter()
        # Everything from here on is after cancel returned.
        await asyncio.sleep(0.40)
        residual = model.deltas - deltas_before
        run = await store.get_run(run_id)
        rows = await store.history(cid, limit=10)
        message = next(m for m in rows if m.id == result["assistant_message_id"])
        return latency_ms, residual, len(late), run.status if run else "missing", message.status
    finally:
        await dispose_engine(engine)


async def main() -> int:
    print(f"{'case':<44} {'p50 ms':>8} {'p95 ms':>8} {'resid':>6} {'late':>5} {'run':>10}")
    all_clean = True
    for label, per_delta, wait in CASES:
        latencies, residuals, lates = [], [], []
        run_status = set()
        for _ in range(REPEATS):
            latency, residual, late, rstat, _mstat = await one_case(per_delta, wait)
            latencies.append(latency)
            residuals.append(residual)
            lates.append(late)
            run_status.add(rstat)
        latencies.sort()
        p50 = statistics.median(latencies)
        p95 = latencies[min(len(latencies) - 1, int(len(latencies) * 0.95))]
        worst_late = max(lates)
        if worst_late:
            all_clean = False
        print(
            f"{label:<44} {p50:>8.1f} {p95:>8.1f} "
            f"{statistics.median(residuals):>6.0f} {worst_late:>5} "
            f"{'/'.join(sorted(run_status)):>10}",
            flush=True,
        )
    print()
    print("resid = deltas the model produced between the cancel request and stopping")
    print("late  = delta events emitted after cancel returned (must be 0)")
    print("CANCEL_OK" if all_clean else "CANCEL_HAS_LATE_OUTPUT")
    return 0 if all_clean else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
