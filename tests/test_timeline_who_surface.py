"""走到这一步的经过：谁说的（P-151）。

时间线（P-58）回答了**什么时候**与**什么** ✓，却没回答**谁** ✗：

- 她做的取舍与**你**做的取舍在行里长得一样 ✗；
- 而分歧这一行，整个意思就是「两个人不一致」✓——却不说**哪一半是谁的** ✗。

Core 从 P-58 起就在每个节点上带 `who` ✓（`PROJECT_ACTORS` = user / companion / system ✓，
`normalize_actor` 把 `assistant`/`sora` 归一成 companion ✓）；壳只是从来没渲染 ✗。

这一片只加一个**小标** ✓：`user` → 你 ✓、`companion` → 她 ✓、`system` → 系统 ✓、
别的**原样显示** ✓（壳不替 Core 编身份 ✓）。

本文件钉住：

- 每行渲染 `who` ✓ 且用的是声明的词表 ✓；
- 未知 actor 原样 ✓；
- 真浏览器旅程里，人记下的那条取舍在时间线上**带「你」** ✓。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / "shell" / "src" / "components" / "ProjectPanel.vue"
JOURNEY = ROOT / "shell" / "e2e" / "inner-space.e2e.mjs"


def test_every_trail_row_says_who() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    assert 'data-testid="timeline-who"' in panel
    assert "{{ whoLabel(row.who) }}" in panel
    assert 'data-who="row.who"' in panel


def test_the_words_are_declared_and_unknown_actors_pass_through() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    for value, label in (("user", "你"), ("companion", "她"), ("system", "系统")):
        assert f'  {value}: "{label}"' in panel, value
    assert "WHO_LABELS[who] ?? who" in panel, (
        "an unknown actor must be shown verbatim, not folded into one of the three"
    )


def test_the_journey_reads_the_persons_own_turn_back() -> None:
    journey = JOURNEY.read_text(encoding="utf-8")
    assert 'getByTestId("timeline-who")' in journey
    assert 'text.trim() === "你"' in journey, (
        "the journey must look for the person's own attribution, not any chip"
    )