"""面板错误行不能再打出「Error: 」前缀：原因本身是那句话时用 errorSentence。"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "shell" / "src"


def _scanned() -> list[Path]:
    """全部组件与主窗入口；服务层（probe/useOmniCall 等）不在这一轮的范围。"""

    return sorted((SRC / "components").glob("*.vue")) + [SRC / "App.vue"]


def test_no_panel_alert_prints_the_english_prefix() -> None:
    """`String(cause)` 对 Error 读出 "Error: 连接已断开"：面板错误行不许再这样打印。"""

    offenders: list[str] = []
    for path in _scanned():
        text = path.read_text(encoding="utf-8")
        for needle in ("String(cause)", "String(e)"):
            if needle in text:
                offenders.append(f"{path.name}: {needle}")
    assert not offenders, offenders


def test_the_alert_files_use_the_shared_helper() -> None:
    """有错误位的组件必须真的用了 errorSentence，而不是把调用换成别的字符串拼接。"""

    missing: list[str] = []
    for path in _scanned():
        text = path.read_text(encoding="utf-8")
        if "Error" not in text and "error" not in text:
            continue
        # 两个共享形状都行：原因本身就是那句话用 errorSentence，另有上下文句时用
        # describeTechnicalFailure；它们都不会打出英文前缀。
        if "errorSentence" in text or "describeTechnicalFailure" in text:
            continue
        # 只把捕获到 cause/e 并写进某个 error ref 的组件算进来。
        if "catch (cause)" in text or "catch (e)" in text:
            missing.append(path.name)
    assert not missing, f"这些组件捕获了失败却没有用共享句子：{missing}"
