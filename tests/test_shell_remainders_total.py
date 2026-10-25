"""凡是「还有 N 个/条」都必须由 Core 的总数算，不能由壳手里那一段算（P-188）。

P-187 修掉「她今天」时发现：那个余数是 `len(截断后的列表) - 3`。这一片把同一条规则查完，
**又抓到一处**：

- Core 的 `list_interests` 有 `LIMIT 30`；
- 生活卡的 `moreInterests = len(interests) - 4`。

于是她第 31 个兴趣出现时，卡片会说「还有 27 个」——而它只收到 30 条。**同一个缺陷，换了一个列表。**

这一片：**Core** 加 `count_interests()` 并在 `life.status` 里发 `interests_total`；
**壳** 用它算余数。

同时把这条规则钉成门：**壳里任何 `Math.max(0, ...length - N)` 形式的余数，都必须在同一个表达式里引用
一个 `*_total` 字段**——否则它算的是「我手里这一段」。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell" / "src"
CARD = SHELL / "components" / "CompanionLifeCard.vue"
CORE_LIFE = ROOT / "core" / "src" / "sora" / "presence" / "companion_life.py"


def test_core_has_a_real_count_and_sends_it() -> None:
    source = CORE_LIFE.read_text(encoding="utf-8")
    assert "async def count_interests" in source
    assert "SELECT COUNT(*) FROM companion_interests" in source
    assert '"interests_total": await self.count_interests(),' in source


def test_the_card_takes_its_remainder_from_the_total() -> None:
    card = CARD.read_text(encoding="utf-8")
    assert "interests_total" in card
    assert "(life.value?.interests.length ?? 0) - 4" not in card, (
        "the remainder must not be computed from the truncated slice"
    )


def test_no_shell_remainder_is_computed_from_a_local_length() -> None:
    """The general rule: `Math.max(0, x.length - N)` is a remainder over a slice."""

    pattern = re.compile(r"Math\.max\(\s*0\s*,\s*\(?[^;\n]*?length[^;\n]*?-\s*\d+")
    offenders: list[str] = []
    for path in list(SHELL.rglob("*.vue")) + list(SHELL.rglob("*.ts")):
        text = path.read_text(encoding="utf-8")
        for match in pattern.finditer(text):
            snippet = match.group(0)
            if "_total" in snippet or "total" in snippet.lower():
                continue
            line = text[: match.start()].count(chr(10)) + 1
            offenders.append(f"{path.name}:{line} {snippet[:70]}")
    assert not offenders, (
        "these remainders are counted over the slice the shell holds; a truncated"
        f" read makes them lie: {offenders}"
    )


def test_the_scanner_can_red_on_a_sliced_remainder() -> None:
    """Self-check: the shape this gate exists to stop must be detected."""

    pattern = re.compile(r"Math\.max\(\s*0\s*,\s*\(?[^;\n]*?length[^;\n]*?-\s*\d+")
    sample = "const more = computed(() => Math.max(0, (items.value.length ?? 0) - 3));"
    assert pattern.search(sample), "the scanner must flag a length-based remainder"
    ok = "const more = computed(() => Math.max(0, (payload.total ?? 0) - 3));"
    match = pattern.search(ok)
    assert match is None or "total" in match.group(0)