# DeepSeek Harness Super-agent 借题与 HealthBoard 切片 — 2026-11-03

调研对象：DeepSeek Harness 团队的《Super-agent 设计探索：迈向更自主的 Agent
系统》（2026-10-31）与开源原型 `deepseek-ai/dsh-superagent-prototype` 的
`docs/000-philosophy.md`、`docs/007-architecture.md`。

## 1. 对方的做法（核实自官方文档）

哲学四条：**少占注意力**（每条消息/面板/设置必须值回它花的时间，否则删掉）；
**只在被要求时行动**，未请求的工作需要书面规则并先进入 record-only 模式；
**只在必要时说话**（确认一次、工作时沉默、只在有结果/需决策/做不完时再报）；
**按影响停止**、诚实报告。设计面：概念少（只有 Source 及其实现）、设置少
（默认值优先）、面板最小（先显示等人处理的事，健康态不占空间）、文档有序。

架构：Main Session（Router 角色，14 个 orchestrator 工具评估主动候选并路由）
+ Executor Sessions（Worker 角色，每 Ticket 一个会话与目录）；事件由
`Engine.receive(trigger)` 摄入，返回 stored/duplicate/filtered，Intake 去重、
记录 disposition、扇出给订阅的 Thread；策略门 `gate(trigger, thread, tickets)`
给出准入强度与依据（addressed/followup/admission/bot）；**没有 pub/sub 总线**，
只有离散 DomainEvents；存算分离（一个 SQLite，每类状态一个写者）；持久副作用
队列 Effects（按 kind 的并发上限 + 指数退避）；**HealthBoard**：每个部件认领
一个条目（runtime/evals/models/worker/sync），连续三次失败才报错，健康不占空间。

## 2. 借题判定

| 借题 | 判定 | 理由 |
|---|---|---|
| **HealthBoard：连续三次失败才上报，健康不占空间** | **已实现** | Sora 诊断面只有零散 db_ok/providers，没有「哪个后台部件在连续失败」的聚合读数；本片实现 |
| 少占注意力：健康/静默态不占空间 | 部分已有，本片补齐 | 沉默纪律、三档天气、健康看板共同构成 |
| 只在必要时说话：确认一次→沉默→结果再报 | 已有 | `initiative_speaker` 的确认/冷却/重复拦截/沉默原因 |
| **record-only 主动模式（本会说什么）** | **已实现** | `record-only-initiative-mode-20261103.md`：speak/record_only/off 持久化，只记录不发送、不占额度、不消耗 episode |
| 事件摄入去重 + 策略门（stored/duplicate/filtered） | 部分已有 | 候选 `candidate_payloads` 去重、网关 allowlist；无独立 Trigger 引擎 |
| Router/Worker 双层 | 已有对应 | 主动性 speaker（router 评估）与 step 运行时/Coordinator（worker 执行） |
| 存算分离：一个 SQLite、每类状态一个写者 | 已有 | SQLite 事实库 + 单写纪律 |
| 持久副作用队列 + 退避重试 | **已实现（索引）** | `index-outbox-backoff-20261103.md`：嵌入失败按 30s→1h 指数退避，attempts/last_error 可读；消息投递仍有持久事实 |
| 面板最小：先显示等人处理的事 | 部分已有 | 主动候选面板即「等人处理」；设置页仍长 |
| 极少概念/设置 | 已有纪律 | ADR 与结构门禁 |

明确不采纳：Trigger 引擎全量搬入（Sora 的候选去重与 allowlist 已覆盖同类风险，
独立 Trigger 总线属新增架构层）；Worker 会话目录隔离（Sora 是单机单用户，step
运行时已有归属与预算）；写者切分（既有单写纪律更严格）。

## 3. HealthBoard 切片（本片实现）

- `core/src/sora/health.py`（新增，L0）：`HealthBoard`。部件闭词汇
  `runtime/gateway/indexing/voice/models`；`report_failure` 累计连续失败并记
  最后错误，`report_ok` 清零；`state_of` 返回 ok/degraded/failing
  （连续 3 次才 failing）；`snapshot` 只列非健康部件，健康部件只给名字列表。
- `core/src/sora/app.py`：装配 `HealthBoard()` 交给 ctx；生活快照 pump 跑完
  一圈上报 `runtime` 健康，外层异常上报失败。
- `core/src/sora/ipc/server.py`：CoreContext.health。
- `core/src/sora/ipc/handlers/system.py`：`diag.get` 增 `health` 字段。
- `shell/src/components/SettingsPanel.vue`：诊断页 `diag-health` 只列非健康部件，
  全健康时不存在（健康不占空间）。
- `tests/test_health_board.py`（新增 5 条）；testid 账本 302/212（FAULT_ONLY +1）。

## Verification（真实跑过的命令与读数）

- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_health_board.py
  ../tests/test_shell_testid_inventory.py ../tests/test_core_context_contract.py
  ../tests/test_ipc.py` → 全绿（连续失败计数与阈值、一次成功清零、健康不占空间、
  未知部件拒绝、diag 报告看板、账本 302/212）。
- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_architecture_layers.py
  ../tests/test_life_loop.py ../tests/test_persona_self_life.py ../tests/test_turn_diagnostics.py`
  → 全绿（`sora.health` 声明进 L0 foundation，层级门通过）。
- `cd core && uv run ruff check src ../tests scripts ../scripts` → All checks passed。
- `cd core && uv run python scripts/shell_lint.py && uv run python scripts/shell_build.py`
  → SHELL_LINT_OK / SHELL_BUILD_OK。

## 诚实清单（未做项）

- 五个部件已全部上报，见 `health-wiring-20261103.md`（models / indexing /
  voice / gateway 在 2026-11-03 接上；此前只有 runtime）。
- 健康状态不持久化：Core 重启后计数从零开始（连续失败是运行时观测）。
- record-only 主动模式已实现（`record-only-initiative-mode-20261103.md`），
  显式 outbox 未做（见 §2 候选）。