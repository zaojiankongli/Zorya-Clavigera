"""主要交互钩子必须被旅程引用（P-183）。

把壳里 234 个 `data-testid` 与全部 e2e 文本对了一遍：**152 个被引用，82 个从未出现在任何旅程里**。
其中一大类不是「功能没测」，而是「**测了，但断言写的是用户文案而不是钩子**」——例如世界卡的两半与空态：
旅程读的是整段文字，于是换一句文案就会红，而换一个 testid 却不会。
AGENTS 明确要求 e2e 用**稳定钩子**。

这一片先做两件事：

1. **把世界卡那一步改成按钩子断言**（`world-interests` / `world-claims` 与它们的空态）；
2. **把「主要钩子必须被引用」变成一条门**：下面这份清单里的每个名字，都必须在某个旅程里出现。

清单是**只增不减**的：新增一个主要交互钩子却没在任何旅程里用到，门会红。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell" / "src"
E2E = ROOT / "shell" / "e2e"

#: Hooks that carry a decision or a reading a person acts on. Each one must be named by
#: at least one journey; the list only grows.
PRIMARY_HOOKS = (
    # The world card: two halves + their honest empty states (P-149, asserted by hook
    # since P-183).
    "world-interests",
    "world-claims",
    "world-interests-empty",
    "world-claims-empty",
    # Goals (P-176..P-182).
    "goal-progress",
    "goal-completed",
    "goal-abandoned",
    "goal-accept",
    "goal-complete",
    "goal-pause",
    "goal-abandon-submit",
    # Her life card (P-146, P-156, P-170).
    "life-workday",
    "life-interest-open",
    "life-interest-add",
    "life-interest-trim",
    # Memory: the facts about the person and their paging (P-171, P-172, P-174).
    "user-facts",
    "user-facts-more",
    "user-facts-less",
    # Projects: a decision, a disagreement, a cancel (P-147, P-150).
    "step-cancel",
    # NOT step-cancel-confirm: the one journey that reaches the row must
    # spend the step on a retry instead (a cancelled step is never revived),
    # so that confirm stays a declared gap rather than a fake pass.
    # Vault: the conversion the person can start (P-148).
    "vault-convert",
)


def _e2e_text() -> str:
    return "".join(path.read_text(encoding="utf-8") for path in E2E.glob("*.mjs"))


def test_every_primary_hook_is_named_by_a_journey() -> None:
    text = _e2e_text()
    missing = [hook for hook in PRIMARY_HOOKS if hook not in text]
    assert not missing, (
        "these primary hooks are not named by any journey -- either a person cannot"
        f" reach them, or the journey asserts the copy instead: {missing}"
    )


def test_the_hooks_still_exist_in_the_shell() -> None:
    shell = "".join(
        path.read_text(encoding="utf-8")
        for path in list(SHELL.rglob("*.vue")) + list(SHELL.rglob("*.ts"))
    )
    vanished = [hook for hook in PRIMARY_HOOKS if hook not in shell]
    assert not vanished, f"the shell no longer ships these hooks: {vanished}"


def test_the_world_card_is_asserted_by_hook_not_by_copy() -> None:
    ui = (E2E / "ui.e2e.mjs").read_text(encoding="utf-8")
    assert '[data-testid="world-interests-empty"]' in ui
    assert '[data-testid="world-claims-empty"]' in ui
    assert "她还没记下关心什么" not in ui, (
        "the empty state must be asserted by its hook; the sentence can be rewritten"
    )