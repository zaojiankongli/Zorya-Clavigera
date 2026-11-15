"""规格 §5：界面描述她时用她自己的话，不出现档位、分数、闸门、冷却、预算、候选这类系统口吻。"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SHELL_SRC = REPO / "shell" / "src"

#: 会直接描述她的界面，只查模板里渲染出来的字。
COMPANION_SURFACES = (
    "components/ChatPane.vue",
    "components/CompanionLifeCard.vue",
    "components/RecentActivityCard.vue",
    "components/CoPresencePanel.vue",
    "components/GoalCard.vue",
    "components/AvatarStage.vue",
    "FloatApp.vue",
    "App.vue",
)

#: 规格 §5 点名的系统口吻。
SYSTEM_WORDS = ("档位", "分数", "闸门", "冷却", "预算", "候选")


def _template_of(relative: str) -> str:
    text = (SHELL_SRC / relative).read_text(encoding="utf-8")
    block = re.search(r"<template>([\s\S]*?)</template>", text)
    assert block is not None, f"{relative} 里找不到模板块"
    return block.group(1)


def test_every_surface_has_a_template_to_scan() -> None:
    # 没有模板的空切片会让下面的门禁变成真空断言。
    for relative in COMPANION_SURFACES:
        assert len(_template_of(relative)) > 100, f"{relative} 的模板小得像读错了"


def test_companion_facing_copy_has_no_system_vocabulary() -> None:
    offenders: dict[str, list[str]] = {}
    for relative in COMPANION_SURFACES:
        words = [word for word in SYSTEM_WORDS if word in _template_of(relative)]
        if words:
            offenders[relative] = words
    assert not offenders, f"这些界面用系统口吻描述她：{offenders}"
