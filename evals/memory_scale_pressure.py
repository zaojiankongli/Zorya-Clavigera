from __future__ import annotations

import argparse
import asyncio
import json
import tempfile
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import event, text

from sora.memory.contract import MemoryQuery
from sora.memory.providers.independent.provider import IndependentMemoryProvider
from sora.memory.providers.native.provider import NativeMemoryProvider
from sora.store import apply_migrations, create_engine

ROWS = 50000


@dataclass
class PressureMetrics:
    provider: str
    rows: int
    recall_sql: int
    decay_sql: int
    recall_hits: int


def _memory_temp_store(engine) -> None:
    @event.listens_for(engine.sync_engine, "connect")
    def _on_connect(dbapi_connection, connection_record):  # noqa: ANN001
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA temp_store=MEMORY")
        cursor.close()


def _counter(engine) -> dict:
    counter = {"count": 0}

    @event.listens_for(engine.sync_engine, "before_cursor_execute")
    def _before(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        counter["count"] += 1

    return counter


async def _native_pressure(workdir: Path) -> PressureMetrics:
    engine = await create_engine(workdir / "native.db")
    await apply_migrations(engine)
    provider = NativeMemoryProvider(engine)
    await provider.open()
    stamp = datetime.now(UTC).isoformat()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO assertions (id, subject, predicate, object, confidence, "
                "status, created_at, updated_at) VALUES (:id, '用户', :predicate, "
                ":object, 0.9, 'active', :stamp, :stamp)"
            ),
            [
                {
                    "id": f"a{index}",
                    "predicate": f"事实{index}",
                    "object": f"记忆{index}",
                    "stamp": stamp,
                }
                for index in range(ROWS)
            ],
        )
        await conn.execute(
            text(
                "INSERT INTO memory_scope_map (item_id, scope, privacy, created_at) "
                "VALUES (:id, 'private', 'private', :stamp)"
            ),
            [{"id": f"a{index}", "stamp": stamp} for index in range(ROWS)],
        )
    await provider.close()
    engine = await create_engine(workdir / "native.db")
    _memory_temp_store(engine)
    provider = NativeMemoryProvider(engine)
    await provider.open()
    counter = _counter(engine)
    try:
        before = counter["count"]
        result = await provider.recall(
            MemoryQuery(text="记忆123", scope="private", budget=10)
        )
        recall_sql = counter["count"] - before
        before = counter["count"]
        await provider.decay(datetime.now(UTC))
        decay_sql = counter["count"] - before
    finally:
        await provider.close()
    return PressureMetrics(
        provider="native",
        rows=ROWS,
        recall_sql=recall_sql,
        decay_sql=decay_sql,
        recall_hits=len(result.hits),
    )


async def _independent_pressure(workdir: Path) -> PressureMetrics:
    provider = IndependentMemoryProvider(workdir / "independent.db")
    await provider.open()
    stamp = datetime.now(UTC).isoformat()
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
    await provider.close()
    provider = IndependentMemoryProvider(workdir / "independent.db")
    await provider.open()
    _memory_temp_store(provider._engine)
    counter = _counter(provider._engine)
    try:
        before = counter["count"]
        result = await provider.recall(
            MemoryQuery(text="记忆123", scope="private", budget=10)
        )
        recall_sql = counter["count"] - before
        before = counter["count"]
        await provider.decay(datetime.now(UTC))
        decay_sql = counter["count"] - before
    finally:
        await provider.close()
    return PressureMetrics(
        provider="independent",
        rows=ROWS,
        recall_sql=recall_sql,
        decay_sql=decay_sql,
        recall_hits=len(result.hits),
    )


async def run(workdir: Path) -> list[PressureMetrics]:
    return [
        await _native_pressure(workdir),
        await _independent_pressure(workdir),
    ]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workdir", type=Path, default=None)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        workdir = args.workdir or Path(folder)
        metrics = asyncio.run(run(workdir))
        print(json.dumps([asdict(item) for item in metrics], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
