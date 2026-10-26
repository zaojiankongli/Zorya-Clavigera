---
feature: identity-window-round-trip
status: 已实现并复测（P-223：窗口能加宽，也能收回来）
updated: 2026-10-26
---

# P-223：窗口能加宽，也能收回来

## 1. 缺的是什么

P-222 的边界里记着一条**真实的产品缺陷**：`identityShowOlder` 一旦为真就**一直是 100**，界面**没有「收起」**。
点过一次「看更早的版本」之后，面板永久停在宽窗口——**一个只能变大、不能变小的控件不是选择**。

## 2. 这一片做了什么

- 加一个「**只看最近 20 版**」按钮（`identity-show-recent`），只在宽窗口时出现，点了把 `identityShowOlder` 归假
  并重新读一次；
- 旅程里补上**回程**：加宽（21 行）→ 点「只看最近 20 版」→ 断言**恰好 20 行**，且该按钮**消失**。

## 3. 门禁（实跑）

    $ cd core && uv run python scripts/e2e_ui.py
    PASS  the identity window can read older versions on request
    PASS  the identity window can go back to the recent versions
    UI_E2E_OK

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

    $ cd core && uv run pytest -c pytest.ini ../tests/test_shell_testid_inventory.py -q
    4 passed          # 钩子 274 / 被引用 189 / STATIC_ONLY 6 / ASSERTED_ELSEWHERE 44

## 4. 边界（这一片**没有**证明的）

- **只证明了一个来回**：反复切换没有覆盖（理论上幂等，因为每次切换都重读）；
- **收窄时没有滚动复位**：列表从 21 行缩到 20 行，滚动位置没有处理（用户可能停在半空）；
- **「看更早的版本」仍然按「列表长度 ≥ 20」出现**：这是**另一个**基于长度的判断，P-219 只清了显示文案那一处；
- **宽窗口 100 仍然没有上限披露**：到了 100 条时界面不会说「还有」，因为 P-218 的 `more` 只在窗口内有效；
- 移动端与视觉没做。