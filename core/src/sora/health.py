# 健康看板（DeepSeek Harness Super-agent 借题）。
#
# Super-agent 的 HealthBoard：每个部件认领一个条目，连续三次失败才报错，
# 健康的部分不占空间。Sora 的诊断面此前只有零散的 db_ok / providers，
# 没有「哪个后台部件在连续失败」的聚合读数——一个静默失败的泵看起来和
# 健康的一模一样。
#
# 纪律：
# - 只有连续失败达到阈值才进入 failing；一两次抖动是 degraded，只是记录。
# - 任一次成功清零连续计数（部件恢复即健康）。
# - 健康部件不进 parts 字典，只给计数（健康不占空间）。

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

#: 预先注册的部件名；未声明的名字是调用方 bug，就地拒绝。
PARTS: tuple[str, ...] = ("runtime", "gateway", "indexing", "voice", "models", "steps", "vision")
#: 连续失败达到这个数才上报为 failing。
FAILURES_BEFORE_FAILING = 3

STATE_OK = "ok"
STATE_DEGRADED = "degraded"
STATE_FAILING = "failing"


@dataclass(slots=True)
class PartHealth:
    consecutive_failures: int = 0
    last_error: str | None = None
    last_error_at: str | None = None


class HealthBoard:
    """每个部件一条健康记录；只投影非健康部分。

    上报方法只在事件循环内的同步代码里调用（当前全部调用点：life pump、
    网关投递、语音/索引/模型路径）；`_parts` 没有加锁，若未来某个部件改到
    线程里上报，先给它加锁再动。
    """

    def __init__(self, *, now: Callable[[], datetime] | None = None) -> None:
        self._now = now or (lambda: datetime.now().astimezone())
        self._parts: dict[str, PartHealth] = {}

    def _check(self, part: str) -> None:
        if part not in PARTS:
            raise ValueError(f"unknown health part: {part}")

    def report_failure(self, part: str, error: str) -> None:
        self._check(part)
        entry = self._parts.setdefault(part, PartHealth())
        entry.consecutive_failures += 1
        entry.last_error = str(error)[:500]
        entry.last_error_at = self._now().isoformat()

    def report_ok(self, part: str) -> None:
        self._check(part)
        entry = self._parts.setdefault(part, PartHealth())
        entry.consecutive_failures = 0
        # 恢复即清错：不然部件恢复后再失败一次，degraded 行会沿用上一轮
        # （可能很久之前、根因不同）的错误文本，误导诊断。
        entry.last_error = None
        entry.last_error_at = None

    def state_of(self, part: str) -> str:
        self._check(part)
        entry = self._parts.get(part)
        if entry is None or entry.consecutive_failures == 0:
            return STATE_OK
        if entry.consecutive_failures >= FAILURES_BEFORE_FAILING:
            return STATE_FAILING
        return STATE_DEGRADED

    def snapshot(self) -> dict[str, Any]:
        """非健康部件逐条列出；健康部件只计数（健康不占空间）。"""

        failing: dict[str, dict[str, Any]] = {}
        degraded: dict[str, dict[str, Any]] = {}
        healthy: list[str] = []
        for part in PARTS:
            # 只读一次 `_parts`，状态与计数从同一条记录推出来：先问 state_of
            # 再单独取 entry，中间那段隐式不变量要靠「没人并发改」撑着。
            entry = self._parts.get(part)
            if entry is None or entry.consecutive_failures == 0:
                healthy.append(part)
                continue
            failing_now = entry.consecutive_failures >= FAILURES_BEFORE_FAILING
            row = {
                "consecutive_failures": entry.consecutive_failures,
                "last_error": entry.last_error,
                "last_error_at": entry.last_error_at,
            }
            if failing_now:
                failing[part] = row
            else:
                degraded[part] = row
        return {"failing": failing, "degraded": degraded, "healthy": healthy}