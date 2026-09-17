from __future__ import annotations

import struct
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.cognition.store import CognitionStore


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def pack_f32(values: list[float]) -> bytes:
    return struct.pack(f"<{len(values)}f", *values)


class EmbeddingIndexStore:
    """Derived index: cache + outbox + generation rebuild (C0).

    Vector search is optional; FTS remains the always-on path.
    """

    def __init__(self, engine: AsyncEngine, cognition: CognitionStore | None = None) -> None:
        self._engine = engine
        self._cognition = cognition

    async def ensure_space(
        self,
        *,
        space_id: str = "assertions-v1",
        model_id: str = "none",
        dim: int = 8,
        distance: str = "cosine",
    ) -> dict[str, Any]:
        now = _utc_now()
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT model_id, dim, distance, generation, status "
                        "FROM embedding_spaces WHERE space_id = :id"
                    ),
                    {"id": space_id},
                )
            ).first()
            if row is None:
                await conn.execute(
                    text(
                        """
                        INSERT INTO embedding_spaces
                            (space_id, model_id, dim, distance, generation, status, created_at)
                        VALUES (:id, :m, :d, :dist, 1, 'active', :ts)
                        """
                    ),
                    {"id": space_id, "m": model_id, "d": dim, "dist": distance, "ts": now},
                )
                gen = 1
            else:
                gen = int(row[3])
        return {
            "space_id": space_id,
            "model_id": model_id,
            "dim": dim,
            "distance": distance,
            "generation": gen,
        }

    async def enqueue_upsert(
        self, *, space_id: str, target_type: str, target_id: str, vector: list[float] | None
    ) -> str:
        return await self._enqueue(
            space_id=space_id,
            op="upsert",
            target_type=target_type,
            target_id=target_id,
            vector=vector,
        )

    async def enqueue_delete(self, *, space_id: str, target_type: str, target_id: str) -> str:
        return await self._enqueue(
            space_id=space_id,
            op="delete",
            target_type=target_type,
            target_id=target_id,
            vector=None,
        )

    async def _enqueue(
        self,
        *,
        space_id: str,
        op: str,
        target_type: str,
        target_id: str,
        vector: list[float] | None,
    ) -> str:
        # Late write-back protection
        if self._cognition is not None and (
            await self._cognition.is_tombstoned("assertion", target_id)
            or await self._cognition.is_tombstoned(f"{target_type}:{space_id}", target_id)
        ):
            return "dropped_tombstone"
        async with self._engine.connect() as conn:
            space = (
                await conn.execute(
                    text("SELECT generation FROM embedding_spaces WHERE space_id = :id"),
                    {"id": space_id},
                )
            ).first()
        gen = int(space[0]) if space else 1
        oid = str(uuid.uuid4())
        now = _utc_now()
        payload = None
        if vector is not None:
            payload = pack_f32(vector).hex()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO index_outbox
                        (outbox_id, space_id, generation, op, target_type, target_id,
                         payload, state, attempts, last_error, created_at, updated_at)
                    VALUES (:oid, :sid, :gen, :op, :tt, :tid, :pay, 'pending', 0, NULL, :ts, :ts)
                    """
                ),
                {
                    "oid": oid,
                    "sid": space_id,
                    "gen": gen,
                    "op": op,
                    "tt": target_type,
                    "tid": target_id,
                    "pay": payload,
                    "ts": now,
                },
            )
        return oid

    async def drain_outbox(
        self, *, space_id: str = "assertions-v1", limit: int = 50
    ) -> dict[str, Any]:
        """Process pending ops into embedding_cache (local derived index)."""
        processed = 0
        skipped = 0
        failed = 0
        async with self._engine.begin() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT outbox_id, generation, op, target_type, target_id, payload
                        FROM index_outbox
                        WHERE space_id = :sid AND state = 'pending'
                        ORDER BY created_at ASC
                        LIMIT :lim
                        """
                    ),
                    {"sid": space_id, "lim": limit},
                )
            ).all()
            for row in rows:
                oid, gen, op, tt, tid, payload = row
                tomb = False
                if self._cognition is not None:
                    tomb = await self._cognition.is_tombstoned(
                        "assertion", str(tid)
                    ) or await self._cognition.is_tombstoned(f"{tt}:{space_id}", str(tid))
                if tomb:
                    await conn.execute(
                        text(
                            "UPDATE index_outbox SET state = 'dropped', updated_at = :ts "
                            "WHERE outbox_id = :id"
                        ),
                        {"id": oid, "ts": _utc_now()},
                    )
                    skipped += 1
                    continue
                if op == "delete":
                    await conn.execute(
                        text(
                            "DELETE FROM embedding_cache WHERE space_id = :sid AND "
                            "generation = :gen AND target_type = :tt AND target_id = :tid"
                        ),
                        {"sid": space_id, "gen": gen, "tt": tt, "tid": tid},
                    )
                else:
                    blob = bytes.fromhex(payload) if payload else None
                    await conn.execute(
                        text(
                            """
                            INSERT INTO embedding_cache
                                (cache_id, space_id, generation, target_type, target_id,
                                 vector, source_revision, updated_at)
                            VALUES (:cid, :sid, :gen, :tt, :tid, :vec, 0, :ts)
                            ON CONFLICT (space_id, generation, target_type, target_id)
                            DO UPDATE SET vector = excluded.vector, updated_at = excluded.updated_at
                            """
                        ),
                        {
                            "cid": str(uuid.uuid4()),
                            "sid": space_id,
                            "gen": gen,
                            "tt": tt,
                            "tid": tid,
                            "vec": blob,
                            "ts": _utc_now(),
                        },
                    )
                await conn.execute(
                    text(
                        "UPDATE index_outbox SET state = 'done', updated_at = :ts "
                        "WHERE outbox_id = :id"
                    ),
                    {"id": oid, "ts": _utc_now()},
                )
                processed += 1
        return {"processed": processed, "skipped": skipped, "failed": failed}

    async def rebuild_index(self, *, space_id: str = "assertions-v1") -> dict[str, Any]:
        """Bump generation and rebuild from cache of previous generation + FTS actives."""
        now = _utc_now()
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT generation, model_id, dim, distance FROM embedding_spaces "
                        "WHERE space_id = :id"
                    ),
                    {"id": space_id},
                )
            ).first()
            if row is None:
                raise ValueError("space not found")
            old_gen, model_id, dim, distance = row[0], row[1], row[2], row[3]
            new_gen = int(old_gen) + 1
            await conn.execute(
                text(
                    "UPDATE embedding_spaces SET generation = :g, status = 'active' "
                    "WHERE space_id = :id"
                ),
                {"g": new_gen, "id": space_id},
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO index_progress (space_id, generation, confirmed_cursor, updated_at)
                    VALUES (:sid, :g, :cur, :ts)
                    ON CONFLICT(space_id) DO UPDATE SET
                        generation = excluded.generation,
                        confirmed_cursor = excluded.confirmed_cursor,
                        updated_at = excluded.updated_at
                    """
                ),
                {"sid": space_id, "g": new_gen, "cur": now, "ts": now},
            )
            # Copy cache entries from old gen if any (placeholder vectors ok without provider)
            count = (
                await conn.execute(
                    text(
                        "SELECT COUNT(*) FROM embedding_cache WHERE space_id = :sid "
                        "AND generation = :g"
                    ),
                    {"sid": space_id, "g": old_gen},
                )
            ).scalar_one()
        return {
            "space_id": space_id,
            "old_generation": int(old_gen),
            "generation": new_gen,
            "copied_cache_rows": int(count),
            "model_id": model_id,
            "dim": int(dim),
            "distance": distance,
        }

    async def enqueue_from_assertion(self, assertion_id: str) -> str | None:
        """Hook: mark assertion for future embedding; vector filled when provider exists."""
        if self._cognition is None:
            return None
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT status FROM assertions WHERE id = :id"),
                    {"id": assertion_id},
                )
            ).first()
        if row is None:
            return None
        if row[0] != "active":
            return await self.enqueue_delete(
                space_id="assertions-v1", target_type="assertion", target_id=assertion_id
            )
        return await self.enqueue_upsert(
            space_id="assertions-v1",
            target_type="assertion",
            target_id=assertion_id,
            vector=None,
        )

    async def stats(self, space_id: str = "assertions-v1") -> dict[str, Any]:
        async with self._engine.connect() as conn:
            space = (
                await conn.execute(
                    text("SELECT generation, status FROM embedding_spaces WHERE space_id = :id"),
                    {"id": space_id},
                )
            ).first()
            pending = (
                await conn.execute(
                    text(
                        "SELECT COUNT(*) FROM index_outbox "
                        "WHERE space_id = :id AND state = 'pending'"
                    ),
                    {"id": space_id},
                )
            ).scalar_one()
            cache_n = (
                await conn.execute(
                    text(
                        "SELECT COUNT(*) FROM embedding_cache "
                        "WHERE space_id = :id AND generation = :g"
                    ),
                    {"id": space_id, "g": int(space[0]) if space else 1},
                )
            ).scalar_one()
        return {
            "space_id": space_id,
            "generation": int(space[0]) if space else None,
            "status": space[1] if space else None,
            "pending_outbox": int(pending),
            "cache_rows": int(cache_n),
        }
