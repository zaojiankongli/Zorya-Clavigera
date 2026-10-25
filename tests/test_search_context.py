"""搜索命中可以就地看上下文（P-194）。

P-192 让对话可以被搜到，但结果只有**一行摘要**：读到「阳台的薄荷该换盆了」却看不见它前后说了什么，
而「那句话是什么意思」几乎总取决于上下文。P-193 已经有了按 `seq` 取窗口的能力，
这一片把它接到搜索上。

这一片：

- **Core**：`search_messages` 的命中里加 `seq`（窗口读取要的游标）；
- **壳**：store 加 `loadAround(seq, size=7)`——`before_seq = seq + 1`
  （游标是**排他**的，+1 才包含命中那行），
  返回那几行但**不动**当前对话；设置面板的每条命中加「看上下文」，展开成一个小列表，**命中那行有标记**。
"""

from __future__ import annotations

from sora.application.conversation import ConversationStore
from sora.store import apply_migrations, create_engine, dispose_engine


async def _seeded(tmp_path):
    engine = await create_engine(tmp_path / "conv.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    cid = await store.create_conversation()
    for index, text in enumerate(["先说一句", "阳台的薄荷该换盆了", "好的，周末一起弄"]):
        await store.insert_message(
            conversation_id=cid,
            role="user" if index % 2 == 0 else "assistant",
            content=text,
            seq=index + 1,
        )
    return store, cid, engine


async def test_a_hit_carries_the_cursor_a_window_needs(tmp_path) -> None:
    store, _cid, engine = await _seeded(tmp_path)
    hits = await store.search_messages("换盆")
    assert len(hits) == 1
    assert hits[0]["seq"] == 2, "the panel asks for the window around this seq"
    await dispose_engine(engine)


async def test_the_window_ends_at_the_hit_and_includes_it(tmp_path) -> None:
    store, cid, engine = await _seeded(tmp_path)
    hits = await store.search_messages("换盆")
    window = await store.history(cid, limit=7, before_seq=hits[0]["seq"] + 1)
    assert [m.content for m in window] == ["先说一句", "阳台的薄荷该换盆了"]
    assert window[-1].seq == hits[0]["seq"], ("+1 must INCLUDE the hit: the cursor is exclusive")
    await dispose_engine(engine)


def test_the_panel_offers_the_context_in_place() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    panel = (root / "shell" / "src" / "components" / "SettingsPanel.vue").read_text(
        encoding="utf-8"
    )
    assert "async function showContext(" in panel
    assert 'data-testid="chat-search-context"' in panel
    assert 'data-testid="chat-search-context-lines"' in panel
    # The row hook is chosen by a ternary (`line.id === hit.id ? ... : ...`), so the
    # name is a string literal rather than a whole attribute.
    assert "'chat-search-context-hit'" in panel or '"chat-search-context-hit"' in panel
    store = (root / "shell" / "src" / "composables" / "useCompanion.ts").read_text(
        encoding="utf-8"
    )
    assert "async function loadAround(seq: number, size = 7)" in store
    assert "before_seq: seq + 1" in store