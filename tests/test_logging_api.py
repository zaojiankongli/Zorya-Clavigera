"""栅栏：`logger.<级别>(...)` 不许带 stdlib 不认的关键字参数。

写这片的原因是两个真缺陷撞在一起：

1. `activity_execution.py` 的观察者兜底里用了没导入的 `logging`（ruff F821 抓到），
   那道"坏观察者不能拖垮已成事实"的守卫自己会抛 `NameError`；
2. 三处 `logger.warning("...", candidate=...)` / `logger.info("...", step=...)`
   把结构化字段当成关键字参数传给 stdlib——`Logger._log()` 只认
   `exc_info/stack_info/stacklevel/extra`，其余一律 `TypeError`。

第 2 类不会 lint 报错，而且只在**失败路径**上触发：成功的一切测试都看不见它。
本仓已经吃过一次"兜底路径自己坏了但全绿"的亏，所以这里按整类扫真源码，
而不是修完手边那三处就走。

正例对照（`test_the_scanner_is_not_vacuous`）是必需的：一个从不报警的扫描器
和没有扫描器无法区分。
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC_ROOT = Path(__file__).resolve().parents[1] / "core" / "src"

# stdlib `Logger` level methods accept no other keyword arguments.
_ALLOWED_KWARGS = frozenset({"exc_info", "stack_info", "stacklevel", "extra"})
_LEVEL_METHODS = frozenset(
    {"debug", "info", "warning", "error", "exception", "critical", "log"}
)


def _logger_call_receiver(func: ast.Attribute) -> str:
    """Render the object a level method is called on, e.g. `logger`, `self._log`."""

    node: ast.AST = func.value
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


def find_invalid_logger_kwargs(source: str) -> list[tuple[int, str]]:
    """Return (line, receiver) for every level call passing an unknown keyword."""

    problems: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr not in _LEVEL_METHODS:
            continue
        receiver = _logger_call_receiver(node.func)
        if "logger" not in receiver.lower():
            continue
        bad = [
            keyword.arg
            for keyword in node.keywords
            if keyword.arg is not None and keyword.arg not in _ALLOWED_KWARGS
        ]
        if bad:
            problems.append((node.lineno, f"{receiver}.{node.func.attr}({', '.join(bad)})"))
    return problems


def test_no_source_file_passes_unknown_kwargs_to_a_logger_call() -> None:
    offenders: list[str] = []
    for path in sorted(SRC_ROOT.rglob("*.py")):
        found = find_invalid_logger_kwargs(path.read_text(encoding="utf-8"))
        for line, detail in found:
            offenders.append(f"{path.relative_to(SRC_ROOT.parent)}:{line} {detail}")
    assert not offenders, (
        "logger calls that will raise TypeError on the failure path:\n"
        + "\n".join(offenders)
    )


def test_the_scanner_is_not_vacuous() -> None:
    """已知坏形态必须报警，否则这条栅栏只是装饰。"""

    bad = (
        "import logging\n"
        "logger = logging.getLogger(__name__)\n"
        'logger.warning("autonomous step failed", candidate="c1")\n'
        'logger.info("ok", step="s1", extra={"x": 1})\n'
    )
    found = find_invalid_logger_kwargs(bad)
    assert [detail for _line, detail in found] == [
        "logger.warning(candidate)",
        "logger.info(step)",
    ]
    # 合法形态不得报警（含 exc_info 与 extra 的正常使用）。
    good = (
        "import logging\n"
        "logger = logging.getLogger(__name__)\n"
        'logger.warning("fine", extra={"candidate_id": "c1"})\n'
        'logger.exception("also fine", exc_info=True)\n'
        "app.log.write(candidate='not a logger')\n"
    )
    assert find_invalid_logger_kwargs(good) == []
