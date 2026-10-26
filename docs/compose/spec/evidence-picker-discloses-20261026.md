---
feature: evidence-picker-discloses
status: 已实现并复测（P-228：「可引用的来源」第一次说清自己是一段）
updated: 2026-10-26
---

# P-228：「可引用的来源」第一次说清自己是一段

## 1. 缺的是什么

P-227 核实的三条沉默读里，`evidence.recent` 是**唯一被真人直接用到**的：项目面板的「下一步来源」选择器
由它填。选择器最多列 8 条（Core 默认），而**界面什么都不说**——选不到的那条来源，看起来就像不存在。

## 2. 这一片做了什么

- **Core**：`evidence.recent` 读 `limit + 1`，回 `more` 与 `shown`（与 P-217/P-218 同一形状）；
- **壳**：选择器下方一行「**显示 N 条可选来源**」，`more` 为真时「，更早的没列出」，否则
  「，**已经是这段对话的全部**」；
- **账本**：`evidence.recent` 从 `CAPPED_UNDISCLOSED` 移到 `HAS_MORE_FLAG`（**3 条**），缺口 2 条。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_limited_reads_inventory.py -q
    7 passed          # HAS_MORE_FLAG 3 条 / CAPPED_UNDISCLOSED 2 条

    $ cd core && uv run pytest -c pytest.ini ../tests/test_memory_retrieval.py -q
    107 passed

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

## 4. 一次失败的旅程尝试（记下来，别下次重犯）

我先把断言加进 `inner-space` 旅程（项目面板在那里），**20 秒超时**：那一页**没有对话作用域**，
`citableSources` 恒为空，面板走的是「这段对话里还没有可引用的来源」分支——**新的那两行永远不会出现**。

于是回退那条旅程步骤，把 `evidence-shown` / `evidence-complete` 记进 `STATIC_ONLY` 并**写明原因**：
现有旅程里没有「带对话的项目面板」，这个分支到不了。

## 5. 边界（这一片**没有**证明的）

- **没有浏览器证据**：见上，两个钩子都是 `STATIC_ONLY`；
- **`more` 只有 `items` 键存在时才补**：store 换形状时会**静默缺席**；
- **选择器本身仍然是 8 条封顶**：本片只让它**说实话**，没有让它**说得更多**（也没有翻页）；
- **「更早的没列出」那一半从未被任何数据触发过**：旅程没有造出 9 条以上可引用证据；
- 移动端与视觉没做。