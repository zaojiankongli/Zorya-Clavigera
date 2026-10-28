---
feature: 一支 40% 概率红的门——它违背了同一个文件开头写下的政策
status: done；用查询计划替换时钟断言（含两侧分布实测与负对照）
updated: 2026-10-29
---

# P-339 `test_retrieval_scale.py` 自相矛盾

## 1. 怎么撞上的

P-338 收尾跑整棵树时红了一支**与本次改动无关**的测试：

```
FAILED test_retrieval_scale.py::test_entity_exact_route_does_not_degrade_between_sizes
AssertionError: 300 facts=0.308 ms, 6000 facts=0.943 ms (ratio 3.06x; expected well under 2.8x)
```

**一小时前那次跑是绿的。** 先量分布，不拿一次读数当结论：连跑 5 次 → **3 过 2 红**（红时 3.24x、3.55x）。
**40% 的失败率。**

## 2. 然后读到同一文件开头的政策

`tests/test_retrieval_scale.py` 模块 docstring：

> The evidence here is the query plan, which is a property of the schema and the
> statement and does not move with machine load. **Timing is deliberately NOT
> asserted**: an earlier version of this file asserted a median under 2 ms and it
> flaked... **A wall-clock assertion on a shared desktop is a flaky test, not a
> regression guard.**

**这个文件自己写着「不断言时钟」，然后同一文件里有一支时钟断言，并且以 40% 的概率红。**

## 3. 但改之前必须先量出阈值（仓库自己的规矩）

那支测试的注释里有一份 2026-10-18 的推导：有索引 0.86–0.96x、无索引 5.27–7.34x，取 2.8x。
**注释还警告「重打的查询会漂」（retyped, not imported），所以我导入真查询、不重打。**

（我第一版探针恰恰**重打了 SQL**，量出「有没有索引都差不多」——那是错的读数，已丢弃。）

今晚三次一轮，真查询：

| | min | max |
|---|---|---|
| **有索引** | 0.67x | **3.53x** |
| **无索引** | **5.74x** | 14.17x |

**pass 侧上界 3.53x 已经超过 2.8x 阈值**——所以它红在噪声上，不是红在回归上。
而两侧只差约 1.6 倍，pass 侧由亚毫秒抖动主导：**没有任何阈值能稳健分开它们**。

用 2.8 会 40% 误报；抬到 4.5 误报会少一些但仍会；抬过 5.74 就再也抓不到丢索引。

## 4. 换成负载无关的证据

`test_entity_exact_route_keeps_its_index_plan_at_a_larger_size`：在 **300 行和 6000 行**各取一次
`EXPLAIN QUERY PLAN`，断言两处都**不走 SCAN**、都用到两个表达式索引，且**两份计划完全相同**。

这比原来更强的地方：树里原有的计划测试只在 3000 行的夹具上跑，**小规模那一端从来没验过**；
而计划是「代码/模式」的属性，不随机器负载移动。

## 5. 验证

- **负对照（实跑）**：在取计划之前把两个索引 `DROP` →
```
AssertionError: SCAN A | USE TEMP B-TREE FOR ORDER BY
assert 'SCAN A ' not in 'SCAN A | US...FOR ORDER BY'
```
  **立刻红**——这支测试确实守得住「索引丢了」。
- 恢复后 `test_retrieval_scale.py` 3 项通过；ruff 全绿。
- 整棵树：见下（连跑 5 次确认不再抖）。

## 6. 边界

- **严格说这是删掉了一支测试**：那支时钟测试在有索引时→3.5x、无索引时→5.7x，理论上仍有区分力，
  只是余量 1.6 倍、噪声 3.5 倍，**我判断它作为门是有害的**。若将来有人要恢复时钟守卫，**必须**
  把规模拉开（例如 6k vs 120k，让成本高过抖动）而不是复用这组尺寸。
- **我没有查这次 2026-10-18 的读数为何不复现**（当时 0.96x，今晚 3.53x）：可能是机器、可能是
  SQLite 版本、可能是负载。**这条没有结论，只是记录。**
- **`EXPLAIN` 的计划在带 `ANALYZE` 统计时可能变化**；本测试没有跑 `ANALYZE`，与生产启动路径是否一致
  **没有核对**。
- 探针 `core/scripts/probe_entity_route_ratio.py` 留在仓库里，但它**不是门**。
- **无真机**。