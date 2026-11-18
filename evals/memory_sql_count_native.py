from __future__ import annotations

import argparse
import asyncio
import json
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

from sqlalchemy import event

from sora.memory.contract import MemoryCandidate, MemoryEvent, MemoryQuery
from sora.memory.providers.native.provider import NativeMemoryProvider
from sora.store import apply_migrations, create_engine


@dataclass
class SqlMetrics:
    facts: int
    queries: int
    average_sql_per_recall: float


def _counter(engine) -> dict:
    counter = {"count": 0}

    @event.listens_for(engine.sync_engine, "before_cursor_execute")
    def _before(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        counter["count"] += 1

    return counter


async def run_suite(db_path: Path, dataset: dict) -> SqlMetrics:
    engine = await create_engine(db_path)
    await apply_migrations(engine)
    provider = NativeMemoryProvider(engine)
    await provider.open()
    counter = _counter(engine)
    try:
        for index, fact in enumerate(dataset["facts"]):
            evidence_id = await provider.observe(
                MemoryEvent(kind="turn", source="sql", payload={"text": fact})
            )
            await provider.remember(
                MemoryCandidate(
                    type="fact",
                    scope="private",
                    privacy="private",
                    claim={
                        "subject": "用户",
                        "predicate": f"事实{index}",
                        "object": fact,
                        "value": fact,
                    },
                    narrative=fact,
                    source=evidence_id,
                    confidence=0.9,
                )
            )
        statements = 0
        for query in dataset["queries"]:
            before = counter["count"]
            await provider.recall(MemoryQuery(text=query["text"], scope="private"))
            statements += counter["count"] - before
        return SqlMetrics(
            facts=len(dataset["facts"]),
            queries=len(dataset["queries"]),
            average_sql_per_recall=statements / max(1, len(dataset["queries"])),
        )
    finally:
        await provider.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=None)
    args = parser.parse_args()
    dataset = json.loads(
        (
            Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "memory_quality_set.json"
        ).read_text(encoding="utf-8")
    )
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        db_path = args.db or Path(folder) / "memory-sql-native.db"
        metrics = asyncio.run(run_suite(db_path, dataset))
        print(json.dumps(asdict(metrics), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
