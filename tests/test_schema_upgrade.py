"""An existing installation must upgrade to the current schema cleanly.

The realistic legacy case is a database produced by an earlier release: migrations
0001..0023 applied, 0024 not. This builds exactly that using the real runner and then
upgrades it, so a migration that depends on a column a later migration adds shows up
here rather than on a user's machine.

It also checks that every index in 0024 references only columns that exist once all
migrations have run.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.db import (
    _HOTPATH_INDEXES,
    HOTPATH_INDEX_MIGRATION_ID,
    MIGRATION_IDS,
)


@pytest_asyncio.fixture
async def legacy_db(tmp_path: Path):
    """A database as an earlier release left it: 0001..0023 applied, 0024 not."""
    path = tmp_path / "state.db"
    engine = await create_engine(path)
    await apply_migrations(engine)
    async with engine.begin() as conn:
        for name, _statement in _HOTPATH_INDEXES:
            await conn.execute(text(f"DROP INDEX IF EXISTS {name}"))
        await conn.execute(
            text("DELETE FROM schema_migrations WHERE id = :id"),
            {"id": HOTPATH_INDEX_MIGRATION_ID},
        )
    await dispose_engine(engine)
    yield path


async def test_legacy_database_upgrades_to_current_schema(legacy_db: Path) -> None:
    engine = await create_engine(legacy_db)
    try:
        applied = await apply_migrations(engine)
        assert applied == [HOTPATH_INDEX_MIGRATION_ID], applied
        async with engine.connect() as conn:
            names = {
                row[0]
                for row in (
                    await conn.execute(
                        text("SELECT name FROM sqlite_master WHERE type = 'index'")
                    )
                ).all()
            }
        missing = [name for name, _statement in _HOTPATH_INDEXES if name not in names]
        assert missing == [], f"indexes not created on upgrade: {missing}"
    finally:
        await dispose_engine(engine)


async def test_upgrade_is_idempotent(legacy_db: Path) -> None:
    engine = await create_engine(legacy_db)
    try:
        assert await apply_migrations(engine) == [HOTPATH_INDEX_MIGRATION_ID]
        assert await apply_migrations(engine) == []
    finally:
        await dispose_engine(engine)


async def test_every_hotpath_index_references_existing_columns(
    legacy_db: Path,
) -> None:
    """An index over a column that never exists would fail only on a real install."""
    engine = await create_engine(legacy_db)
    await apply_migrations(engine)
    try:
        async with engine.connect() as conn:
            problems = []
            for name, statement in _HOTPATH_INDEXES:
                match = re.search(r"ON\s+(\w+)\s*\((.+)\)\s*$", statement)
                if not match:
                    continue
                table, columns = match.group(1), match.group(2)
                have = {
                    row[1]
                    for row in (
                        await conn.execute(text(f"PRAGMA table_info({table})"))
                    ).all()
                }
                for raw in columns.split(","):
                    column = raw.strip()
                    # Expression indexes such as lower(object) are not plain names.
                    inner = re.match(r"\w+\(\s*(\w+)\s*\)", column)
                    if inner:
                        column = inner.group(1)
                    if column and column not in have:
                        problems.append(f"{name}: {table}.{column}")
        assert problems == [], problems
    finally:
        await dispose_engine(engine)


async def test_migration_plan_matches_the_recorded_ids(legacy_db: Path) -> None:
    """The recorded ids must be exactly MIGRATION_IDS once everything has run."""
    engine = await create_engine(legacy_db)
    try:
        await apply_migrations(engine)
        async with engine.connect() as conn:
            recorded = {
                row[0]
                for row in (await conn.execute(text("SELECT id FROM schema_migrations"))).all()
            }
        assert recorded == set(MIGRATION_IDS)
    finally:
        await dispose_engine(engine)
