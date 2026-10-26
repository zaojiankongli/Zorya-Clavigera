"""每条 `derived:*` 规则都要有一句人话（P-243）。

P-242 让界面说出「她为什么想到这个」，但那张文案表是**手写的**：新增一条规则却忘了加文案，界面会
**静默退回**「她想到的」——人看到的是「她自己想到的」，而实际上是某条规则推出来的。

这一片把它双向钉住：

- producer 里出现的每一个 `derived:*`，文案表里**必须有**一句；
- 文案表里也不许留**已经没有规则再用**的条目（否则那句话永远不会出现，却让人以为还有那条规则）。
"""

from __future__ import annotations

import re
from pathlib import Path

from sora.ipc.handlers.life import CURIOSITY_REASONS

ROOT = Path(__file__).resolve().parents[1]
PRODUCER = ROOT / "core" / "src" / "sora" / "presence" / "curiosity_producer.py"
RULE = re.compile(r'"(derived:[a-z_]+)"')


def _rules() -> set[str]:
    return set(RULE.findall(PRODUCER.read_text(encoding="utf-8")))


def test_every_rule_has_words_a_person_can_read() -> None:
    missing = sorted(_rules() - set(CURIOSITY_REASONS))
    assert not missing, (
        "these producer rules can fire but the panel has no sentence for them, so the"
        f" question would read as \"she thought of it\": {missing}"
    )


def test_the_wording_list_has_no_stale_entries() -> None:
    stale = sorted(set(CURIOSITY_REASONS) - _rules())
    assert not stale, f"these sentences describe rules that no longer exist: {stale}"


def test_the_scan_sees_a_rule() -> None:
    assert RULE.findall('out.append((f"x", "derived:goal_paused"))') == ["derived:goal_paused"]
    assert RULE.findall("no rules here") == []


def test_the_two_known_rules_are_the_ones_documented() -> None:
    """A canary: if the producer grows a rule, this list changes with it."""

    assert _rules() == {"derived:goal_paused", "derived:ritual_missed"}