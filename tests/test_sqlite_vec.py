from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.vector import (
    create_probe_schema,
    delete_probe,
    ensure_vec,
    knn_probe,
    upsert_probe,
)


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def test_ensure_vec_or_skip(engine) -> None:
    ok, version = await ensure_vec(engine)
    if not ok:
        pytest.skip("sqlite-vec not installed in this environment")
    assert version
    assert await create_probe_schema(engine) is None


async def test_knn_and_delete_when_available(engine) -> None:
    ok, _ = await ensure_vec(engine)
    if not ok:
        pytest.skip("sqlite-vec not installed")
    await create_probe_schema(engine)
    await upsert_probe(engine, row_id=1, embedding=[1.0, 0.0, 0.0], meta="a")
    await upsert_probe(engine, row_id=2, embedding=[0.0, 1.0, 0.0], meta="b")
    await upsert_probe(engine, row_id=3, embedding=[0.9, 0.1, 0.0], meta="c")
    hits = await knn_probe(engine, [1.0, 0.0, 0.0], top_k=2)
    assert hits
    assert hits[0][0] in {1, 3}
    await delete_probe(engine, 1)
    hits2 = await knn_probe(engine, [1.0, 0.0, 0.0], top_k=3)
    assert all(row_id != 1 for row_id, _ in hits2)


async def test_reconnect_still_loads(tmp_path: Path) -> None:
    db = tmp_path / "vec.db"
    eng = await create_engine(db)
    try:
        ok, _ = await ensure_vec(eng)
        if not ok:
            pytest.skip("sqlite-vec not installed")
        await create_probe_schema(eng)
        await upsert_probe(eng, row_id=9, embedding=[0.2, 0.3, 0.9])
        await dispose_engine(eng)
        eng2 = await create_engine(db)
        try:
            ok2, _ = await ensure_vec(eng2)
            assert ok2
            hits = await knn_probe(eng2, [0.2, 0.3, 0.9], top_k=1)
            assert hits and hits[0][0] == 9
        finally:
            await dispose_engine(eng2)
    finally:
        await dispose_engine(eng)


async def test_missing_extension_keeps_sqlite(tmp_path: Path) -> None:
    # Even if vec fails, engine remains usable for normal SQL.
    eng = await create_engine(tmp_path / "plain.db")
    try:
        await apply_migrations(eng)
        ok, _ = await ensure_vec(eng)
        # ok may be True if extra installed; both paths are valid.
        assert ok in {True, False}
        from sqlalchemy import text

        async with eng.connect() as conn:
            n = (await conn.execute(text("SELECT COUNT(*) FROM schema_migrations"))).scalar_one()
        assert int(n) >= 1
    finally:
        await dispose_engine(eng)
