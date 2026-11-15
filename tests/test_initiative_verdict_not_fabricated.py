# 裁定读不到时不许替 Core 编一条判决。
#
# 面板对每个提议渲染「暂不出现（她暂时不出现的原因）」。原先两个数据层在
# initiative.arbitrate 失败时写入 { allowed: false, reason: "state" }，于是
# 一次请求失败被显示成「暂不出现（时机还没到）」——这句判决 Core 从没下过。
# 现在读不到就抛，由各自的既有纪律处理（主窗保留上一次判定、不打扰对话；
# 管理端在面板上报「主动提议读取失败」）。
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPANION = ROOT / "shell" / "src" / "composables" / "useCompanion.ts"
ADMIN = ROOT / "shell" / "src" / "admin" / "useAdminInitiatives.ts"
PANEL = ROOT / "shell" / "src" / "components" / "InitiativesPanel.vue"
VERDICT_LIB = ROOT / "shell" / "src" / "lib" / "initiativeVerdict.ts"

FABRICATED = 'allowed: false, reason: "state"'


def test_neither_data_layer_invents_a_verdict_when_arbitration_fails() -> None:
    shared = VERDICT_LIB.read_text(encoding="utf-8")
    assert "initiative.arbitrate 的应答缺少裁定" in shared, (
        "裁定的字段校验只有一份实现，放在共享模块里"
    )
    for path in (COMPANION, ADMIN):
        source = path.read_text(encoding="utf-8")
        assert FABRICATED not in source, (
            f"{path.name} 在裁定读不到时又写了一条编造的判决"
        )
        assert "initiativeVerdictFrom(" in source, (
            f"{path.name} 必须经共享实现校验裁定；自己接受任意形状就无从判断"
        )


def test_the_panel_tells_an_unknown_verdict_apart_from_a_held_one() -> None:
    source = PANEL.read_text(encoding="utf-8")
    assert "'unknown'" in source, (
        "没有判定与判定为「不许」是两件事，面板的 data-state 要分开"
    )
