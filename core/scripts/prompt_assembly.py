"""Is concurrent prompt assembly worth doing? (Measured: no.)

Run: uv run --project core --directory core python scripts/prompt_assembly.py

The reads that build the system prompt - relationship, cognitive snapshot, nickname,
reflections, care preferences, open episodes, recent tool notes - are independent of
each other, so it is tempting to run them with asyncio.gather. This measures both
forms against the same engine.

The result is that gather is ~2.5x SLOWER, because every read goes through the same
aiosqlite connection whose worker thread serialises them; concurrency adds task
overhead without overlapping any I/O. This is recorded as a measured decision so the
same idea is not re-tried.

No Provider is contacted.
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

REPEATS = 15


async def main() -> int:
    from sora.application.conversation import ConversationStore
    from sora.cognition.care_identity import CareStore
    from sora.cognition.commit import CognitiveCommitter
    from sora.cognition.episode import EpisodeStore
    from sora.cognition.reflection import ReflectionStore
    from sora.cognition.relationship import SelfRelationshipStore
    from sora.cognition.store import CognitionStore
    from sora.store import apply_migrations, create_engine, dispose_engine

    tmp = Path(tempfile.mkdtemp(prefix="sora-assembly-"))
    engine = await create_engine(tmp / "a.db")
    await apply_migrations(engine)
    try:
        store = ConversationStore(engine)
        cog = CognitionStore(engine)
        committer = CognitiveCommitter(engine)
        relationship = SelfRelationshipStore(engine)
        care = CareStore(engine)
        reflection = ReflectionStore(engine)
        episodes = EpisodeStore(engine)

        steps = {
            "relationship.prompt_snippet": lambda: relationship.prompt_snippet(),
            "committer.snapshot": lambda: committer.snapshot(),
            "prompt_nickname": lambda: cog.prompt_nickname(None),
            "reflection.list_active": lambda: reflection.list_active(limit=3),
            "care.list_preferences": lambda: care.list_preferences(for_model=True),
            "episodes.list_open": lambda: episodes.list_open(limit=2),
            "recent_tool_evidence": lambda: store.recent_tool_evidence(4),
        }

        async def serial() -> None:
            for fn in steps.values():
                await fn()

        async def concurrent() -> None:
            await asyncio.gather(*(fn() for fn in steps.values()))

        async def timed(fn, n: int = REPEATS) -> float:
            for _ in range(3):
                await fn()
            samples = []
            for _ in range(n):
                started = time.perf_counter()
                await fn()
                samples.append((time.perf_counter() - started) * 1000.0)
            return statistics.median(samples)

        serial_ms = await timed(serial)
        concurrent_ms = await timed(concurrent)
        print(f"seven independent reads, serial:   {serial_ms:7.2f} ms")
        print(f"same seven, asyncio.gather:        {concurrent_ms:7.2f} ms")
        print(f"ratio: {serial_ms / concurrent_ms:.2f}x  "
              f"({'gather wins' if concurrent_ms < serial_ms else 'serial wins'})")
        print()
        print("per-step medians:")
        for name, fn in steps.items():
            print(f"   {name:<28} {await timed(fn, 9):7.2f} ms")
        print()
        print("Conclusion: keep them serial. One aiosqlite connection serialises the")
        print("reads on its worker thread, so gather only adds task overhead.")
        print("PROMPT_ASSEMBLY_OK")
        return 0
    finally:
        await dispose_engine(engine)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
