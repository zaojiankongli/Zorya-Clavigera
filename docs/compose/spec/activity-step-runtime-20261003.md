# 自主一步 R1：本地手动一步的 step/attempt 运行时（2026-10-03）

对应[执行计划](../../spec/sora-overall-plan.md) §11.2 顺序 4 的 **B4**，
按[单步执行设计](companion-step-runtime-design-20260929.md) §12 的 **R1** 子切片交付：
「纯本地手动一步 = 事务提交 + 幂等 + get/cancel，先用本地 memory_curation 验证」。
依赖已在位：A1 来源传播与 Clock（B1）、B2 心跳、B3 生产者、C4 仲裁、E2 同意门。

**本片不宣称自主性。** 没有预算、没有模型执行器、没有调度接入；见 §S8。

## [S1] Problem

R1 之前，「完成一步」这件事只能靠 `ActivityStore.append_contribution` 表达——
它是一次无身份的写入：没有幂等键，重复调用就多一个版本；没有 attempt 概念，
中断与成功无法区分；没有"成功但库里没有产物"这种不可能状态的防线。
于是设计里的 INV-01（一步最多提交一个成功产物）、INV-05（产物/revision/回执同事务）
在代码里没有对应物。

更关键的是**授权时序**。`append_contribution` 在自己的事务开头检查一次同意；
如果检查通过之后、提交之前用户撤权，这次写入照样写入数据库。
B2 的同意门是"每次写入检查一次"，但它防不住"检查之后才撤权"这个窗口。

## [S2] Design

新增 `core/src/sora/application/activity_execution.py`，把"一步"分成三层：

```text
StepCommand（校验后的请求，规范化 + digest）
  → StepService.execute：同事务写 step + 首个 queued attempt（幂等键唯一）
  → _run_attempt：事务内置 dispatched → 事务外跑执行器 → 事务内重验并原子提交
  → StepSnapshot（权威投影，由当前 attempt + step 的完成/取消列派生）
```

### 标识分离（设计 §4.1）

`step_id`（逻辑步骤，跨重启稳定，成功后不可再执行）
与 `attempt_id`/`attempt_no`（一次尝试）分开存。
重试是新 attempt；已成功的 step 任何路径都只会返回原产物。

### 把不变量压进 SQLite，而不是压进 Python

迁移 `0032_activity_step_runtime` 建三张表，并加两个约束：

- `UNIQUE(project_id, actor, idempotency_key)`：同键同摘要重放原 step，
  同键异摘要报 `idempotency_conflict`——幂等是持久的，不依赖进程内去重。
- **partial unique index** `ux_activity_attempts_live ... WHERE phase IN
  ('queued','reserved','dispatched','running')`：一个 step 至多一个在途 attempt。
  终态行离开索引，所以下一个 attempt 不需要先删约束。
  这条在测试里被直接验证（RT-04），即使绕开 Python 侧的守卫也成立。

### 授权戳与"重验"（INV-02/INV-03）

`AuthorityStamp` 记录受理瞬间的 `maintenance_consent_id` /
`runtime_instance_id` / `expected_project_revision`。
**提交前在同一事务内重读**，逐条比对：

1. 同意账本最新行 id 与 stamp 不同 → `consent_required`。
   撤权后又重新授权，新 grant 是**新权威**，不能复活在途结果。
2. 项目 revision 与 stamp 不同 → `revision_conflict`（retryable）。
3. step 已有 `completed_artifact_id` → 直接返回原产物，不加版本。
4. step 已 `cancelled_at` → `cancelled`，不落产物。
5. attempt 已终态 → 终态不可被拖回 running。

第 5 条的 `UPDATE ... WHERE phase = 'dispatched'` 是"迟到 chunk 不能把终态改回
running"的实现位置；第 3 条的项目 revision 用 `UPDATE ... WHERE state_revision =
:expected` 并断言影响 1 行，竞争者赢时整个事务回滚，不覆盖对方工作。

### 为什么默认执行器是本地的

`LocalCurationExecutor` 只读项目已有的贡献/问题/决定，产出一条汇总贡献。
**它的签名里没有模型端口**——零 Provider 在这条路径上是结构性质，不是约定。
产物正文里明写「本次为本地整理：只汇总项目内已有内容，未生成新的创作」，
所以读的人能分清"整理"和"她读了/写了什么"。
模型执行器是 R2，必须带原子预算与受限端口一起进来，不是改这个。

### 快照不泄漏授权戳

`StepSnapshot` 不含 stamp 与任何 provider 细节：stamp 是运行期守卫，
UI 持有它没有意义（测试固定了字段集合）。

## [S3] Scope / Out of Scope

**做**：step/attempt/budget 三表迁移、StepService（execute/get/cancel/recover）、
本地执行器、三条 IPC 命令、协议生成物、14 条测试。

**不做**：模型执行器、预算占用与结算逻辑（表已建，R2 填）、
心跳/自主调度接入、retry 命令、投影事件推送、UI。
`activity_budget_entries` 本片**只有表没有写入路径**——这是有意的：
先有 schema 再有语义，比先写半套预算逻辑更好。

## [S4] Files

- `core/src/sora/store/db.py`：迁移 ID `0032_activity_step_runtime` +
  `_apply_0032_activity_step_runtime`（三表 + 5 索引 + 2 CHECK 约束）；
- `core/src/sora/application/activity_execution.py`（新）：`StepError`、
  `AuthorityStamp`、`StepCommand`、`StepSnapshot`、
  `ActivityStepExecutor` 协议、`LocalCurationExecutor`、`ActivityStepService`；
- `core/src/sora/protocol/messages.py`：`project.step.execute|get|cancel`；
- `core/src/sora/ipc/server.py`：`CoreContext.steps` + 三个 handler；
- `core/src/sora/app.py`：装配 `steps`（共用 B1 的 clock）；
- `packages/protocol/src/envelope.ts` + `schemas/` + `fixtures/`：生成物；
- `tests/test_activity_step_runtime.py`（新，14 条）。

## [S5] Evaluation dataset and gates

无新增 eval 数据集。本片是运行时契约，判定靠单测的 RT 编号断言
（RT-01/02/03/04/05/07/09/10/11/13 的可离线部分）+ 全量回归。

## [S6] Performance evidence

未做独立性能测量。诚实说明：本片新增的每步提交是**一次事务内的固定语句数**
（3 条读 + 4 条写 + 2 条 UPDATE），与项目历史长度无关，因此没有随时间增长的
热路径；`activity_steps` 的查询索引是 `(project_id, created_at)`。
按仓库约定此处不写毫秒断言——若后续要固定，用 SQL 条数与查询计划。

## [S7] Verification（实际执行结果）

| 检查 | 结果 |
| --- | --- |
| `uv run pytest -c pytest.ini ../tests/test_activity_step_runtime.py` | **14 passed**：单产物+revision 恰增 1；同键重放同产物且版本不增；同键异摘要 conflict；revision 过期拒绝对应 `revision_conflict`(retryable)；撤权后 companion 步被拒；**撤权→重授不复活在途结果**；迟到 cancel 不删已提交产物；queued 步取消零产物；重启把 dispatched 判为 interrupted 且不补写；同 step 第二个在途 attempt 被 SQLite 拒绝；执行器抛错/空产物都是 failed 而非成功；normalize 拒非法请求且零行写入；快照字段集合不含 stamp |
| `uv run ruff check src ../tests scripts ../scripts` | All checks passed |
| `uv run python scripts/generate_protocol.py` | schema/TS/fixtures 已重生成，`envelope.ts` 含三条新命令 |
| `uv run python scripts/doc_claims.py` | **DOC_CLAIMS_OK**（首跑 FAIL：新增迁移使迁移计划 31 项，交接文档仍写 30；已更新该数字并说明来源） |
| `uv run python scripts/eval_shared_project_lifecycle.py` | **13/13 PASS**（SP-13 首跑即绿） |
| 邻近回归 `test_companion_project / test_life_loop / test_initiative_producers / test_shared_project_lifecycle / test_clock_injection` | **31 passed** |
| 全量 `uv run pytest -q` | **1527 passed / 9 skipped / 3 xfailed / 3 failed**（3 条为既有失败，见下） |

### 既有失败（不由本片引入，已用 stash 对照证明）

全量剩 3 条失败，全在 C1 记忆检索评测：
`test_evaluation.py::test_open_retrieval_offline_profile_gates_and_keeps_abstain_veto`、
`test_evaluation.py::test_eval_all_memory_quality_reports_stable_temporal_case_and_metrics`、
`test_runtime_memory_lifecycle_eval.py::test_eval_all_runs_real_runtime_memory_lifecycle`，
均为 `c1-memory-retrieval-quality: expected 15 cases, parsed 8`。

**对照方法**：把本片的 6 个文件 `git stash` 掉后重跑
`eval_all.py --only c1-memory-retrieval-quality`，**同样报 `expected 15 cases, parsed 8`**，
所以是接手前工作区里 `retrieval.py` / `evaluation.py` 的既有状态，不是本片引入。
按 §P0 的要求，这类失败应归为「既有问题」而非「新引入」，本片不代为修复——
它属于 C1 检索质量这条正交线，需要单独判断是数据集声明还是解析器的问题。

### 实现过程中被测试抓到的三个真问题

不是笔误，记录下来因为它们都是"看起来对"的写法：

1. **`validate_contribution` 返回三元组**，我按二元组解包，异常被
   `_fail` 兜住后报成 `invalid_request`——一个真实的类型错误被伪装成
   合法的业务拒绝。教训：兜底分支会掩盖上游错误。
2. **`_run_attempt` 从 step 行重建 command 时丢了 `input_refs`**，
   于是 companion 步在提交时拿不到来源证据，被既有守卫拒掉。
   修正后改为**以 step 行为准**重建（attempt 可能被后续进程接手，
   内存里的对象不是权威）。
3. **同意"变了"和"项目动了"原本共用一次检查**，导致撤权后重授被报成
   `invalid_request` 而非 `consent_required`。分成 `_current_consent_id`
   单独前置比较后才拿到正确原因码——原因码是给调用方决定能否重试用的，
   报错等于把决策依据藏起来。

## [S8] Limitations / not accepted

- **不宣称"她在自己做事"**：本片没有任何调度入口。心跳回调（B2）仍只跑 B3
  生产器；由节拍发起自主一步是 B4 的后续切片，需要先有预算语义。
- **不宣称原子预算**：`activity_budget_entries` 只有表。R2 必须同时带来
  预留/结算与"未知消耗不退"的记账，否则付费路径无法上锁。
- **不宣称 exactly-once**：本地最多一次成功可验证；远端计费最多一次
  **不能**由客户端保证，R2 的适配器要显式承认这一限制。
- **project.step.state 暂为请求/响应式**（返回快照），不是设计 §9 设想的事件
  推送。事件需要 seq 与重连语义，属于 R3。
- **retry 命令未实现**：`cancelled` 的 step 不可复活是设计要求，但
  `project.step.retry` 需要 `expected_attempt_id` 校验，留给 R2/R3。
- 恢复路径（`recover_interrupted`）**已实现但未在 `app.py` 启动时调用**——
  接线属于 B4 后续；单测直接调用它验证分类正确。
- 真模型、干净机、原生双窗、签名照旧未验收，本片不改这些边界。
