"""被打断的一步，也要有一句「不用做了」（P-147）。

重试入口（P-61）回答「再试一次」✓，但没有另一个选项 ✗：`project.step.cancel` 一直在协议里 ✓、
Core 里带规则 ✓（「被取消的一步永不复活」✓），**壳里没有调用者** ✗。于是那行记录只会在眼前
挂着，人既不能让它重做，也不能说「这件事先放下」✗。

这一片只补一个**两步**入口 ✓（取消不复活 ✓，所以不是开关 ✓）：

- `step-cancel`「不用做了」→ 变成 `step-cancel-confirm`「确认不用做了？」→ 才发命令 ✓；
- 命令名是 `project.step.cancel` ✓（由 `test_shell_command_names` 再校验一层 ✓）；
- 成功后的句子**说明产物还在** ✓（取消不是删除 ✓，Core 的 `cancel` docstring 写着 ✓）；
- 失败（例如这一步其实已经成功了 ✓）照原样显示 Core 的句子 ✓，不重试、不静默 ✗。

本文件钉住：

- 面板有两个 testid ✓ 且发的是声明的命令 ✓；
- 两步结构 ✓（第一次点击只进入确认 ✓）；
- 真浏览器旅程里，被中断的步骤那一行**同时**有「再试一次」与「不用做了」✓。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / "shell" / "src" / "components" / "ProjectPanel.vue"
JOURNEY = ROOT / "shell" / "e2e" / "inner-space.e2e.mjs"


def test_the_panel_offers_cancel_next_to_retry() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    assert 'data-testid="step-cancel"' in panel
    assert 'data-testid="step-cancel-confirm"' in panel
    assert '"project.step.cancel"' in panel
    assert "cancelStep(record)" in panel


def test_cancelling_takes_two_clicks() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    assert '@click="cancellingStepId = record.step_id"' in panel, (
        "the first click must only ask -- a cancelled step is never revived"
    )
    assert "产物会留着" in panel, (
        "cancel is not deletion; the sentence has to say so"
    )


def test_the_journey_sees_both_entrances_on_one_row() -> None:
    journey = JOURNEY.read_text(encoding="utf-8")
    assert 'getByTestId("step-cancel")' in journey
    assert 'getByTestId("step-retry")' in journey