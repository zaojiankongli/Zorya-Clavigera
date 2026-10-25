"""每一个「总数」都要真的被用上（P-215）。

P-187/P-188/P-189/P-214 用同一条纪律修了四处列表：**余数按总数算、截断要说**。
但这条纪律一直是**人记着的**，
不是门守着的——每加一条列表，就重新欠一次账（P-213 就欠了一次，P-214 才补上）。

这一片把它变成一条可以机械检查的规则：

- **组件声明的 `*Total` prop，模板里必须真的用到它**——
  一个算出来却从不显示的总数，就是**忘了披露的截断**；
- **同时有「列表 prop」与「总数 prop」的组件，模板里必须有披露用语**
  （「还有」/「等 N」）——两者都在，却一句话都不说，那正是 P-213 那次的形状。
  两者都在，却一句话都不说，那正是 P-213 那次的形状。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPONENTS = ROOT / "shell" / "src" / "components"

#: A prop that carries a true total (`curiosityTotal`, `decided_total` -> camelCase).
TOTAL_PROP = re.compile(r"^\s*([A-Za-z][A-Za-z0-9]*)\??:\s*number;", re.M)
ARRAY_PROP = re.compile(r"^\s*([A-Za-z][A-Za-z0-9]*?\??):\s*[A-Za-z<>{}|\[\] ]*\[\];", re.M)
DISCLOSURE = ("还有", "等 {{", "等 ", "· 新增")


def _props(script: str) -> list[str]:
    return [match.group(1).strip() for match in TOTAL_PROP.finditer(script)]


def _split(text: str) -> tuple[str, str]:
    marker = text.find("</script>")
    if marker == -1:
        return text, ""
    return text[:marker], text[marker:]


def _components() -> list[Path]:
    return sorted(COMPONENTS.glob("*.vue"))


def test_every_total_prop_is_shown_somewhere() -> None:
    offenders: list[str] = []
    for path in _components():
        script, template = _split(path.read_text(encoding="utf-8"))
        for name in _props(script):
            if not name.lower().endswith("total"):
                continue
            if name not in template:
                offenders.append(f"{path.name}: {name}")
    assert not offenders, (
        "these totals are declared and never displayed -- a total nobody shows is a"
        f" forgotten disclosure: {offenders}"
    )


def test_a_component_with_a_total_also_says_还有() -> None:
    offenders: list[str] = []
    for path in _components():
        text = path.read_text(encoding="utf-8")
        script, template = _split(text)
        totals = [n for n in _props(script) if n.lower().endswith("total")]
        if not totals:
            continue
        if not any(word in template for word in DISCLOSURE):
            offenders.append(f"{path.name}: {totals}")
    assert not offenders, (
        "a component that knows a total must say so in words somewhere: " + str(offenders)
    )


def test_the_scan_sees_what_it_claims_to_see() -> None:
    """Self-check: the two patterns must recognise a real declaration."""

    script = "const props = defineProps<{\n  rows?: Row[];\n  widgetTotal?: number;\n}>();"
    assert "widgetTotal" in _props(script)
    assert ARRAY_PROP.search(script) is not None
    assert not any(word in "<p>nothing</p>" for word in DISCLOSURE)