---
feature: identity-history-complete
status: 已实现并复测（P-225：看完全部时，面板说出来）
updated: 2026-10-26
---

# P-225：看完全部时，面板说出来

## 1. 缺的是什么

P-224 的边界写着一条**表达缺口**：没有更多时「看更早的版本」按钮消失——于是**沉默**既可能是
「没有更多」，也可能是「还没读过」。界面**从来没有说过「你看完了」**。

## 2. 这一片做了什么

- 「显示 N 版」那一行的后半句变成**二选一**：
  - `identityMore` → 「，还有更早的没列出」；
  - 否则 → 「，**已经是最早的一版了**」（新钩子 `identity-complete`）；
- 旅程补一条：读完 21 版之后，这一行**必须出现**且说「已经是最早的一版了」。

## 3. 门禁（实跑）

    $ cd core && uv run python scripts/e2e_ui.py
    PASS  the offer to read more disappears when there is no more
    PASS  the panel says when the history is complete
    UI_E2E_OK

    $ cd core && uv run pytest -c pytest.ini ../tests/test_shell_testid_inventory.py ../tests/test_no_contradictory_disclosures.py -q
    7 passed          # 钩子 275 / 被引用 190

## 4. 边界（这一片**没有**证明的）

- **「最早的一版」是按当前窗口说的**：窗口 20 且恰好 20 版、但库里还有更早时，`more` 为真所以不会说这句；
  反过来 `more` 为假就代表**真的读完了**，这一点依赖 Core 的 `limit+1` 诚实（本片没有独立验证）；
- **只在数量非零时显示**：`identityHistory.length` 为 0 时整行不出现，空历史没有「还没有版本」这句；
- **文案是一次性的**：没有「展开/收起」的样式区分，两句话在视觉上等重；
- **没有 100 条以上的数据**：`more` 在 100 这一档仍未被真数据验证；
- 移动端与视觉没做。