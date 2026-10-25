"""壳里的截断不许写裸数字（P-190）。

P-189 管的是**模板**里的切片；而壳里还有第二层截断——**store**（`useCompanion`）：

- `recentSteps = [step, ...rest].slice(0, 8)`；
- `initiativeCandidates = [...].slice(0, 20)`。

这两处**对每个消费者都不可见**：组件拿到的是一个数组，**没有任何办法看出它是切片**。P-189 的模板门也
看不见它们（不在模板里）。

这一片把它们提成**具名常量**，每个都写清「为什么是这个数」；并加一条门：`useCompanion` 里任何
`slice(0, N)` 都**不许是裸数字**——要么用具名常量，要么红。

这不是功能变化，是**让未来的截断必须被看见**。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "shell" / "src" / "composables" / "useCompanion.ts"

#: Caps the store applies. Each must be a named constant, declared once, with a reason.
KNOWN_CAPS = ("RECENT_STEPS_MAX", "INITIATIVE_CANDIDATES_MAX")


def test_the_store_truncations_use_named_constants() -> None:
    source = STORE.read_text(encoding="utf-8")
    bare = re.findall(r"\.slice\(\s*0\s*,\s*\d+\s*\)", source)
    assert not bare, (
        "a bare number in the store truncates a collection invisibly for every"
        f" consumer -- name it instead: {bare}"
    )
    for name in KNOWN_CAPS:
        assert f"const {name} =" in source, name
        assert f"slice(0, {name})" in source, name


def test_each_cap_says_why_it_exists() -> None:
    source = STORE.read_text(encoding="utf-8")
    for name in KNOWN_CAPS:
        index = source.index(f"const {name} =")
        # The two lines above the declaration carry the reason.
        window = source[max(0, index - 400) : index]
        assert "//" in window, f"{name} has no comment above it"
        assert len(window.split()) > 12, f"{name} comment says nothing useful"


def test_the_scanner_can_red_on_a_bare_cap() -> None:
    sample = "rows.value = list.slice(0, 8);"
    assert re.findall(r"\.slice\(\s*0\s*,\s*\d+\s*\)", sample)
    ok = "rows.value = list.slice(0, RECENT_STEPS_MAX);"
    assert not re.findall(r"\.slice\(\s*0\s*,\s*\d+\s*\)", ok)