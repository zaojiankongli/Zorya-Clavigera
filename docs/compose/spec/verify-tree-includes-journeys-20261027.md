---
feature: verify-tree-includes-journeys
status: 已实现并复测（P-281：整棵树包含五条旅程）
updated: 2026-10-27
---

# P-281：整棵树包含五条旅程

## 1. 补上的那一半

`verify_tree.py` 原来只跑五道静态门。P-244 那个回归藏在**旅程**里——所以旅程必须进来：
`e2e_inner_space` / `e2e_memory` / `e2e_ui` / `e2e_life_project` / `e2e_appearance`，
`--fast` 时跳过（保留原来的五道门）。

## 2. 一次完整运行（10 道门）

    reff         All checks passed!
    pytest       3951 passed, 10 skipped
    doc_claims   DOC_CLAIMS_OK
    shell_lint   SHELL_LINT_OK
    shell_build  SHELL_BUILD_OK
    e2e_inner_space   INNER_SPACE_E2E_OK
    e2e_memory        SHELL_E2E_OK
    e2e_ui            SHELL_UI_E2E_OK
    e2e_life_project  LIFE_PROJECT_E2E_OK
    e2e_appearance    APPEARANCE_UI_E2E_OK

## 3. 那次运行里我自己的 bug

十道门全绿，但它打印的是 **`VERIFY_TREE_OK 5 gate(s)`**——因为计数用的是**静态列表** `GATES`，
不是真正跑过的 `selected`。**绿是真的，数字是假的。** 已改成 `len(selected)`，
并用 `--fast` 复验计数正确（5 道门 → 5）。

## 4. 门禁（实跑）

    $ cd core && uv run python scripts/verify_tree.py --fast
    ... 五道门全绿 ...
    VERIFY_TREE_OK 5 gate(s)
    (pytest 那次是 1012.35s)

## 5. 边界

**计数修复只被 `--fast` 验证过**：完整十道门没有在修复后再跑一遍；
**仍然不含 `perf_all`**（性能与冻结产物）；**没有真机、没有签名、没有真模型、没有视觉审查**。
