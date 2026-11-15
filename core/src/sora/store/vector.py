from __future__ import annotations

import logging
import struct
from collections.abc import Iterable

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncEngine

logger = logging.getLogger(__name__)

VEC_PROBE_SCHEMA = """
CREATE TABLE IF NOT EXISTS vec_probe_items (
    id INTEGER PRIMARY KEY,
    embedding BLOB NOT NULL,
    meta TEXT
);

CREATE VIRTUAL TABLE IF NOT EXISTS vec_probe_index USING vec0(
    embedding float[3] distance_metric=cosine
);
"""


def pack_f32(values: Iterable[float]) -> bytes:
    vals = list(values)
    return struct.pack(f"<{len(vals)}f", *vals)


def is_enabled_from_env() -> bool:
    import os

    return os.environ.get("SORA_SQLITE_VEC", "").strip().lower() in {"1", "true", "yes", "on"}


def _raw_sqlite_connection(dbapi_connection):  # type: ignore[no-untyped-def]
    """Return sqlite3.Connection from SQLAlchemy/aiosqlite wrappers when possible."""
    # aiosqlite.Connection wraps sqlite3.Connection on ._connection
    candidate = dbapi_connection
    for _ in range(5):
        if candidate is None:
            return None
        # Prefer objects that look like stdlib sqlite3.Connection (sync enable_load_extension).
        if type(candidate).__module__ == "sqlite3":
            return candidate
        nested = getattr(candidate, "_connection", None)
        if nested is None:
            nested = getattr(candidate, "connection", None)
        if nested is None or nested is candidate:
            break
        candidate = nested
    # Fallback: duck-type sync enable_load_extension
    if candidate is not None and hasattr(candidate, "enable_load_extension"):
        # Avoid aiosqlite.Connection (methods are async).
        if type(candidate).__module__.startswith("aiosqlite"):
            return None
        return candidate
    return None


def _try_load_on_connection(dbapi_connection) -> None:  # type: ignore[no-untyped-def]
    """Best-effort per-connection load of sqlite-vec."""
    try:
        import sqlite_vec
    except ImportError:
        return
    raw = _raw_sqlite_connection(dbapi_connection)
    if raw is None:
        return
    try:
        raw.enable_load_extension(True)
        sqlite_vec.load(raw)
        raw.enable_load_extension(False)
    except Exception:
        try:
            raw.rollback()
        except Exception:
            pass


# Prevent stacking duplicate SQLAlchemy connect listeners on repeated ensure_vec calls.
_VEC_LISTENERS: set[int] = set()


async def ensure_vec(engine: AsyncEngine) -> tuple[bool, str | None]:
    """Register per-connection loader and probe. Returns (ok, version)."""
    key = id(engine.sync_engine)
    if key not in _VEC_LISTENERS:

        @event.listens_for(engine.sync_engine, "connect")
        def _on_connect(dbapi_connection, _record) -> None:  # type: ignore[no-untyped-def]
            _try_load_on_connection(dbapi_connection)

        _VEC_LISTENERS.add(key)

    # Drop pooled connections created before the listener was attached.
    await engine.dispose()

    try:
        async with engine.connect() as conn:
            version = (await conn.execute(text("SELECT vec_version()"))).scalar_one()
            return True, str(version)
    except Exception:
        # 这一路只在用户明确打开向量检索时才走；失败后健康面只有一句
        # "unavailable"，原因丢了，所以要留痕。
        logger.warning("vector search probe failed; reporting unavailable", exc_info=True)
        return False, None


async def create_probe_schema(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        for stmt in [s.strip() for s in VEC_PROBE_SCHEMA.split(";") if s.strip()]:
            await conn.execute(text(stmt))


async def upsert_probe(
    engine: AsyncEngine, *, row_id: int, embedding: list[float], meta: str = ""
) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                """
                INSERT INTO vec_probe_items (id, embedding, meta)
                VALUES (:id, :emb, :meta)
                ON CONFLICT(id) DO UPDATE SET embedding = excluded.embedding, meta = excluded.meta
                """
            ),
            {"id": row_id, "emb": pack_f32(embedding), "meta": meta},
        )
        await conn.execute(text("DELETE FROM vec_probe_index WHERE rowid = :id"), {"id": row_id})
        await conn.execute(
            text("INSERT INTO vec_probe_index (rowid, embedding) VALUES (:id, :emb)"),
            {"id": row_id, "emb": pack_f32(embedding)},
        )


async def knn_probe(
    engine: AsyncEngine, query: list[float], top_k: int = 3
) -> list[tuple[int, float]]:
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    """
                    SELECT rowid AS id, distance
                    FROM vec_probe_index
                    WHERE embedding MATCH :q
                    ORDER BY distance
                    LIMIT :k
                    """
                ),
                {"q": pack_f32(query), "k": top_k},
            )
        ).all()
        return [(int(r[0]), float(r[1])) for r in rows]


async def delete_probe(engine: AsyncEngine, row_id: int) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM vec_probe_items WHERE id = :id"), {"id": row_id})
        await conn.execute(text("DELETE FROM vec_probe_index WHERE rowid = :id"), {"id": row_id})
