"""可以开一段新对话（P-197）。

`ConversationStore.create_conversation` 一直都在，但**壳从来没有调用过**：
一个人没有办法开始新的一段，
所有说过的话都挤在同一条时间线里——「看更早的」（P-193）有一半就是为这件事存在的。

这一片：

- **IPC**：新命令 `conversation.new {title?}` → `conversation.new_state {conversation_id, title}`；
- **壳**：store 的 `startNewConversation()` 把 `conversationId` 换成新的一段、清空面板；
  面板上多一个「新对话」；
- **旧的那一段不会被删**：搜索仍然找得到（P-192 的读面按 `conversation_id` 不筛）。
"""

from __future__ import annotations

from sora.application.conversation import ConversationStore
from sora.ipc.handlers.conversation import HANDLERS, conversation_new
from sora.protocol.messages import CommandType, Envelope
from sora.store import apply_migrations, create_engine, dispose_engine


async def _store(tmp_path):
    engine = await create_engine(tmp_path / "conv.db")
    await apply_migrations(engine)
    return ConversationStore(engine), engine


async def test_the_command_is_declared_and_dispatched() -> None:
    assert CommandType.CONVERSATION_NEW.value == "conversation.new"
    assert HANDLERS[CommandType.CONVERSATION_NEW] is conversation_new


async def test_a_new_conversation_is_created_and_named(tmp_path) -> None:
    store, engine = await _store(tmp_path)

    class _Ctx:
        conversations = store

    reply = await conversation_new(
        _Ctx(), Envelope(type="conversation.new", payload={"title": "换盆这件事"})
    )
    assert reply.type == "conversation.new_state"
    cid = reply.payload["conversation_id"]
    assert cid
    assert reply.payload["title"] == "换盆这件事"
    listed = await store.list_conversations()
    assert any(row["id"] == cid for row in listed), (
        "the new conversation must be the one rows will land in"
    )
    await dispose_engine(engine)


async def test_the_old_conversation_is_still_searchable(tmp_path) -> None:
    store, engine = await _store(tmp_path)
    old = await store.create_conversation(title="旧的")
    await store.insert_message(conversation_id=old, role="user", content="阳台的薄荷该换盆了")

    class _Ctx:
        conversations = store

    await conversation_new(_Ctx(), Envelope(type="conversation.new", payload={}))
    hits = await store.search_messages("换盆")
    assert [hit["conversation_id"] for hit in hits] == [old], (
        "starting a new thread must not hide what was said in the old one"
    )
    await dispose_engine(engine)


def test_the_panel_has_the_entrance() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    pane = (root / "shell" / "src" / "components" / "ChatPane.vue").read_text(encoding="utf-8")
    assert 'data-testid="chat-new"' in pane
    store = (root / "shell" / "src" / "composables" / "useCompanion.ts").read_text(
        encoding="utf-8"
    )
    assert "async function startNewConversation()" in store
    assert 'send("conversation.new", {}, ["conversation.new_state"])' in store