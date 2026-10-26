---
feature: ui-e2e-regression-fixed
status: 已修复并复测（P-279：e2e_ui 早就红了，是 P-244 弄的）
updated: 2026-10-27
---

# P-279：e2e_ui 早就红了，是 P-244 弄的

## 1. 四条旅程的结果

| 旅程 | 结果 |
|---|---|
| e2e_memory | MEMORY_UI_E2E_OK |
| e2e_ui | FAIL：waiting for [data-testid=diary-empty] to be visible |
| e2e_life_project | LIFE_PROJECT_E2E_OK 17 step(s) |
| e2e_appearance | APPEARANCE_UI_E2E_OK |

## 2. 根因（是我在 P-244 弄的）

P-244 在日记卡片里加了「写今天这一页」按钮，并把空状态写成了 v-else-if：
按钮在 !today 时出现，空状态于是**在「今天还没写」时永远不出现**——而那正是 ui 旅程要等的时刻。
于是那条断言从 P-244 起就一直红，**三十多片没人跑它**。

## 3. 修法

把 v-else-if 改成独立的 v-if（!today && !entries.length）——按钮与空状态可以同时出现，
它们是两句话，不是互斥的两个分支。

## 4. 门禁（实跑）

    $ cd core && uv run python scripts/e2e_ui.py
    UI_E2E_OK
    SHELL_UI_E2E_OK

    $ cd shell && pnpm exec vue-tsc --noEmit   -> exit 0

## 5. 边界

**这次是运气**：e2e_ui 不在我平时跑的少数几门里，是 P-278 那句「整棵树还绿吗」把它翻出来的；
**没有把它加进日常门**——它已在 perf_all 里，但 perf_all 我也很久没跑；
**没有跑 perf_all、没有真机、没有视觉审查**。
