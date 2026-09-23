"""Measure how fast the database grows per conversation turn.

Run: uv run --project core --directory core python scripts/db_growth.py

Two tables written on every turn have no retention policy: memory_retrieval_traces
(one row per retrieval) and commit_traces (one row per owner change). This reports
rows and bytes added per turn so the growth is a number rather than a worry.

It does not delete anything: commit_traces is the explanation chain the
architecture contract promises, so shrinking it is a product decision, not a
cleanup the performance pass gets to make on its own.
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

WATCHED = (
    "messages",
    "runs",
    "evidence_events",
    "assertions",
    "assertion_sources",
    "memory_retrieval_traces",
    "commit_traces",
    "index_outbox",
    "embedding_cache",
    "appraisals",
    "cognitive_state",
)


async def table_stats(engine) -> dict[str, tuple[int, int]]:
    """(rows, payload bytes) per table. Bytes are a rough sum of column lengths."""
    from sqlalchemy import text

    stats: dict[str, tuple[int, int]] = {}
    async with engine.connect() as conn:
        for table in WATCHED:
            rows = (await conn.execute(text(f"SELECT COUNT(*) FROM {table}"))).scalar_one()
            stats[table] = (int(rows), 0)
        payload_columns = {
            "memory_retrieval_traces": ("query", "candidates_json", "selected_json"),
            "commit_traces": ("evidence_json", "change_json"),
            "evidence_events": ("content",),
            "messages": ("content",),
        }
        for table, columns in payload_columns.items():
            expr = " + ".join(f"COALESCE(LENGTH({column}), 0)" for column in columns)
            size = (
                await conn.execute(text(f"SELECT COALESCE(SUM({expr}), 0) FROM {table}"))
            ).scalar_one()
            stats[table] = (stats[table][0], int(size))
    return stats


async def main() -> int:
    from sora.application.conversation import ConversationStore
    from sora.cognition.commit import CognitiveCommitter
    from sora.cognition.emotion import AppraisalEmotionStore
    from sora.cognition.relationship import SelfRelationshipStore
    from sora.cognition.store import CognitionStore
    from sora.ports.model import OfflineModel
    from sora.runtime.runs import RunController
    from sora.store import apply_migrations, create_engine, dispose_engine

    turns = 50
    tmp = Path(tempfile.mkdtemp(prefix="sora-growth-"))
    db_path = tmp / "growth.db"
    engine = await create_engine(db_path)
    await apply_migrations(engine)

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

    before = await table_stats(engine)
    size_before = db_path.stat().st_size

    for i in range(turns):
        result = await controller.send(conversation_id=cid, text=f"我叫阿策，喜欢咖啡 {i}")
        run_id = result["run_id"]
        for _ in range(400):
            run = await store.get_run(run_id)
            if run is not None and run.status in {"complete", "cancelled", "error"}:
                break
            await asyncio.sleep(0.005)

    after = await table_stats(engine)
    size_after = db_path.stat().st_size
    await dispose_engine(engine)

    print(f"turns: {turns}")
    print(f"{'table':<26}{'rows/turn':>11}{'bytes/turn':>12}{'total rows':>12}")
    for table in WATCHED:
        rows_added = after[table][0] - before[table][0]
        bytes_added = after[table][1] - before[table][1]
        if rows_added == 0 and bytes_added == 0:
            continue
        print(
            f"{table:<26}{rows_added / turns:>11.2f}{bytes_added / turns:>12.0f}"
            f"{after[table][0]:>12}"
        )
    print()
    print(f"file bytes/turn: {(size_after - size_before) / turns:.0f}")
    print(f"file after {turns} turns: {size_after / 1024:.1f} KiB")
    # Extrapolate the file growth to a realistic long-term use pattern so the
    # number is comparable to a product expectation, not just a microbenchmark.
    per_turn = (size_after - size_before) / turns
    projections = (("50 turns/day x 1 year", 50 * 365), ("200 turns/day x 1 year", 200 * 365))
    for label, daily in projections:
        print(f"projected {label}: {per_turn * daily / 1024 / 1024:.1f} MiB")
    print("DB_GROWTH_OK", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
