"""面板错误行不能再打出「Error: 」前缀：原因本身是那句话时用 errorSentence。"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "shell" / "src"

#: 本轮收口的文件；其余组件按同一形状逐个跟进。
SWEPT = (
    "App.vue",
    "components/OnboardingPanel.vue",
    "components/CoPresencePanel.vue",
    "components/VaultPanel.vue",
)


def test_no_panel_alert_prints_the_english_prefix() -> None:
    """`String(cause)` 对 Error 读出 "Error: 连接已断开"：面板错误行不许再这样打印。"""

    offenders: list[str] = []
    for relative in SWEPT:
        text = (SRC / relative).read_text(encoding="utf-8")
        for needle in ("String(cause)", "String(e)"):
            if needle in text:
                offenders.append(f"{relative}: {needle}")
    assert not offenders, offenders


def test_the_swept_files_use_the_shared_helper() -> None:
    """这些文件必须真的用了 errorSentence，而不是把调用换成别的字符串拼接。"""

    for relative in SWEPT:
        text = (SRC / relative).read_text(encoding="utf-8")
        assert "errorSentence" in text, relative
        assert 'from "../lib/userFacingError"' in text or 'from "./lib/userFacingError"' in text
