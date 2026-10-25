---
feature: totals-are-disclosed-gate
status: 已实现并复测（P-215：「总数要真的被显示」变成门）
updated: 2026-10-26
---

# P-215：让「截断要说」从人记着变成门守着

## 1. 缺的是什么

P-187/P-188/P-189/P-214 用同一条纪律修了四处列表：**余数按总数算、截断要说**。但这条纪律一直是**人记着的**，
不是门守着的——每加一条列表就重新欠一次账：**P-213 就欠了一次，P-214 才补上**。

## 2. 这一片做了什么

`tests/test_totals_are_disclosed.py`——两条可以机械检查的规则：

1. **组件声明的 `*Total` prop，模板里必须真的用到它**：一个算出来却从不显示的总数，就是**忘了披露的截断**；
2. **组件只要有 `*Total` prop，模板里必须有披露用语**（「还有」/「等 N」/「· 新增」）：
   总数与列表都在，却一句话都不说——那正是 P-213 那次的形状。

外加一条**自检**：扫描器必须能识别 `widgetTotal?: number` 这样的真实声明（否则门永远绿，也就永远没用）。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_totals_are_disclosed.py -q
    3 passed          # 每个总数都被显示 / 有总数就有「还有」 / 扫描器自检

**负对照**：在 `SettingsPanel.vue` 里加一个 `widgetTotal?: number`（声明、不显示）→ 门当场红
（`SettingsPanel.vue: widgetTotal`）；移除后 3 passed。

## 4. 边界（这一片**没有**证明的）

- **只覆盖组件 props**：数据从 store 直接读进模板的组件（例如生活卡读 `life.today_total`）不在扫描范围内；
- **「披露用语」是字符串匹配**：写了「还有」但在注释里、或写在一段不会渲染的分支里，门也会放行；
- **不检查数字是否来自总数**：一个组件可以写「还有 99 条」而门不知道 99 从哪来（P-188 的余数扫描只覆盖
  `Math.max(0, …length - N)` 这一种形状）；
- **`*Total` 命名是约定**：叫 `count`/`size`/`remain` 的 prop 不会被扫到；
- 移动端与视觉没做。