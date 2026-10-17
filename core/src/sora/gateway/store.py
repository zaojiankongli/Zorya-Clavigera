from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.gateway.config import MessageKey


def route_key(key: MessageKey, account_id: str) -> str:
    scope = [key.channel, account_id, key.sender_id, key.conversation_key]
    return hashlib.sha256(json.dumps(scope, ensure_ascii=True).encode("ascii")).hexdigest()


class GatewayStore:
    """Own tables only; claims survive restart without replaying a Core dispatch."""

    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    async def ensure_schema(self) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(
                text("""
                CREATE TABLE IF NOT EXISTS gateway_routes (
                    route_key TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL REFERENCES conversations(id)
                )
            """)
            )
            await conn.execute(
                text("""
                CREATE UNIQUE INDEX IF NOT EXISTS gateway_routes_conversation_id
                ON gateway_routes(conversation_id)
            """)
            )
            await conn.execute(
                text("""
                CREATE TABLE IF NOT EXISTS gateway_requests (
                    route_key TEXT NOT NULL REFERENCES gateway_routes(route_key),
                    message_id TEXT NOT NULL,
                    request_hash TEXT NOT NULL,
                    conversation_id TEXT NOT NULL REFERENCES conversations(id),
                    run_id TEXT,
                    assistant_message_id TEXT,
                    status TEXT NOT NULL,
                    error_code TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (route_key, message_id)
                )
            """)
            )
            # When the adapter actually handed this reply to the platform.
            #
            # `status = 'completed'` means Core finished the *run*, which is not
            # the same fact as "the reader saw it": the platform can reject the
            # send (429 etc.) after the run completed. The adapter needs the
            # second fact to tell a replay it should ignore (bubble already
            # delivered) from one it must retry (bubble never went out), and the
            # two are indistinguishable from `status` alone.
            #
            # Owned here rather than in the migration chain: this table belongs
            # to the gateway (`ensure_schema`), not to the ADR-04 core schema.
            columns = {
                row[1]
                for row in (
                    await conn.execute(text("PRAGMA table_info(gateway_requests)"))
                ).fetchall()
            }
            if "reply_sent_at" not in columns:
                await conn.execute(
                    text("ALTER TABLE gateway_requests ADD COLUMN reply_sent_at TEXT")
                )

    async def recover(self) -> None:
        # Core recovery runs first. A dispatch interrupted before its IDs were saved
        # is deliberately not retried: its user turn may already have been committed.
        async with self.engine.begin() as conn:
            await conn.execute(
                text("""
                UPDATE gateway_requests SET
                    status = CASE WHEN EXISTS (
                        SELECT 1 FROM runs r JOIN messages m ON m.run_id = r.id
                        WHERE r.id = gateway_requests.run_id
                          AND r.conversation_id = gateway_requests.conversation_id
                          AND m.id = gateway_requests.assistant_message_id
                          AND m.conversation_id = r.conversation_id
                          AND m.role = 'assistant' AND m.status = 'complete'
                          AND r.status = 'complete'
                    ) THEN 'completed' ELSE 'interrupted' END,
                    error_code = NULL, updated_at = :now
                WHERE status IN ('pending', 'running', 'cancelling')
            """),
                {"now": datetime.now(UTC).isoformat()},
            )

    async def desktop_conversations(self) -> list[dict] | None:
        async with self.engine.connect() as conn:
            exists = await conn.scalar(
                text("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'gateway_routes'")
            )
            if not exists:
                return None
            rows = (
                (
                    await conn.execute(
                        text("""
                SELECT id, title, created_at, updated_at, state_revision FROM conversations c
                WHERE NOT EXISTS (
                    SELECT 1 FROM gateway_routes g WHERE g.conversation_id = c.id
                )
                ORDER BY updated_at DESC LIMIT 5
            """)
                    )
                )
                .mappings()
                .all()
            )
        return [dict(row) for row in rows]

    async def conversation(self, route: str, channel: str) -> str:
        async with self.engine.begin() as conn:
            cid = await conn.scalar(
                text("SELECT conversation_id FROM gateway_routes WHERE route_key = :route"),
                {"route": route},
            )
            if cid is None:
                # ConversationStore has no transaction-sharing API. Commit the new
                # conversation and route together so desktop snapshots cannot pick
                # an external conversation between those writes or after a crash.
                cid = str(uuid4())
                await conn.execute(
                    text("""
                    INSERT INTO conversations (id, title, created_at, updated_at, state_revision)
                    VALUES (:cid, :title, :now, :now, 0)
                """),
                    {
                        "cid": cid,
                        "title": f"Gateway: {channel}",
                        "now": datetime.now(UTC).isoformat(),
                    },
                )
                await conn.execute(
                    text("INSERT INTO gateway_routes VALUES (:route, :cid)"),
                    {"route": route, "cid": cid},
                )
        return str(cid)

    async def get(self, route: str, message_id: str) -> dict[str, Any] | None:
        async with self.engine.connect() as conn:
            row = (
                (
                    await conn.execute(
                        text(
                            "SELECT * FROM gateway_requests "
                            "WHERE route_key = :route AND message_id = :mid"
                        ),
                        {"route": route, "mid": message_id},
                    )
                )
                .mappings()
                .first()
            )
        return dict(row) if row else None

    async def claim(self, route: str, message_id: str, digest: str, cid: str) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(
                text("""
                INSERT INTO gateway_requests (
                    route_key, message_id, request_hash, conversation_id,
                    status, created_at, updated_at
                ) VALUES (:route, :mid, :digest, :cid, 'pending', :now, :now)
            """),
                {
                    "route": route,
                    "mid": message_id,
                    "digest": digest,
                    "cid": cid,
                    "now": datetime.now(UTC).isoformat(),
                },
            )

    async def attach(self, route: str, message_id: str, started: dict[str, Any]) -> None:
        if started.get("deferred"):
            # A parked message has no run to attach: ``runs.send`` answered with
            # ``{"deferred": True, ...}`` and **no** run_id. Reading the key
            # here raised KeyError, which propagated into ``_execute``'s
            # fail-soft catch and relabelled the claim ``interrupted`` -- so a
            # message the product deliberately kept was reported to the sender
            # as failed. Record the park instead, and keep run_id NULL: nothing
            # is running, and restart recovery must not treat it as a
            # half-finished dispatch.
            await self.park(route, message_id)
            return
        async with self.engine.begin() as conn:
            await conn.execute(
                text("""
                UPDATE gateway_requests SET run_id = :rid, assistant_message_id = :aid,
                    status = 'running', updated_at = :now
                WHERE route_key = :route AND message_id = :mid
            """),
                {
                    "rid": started["run_id"],
                    "aid": started["assistant_message_id"],
                    "route": route,
                    "mid": message_id,
                    "now": datetime.now(UTC).isoformat(),
                },
            )

    async def park(self, route: str, message_id: str) -> None:
        """Mark a claim ``deferred``: accepted and queued, not failed.

        The status column *is* the queue (`conversation.deferred_messages`
        reads it), and restart recovery only relabels pending/running/
        cancelling claims -- so a deferred row survives ``recover()`` as
        deferred. That is what makes "kept and answered when she is around
        again" survivable across a restart.
        """
        async with self.engine.begin() as conn:
            await conn.execute(
                text("""
                UPDATE gateway_requests SET status = 'deferred', run_id = NULL,
                    updated_at = :now
                WHERE route_key = :route AND message_id = :mid
            """),
                {"route": route, "mid": message_id, "now": datetime.now(UTC).isoformat()},
            )

    async def finish(
        self, route: str, message_id: str, status: str, error_code: str | None = None
    ) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(
                text("""
                UPDATE gateway_requests SET status = :status, error_code = :error,
                    updated_at = :now WHERE route_key = :route AND message_id = :mid
            """),
                {
                    "status": status,
                    "error": error_code,
                    "route": route,
                    "mid": message_id,
                    "now": datetime.now(UTC).isoformat(),
                },
            )

    async def mark_reply_sent(self, route: str, message_id: str) -> None:
        """记下「这条回复已经交到平台手上」。

        与 ``finish(status='completed')`` 是两件事：后者说回合跑完了，这个说气泡
        真的出去了。适配器重放时要靠它区分「已经发过，别再发」与「回合完成了但
        没发出去，必须补发」。
        """
        async with self.engine.begin() as conn:
            await conn.execute(
                text("""
                UPDATE gateway_requests SET reply_sent_at = :now
                    WHERE route_key = :route AND message_id = :mid
            """),
                {
                    "now": datetime.now(UTC).isoformat(),
                    "route": route,
                    "mid": message_id,
                },
            )

    async def reply_was_sent(self, route: str, message_id: str) -> bool:
        """``mark_reply_sent`` 记过没有。查询失败由调用方决定偏置。"""
        async with self.engine.connect() as conn:
            row = (
                (
                    await conn.execute(
                        text("""
                    SELECT reply_sent_at FROM gateway_requests
                        WHERE route_key = :route AND message_id = :mid
                """),
                        {"route": route, "mid": message_id},
                    )
                )
                .mappings()
                .first()
            )
        return bool(row and row.get("reply_sent_at"))

    async def outcome(self, row: dict[str, Any]) -> dict[str, Any] | None:
        async with self.engine.connect() as conn:
            result = (
                (
                    await conn.execute(
                        text("""
                SELECT r.status AS run_status, r.provider_profile, m.status AS message_status,
                    CASE WHEN m.memory_revision = (
                        SELECT revision FROM memory_context_state WHERE id = 1
                    ) THEN m.content ELSE NULL END AS reply_text
                FROM runs r JOIN messages m ON m.run_id = r.id
                WHERE r.id = :rid AND r.conversation_id = :cid
                    AND m.id = :aid AND m.conversation_id = :cid AND m.role = 'assistant'
            """),
                        {
                            "rid": row["run_id"],
                            "cid": row["conversation_id"],
                            "aid": row["assistant_message_id"],
                        },
                    )
                )
                .mappings()
                .first()
            )
        return dict(result) if result else None
