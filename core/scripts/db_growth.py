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

import argparse
import asyncio
import json
import shutil
import sys
import tempfile
from pathlib import Path

from sora.scratch import pin_scratch_root_or_force

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sora.performance import build_performance_metric_report  # noqa: E402

#: Ceiling for the one-year projection at 50 turns/day.
#:
#: **Measured 2026-10-18, not chosen blind.** The current value is 439.1 MiB, and
#: the measurement is deterministic: two runs of the same scenario both report
#: exactly 25231 bytes/turn, because this is SQLite page accounting for a fixed
#: schema and fixed turn text -- bytes, not milliseconds, so it does not move with
#: machine speed.
#:
#: Until this bound existed the script printed its projections and exited 0, so a
#: ten-fold growth regression would have stayed green: the gate proved the
#: member *ran*, not that the reading was sane. AGENTS.md forbids absolute
#: millisecond assertions, and this is not one -- it is a byte budget, which is a
#: property of the code.
#:
#: 1 GiB gives 2.3x headroom over today's 439 MiB. It is a product expectation
#: (a local single-user companion database growing a gigabyte a year at moderate
#: use is already a lot), not a tight fit around the current number -- a bound
#: tuned to the measurement would fail on the next legitimate feature.
MAX_PROJECTED_MIB_50_TURNS_PER_DAY = 1024.0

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
    pin_scratch_root_or_force()
    from sora.application.conversation import ConversationStore
    from sora.cognition.commit import CognitiveCommitter
    from sora.cognition.emotion import AppraisalEmotionStore
    from sora.cognition.relationship import SelfRelationshipStore
    from sora.cognition.store import CognitionStore
    from sora.ports.model import OfflineModel
    from sora.runtime.runs import RunController
    from sora.store import apply_migrations, create_engine, dispose_engine

    parser = argparse.ArgumentParser()
    parser.add_argument("--turns", type=int, default=50)
    parser.add_argument("--json-out", type=Path, help="optional metric report destination")
    # The budget is a flag as well as a module constant so the assertion can be
    # tested at all: a test that cannot force the over-budget branch can only
    # check that the branch exists. See tests/test_db_growth_budget.py.
    parser.add_argument(
        "--max-annual-mib",
        type=float,
        default=MAX_PROJECTED_MIB_50_TURNS_PER_DAY,
        help="annual growth budget at 50 turns/day (MiB); exceeding it fails the member",
    )
    args = parser.parse_args()
    if args.turns < 1:
        parser.error("--turns must be positive")
    if args.max_annual_mib <= 0:
        parser.error("--max-annual-mib must be positive")

    turns = args.turns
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
    shutil.rmtree(tmp, ignore_errors=True)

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
    projected_mib: dict[str, float] = {}
    for label, daily in projections:
        mib = per_turn * daily / 1024 / 1024
        projected_mib[label] = mib
        print(f"projected {label}: {mib:.1f} MiB")

    # The only assertion this member makes, and it is a byte budget rather than a
    # time: machine-independent and reproducible (two runs agree exactly). Before
    # it existed the script always exited 0, so an order-of-magnitude growth
    # regression was invisible.
    annual = projected_mib["50 turns/day x 1 year"]
    budget = args.max_annual_mib
    if annual > budget:
        print(
            f"DB_GROWTH_OVER_BUDGET: projected {annual:.1f} MiB/year at 50 turns/day"
            f" exceeds the {budget:.0f} MiB budget"
            f" (measured {per_turn:.0f} bytes/turn)"
        )
        return 1
    print(
        f"annual projection within budget: {annual:.1f} MiB <= {budget:.0f} MiB"
    )
    if args.json_out is not None:
        report = build_performance_metric_report(
            "db-growth",
            {
                "turns": turns,
                "units": "rows/bytes per turn",
                "basis": "offline Core growth scenario",
                "tables": [
                    {
                        "id": table,
                        "rows_per_turn": round(
                            (after[table][0] - before[table][0]) / turns,
                            6,
                        ),
                        "bytes_per_turn": round(
                            (after[table][1] - before[table][1]) / turns,
                            6,
                        ),
                        "total_rows": after[table][0],
                    }
                    for table in WATCHED
                    if after[table][0] - before[table][0]
                    or after[table][1] - before[table][1]
                ],
                "file_bytes_per_turn": round((size_after - size_before) / turns, 6),
                "file_size_after_bytes": size_after,
                # Reuse the dict the budget check reads, so the reported number
                # and the number that was judged cannot diverge.
                "projections_mib": projected_mib,
                "annual_budget_mib": budget,
            },
        )
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"JSON {args.json_out.resolve()}")
    print("DB_GROWTH_OK", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
