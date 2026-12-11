"""Conversation turns and tool operations.

Moved verbatim from server.py's if-chain (architecture-evolution §A2, R1).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sora.ipc.handlers.payload import bounded_int
from sora.protocol import (
    CommandType,
    Envelope,
    make_conversation_event,
    make_error,
)

logger = logging.getLogger(__name__)


async def conversation_send(ctx: Any, envelope: Envelope) -> Envelope:
    # Speech-authority gate (model-face-routing §4.4): a live realtime
    # session OWNS the floor -- a typed turn here would dispatch a second
    # model turn whose audio plays over the call. Refuse loudly; the user
    # intent (typing during a call) is better served by ending the call
    # first than by silently racing it. Checked before the initialization
    # guards: a stale sessions marker must answer this question even when
    # other subsystems are half-initialized in a minimal context.
    if ctx._realtime is not None:
        return make_error(
            "voice_error",
            "语音通话进行中，暂不能发送文字消息；请先结束通话（voice.omni.stop）。",
        )
    if ctx.runs is None or ctx.conversations is None:
        return make_error("unavailable", "conversation not initialized")
    text = str(envelope.payload.get("text", ""))
    cid = envelope.payload.get("conversation_id")
    nickname = None
    if ctx.onboarding is not None:
        # 读坏了就让这次发送失败：静默换成 None 会让她这一句突然改用别的称呼，
        # 而用户看不出这是读故障。
        nickname = (await ctx.onboarding.snapshot()).nickname
    try:
        started = await ctx.runs.send(
            conversation_id=str(cid) if cid else None,
            text=text,
            nickname=nickname,
        )
    except ValueError as exc:
        return make_error("conversation_error", str(exc))
    return make_conversation_event("conversation.ack", started)


async def conversation_cancel(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.runs is None:
        return make_error("unavailable", "conversation not initialized")
    run_id = str(envelope.payload.get("run_id", ""))
    ok = await ctx.runs.cancel(run_id)
    return make_conversation_event(
        "conversation.run_state",
        {"run_id": run_id, "status": "cancelled" if ok else "unknown"},
    )


async def conversation_history(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.conversations is None:
        return make_error("unavailable", "conversation not initialized")
    cid = str(envelope.payload.get("conversation_id", ""))
    # Bounded: the old `int(payload.get("limit", 100) or 100)` raised on
    # {"limit": "abc"} (dispatcher -> internal_error) and accepted 10**9, which
    # put that many rows into the reply envelope. Note the `or 100` also meant
    # limit=0 silently meant 100 -- the helper keeps 0 invalid instead.
    limit, error = bounded_int(envelope.payload, "limit", default=100)
    if error is not None:
        return error
    # P-193: 看更早的 passes the oldest seq it already holds; Core answers the rows
    # BEFORE it and says so, so the shell can prepend instead of replacing.
    #
    # Only a paging read carries the key: `bounded_int` treats a MISSING key as invalid,
    # so asking it unconditionally turned every plain history read into an error (the
    # paging test caught exactly that before this shipped).
    before = 0
    if "before_seq" in envelope.payload:
        before, error = bounded_int(envelope.payload, "before_seq", default=0)
        if error is not None:
            return error
    # A plain read calls exactly the signature it always did: an older store (or a
    # test double) that does not know the cursor keeps working.
    rows = (
        await ctx.conversations.history(cid, limit=limit, before_seq=before)
        if before
        else await ctx.conversations.history(cid, limit=limit)
    )
    messages = [
        {
            "id": m.id,
            "role": m.role,
            "content": m.content,
            "status": m.status,
            "run_id": m.run_id,
            "seq": m.seq,
            "created_at": m.created_at,
            # 话语台账（0041）：这句话是怎么到达人的。通话里的 user 行是 call、
            # omni 回合的 assistant 行是 voice；不给出这一列，重载后的历史
            # 会把它们显示成和打字一样的文字气泡。
            "modality": m.modality,
            "media_assets": m.media_assets,
            # The ruler's four candidate elements (audit G-11). Only proactive
            # lines have them; a reply's reason is the message it answers.
            "initiative_reason": m.initiative_reason,
            "initiative_relates_to": m.initiative_relates_to,
            "initiative_relates_to_text": m.initiative_relates_to_text,
            "initiative_expires_at": m.initiative_expires_at,
            "initiative_wanted_outcome": m.initiative_wanted_outcome,
        }
        for m in rows
    ]
    return make_conversation_event(
        "conversation.history_state",
        {
            "conversation_id": cid,
            "messages": messages,
            # Only a paging read carries this; a plain history read does not, so an
            # older shell that ignores it still replaces (which stays correct).
            "before": bool(before),
        },
    )


async def tool_save_note(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.tools is None:
        return make_error("unavailable", "tools not initialized")
    text = str(envelope.payload.get("text", ""))
    key = str(envelope.payload.get("idempotency_key", "")) or None
    result = await ctx.tools.propose(
        name="save_note",
        args={"text": text, "idempotency_key": key or ""},
        idempotency_key=key,
    )
    return make_conversation_event("tool.result", result)


async def tool_propose(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.tools is None:
        return make_error("unavailable", "tools not initialized")
    name = str(envelope.payload.get("name", ""))
    args = dict(envelope.payload.get("args") or {})
    key = envelope.payload.get("idempotency_key")
    result = await ctx.tools.propose(
        name=name, args=args, idempotency_key=str(key) if key else None
    )
    return make_conversation_event("tool.result", result)


async def tool_approve(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.tools is None:
        return make_error("unavailable", "tools not initialized")
    oid = str(envelope.payload.get("operation_id", ""))
    result = await ctx.tools.approve(oid)
    return make_conversation_event("tool.result", result)


async def tool_reject(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.tools is None:
        return make_error("unavailable", "tools not initialized")
    oid = str(envelope.payload.get("operation_id", ""))
    result = await ctx.tools.reject(oid)
    return make_conversation_event("tool.result", result)


async def tool_approvals(ctx: Any, _envelope: Envelope) -> Envelope:
    """把还在等人回答的工具提案列出来。

    哪些算「待批准」由 `ToolRuntime.pending_approvals` 判定，那份 docstring 说明了
    按运行时归集的原因；这里只把它的只读投影搬出去。回包沿用 `tool.result`——与
    `tool.manifest` 一样，只做读取，不执行。
    """

    if ctx.tools is None:
        return make_error("unavailable", "tools not initialized")
    return make_conversation_event("tool.result", {"approvals": ctx.tools.pending_approvals()})


async def tool_manifest(ctx: Any, envelope: Envelope) -> Envelope:
    from sora.capability.tools import list_tool_manifest

    # 运行时自己那份注册表才是她真正看到的工具面：桌面动作、话题线与链接读取
    # 是装配期挂上去的，模块级的引导清单里没有它们。
    registry = getattr(ctx.tools, "registry", None)
    return make_conversation_event(
        "tool.result", {"manifest": list_tool_manifest(registry)}
    )


async def conversation_search(ctx: Any, envelope: Envelope) -> Envelope:
    """P-192: find a past line. Bounded LIKE over the messages she and the person wrote."""

    query = str(envelope.payload.get("query", "")).strip()
    if not query:
        return make_error("invalid_request", "query is required")
    limit = int(envelope.payload.get("limit", 20) or 20)
    if ctx.conversations is None:
        return make_error("unavailable", "conversation not initialized")
    hits = await ctx.conversations.search_messages(query, limit=limit)
    return make_conversation_event(
        "conversation.search_state", {"query": query, "hits": hits}
    )


async def conversation_list(ctx: Any, envelope: Envelope) -> Envelope:
    """P-198: the threads that exist, newest first, so a person can go back to one.

    `list_conversations` has been on the store since the beginning and nothing called
    it: after P-197 could START a new conversation, there was still no way to RETURN
    to an old one.
    """

    if ctx.conversations is None:
        return make_error("unavailable", "conversation not initialized")
    limit, error = bounded_int(envelope.payload, "limit", default=20)
    if error is not None:
        return error
    # P-233: one extra row, so the thread picker can say whether it is showing all of
    # them. There is no cursor here: the picker is a shortcut, not an archive.
    rows = await ctx.conversations.list_conversations(limit=limit + 1)
    more = len(rows) > limit
    rows = rows[:limit]
    return make_conversation_event(
        "conversation.list_state", {"conversations": rows, "more": more, "shown": len(rows)}
    )


async def conversation_new(ctx: Any, envelope: Envelope) -> Envelope:
    """P-197: start a new conversation instead of growing one thread forever.

    The store has had `create_conversation` all along; the shell never called it, so a
    person could not begin a new thread -- and 「看更早的」 existed partly because one
    conversation held everything ever said.
    """

    if ctx.conversations is None:
        return make_error("unavailable", "conversation not initialized")
    title = str(envelope.payload.get("title", "") or "").strip() or "对话"
    cid = await ctx.conversations.create_conversation(title=title)
    return make_conversation_event(
        "conversation.new_state", {"conversation_id": cid, "title": title}
    )


async def asset_get(ctx: Any, envelope: Envelope) -> Envelope:
    """把对象仓里的一段字节取回给壳（utterance-ledger §3）。

    消息行只带引用（`media_assets`），字节在对象仓。没有这条读命令，历史里的
    一条语音或图片就永远打不开——引用在壳手上，字节在 Core 手上。

    只接受**消息行里真实引用过的** object_key：这是一条读口，不是任意文件读取。
    上限跟上传口同一个数（`MAX_ASSET_BYTES`，8 MiB）：桥接方能传上来的附件，
    桌面就该能取回去。用消息体上限（32768）会把绝大多数图片挡在门外。
    """

    import base64 as _b64

    from sora.gateway.config import MAX_ASSET_BYTES
    from sora.store.objects import OBJECT_KEY_RE

    sink = getattr(ctx, "utterance_assets", None)
    if sink is None:
        return make_error("unavailable", "object store not initialized")
    key = str(envelope.payload.get("object_key", "")).strip()
    if not key:
        return make_error("invalid_request", "object_key is required")
    if not OBJECT_KEY_RE.fullmatch(key):
        # 消息行里的引用可能来自对端，读取前先验形状：键必须是对象仓自己的
        # 「前缀 + 内容哈希」，别的字符串到不了文件路径。
        return make_error("invalid_request", "object_key is not an object-store key")
    if ctx.conversations is None:
        return make_error("unavailable", "conversation not initialized")
    if not await ctx.conversations.object_key_is_referenced(key):
        return make_error("not_found", "no message references this object")
    # 上限在读之前判：文件字节（加密后含 AEAD 外皮）超限直接拒绝，
    # 不把一个大对象整个读进内存才发现装不下。读进来的长度再核一次，
    # 两道门用同一个数（MAX_ASSET_BYTES）。
    size_check = getattr(sink, "size_of", None)
    if callable(size_check):
        try:
            stored = await asyncio.to_thread(size_check, key)
        except Exception as exc:  # noqa: BLE001 - 存储错误变成可读的失败
            logger.warning("asset.get failed: %s", type(exc).__name__)
            return make_error("asset_error", "object could not be read")
        if stored > MAX_ASSET_BYTES:
            return make_error("asset_error", "object too large for the IPC channel")
    try:
        # 同步文件读 + AEAD 解密（上限 8 MiB）：放线程池，取图期间别的
        # IPC 命令与 life/voice 泵照常走。
        data = await asyncio.to_thread(sink.read, key)
    except Exception as exc:  # noqa: BLE001 - 存储错误变成可读的失败
        logger.warning("asset.get failed: %s", type(exc).__name__)
        return make_error("asset_error", "object could not be read")
    if len(data) > MAX_ASSET_BYTES:
        return make_error("asset_error", "object too large for the IPC channel")
    try:
        media_type = await ctx.conversations.media_type_for_object_key(key)
    except Exception:  # noqa: BLE001 - 元数据读不出时按通用字节流回，不掀翻已读成功的图
        # 字节已经读到了，但类型丢了：壳拿到 octet-stream 时很多平台上渲染不出图片。
        logger.warning("asset.get: media type read failed; serving as octet-stream", exc_info=True)
        media_type = None
    return make_conversation_event(
        "asset.state",
        {
            "object_key": key,
            "media_type": media_type or "application/octet-stream",
            "bytes": len(data),
            "data_base64": _b64.b64encode(data).decode("ascii"),
        },
    )


HANDLERS = {
    CommandType.CONVERSATION_SEND: conversation_send,
    CommandType.CONVERSATION_CANCEL: conversation_cancel,
    CommandType.CONVERSATION_HISTORY: conversation_history,
    CommandType.CONVERSATION_SEARCH: conversation_search,
    CommandType.CONVERSATION_NEW: conversation_new,
    CommandType.CONVERSATION_LIST: conversation_list,
    CommandType.ASSET_GET: asset_get,
    CommandType.TOOL_SAVE_NOTE: tool_save_note,
    CommandType.TOOL_PROPOSE: tool_propose,
    CommandType.TOOL_APPROVE: tool_approve,
    CommandType.TOOL_REJECT: tool_reject,
    CommandType.TOOL_MANIFEST: tool_manifest,
    CommandType.TOOL_APPROVALS: tool_approvals,
}
