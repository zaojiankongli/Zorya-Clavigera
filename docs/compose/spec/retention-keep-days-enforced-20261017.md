---
feature: retention-keep-days-enforced
status: implemented and verified (§5)
updated: 2026-10-17
baseline: 未提交工作树
---

# `keep_days` 一直是死列：保留策略有一个设计好、但从未生效的维度

## 1. 由来：换一条判据去扫

前一轮的收获是**"把上一轮的根因抽成判据，再拿它扫全树"**（`_db_key()` 那道缝，
扫出第二个实例）。本轮对另一个域用同一个动作，判据换成：

> **哪些"配置项"是写进了库、也读出来了，却没有任何一行代码真正执行它？**

扫法是列出所有**被 SELECT 出来但没被使用**的列。第一个命中的是
`cognition/reflection.py::apply_retention`：

```python
for name, max_rows, _keep, enabled in pols:   # <- _keep 带下划线，从没用过
```

`keep_days` 是 `retention_policies` 的正式列（建表默认 365），由 `_DEFAULT_POLICIES`
写入，被 `apply_retention` 选出来——然后绑给 `_keep` 丢掉。**改它不会有任何效果，
也不会有任何报错。**

## 2. 这不是"可以不做"，是"写了没做"

`docs/spec/retention-capacity-v1.md` §6 原文要求：

> - 最近窗口保留完整 trace。

`cognition/reflection.py` 自己的注释也写着：

> Trace tables follow the retention spec §6: **a recent window keeps full traces**

也就是说**时间窗口是设计的一部分**，`keep_days` 就是它的种子参数。它对操作者可见
（库里的列、有默认值），改它却是静默无效——这正是第 10 轮心跳 ACK 那一类缺陷：
**以为在跑，其实没跑**。

实测（修正后的探针，见 §4 的坑）：

```text
policy asserted as (max_rows, keep_days): (1000, 1)
policy after apply: (1000, 1)
active rows after apply_retention: 2 (started with 2, all from 2020)
VERDICT keep_days had an effect? False
```

把 `keep_days` 设成 1 天、库里全是 2020 年的行，一行都没被处理。

## 3. 修法：让年龄规则**骑在同一条处理路径上**

关键约束是既有的保留契约，不能因为加一个维度就破掉：

- **reflections 只能 archive，不能 delete**（用户记忆）；
- **evidence 是 append-only，永不因容量/年龄被删**；
- trace 是**派生诊断**，可以 trim。

所以年龄规则**不新增删除语义**，只是并进每个 policy 已有的那个分支。两条实现要点：

**（a）时间列按 policy 指名，不能假定 `created_at`。** `evidence_events` 根本没有
`created_at`（它用 `occurred_at`/`recorded_at`），一句通配的 `WHERE created_at < ?`
会在**最不能被动的那张表**上抛错。于是 `_POLICY_TARGETS` 多一列 time column，
`None` 表示"该策略没有年龄规则"：

```python
"evidence":       ("evidence_events", "id", "observe", None),
"reflections":    ("reflections", "reflection_id", "archive", "created_at"),
"retrieval_trace":("memory_retrieval_traces", "id", "trim", "created_at"),
"commit_trace":   ("commit_traces", "id", "trim", "created_at"),
```

**（b）'要删多少'是一个集合运算，不是两个余量的最大值或和。**
要处理的行是 `(超容量) ∪ (超期)`，而**两类都在最旧那一端**，所以"取最旧的 n 行"
就等于这个并集。`n` 收在一个 `_surplus_count()` 里，archive 与 trim 共用
（第 13 轮文档里记下的"判据复制粘贴"隐患，这里顺手收成一处）：

```python
capacity = max(total - max(max_rows, 0), 0)   # 超容量的那部分
return max(capacity, max(aged, 0))            # 并集 = 两者取大
```

**为什么不是 `overflow + aged`**：旧行往往**就是**超容量的那些行，相加会重复计数，
删掉策略承诺保留的近期行。这条有专门的参数化测试固定住。

**为什么不是过滤子查询**：若在 trim 的 `SELECT ... LIMIT` 里加 `WHERE created_at < cutoff`，
那么"只是超容量、但没有超期"的行一行都匹配不到，trim 静默什么都不做。

## 4. 过程中踩到并修掉的三个坑（都是本轮自己造的）

1. **探针把策略写在默认值被重置之前。** 第一版探针先 `UPDATE keep_days=1` 再调
   `apply_retention()`，而它内部先跑 `ensure_defaults()` 把策略恢复成 `(200, 365)`——
   于是读数测的是默认值，"`keep_days` 无效"这个结论**即使对也是错的原因**。
   改成：先 `ensure_defaults()`，再写，**读回来断言**，再 apply。这正是 AGENTS.md
   里"改数据之前把目标读回来断言一次"那条。
2. **两个断言方向反了。** `keep_days=3650`（十年）下 2020 年的行**在窗口内**（距今
   ~6.8 年），所以"应该被清掉"的前提是错的；单调性也不是"相等"而是**"更长窗口不会
   更少保留"**（单边比较）。两个测试的名字/断言都改了，并在 docstring 里写明为什么
   10 年窗口在这里**不能**用。
3. **`limit` 用错算法，打破两个既有测试。** 先写成 `max(overflow, aged)`，
   `max` 在"全部超期"时会把整表清空。改法见 §3(b)。**这两个既有测试
   （`test_trace_tables_are_trimmed_to_the_newest_rows`、
   `test_trim_handles_a_backlog_larger_than_the_parameter_limit`）正是本轮
   MUT6 的捕获者**——它们是真实的护栏，不是过时的噪音。

另有一处**既有测试夹具的问题**：`test_trim_handles_a_backlog_larger_than_the_parameter_limit`
用零填充计数器（`"00000000"`）当排序键，**那不是时间戳**；年龄规则一生效，40000 行
全部比较为"超期"，于是这条测试测的变成了年龄规则而不是它要测的参数上限。
改成真实 ISO 时间戳（同一天内严格递增、全在 30 天窗口内），并已单独验证
40000 行**严格递增**且**全部在窗口内**。

## 5. 验证

**探针（真实引擎）**：`keep_days=1` 时 2 行活跃 → 0，动作 `archive count: 2`
（归档而非删除）；`keep_days=0` 时不动任何行；evidence 计数不变。

**六项安全性质**（`_ageprobe.py`）：reflections 只 archive（`total` 始终为 4）、
已 `invalidated` 的行不被改写、evidence 不动、trace 被 trim、
`keep_days=0` 关闭规则、窗口内的行保留。

**新测试**：`tests/test_retention_keep_days.py` 共 **19** 项
（6 个行为测试 + 11 个 `_surplus_count` 参数化用例）。
保留相关三套 **30 项全绿**。

**变异验证：6/6 全部被杀**（`_mutharness.py`，附在 dist 下运行后已删除）：

| 变异 | 结果 |
|---|---|
| MUT1 年龄规则永不触发（=原缺陷） | 6 项红 |
| MUT2 cutoff 方向翻转 | 28 项红 |
| MUT3 给 evidence 挂年龄规则 | 2 项红（只有 evidence 那条） |
| MUT4 `keep_days=0` 当成"清空" | 2 项红（只有 0 那条） |
| MUT5 余量用 `overflow + aged` | 8 项红（只有算术那条） |
| MUT6 trim 子查询按年龄过滤 | 4 项红（**两个既有测试**） |

**过程中发现的两个"缺口"，都是先被变异暴露、再补上的**：

- MUT3 一开始**存活**：evidence 是 `observe` 模式（只报数不删），所以"行数不变"
  这个断言在两种实现下都成立。补上对**上报计数**的断言（必须是
  `observe_only` 且 count 0）后才被杀。
- MUT6 第一版**假存活**：那版变异把代码改成了 `IndentationError`，pytest 收集失败、
  没有任何 `FAILED` 行，而harness 的正则只认 `FAILED`，于是把"编译器都过不了"
  记成了"没有测试发现它"。给 harness 补上**导入检查**与**非零退出且无 FAILED 行
  = 检出**两条判据后，MUT6 用一版语义正确的变异重跑，被 4 项测试杀掉。
  **教训：变异测试的harness 自己也会说谎，必须能区分"没被杀"与"根本没跑起来"。**

全量 pytest：见交接 §6.137。

## 6. 未做与边界

- **未做真机目视确认**：修的是真实引擎行为与断言，没有手点桌面应用观察内存面板
  随时间的变化。
- **`keep_days` 仍不对用户可见**：库里可改，但 IPC/壳都没有暴露（`grep keep_days`
  在 `shell/` 与 `*.py` 的 IPC 层零命中）。本轮只让这一列**名副其实**，
  没做"设置里可调"的产品工作。
- **未做冷归档/压缩**：`retention-capacity-v1.md` §3/§7 的热温冷分层与压缩仍是
  detailed-design，本轮只落地了其中的**时间窗口**这一条。
- **`evidence` 依旧没有年龄规则**：这是刻意的（append-only），不是遗漏；
  若将来要对原始证据做冷分片，那是 §3 的独立决策。
- 未在 50k 行以上规模复测年龄规则（既有 40000 行的参数上限测试覆盖了批量删除路径）。
