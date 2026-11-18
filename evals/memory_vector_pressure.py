from __future__ import annotations

import argparse
import asyncio
import json
import random
import tempfile
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import event, text

from sora.memory.contract import MemoryQuery
from sora.memory.providers.independent.provider import IndependentMemoryProvider

ROWS = 50000
DEFAULT_VECTOR_ROWS = 200
DIMS = 1024


@dataclass
class VectorPressureMetrics:
    rows: int
    vector_rows: int
    search_sql: int
    hits: int


def _counter(engine) -> dict:
    counter = {"count": 0}

    @event.listens_for(engine.sync_engine, "before_cursor_execute")
    def _before(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        counter["count"] += 1

    return counter


async def run(workdir: Path, vector_rows: int = DEFAULT_VECTOR_ROWS) -> VectorPressureMetrics:
    provider = IndependentMemoryProvider(workdir / "memory.db")
    await provider.open()
    stamp = datetime.now(UTC).isoformat()
    rng = random.Random(20261118)
    vectors = [
        [rng.uniform(-1.0, 1.0) for _ in range(DIMS)]
        for _ in range(vector_rows)
    ]
    try:
        async with provider._engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO memory_items (id, type, scope, privacy, subject, "
                    "predicate, object, value, narrative, recorded_at, source, "
                    "confidence, strength, version, state, extra) VALUES "
                    "(:id, 'fact', 'private', 'private', '用户', :predicate, :object, "
                    ":object, :narrative, :stamp, '', 0.9, 1.0, 1, 'active', '{}')"
                ),
                [
                    {
                        "id": f"i{index}",
                        "predicate": f"事实{index}",
                        "object": f"记忆{index}",
                        "narrative": f"记忆{index}",
                        "stamp": stamp,
                    }
                    for index in range(ROWS)
                ],
            )
            await conn.execute(
                text(
                    "INSERT INTO memory_embeddings (item_id, model, vector) "
                    "VALUES (:item_id, 'bge-m3', :vector)"
                ),
                [
                    {
                        "item_id": f"i{index}",
                        "vector": json.dumps(vectors[index]),
                    }
                    for index in range(vector_rows)
                ],
            )
        await provider.close()
        provider = IndependentMemoryProvider(workdir / "memory.db")
        await provider.open()
        counter = _counter(provider._engine)
        query_vector = vectors[0]
        before = counter["count"]
        hits = await provider._store.search(
            MemoryQuery(text="记忆123", scope="private", budget=10),
            query_vector=query_vector,
        )
        search_sql = counter["count"] - before
    finally:
        await provider.close()
    return VectorPressureMetrics(
        rows=ROWS,
        vector_rows=vector_rows,
        search_sql=search_sql,
        hits=len(hits),
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workdir", type=Path, default=None)
    parser.add_argument("--vector-rows", type=int, default=DEFAULT_VECTOR_ROWS)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        workdir = args.workdir or Path(folder)
        metrics = asyncio.run(run(workdir, args.vector_rows))
        print(json.dumps(asdict(metrics), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
