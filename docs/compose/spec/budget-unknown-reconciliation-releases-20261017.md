---
feature: budget-unknown-reconciliation-releases
status: implemented and verified (§5)
updated: 2026-10-17
baseline: 未提交工作树
---

# 保险库那道缝之外：预算账本里"只知道要占用、永远没人能释放"的一次性预算

## 1. 由来：继续用"哪些值写进去、读出来，却没有代码执行"去扫

第 14 轮的判据是"配置项写进库、被 SELECT 出来，却没有任何一行代码执行它"。
本轮把同一个动作搬到**状态机**上，判据换成：

> **哪些状态是代码会写进去的，却没有一条路径能把它写出来？**

扫法是列出所有"写入某状态"和"读该状态"的调用点，再问**生产代码里谁负责收尾**。
在 `application/activity_budget.py` 上直接命中：

| 方法 | 写什么 | 生产调用者 |
|---|---|---|
| `mark_unknown()` | `accounting_state='unknown'`（占用不放） | **3 处**（超时/崩溃/取消，`activity_execution.py` 1346/1374/1410、`runs.py:743`） |
| `reconcile()` | 人类校对后释放 | **0 处**（只在 `tests/test_activity_budget.py` 里被调） |

而 `mark_unknown` 的 docstring 与规格 §"unknown 不是 released"都写着同一句：
**"占用直到人类校对"**（`activity-model-budget-20261003.md` 第 70 行："超时/崩溃后可能
已计费，唯一安全的读法是继续占用"）。也就是说：**占用是对的，但"人类校对"那条路
从来没接通**。

## 2. 实测：stranding 是真的，而且比"没接通"更糟

探针（真实引擎，`request_count` 上限 5）：

```text
after a0: held=1
after a1: held=2
after a2: held=3
after a3: held=4
after a4: held=5
sixth reserve ok? False  reason: budget_exhausted
```

5 次超时把日预算占满，第 6 步被拒——**而这些尝试一次都没有真正计费**。
日预算被"不确定性"回满的反面：被不确定性**吃光**。

更糟的是，**即使手动调用 `reconcile()` 也释放不了**。原因是一个 scope 错位：

```text
('x1','request_count','act',          'unknown', 1,   0)
...
('x1','request_count','reconciled:act','settled', 1,   1)
snapshot(act).held       : {'request_count': 1, ...}   <- 仍然占用
snapshot(reconciled:act) : {'request_count': 1, ...}   <- 又记了一笔
```

`_encumbered()` 按 `scope` 过滤汇总，而 `reconcile()` 把校对结果写进**另一个 scope**
（`reconciled:<scope>`）。于是：

1. 原 `unknown` 行**永远**留在 `act` 里继续占用；
2. 校对反而在别处**又记了一笔**，同一 attempt 被双重计数。

这个 `reconciled:<scope>` 不是随手写的——规格 §S7 第 174-175 行记着它的来历：
原来的 `INSERT ... SELECT` 撞上了 `ux_activity_budget_entry` 唯一索引，于是"改为写入
独立的 `reconciled:<scope>`"。**那次修的是崩溃，代价是把语义修坏了。**

## 3. 第二个缺陷：报出来的数和实际执行的数不一致

修完释放后仍有残留，于是继续追，发现 `settled` 行在两个读取方那里规则不同：

- `snapshot()`（给人看的）：`SETTLED → charged`
- `_encumbered()`（`reserve` 真正执行的）：`SETTLED → max(reserved, charged)`

实测（人类校对后只花了 10 token，但预留在账上是 100）：

```text
snapshot(act).held : {'input_tokens': 10, ...}        <- 界面说 10
reserve 100 tok with cap 110 -> budget_exhausted      <- 执行按 100 拒绝
```

**界面说还剩 100，但下一步按 100 被拒**——`10+100=110 ≤ 110` 本该通过。
规格 §S7 第 168-169 行早就点过这个失效模式："`snapshot` 用 `max(reserved, charged)`，
于是向下结算被吞掉……**日预算被静默收紧**。" 也就是说这条 bug 当年被**记录过**，
但只修了 `snapshot` 一侧，`_encumbered` 那一侧留了下来。

## 4. 修法

**（a）`reconcile()` 就地结算原行，另立审计行。**
原 `unknown` 行 `UPDATE ... SET accounting_state='settled', charged_units=..., settled_at=...`，
`_encumbered` 读的就是 `accounting_state`，于是占用立即释放；**不确定性仍然可读**：
`reserved_units` 保留原预留数、与人类给的 `charged_units` 并列，`settled_at` 有戳。
就地改状态不需要第二个键，唯一索引自然满足——所以**不需要**再用另一个 scope 绕。
校对记录仍写 `reconciled:<scope>`，但状态是 `released`：那个 scope 不被
`_encumbered` 汇总，正适合放"关于一次决定的证据"而不是"又一笔费用"。

**（b）把"一行占用多少"收成一个 `_held_units()`，两个读取方共用。**
`reserved→reserved`、`unknown→max(reserved, charged)`（不确定**不可**被读回成容量）、
`settled→charged`（向下结算是设计里的退款）、`released→0`。这样"给人看的数"与
"实际执行的数"在结构上不可能再漂移。

## 5. 验证

**修前/修后（同一探针）**：

| 检查 | 修前 | 修后 |
|---|---|---|
| 5 次超时后的占用 | 5 | 5（占用本身正确） |
| 第 6 次预留 | 拒绝 | 拒绝（就该拒绝） |
| 诚实校对（实际花费 0）后 | **仍然占用 5** | **占用 0** |
| 校对后的下一次预留 | 仍拒绝 | **通过** |

**变异验证 5/5 全杀**（`test_activity_budget.py`）：

| 变异 | 捕获者 |
|---|---|
| MUT1 `reconcile` 不释放（=原缺陷） | `test_reconcile_appends_rather_than_overwrites` |
| MUT2 `settled` 又用 `max(reserved, charged)` | **3 个既有测试** |
| MUT3 `unknown` 不再占用（不确定性可退回） | 3 个测试 |
| MUT4 `reserved` 按 `charged` 占用 | 3 个既有测试 |
| MUT5 `released` 仍占用 | `test_release_returns_capacity_but_only_for_undispatched_work` |

MUT2 被**三个既有测试**抓住，说明第 2 个缺陷改的是真实的共享行为，不是只让新测试变绿。

`test_reconcile_appends_rather_than_overwrites` 从"`unknown` 与 `settled` 并存"
改成"就地 `settled` + 审计行 `released` + 保留数与校对数都可读 + 占用已释放"。
**原测试的盲区值得记**：它只断言"每个 attempt 的状态集合里同时有 unknown 和 settled"，
这在"占用永不放、校对另记一笔"的实现下**照样通过**——它验了审计轨迹，没验释放。
这正是第 14 轮 MUT3 暴露过的同一类盲区：**只看形状、不看后果的断言**。

全量 pytest：见交接 §6.138。

## 6. 未做与边界

- **`reconcile()` 仍然没有生产调用者，也没有 IPC 入口**。本轮只让它**正确**，
  没有把它接到任何 UI/命令上——"谁来触发人类校对"是产品决策（第 181 行规格把
  "预算接入 UI/设置"列为 not accepted）。**所以今天仍然会 stranding**：
  不同的是，此刻它是**一个明确的、可修的产品缺口**，而不是一个连调用都不生效的死路。
- **`note` 参数仍不写入数据库**：`activity_budget_entries` 没有该列，加列要迁移。本轮把
  "不存"写成显式代码 + 测试，而不是留一个下划线丢弃。
- 未做真实超时链路的端到端验证（探针直接调 `mark_unknown`，与
  `activity_execution.py` 三处失败的调用形态一致，但没有真跑一次超时 step）。
- 未改 `unknown` 的"永不自动释放"策略——那是设计，且是对的。
