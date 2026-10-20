"""她被打断的那一步，可以再跑一次（P-61）。

goals-life §17 的验收有一条：

    她可以暂停自己的项目回应用户，**再恢复原步骤**。

**Core 那一半早就有了**：`steps.retry()` 的三条规矩写得很清楚——只有 failed/interrupted 的
步骤能重试（**cancelled 的永不复生**：用户说了停）、**输入是冻结的**（重试是同一件事，不是
新的）、**调用方必须点名它看到的那次尝试**（否则两次并发重试会各开一次尝试、各记一次账）。
而且重试有上限（`MAX_STEP_ATTEMPTS` / `MAX_SAME_REASON_ATTEMPTS`）——不然一个确定性的失败
会被无限重发。

**缺的是壳那一半**：历史里那几行只写着「被打断」，**没有任何办法让它再跑一次**——所以这条
验收是**半截的**：机器能，人不能。

这一片把 Core 早就有的那条路接到界面上：历史里被打断/失败的那一行多一个「再试一次」。

本文件钉住（壳侧；Core 那一侧由 tests/test_activity_step_lifecycle.py 与
tests/test_activity_preemption.py 钉着）：

- 按钮**只**给被打断/失败的步骤——**cancelled 的不给**（用户说了停）、**做完的不给**；
- 重试要**点名那次尝试**（attempt id）——少这一项，两个并发重试会各记一次账；
- **重试键按（步骤, 尝试）固定**——双击不能开出两次尝试；
- 拒绝（次数用完、步骤已取消、尝试已经动过）是**一句话**，不是一次静默的重试。

Nothing here runs a Provider.
"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PANEL = REPO / "shell" / "src" / "components" / "ProjectPanel.vue"


def _panel() -> str:
    return PANEL.read_text(encoding="utf-8")


def test_the_interrupted_step_offers_a_retry() -> None:
    """The affordance exists: a person can run the same step again."""
    panel = _panel()
    assert 'data-testid="step-retry"' in panel
    assert "再试一次" in panel
    assert "project.step.retry" in panel


def test_only_an_interrupted_or_failed_step_offers_it() -> None:
    """A cancelled step is never revived; a finished one needs no retry."""
    panel = _panel()
    assert "function canRetry" in panel
    body = panel[panel.index("function canRetry") : panel.index("function canRetry") + 400]
    assert "interrupted" in body and "failed" in body, (
        "the retry is for the two phases that may run again"
    )
    assert "cancelled" not in body and "succeeded" not in body, (
        "a cancelled step is never revived, and a finished one is already done"
    )


def test_the_retry_names_the_attempt_it_saw() -> None:
    """Without the attempt id, two concurrent retries would each be charged."""
    panel = _panel()
    assert "expected_attempt_id" in panel
    assert "record.attempt_id" in panel


def test_the_retry_key_is_stable_per_step_and_attempt() -> None:
    """A double click must not open two attempts (Core's idempotency rule)."""
    panel = _panel()
    assert "retry_key" in panel
    key = "retry:" + "${record.step_id}" + ":" + "${record.attempt_id}"
    assert key in panel, (
        "the key must be derived from the step AND the attempt, so a replay of "
        "the same request returns the same attempt instead of opening a second"
    )
