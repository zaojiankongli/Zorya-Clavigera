"""她认识的世界，也要能看见（P-149）。

`world.interest.list` 与 `world.claim.list` 早就在 IPC 上 ✓、Core 里也有写入路径 ✓
（`world_learning` 的 interests / claims ✓），但**没有任何界面调用它们** ✗：

- 她在关心什么 ✗、她以为世界是怎样的 ✗，都看不见 ✓；
- 更麻烦的是 **claims 带来源与把握** ✓（`source_kind` / `confidence` / `valid_until` ✓）——
  一个不能看的判断，也无法被纠正 ✗。

这一片只加一个**只读**的面 ✓（读在记忆视图里 ✓，因为两者回答的都是「她以为她知道的」✓）：

- 「她在关心的事」 ✓ 与「她以为的世界」 ✓ 两半 ✓；
- 每条 claim 显示**来源的词** ✓（user → 你告诉她的 ✓、system → 系统给的 ✓、
  inferred → 她自己推断的 ✓、别的**原样显示** ✓）、**把握百分比** ✓、**有效期** ✓（有的话 ✓）；
- **空的就说空** ✓（「她还没记下关心什么」✓）——不是「加载中」✗，也不是编一条 ✗；
- 读失败显示错误句子 ✓，不假装有数据 ✗。

本文件钉住：

- 面板读的是两个声明的命令 ✓（`test_shell_command_names` 也会校验 ✓）；
- 来源词表与回落 ✓、把握与有效期格式 ✓；
- 空态句在 ✓；
- 真浏览器旅程在记忆视图里看到这个面，并断言**诚实的空态** ✓。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / "shell" / "src" / "components" / "SettingsPanel.vue"
JOURNEY = ROOT / "shell" / "e2e" / "ui.e2e.mjs"


def test_the_panel_reads_both_world_commands() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    assert '"world.interest.list"' in panel
    assert '"world.claim.list"' in panel
    assert 'data-testid="world-card"' in panel
    assert 'data-testid="world-interests"' in panel
    assert 'data-testid="world-claims"' in panel


def test_a_claim_shows_where_it_came_from_and_how_sure_she_is() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    for label in ("你告诉她的", "系统给的", "她自己推断的"):
        assert label in panel, label
    assert "SOURCE_LABELS[kind] ?? kind" in panel, (
        "an unknown source kind must be shown verbatim, not guessed at"
    )
    assert "把握 {{ claimConfidence(claim) }}" in panel
    assert "claimExpiry(claim)" in panel


def test_the_empty_states_are_sentences_not_spinners() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    assert "她还没记下关心什么" in panel
    assert "她还没记下关于世界的判断" in panel


def test_the_journey_asserts_the_honest_empty_state() -> None:
    journey = JOURNEY.read_text(encoding="utf-8")
    assert '[data-testid="world-card"]' in journey
    # P-183: the journey asserts the empty state through its HOOK. Asserting the
    # sentence here made a copy edit look like a coverage regression -- and the other
    # way round: the hook could be renamed with the journey still green.
    assert '[data-testid="world-interests-empty"]' in journey
    assert '[data-testid="world-claims-empty"]' in journey