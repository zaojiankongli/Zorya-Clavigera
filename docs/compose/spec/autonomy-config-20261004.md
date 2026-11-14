# 自治运行时写入口 R12：开关与预算可在运行时决定（2026-10-04）

- 状态：本地验证
- 服务目标：G5（本地可控：暂停/撤权/预算可运行时操作）
- 路线图归属：`docs/spec/sora-overall-plan.md` §11.5（B4 收官项）
- 执行计划：`living-companion-execution-plan-20260929.md` §14.4（预算两本账）、
  `autonomy-status-truthful-20261004.md` §S8（预留的四条实现约束）
- 基线：未提交工作区（B4 R1–R11 之后）；本次授权「自行决策、不中断询问」

## [S1] Problem

R9/R10 做完 `autonomy.status` 只读诊断面后，「她怎么从不自己做事」可以回答了，
但答案指向的每一道配置闸门——开关、允许时段、预算——都只能靠环境变量 +
重启改变。设计文档在 `life-heartbeat-20260929.md:75` 写明该写入口
「等 B4 的产品口径一起做」，`autonomy-status-truthful-20261004.md` §S8 备好了
四条实现约束。本轮按用户「自行做出合理决策并继续推进」的授权落地该口径。

**决策**：开关与预算做成**用户可调的运行时决定**（IPC `autonomy.configure`），
理由：G5 的核心承诺是「我能暂停、纠正、撤权、锁定」——一个只能靠重启撤回的
授权不是撤回；J05/J07（中途中途撤权、勿扰）都要求运行时生效。默认仍是关，
且「心跳是否存在」与「她能否花钱」保持两道独立门。

## [S2] Design

### 账本，与同意门同构

迁移 `0034_autonomy_config_ledger`：`autonomy_config_events` 追加式账本。
每行是一个完整决定：`enabled` + 允许时段（NOT NULL，总是完整覆盖）+
三个预算维度（可空，NULL = 「不在本次决定内」，折叠时继承现值——
绝不把未提及的预算静默变成「无上限」）。按 **rowid** 折叠，
同一 tick 的两个决定按插入序确定性地解决，不靠时钟。

启动时把账本折叠到 env 派生的基线之上：重启后仍按用户最后一次有效决定工作
（B2.5 同款语义），空账本则行为与从前逐字节相同（默认关）。

### 禁用 = 走既有抢占路径（约束①）

`autonomy.configure` 把开关从开改到关时，对 `StepCoordinator` 调
`invalidate(reason="autonomy_disabled")`——与用户回合、Vault 锁定同一条路径。
在飞的尝试在提交时被拒（`foreground_preempted` → `interrupted`），
预留转 `unknown`（调用可能已计费，绝不退款），项目保持 active。
开→开、关→任何值都不碰协调器。

### 预算「不再新增」语义（约束②）

`ActivityStepService.update_budget_limits()` 原子替换上限对象；已持有的
`reserved/unknown` 预留照常占用，下一次 `reserve` 按新上限衡量。把上限降到
低于当前占用 = 拒绝下一步，而不是假装已花的钱回来了。上限为零是合法决定
（一分不花）；负数/非整数在 IPC 层 fail-closed。

### 心跳按需启动（让开关成真）

原来 `LifeLoop` 仅在 env 开启时创建。现在**对象常驻、任务按需**：
`ctx.autonomy_start_heartbeat = life_loop.start`（幂等）+
`ctx.autonomy_heartbeat_running = life_loop.running`。
运行时启用且心跳未运行 → 启动它；禁用**不**停心跳——生产者只产候选、
零 Provider，「提醒」与「花钱」本就是两道门（§14.6：关掉推进 ≠ 别再提醒我）。
tick 从 `ctx.autonomy_policy` **实时**读策略（否则 configure 改完，
tick 还用旧对象——R10 的「诊断面撒谎」换一种方式复活）。
启动时实际开始 tick 的条件：env 开启 **或** 生效策略为开。

### 回执与状态同源

`autonomy.configure` 与 `autonomy.status` 共用 `_autonomy_status_payload()`，
配置回执 = 紧随其后的 status + `last_event`。`autonomy.status` 新增
`heartbeat_running`（None = 未接线）与 `last_event`——
「开了为什么不干活」现在能区分「没有心跳」与「闸门拒绝」。

### 顺带修复的真 bug：自主步骤的预算 scope 一直是错的

`_run_attempt` 从 step 行重建命令时 `trigger` 硬编码 `"manual"`，而
`_budget_scope()` 按命令的 trigger 选 scope——**自主步骤的预算预留自 R2 起一直
记在 manual scope**，设计 §7「自主/手动预算互不挤占」从未生效（自主后台工作
会吃掉用户手动步骤的预算）。修复：SELECT 加 `s.trigger`，重建命令读真实值。
新测试先红（断言 scope=autonomy 持有 1）后绿，即为反证。

## [S3] Scope / Out of Scope

- 不做设置页 UI（自治开关的壳侧呈现属 D2；协议已就绪）。
- 不改 `SORA_*` 环境变量的含义：它们仍是基线/操作员层；运行时决定折叠其上。
- 不把「禁用自主」扩大为「停止提醒」：生产者照跑，C4 照常仲裁呈现。
- 不实现预算对账 UI 与 checkpoint（既有遗留，不变）。

## [S4] Files

- `core/src/sora/store/db.py`：迁移 0034 + `MIGRATION_IDS`（现 33 项）。
- `core/src/sora/application/autonomy_config.py`（新）：`AutonomyConfigStore`
  （record/effective/last_event）、`normalize_hours/normalize_budget_dimension`、
  `heartbeat_should_run`。
- `core/src/sora/application/activity_execution.py`：`update_budget_limits()` +
  `budget_limits` 属性；**trigger scope 修复**。
- `core/src/sora/ipc/server.py`：`AUTONOMY_CONFIGURE` 处理器、
  `_autonomy_status_payload()` 共享、`CoreContext.autonomy_config /
  autonomy_start_heartbeat / autonomy_heartbeat_running`。
- `core/src/sora/app.py`：折叠装配、常驻 LifeLoop、实时策略读取、启动条件。
- `core/src/sora/protocol/messages.py` + `packages/protocol/`（重生成）。
- `tests/test_autonomy_config.py`（新，16 条）。

## [S5] Evaluation dataset and gates

无新数据集。行为由 `tests/test_autonomy_config.py` 固定：折叠/继承/重启持久、
非法值 fail-closed（含 start==end 的空窗拒绝）、WS 往返 + 状态一致、
env 变更后 status 不动（R10 反证模式）、启用恰好启动一次心跳、
禁用抢占在飞步骤（interrupted + 预算 unknown + 项目 active）、
预算降额拒新不退旧、`heartbeat_should_run` 真值表。

## [S6] Performance evidence

未改热路径读取面：tick 频率、SQL 条数不受影响（configure 是用户动作路径，
非每轮路径）。`explain_hotpaths.py` 的门禁范围不涉及本片新表
（账本只在配置变更时写一行）。如后续把 autonomy 纳入每轮热路径需另测。

## [S7] Verification（实际执行结果）

| 检查 | 结果 |
| --- | --- |
| `tests/test_autonomy_config.py` | **16 passed**（trigger bug 修复前 2 failed，构成反证） |
| B4 邻近回归（15 个文件：step/runtime/budget/deadline/preemption/catchup/events/ipc/lifecycle/autonomy/diagnostic/model_call/vault_order/event_seq/share_chain） | **144 passed** |
| ruff（src/tests/scripts） | 全绿（I001 自动修复 2 处） |
| `acceptance_smoke.py`（隔离数据根，自治关） | `ACCEPT_SMOKE_OK` |
| `acceptance_smoke.py`（隔离数据根，`SORA_AUTONOMY_ENABLED=1`） | `ACCEPT_SMOKE_OK` |
| `eval_shared_project_lifecycle.py` | `SHARED_PROJECT_LIFECYCLE_OK 13/13` |
| `doc_claims.py` | `DOC_CLAIMS_OK`（迁移计数 32→33 已同步） |
| 协议重生成 | envelope.ts/schema/fixtures 一致，新增 `autonomy.configure` |

全量 pytest 见当日工作日志。

| 全量 `uv run pytest -q` | **1680 passed / 0 failed / 9 skipped / 3 xfailed**（首跑 1 failed 为 `test_life_loop` 结构固定点的旧启动条件字面量，随语义更新后复跑全绿） |
| `shell_build.py` / `e2e_memory.py`（协议变更约定） | `SHELL_BUILD_OK` / `SHELL_E2E_OK`（真实 Core + WS，11 步） |

## [S8] Limitations / not accepted

1. **设置页 UI 未做**：`autonomy.configure` 协议已就绪，壳侧开关/预算面板属
   D2 的授权链呈现（含「维护项目/自动推进/允许联网与预算」的区分展示）。
2. **抢占不取消网络请求**（既有设计）：被禁用打断的一步仍可能跑完并计费，
   只是结果被拒、费用记 `unknown`。
3. **账本无审计查询命令**：`last_event` 够诊断用；完整历史读取留待需要时加。
4. env 与账本的优先级边界：env 仍是「操作员基线」，运行时决定折叠其上；
   两者冲突时以最后一次决定为准（含重启后），文档已写明。
5. B4 其余遗留不变：seq 不跨重启连续（有意）；补发按查询非订阅；
   无 checkpoint；分享呈现层未做；锁库不取消远端请求。
6. F1/F2（真模型、干净机、原生双窗、签名验收）照旧开放。
