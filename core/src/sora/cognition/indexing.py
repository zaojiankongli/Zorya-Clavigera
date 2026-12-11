from __future__ import annotations

import logging
import struct
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.cognition.candidate_scope import (
    VECTOR_RERANK_LIMIT,
    VectorCandidateHit,
    VectorCandidateScope,
)
from sora.cognition.object_scope import is_object_scope_complete, matches_object_scope
from sora.cognition.query_safety import classify_query_safety
from sora.cognition.retrieval import (  # noqa: SLF001 - the shared eligibility filters
    _ANSWERABLE,
    _HISTORICAL,
    VECTOR_ABSTAIN_MIN_COSINE,
    _parse_query,
    _time_scope,
    encode_fact_for_embedding,
    facts_for_query,
)
from sora.cognition.store import CognitionStore
from sora.ports.embedding import EMBED_BATCH_SIZE
from sora.vector_math import cosine_similarity as _cosine
from sora.vector_math import finite_embedding_vector

logger = logging.getLogger(__name__)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def pack_f32(values: list[float]) -> bytes:
    return struct.pack(f"<{len(values)}f", *values)


def _unpack_f32(blob: bytes) -> list[float]:
    count = len(blob) // 4
    return list(struct.unpack(f"<{count}f", blob[: count * 4]))


QueryVectorFactory = Callable[[], Awaitable[list[float] | None]]

#: 一次嵌入失败后的退避：attempts=1/2/3/4/5 依次等 ``BASE``、``2*BASE``、
#: ``4*BASE``、``8*BASE``、``16*BASE``，attempts ≥ 6 直接触顶 ``CEILING``
#: （SQL 里的 CASE 与此处必须同改）。没有退避时，一个坏网关会让每一轮
#: 都重新去撞同一个失败——每回合一次网络往返，而 outbox 行的
#: ``attempts`` 永远停在 0。
RETRY_BASE_SECONDS = 30.0
RETRY_CEILING_SECONDS = 3600.0

#: 独立向量召回一次最多扫描多少条活跃缓存。上限存在的意义是内存与延迟：一次
#: 余弦计算是纯 Python，没有上限时一个用了两年的库会在每一轮把全部缓存扫一遍。
ACTIVE_SPACE_SCAN_LIMIT = 400

#: 一次 cache hole 扫描最多排队多少条。这个查询在每次 catch_up 顶部执行；首次
#: 接上 provider（或宽度变化把全部向量置空）时缓存可能整片是洞，逐条入队会把
#: 单个回合拖成 N 次小事务。剩下的洞由下一轮接上。
_CACHE_HOLE_BATCH = 200


class _CachedFact:
    """The six fields facts_for_query reads, projected from one cache row."""

    __slots__ = ("id", "subject", "predicate", "object", "status", "created_at")

    def __init__(self, row: Any) -> None:
        self.id = row[0]
        self.subject = row[1]
        self.predicate = row[2]
        self.object = row[3]
        self.status = row[4]
        self.created_at = row[5]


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
        # Memoized across turns: the width probe is a network round trip, and
        # "what dim does this provider serve" does not change mid-process.
        self._dim_probed = False

    def _embedding_enabled(self) -> bool:
        from sora.config import PROVIDER_STATUS

        return (
            PROVIDER_STATUS.get("embedding", "disabled") not in {"", "disabled"}
            and self._embedding is not None
        )

    async def _provider_vector_dim(self) -> int | None:
        """Ask the configured provider for one vector and return its length.

        ``dim`` is metadata: nothing validates it at write or read time, so a
        space row written before a provider was configured keeps a placeholder
        dim forever and silently lies about the stored vectors. Probing one text
        is the only honest source for it -- a gateway may serve a different width
        than the model name suggests. Failures return ``None`` so a dead gateway
        cannot block the drain or rewrite the row.
        """
        if not self._embedding_enabled() or self._embedding is None:
            return None
        try:
            vector = await self._embedding.embed("dim probe")
        except Exception:  # noqa: BLE001 - a probe failure must not stop indexing
            logger.warning("indexing: embedding dim probe failed", exc_info=True)
            return None
        normalized = finite_embedding_vector(vector)
        return None if normalized is None else len(normalized)

    async def _reconcile_space_dim(self, *, space_id: str) -> None:
        """Record the provider's real width in the space row, once per process.

        ``catch_up`` runs on every turn, so the probe is memoized: a gateway that
        is unreachable at boot is retried on a later turn rather than being
        written off for the life of the process. When the recorded dim moves,
        cached vectors of the old width are nulled so the following drain
        re-embeds them at the width the queries will actually use.
        """
        if self._dim_probed:
            return
        dim = await self._provider_vector_dim()
        if dim is None:
            return
        # 先写库再置位：写在失败时下一次回合还会再试一次。置位在前的话，一次
        # 写失败就把本进程的校正机会用掉，宽度停在占位值、余弦恒为 0。
        changed = await self._sync_space_dim(space_id=space_id, dim=dim)
        self._dim_probed = True
        if changed:
            # Null before the drain so its null-cache-hole pass re-queues these
            # rows: it runs at the top of the drain, so nulling afterwards would
            # leave a hole nothing fills until some unrelated assertion arrives.
            await self._reset_cached_vectors(space_id=space_id)

    async def reconcile_space_dim_at_startup(self, *, space_id: str = "assertions-v1") -> None:
        """Correct a placeholder ``dim`` before the first turn is served.

        ``ensure_space`` inserts the row once, so a Core that started without a
        provider keeps ``dim=8`` forever and the metadata lies about every vector
        stored later. ``catch_up`` also reconciles, but it runs after a turn, so
        without this call the row stays wrong until the user speaks. A probe
        failure is swallowed: startup must not block on an unreachable gateway,
        and the next ``catch_up`` retries it.
        """
        if not self._embedding_enabled():
            return
        await self._reconcile_space_dim(space_id=space_id)

    async def catch_up(self, space_id: str = "assertions-v1") -> dict[str, Any] | None:
        """Fill pending and null cache rows when embedding is configured. Disabled is a no-op."""
        if not self._embedding_enabled():
            return None
        await self._reconcile_space_dim(space_id=space_id)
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
        # 行已存在时报库里的值：调用方传的 model_id/dim 可能还是启动时的占位
        # 默认（dim=8），真实宽度由 _sync_space_dim 之后才写进去。
        return {
            "space_id": space_id,
            "model_id": str(row[0]) if row is not None else model_id,
            "dim": int(row[1]) if row is not None else dim,
            "distance": str(row[2]) if row is not None else distance,
            "generation": gen,
        }

    async def _sync_space_dim(self, *, space_id: str, dim: int) -> bool:
        """Record the provider's real vector width. Returns True when it changed.

        ``ensure_space`` inserts only when the row is absent, so a row created
        before a provider was configured keeps its placeholder dim. Nothing
        validates ``dim`` against stored vectors, which is exactly why the
        mismatch survives: a query vector of one width against a cached vector
        of another scores 0.0, and the row keeps ranking them anyway. Rows
        already at that width are left untouched, so the common case is one
        comparison and no writes.
        """
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text("SELECT dim FROM embedding_spaces WHERE space_id = :id"),
                    {"id": space_id},
                )
            ).first()
            if row is None or int(row[0]) == dim:
                return False
            await conn.execute(
                text("UPDATE embedding_spaces SET dim = :d WHERE space_id = :id"),
                {"d": dim, "id": space_id},
            )
        return True

    async def _reset_cached_vectors(self, *, space_id: str) -> int:
        """Null the current generation's vectors after the recorded dim moved.

        The recorded dim is a promise about the vectors in the cache, so when it
        changes every existing vector was produced under the old width and
        scores 0.0 against a query of the new one -- it still counts as a cache
        row while contributing nothing to ranking. A byte-width comparison
        cannot find these: the stored width matched the dim that was recorded at
        the time, which is the very thing that was wrong. Nulling them re-uses
        the existing null-cache-hole path, which the following drain re-embeds.
        """
        async with self._engine.begin() as conn:
            space = (
                await conn.execute(
                    text("SELECT generation FROM embedding_spaces WHERE space_id = :id"),
                    {"id": space_id},
                )
            ).first()
            if space is None:
                return 0
            changed = (
                await conn.execute(
                    text(
                        """
                        UPDATE embedding_cache SET vector = NULL, updated_at = :ts
                        WHERE space_id = :sid AND generation = :g
                          AND target_type = 'assertion' AND vector IS NOT NULL
                        """
                    ),
                    {"ts": _utc_now(), "sid": space_id, "g": int(space[0])},
                )
            ).rowcount
        return int(changed or 0)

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
            normalized = finite_embedding_vector(vector)
            if normalized is None:
                raise ValueError("embedding vector must contain finite float32-compatible numbers")
            payload = pack_f32(normalized).hex()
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
        """Queue current-generation cache holes so a later drain can fill them.

        A hole is either a missing vector or a vector computed from a stale
        assertion revision. Without the revision arm a fact that changed after
        its vector was written kept that vector forever: nothing else re-queues
        a row whose vector is non-null.

        One batch per call, capped at ``_CACHE_HOLE_BATCH``. This runs at the top
        of every ``catch_up``, and a first provider handshake (or a width change
        that nulls every vector) can leave the whole cache holed -- queueing it
        row by row would pay one write transaction per fact on a single turn. The
        next turn picks up where this one stopped.
        """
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
                          AND c.target_type = 'assertion'
                          AND (c.vector IS NULL OR c.source_revision <> a.revision)
                          AND a.status = 'active'
                          AND NOT EXISTS (
                            SELECT 1 FROM index_outbox o
                            WHERE o.space_id = :sid AND o.target_id = c.target_id
                              AND o.state = 'pending' AND o.op = 'upsert'
                          )
                        LIMIT :lim
                        """
                    ),
                    {"sid": space_id, "g": int(space[0]), "lim": _CACHE_HOLE_BATCH},
                )
            ).all()
        for row in rows:
            await self.enqueue_upsert(
                space_id=space_id, target_type="assertion", target_id=row[0], vector=None
            )

    async def _embed_missing_payloads(
        self, rows: list[Any]
    ) -> tuple[dict[str, list[float]], int, dict[str, int]]:
        """Embed pending upserts and return ``(vectors, failed, revisions)``.

        ``revisions`` records the revision each vector was computed from. The
        write side compares it against the row's current revision inside the
        same transaction, so a fact that changed while the HTTP call was in
        flight cannot store a vector describing an older value.
        """
        need: list[str] = []
        seen: set[str] = set()
        for row in rows:
            _oid, _gen, op, tt, tid, payload, _attempts = row
            if op != "upsert" or payload or tt != "assertion" or tid in seen:
                continue
            seen.add(tid)
            need.append(tid)
        if not need or self._cognition is None or self._embedding is None:
            return {}, 0, {}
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
            if not isinstance(produced, (list, tuple)) or len(produced) != len(batch):
                produced = []
            for (fact, _text), raw_vector in zip(batch, produced, strict=False):
                vector = finite_embedding_vector(raw_vector)
                if vector is not None:
                    vectors[fact.id] = vector
            missing = [fact for fact, _text in batch if fact.id not in vectors]
            for fact in missing:
                try:
                    raw_vector = await self._embedding.embed(encode_fact_for_embedding(fact))
                except Exception:
                    raw_vector = None
                vector = finite_embedding_vector(raw_vector)
                if vector is not None:
                    vectors[fact.id] = vector
                else:
                    failed += 1
        known = {fact.id for fact in facts}
        failed += sum(1 for item in need if item not in vectors and item not in known)
        revisions = {fact.id: int(getattr(fact, "revision", 0)) for fact in facts}
        return vectors, failed, revisions

    async def drain_outbox(
        self,
        *,
        space_id: str = "assertions-v1",
        limit: int = 50,
        _ops: tuple[str, ...] | None = None,
        _ignore_backoff: bool = False,
    ) -> dict[str, Any]:
        """Process pending ops into embedding_cache (local derived index).

        Configured embedding fills missing payloads from ``encode_fact_for_embedding``.
        Disabled embedding still writes a cache row with a null vector and does not
        call a provider. HTTP embedding happens outside the SQLite transaction.

        ``_ops`` restricts the batch to specific outbox ops; ``rebuild_index`` uses
        it so its 追平 drain settles upserts without consuming pending deletes,
        which the switch transaction owns. ``_ignore_backoff``（也是给
        ``rebuild_index`` 的）：追平只有 20 轮机会，退避窗口会让首轮失败的行
        整轮跳过、以 NULL 占位进影子代；重建期间强制重试，失败仍按原路记账。
        The return keys stay exactly ``processed / skipped / failed``.
        """
        processed = 0
        skipped = 0
        failed = 0
        if self._embedding_enabled():
            await self._enqueue_null_cache_rows(space_id)
        # 退避（Super-agent Effects 借题）：一次嵌入失败的行不是立刻重试，
        # 而是按 30s、1m、2m… 退到 1 小时。没有退避时，一个挂掉的网关会让
        # 每一回合都重新撞同一个失败，而 outbox 行的 attempts 永远停在 0。
        # 退避窗口随 attempts 增长；成功写回时 attempts 归零。
        query = (
            "SELECT outbox_id, generation, op, target_type, target_id, payload, attempts "
            "FROM index_outbox WHERE space_id = :sid AND state = 'pending' "
            "AND (attempts = 0 OR :ignore_backoff OR"
            "     (julianday(:now) - julianday(updated_at)) * 86400.0 "
            "  >= CASE WHEN attempts <= 1 THEN :base"
            "          WHEN attempts = 2 THEN :base * 2"
            "          WHEN attempts = 3 THEN :base * 4"
            "          WHEN attempts = 4 THEN :base * 8"
            "          WHEN attempts = 5 THEN :base * 16"
            "          ELSE :ceiling END) "
        )
        params: dict[str, Any] = {
            "sid": space_id,
            "lim": limit,
            "now": _utc_now(),
            "base": RETRY_BASE_SECONDS,
            "ceiling": RETRY_CEILING_SECONDS,
            "ignore_backoff": _ignore_backoff,
        }
        if _ops:
            query += "AND op IN :ops "
            params["ops"] = list(_ops)
        query += "ORDER BY created_at ASC LIMIT :lim"
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(query).bindparams(bindparam("ops", expanding=True))
                    if _ops
                    else text(query),
                    params,
                )
            ).all()
        vectors: dict[str, list[float]] = {}
        embedded_revisions: dict[str, int] = {}
        if self._embedding_enabled() and rows:
            vectors, embed_failed, embedded_revisions = await self._embed_missing_payloads(
                list(rows)
            )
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
            # 这一批里没拿到向量的行：留 pending，attempts+1，退避窗口随之增长。
            retry_ids: list[str] = []
            for row in rows:
                oid, gen, op, tt, tid, payload, _attempts = row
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
                live_revision: int | None = None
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
                        # Revision is read in the same transaction as the write.
                        # A fact edited while the embedding HTTP call was in
                        # flight reports a higher revision here than the one the
                        # vector was built from, and that vector is not stored.
                        assertion_row = (
                            await conn.execute(
                                text("SELECT status, revision FROM assertions WHERE id = :id"),
                                {"id": tid},
                            )
                        ).first()
                        status = assertion_row[0] if assertion_row is not None else None
                        live_revision = (
                            int(assertion_row[1]) if assertion_row is not None else None
                        )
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
                            # 向量没拿到：留 pending 并记一次失败，下一轮在退避
                            # 窗口之后再试。以前这里直接 continue，行永远停在
                            # pending、attempts 永远是 0。
                            retry_ids.append(str(oid))
                            continue
                        blob = pack_f32(vector)
                        # The vector was computed outside this transaction. If the
                        # fact moved on since, storing it would pair a new revision
                        # with a vector describing the old value, and nothing would
                        # ever re-queue it. Leave the op pending for the next drain.
                        if embedded_revisions.get(tid) != live_revision:
                            skipped += 1
                            continue
                    else:
                        blob = None
                    await conn.execute(
                        text(
                            """
                            INSERT INTO embedding_cache
                                (cache_id, space_id, generation, target_type, target_id,
                                 vector, source_revision, updated_at)
                            VALUES (:cid, :sid, :gen, :tt, :tid, :vec, :rev, :ts)
                            ON CONFLICT (space_id, generation, target_type, target_id)
                            DO UPDATE SET vector = excluded.vector,
                                          source_revision = excluded.source_revision,
                                          updated_at = excluded.updated_at
                            """
                        ),
                        {
                            "cid": str(uuid.uuid4()),
                            "sid": space_id,
                            "gen": gen,
                            "tt": tt,
                            "tid": tid,
                            "vec": blob,
                            "rev": live_revision or 0,
                            "ts": _utc_now(),
                        },
                    )
                await conn.execute(
                    text(
                        "UPDATE index_outbox SET state = 'done', attempts = 0, "
                        "last_error = NULL, updated_at = :ts "
                        "WHERE outbox_id = :id AND state = 'pending'"
                    ),
                    {"id": oid, "ts": _utc_now()},
                )
                processed += 1
            for oid in retry_ids:
                # AND state = 'pending'：另一条 drain（IPC 的 rebuild 追平与回合
                # catch_up 可以同时进来）已经把行置为 done 时，这一条不该再累加
                # attempts 并刷新 updated_at——那会让退避档位莫名跳变。
                await conn.execute(
                    text(
                        "UPDATE index_outbox SET attempts = attempts + 1, "
                        "last_error = :err, updated_at = :ts "
                        "WHERE outbox_id = :id AND state = 'pending'"
                    ),
                    {"id": oid, "err": "embedding_unavailable", "ts": _utc_now()},
                )
            # Water-level: the confirmed cursor is the highest rowid this space's
            # done outbox rows reach, not a timestamp. A timestamp cannot say
            # "everything up to here is settled"; a rowid can. Only move the
            # cursor when this drain (or an earlier one) actually settled rows.
            cursor = (
                await conn.execute(
                    text(
                        "SELECT MAX(rowid) FROM index_outbox "
                        "WHERE space_id = :sid AND state = 'done'"
                    ),
                    {"sid": space_id},
                )
            ).scalar_one_or_none()
            if cursor is not None:
                confirmed_gen = (
                    await conn.execute(
                        text("SELECT generation FROM embedding_spaces WHERE space_id = :id"),
                        {"id": space_id},
                    )
                ).scalar_one_or_none()
                if confirmed_gen is not None:
                    await conn.execute(
                        text(
                            """
                            INSERT INTO index_progress
                                (space_id, generation, confirmed_cursor, updated_at)
                            VALUES (:sid, :g, :cur, :ts)
                            ON CONFLICT(space_id) DO UPDATE SET
                                confirmed_cursor = excluded.confirmed_cursor,
                                updated_at = excluded.updated_at
                            """
                        ),
                        {
                            "sid": space_id,
                            "g": int(confirmed_gen),
                            "cur": str(int(cursor)),
                            "ts": _utc_now(),
                        },
                    )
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

        追平: while embedding is configured, pending ``upsert`` outbox rows are
        drained first, outside the switch transaction and bounded at 20 batches,
        so the shadow copies settled vectors instead of placing NULL-vector
        placeholders a rebuild cannot heal. Pending ``delete`` rows are NOT
        consumed here -- the switch transaction owns them, and consuming them
        early would let branch 2 resurrect the fact as a placeholder.
        """
        now = _utc_now()
        drained = 0
        if self._embedding_enabled():
            for _round in range(20):
                settle = await self.drain_outbox(
                    space_id=space_id, _ops=("upsert",), _ignore_backoff=True
                )
                drained += int(settle["processed"])
                if not settle["processed"]:
                    break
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
                           NULL, a.revision, :ts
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
            stale_rows = 0
            if verified:
                # Per-row revision consistency: equal counts alone would pass while
                # a copied row still pairs a new assertion value with the vector of
                # an old one. ADR §5.2 forbids comparing record totals only.
                stale_rows = int(
                    (
                        await conn.execute(
                            text(
                                """
                                SELECT COUNT(*) FROM embedding_cache c
                                JOIN assertions a ON a.id = c.target_id
                                WHERE c.space_id = :sid AND c.generation = :g
                                  AND c.target_type = 'assertion'
                                  AND c.source_revision <> a.revision
                                """
                            ),
                            {"sid": space_id, "g": new_gen},
                        )
                    ).scalar_one()
                )
                verified = stale_rows == 0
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
                    "stale_rows": stale_rows,
                    "drained": drained,
                    "confirmed_cursor": None,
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
            # 旧代缓存整体作废：切换后没有任何读面会再看它（向量召回只读当前
            # generation），留着只会随每次重建线性增长一份。切换与删除在同一个
            # 事务里，所以不存在「已切换但旧代还在」的中间态。
            await conn.execute(
                text("DELETE FROM embedding_cache WHERE space_id = :sid AND generation = :old"),
                {"sid": space_id, "old": old_gen},
            )
            await conn.execute(
                text(
                    "UPDATE embedding_spaces SET generation = :g, status = 'active' "
                    "WHERE space_id = :id"
                ),
                {"g": new_gen, "id": space_id},
            )
            # The cursor is the outbox water level at the moment this generation
            # was confirmed: the max rowid of done rows. `now` said "when" but
            # never "up to which row everything is settled"; the rowid does.
            cursor = (
                await conn.execute(
                    text(
                        "SELECT MAX(rowid) FROM index_outbox "
                        "WHERE space_id = :sid AND state = 'done'"
                    ),
                    {"sid": space_id},
                )
            ).scalar_one_or_none()
            confirmed_cursor = str(int(cursor)) if cursor is not None else None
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
                {"sid": space_id, "g": new_gen, "cur": confirmed_cursor, "ts": now},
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
            "stale_rows": stale_rows,
            "drained": drained,
            "confirmed_cursor": confirmed_cursor,
        }

    async def vector_candidates(
        self,
        query: str,
        *,
        limit: int = VECTOR_RERANK_LIMIT,
        allowed_ids: list[str] | None = None,
        candidate_scope: VectorCandidateScope | None = None,
        query_vector: list[float] | None = None,
        query_vector_factory: QueryVectorFactory | None = None,
    ) -> list[str]:
        """Return only ids from :meth:`vector_candidate_hits`."""

        hits = await self.vector_candidate_hits(
            query,
            limit=limit,
            allowed_ids=allowed_ids,
            candidate_scope=candidate_scope,
            query_vector=query_vector,
            query_vector_factory=query_vector_factory,
        )
        return [hit.id for hit in hits]

    async def vector_candidate_hits(
        self,
        query: str,
        *,
        limit: int = VECTOR_RERANK_LIMIT,
        allowed_ids: list[str] | None = None,
        candidate_scope: VectorCandidateScope | None = None,
        query_vector: list[float] | None = None,
        query_vector_factory: QueryVectorFactory | None = None,
    ) -> tuple[VectorCandidateHit, ...]:
        """Order cached vectors inside an explicit scope, or over the active space.

        Embedding may reorder the facts a lexical route already approved. It cannot
        add a superseded row to a current question, answer "earliest" with the newest
        fact, or fill an empty abstain. This reads stored vectors only and does not
        call a provider. Ranking uses ``query_vector``; the query text still applies
        time and predicate rules. ``allowed_ids`` is retained for compatibility, but
        is converted to the same bounded scope and can never widen the lexical top-k
        boundary. An active_space scope is the declared exception: it owns no lexical
        window, so its own SQL carries the answerability filter and narrows the
        predicate and subject the question named. No Python-side eligibility pass
        runs after this statement: the SQL is the whole gate.
        """
        from sora.config import PROVIDER_STATUS

        if PROVIDER_STATUS.get("embedding", "disabled") in {"", "disabled"}:
            return ()
        if query_vector is not None and query_vector_factory is not None:
            raise ValueError("pass query_vector or query_vector_factory, not both")
        if candidate_scope is not None and allowed_ids is not None:
            raise ValueError("pass candidate_scope or allowed_ids, not both")
        if candidate_scope is not None and candidate_scope.source == "active_space":
            return await self._active_space_hits(
                query,
                candidate_scope,
                query_vector=query_vector,
                query_vector_factory=query_vector_factory,
            )
        if candidate_scope is None:
            candidate_scope = VectorCandidateScope.lexical_top_k(
                allowed_ids or (), limit=limit
            )
        allowed = list(candidate_scope.candidate_ids)
        if not allowed:
            return ()
        allowed_rank = {item: index for index, item in enumerate(allowed)}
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
                return ()
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT a.id, a.subject, a.predicate, a.object, a.status,
                               a.created_at, c.vector, c.source_revision
                        FROM embedding_cache c
                        JOIN assertions a ON a.id = c.target_id
                        WHERE c.space_id = 'assertions-v1' AND c.generation = :g
                          AND c.target_type = 'assertion' AND c.vector IS NOT NULL
                          AND c.source_revision = a.revision
                          AND a.id IN :ids
                        """
                    ).bindparams(bindparam("ids", expanding=True)),
                    {"g": int(space[0]), "ids": allowed},
                )
            ).all()
        permitted = facts_for_query(query, [_CachedFact(row) for row in rows])
        if not permitted:
            return ()
        permitted_ids = {item.id for item in permitted}
        permitted_rows = [row for row in rows if row[0] in permitted_ids]
        if query_vector is None and query_vector_factory is not None:
            query_vector = await query_vector_factory()
        if query_vector is None:
            ranked = sorted(permitted_rows, key=lambda row: allowed_rank[row[0]])
            return tuple(
                VectorCandidateHit(row[0], rank=index, source_revision=int(row[7]))
                for index, row in enumerate(ranked[: candidate_scope.limit], start=1)
            )
        ranked_with_scores = [
            (row, _cosine(_unpack_f32(row[6]), query_vector))
            for row in permitted_rows
        ]
        ranked_with_scores.sort(
            key=lambda item: (-item[1], allowed_rank[item[0][0]])
        )
        return tuple(
            VectorCandidateHit(
                row[0], rank=index, score=score, source_revision=int(row[7])
            )
            for index, (row, score) in enumerate(
                ranked_with_scores[: candidate_scope.limit], start=1
            )
        )

    async def _active_space_hits(
        self,
        query: str,
        scope: VectorCandidateScope,
        *,
        query_vector: list[float] | None,
        query_vector_factory: QueryVectorFactory | None,
    ) -> tuple[VectorCandidateHit, ...]:
        """Rank the active cache for a question the lexical route could not answer.

        Eligibility stays where it lives. The SQL carries the same answerability
        filter the lexical routes use (live source, no tombstone, no deleted key),
        and an earliest-value question may also read superseded rows -- the exact
        pair _ANSWERABLE and _HISTORICAL define. A question that names a declared
        category is narrowed to that predicate (and subject) inside the same
        statement, so a paraphrase inside a known slot is reachable without
        widening the slot itself.

        Only the ORDER inside that permitted set comes from cosine. One shape is
        refused: a question that names a concrete object ("我喜欢猫吗"). Its answer
        depends on object equality, which a similarity score cannot establish, so
        the lexical route keeps owning it.
        """

        if classify_query_safety(query) is not None:
            return ()
        parsed = _parse_query(query)
        if parsed.predicate is not None and not parsed.predicate_only:
            return ()
        time_scope = _time_scope(query)
        answerable = _HISTORICAL if time_scope.earliest else _ANSWERABLE
        params: dict[str, object] = {"scan": ACTIVE_SPACE_SCAN_LIMIT}
        narrowing = ""
        if parsed.predicate is not None:
            narrowing = " AND a.predicate = :predicate"
            params["predicate"] = parsed.predicate
            if parsed.subject is not None:
                narrowing += " AND a.subject = :subject"
                params["subject"] = parsed.subject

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
                return ()
            rows = (
                await conn.execute(
                    text(
                        f"""
                        SELECT a.id, a.subject, a.predicate, a.object, a.status,
                               a.created_at, c.vector, c.source_revision
                        FROM embedding_cache c
                        JOIN assertions a ON a.id = c.target_id
                        WHERE c.space_id = 'assertions-v1' AND c.generation = :g
                          AND c.target_type = 'assertion' AND c.vector IS NOT NULL
                          AND c.source_revision = a.revision
                          AND {answerable}{narrowing}
                        ORDER BY a.rowid {"ASC" if time_scope.earliest else "DESC"}
                        LIMIT :scan
                        """
                    ),
                    {"g": int(space[0]), **params},
                )
            ).all()
        # A complete scope is an eligibility rule and must not be bypassed by
        # the vector channel. Incomplete scopes only order facts later, so the
        # active-space recall keeps its current membership for them.
        if parsed.object_scope is not None and is_object_scope_complete(
            parsed.object_scope
        ):
            permitted_rows = [
                row
                for row in rows
                if matches_object_scope(parsed.object_scope, str(row[3]))
            ]
        else:
            permitted_rows = rows
        if query_vector is None and query_vector_factory is not None:
            query_vector = await query_vector_factory()
        if query_vector is None:
            # 没有查询向量就没有排序依据；这里没有词面名次可以退回，所以空读。
            return ()
        scored = [
            (row, _cosine(_unpack_f32(row[6]), query_vector))
            for row in permitted_rows
        ]
        scored = [item for item in scored if item[1] >= VECTOR_ABSTAIN_MIN_COSINE]
        scored.sort(key=lambda item: (-item[1], item[0][0]))
        return tuple(
            VectorCandidateHit(
                row[0], rank=index, score=score, source_revision=int(row[7])
            )
            for index, (row, score) in enumerate(scored[: scope.limit], start=1)
        )

    async def enqueue_from_assertion(self, assertion_id: str) -> str | None:
        """Hook: mark assertion for future embedding; vector filled when provider exists."""
        results = await self.enqueue_from_assertions([assertion_id])
        return results[0] if results else None

    async def enqueue_from_assertions(self, assertion_ids: list[str]) -> list[str | None]:
        """Queue several assertion index updates in one transaction.

        Conversation ingestion commonly extracts multiple facts from one turn.
        The old per-assertion hook repeated the generation read, revision bump,
        status lookup and outbox insert for every fact. This batch seam keeps the
        single-item API while making the runtime's hot path one bounded write.
        """
        if self._cognition is None or not assertion_ids:
            return [None for _ in assertion_ids]

        unique_ids = list(dict.fromkeys(assertion_ids))
        results: list[str | None] = []
        async with self._engine.begin() as conn:
            await conn.execute(text("UPDATE memory_context_state SET revision=revision WHERE id=1"))
            # Generation, status and tombstone state all describe the same incoming
            # assertion ids and used to be three round trips. A missing
            # embedding_spaces row still falls back to generation 1, which is what
            # the separate read did when it returned no row at all.
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT
                            a.id,
                            a.status,
                            (
                                SELECT s.generation FROM embedding_spaces s
                                WHERE s.space_id = :sid
                            ) AS generation,
                            (
                                SELECT 1 FROM memory_tombstones mt
                                WHERE mt.target_id = a.id
                                  AND mt.target_type IN ('assertion', :qualified)
                                LIMIT 1
                            ) AS tombstoned
                        FROM assertions a
                        WHERE a.id IN :ids
                        """
                    ).bindparams(bindparam("ids", expanding=True)),
                    {
                        "ids": unique_ids,
                        "sid": "assertions-v1",
                        "qualified": "assertion:assertions-v1",
                    },
                )
            ).all()
            statuses = {str(row[0]): str(row[1]) for row in rows}
            tombstoned = {str(row[0]) for row in rows if row[3]}
            generation = int(rows[0][2]) if rows and rows[0][2] is not None else 1

            inserts: list[dict[str, object]] = []
            now = _utc_now()
            for assertion_id in assertion_ids:
                status = statuses.get(assertion_id)
                if status is None:
                    results.append(None)
                    continue
                if status == "active" and assertion_id in tombstoned:
                    results.append("dropped_tombstone")
                    continue
                oid = str(uuid.uuid4())
                results.append(oid)
                inserts.append(
                    {
                        "oid": oid,
                        "sid": "assertions-v1",
                        "gen": generation,
                        "op": "upsert" if status == "active" else "delete",
                        "tt": "assertion",
                        "tid": assertion_id,
                        "pay": None,
                        "ts": now,
                    }
                )
            if inserts:
                await conn.execute(
                    text(
                        """
                        INSERT INTO index_outbox
                            (outbox_id, space_id, generation, op, target_type, target_id,
                             payload, state, attempts, last_error, created_at, updated_at)
                        VALUES (:oid, :sid, :gen, :op, :tt, :tid, :pay,
                                'pending', 0, NULL, :ts, :ts)
                        """
                    ),
                        inserts,
                    )
        return results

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
            progress = (
                await conn.execute(
                    text(
                        "SELECT generation, confirmed_cursor FROM index_progress "
                        "WHERE space_id = :id"
                    ),
                    {"id": space_id},
                )
            ).first()
            # 退避读数：失败过的行有几条、最久等了多少次、最近一次的错误。
            # 没有这两列时，「卡在 pending」与「正在退避」从外面看一样。
            retrying = (
                await conn.execute(
                    text(
                        "SELECT COUNT(*), COALESCE(MAX(attempts), 0) FROM index_outbox "
                        "WHERE space_id = :id AND state = 'pending' AND attempts > 0"
                    ),
                    {"id": space_id},
                )
            ).first()
            last_error = (
                await conn.execute(
                    text(
                        "SELECT last_error FROM index_outbox "
                        "WHERE space_id = :id AND state = 'pending' AND last_error IS NOT NULL "
                        "ORDER BY attempts DESC, updated_at DESC LIMIT 1"
                    ),
                    {"id": space_id},
                )
            ).scalar_one_or_none()
        return {
            "space_id": space_id,
            "generation": int(space[0]) if space else None,
            "status": space[1] if space else None,
            "pending_outbox": int(pending),
            "cache_rows": int(cache_n),
            # The generation the cursor was confirmed at, and the cursor itself:
            # the max rowid of done outbox rows for this space. None means no
            # drain or rebuild has ever settled a row for this space.
            "confirmed_generation": int(progress[0]) if progress else None,
            "confirmed_cursor": None if not progress else progress[1],
            "retrying_outbox": int(retrying[0]) if retrying else 0,
            "max_attempts": int(retrying[1]) if retrying else 0,
            "last_outbox_error": last_error,
        }
