"""规格 §5：生活数据用于解释与调试，主窗不把数值变成养成仪表盘。"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SHELL = REPO / "shell" / "src"

#: 直接描述她的界面。
COMPANION_SURFACES = (
    "components/CompanionLifeCard.vue",
    "components/RecentActivityCard.vue",
    "components/GoalCard.vue",
    "components/CoPresencePanel.vue",
)


def _template_of(relative: str) -> str:
    text = (SHELL / relative).read_text(encoding="utf-8")
    block = re.search(r"<template>([\s\S]*?)</template>", text)
    assert block is not None, f"{relative} 里找不到模板块"
    return block.group(1)


def test_the_companion_cards_do_not_render_raw_numbers() -> None:
    """主窗那几张卡片不把数值直接铺在界面上。"""

    offenders: dict[str, list[str]] = {}
    for relative in COMPANION_SURFACES:
        template = _template_of(relative)
        hits = [
            word
            for word in ("score", "level", "percent", "分数", "进度条")
            if word in template
        ]
        if hits:
            offenders[relative] = hits
    assert not offenders, f"这些界面把数值当成了展示主体：{offenders}"


def test_the_life_card_says_a_state_is_not_a_score() -> None:
    """卡片自己的注释写明「人的状态不是一个分数」。"""

    card = (SHELL / "components" / "CompanionLifeCard.vue").read_text(encoding="utf-8")
    assert "A person's state is not a score" in card


def test_the_diagnostic_numbers_live_in_the_admin_shell() -> None:
    """数值留在管理页：预算与用量在自主面板里读得到。"""

    panel = (SHELL / "components" / "AutonomyPanel.vue").read_text(encoding="utf-8")
    for word in ("request_count", "input_tokens", "output_tokens", "budget"):
        assert word in panel, f"管理页少了数值读数：{word}"
