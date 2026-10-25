"""对话可以按原话找回（P-192）。

面板里原来只有 `memory.search`——**搜的是记忆条目**。想找「以前说过的那句话」的人没有办法，
只能自己翻对话。

这一片加一条读命令：

- **Core**：`ConversationStore.search_messages(query, limit)`——有界 `LIKE`，
  **转义 `%`/`_`**（用 `!` 作转义符，
  省掉反斜杠与 SQL 引号的纠缠），返回 `id / conversation_id / role / snippet / created_at`；
- **IPC**：`conversation.search {query}` → `conversation.search_state {query, hits}`；
- **壳**：设置面板里一块「找一句以前说过的话」，空答案说「没找到那句话。」而不是转圈。
"""

from __future__ import annotations

from sora.application.conversation import ConversationStore
from sora.ipc.handlers.conversation import HANDLERS, conversation_search
from sora.protocol.messages import CommandType, Envelope
from sora.store import apply_migrations, create_engine, dispose_engine


async def _store(tmp_path):
    engine = await create_engine(tmp_path / "conv.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    cid = await store.create_conversation()
    await store.insert_message(conversation_id=cid, role="user", content="阳台的薄荷该换盆了")
    await store.insert_message(conversation_id=cid, role="assistant", content="今天的进度是 100%")
    return store, cid, engine


async def test_a_phrase_can_be_found(tmp_path) -> None:
    store, _cid, engine = await _store(tmp_path)
    hits = await store.search_messages("换盆")
    assert len(hits) == 1
    assert hits[0]["role"] == "user"
    assert "换盆" in hits[0]["snippet"]
    assert await store.search_messages("没说过的话") == []
    await dispose_engine(engine)


async def test_wildcards_are_characters_not_patterns(tmp_path) -> None:
    store, _cid, engine = await _store(tmp_path)
    # A bare "%" must match only the line that literally contains one.
    hits = await store.search_messages("%")
    assert [hit["snippet"] for hit in hits] == ["今天的进度是 100%"]
    assert await store.search_messages("_") == [], (
        "an underscore must not act as a single-character wildcard"
    )
    await dispose_engine(engine)


async def test_an_empty_query_reads_nothing(tmp_path) -> None:
    store, _cid, engine = await _store(tmp_path)
    assert await store.search_messages("   ") == []
    await dispose_engine(engine)


async def test_the_command_is_declared_and_dispatched() -> None:
    assert CommandType.CONVERSATION_SEARCH.value == "conversation.search"
    assert HANDLERS[CommandType.CONVERSATION_SEARCH] is conversation_search


async def test_the_handler_answers_with_the_hits(tmp_path) -> None:
    store, _cid, engine = await _store(tmp_path)

    class _Ctx:
        conversations = store

    ok = await conversation_search(
        _Ctx(), Envelope(type="conversation.search", payload={"query": "薄荷"})
    )
    assert ok.type == "conversation.search_state"
    assert ok.payload["query"] == "薄荷"
    assert len(ok.payload["hits"]) == 1
    bad = await conversation_search(_Ctx(), Envelope(type="conversation.search", payload={}))
    assert bad.type == "error"
    assert bad.payload["code"] == "invalid_request"
    await dispose_engine(engine)


def test_the_panel_can_ask_for_a_line() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    panel = (root / "shell" / "src" / "components" / "SettingsPanel.vue").read_text(
        encoding="utf-8"
    )
    assert '"conversation.search"' in panel
    for hook in (
        'data-testid="chat-search"'
        'data-testid="chat-search-input"'
        'data-testid="chat-search-submit"'
        'data-testid="chat-search-hit"'
        'data-testid="chat-search-empty"'
    ):
        assert hook in panel, hook
    assert "没找到那句话。" in panel