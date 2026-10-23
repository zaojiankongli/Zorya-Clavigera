"""屏幕在场：她的窗口连续可见了多久（P-134）。

标尺里 `presence.continuous_work` 挂在「你盯这个屏幕很久了」上 ✓，但引擎里**没有这个观测口**
✗——`presence.continuous_work` 一直是审计里记着「无信号、未接线」的那一条 ✓。

这一片只加**一个诚实的观测口** ✓：窗口**可见**的连续分钟数 ✓。它不是键盘/鼠标监听 ✗、
不是截图 ✗、不是「你在工作」的判断 ✗——只回答一个事实：**这个窗口已经连续可见多久** ✓。

纪律：

- **不落库** ✓：在场是**活的信号**，不是关于这个人的记录 ✗。Core 重启就忘掉 ✓，
  壳的下一次心跳会重新建立 ✓；
- **按窗口分开记** ✓（main / float ✓）：浮窗常驻桌面时，主窗隐藏不该把它清零 ✓，
  取所有窗口的最大值 ✓；
- **心跳停了就算不在** ✓：超过 `STALE_AFTER` 没有报告，那个窗口的连续时间不再计入 ✓
  （关窗 / 进程被杀都走这一条 ✓）。
"""

from __future__ import annotations

from datetime import datetime, timedelta

#: The windows the shell may report from. A closed set: an unknown name is a
#: caller bug, and the store answers False instead of growing a dict key.
WINDOWS: tuple[str, ...] = ("main", "float")

#: A heartbeat gap longer than this means the window is gone (closed, killed,
#: or suspended). Counting through the gap would be inventing presence.
STALE_AFTER = timedelta(minutes=5)


class ScreenPresenceStore:
    """Continuous visible time per window; live state, never a record."""

    def __init__(self) -> None:
        self._since: dict[str, datetime] = {}
        self._seen: dict[str, datetime] = {}

    def report(self, window: str, *, visible: bool, now: datetime) -> bool:
        """Record one heartbeat. False means the window name is not declared."""

        if window not in WINDOWS:
            return False
        if not visible:
            # Hidden or minimized: this window is not on screen any more, so
            # its continuous stretch ends here.
            self._since.pop(window, None)
            self._seen.pop(window, None)
            return True
        last = self._seen.get(window)
        if last is None or now - last > STALE_AFTER:
            # First report, or the heartbeat resumed after a gap: this is a
            # NEW stretch, not a continuation of the old one.
            self._since[window] = now
        self._seen[window] = now
        return True

    def continuous_minutes(self, now: datetime) -> int:
        """The longest currently-valid stretch, in whole minutes (0 = none)."""

        best = 0
        for window, since in self._since.items():
            seen = self._seen.get(window)
            if seen is None or now - seen > STALE_AFTER:
                continue
            best = max(best, int((now - since).total_seconds() // 60))
        return best

    def windows_seen(self, now: datetime) -> tuple[str, ...]:
        """Which windows are currently reporting (for diagnostics/tests)."""

        return tuple(
            window
            for window in WINDOWS
            if window in self._seen and now - self._seen[window] <= STALE_AFTER
        )