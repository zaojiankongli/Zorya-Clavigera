"""两版身份可以对比（P-154）。

`identity.compare` 与 `history` / `revert` 一样，一直在协议里 ✓、Core 里有实现 ✓（token 差异 ✓、
drift 关联 ✓），壳里没有调用者 ✗。P-153 让版本可看、可回 ✓，
但**「她变了什么」**只能靠人逐字读两版 ✗。

这一片补一个**对比** ✓：点「和现在比」→ `identity.compare {from_version, to_version}` ✓ → 显示
「多了：…」/「少了：…」/「措辞没有增删」✓ + 「这两个版本之间记过一次变动」✓。

**刻意不显示重合百分比** ✓：`token_overlap` 是措辞相似度 ✓，而在她的身份旁边放一个数字，正是
这个项目拒绝做的那种「分数」✗。词是事实 ✓，让人自己判断 ✓。

本文件钉住：

- 命令名是声明的 ✓（`test_shell_command_names` 再校验 ✓）；
- 对比块只展示词与 drift 句子 ✓，**不含 `%` 也不含 `token_overlap`** ✓；
- 空差异有话说 ✓（「也许只改了备注」✓）；
- 真浏览器旅程点一次并断言没有漏出分数 ✓。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / "shell" / "src" / "components" / "SettingsPanel.vue"
JOURNEY = ROOT / "shell" / "e2e" / "ui.e2e.mjs"


def _panel() -> str:
    return PANEL.read_text(encoding="utf-8")


def test_the_comparison_is_reachable_and_declared() -> None:
    panel = _panel()
    assert '"identity.compare"' in panel
    assert 'data-testid="identity-compare"' in panel
    assert 'data-testid="identity-comparison"' in panel
    assert "from_version: version" in panel and "to_version: current" in panel


def test_the_comparison_shows_words_not_a_score() -> None:
    panel = _panel()
    assert "多了：" in panel and "少了：" in panel
    assert "措辞没有增删" in panel
    assert "comparison.token_overlap" not in panel, (
        "the field is part of Core's payload (the TYPE may name it), but rendering it"
        " would put a similarity score next to her identity"
    )
    assert "%" not in panel.split('data-testid="identity-comparison"')[1].split("</div>")[0], (
        "the comparison block must not render a percentage"
    )


def test_the_journey_forbids_a_percentage() -> None:
    journey = JOURNEY.read_text(encoding="utf-8")
    assert 'data-testid="identity-comparison"' in journey
    assert "leaked a score" in journey