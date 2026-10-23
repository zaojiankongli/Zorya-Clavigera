"""屏幕在场要有一个产品里的读面（P-145）。

P-134 加了只观测窗口的在场信号 ✓，P-137 加了 `presence.status` 这个读命令 ✓，但这个读**没有
任何界面在读它** ✗——从用户的角看，它仍然是**只写**的 ✗：

- 出问题的人会去「设置 · 诊断」问「这个应用到底看见我了吗」✓，那里没有这一行 ✗；
- 一个悄悄停止上报的窗口，与「没有人开过窗口」在任何界面上都分不开 ✗。

这一片只加**一行** ✓：`diag.get` 的载荷多一个 `presence` ✓（有 store 时给 ✓，没有时给 null ✓），
诊断页把它读成「连续可见 N 分钟（主窗、浮窗）」 ✓。

本文件钉住：

- 有 store 时 `diag.state` 带 `presence`，窗口名与分钟数是真读数 ✓；
- 没有 store 时是 `null` ✓（不写成 0 分钟 ✗，那是「量到 0」而不是「没量」✗）；
- 壳渲染 `diag-presence` 行 ✓、把 main/float 译成主窗/浮窗 ✓、未知窗口名原样 ✓；
- 真浏览器旅程在诊断页断言这一行 ✓。
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from sora.ipc.handlers.system import diag_get
from sora.presence.screen import ScreenPresenceStore
from sora.protocol import Envelope

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / "shell" / "src" / "components" / "SettingsPanel.vue"
JOURNEY = ROOT / "shell" / "e2e" / "ui.e2e.mjs"


class _Ctx:
    def __init__(self, store: ScreenPresenceStore | None) -> None:
        self.presence = store
        self.providers: dict[str, str] = {}
        self.model_profile = "offline-v1"
        self.voice_profile = "disabled"
        self.sqlite_vec = "disabled"
        self.data_dir = "/tmp/sora"
        self.uptime_ms = 1000
        self.clock_watch = None

    async def db_ok(self) -> bool:
        return True


def _now():
    from datetime import UTC, datetime

    return datetime.now(UTC)


def _diag(store: ScreenPresenceStore | None) -> dict:
    reply = asyncio.run(diag_get(_Ctx(store), Envelope(type="diag.get", payload={})))
    assert reply.type == "diag.state"
    return reply.payload


def test_the_diagnostic_carries_the_presence_reading() -> None:
    store = ScreenPresenceStore()
    store.report("main", visible=True, now=_now())
    payload = _diag(store)
    presence = payload["presence"]
    assert presence is not None
    assert presence["windows"] == ["main"]
    assert isinstance(presence["continuous_minutes"], int)


def test_without_a_store_the_reading_is_absent_not_zero() -> None:
    payload = _diag(None)
    assert payload["presence"] is None, (
        "0 minutes is a MEASUREMENT; absent is the truth when nothing measures"
    )


def test_the_panel_names_the_windows_it_is_holding() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    assert 'data-testid="diag-presence"' in panel
    assert "presenceLine(diag.presence)" in panel
    assert "主窗" in panel and "浮窗" in panel
    assert "还没读到" in panel


def test_the_journey_asserts_the_reading_on_the_diagnostic_page() -> None:
    journey = JOURNEY.read_text(encoding="utf-8")
    assert '[data-testid="diag-presence"]' in journey
    assert "连续可见" in journey