"""Long-session memory and state stability.

Run: uv run --project core --directory core python scripts/session_stability.py

A companion process is meant to stay up for days, and the architecture contract
(§11.3) requires measuring resident resources rather than only latency. This runs
400 turns in one process and reports, every 100 turns:

* traced Python heap (tracemalloc), with the harness retaining nothing so the
  number reflects the product;
* live asyncio tasks;
* RunController's internal run maps, which must not accumulate;
* the size of the process's own data structures.

A steady figure is the pass condition. No Provider is contacted.

An earlier version of this measurement retained every emitted event in a list
owned by the probe, which made growth look like ~1000 KiB over 300 turns when the
product contributed ~178 KiB. Do not retain per-turn payloads when measuring.
"""

from __future__ import annotations

import asyncio
import gc
import shutil
import sys
import tempfile
import tracemalloc
from pathlib import Path

from sora.scratch import pin_scratch_root_or_force

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

TURNS = 400
SAMPLE_EVERY = 100


async def main() -> int:
    pin_scratch_root_or_force()
    from sora.application.conversation import ConversationStore
    from sora.cognition.commit import CognitiveCommitter
    from sora.cognition.emotion import AppraisalEmotionStore
    from sora.cognition.indexing import EmbeddingIndexStore
    from sora.cognition.relationship import SelfRelationshipStore
    from sora.cognition.store import CognitionStore
    from sora.ports.model import ModelChunk
    from sora.runtime.runs import RunController
    from sora.store import apply_migrations, create_engine, dispose_engine

    class Short:
        """A local stand-in model: no Provider is contacted."""

        profile_id = "offline-v1"
        supports_tools = False

        async def stream(self, *, system, history, user_text, tools=None):  # noqa: ANN001
            yield ModelChunk(text="好的。", done=False)
            yield ModelChunk(text="", done=True)

    tmp = Path(tempfile.mkdtemp(prefix="sora-stability-"))
    engine = await create_engine(tmp / "s.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    cog = CognitionStore(engine)
    index = EmbeddingIndexStore(engine, cognition=cog)
    await index.ensure_space()
    emitted = {"n": 0}

    async def emit(kind: str, payload: dict) -> None:
        # Count only. Retaining payloads here would measure the harness.
        emitted["n"] += 1

    controller = RunController(
        store,
        Short(),
        emit=emit,
        cognition=cog,
        emotion=AppraisalEmotionStore(engine),
        relationship=SelfRelationshipStore(engine),
        committer=CognitiveCommitter(engine),
        indexing=index,
    )
    cid = await store.create_conversation()

    tracemalloc.start()
    samples: list[tuple[int, float, int, int]] = []
    print(f"{'turn':>6} {'traced KiB':>11} {'tasks':>6} {'_active':>8} {'_by_conv':>9}")
    for turn in range(1, TURNS + 1):
        result = await controller.send(conversation_id=cid, text=f"第 {turn} 轮")
        run_id = result["run_id"]
        while True:
            run = await store.get_run(run_id)
            if run is not None and run.status in {"complete", "cancelled", "error"}:
                break
            await asyncio.sleep(0.001)
        if turn % SAMPLE_EVERY == 0:
            gc.collect()
            current, _peak = tracemalloc.get_traced_memory()
            samples.append(
                (turn, current / 1024, len(asyncio.all_tasks()), len(controller._active))
            )
            print(
                f"{turn:>6} {current / 1024:>11.1f} {len(asyncio.all_tasks()):>6} "
                f"{len(controller._active):>8} {len(controller._by_conversation):>9}",
                flush=True,
            )
    tracemalloc.stop()

    first = samples[0][1]
    last = samples[-1][1]
    print()
    print(f"traced heap: {first:.1f} KiB at turn {samples[0][0]} -> {last:.1f} KiB at {TURNS}")
    print(f"growth: {last - first:+.1f} KiB over {TURNS - samples[0][0]} turns")
    print(f"emitted events: {emitted['n']} (counted, not retained)")
    print(f"controller._active entries at end: {len(controller._active)}")
    print(f"controller._by_conversation entries at end: {len(controller._by_conversation)}")

    # The controller keeps at most one active run per conversation, so its maps
    # must stay at or below one entry for the single conversation used here.
    ok = (
        len(controller._active) <= 1
        and len(controller._by_conversation) <= 1
        and (last - first) < 4096
    )
    await dispose_engine(engine)
    shutil.rmtree(tmp, ignore_errors=True)
    print("SESSION_STABILITY_OK" if ok else "SESSION_STABILITY_GROWTH_DETECTED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
