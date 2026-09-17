from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


class MessageStatus(StrEnum):
    STREAMING = "streaming"
    COMPLETE = "complete"
    CANCELLED = "cancelled"
    ERROR = "error"


class RunStatus(StrEnum):
    PENDING = "pending"
    STREAMING = "streaming"
    COMPLETE = "complete"
    CANCELLED = "cancelled"
    ERROR = "error"


class ToolOpState(StrEnum):
    PROPOSED = "proposed"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True, slots=True)
class MessageRow:
    id: str
    conversation_id: str
    role: str
    content: str
    status: str
    run_id: str | None
    seq: int
    created_at: str


@dataclass(frozen=True, slots=True)
class RunRow:
    id: str
    conversation_id: str
    status: str
    provider_profile: str
    started_at: str
    ended_at: str | None
    error: str | None


class ConversationStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def ensure_schema(self) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS conversations (
                        id TEXT PRIMARY KEY,
                        title TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        state_revision INTEGER NOT NULL DEFAULT 0
                    )
                    """
                )
            )
            # messages/runs exist from 0001; add columns if missing (best-effort for M1).
            await self._ensure_columns(
                conn,
                "messages",
                {
                    "conversation_id": "TEXT",
                    "run_id": "TEXT",
                    "seq": "INTEGER NOT NULL DEFAULT 0",
                    "status": "TEXT NOT NULL DEFAULT 'complete'",
                },
            )
            await self._ensure_columns(
                conn,
                "runs",
                {
                    "error": "TEXT",
                },
            )
            await conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS tool_operations (
                        operation_id TEXT PRIMARY KEY,
                        run_id TEXT,
                        name TEXT NOT NULL,
                        args_hash TEXT NOT NULL,
                        state TEXT NOT NULL,
                        idempotency_key TEXT,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        last_error TEXT
                    )
                    """
                )
            )
            await conn.execute(
                text(
                    """
                    CREATE UNIQUE INDEX IF NOT EXISTS idx_tool_ops_idem
                    ON tool_operations (idempotency_key)
                    WHERE idempotency_key IS NOT NULL
                    """
                )
            )
            await conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS interaction_evidence (
                        id TEXT PRIMARY KEY,
                        conversation_id TEXT NOT NULL,
                        run_id TEXT,
                        kind TEXT NOT NULL,
                        source TEXT NOT NULL,
                        content TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    )
                    """
                )
            )

    async def _ensure_columns(self, conn, table: str, cols: dict[str, str]) -> None:  # type: ignore[no-untyped-def]
        existing = {
            row[1] for row in (await conn.execute(text(f"PRAGMA table_info({table})"))).all()
        }
        for name, decl in cols.items():
            if name not in existing:
                await conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {decl}"))

    async def create_conversation(self, *, title: str = "对话") -> str:
        cid = str(uuid.uuid4())
        now = _utc_now()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO conversations (id, title, created_at, updated_at, state_revision)
                    VALUES (:id, :title, :ts, :ts, 0)
                    """
                ),
                {"id": cid, "title": title, "ts": now},
            )
        return cid

    async def list_conversations(self, limit: int = 20) -> list[dict]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT id, title, created_at, updated_at, state_revision
                        FROM conversations
                        ORDER BY updated_at DESC
                        LIMIT :lim
                        """
                    ),
                    {"lim": limit},
                )
            ).all()
        return [
            {
                "id": r[0],
                "title": r[1],
                "created_at": r[2],
                "updated_at": r[3],
                "state_revision": r[4],
            }
            for r in rows
        ]

    async def touch_conversation(self, conversation_id: str) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    UPDATE conversations
                    SET updated_at = :ts, state_revision = state_revision + 1
                    WHERE id = :id
                    """
                ),
                {"id": conversation_id, "ts": _utc_now()},
            )

    async def insert_message(
        self,
        *,
        conversation_id: str,
        role: str,
        content: str,
        status: str = MessageStatus.COMPLETE.value,
        run_id: str | None = None,
        seq: int = 0,
        message_id: str | None = None,
    ) -> str:
        mid = message_id or str(uuid.uuid4())
        now = _utc_now()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO messages
                        (id, conversation_id, role, content, created_at, state_revision,
                         run_id, seq, status)
                    VALUES
                        (:id, :cid, :role, :content, :ts, 0, :run_id, :seq, :status)
                    """
                ),
                {
                    "id": mid,
                    "cid": conversation_id,
                    "role": role,
                    "content": content,
                    "ts": now,
                    "run_id": run_id,
                    "seq": seq,
                    "status": status,
                },
            )
        await self.touch_conversation(conversation_id)
        return mid

    async def append_message_content(self, message_id: str, delta: str) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text("UPDATE messages SET content = content || :d WHERE id = :id"),
                {"d": delta, "id": message_id},
            )

    async def set_message_status(
        self, message_id: str, status: str, content: str | None = None
    ) -> None:
        async with self._engine.begin() as conn:
            if content is None:
                await conn.execute(
                    text("UPDATE messages SET status = :s WHERE id = :id"),
                    {"s": status, "id": message_id},
                )
            else:
                await conn.execute(
                    text("UPDATE messages SET status = :s, content = :c WHERE id = :id"),
                    {"s": status, "c": content, "id": message_id},
                )

    async def history(self, conversation_id: str, limit: int = 100) -> list[MessageRow]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT id, conversation_id, role, content, status, run_id, seq, created_at
                        FROM messages
                        WHERE conversation_id = :cid
                        ORDER BY created_at ASC, seq ASC
                        LIMIT :lim
                        """
                    ),
                    {"cid": conversation_id, "lim": limit},
                )
            ).all()
        return [
            MessageRow(
                id=r[0],
                conversation_id=r[1],
                role=r[2],
                content=r[3],
                status=r[4],
                run_id=r[5],
                seq=int(r[6] or 0),
                created_at=r[7],
            )
            for r in rows
        ]

    async def create_run(self, *, conversation_id: str, provider_profile: str) -> str:
        rid = str(uuid.uuid4())
        now = _utc_now()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO runs
                        (id, conversation_id, status, started_at, ended_at, provider_profile, error)
                    VALUES (:id, :cid, :st, :ts, NULL, :pp, NULL)
                    """
                ),
                {
                    "id": rid,
                    "cid": conversation_id,
                    "st": RunStatus.PENDING.value,
                    "ts": now,
                    "pp": provider_profile,
                },
            )
        return rid

    async def set_run_status(
        self,
        run_id: str,
        status: str,
        *,
        error: str | None = None,
        ended: bool = False,
    ) -> None:
        async with self._engine.begin() as conn:
            if ended:
                await conn.execute(
                    text(
                        """
                        UPDATE runs SET status = :s, error = :e, ended_at = :ts
                        WHERE id = :id
                        """
                    ),
                    {"s": status, "e": error, "ts": _utc_now(), "id": run_id},
                )
            else:
                await conn.execute(
                    text("UPDATE runs SET status = :s, error = :e WHERE id = :id"),
                    {"s": status, "e": error, "id": run_id},
                )

    async def get_run(self, run_id: str) -> RunRow | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT id, conversation_id, status, provider_profile,
                               started_at, ended_at, error
                        FROM runs WHERE id = :id
                        """
                    ),
                    {"id": run_id},
                )
            ).first()
        if row is None:
            return None
        return RunRow(
            id=row[0],
            conversation_id=row[1],
            status=row[2],
            provider_profile=row[3],
            started_at=row[4],
            ended_at=row[5],
            error=row[6],
        )

    async def claim_tool_operation(
        self,
        *,
        operation_id: str,
        run_id: str | None,
        name: str,
        args_hash: str,
        idempotency_key: str | None,
        initial_state: str = ToolOpState.RUNNING.value,
    ) -> tuple[str, bool]:
        """Return (state, is_new). Existing idempotency_key returns prior state, is_new=False."""
        now = _utc_now()
        async with self._engine.begin() as conn:
            if idempotency_key:
                prior = (
                    await conn.execute(
                        text(
                            "SELECT operation_id, state FROM tool_operations "
                            "WHERE idempotency_key = :k"
                        ),
                        {"k": idempotency_key},
                    )
                ).first()
                if prior is not None:
                    return str(prior[1]), False
            await conn.execute(
                text(
                    """
                    INSERT INTO tool_operations
                        (operation_id, run_id, name, args_hash, state, idempotency_key,
                         created_at, updated_at, last_error)
                    VALUES (:oid, :rid, :name, :ah, :st, :ik, :ts, :ts, NULL)
                    """
                ),
                {
                    "oid": operation_id,
                    "rid": run_id,
                    "name": name,
                    "ah": args_hash,
                    "st": initial_state,
                    "ik": idempotency_key,
                    "ts": now,
                },
            )
        return initial_state, True

    async def finish_tool_operation(
        self, operation_id: str, *, state: str, error: str | None = None
    ) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    UPDATE tool_operations
                    SET state = :s, last_error = :e, updated_at = :ts
                    WHERE operation_id = :id
                    """
                ),
                {"s": state, "e": error, "ts": _utc_now(), "id": operation_id},
            )

    async def insert_evidence(
        self,
        *,
        conversation_id: str,
        run_id: str | None,
        kind: str,
        source: str,
        content: str,
    ) -> str:
        eid = str(uuid.uuid4())
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO interaction_evidence
                        (id, conversation_id, run_id, kind, source, content, created_at)
                    VALUES (:id, :cid, :rid, :kind, :src, :content, :ts)
                    """
                ),
                {
                    "id": eid,
                    "cid": conversation_id,
                    "rid": run_id,
                    "kind": kind,
                    "src": source,
                    "content": content,
                    "ts": _utc_now(),
                },
            )
        return eid

    async def snapshot(self, conversation_id: str | None = None) -> dict:
        """Authoritative app snapshot for any window (M1 consistency)."""
        convs = await self.list_conversations(limit=5)
        cid = conversation_id or (convs[0]["id"] if convs else None)
        messages: list[dict] = []
        if cid:
            for m in await self.history(cid, limit=50):
                messages.append(
                    {
                        "id": m.id,
                        "role": m.role,
                        "content": m.content,
                        "status": m.status,
                        "run_id": m.run_id,
                        "seq": m.seq,
                        "created_at": m.created_at,
                    }
                )
        return {
            "conversation_id": cid,
            "conversations": convs,
            "messages": messages,
        }

    async def recover_incomplete_after_restart(self) -> dict[str, int]:
        """Known-boundary recovery after process restart (M1).

        - streaming runs/messages → cancelled (do not fake complete)
        - proposed/running tools → unknown (must re-approve / re-check)
        Does not auto-resume provider generation.
        """
        now = _utc_now()
        msg_n = run_n = tool_n = 0
        async with self._engine.begin() as conn:
            result = await conn.execute(
                text(
                    """
                    UPDATE messages SET status = :st
                    WHERE status = :streaming
                    """
                ),
                {"st": MessageStatus.CANCELLED.value, "streaming": MessageStatus.STREAMING.value},
            )
            msg_n = int(result.rowcount or 0)
            result = await conn.execute(
                text(
                    """
                    UPDATE runs SET status = :st, ended_at = :ts, error = :err
                    WHERE status IN (:pending, :streaming)
                    """
                ),
                {
                    "st": RunStatus.CANCELLED.value,
                    "ts": now,
                    "err": "interrupted by restart",
                    "pending": RunStatus.PENDING.value,
                    "streaming": RunStatus.STREAMING.value,
                },
            )
            run_n = int(result.rowcount or 0)
            result = await conn.execute(
                text(
                    """
                    UPDATE tool_operations
                    SET state = :st, last_error = :err, updated_at = :ts
                    WHERE state IN (:proposed, :running)
                    """
                ),
                {
                    "st": ToolOpState.UNKNOWN.value,
                    "err": "process restarted before terminal state",
                    "ts": now,
                    "proposed": ToolOpState.PROPOSED.value,
                    "running": ToolOpState.RUNNING.value,
                },
            )
            tool_n = int(result.rowcount or 0)
        return {"messages": msg_n, "runs": run_n, "tools": tool_n}
