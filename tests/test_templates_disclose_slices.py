"""任何在模板里切片渲染的列表，都必须说明自己在切片（P-189）。

P-157/P-158 处理的是「说了自己在截断」的列表；P-187/P-188 处理的是「余数按什么算」。这一片补第三类：
**悄悄截断、连数都不说**。

最明显的一处是生活卡的「她此刻」行（`life-needs`）：
`significantLines.slice(0, 2)`——有六条时只显示两条，
**读者以为那就是全部**。这是同一条纪律最安静的违反方式：它连一句假话都没说，只是不说。

这一片：

- 那一行改成「只显两条 + 还有 N 条 + 收起」，阈值与被切的数组**同源**；
- 新增门：**模板里任何 `v-for` 的 `slice(0, N)` 都必须有披露**——要么是同元素里的「还有/等 N」按钮，
  要么是 `showAllX ? ... : ...slice(...)` 那种「能展开」的写法；两者都没有 → 红。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPONENTS = ROOT / "shell" / "src" / "components"
NEWLINE = chr(10)

#: v-for expressions that slice without a disclosure or an expand toggle. Each entry is
#: a deliberate exception with a reason.
ALLOWED = {
    # A menu, not a list: the mobile nav renders every entry either way.
    "AppNavigation.vue": "the mobile menu renders all of its entries",
    # Reverse without a cap: nothing is hidden.
    "ProjectPanel.vue": "slice().reverse() reorders, it does not truncate",
}


def _slice_for_elements(text: str) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for match in re.finditer(r'v-for="[^"]*slice\([^"]*\)[^"]*"', text):
        if "reverse()" in match.group(0):
            continue
        line = text[: match.start()].count(NEWLINE) + 1
        out.append((line, match.group(0)))
    return out


def _has_disclosure(text: str, match_start: int) -> bool:
    # The element that renders the slice, plus the next ~40 lines, is one block. A
    # toggle (showAllX ? ... : ...slice) or a count button must live there.
    window = text[match_start : match_start + 2400]
    return ("? " in window and "slice(" in window) or ("还有 {{" in window) or ("等 {{" in window)


def test_every_sliced_list_discloses_itself() -> None:
    offenders: list[str] = []
    for path in sorted(COMPONENTS.glob("*.vue")):
        if path.name in ALLOWED:
            continue
        text = path.read_text(encoding="utf-8")
        for line, expression in _slice_for_elements(text):
            start = text.index(expression)
            if _has_disclosure(text, start):
                continue
            offenders.append(path.name + ":" + str(line) + " " + expression[:60])
    assert not offenders, (
        "these lists render a slice and never say so -- silence is the quietest kind"
        f" of lie: {offenders}"
    )


def test_the_allowlist_explains_itself() -> None:
    for name, reason in ALLOWED.items():
        assert (COMPONENTS / name).exists(), name
        assert len(reason.split()) >= 4, name


def test_the_needs_row_has_a_count_and_a_toggle() -> None:
    card = (COMPONENTS / "CompanionLifeCard.vue").read_text(encoding="utf-8")
    assert 'data-testid="life-needs-more"' in card
    assert 'data-testid="life-needs-less"' in card
    assert "const NEED_LINES_SHOWN = 2;" in card
    assert "significantLines.value.slice(0, NEED_LINES_SHOWN)" in card


def test_the_scanner_can_red_on_a_silent_slice() -> None:
    sample = '<span v-for="x in rows.slice(0, 2)">{{ x }}</span>'
    matches = _slice_for_elements(sample)
    assert matches, "the scanner must see a bare slice"
    assert not _has_disclosure(sample, sample.index(matches[0][1]))