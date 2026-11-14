# 自主一步 R4：自治接入与前台抢占闭合（2026-10-04）

接[单步执行设计](companion-step-runtime-design-20260929.md) §12 的 **R4**：
「LifePolicy proposal 进入同一 service、无隐式重试」。
承接 [R1](activity-step-runtime-20261003.md)、[R2](activity-model-budget-20261003.md)、
[R3](activity-step-lifecycle-20261003.md)。

**这是 B4 里唯一真正改变产品行为的切片**：此前她只能被用户触发，
现在心跳可以在满足条件时替她走出一步。因此本片的设计重心不在"怎么跑"，
而在**什么情况下绝对不跑**。

## [S1] Problem

R1–R3 建成了完整的一步运行时，但没有任何代码从调度发起 step——
`app.py` 的心跳回调只跑 B3 生产者。于是"她有自己的事在做"（P2）仍未成立：
候选会不断产生，却永远停在被提议的状态。

同时 R3 明确遗留了一个缺口：**前台抢占未接线**。
design §6.2 / B4.3 要求"锁定/撤权优先于用户回合，用户回合优先于自主任务"，
而派发顺序上这一点从未实现。

## [S2] Design

新增 `core/src/sora/application/activity_autonomy.py`，一个函数
`run_autonomous_step(...)`，由心跳 tick 在生产器之后调用。

### 门禁顺序（每条一个 reason code）

```text
enabled → allowed hours → vault → busy (用户回合) → pending tools
  → consent → arbiter (免打扰/展示预算/过期/状态) → 可选中候选 → 一步/tick
```

**"她什么都没做"必须始终有个名字**，所以拒绝原因是一个闭集，
而不是一个布尔值。

### 只执行"可执行"的候选

- **只执行 `project_next_step_stalled`**：它带真实 `project_id` 与
  `next_step_id`，是可执行的工作单元。
- **不执行 `intention_due`**：约定是对**用户**的承诺，默默替她"兑现"
  不等于守约。这类候选留在呈现路径，由 C4 决定何时告诉用户。
- **无 `source_evidence_id` 的候选不执行**（A1 边界）。

### 只推进她自己的项目

`only_companion_projects=True`：共享项目是用户的，不告而推就是替用户花掉
他的项目。

### 前台优先（闭合 R3 缺口）

`busy` 为真 → 零派发，且**候选不被消费**，下一 tick 从零重新决定。
检查两处：心跳自身的 gate（调度层）与本模块（授权层）——
两者不是重复，因为调度 gate 只保证"别在这时候跑"，本模块保证"不该被派发"。

### 确定性选择

按 `(created_at, candidate_id)` 升序。等待更久的候选不应被新来的挤掉；
`candidate_id` 做稳定 tiebreak——同一次生产器 pass 共享一个时间戳，
没有 tiebreak 就等于"刷新一下页面她换了想做的事"（design §14.1 明令禁止）。

### 无隐式重试

一步失败就停在失败；候选仍被消费（否则同一份工作会循环提议）。
重试必须走 `project.step.retry`，那是显式的、计预算的。

### 可追溯

`StepCommand.proposal_id` 现在真的写进 `activity_steps.proposal_id`
（该列从 0032 起就存在但一直没写）。于是"她为什么做这一步"
可以从 step 行本身回答，而不必去日志里猜。
`proposal_id` **不进 digest**——出处不是输入，同一份工作在后来的提议下重跑
不应被当成不同请求。

### 默认

`AutonomyPolicy(enabled=False)`，且 `app.py` 只在 `autonomy_enabled()` 时
才建心跳。两道门独立存在，因为"心跳可以跑"和"她可以花预算"
是**不同的承诺**——合并它们会让"打开提醒"顺带打开付费后台工作。

## [S3] Scope / Out of Scope

**做**：自治策略与门禁、候选选择与确定性排序、前台优先、proposal_id 写入数据库、
`list_proposed` 补 `created_at`、app 装配、15 条测试。

**不做**：UI/设置页暴露自治开关（环境变量，启动级决定）、
"完成后由 C4 决定何时分享"的分享路径（C4 自身）、
兴趣形成/搁置语义（B1/C3）、跨机器恢复。

## [S4] Files

- `core/src/sora/application/activity_autonomy.py`（新）：`AutonomyPolicy`、
  `AutonomyReport`、`run_autonomous_step`；
- `core/src/sora/app.py`：tick 内接自治、策略装配、成功日志；
- `core/src/sora/config.py`：`autonomy_policy_from_env()`
  （`SORA_AUTONOMY_START_HOUR` / `_END_HOUR`）；
- `core/src/sora/application/activity_execution.py`：`StepCommand.proposal_id`
  写入数据库、`available_kinds()`；
- `core/src/sora/application/life.py`：`list_proposed` 返回 `created_at`；
- `tests/test_activity_autonomy.py`（新，15 条）。

## [S5] Evaluation dataset and gates

无新增 eval 数据集。本片判定全在单测：门禁的顺序比正确性更重要。

## [S6] Performance evidence

未做独立性能测量。一次自治 pass 是固定语句数（1 次候选读 + 每候选 1 次仲裁
+ 1 次项目读 + 一个 step），上限 `max_steps_per_tick=1`；
选择排序在内存里对 `LIMIT 10` 的候选做，与历史长度无关。
**未做 50000 行规模审查**——本片不改动保留策略，不触发该门槛。

## [S7] Verification（实际执行结果）

| 检查 | 结果 |
| --- | --- |
| `uv run pytest -c pytest.ini ../tests/test_activity_autonomy.py` | **15 passed**：**开关关闭时零执行**；**用户回合优先**（busy → 零派发且候选不被消费）；待批准工具拦住；允许时段外不工作；密封 Vault 拦住；**共享项目不被推进**；**撤权后不碰她自己的项目**；**到期约定不被静默执行**；无来源候选不可执行；**一步成功且可追溯到 proposal_id**（trigger=autonomous, actor=companion, kind=memory_curation）；重复 pass 不重复执行；**多个候选也只走一步**；**等待更久的候选不被挤掉**；**失败不自动重来**；C4 仲裁未被绕过 |
| B4 全部五组连跑 **5 次** | **每次 67 passed**，无 flaky |
| 邻近回归（倡议仲裁/生产者/共享项目/同意门） | **43 passed** |
| `uv run ruff check src ../tests scripts ../scripts` | All checks passed |
| `SORA_DATA_ROOT=<隔离目录> uv run python scripts/acceptance_smoke.py` | **ACCEPT_SMOKE_OK**（自治装配后 Core 仍正常启动，六类 Provider 全 disabled） |
| 全量 `uv run pytest -q` | **1592 tests / 3 failed / 12 skipped**（junit 精确统计）。3 条失败仍是既有的 C1 评测问题（`c1-memory-retrieval-quality: expected 15 cases, parsed 8`），R1 已用 `git stash` 对照证明与本系列无关 |

### 一个真 bug：排序键一直是空的

`list_proposed()` 原本**不返回 `created_at`**，而我按它排序——
于是每个候选的排序键都是 `None`，实际顺序落到 UUID tiebreak 上，也就是**随机**。
测试表现为"等待更久的候选没赢"，且只在特定数据下暴露。

这正是 design §14.1 禁止的那类失败：**同一状态换一次运行就换一个决定**。
修在源头——`list_proposed` 补上 `created_at` 列。
（顺带确认 `stalled_next_steps` 本身已按 `updated_at` 升序，
所以生产器插入顺序就是停滞程度顺序；是 `list_proposed` 的 `DESC` 把它反了过来。）

## [S8] Limitations / not accepted

- **不宣称"有生活感"**：本片让"她能自己走一步"第一次为真，
  但目标分层明确——首个闭环只证明"能做事且能续做"，生活感要等活动类型、
  稳定选择与自然对话都成立后再评估。
- **不宣称自主默认开启**：默认关闭，且有两道独立门。
- **不宣称分享路径已通**：B4.7 要求"完成后由 C4 决定何时分享，而非必然弹窗"。
  本片只保证"不必弹"，**分享决策本身仍在 C4**，此处未实现。
- **不宣称兴趣形成/搁置**：选择只来自停滞的下一步，没有兴趣探索维度（B1/C3）。
- **不宣称 exactly-once**：本地最多一次成功可验证；远端计费最多一次不能保证。
- `project.step.state` 仍是请求/响应，**不是事件推送**（R3 起即如此）。
- 前台抢占只做到"busy 时不派发"，**未实现"派发中用户发言则中断在途 attempt"**
  （需要一个可取消的 handle 与协调器顺序，仍属 R3 未完成部分）。
- 真模型、干净机、原生双窗、签名照旧未验收。C1 评测的
  `expected 15 cases, parsed 8` 仍是接手前既有问题。
