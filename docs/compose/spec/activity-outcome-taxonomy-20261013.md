---
feature: activity-outcome-taxonomy
status: implemented
updated: 2026-10-13
implementation-baseline: e83489e
implementation-state: verified-full-suite
---

# §12 活动结果分类：一个判读层，不是第二套执行器

归属[路线图 11.5](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
[goals-life-v1 §12](../../spec/goals-life-v1.md) 。

precedent：生活轴三片 Needs(§2) / Agenda(§7) / Energy(§8) 已由
`energy-load-20261013.md` 收口并全量验收。

## 1. 先核实现状：§12 的七项一个都没有

`grep artifact_created|no_meaningful_progress|goal_progress` 在
`core/src/sora` 下**零命中**。执行器当前只有两个终局：

- `_succeed(...)` —— 写 artifact + 项目 revision + `phase='succeeded'`
  （activity_execution.py:1594）；
- `_fail_in_conn(...)` —— 非成功的终局，按 `PHASE_FOR_REASON` 落
  `failed` / `cancelled` / `interrupted`（:1636）。

也就是说：**执行层已经把「成功/失败」记对了，但从不说明这次活动
「产出了什么类别的结果」**。§12 的七项是**分类**，不是**状态**——
把它们塞进 `activity_attempts.phase` 会把两个正交维度揉成一列，
而 phase 已被 partial unique index 与 `PHASE_FOR_REASON` 语义占用
（「一次只允许一个在途尝试」靠的就是它）。

**结论：不加列、不改 phase、不动执行器的事务不变量。** 新增一个
**判读层**：读已有的 step/attempt/artifact 事实，按 §12 的七项产出
**一个分类 + 证据**，不写任何新事实。

## 2. §12 的另一半同样没有消费者

§12 原文：「结果进入 Evidence，再由 Memory/Appraisal 处理。」

这半句**不能由本片兑现**，理由是硬的：`cognition/sources.py` 的
`SOURCE_PROPAGATION_RULES` 是 A1 边界——新增来源必须配传播规则，
而 Memory/Appraisal 的消费路径要动的是检索预算（LIFE-04 刚量的
`context_recall == 1.0`）。在还没有第二类 outcome 的实测读数前就接
下游，等于把一个**没人见过的分类**接进记忆热路径。

**本片只到 Evidence 的边界为止**：分类结果落 `activity_attempts`
侧的一个既有可写面（见 §3.1），并明确记录「Memory/Appraisal 尚未消费」。
这与 §12 的顺序一致：先有分类，才有消费者。

## 3. 契约

### 3.1 `classify_outcome()`（`core/src/sora/application/activity_outcome.py`，新文件）

分层：application(L3)，与 `activity_execution.py` 同层。只读。

```python
OUTCOME_KINDS = frozenset({
    "artifact_created", "knowledge_candidate", "question_opened",
    "goal_progress", "goal_completed", "blocked", "no_meaningful_progress",
})

async def classify_attempt(conn, *, attempt_id: str) -> dict[str, Any]
```

- **纯读**：只 `SELECT` `activity_attempts` / `activity_steps` /
  `project_artifacts` 三张既有表。不 INSERT/UPDATE。
- **七项闭集**且**恰好一项**（primary）；无法判定时必须落到
  `no_meaningful_progress`——**分类不允许返回 None**。
  「不知道」不是一个合法的结果类别，§17「一个目标失败后能记录原因
  而非伪装成功」要求失败也要有名字。
- 判据全部来自**已落盘的事实**，禁止从 prose 猜：
  - `phase='succeeded'` 且有 `result_ref` → `artifact_created`
  - `phase in {failed, interrupted}` 且 `reason_code` 属于
    「预算/隐私/授权/前台抢占」族 → `blocked`（**不是** failed 的
    别名：blocked 表示外部约束，failed 表示它没work）
  - `phase='cancelled'` → `blocked`
  - 其余终局 → `no_meaningful_progress`
- `knowledge_candidate` / `question_opened` / `goal_progress` /
  `goal_completed` **本片不判定**：它们各自需要一个下游消费者
  （记忆抽取 / 未决问题 / 目标进度），现在判了也没有读者。
  它们留在闭集里以保持 §12 的契约完整，但 `classify_attempt`
  **当前永远不会返回**它们——并在返回里带
  `unclassified_supported: False` 让壳知道这不是漏判。

**为什么保留一个永不返回的分支**：§12 的七项是**给实现的契约**。
把它们裁到只剩四个可判的，等于把契约改小；本片选择**声明全集、
诚实标注当前覆盖范围**，让下一片（接 Memory/Appraisal）能直接填上，
而不是重新讨论该不该有这一项。

### 3.2 IPC

`ACTIVITY_OUTCOME_GET = "activity.outcome.get"` →
`ipc/handlers/project.py` 的 `HANDLERS` 表，回 `activity.outcome` 事件。
协议 TS 重生成。

### 3.3 不做

- 不加列、不加迁移、不改 `phase` 语义、不碰 `_succeed`/`_fail_in_conn`。
- 不接 Memory/Appraisal（§2 的理由）。
- 不判定 §12 中四项无消费者的类别（§3.1）。
- 不让 Activity 直接宣布人格成长（§12 原话，AGENTS 硬约束）。

## 4. 验证计划（预注册数字）

1. `tests/test_activity_outcome.py`：七项闭集自检、**任一终局都有分类**
   （参数化覆盖 succeeded/failed/cancelled/interrupted 四相 × 代表性
   `reason_code`）、`blocked` 与 `failed` 的判据分别被正例钉住、
   **分类是纯读**（跑完前后三张表的行数与内容逐字一致）、
   未落盘的事实不编造分类。
2. **负对照**：把 `blocked` 的 reason 族删一个 → 对应用例红；
   让 `classify_attempt` 在未知 phase 上返回 `None` → 闭集用例红。
3. 既有回归：`test_activity_step_runtime`、`test_shared_project_lifecycle`、
   `test_architecture_layers`、`test_ipc_dispatch`、`test_protocol_surface`、
   `test_adr_tables`、`test_ddl_single_source`。
4. 门：定向 pytest → 全量 pytest → ruff 全范围 → `doc_claims.py`
   （迁移计数必须**仍为 42**）→ `generate_protocol.py` 零漂移 →
   `perf_all.py --quick`。

## 5. 风险

- **分类与 phase 打架**：若同一事实能被两个类别解释，本片**只取
  primary 一项**，不产出多标签——多标签会让「这次活动产出了什么」
  重新变成需要读者去猜的东西。
- **`blocked` 吞掉 `cancelled`**：`cancelled` 语义是「用户说停」，
  但从**结果**看它确实什么都没产出，因此归 `blocked`；phase 仍留在
  `cancelled`，两个维度各说各的，UI 读 phase、判读读 outcome。
- **把「读不到」当「没产出」**：读失败一律 `no_meaningful_progress`
  是错的（它在撒谎）。本片要求读失败**抛错**，由 IPC 转 error 事件，
  不产出分类。

## 6. 实现记录

### 6.1 落地清单

| 件 | 位置 |
|---|---|
| 判读层 | `core/src/sora/application/activity_outcome.py`（新文件，纯读） |
| 服务入口 | `activity_execution.py::ActivityStepService.classify`（不暴露 `_engine`） |
| IPC | `ACTIVITY_OUTCOME_GET` / `ACTIVITY_OUTCOME_STATE` + `handlers/project.py` |
| 测试 | `tests/test_activity_outcome.py`（21）、`test_activity_step_ipc.py`（+4） |

### 6.2 三处与预案不同的地方

1. **`input_refs` 而非 `source_evidence_ids`**：我第一版按名字猜了
   `StepCommand.source_evidence_ids`，18 条用例当场 `TypeError`。真字段是
   `input_refs: tuple[dict, ...]`（activity_execution.py:268）。**用例失败
   在构造期，不是在断言期**——所以读数可信，没有一半用例假绿。
2. **`classify` 挂在服务上而不是 ctx**：handler 拿不到 engine，service 的
   `_engine` 是私有的。让 handler 直接摸 `ctx.steps._engine` 会把封装
   破在 IPC 层，因此给服务加了公开方法（:1691）。
3. **判读层复用执行器的 `NON_TERMINAL_PHASES`** 而不自己抄一份
   「没结束」的相集合。两处各写一份时，加一个相就会让判读层把在途的
   尝试误判成终局——这是那种不报错、只是慢慢说谎的漂移。

### 6.3 预案 §3.1 的一处收紧：失败终局不许凭空成功

预注册的判据里 `phase='succeeded'` 直接给 `artifact_created`。实现时补了
一条：`succeeded` 但 `result_ref IS NULL` 时**不**给 `artifact_created`，
而是 `no_meaningful_progress`。INV-01 说 succeeded 必有真产物；万一两者
不一致，说「产出了产物」就是断言了一件假事。有用例钉住（改 `result_ref`
为 NULL 后分类回落）。

### 6.4 Verification

- `tests/test_activity_outcome.py` **21 passed**：七项闭集逐字核对、
  `PENDING_CONSUMER_KINDS` 与 `UNCLASSIFIED_SUPPORTED` 恰好互补且不交、
  成功带真 artifact、**`provider_failed` 不许躲进 `blocked`**、
  §17「失败也要有名字」、四个终局相各出一类、
  `BLOCKED_REASONS` 逐条参数化（7 条）、
  succeeded 无产物不认领、成功无产物回落、
  **纯读**（三张表逐字比对前后一致）、
  未知 attempt 抛错、未结束 attempt 抛错、读面自报覆盖范围。
- `tests/test_activity_step_ipc.py` **+4 passed**（该文件全 17 passed）：
  真 WS 上 `activity.outcome.get` 可达并回 `activity.outcome`、
  未知 attempt 是 error 而非编造类别、无 runtime 答 `unavailable`、
  缺 `attempt_id` 答 `invalid_request`。
- **全量 pytest 2158 passed / 10 skipped / 3 xfailed**（556s），零失败。
- ruff 0.16.8 全范围 `All checks passed!`。
- `doc_claims.py` **DOC_CLAIMS_OK**，**迁移计数仍为 42**——不建表的实证。
- `generate_protocol.py` 已重生成；`perf_all.py --quick` **PERF_ALL_OK**
  （8 步 19.5s）。

### 6.5 一次假红的追查（结论：门本身可信）

首轮 `perf_all.py --quick` 报 `GATING FAILURES: protocol-drift`，但
`protocol_drift.py` 单跑是绿的。按「改了测量脚本要先证明门真的生效」的
纪律做了正对照：手动把 `envelope.ts` 篡改成一行注释，门**确实**报
`PROTOCOL_DRIFT_FAILED` 并指名该文件——门有效。随后连跑三次全
`PROTOCOL_DRIFT_OK`。

真因是我自己的操作顺序：该次运行发生在 `git stash pop` 刚把工作区改回来、
`packages/protocol` 处于新旧混合状态的那几秒里，而 `protocol_drift.py`
是**就地重生成再前后比对**（它自己的注释解释了为什么没有 `--out`）。
**不是产品缺陷，也不是门的缺陷**；但它记在这里，因为下一次谁在
「刚 checkout 完」的时刻跑门，会看到同一个假红。

### 6.6 未做（明确不冒充）

- **Memory/Appraisal 尚未消费**：§12 后半句没做，理由见 §2（A1 来源传播
  + LIFE-04 预算）。因此本片**没有任何检索侧改动**。
- **四类无消费者不判**：`knowledge_candidate` / `question_opened` /
  `goal_progress` / `goal_completed` 永不返回，读面用
  `pending_consumer` 明示。下一片接下游时直接填。
- **壳侧无读面**：`activity.outcome.get` 可达、协议已生成，UI 属 D2。
- **无真实 Provider 下的抽取准确率**：本片不涉及抽取，不冒充。