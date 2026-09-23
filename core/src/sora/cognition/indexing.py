from __future__ import annotations

import math
import struct
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.cognition.retrieval import encode_fact_for_embedding, facts_for_query
from sora.cognition.store import CognitionStore
from sora.ports.embedding import EMBED_BATCH_SIZE


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def pack_f32(values: list[float]) -> bytes:
    return struct.pack(f"<{len(values)}f", *values)


def _unpack_f32(blob: bytes) -> list[float]:
    count = len(blob) // 4
    return list(struct.unpack(f"<{count}f", blob[: count * 4]))


def _cosine(left: list[float], right: list[float]) -> float:
    if not left or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    return dot / (left_norm * right_norm)


class EmbeddingIndexStore:
    """Derived index: cache + outbox + generation rebuild (C0).

    Vector search is optional; FTS remains the always-on path.
    """

    def __init__(
        self,
        engine: AsyncEngine,
        cognition: CognitionStore | None = None,
        embedding: Any | None = None,
    ) -> None:
        self._engine = engine
        self._cognition = cognition
        self._embedding = embedding

    def _embedding_enabled(self) -> bool:
        from sora.config import PROVIDER_STATUS

        return (
            PROVIDER_STATUS.get("embedding", "disabled") not in {"", "disabled"}
            and self._embedding is not None
        )

    async def catch_up(self, space_id: str = "assertions-v1") -> dict[str, Any] | None:
        """Fill pending and null cache rows when embedding is configured. Disabled is a no-op."""
        if not self._embedding_enabled():
            return None
        return await self.drain_outbox(space_id=space_id)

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
        oid = str(uuid.uuid4())
        now = _utc_now()
        payload = None
        if vector is not None:
            payload = pack_f32(vector).hex()
        async with self._engine.begin() as conn:
            await conn.execute(text("UPDATE memory_context_state SET revision=revision WHERE id=1"))
            # Read the generation on the same connection that writes the row: the
            # previous two-checkout version could stamp a generation that had
            # already been superseded between the read and the insert.
            space = (
                await conn.execute(
                    text("SELECT generation FROM embedding_spaces WHERE space_id = :id"),
                    {"id": space_id},
                )
            ).first()
            gen = int(space[0]) if space else 1
            if op == "upsert":
                blocked = (
                    await conn.execute(
                        text("""
                    SELECT 1 FROM memory_tombstones WHERE target_id = :id
                    AND target_type IN ('assertion', :qualified)
                """),
                        {"id": target_id, "qualified": f"{target_type}:{space_id}"},
                    )
                ).first()
                if blocked:
                    return "dropped_tombstone"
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

    async def _enqueue_null_cache_rows(self, space_id: str) -> None:
        """Queue current-generation cache holes so a later drain can fill them."""
        async with self._engine.connect() as conn:
            space = (
                await conn.execute(
                    text("SELECT generation FROM embedding_spaces WHERE space_id = :id"),
                    {"id": space_id},
                )
            ).first()
            if space is None:
                return
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT c.target_id
                        FROM embedding_cache c
                        JOIN assertions a ON a.id = c.target_id
                        WHERE c.space_id = :sid AND c.generation = :g
                          AND c.target_type = 'assertion' AND c.vector IS NULL
                          AND a.status = 'active'
                          AND NOT EXISTS (
                            SELECT 1 FROM index_outbox o
                            WHERE o.space_id = :sid AND o.target_id = c.target_id
                              AND o.state = 'pending' AND o.op = 'upsert'
                          )
                        """
                    ),
                    {"sid": space_id, "g": int(space[0])},
                )
            ).all()
        for row in rows:
            await self.enqueue_upsert(
                space_id=space_id, target_type="assertion", target_id=row[0], vector=None
            )

    async def _embed_missing_payloads(
        self, rows: list[Any]
    ) -> tuple[dict[str, list[float]], int]:
        need: list[str] = []
        seen: set[str] = set()
        for _oid, _gen, op, tt, tid, payload in rows:
            if op != "upsert" or payload or tt != "assertion" or tid in seen:
                continue
            seen.add(tid)
            need.append(tid)
        if not need or self._cognition is None or self._embedding is None:
            return {}, 0
        facts = await self._cognition.get_assertions(need)
        vectors: dict[str, list[float]] = {}
        failed = 0
        # One request per batch instead of one per fact. With a real provider the
        # per-fact form costs a network round trip each: draining 50 pending facts
        # against a 50 ms round trip measured 3.3 s, versus ~50 ms for one batched
        # request. A batch that fails falls back to per-fact calls so one bad
        # input cannot lose the whole batch.
        texts = [(fact, encode_fact_for_embedding(fact)) for fact in facts]
        for start in range(0, len(texts), EMBED_BATCH_SIZE):
            batch = texts[start : start + EMBED_BATCH_SIZE]
            try:
                produced = await self._embedding.embed_many([text for _fact, text in batch])
            except Exception:
                produced = []
            if len(produced) != len(batch):
                produced = []
            for (fact, _text), vector in zip(batch, produced, strict=False):
                if vector:
                    vectors[fact.id] = vector
            missing = [fact for fact, _text in batch if fact.id not in vectors]
            for fact in missing:
                try:
                    vector = await self._embedding.embed(encode_fact_for_embedding(fact))
                except Exception:
                    vector = None
                if vector:
                    vectors[fact.id] = vector
                else:
                    failed += 1
        known = {fact.id for fact in facts}
        failed += sum(1 for item in need if item not in vectors and item not in known)
        return vectors, failed

    async def drain_outbox(
        self, *, space_id: str = "assertions-v1", limit: int = 50
    ) -> dict[str, Any]:
        """Process pending ops into embedding_cache (local derived index).

        Configured embedding fills missing payloads from ``encode_fact_for_embedding``.
        Disabled embedding still writes a cache row with a null vector and does not
        call a provider. HTTP embedding happens outside the SQLite transaction.
        """
        processed = 0
        skipped = 0
        failed = 0
        if self._embedding_enabled():
            await self._enqueue_null_cache_rows(space_id)
        async with self._engine.connect() as conn:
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
        vectors: dict[str, list[float]] = {}
        if self._embedding_enabled() and rows:
            vectors, embed_failed = await self._embed_missing_payloads(list(rows))
            failed += embed_failed
        async with self._engine.begin() as conn:
            await conn.execute(text("UPDATE memory_context_state SET revision=revision WHERE id=1"))
            # The active generation cannot change inside this transaction, so it
            # is read once for the whole batch instead of once per pending row.
            space_gen = (
                await conn.execute(
                    text("SELECT generation FROM embedding_spaces WHERE space_id = :id"),
                    {"id": space_id},
                )
            ).scalar_one_or_none()
            for row in rows:
                oid, gen, op, tt, tid, payload = row
                if space_gen is None or int(space_gen) != int(gen):
                    await conn.execute(
                        text(
                            "UPDATE index_outbox SET state = 'dropped', payload = NULL, "
                            "updated_at = :ts WHERE outbox_id = :id"
                        ),
                        {"id": oid, "ts": _utc_now()},
                    )
                    skipped += 1
                    continue
                tomb = False
                if op == "upsert":
                    tomb = (
                        await conn.execute(
                            text("""
                        SELECT 1 FROM memory_tombstones WHERE target_id = :id
                        AND target_type IN ('assertion', :qualified)
                    """),
                            {"id": tid, "qualified": f"{tt}:{space_id}"},
                        )
                    ).first() is not None
                    if tt == "assertion":
                        status = (
                            await conn.execute(
                                text("SELECT status FROM assertions WHERE id = :id"), {"id": tid}
                            )
                        ).scalar_one_or_none()
                        tomb = tomb or status != "active"
                if tomb:
                    await conn.execute(
                        text(
                            "UPDATE index_outbox SET state = 'dropped', "
                            "payload = NULL, updated_at = :ts "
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
                    if payload:
                        blob: bytes | None = bytes.fromhex(payload)
                    elif self._embedding_enabled():
                        vector = vectors.get(tid)
                        if not vector:
                            continue
                        blob = pack_f32(vector)
                    else:
                        blob = None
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

    async def rebuild_index(
        self, *, space_id: str = "assertions-v1", _shadow_verifier: Any | None = None
    ) -> dict[str, Any]:
        """Rebuild a shadow generation, verify it, then switch. Failure keeps the old one.

        Active assertion rows are copied from the previous cache. Tombstoned or
        inactive assertions are not copied, and a pending delete for the old
        generation is applied before the copy. The live generation stays put
        until the shadow row count matches that filtered source. A mismatch
        deletes the shadow and leaves status active on the old generation.
        """
        now = _utc_now()
        async with self._engine.begin() as conn:
            await conn.execute(text("UPDATE memory_context_state SET revision=revision WHERE id=1"))
            row = (
                await conn.execute(
                    text(
                        "SELECT generation, model_id, dim, distance, status FROM embedding_spaces "
                        "WHERE space_id = :id"
                    ),
                    {"id": space_id},
                )
            ).first()
            if row is None:
                raise ValueError("space not found")
            old_gen = int(row[0])
            model_id, dim, distance, previous_status = row[1], row[2], row[3], row[4]
            new_gen = old_gen + 1
            await conn.execute(
                text(
                    "UPDATE embedding_spaces SET status = 'rebuilding' WHERE space_id = :id"
                ),
                {"id": space_id},
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO embedding_cache
                        (cache_id, space_id, generation, target_type, target_id,
                         vector, source_revision, updated_at)
                    SELECT :prefix || target_id, space_id, :new, target_type, target_id,
                           vector, source_revision, :ts
                    FROM embedding_cache
                    WHERE space_id = :sid AND generation = :old AND target_type = 'assertion'
                      AND NOT EXISTS (
                        SELECT 1 FROM memory_tombstones t
                        WHERE t.target_id = embedding_cache.target_id
                          AND t.target_type IN ('assertion', :qualified)
                      )
                      AND EXISTS (
                        SELECT 1 FROM assertions a
                        WHERE a.id = embedding_cache.target_id AND a.status = 'active'
                      )
                      AND NOT EXISTS (
                        SELECT 1 FROM index_outbox o
                        WHERE o.space_id = :sid AND o.generation = :old
                          AND o.op = 'delete' AND o.state = 'pending'
                          AND o.target_type = 'assertion'
                          AND o.target_id = embedding_cache.target_id
                      )
                    UNION ALL
                    SELECT :prefix || a.id, :sid, :new, 'assertion', a.id,
                           NULL, 0, :ts
                    FROM assertions a
                    WHERE a.status = 'active'
                      AND NOT EXISTS (
                        SELECT 1 FROM memory_tombstones t
                        WHERE t.target_id = a.id
                          AND t.target_type IN ('assertion', :qualified)
                      )
                      AND NOT EXISTS (
                        SELECT 1 FROM embedding_cache c
                        WHERE c.space_id = :sid AND c.generation = :old
                          AND c.target_type = 'assertion' AND c.target_id = a.id
                      )
                    """
                ),
                {
                    "prefix": f"rebuild-{new_gen}-",
                    "new": new_gen,
                    "ts": now,
                    "sid": space_id,
                    "old": old_gen,
                    "qualified": f"assertion:{space_id}",
                },
            )
            copied = (
                await conn.execute(
                    text(
                        "SELECT COUNT(*) FROM embedding_cache "
                        "WHERE space_id = :sid AND generation = :g AND target_type = 'assertion'"
                    ),
                    {"sid": space_id, "g": new_gen},
                )
            ).scalar_one()
            expected = (
                await conn.execute(
                    text(
                        """
                        SELECT COUNT(*) FROM assertions a
                        WHERE a.status = 'active'
                          AND NOT EXISTS (
                            SELECT 1 FROM memory_tombstones t
                            WHERE t.target_id = a.id
                              AND t.target_type IN ('assertion', :qualified)
                          )
                          AND NOT EXISTS (
                            SELECT 1 FROM index_outbox o
                            WHERE o.space_id = :sid AND o.generation = :old
                              AND o.op = 'delete' AND o.state = 'pending'
                              AND o.target_type = 'assertion' AND o.target_id = a.id
                          )
                        """
                    ),
                    {"sid": space_id, "old": old_gen, "qualified": f"assertion:{space_id}"},
                )
            ).scalar_one()
            verified = int(copied) == int(expected)
            if verified and _shadow_verifier is not None:
                verified = bool(_shadow_verifier(int(copied), int(expected)))
            if not verified:
                await conn.execute(
                    text(
                        "DELETE FROM embedding_cache WHERE space_id = :sid AND generation = :g"
                    ),
                    {"sid": space_id, "g": new_gen},
                )
                await conn.execute(
                    text(
                        "UPDATE embedding_spaces SET generation = :g, status = 'active' "
                        "WHERE space_id = :id"
                    ),
                    {"g": old_gen, "id": space_id},
                )
                return {
                    "space_id": space_id,
                    "old_generation": old_gen,
                    "generation": old_gen,
                    "copied_cache_rows": 0,
                    "switched": False,
                    "status": previous_status or "active",
                    "model_id": model_id,
                    "dim": int(dim),
                    "distance": distance,
                }
            await conn.execute(
                text(
                    """
                    DELETE FROM embedding_cache
                    WHERE space_id = :sid AND generation = :old AND target_type = 'assertion'
                      AND target_id IN (
                        SELECT target_id FROM index_outbox
                        WHERE space_id = :sid AND generation = :old
                          AND op = 'delete' AND state = 'pending' AND target_type = 'assertion'
                      )
                    """
                ),
                {"sid": space_id, "old": old_gen},
            )
            await conn.execute(
                text(
                    "UPDATE index_outbox SET state = 'done', updated_at = :ts "
                    "WHERE space_id = :sid AND generation = :old AND op = 'delete' "
                    "AND state = 'pending'"
                ),
                {"ts": now, "sid": space_id, "old": old_gen},
            )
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
        return {
            "space_id": space_id,
            "old_generation": old_gen,
            "generation": new_gen,
            "copied_cache_rows": int(copied),
            "switched": True,
            "status": "active",
            "model_id": model_id,
            "dim": int(dim),
            "distance": distance,
        }

    async def vector_candidates(
        self,
        query: str,
        *,
        limit: int = 5,
        allowed_ids: list[str] | None = None,
        query_vector: list[float] | None = None,
    ) -> list[str]:
        """Order cached vectors inside facts the query policy already allows.

        Embedding may reorder those facts. It cannot add a superseded row to a
        current question, answer "earliest" with the newest fact, or fill an
        empty abstain. This reads stored vectors only and does not call a provider.
        Ranking uses ``query_vector``; the query text still applies time and
        predicate rules.
        """
        from sora.config import PROVIDER_STATUS

        if PROVIDER_STATUS.get("embedding", "disabled") in {"", "disabled"}:
            return []
        if not allowed_ids:
            return []
        allowed = list(dict.fromkeys(allowed_ids))
        async with self._engine.connect() as conn:
            space = (
                await conn.execute(
                    text(
                        "SELECT generation FROM embedding_spaces "
                        "WHERE space_id = 'assertions-v1' AND status = 'active'"
                    )
                )
            ).first()
            if space is None:
                return []
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT a.id, a.subject, a.predicate, a.object, a.status,
                               a.created_at, c.vector
                        FROM embedding_cache c
                        JOIN assertions a ON a.id = c.target_id
                        WHERE c.space_id = 'assertions-v1' AND c.generation = :g
                          AND c.target_type = 'assertion' AND c.vector IS NOT NULL
                          AND a.id IN :ids
                        """
                    ).bindparams(bindparam("ids", expanding=True)),
                    {"g": int(space[0]), "ids": allowed},
                )
            ).all()
        class _CachedFact:
            __slots__ = ("id", "subject", "predicate", "object", "status", "created_at")

            def __init__(self, row: Any) -> None:
                self.id = row[0]
                self.subject = row[1]
                self.predicate = row[2]
                self.object = row[3]
                self.status = row[4]
                self.created_at = row[5]

        permitted = facts_for_query(query, [_CachedFact(row) for row in rows])
        if not permitted:
            return []
        permitted_ids = {item.id for item in permitted}
        if query_vector is None:
            return [item.id for item in permitted][:limit]
        ranked = sorted(
            (row for row in rows if row[0] in permitted_ids),
            key=lambda row: (
                -_cosine(_unpack_f32(row[6]), query_vector),
                allowed.index(row[0]),
            ),
        )
        return [row[0] for row in ranked[:limit]]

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
