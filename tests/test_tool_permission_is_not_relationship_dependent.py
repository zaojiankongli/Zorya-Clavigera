"""规格 §6：执行风险按动作与参数判断，关系亲密不能提升工具权限。"""

from __future__ import annotations

from pathlib import Path

from sora.capability.tools import _BUILTIN_SPECS, AUTO_TOOLS, RISKY_TOOLS

REPO = Path(__file__).resolve().parents[1]
TOOLS_SOURCE = REPO / "core" / "src" / "sora" / "capability" / "tools.py"


def test_tool_permissions_do_not_read_the_relationship() -> None:
    source = TOOLS_SOURCE.read_text(encoding="utf-8")
    for word in ("relationship", "trust", "stage", "familiar"):
        assert word not in source, (
            f"工具权限不该读关系状态，但 tools.py 里出现了 {word!r}"
        )


def test_the_approval_set_comes_from_the_spec_and_splits_cleanly() -> None:
    assert RISKY_TOOLS == frozenset(
        spec.name for spec in _BUILTIN_SPECS if spec.requires_approval
    )
    assert AUTO_TOOLS == frozenset(
        spec.name for spec in _BUILTIN_SPECS if not spec.requires_approval
    )
    assert RISKY_TOOLS.isdisjoint(AUTO_TOOLS)


def test_a_high_risk_tool_must_declare_approval() -> None:
    offenders = [
        spec.name
        for spec in _BUILTIN_SPECS
        if spec.risk == "high" and not spec.requires_approval
    ]
    assert not offenders, f"这些高风险工具没声明需要批准：{offenders}"
