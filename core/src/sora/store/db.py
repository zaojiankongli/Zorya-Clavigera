from __future__ import annotations

from pathlib import Path

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

INITIAL_MIGRATION_ID = "0001_initial"
ASSETS_MIGRATION_ID = "0002_assets"

INITIAL_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    id TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    conversation_id TEXT,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    state_revision INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    source TEXT NOT NULL,
    payload TEXT NOT NULL,
    conversation_id TEXT,
    run_id TEXT
);

CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    conversation_id TEXT,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    provider_profile TEXT
);
"""

ASSETS_SQL = """
CREATE TABLE IF NOT EXISTS assets (
    asset_id TEXT PRIMARY KEY,
    object_key TEXT NOT NULL,
    storage_profile TEXT NOT NULL,
    media_type TEXT NOT NULL,
    byte_size INTEGER NOT NULL,
    content_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    source_kind TEXT,
    source_ref TEXT,
    sensitivity TEXT NOT NULL,
    encryption_state TEXT NOT NULL,
    retention_policy TEXT,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS asset_references (
    asset_id TEXT NOT NULL,
    owner_type TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    purpose TEXT,
    created_at TEXT NOT NULL,
    deleted_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_asset_references_lookup
    ON asset_references (asset_id, owner_type, owner_id);

CREATE TABLE IF NOT EXISTS asset_variants (
    source_asset_id TEXT NOT NULL,
    variant_asset_id TEXT NOT NULL,
    variant_type TEXT NOT NULL,
    generator_version TEXT
);

CREATE TABLE IF NOT EXISTS object_operations (
    operation_id TEXT PRIMARY KEY,
    object_key TEXT,
    operation_type TEXT NOT NULL,
    state TEXT NOT NULL,
    attempt INTEGER NOT NULL DEFAULT 0,
    last_error TEXT
);
"""


def _sqlite_url(db_path: Path) -> str:
    return f"sqlite+aiosqlite:///{db_path.as_posix()}"


async def create_engine(db_path: Path) -> AsyncEngine:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_async_engine(_sqlite_url(db_path), pool_pre_ping=True)

    @event.listens_for(engine.sync_engine, "connect")
    def _on_connect(dbapi_connection, _record) -> None:  # type: ignore[no-untyped-def]
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()

    return engine


async def apply_migrations(engine: AsyncEngine) -> list[str]:
    applied: list[str] = []
    migrations: list[tuple[str, str]] = [
        (INITIAL_MIGRATION_ID, INITIAL_SQL),
        (ASSETS_MIGRATION_ID, ASSETS_SQL),
    ]
    async with engine.begin() as conn:
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    id TEXT PRIMARY KEY,
                    applied_at TEXT NOT NULL
                )
                """
            )
        )
        existing = {
            row[0] for row in (await conn.execute(text("SELECT id FROM schema_migrations"))).all()
        }
        for migration_id, sql in migrations:
            if migration_id in existing:
                continue
            for stmt in _split_statements(sql):
                await conn.execute(text(stmt))
            await conn.execute(
                text("INSERT INTO schema_migrations (id, applied_at) VALUES (:id, :ts)"),
                {"id": migration_id, "ts": _utc_now()},
            )
            applied.append(migration_id)
    # journal_mode change is not safe inside an active transaction.
    async with engine.connect() as conn:
        await conn.execute(text("PRAGMA journal_mode=WAL"))
    return applied


async def write_app_meta(engine: AsyncEngine, *, core_version: str, protocol_v: int) -> None:
    async with engine.begin() as conn:
        for key, value in (
            ("core_version", core_version),
            ("protocol_v", str(protocol_v)),
            ("created_at", _utc_now()),
        ):
            await conn.execute(
                text(
                    """
                    INSERT INTO app_meta (key, value) VALUES (:key, :value)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    WHERE key != 'created_at'
                    """
                ),
                {"key": key, "value": value},
            )


async def health_probe(engine: AsyncEngine) -> bool:
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
            row = (await conn.execute(text("SELECT COUNT(*) FROM schema_migrations"))).scalar_one()
            return int(row) >= 1
    except Exception:
        return False


async def dispose_engine(engine: AsyncEngine) -> None:
    await engine.dispose()


def session_factory(engine: AsyncEngine) -> async_sessionmaker:
    return async_sessionmaker(engine, expire_on_commit=False)


def _split_statements(sql: str) -> list[str]:
    parts = [p.strip() for p in sql.split(";")]
    return [p for p in parts if p]


def _utc_now() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat()
