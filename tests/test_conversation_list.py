"""旧的对话可以回去（P-198）。

P-197 让「开一段新对话」成为可能，但那之后**回不到旧的那一段**：
`list_conversations` 在 store 里躺了很久，
没有任何调用者。能开不能回，等于把历史锁进抽屉。

这一片：

- **IPC**：`conversation.list {limit?}` → `conversation.list_state {conversations}`
  （`bounded_int` 守上限）；
- **壳**：store 的 `conversations` + `refreshConversations()` + `switchConversation(id)`
  ——**普通**历史读取（不带 `before`）会**替换**面板，这正是切换语义；
  （不带 `before`）会**替换**面板，这正是切换语义；
- **面板**：多于一段时出现一个下拉（标题 + 更新时间），选中即切换。
"""

from __future__ import annotations

from sora.application.conversation import ConversationStore
from sora.ipc.handlers.conversation import HANDLERS, conversation_list
from sora.protocol.messages import CommandType, Envelope
from sora.store import apply_migrations, create_engine, dispose_engine


async def test_the_command_is_declared_and_dispatched() -> None:
    assert CommandType.CONVERSATION_LIST.value == "conversation.list"
    assert HANDLERS[CommandType.CONVERSATION_LIST] is conversation_list


async def test_the_list_comes_back_newest_first(tmp_path) -> None:
    engine = await create_engine(tmp_path / "conv.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    first = await store.create_conversation(title="第一段")
    second = await store.create_conversation(title="第二段")
    await store.touch_conversation(first)

    class _Ctx:
        conversations = store

    reply = await conversation_list(_Ctx(), Envelope(type="conversation.list", payload={}))
    assert reply.type == "conversation.list_state"
    ids = [row["id"] for row in reply.payload["conversations"]]
    assert ids == [first, second], (
        "the thread that moved last is the one at the top; the person resumes there"
    )
    await dispose_engine(engine)


async def test_a_switched_conversation_reads_its_own_rows(tmp_path) -> None:
    engine = await create_engine(tmp_path / "conv.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    old = await store.create_conversation(title="旧的")
    new = await store.create_conversation(title="新的")
    await store.insert_message(conversation_id=old, role="user", content="旧的那段说的话")
    await store.insert_message(conversation_id=new, role="user", content="新的那段说的话")

    page = await store.history(old, limit=10)
    assert [m.content for m in page] == ["旧的那段说的话"], (
        "a plain history read is what switching uses: it must show only that thread"
    )
    await dispose_engine(engine)


def test_the_pane_offers_the_list_only_when_there_is_more_than_one() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    pane = (root / "shell" / "src" / "components" / "ChatPane.vue").read_text(encoding="utf-8")
    assert 'data-testid="chat-thread"' in pane
    assert "conversations.length > 1" in pane, (
        "one thread is not a choice -- the control appears only when going back is possible"
    )
    store = (root / "shell" / "src" / "composables" / "useCompanion.ts").read_text(
        encoding="utf-8"
    )
    assert "async function switchConversation(id: string)" in store
    assert "async function switchConversation" in store
    assert "conversation.history" in store and "conversation_id: id" in store