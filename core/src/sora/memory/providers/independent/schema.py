from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS memory_events (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    source TEXT NOT NULL,
    scope TEXT NOT NULL,
    privacy TEXT NOT NULL,
    occurred_at TEXT,
    recorded_at TEXT NOT NULL,
    payload TEXT NOT NULL,
    consolidated INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS memory_items (
    id TEXT PRIMARY KEY,
    type TEXT NOT NULL,
    scope TEXT NOT NULL,
    privacy TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    predicate TEXT NOT NULL DEFAULT '',
    object TEXT NOT NULL DEFAULT '',
    value TEXT NOT NULL DEFAULT '',
    narrative TEXT NOT NULL DEFAULT '',
    occurred_at TEXT,
    recorded_at TEXT NOT NULL,
    valid_from TEXT,
    valid_to TEXT,
    source TEXT NOT NULL DEFAULT '',
    confidence REAL NOT NULL DEFAULT 1.0,
    strength REAL NOT NULL DEFAULT 1.0,
    version INTEGER NOT NULL DEFAULT 1,
    state TEXT NOT NULL DEFAULT 'active',
    decay_profile TEXT NOT NULL DEFAULT 'default',
    extra TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS memory_versions (
    item_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    snapshot TEXT NOT NULL,
    created_at TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (item_id, version)
);

CREATE TABLE IF NOT EXISTS memory_embeddings (
    item_id TEXT PRIMARY KEY,
    model TEXT NOT NULL,
    vector TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS memory_traces (
    id TEXT PRIMARY KEY,
    query TEXT NOT NULL,
    hits TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS memory_quality (
    metric TEXT PRIMARY KEY,
    value REAL NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_memory_items_scope_state
ON memory_items (scope, state);

CREATE INDEX IF NOT EXISTS idx_memory_items_subject
ON memory_items (subject);

CREATE INDEX IF NOT EXISTS idx_memory_events_scope_consolidated
ON memory_events (scope, consolidated);
"""


async def ensure_memory_tables(conn: AsyncConnection) -> None:
    for statement in SCHEMA_SQL.split(";"):
        if statement.strip():
            await conn.execute(text(statement))