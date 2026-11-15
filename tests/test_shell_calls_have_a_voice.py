"""界面上每一处跟 Core 说话的地方，失败都要有说法。"""

from __future__ import annotations

import re
from pathlib import Path

SHELL = Path(__file__).resolve().parents[1] / "shell" / "src"
_CALL = re.compile(r"\b(invoke|send)\(")


def _callers():
    """跟 Core 说话的模块：发起调用或发消息的那些。"""

    for path in sorted(list(SHELL.rglob("*.vue")) + list(SHELL.rglob("*.ts"))):
        source = path.read_text(encoding="utf-8")
        if _CALL.search(source):
            yield path, source


def test_every_caller_handles_a_failure() -> None:
    """发起调用却没有任何 catch 的模块会红：失败会静静消失。"""

    silent = [
        str(path.relative_to(SHELL)) for path, source in _callers() if "catch" not in source
    ]
    assert not silent, f"这些模块发起了调用但没有 catch：{silent}"


def test_every_panel_renders_a_failure() -> None:
    """面板要把失败画出来：有 alert 角色或一个 error 钩子。"""

    voiceless: list[str] = []
    for path, source in _callers():
        if path.suffix != ".vue":
            continue
        renders_alert = 'role="alert"' in source or "role='alert'" in source
        renders_hook = re.search(r'data-testid="[a-z-]*error', source) is not None
        if not (renders_alert or renders_hook):
            voiceless.append(str(path.relative_to(SHELL)))
    assert not voiceless, f"这些面板没有把失败画出来：{voiceless}"


def test_every_composable_turns_a_failure_into_a_sentence_or_rethrows() -> None:
    """.ts 里的失败要么翻成中文句子、要么抛出去，不许就地吃掉。"""

    swallowed: list[str] = []
    for path, source in _callers():
        if path.suffix != ".ts":
            continue
        ok = (
            "errorSentence(" in source
            or "error.value" in source
            or re.search(r"\bthrow\b", source) is not None
        )
        if not ok:
            swallowed.append(str(path.relative_to(SHELL)))
    assert not swallowed, f"这些模块把失败就地吃掉了：{swallowed}"


def test_the_scan_sees_the_places_it_claims_to() -> None:
    """先确认扫到了东西：这份清单不能空转。"""

    callers = list(_callers())
    assert len(callers) >= 8, f"只扫到 {len(callers)} 处调用方"
    panels = [p for p, _ in callers if p.suffix == ".vue"]
    assert len(panels) >= 5, f"只扫到 {len(panels)} 个面板"
