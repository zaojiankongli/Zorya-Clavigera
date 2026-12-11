from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.cognition.fence import sanitize_injected_fences
from sora.gateway.config import GROUP_CHATTER_MARKER


class MessageStatus(StrEnum):
    STREAMING = "streaming"
    COMPLETE = "complete"
    CANCELLED = "cancelled"
    ERROR = "error"
    # Deferred reply (2026-10-15): the user sent this while the busy override
    # was set. The row is the queue entry -- it is delivered (flipped to
    # COMPLETE) once she is free again.
    DEFERRED = "deferred"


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
class CompletedRun:
    """What the terminal write of one assistant turn produced (P-57).

    message_created_at is the ROW's own stamp -- the same value the history
    read returns. It travels back so the shell can show the message's time
    from the same source it will show after a reload, instead of stamping the
    moment the event arrived (two sources, two answers).
    """

    evidence_id: str
    message_created_at: str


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
    # Utterance ledger (migration 0041). Defaults mirror the DB defaults so
    # rows built by hand (tests, legacy paths) stay valid.
    modality: str = "text"
    media_assets: list[dict] | None = None
    produced_by: str | None = None
    #: Why she opened her mouth on a proactive line (audit G-11). None for every
    #: reply to a person: a reply's reason is the message it answers.
    initiative_reason: str | None = None
    #: The rest of the four elements (product spec :128): the event a candidate
    #: relates to, when it stops being valid, and what she hoped would happen.
    initiative_relates_to: str | None = None
    #: The readable form of the related event (P-127), resolved where the source
    #: row lives. The id alone is not a sentence a person can read.
    initiative_relates_to_text: str | None = None
    initiative_expires_at: str | None = None
    initiative_wanted_outcome: str | None = None
    #: 回合来源：None 表示正常对话；GROUP_CHATTER_MARKER 表示水群回合（只影响记忆与提示词）。
    turn_origin: str | None = None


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
    """Conversation/run/tool persistence.

    Schema is owned by `sora.store.db` migrations (0004_conversation).
    """

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def ensure_schema(self) -> None:
        """Compatibility no-op; call apply_migrations instead."""
        return None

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

    async def count_proposed_tools(self) -> int:
        """Tools awaiting approval (life-loop gate: never act while one waits)."""
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT COUNT(*) FROM tool_operations WHERE state = 'proposed'")
                )
            ).scalar_one()
        return int(row)

    async def touch_conversation(self, conversation_id: str) -> None:
        async with self._engine.begin() as conn:
            await self._touch_conversation_on(conn, conversation_id, _utc_now())

    @staticmethod
    async def _touch_conversation_on(conn, conversation_id: str, now: str) -> None:
        await conn.execute(
            text(
                """
                UPDATE conversations
                SET updated_at = :ts, state_revision = state_revision + 1
                WHERE id = :id
                """
            ),
            {"id": conversation_id, "ts": now},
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
        modality: str = "text",
        media_assets: list[dict] | None = None,
        produced_by: str | None = None,
        initiative_reason: str | None = None,
        initiative_relates_to: str | None = None,
        initiative_relates_to_text: str | None = None,
        initiative_expires_at: str | None = None,
        initiative_wanted_outcome: str | None = None,
        turn_origin: str | None = None,
        stamp: dict[str, str] | None = None,
    ) -> str:
        """Insert one message row (utterance ledger, migration 0041).

        ``modality`` is how the utterance reached the human (text/voice/call/
        image); ``media_assets`` references object-store assets (bytes never
        live here); ``produced_by`` names the model face that produced an
        assistant utterance ("human-input" equivalents stay None for user
        rows unless a voice path marks them). Defaults keep every existing
        caller byte-identical: pre-0041 messages were text messages.

        P-234: `stamp` is an out-parameter. A caller that also EMITS the message as an
        event needs the row's own `created_at`; without it the live bubble stamps the
        arrival time and the reloaded history shows a different minute (P-57, which
        survived on initiative lines because nobody passed a stamp).
        """
        mid = message_id or str(uuid.uuid4())
        now = _utc_now()
        assets_json = (
            json.dumps(media_assets, ensure_ascii=False) if media_assets else None
        )
        # One transaction: the message row and the conversation timestamp belong
        # to the same user-visible event. A second transaction could be observed
        # as a message in a conversation that had not moved yet.
        async with self._engine.begin() as conn:
            # P-194: a message needs a monotonic position in its conversation, or
            # nothing can page around it. Every caller left this at 0, so the paging
            # cursor was always 0 and 看更早的 / 看上下文 had nowhere to stand -- found
            # when the browser could not open a context window. Explicit seq wins
            # (migrations and tests set one); otherwise take the next number.
            if not seq:
                seq = int(
                    (
                        await conn.execute(
                            text(
                                """
                                SELECT COALESCE(MAX(seq), 0) + 1 FROM messages
                                WHERE conversation_id = :cid
                                """
                            ),
                            {"cid": conversation_id},
                        )
                    ).scalar_one()
                )
            await conn.execute(
                text(
                    """
                    INSERT INTO messages
                        (id, conversation_id, role, content, created_at, state_revision,
                         run_id, seq, status, modality, media_assets, produced_by,
                         turn_origin, initiative_reason, initiative_relates_to,
                         initiative_relates_to_text,
                         initiative_expires_at, initiative_wanted_outcome)
                    VALUES
                        (:id, :cid, :role, :content, :ts, 0, :run_id, :seq, :status,
                         :modality, :assets, :produced_by, :turn_origin, :reason,
                         :relates_to, :relates_to_text, :expires_at, :wanted_outcome)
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
                    "modality": modality,
                    "assets": assets_json,
                    "produced_by": produced_by,
                    "turn_origin": turn_origin,
                    "reason": initiative_reason,
                    "relates_to": initiative_relates_to,
                    "relates_to_text": initiative_relates_to_text,
                    "expires_at": initiative_expires_at,
                    "wanted_outcome": initiative_wanted_outcome,
                },
            )
            await self._touch_conversation_on(conn, conversation_id, now)
        if stamp is not None:
            stamp["created_at"] = now
        return mid

    async def deferred_messages(
        self, conversation_id: str | None = None
    ) -> list[dict]:
        """User messages parked while she was busy (deferred reply 2026-10-15).

        The queue is the status column itself: a row with status ``deferred``
        is a message the user sent while the busy override was set. There is
        no separate table and no migration -- the row already carries its
        arrival time and content, and delivery flips the status in place.
        """
        query = (
            "SELECT id, conversation_id, content, created_at, produced_by "
            "FROM messages WHERE role = 'user' AND status = :status"
        )
        params: dict[str, str] = {"status": MessageStatus.DEFERRED.value}
        if conversation_id is not None:
            query += " AND conversation_id = :cid"
            params["cid"] = conversation_id
        # Arrival order, deterministically. ``created_at`` is microsecond
        # resolution, so two messages sent within the same microsecond tie;
        # ``id`` is a random UUID4 and would then order them at random --
        # the user would see her own words delivered out of order.
        # ``rowid`` is SQLite's monotonic insertion counter, so it is the
        # exact expression of "the order these rows arrived in".
        query += " ORDER BY created_at, rowid"
        async with self._engine.connect() as conn:
            rows = (await conn.execute(text(query), params)).all()
        return [
            {
                "id": row[0],
                "conversation_id": row[1],
                "content": row[2],
                "created_at": row[3],
                # 迟到的回复要与它原本的版面一致：文字通道上的消息带着
                # text-surface 标记进来，flush_deferred 据此不再合成语音。
                "produced_by": row[4],
            }
            for row in rows
        ]

    async def mark_messages_delivered(
        self, message_ids: list[str], run_id: str
    ) -> None:
        """Flip parked messages to complete against the run that answers them.

        One transaction: the status flip and the conversation timestamps are
        the same user-visible event ("she finally saw these"). Batches are a
        handful of rows, so a loop of single-row updates is deliberate -- no
        IN-list/expanding bindparams machinery for tiny sets.
        """
        if not message_ids:
            return
        now = _utc_now()
        async with self._engine.begin() as conn:
            for message_id in message_ids:
                row = (
                    await conn.execute(
                        text("SELECT conversation_id FROM messages WHERE id = :id"),
                        {"id": message_id},
                    )
                ).first()
                await conn.execute(
                    text(
                        "UPDATE messages SET status = :status, run_id = :rid "
                        "WHERE id = :id"
                    ),
                    {
                        "status": MessageStatus.COMPLETE.value,
                        "rid": run_id,
                        "id": message_id,
                    },
                )
                if row is not None:
                    await self._touch_conversation_on(conn, row[0], now)

    async def reopen_user_messages(self, run_id: str) -> list[str]:
        """把被取消回合里还没被回答的用户消息放回停放队列。

        一个回合在跑的时候对方又发了一条：新回合会取消旧回合，而旧回合里的那条
        用户消息状态已经是 complete、却永远等不到回答。它必须回到停放队列，由
        下一个回合一起答，否则对方看到的是「发了三条，只回了最后一条」。

        旧回合已经吐出过字就不重开：对方已经看见她在答了，再答一次是重复。
        """

        async with self._engine.begin() as conn:
            spoken = (
                await conn.execute(
                    text(
                        "SELECT 1 FROM messages WHERE run_id = :rid "
                        "AND role = 'assistant' AND content != '' LIMIT 1"
                    ),
                    {"rid": run_id},
                )
            ).first()
            if spoken is not None:
                return []
            rows = (
                await conn.execute(
                    text(
                        "UPDATE messages SET status = :deferred "
                        "WHERE run_id = :rid AND role = 'user' "
                        "AND status = :complete RETURNING id"
                    ),
                    {
                        "deferred": MessageStatus.DEFERRED.value,
                        "rid": run_id,
                        "complete": MessageStatus.COMPLETE.value,
                    },
                )
            ).all()
        return [str(row[0]) for row in rows]

    async def append_message_content(self, message_id: str, delta: str) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text("UPDATE messages SET content = content || :d WHERE id = :id"),
                {"d": delta, "id": message_id},
            )

    async def set_message_status(
        self, message_id: str, status: str, content: str | None = None
    ) -> str:
        """Settle one message row and hand back the row's own stamp.

        The returned created_at is the SAME value the history read gives
        (P-57): a message that was written at 10:00 must not show 10:00:12
        live and 10:00 after a reload. RETURNING keeps it one statement --
        the terminal write is on the hot path, and a second SELECT per reply
        would be a second round trip for a value the row already holds.
        """
        async with self._engine.begin() as conn:
            if content is None:
                result = await conn.execute(
                    text(
                        "UPDATE messages SET status = :s WHERE id = :id"
                        " RETURNING created_at"
                    ),
                    {"s": status, "id": message_id},
                )
            else:
                result = await conn.execute(
                    text(
                        "UPDATE messages SET status = :s, content = :c"
                        " WHERE id = :id RETURNING created_at"
                    ),
                    {"s": status, "c": content, "id": message_id},
                )
            row = result.first()
        return str(row[0]) if row is not None else ""

    @staticmethod
    async def _insert_evidence_on(
        conn,
        *,
        evidence_id: str,
        conversation_id: str,
        run_id: str | None,
        kind: str,
        source: str,
        content: str,
        created_at: str,
    ) -> None:
        await conn.execute(
            text(
                """
                INSERT INTO interaction_evidence
                    (id, conversation_id, run_id, kind, source, content, created_at)
                VALUES (:id, :cid, :rid, :kind, :src, :content, :ts)
                """
            ),
            {
                "id": evidence_id,
                "cid": conversation_id,
                "rid": run_id,
                "kind": kind,
                "src": source,
                "content": content,
                "ts": created_at,
            },
        )

    async def complete_run(
        self,
        *,
        run_id: str,
        message_id: str,
        conversation_id: str,
        content: str,
        source: str,
        modality: str = "text",
        media_assets: list[dict] | None = None,
        produced_by: str | None = None,
        turn_origin: str | None = None,
        evidence_content: str | None = None,
        record_evidence: bool = True,
    ) -> CompletedRun:
        """Atomically persist a completed assistant message, run and evidence.

        A successful stream already has all text in memory.  Writing the final
        message body, terminal run state and assistant evidence in one
        transaction avoids a separate partial flush and keeps the durable
        terminal state consistent with the evidence that describes it.

        ``evidence_content`` lets a split reply (several bubbles, one run)
        store the whole turn as one evidence row while the last bubble keeps
        its own body; without it the two are the same string.

        ``record_evidence=False`` is a turn that was not with the owner (a QQ
        group, or someone else's private chat): the message row is kept for
        that conversation's own history, but nothing enters the owner's ledger.
        """

        evidence_id = str(uuid.uuid4())
        now = _utc_now()
        assets_json = (
            json.dumps(media_assets, ensure_ascii=False) if media_assets else None
        )
        async with self._engine.begin() as conn:
            updated = await conn.execute(
                text(
                    """
                    UPDATE messages
                    SET status = :status, content = :content,
                        modality = :modality, media_assets = :assets,
                        produced_by = :produced_by, turn_origin = :turn_origin
                    WHERE id = :id
                    RETURNING created_at
                    """
                ),
                {
                    "status": MessageStatus.COMPLETE.value,
                    "content": content,
                    "id": message_id,
                    "modality": modality,
                    "assets": assets_json,
                    "produced_by": produced_by,
                    "turn_origin": turn_origin,
                },
            )
            message_row = updated.first()
            await conn.execute(
                text(
                    """
                    UPDATE runs
                    SET status = :status, error = NULL, ended_at = :ts
                    WHERE id = :id
                    """
                ),
                {
                    "status": RunStatus.COMPLETE.value,
                    "ts": now,
                    "id": run_id,
                },
            )
            if turn_origin != GROUP_CHATTER_MARKER and record_evidence:
                await self._insert_evidence_on(
                    conn,
                    evidence_id=evidence_id,
                    conversation_id=conversation_id,
                    run_id=run_id,
                    kind="assistant_turn",
                    source=source,
                    content=(
                        evidence_content if evidence_content is not None else content
                    ),
                    created_at=now,
                )
        return CompletedRun(
            evidence_id=evidence_id,
            message_created_at=str(message_row[0]) if message_row is not None else "",
        )

    async def history(
        self,
        conversation_id: str,
        limit: int = 100,
        *,
        for_model: bool = False,
        before_seq: int | None = None,
    ) -> list[MessageRow]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT id, conversation_id, role, content, status, run_id, seq, created_at,
                               modality, media_assets, produced_by, turn_origin,
                               initiative_reason, initiative_relates_to,
                               initiative_relates_to_text,
                               initiative_expires_at, initiative_wanted_outcome
                        FROM messages
                        WHERE conversation_id = :cid
                          AND (:before_seq = 0 OR seq < :before_seq)
                          AND (:for_model = 0 OR
                               (status = 'complete' AND memory_revision =
                                   (SELECT revision FROM memory_context_state WHERE id = 1)))
                        ORDER BY rowid DESC
                        LIMIT :lim
                        """
                    ),
                    {
                        "cid": conversation_id,
                        "lim": max(1, min(limit, 1000)),
                        "for_model": int(for_model),
                        # P-193: 0 means "no cursor"; a positive seq asks for the rows
                        # before it, which is what 看更早的 needs.
                        "before_seq": int(before_seq or 0),
                    },
                )
            ).all()
        return [
            MessageRow(
                id=r[0],
                conversation_id=r[1],
                role=r[2],
                # H3 read-side defense, same as snapshot(): legacy rows with
                # fence-shaped markers are cleaned on the way out. Applies
                # to both display and for_model reads — the model history
                # must not re-learn the marker shape from old rows either.
                content=sanitize_injected_fences(r[3]),
                status=r[4],
                run_id=r[5],
                seq=int(r[6] or 0),
                created_at=r[7],
                modality=r[8] or "text",
                media_assets=(
                    json.loads(r[9]) if isinstance(r[9], str) and r[9] else None
                ),
                produced_by=r[10],
                turn_origin=r[11],
                initiative_reason=r[12],
                initiative_relates_to=r[13],
                initiative_relates_to_text=r[14],
                initiative_expires_at=r[15],
                initiative_wanted_outcome=r[16],
            )
            for r in reversed(rows)
        ]

    async def object_key_is_referenced(self, object_key: str) -> bool:
        """这条 object_key 是否被某条消息行真实引用过（`asset.get` 的门）。

        读口只服务消息行里出现过的对象：`media_assets` 是 JSON 数组，用 LIKE
        做一次包含判断足够。键本身是内容哈希（`sha256:` / `sha256e:`），不含
        通配符，但 LIKE 的 `%` 与 `_` 在 SQLite 下没有默认转义字符——先把它们
        转义掉并显式声明 ESCAPE，才算真的按字面量匹配。
        """

        if not object_key:
            return False
        literal = object_key.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        async with self._engine.connect() as conn:
            found = await conn.scalar(
                text(
                    "SELECT 1 FROM messages WHERE media_assets LIKE :needle ESCAPE '\\' "
                    "LIMIT 1"
                ),
                {"needle": f'%"{literal}"%'},
            )
        return found is not None

    async def media_type_for_object_key(self, object_key: str) -> str | None:
        """这条 object_key 在消息行里记的 media_type（`asset.get` 回给壳用）。"""

        if not object_key:
            return None
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT media_assets FROM messages "
                        "WHERE media_assets LIKE :needle ORDER BY rowid DESC LIMIT 20"
                    ),
                    {"needle": f'%"{object_key}"%'},
                )
            ).all()
        for (raw,) in rows:
            if not isinstance(raw, str) or not raw:
                continue
            # media_assets 是自由文本列：历史脏行（非 JSON、JSON 标量）在
            # 这里跳过，与 asset_seen / set_asset_seen 同一容错等级——
            # asset.get 的处理器对这个调用没有 try 包裹。
            try:
                assets = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(assets, list):
                continue
            for asset in assets:
                if isinstance(asset, dict) and asset.get("object_key") == object_key:
                    media_type = asset.get("media_type")
                    return str(media_type) if media_type else None
        return None

    async def asset_seen(self, object_key: str) -> str | None:
        """这张图**已经被看过**时记下的那句话；没有返回 ``None``。

        键是内容哈希，所以同一张图在另一条消息里被再次引用时也命中——
        这就是「不重复付费看图」的缓存。空串与缺失同义：没看过。

        读的是 ``seen`` 而不是 ``alt``：``alt`` 是**发送方**给的说明
        （文件名、对方写的一句话），把它当成观察会让每一张带说明的图
        都被判定为「已经看过」，于是永远不去看图。
        """

        if not object_key:
            return None
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT media_assets FROM messages "
                        "WHERE media_assets LIKE :needle ORDER BY rowid DESC LIMIT 50"
                    ),
                    {"needle": f'%"{object_key}"%'},
                )
            ).all()
        for (raw,) in rows:
            if not isinstance(raw, str) or not raw:
                continue
            # 与 set_asset_seen 的写回同一容错等级：一条历史脏行（非 JSON
            # 文本、JSON 标量）不能在回合热路径上掀翻整轮对话。
            try:
                assets = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(assets, list):
                continue
            for asset in assets:
                if not isinstance(asset, dict):
                    continue
                if asset.get("object_key") != object_key:
                    continue
                seen = asset.get("seen")
                if isinstance(seen, str) and seen.strip():
                    return seen.strip()
        return None

    async def set_asset_seen(self, message_id: str, object_key: str, seen: str) -> bool:
        """把「她看到了什么」写回那条消息行里的资产条目。

        只改 `seen`，不动 `asset_id` / `object_key` / `media_type` / `alt`：
        字节与引用是事实，`alt` 是发送方的说明，`seen` 是这次观察的结果。
        返回是否命中一行。
        """

        if not message_id or not object_key:
            return False
        async with self._engine.begin() as conn:
            row = (
                (
                    await conn.execute(
                        text("SELECT media_assets FROM messages WHERE id = :id"),
                        {"id": message_id},
                    )
                )
                .mappings()
                .first()
            )
            if row is None or not isinstance(row["media_assets"], str):
                return False
            try:
                assets = json.loads(row["media_assets"])
            except ValueError:
                return False
            if not isinstance(assets, list):
                return False
            changed = False
            for asset in assets:
                if isinstance(asset, dict) and asset.get("object_key") == object_key:
                    asset["seen"] = seen
                    changed = True
            if not changed:
                return False
            await conn.execute(
                text("UPDATE messages SET media_assets = :assets WHERE id = :id"),
                {"assets": json.dumps(assets, ensure_ascii=False), "id": message_id},
            )
        return True

    async def search_messages(
        self, query: str, limit: int = 20
    ) -> list[dict[str, Any]]:
        """P-192: find a past line, so a person can look for something they remember.

        Bounded LIKE over the messages table -- no FTS index, no ranking, and the
        query is escaped so a "%" in it is a character rather than a wildcard. The
        shell shows the snippet only; the row ids are there so a later slice can open
        the conversation it belongs to.
        """

        needle = (query or "").strip()
        if not needle:
            return []
        bounded = max(1, min(int(limit), 50))
        # "!" is the escape character: no backslashes to confuse with SQL quoting.
        # "!" is the escape character: no backslashes to confuse with SQL quoting.
        escaped = needle.replace("!", "!!").replace("%", "!%").replace("_", "!_")
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT id, conversation_id, role, content, created_at, seq
                        FROM messages
                        WHERE content LIKE :q ESCAPE '!'
                        ORDER BY created_at DESC, rowid DESC
                        LIMIT :lim
                        """
                    ),
                    {"q": "%" + escaped + "%", "lim": bounded},
                )
            ).all()
        return [
            {
                "id": row[0],
                "conversation_id": row[1],
                "role": row[2],
                "snippet": sanitize_injected_fences(row[3])[:280],
                "created_at": row[4],
                # P-194: the seq is what lets the panel ask for the lines around a hit.
                "seq": int(row[5] or 0),
            }
            for row in rows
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
    ) -> tuple[str, str, bool]:
        """返回 (operation_id, state, is_new)。

        同一个 idempotency_key 已经认领过时，返回的是**那一条**的 operation_id 与状态、
        is_new=False：重放要能指回真正执行过的那条操作，给一个新 uuid 会让调用方
        approve 一个不存在的 id。
        """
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
                    return str(prior[0]), str(prior[1]), False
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
        return operation_id, initial_state, True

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
        now = _utc_now()
        async with self._engine.begin() as conn:
            await self._insert_evidence_on(
                conn,
                evidence_id=eid,
                conversation_id=conversation_id,
                run_id=run_id,
                kind=kind,
                source=source,
                content=content,
                created_at=now,
            )
        return eid

    async def previous_message_at(self) -> str | None:
        """When the thread said anything BEFORE the message being handled.

        The silence between two messages is how long you were away
        (temporal-rituals §6) -- and unlike the app's own gap it still
        counts when the app never stopped running: the desktop one is
        always on.

        The row that is one back is the previous message (the one just
        written is the last), so this is the moment the exchange paused.
        """
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        # 只看主人这边的消息：群里的话、别人的私聊不算「主人上次开口」。
                        "SELECT created_at FROM messages WHERE turn_origin IS NULL "
                        "ORDER BY created_at DESC LIMIT 1 OFFSET 1"
                    )
                )
            ).first()
        return str(row[0]) if row else None

    async def last_user_message_at(self) -> str | None:
        """When the user last said anything, or None.

        The time-aware initiatives measure silence from here: the initiative
        state knows when SHE last spoke, but only the messages table knows when
        the person did. `ORDER BY rowid` rather than `created_at`: rows are
        append-only and rowid order is the order she actually heard them, while
        a restored or re-stamped row can carry an older stamp.
        """

        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT created_at FROM messages "
                        "WHERE role = 'user' AND turn_origin IS NULL "
                        "ORDER BY rowid DESC LIMIT 1"
                    )
                )
            ).first()
        return str(row[0]) if row else None

    async def prune_lines(self, conversation_id: str, *, origin: str, keep: int) -> int:
        """一个会话里某种来源的消息行只留最近 ``keep`` 条；返回删掉的行数。

        给群里旁听的那些话用：活跃群一天几千条，全留着只会让库变大，她接话时
        也只读最近几十条。按 rowid 截断，走 ``idx_messages_conversation``。
        """

        async with self._engine.begin() as conn:
            cutoff = (
                await conn.execute(
                    text(
                        "SELECT rowid FROM messages "
                        "WHERE conversation_id = :cid AND turn_origin = :origin "
                        "ORDER BY rowid DESC LIMIT 1 OFFSET :keep"
                    ),
                    {"cid": conversation_id, "origin": origin, "keep": max(0, keep)},
                )
            ).scalar()
            if cutoff is None:
                return 0
            result = await conn.execute(
                text(
                    "DELETE FROM messages "
                    "WHERE conversation_id = :cid AND turn_origin = :origin "
                    "AND rowid <= :cutoff"
                ),
                {"cid": conversation_id, "origin": origin, "cutoff": cutoff},
            )
        return int(result.rowcount or 0)

    async def recent_tool_evidence(self, limit: int = 4) -> list[dict[str, str]]:
        """Most recent tool proposals/results for next-turn model awareness."""
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT kind, content, created_at FROM interaction_evidence
                        WHERE kind IN ('tool_proposal', 'tool_result')
                          AND memory_revision =
                              (SELECT revision FROM memory_context_state WHERE id = 1)
                        ORDER BY rowid DESC
                        LIMIT :lim
                        """
                    ),
                    {"lim": limit},
                )
            ).all()
        return [{"kind": str(k), "content": str(c), "created_at": str(ts)} for k, c, ts in rows]

    async def snapshot(self, conversation_id: str | None = None) -> dict:
        """Authoritative app snapshot for any window (M1 consistency)."""
        # H3 read-side defense: rows written before the fence sanitize
        # existed (or by any path that bypassed it) are cleaned on the way
        # out, so legacy fence-shaped markers never reach a client even
        # though history stays append-only.
        convs = await self.list_conversations(limit=5)
        cid = conversation_id or (convs[0]["id"] if convs else None)
        messages: list[dict] = []
        if cid:
            for m in await self.history(cid, limit=50):
                entry: dict = {
                    "id": m.id,
                    "role": m.role,
                    "content": sanitize_injected_fences(m.content),
                    "status": m.status,
                    "run_id": m.run_id,
                    "seq": m.seq,
                    "created_at": m.created_at,
                }
                # A failed turn's REASON lives on the run, not on the message: the
                # message is persisted empty (that is what the shell renders), so
                # without this a reloaded history could only say「未完成」about a
                # turn that had just explained itself in the session. Joined only
                # for failed assistant rows, so the common path costs nothing.
                if m.initiative_reason:
                    entry["initiative_reason"] = m.initiative_reason
                if m.initiative_relates_to:
                    entry["initiative_relates_to"] = m.initiative_relates_to
                if m.initiative_relates_to_text:
                    entry["initiative_relates_to_text"] = m.initiative_relates_to_text
                if m.initiative_expires_at:
                    entry["initiative_expires_at"] = m.initiative_expires_at
                if m.initiative_wanted_outcome:
                    entry["initiative_wanted_outcome"] = m.initiative_wanted_outcome
                if (
                    m.role == "assistant"
                    and m.status == MessageStatus.ERROR.value
                    and m.run_id
                ):
                    run = await self.get_run(m.run_id)
                    if run is not None and run.error:
                        entry["error"] = run.error
                messages.append(entry)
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
