"""「确认这是她的话吗」旁边要能看见依据是什么（P-141）。

反思候选要一个人点头才进提示 ✓，面板上一直写着「有 N 处依据」✓——可**只有数量** ✗：
「1 处依据」说不出这份依据是**她做完的项目产物** ✓，还是**你在对话里说过的话** ✓，
而这两件事对「这是不是她的话」的判断完全不同 ✗。

这一片只改**呈现** ✓：Core 早就在载荷里带 typed refs ✓（`project_artifact:<id>` /
`evidence:<id>` ✓），壳把**已知的种类**译成中文 ✓、未知种类**原样显示** ✓（不发明类别 ✓）。

本文件钉住：

- 面板用 `evidenceSummary` 渲染 ✓（不再是裸数量 ✓）；
- 已知种类有中文标签 ✓（项目产物 / 原话 / 事实 / 经历 / 想法 ✓）；
- 未知种类回退到原样 kind ✓（不吞、不猜 ✓）；
- 空依据说「没有可看的依据」✓（不说「0 处依据」✓）。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / "shell" / "src" / "components" / "ReflectionReview.vue"


def _panel() -> str:
    return PANEL.read_text(encoding="utf-8")


def test_the_panel_names_the_basis_instead_of_counting_it() -> None:
    panel = _panel()
    assert 'data-testid="reflection-basis"' in panel
    assert "{{ evidenceSummary(item) }}" in panel
    assert "有 {{ item.evidence.length }} 处依据" not in panel, (
        "the bare count is back; a number cannot tell a finished artifact from"
        " something the person said"
    )


def test_known_kinds_have_words_and_unknown_kinds_pass_through() -> None:
    panel = _panel()
    for label in ("她的项目产物", "对话里的原话", "记下的事实", "一段共同经历", "她先前的想法"):
        assert label in panel, label
    # The fallback is the kind itself: the surface must never invent a category.
    assert "EVIDENCE_KIND_LABELS[kind] ?? kind" in panel
    assert "没有可看的依据" in panel