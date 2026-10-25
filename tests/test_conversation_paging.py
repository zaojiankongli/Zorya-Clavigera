"""对话可以往前翻（P-193）。

面板一直在**最近一页**里：`core.snapshot` / `conversation.history` 都把 `messages` **整体替换**，
而刷新按钮只是**再取一次最新**。对话长了以后，更早的内容**没有任何途径**能到——不是显示问题，是读能力少了一半。

这一片：

- **Core**：`history(..., before_seq=)`——传 `0` 表示没有游标（行为不变），
  传一个 `seq` 就取它**之前**的行；
- **IPC**：`conversation.history {before_seq}` 透传，回复带 `before: true`
  （**只有翻页读带**，所以老壳仍按替换处理）；
- **壳**：store 的 `loadOlder()` 用最旧的 `seq` 当游标，收到 `before:true` 的回复就**前插**；面板在
  「Core 可能还有更早的」时显示「更早」按钮。
"""

from __future__ import annotations

from sora.application.conversation import ConversationStore
from sora.protocol.messages import Envelope
from sora.store import apply_migrations, create_engine, dispose_engine


async def _store(tmp_path, count: int):
    engine = await create_engine(tmp_path / "conv.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    cid = await store.create_conversation()
    for index in range(count):
        # seq is the cursor Core pages on; explicit values keep the assertion honest
        # about which rows a page really contains.
        await store.insert_message(
            conversation_id=cid,
            role="user" if index % 2 == 0 else "assistant",
            content=f"第 {index} 句",
            seq=index + 1,
        )
    return store, cid, engine


async def test_the_newest_page_is_unchanged(tmp_path) -> None:
    store, cid, engine = await _store(tmp_path, 6)
    page = await store.history(cid, limit=4)
    assert [m.content for m in page] == ["第 2 句", "第 3 句", "第 4 句", "第 5 句"]
    await dispose_engine(engine)


async def test_a_cursor_walks_backwards(tmp_path) -> None:
    store, cid, engine = await _store(tmp_path, 6)
    first = await store.history(cid, limit=4)
    older = await store.history(cid, limit=4, before_seq=first[0].seq)
    assert [m.content for m in older] == ["第 0 句", "第 1 句"]
    assert await store.history(cid, limit=4, before_seq=older[0].seq) == []
    await dispose_engine(engine)


async def test_the_paging_reply_is_marked(tmp_path) -> None:
    from sora.ipc.handlers.conversation import conversation_history

    store, cid, _engine = await _store(tmp_path, 3)

    class _Ctx:
        conversations = store

    plain = await conversation_history(
        _Ctx(), Envelope(type="conversation.history", payload={"conversation_id": cid})
    )
    assert plain.payload["before"] is False, (
        "a plain read must not look like a paging read -- the shell replaces on it"
    )
    paged = await conversation_history(
        _Ctx(),
        Envelope(
            type="conversation.history",
            payload={"conversation_id": cid, "before_seq": 9},
        ),
    )
    assert paged.payload["before"] is True


def test_the_shell_prepends_on_a_paging_reply() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    store = (root / "shell" / "src" / "composables" / "useCompanion.ts").read_text(
        encoding="utf-8"
    )
    assert "const older = p.before === true;" in store
    assert "messages.value = older ? [...incoming, ...messages.value] : incoming;" in store
    assert "before_seq: oldestSeq" in store
    assert "const HISTORY_PAGE = 100;" in store
    pane = (root / "shell" / "src" / "components" / "ChatPane.vue").read_text(encoding="utf-8")
    assert 'data-testid="chat-older"' in pane
    assert 'v-if="loadOlder && !historyExhausted"' in pane