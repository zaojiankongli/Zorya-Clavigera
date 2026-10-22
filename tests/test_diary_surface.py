"""The diary surface really exists in the shell (P-111 / audit G-09).

Core shipped the diary first (P-110: table, writer, `diary.today` / `diary.recent`,
`diary.state`). This slice adds the main-window surface. A card that is imported
but never rendered, or a component that renders invented prose, would pass every
Core test and still be a fiction -- so this file pins the wiring at the source
level, the same way test_chat_qq_style_bubble pins the typing indicator.

It also pins the honest EMPTY state: an empty day is not a spinner and not a
made-up page; the card says she has not written.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell" / "src"


def _read(relative: str) -> str:
    return (SHELL / relative).read_text(encoding="utf-8")


def test_the_diary_card_is_rendered_in_the_chat_column() -> None:
    """**卡片真的挂上了**：导入 + 在聊天列里渲染，不是只写了个组件。"""

    app = _read("App.vue")
    assert 'from "./components/DiaryCard.vue"' in app
    assert "<DiaryCard" in app
    assert ':entries="diaryEntries"' in app
    assert ':today="diaryToday"' in app
    assert ':refresh="refreshDiary"' in app
    # It belongs with the other surfaces above the chat, not in settings.
    cards = app.index('id="shared-things"')
    assert app.index("<DiaryCard") > cards


def test_the_card_renders_the_entry_as_stored() -> None:
    """**照存储渲染**：正文、头部四个标签、锚点；没有自己编的一句话。"""

    card = _read("components/DiaryCard.vue")
    assert 'data-testid="diary-card"' in card
    assert "today.content" in card
    assert "today.stage" in card and "today.mood" in card and "today.activity" in card
    assert "today.anchors" in card
    # The earlier pages are the same stored rows, not a summary the shell made up.
    assert "item.content" in card


def test_an_empty_day_is_said_not_loaded() -> None:
    """**空日说清楚**：不是 spinner、不是假页面——「她还没写过」。"""

    card = _read("components/DiaryCard.vue")
    assert 'data-testid="diary-empty"' in card
    assert "还没写" in card
    # No fabricated fallback prose anywhere near the empty state.
    for invented in ("今天很开心", "她今天很开心", "（离线模式）"):
        assert invented not in card


def test_the_companion_commands_and_event_are_wired() -> None:
    """**读面接上**：两条命令 + `diary.state` 广播（只认广播，不认自己的应答）。"""

    companion = _read("composables/useCompanion.ts")
    assert 'request("diary.today"' in companion
    assert 'request("diary.recent"' in companion
    assert 'reply.type === "diary.state" && !reply.reply_to' in companion
    assert "void refreshDiary();" in companion


def test_the_browser_journey_checks_the_real_surface() -> None:
    """**e2e 真的走一遍**：真 Core 上两条命令都是空，卡片说「还没写过」。"""

    journey = (ROOT / "shell" / "e2e" / "ui.e2e.mjs").read_text(encoding="utf-8")
    assert '"diary.today"' in journey
    assert '"diary.recent"' in journey
    assert 'data-testid="diary-empty"' in journey
    assert "还没写" in journey
