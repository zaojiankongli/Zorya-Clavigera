"""手机上，那些卡不再挤着聊天（P-81）。

temporal-rituals 的那些「一起的东西」（近况 ✓、她的日常 ✓、她的私处 ✓、她在忙什么 ✓、你们的梗 ✓、
共同经历 ✓、共同仪式 ✓）**都挂在聊天上面** ✓。

这一片之前**在手机上把聊天挤没了** ✓：P-73 给聊天保住了 300px ✓，可那些卡只剩**一条 54px 的窄缝**
✓——**一行都看不全** ✓。而**聊天本身**（844px 的屏上只有 300px ✓）也**小得可怜** ✓。

这一片：

- **手机上那些卡不再占聊天的位置** ✓：它们**退出布局** ✓（绝对定位 ✓），聊天**整块都是自己的** ✓
  （354px ✓）；
- **要的时候一个手势就能叫出来** ✓：一个**展开／收起** ✓（纯 CSS ✓，不用写状态 ✓），叫出来的时候
  它们**浮在聊天上面** ✓（不是把聊天挤小 ✓），**输入区不会跑掉** ✓。
- **桌面上一点没变** ✓：那些卡**照旧**在聊天上面 ✓（标签在桌面上是隐藏的 ✓）。

本文件钉住：

- **有一个展开／收起** ✓（标签 ✓ + 那个勾选框 ✓）；
- **手机上默认收着** ✓（`.chat-cards` 在手机上是 `display: none` ✓，勾上才 `display: block` ✓）；
- **手机上那些卡退出布局** ✓（绝对定位 ✓）——**所以它们不再吃聊天的地方** ✓；
- **桌面上照旧** ✓（标签 `display: none` ✓，卡是 `display: block` ✓）。

Nothing here runs a Provider.
"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
APP = REPO / "shell" / "src" / "App.vue"


def _app() -> str:
    return APP.read_text(encoding="utf-8")


def test_there_is_a_disclosure() -> None:
    """On a phone the chat is the point; the cards get one tap away."""
    app = _app()
    assert "shared-things-toggle" in app, "the checkbox that opens them"
    assert "shared-things-label" in app, "the label that is the button"
    assert "你们的事" in app, "and it says what it opens"


def test_on_a_phone_they_step_out_of_the_layout() -> None:
    """Otherwise they take the chat's room -- that was the whole bug."""
    app = _app()
    mobile = app.split("@media (max-width: 700px)")[-1]
    assert ".chat-cards { position: absolute;" in mobile, (
        "out of the flow, so the chat keeps its room"
    )
    assert "display: none" in mobile, "and closed until asked for"
    assert ".shared-things-toggle:checked ~ .chat-cards { display: block; }" in mobile, (
        "one tap opens them"
    )
    # Four tracks: the heading, the disclosure label, the chat, the footer.
    # The cards are absolutely positioned, so they take no track -- but the
    # label does, and a missing track would push the composer down again.
    assert "grid-template-rows: auto auto minmax(300px, 1fr) auto;" in mobile


def test_on_a_desktop_nothing_changed() -> None:
    """The cards stay where they were; only the phone got a disclosure."""
    app = _app()
    base = app.split("@media (max-width: 700px)")[0]
    assert ".shared-things-label { display: none; }" in base, (
        "no disclosure button on a desktop"
    )
    assert ".chat-cards { min-height: 0; overflow-y: auto;" in base, (
        "the cards are still a strip above the chat"
    )
