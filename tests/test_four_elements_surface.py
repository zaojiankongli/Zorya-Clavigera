"""四要素在界面上也"看得见"（P-126 / 审计 G-11）。

P-125 把四要素放进了消息行 ✓，但界面只显示"她先开口：原因" ✗——剩下的三个
（相关事件 / 有效期 / 想达成什么）**没有任何人能看到** ✗。这一片给它们一个
**不吵**的出口：**气泡下那一行仍然只有一句原因** ✓，**完整四要素进 tooltip** ✓
（鼠标停上去才出现 ✓）。

本文件钉住壳的接线（Core 的存储由 P-125 的测试负责）：

- 消息类型带三个字段 ✓；
- 气泡只显示原因，而 tooltip 带"她想的是 / 相关事件 / 有效期" ✓；
- **真浏览器旅程**里有一条主动消息、带着四要素、且 tooltip 真的渲染 ✓。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def test_the_message_type_carries_the_other_three_elements() -> None:
    companion = _read("shell/src/composables/useCompanion.ts")
    for field in (
        "initiative_relates_to",
        "initiative_expires_at",
        "initiative_wanted_outcome",
    ):
        assert f"{field}?:" in companion, field


def test_the_bubble_shows_one_line_and_the_tooltip_shows_the_four() -> None:
    """**一句原因在页面上，其余三个在 tooltip 里**——不把聊天变成面板。"""

    pane = _read("shell/src/components/ChatPane.vue")
    # Inline: still exactly the reason line (P-114) ...
    assert 'data-testid="chat-initiative-reason"' in pane
    assert "她先开口：{{ row.message.initiative_reason }}" in pane
    # ... and the four elements build the tooltip.
    assert "function whyTitle(message: ChatMessage): string" in pane
    assert ':title="whyTitle(row.message)"' in pane
    for label in ("她想的是", "相关事件", "有效期到"):
        assert label in pane, label


def test_the_browser_journey_checks_a_real_proactive_line() -> None:
    journey = (ROOT / "shell/e2e/ui.e2e.mjs").read_text(encoding="utf-8")
    assert "initiative_wanted_outcome" in journey
    assert "initiative_expires_at" in journey
    assert "chat-initiative-reason" in journey
    assert "她想的是" in journey
