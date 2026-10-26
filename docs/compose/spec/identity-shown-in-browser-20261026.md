---
feature: identity-shown-in-browser
status: 已实现并复测（P-221：版本历史那句「显示 N 版」现在有浏览器证据）
updated: 2026-10-26
---

# P-221：「显示 N 版」第一次被真的看见

## 1. 缺的是什么

P-218 给版本历史加了「显示 N 版，还有更早的没列出」，P-219 删掉了与它冲突的旧句子。但这两片都只有
**静态门 + 单测**：P-218 的边界里明写着「**没有浏览器证据**」——旅程里的身份步骤（P-153 的回退）只
核对版本行与回退结果，**从没读过那句话**。

## 2. 这一片做了什么

- `shell/e2e/ui.e2e.mjs` 的身份步骤里加一条断言：`identity-shown` 出现，且文本匹配「显示 N 版」；
- 钩子账本里 `identity-shown` 从 `STATIC_ONLY` **移除**（它现在真被旅程引用了）：被引用 186→**187**，
  `STATIC_ONLY` 7→**6**。

## 3. 门禁（实跑）

    $ cd core && uv run python scripts/e2e_ui.py
    PASS  the identity history says how many versions it is showing
    UI_E2E_OK

    $ cd core && uv run pytest -c pytest.ini ../tests/test_shell_testid_inventory.py -q
    4 passed          # 钩子 273 / 被引用 187 / STATIC_ONLY 6 / ASSERTED_ELSEWHERE 45

**第一版写错了报告函数**：`ui.e2e.mjs` 用的是 `step("...", true)`，而我按 `inner-space` 的习惯写了
`passed("...")`——报 `ReferenceError: passed is not defined`，**整条旅程在第 794 行停住**。改成 `step(...)` 后通过。

## 4. 边界（这一片**没有**证明的）

- **只证明了「显示 N 版」存在**：没有断言 `more` 那一半（「还有更早的」）出现——旅程里版本数远不到窗口上限；
- **没有断言数字是多少**：正则只要求 `显示 \d+ 版`；
- **`ASSERTED_ELSEWHERE` 45 条仍是人工判断**：这一条转成了真旅程断言，其余没有；
- **`identity-show-older`（看更早的版本）仍然没被点过**：它需要 20 版以上；
- 移动端与视觉没做。