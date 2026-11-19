---
feature: limited-reads-inventory
status: 已实现并复测（P-216：每条有上限的读，都要说清上限）
updated: 2026-10-26
---

# P-216：有上限的读，要登记

## 1. 缺的是什么

P-215 把「截断要说」固定进了**模板**。可是截断的另一半在 **Core**：handler 里的
`bounded_int(..., "limit")` 决定了壳最多能拿到几条。一条这样的读如果没有**总数**，
壳就永远不知道该说「还有多少」——**截断在跨层处重新变得不可见**。

## 2. 这一片做了什么

一本账（形状同 P-155 命令账本 / P-184 钩子账本）：**每条有上限的读必须落在三个桶之一**。

**有上限的读：10 条**

- **HAS_TOTAL：1 条**——回复里带真总数，壳因此可以说「还有 N」；
- **PAGED：2 条**（P-226 起 `project.step.execute` 也在这里：它一直带 `has_more` 与 `watermark`）——有游标（`before_seq`），壳用「往前翻」而不是「还有 N」；
- **HAS_MORE_FLAG：4 条**（P-217 `memory.search`、P-218 `identity.history`、P-228 `evidence.recent`、P-233 `conversation.list`：读 `limit + 1`，只回答「还有没有更多」）
- **CAPPED_UNDISCLOSED：3 条**——既没有总数也没有游标，**登记在案的缺口**。

六个缺口（每一项都写在账上，下一片挑人真的能碰到的那条）：

- `metacog.claims`——诊断读数，不是要翻页的列表；
- `memory.insights`——记忆里的人物、冲突、叙事的诊断读数，同样是看几眼而不是翻页；
- `memory.candidates`——知识候选按状态分档读，应答只有 `shown`（这次给了几条）。管理端在面板上写明「这一档最多 50 条；Core 不返回还有多少条」，不假装知道总数；

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_limited_reads_inventory.py -q
    5 passed          # 每条都有桶 / 桶不重叠且无过期条目 / HAS_TOTAL 真有总数 / PAGED 真有游标 / 文档列出缺口

门**核实**：三个桶不重叠、没有过期条目（登记了却已不存在的读）、`HAS_TOTAL` 的回复里**真的**有
`_total`、`PAGED` 的 handler **真的**接受 `before_seq`、以及文档逐条列出六个缺口。

## 4. 边界（这一片**没有**证明的）

- **`CAPPED_UNDISCLOSED` 的六条是判断**：为什么「今天不算账」是我写的理由，门只核实「它们被点名了」；
- **只覆盖 `bounded_int(..., "limit")`**：直接写 `LIMIT 5` 或 `[:5]` 的读不在扫描范围内；
- **不检查壳有没有真的披露**：`HAS_TOTAL` 只证明**回复带得动**，不证明界面说了；
- **没有改任何一条读**：这一片只建账，不修缺口；
- 移动端与视觉没做。