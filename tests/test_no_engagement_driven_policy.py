"""价值政策 §10：不使用 DAU、会话时长或消息数量作为认知策略的优化目标。"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CORE = REPO / "core" / "src" / "sora"

#: 会出现在「把说得更多当成目标」里的字段名。
ENGAGEMENT_FIELDS = (
    "message_count",
    "messages_sent",
    "session_length",
    "dau",
    "daily_active",
    "retention_rate",
)


def _sources():
    for path in CORE.rglob("*.py"):
        relative = str(path.relative_to(CORE)).replace("\\", "/")
        if "evaluation" in relative:
            continue
        yield relative, path.read_text(encoding="utf-8")


def test_no_cognitive_policy_is_driven_by_an_engagement_counter() -> None:
    """计数器可以出现在读数里，但不能成为决定她说什么的输入。"""

    offenders: list[str] = []
    for relative, text in _sources():
        for field in ENGAGEMENT_FIELDS:
            # 只拦「读进来做判断」的形状：赋值给名字、作为参数传入决策函数。
            if re.search(rf"\b{field}\s*=\s*(?!0\b|False\b|\[\]|{{)", text):
                offenders.append(f"{relative}: {field} = ...")
    assert not offenders, f"这些位置把互动计数当成了决策输入：{offenders}"


def test_the_health_metric_names_live_in_the_policy_not_the_runtime() -> None:
    """§10 的健康指标是评测口径，不该有运行时实现替它算分。"""

    runtime_names = (
        "false_exclusivity_rate",
        "dependency_language_rate",
        "boundary_respect",
        "user_control_success",
    )
    found = [
        relative
        for relative, text in _sources()
        if any(name in text for name in runtime_names)
    ]
    assert not found, f"运行时里出现了评测指标的实现：{found}"
