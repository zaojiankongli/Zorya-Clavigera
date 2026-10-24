"""分歧：可以记下，也可以收起（P-150）。

§10 把「决定」与「还站着的分歧」分得很清楚 ✓，Core 也有两条命令 ✓（`project.disagree.add` /
`project.disagree.settle` ✓，`tests/` 里也有它们的规则测试 ✓）——但**壳里没有调用者** ✗：

- 「记一条」只有**取舍**与**问题**两个选项 ✗，人没法说「这件事我跟你看法不同」✗；
- 时间线上能看到分歧的行 ✓（P-58 的 `timeline` ✓，`status` 也在 ✓），却**没有地方把它收起来** ✗
  ——一处分歧会永远停在「还站着」✗。

这一片补两个动作 ✓：

- 记一条里多一个**一处分歧** ✓：第二个输入框在这个选择下变成「你怎么看？」✓
  （同一栏不再问「定了哪一个」✗）；
- 时间线上 `kind === 'disagreement' && status === 'open'` 的行多一个「说开了」✓
  → `project.disagree.settle` ✓；
- 已收起的（`settled`）**不再出现按钮** ✓——收起来的分歧不该看起来还站着 ✓。

本文件钉住：

- 两个命令名都是声明的 ✓（`test_shell_command_names` 也会校验 ✓）；
- 表单第三个选项 + 位置输入的文案随选择变化 ✓ + 提交按钮对它要求非空 ✓；
- 只有 `open` 的分歧行有「说开了」 ✓。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / "shell" / "src" / "components" / "ProjectPanel.vue"


def _panel() -> str:
    return PANEL.read_text(encoding="utf-8")


def test_the_person_can_record_a_disagreement() -> None:
    panel = _panel()
    assert '<option value="disagreement">一处分歧</option>' in panel
    assert '"project.disagree.add"' in panel
    assert "topic: question" in panel
    assert "position," in panel
    assert "actor: \"user\"" in panel


def test_the_position_field_changes_its_question_with_the_kind() -> None:
    panel = _panel()
    assert "你怎么看？（一处分歧不是取舍）" in panel
    assert "contributeKind === 'disagreement' ? '你站哪一边'" in panel


def test_the_submit_requires_the_position_for_a_disagreement() -> None:
    panel = _panel()
    assert "(contributeKind !== 'question' && !contributeOption.trim())" in panel, (
        "a disagreement with no position is the vague open_question Core refuses"
    )


def test_a_standing_disagreement_can_be_settled_from_the_trail() -> None:
    panel = _panel()
    assert 'data-testid="disagreement-settle"' in panel
    assert "row.kind === 'disagreement' && row.status === 'open'" in panel, (
        "a settled disagreement must not still look like it is standing"
    )
    assert '"project.disagree.settle"' in panel
    assert "disagreement_id: row.id" in panel