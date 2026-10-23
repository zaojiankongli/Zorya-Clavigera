"""浮窗也有她的状态行（P-133）。

P-131 让「她正在忙」有一句话可说 ✓，可那句话挂在**主窗**的对话标题里 ✓；浮窗（桌面陪伴，
380x600 的那个窗）**只有一个聊天面板，没有标题** ✗——于是同一个状态在最需要它的那个窗口
**看不见** ✗。

这一片：`ChatPane` 收一个可选的 `statusLine` ✓，在**输入框上方**渲染成一行灰字 ✓
（`data-testid="chat-status"` ✓、`role="status"` ✓）；`FloatApp` 把 `awayLine || typingLine`
传进去 ✓。**不是消息** ✓：不进日志 ✓、刷新后不会留在历史里 ✓；没有内容时不渲染 ✓。

本文件钉住：

- `ChatPane` 声明了 `statusLine` 并在 composer 上方渲染 ✓；
- `FloatApp` 真的把 `awayLine || typingLine` 传给它 ✓；
- 空字符串/未传 = 什么都不显示 ✓（主窗不受影响 ✓）。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell" / "src"


def _read(relative: str) -> str:
    return (SHELL / relative).read_text(encoding="utf-8")


def test_chat_pane_declares_and_renders_the_status_line() -> None:
    pane = _read("components/ChatPane.vue")
    assert "statusLine?: string" in pane, "the pane has no status hook for the float"
    assert 'data-testid="chat-status"' in pane
    assert "{{ statusLine }}" in pane
    # Above the composer, not inside the log: a status line is not a message.
    status_at = pane.index('data-testid="chat-status"')
    composer_at = pane.index('class="composer"')
    assert status_at < composer_at


def test_the_float_window_passes_her_own_words_through() -> None:
    float_app = _read("FloatApp.vue")
    assert "typingLine, awayLine" in float_app, "the float does not read her status words"
    assert "awayLine.value || typingLine.value" in float_app
    assert ':status-line="statusLine"' in float_app


def test_an_empty_status_renders_nothing() -> None:
    pane = _read("components/ChatPane.vue")
    assert 'v-if="statusLine"' in pane, "an empty status would leave an empty line"