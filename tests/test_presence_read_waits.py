"""presence 的读要**等**心跳，而不是立刻读一次（P-169）。

全量 `perf_all` 里 `shell-float-e2e` 红过一次：

    Error: the float window never reported presence: []

而同一套门里它前后几轮都是绿的（4.1s / 6.7s；这次 3.5s）。根因**不是产品缺陷**：窗口在鉴权后
**异步**上报 presence，而断言是「布局检查完立刻读一次」——机器一忙，读发生在第一次上报落地之前。

同一个形状 `ui.e2e.mjs` 也有（主窗那一条），只是它更早读、更容易在心跳之前，所以一直没撞上。

修法：**轮询**到出现为止（15 秒上限），**断言不变**——超时仍按「没上报」失败。

本文件钉住：

- 两个旅程都**不再**用一次性的读；
- `waitForPresence` 拿**显式传入**的连接信息（它在 `try` 之外定义，闭包 `host/port/token` 会
  `ReferenceError` —— 第一次改就是这样挂的，真跑才发现）；
- 轮询**不是**「总会通过」：换成一个永不上报的窗口名，断言照样失败。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FLOAT = ROOT / "shell" / "e2e" / "float.e2e.mjs"
UI = ROOT / "shell" / "e2e" / "ui.e2e.mjs"


def test_the_float_journey_waits_for_the_heartbeat() -> None:
    src = FLOAT.read_text(encoding="utf-8")
    assert "async function waitForPresence(" in src
    assert 'await waitForPresence("float", 15000, { host, port, token })' in src
    assert 'if (!seen.includes("float")) {' in src, (
        "the assertion itself must survive the wait"
    )
    assert "connection.host" in src, (
        "the helper is defined outside the try block: pass the credentials in"
    )


def test_the_ui_journey_also_polls() -> None:
    src = UI.read_text(encoding="utf-8")
    assert "const deadline = Date.now() + 15000;" in src
    assert "presence.status" in src
    assert 'if (!seenWindows.includes("main")) {' in src


def test_a_single_immediate_read_is_gone() -> None:
    float_src = FLOAT.read_text(encoding="utf-8")
    # The old shape read once and then asserted; that is what raced the heartbeat.
    assert "const seen = await callCore(" not in float_src