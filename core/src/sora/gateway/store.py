from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.gateway.config import MessageKey


def route_key(key: MessageKey, account_id: str) -> str:
    # 群里一整群人共用一个会话：旁听的一句和 @ 她的那句必须落到同一个
    # conversation_id，否则下次被叫到时模型读不到前面大家在聊什么。
    # 群号要加 group: 前缀：QQ 群号与 QQ 号是两套独立编号，数值可能相同。
    # 不加前缀时，群 10001 会跟 QQ 号 10001 的私聊算出同一个 route，
    # 群里就能读到那个人的私聊历史。私聊的 sender_id 与 conversation_key
    # 相同，路由维持原公式，老的私聊会话照旧能续上。
    sender = key.sender_id
    if key.channel == "onebot" and sender != key.conversation_key:
        sender = f"group:{key.conversation_key}"
    scope = [key.channel, account_id, sender, key.conversation_key]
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
            # P-315: which user MESSAGE this claim parked.
            #
            # A parked (deferred) claim has no run to attach: `runs.send` answers
            # with `user_message_id` and no `run_id`. Without storing that id the
            # row can never be linked back to the turn that finally answers it, so
            # the bridge saw `deferred` forever and could not collect the late
            # reply (deferred-reply-20261015.md §known-limits). This column is the
            # missing half of that link; `deliver_by_user_message()` closes the
            # other half when the turn actually runs.
            if "user_message_id" not in columns:
                await conn.execute(
                    text("ALTER TABLE gateway_requests ADD COLUMN user_message_id TEXT")
                )
            # 附件缺席退让（幂等判定的第三层）：claim 行同时记**去掉附件的**
            # 摘要。附件是按投递时刻的网络结果构造的——重推时下载失败会把
            # 带图消息退化成纯文本，完整摘要因此不同、命中 409、切断「首次
            # 回复没发出去、靠重推补发」的路径。text_hash 相同 = 用户发的东西
            # 没有变，按重复处理。
            if "text_hash" not in columns:
                await conn.execute(
                    text("ALTER TABLE gateway_requests ADD COLUMN text_hash TEXT")
                )
            # 迟到回复的收件信息（JSON）：适配器等不到 30 秒内的结果时写入，回复
            # 发出或放弃时清空。有它 Core 重启后才知道该把回复补发到哪里。
            if "late_target" not in columns:
                await conn.execute(
                    text("ALTER TABLE gateway_requests ADD COLUMN late_target TEXT")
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

    async def claim(
        self, route: str, message_id: str, digest: str, cid: str,
        *, text_hash: str = "",
    ) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(
                text("""
                INSERT INTO gateway_requests (
                    route_key, message_id, request_hash, conversation_id,
                    status, created_at, updated_at, text_hash
                ) VALUES (:route, :mid, :digest, :cid, 'pending', :now, :now, :thash)
            """),
                {
                    "route": route,
                    "mid": message_id,
                    "digest": digest,
                    "cid": cid,
                    "now": datetime.now(UTC).isoformat(),
                    "thash": text_hash,
                },
            )

    async def claim_deferred(
        self,
        route: str,
        message_id: str,
        digest: str,
        cid: str,
        *,
        text_hash: str = "",
    ) -> None:
        """Accept-and-queue: same row as ``claim``, only the status differs.

        The gateway stores a second message instead of refusing it while its
        route's first turn is still running (the bottom line, 2026-11-17) and
        dispatches it once that turn settles. ``user_message_id`` stays NULL
        until the answering turn exists -- that marks these rows as gateway
        parks, which ``submit`` may re-dispatch from a re-pushed envelope, in
        contrast to Core-side hold parks that always carry one.
        """
        async with self.engine.begin() as conn:
            await conn.execute(
                text("""
                INSERT INTO gateway_requests (
                    route_key, message_id, request_hash, conversation_id,
                    status, created_at, updated_at, text_hash
                ) VALUES (:route, :mid, :digest, :cid, 'deferred', :now, :now, :thash)
            """),
                {
                    "route": route,
                    "mid": message_id,
                    "digest": digest,
                    "cid": cid,
                    "now": datetime.now(UTC).isoformat(),
                    "thash": text_hash,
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
            # P-315: remember WHICH user message this claim parked. The turn that
            # finally answers it publishes that id, and `deliver_by_user_message()`
            # is how this row learns its run/assistant reply later.
            await self.park(
                route, message_id, str(started.get("user_message_id") or "") or None
            )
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

    async def park(
        self, route: str, message_id: str, user_message_id: str | None = None
    ) -> None:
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
                    user_message_id = :umid, updated_at = :now
                WHERE route_key = :route AND message_id = :mid
            """),
                {
                    "route": route,
                    "mid": message_id,
                    "umid": user_message_id,
                    "now": datetime.now(UTC).isoformat(),
                },
            )

    async def reactivate(self, route: str, message_id: str) -> bool:
        """Flip a parked request back to pending so it can be dispatched.

        Guarded on ``status = 'deferred'`` so two racers cannot both hand the
        same request to a turn. False means the row is gone or already
        running/completed: the caller leaves it parked either way.
        """
        now = datetime.now(UTC).isoformat()
        async with self.engine.begin() as conn:
            result = await conn.execute(
                text("""
                UPDATE gateway_requests SET status = 'pending', updated_at = :now
                WHERE route_key = :route AND message_id = :mid AND status = 'deferred'
            """),
                {"route": route, "mid": message_id, "now": now},
            )
        return bool(result.rowcount)


    async def deliver_by_user_message(
        self, user_message_ids: list[str], run_id: str, assistant_message_id: str
    ) -> list[str]:
        """Link parked claims to the turn that finally answers them (P-315).

        A deferred claim has no run to attach, so when the turn actually runs there is
        nothing that says "this reply belongs to THAT parked request". This is the
        other half of the link: the delivery names the user messages it answered, and
        every parked claim pointing at one of them flips to `completed` with the run
        and assistant message ids filled in.

        Why it matters: `_response()` already knows how to read a reply back
        (`store.outcome()`), but it only does so for `status == "completed"`, and that
        query joins on `run_id` + `assistant_message_id` -- both NULL for a parked row.
        So the bridge saw 202 forever and could never collect the late reply
        (deferred-reply-20261015.md §known-limits, measured 2026-10-28).

        Returns the (route, message_id) keys it relinked, so the caller can report it.
        """
        ids = [i for i in user_message_ids if i]
        if not ids:
            return []
        now = datetime.now(UTC).isoformat()
        async with self.engine.begin() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT route_key, message_id FROM gateway_requests "
                        "WHERE status = 'deferred' AND user_message_id IN :ids"
                    ).bindparams(bindparam("ids", expanding=True)),
                    {"ids": ids},
                )
            ).fetchall()
            if not rows:
                return []
            for route_key, message_id in rows:
                await conn.execute(
                    text(
                        "UPDATE gateway_requests SET status = 'completed', "
                        "run_id = :rid, assistant_message_id = :aid, updated_at = :now "
                        "WHERE route_key = :route AND message_id = :mid"
                    ),
                    {
                        "rid": run_id,
                        "aid": assistant_message_id,
                        "route": route_key,
                        "mid": message_id,
                        "now": now,
                    },
                )
        return [f"{route_key}:{message_id}" for route_key, message_id in rows]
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

    # -- 迟到回复的收件信息（送达跨重启，2026-11-23） ----------------------

    async def set_late_target(
        self, route: str, message_id: str, target: dict[str, Any]
    ) -> None:
        """记下「这条的回复还没发出去，发给谁」。

        route_key 是哈希，从它反推不出 QQ 号或群号；Core 重启后适配器靠这一列
        知道迟到的回复该发到哪里。回复发出（或放弃）后清空，不长期保留。
        """

        async with self.engine.begin() as conn:
            await conn.execute(
                text("""
                UPDATE gateway_requests SET late_target = :target, updated_at = :now
                    WHERE route_key = :route AND message_id = :mid
            """),
                {
                    "target": json.dumps(target, ensure_ascii=False),
                    "now": datetime.now(UTC).isoformat(),
                    "route": route,
                    "mid": message_id,
                },
            )

    async def clear_late_target(self, route: str, message_id: str) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(
                text("""
                UPDATE gateway_requests SET late_target = NULL
                    WHERE route_key = :route AND message_id = :mid
            """),
                {"route": route, "mid": message_id},
            )

    async def pending_late_targets(
        self, *, since: str, limit: int
    ) -> list[dict[str, Any]]:
        """还没发出去的迟到回复（最早的在前）；比 ``since`` 更早的一并清掉。"""

        async with self.engine.begin() as conn:
            await conn.execute(
                text("""
                UPDATE gateway_requests SET late_target = NULL
                    WHERE late_target IS NOT NULL AND created_at < :since
            """),
                {"since": since},
            )
            rows = (
                (
                    await conn.execute(
                        text("""
                    SELECT route_key, message_id, late_target FROM gateway_requests
                        WHERE late_target IS NOT NULL AND reply_sent_at IS NULL
                        ORDER BY created_at, rowid LIMIT :lim
                """),
                        {"lim": max(1, limit)},
                    )
                )
                .mappings()
                .all()
            )
        out: list[dict[str, Any]] = []
        for row in rows:
            try:
                target = json.loads(str(row["late_target"]))
            except ValueError:
                target = None
            if isinstance(target, dict):
                out.append(
                    {
                        "route_key": row["route_key"],
                        "message_id": row["message_id"],
                        "target": target,
                    }
                )
        return out

    async def sibling_reply_sent(self, route: str, message_id: str) -> bool:
        """同一轮回复是不是已经从另一条 claim 发出去过。

        几条停放的消息被同一轮接走时，每条 claim 都链到同一个 run：发一次就够。
        这个判定落在库里，Core 重启之后也成立。
        """

        async with self.engine.connect() as conn:
            row = (
                await conn.execute(
                    text("""
                SELECT 1 FROM gateway_requests a
                    JOIN gateway_requests b
                      ON b.run_id = a.run_id AND b.conversation_id = a.conversation_id
                     AND NOT (b.route_key = a.route_key AND b.message_id = a.message_id)
                    WHERE a.route_key = :route AND a.message_id = :mid
                      AND a.run_id IS NOT NULL AND b.reply_sent_at IS NOT NULL
                    LIMIT 1
            """),
                    {"route": route, "mid": message_id},
                )
            ).first()
        return row is not None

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
        """The turn's result as the bridge reads it: its bubbles IN ORDER.

        One ``completed`` run may carry several assistant rows -- the shell
        renders each as its own bubble, and a bridge sends them one platform
        message per bubble (QQ-channel human-like outbound, 2026-11-17). The
        first row keeps the historical ``reply_text`` slot; ``reply_bubbles``
        carries every completed bubble of the run as an ordered JSON array.
        Newline-joined they are exactly the whole turn text, so a bridge that
        prefers one long message loses only the separation, never words.
        """
        import json as _json

        async with self.engine.connect() as conn:
            result = (
                (
                    await conn.execute(
                        text("""
                SELECT r.status AS run_status, r.provider_profile, m.status AS message_status,
                    CASE WHEN m.memory_revision = (
                        SELECT revision FROM memory_context_state WHERE id = 1
                    ) THEN m.content ELSE NULL END AS reply_text,
                    m.media_assets AS reply_media_assets,
                    (SELECT json_group_array(m4.content) FROM (
                        SELECT m4.content FROM messages m4
                        WHERE m4.run_id = r.id AND m4.conversation_id = :cid
                          AND m4.role = 'assistant' AND m4.status = 'complete'
                        ORDER BY created_at, rowid
                    ) AS m4) AS reply_bubbles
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
        if not result:
            return None
        out = dict(result)
        readable = out.get("reply_text")  # None when a forget crossed the revision
        raw = str(out.pop("reply_bubbles", "") or "")
        try:
            bubbles = _json.loads(raw)
        except ValueError:
            # A stored blob that is not JSON must not fail the completed reply
            # (the field is additive; text alone still ships).
            bubbles = None
        out["reply_bubbles"] = bubbles if isinstance(bubbles, list) and bubbles else None
        if readable is not None:
            # ``reply_text`` carries the whole turn when it can be trusted at all:
            # newline-joined the bubbles are exactly her words, so a bridge that
            # reads only that field (or sends one platform message) loses the
            # separation, never words. A forgotten turn stays untrusted and the
            # wire keeps its historical ``reply_unavailable`` answer.
            out["reply_text"] = (
                "\n".join(str(item) for item in bubbles)
                if isinstance(bubbles, list) and bubbles
                else readable
            )
        return out
