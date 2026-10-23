---
feature: goal-criterion-surface
status: 已实现并复测（P-140，目标那一条线）
updated: 2026-10-24
---

# P-140：「算完成的条件」在采纳之后仍然看得见

## 1. 缺的是什么

目标可以被标成「做完了」（`goal.status` ✓），可「做完」要有判据——那正是 `success_criteria`
（Core 侧在候选进 accepted 时**强制**要求它 ✓，`life.py` 的那道门写着 §4「成功条件可理解」✓）。

它在**提议卡**上写着 ✓（`GoalCard.vue` 的 proposal 分支 ✓），但**采纳之后**从界面上消失了 ✗：
偏偏在一个人准备判断「这件事算不算做完了」的那一刻（`做完了` 按钮就在旁边 ✓），判据不见了 ✗。

## 2. 这一片做了什么

把同一句话放回**在办目标**那一行 ✓（`data-testid="goal-criterion"` ✓），与提议卡同一句措辞 ✓
（「算完成的条件：…」✓）。**没有新增字段、没有改 IPC** ✓：`goal.list` 早就带着
`success_criteria` ✓，壳的类型也早就有这个可选字段 ✓（`useCompanion.ts` ✓）——缺的只是渲染 ✗。

## 3. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_goal_criterion_surface.py -q
2 passed          # 在办目标行渲染判据 / 旅程在采纳之后断言它

$ cd core && uv run python scripts/e2e_goal.py
PASS 采纳 accepts the proposal and it becomes an active goal
goal e2e passed 12 step(s) / GOAL_UI_E2E_OK

$ cd shell && pnpm lint && pnpm exec vue-tsc --noEmit
exit=0
```

**两条负对照**：

| 负对照 | 改动 | 结果 |
|---|---|---|
| 静态 | 删掉在办目标行的判据段落 | `test_the_active_goal_row_shows_its_criterion` 红 ✓ |
| 真浏览器 | 同上，然后跑 `e2e_goal` | 旅程在「采纳」那一步失败 ✓（截图里的在办行没有「算完成的条件」✓）；还原后 12 步全过 ✓ |

## 4. 边界（这一片**没有**证明的）

- **只把判据显示出来** ✓：没有做「做完了时自动核对判据」✗（那需要一个判定人/判定方式，
  是产品决定 ✓，路线图里记在 F1 ✓）；
- **用户自建的目标**本来就没有判据 ✓（`create_goal` 路径 `success_criteria=None` ✓，
  由 Core 的构造决定 ✓），所以那一行不渲染 ✓——**空的不显示，不是漏了** ✓；
- **没有真机目视** ✗。

## 5. 来源

- 规格：`docs/spec/desktop-companion-revival.md` §4（成功条件可理解）✓
- 存根：`shell/src/components/GoalCard.vue`（在办目标行 ✓）、`shell/e2e/goal.e2e.mjs`（采纳步 ✓）、
  `core/src/sora/application/life.py`（accepted 门槛 ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-140
