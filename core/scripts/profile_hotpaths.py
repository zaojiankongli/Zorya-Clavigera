"""cProfile the Core hot paths, so the next optimization is chosen by data.

Run: uv run --project core --directory core python scripts/profile_hotpaths.py
     uv run --project core --directory core python scripts/profile_hotpaths.py --top 25

Profiles three provider-free scenarios in one process and prints the cumulative
time of the top functions in each. This answers "where does the time actually
go" before anyone guesses at another micro-optimization.
"""

from __future__ import annotations

import argparse
import asyncio
import cProfile
import io
import pstats
import sys
import tempfile
from pathlib import Path

from sora.scratch import pin_scratch_root_or_force

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


async def _fresh(tmp: Path, tag: str):
    from sora.store import apply_migrations, create_engine

    engine = await create_engine(tmp / f"{tag}.db")
    await apply_migrations(engine)
    return engine


async def scenario_turn(tmp: Path, turns: int) -> None:
    from sora.application.conversation import ConversationStore
    from sora.cognition.commit import CognitiveCommitter
    from sora.cognition.emotion import AppraisalEmotionStore
    from sora.cognition.relationship import SelfRelationshipStore
    from sora.cognition.store import CognitionStore
    from sora.ports.model import OfflineModel
    from sora.runtime.runs import RunController
    from sora.store import dispose_engine

    engine = await _fresh(tmp, "prof-turn")
    store = ConversationStore(engine)
    cog = CognitionStore(engine)
    controller = RunController(
        store,
        OfflineModel(),
        emit=lambda *a, **k: asyncio.sleep(0),
        cognition=cog,
        emotion=AppraisalEmotionStore(engine),
        relationship=SelfRelationshipStore(engine),
        committer=CognitiveCommitter(engine),
    )
    cid = await store.create_conversation()
    for i in range(turns):
        result = await controller.send(conversation_id=cid, text=f"我叫阿策，喜欢咖啡 {i}")
        run_id = result["run_id"]
        while True:
            run = await store.get_run(run_id)
            if run is not None and run.status in {"complete", "cancelled", "error"}:
                break
            await asyncio.sleep(0.001)
    await dispose_engine(engine)


async def scenario_retrieval(tmp: Path, queries: int) -> None:
    from sora.cognition.store import CognitionStore
    from sora.store import dispose_engine

    engine = await _fresh(tmp, "prof-retrieval")
    cog = CognitionStore(engine)
    for i in range(200):
        ev = await cog.append_evidence(content=f"user:likes=item{i}", source="prof")
        await cog.upsert_assertion(
            subject="user", predicate="likes", object=f"item{i}", source_evidence_id=ev
        )
    for i in range(queries):
        await cog.search_active(f"我喜欢什么 item{i % 50}", limit=5)
    await dispose_engine(engine)


async def scenario_startup(tmp: Path, repeats: int) -> None:
    from sora.app import open_store
    from sora.store import dispose_engine

    for i in range(repeats):
        root = tmp / f"prof-store-{i}"
        _paths, engine, _applied = await open_store(
            data_dir=root / "data", cache_dir=root / "cache"
        )
        await dispose_engine(engine)


def report(profile: cProfile.Profile, label: str, top: int) -> None:
    buffer = io.StringIO()
    stats = pstats.Stats(profile, stream=buffer).sort_stats("cumulative")
    stats.print_stats(top)
    text = buffer.getvalue()
    print(f"\n===== {label} =====", flush=True)
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if "ncalls" in line), 0)
    for line in lines[start : start + top + 2]:
        print(line.rstrip(), flush=True)


async def main() -> int:
    pin_scratch_root_or_force()
    parser = argparse.ArgumentParser()
    parser.add_argument("--top", type=int, default=18)
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="sora-prof-", ignore_cleanup_errors=True) as raw:
        tmp = Path(raw)
        for label, coro in (
            ("turn x20 (offline)", scenario_turn(tmp, 20)),
            ("retrieval x100 (200 facts)", scenario_retrieval(tmp, 100)),
            ("startup open_store x5", scenario_startup(tmp, 5)),
        ):
            profile = cProfile.Profile()
            profile.enable()
            await coro
            profile.disable()
            report(profile, label, args.top)
    print("\nPROFILE_OK", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
