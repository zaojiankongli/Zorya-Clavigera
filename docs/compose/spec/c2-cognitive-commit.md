---
feature: c2-cognitive-commit
status: locally-verified
updated: 2026-09-19
implementation-baseline: 1242d86
implementation-state: uncommitted-worktree
---

# C2：统一认知提交（首版纵向）

## 交付范围

本片落实[唯一路线图 11.2](../../spec/sora-overall-plan.md#execution-queue) 的首版纵向：
以一次用户回合及工具结果为首个纵向路径，从 Evidence 建立不可变提交视图，
各 owner 在**同一 SQLite 事务**内原子提交，带类型的来源引用与存在性校验，
CAS revision 冲突检查，并把解释链写入 `commit_traces`。
`core.snapshot`、模型上下文与 Presentation 读取同一已提交状态。

| 11.2 验收项 | 已接通行为与实现入口 |
|---|---|
| 注入模块失败不留下半次状态变化 | [commit.py](../../../core/src/sora/cognition/commit.py) `commit_many`：所有 owner 写入共享一个事务和一次 revision，任一步失败整体回滚；测试断言回滚后无 evidence 行、无 revision 递增、无 trace |
| 并发遗忘、权限收紧或新用户输入使旧 proposal 丢弃或重算 | `commit(expected_revision=...)` CAS：revision 不匹配抛 `CommitConflictError`，旧 proposal 不写入数据库；已有串行化 send/forget 锁仍生效 |
| 重试不重复工具副作用 | 工具结果进入认知账本作为证据；`tool_operations` 幂等 key 继续防止重复副作用（有回归测试） |
| 解释链能说明每项变化的证据、owner 和 revision | `commit_traces` 表每条记录 `(owner, evidence[], change, revision)`；`committer.traces()` 可查询；snapshot 暴露 `cognitive_revision` |
| 离线与已配置模型走同一状态协议 | 提交逻辑与模型 profile 无关，`_send` 在生成前提交；`offline` 只影响 persona 说明 |
| 未配置任何 Provider 时零外连 | 本片不新增网络连接；烟测六类 Provider 仍全部 disabled |

## 主要改动

### 带类型的来源引用（11.2 点名的前置缺口）

- [sources.py](../../../core/src/sora/cognition/sources.py)：引用格式 `<kind>:<target-id>`，
  kind 映射到 owner 表主键：`evidence`/`assertion`/`episode`/`reflection`。
  校验失败关闭（fail-closed）：未知 kind、目标不存在或已被墓碑均拒绝整批，
  避免 proposal 建立在已遗忘或不存在的证据上。
- [reflection.py](../../../core/src/sora/cognition/reflection.py) `add_reflection` 改为调用
  `validate_refs`：旧实现只按 `target_id` 查墓碑，不校验类型与存在性。
  产品路径 `maybe_induct_from_assertions` 生成的引用统一为 `assertion:<id>`。
  相关测试（retention 用例）从假 ID 改为真实 evidence。

### 统一提交

- [commit.py](../../../core/src/sora/cognition/commit.py)：
  - `CognitiveSnapshot`：不可变提交视图（revision、memory_revision、reset_at、current_time、views）。
  - `CognitiveCommitter`：单写者 CAS 账本。`commit_many` 在一次 `begin()` 里
    校验引用 → 依次执行 owner 回调 → 递增 revision → 逐 owner 写 trace。
    回调收到同一事务连接，任何异常整体回滚。
  - `OwnerChange.validate_after` 支持闭包延迟求值，供本 cycle 先写证据、后写 owner 的循环引用。
- [db.py](../../../core/src/sora/store/db.py) `0021_cognitive_commit` 迁移：
  `cognitive_state`（revision 计数器）+ `commit_traces`（解释链）。幂等、可重试。

### 各 owner 连接感知写入

emotion/relationship/care/culture/world/inner 的写方法新增共享事务变体
（`*_on(conn, ...)`），原引擎级方法保留为委托，现有测试与旧调用不受影响。
CognitionStore 的 `append_evidence`/`upsert_assertion` 增加可选 `_conn` 参数，
在同一事务内写入证据与断言。relationship 的 conn 变体自带幂等行 ensures。

### 运行时纵向

- [runs.py](../../../core/src/sora/runtime/runs.py) `_send` 的用户回合改为
  `_commit_user_turn`：memory 先建证据，emotion/relationship/culture/world/inner/care
  按配置在**同一事务**提交，之后 `_post_commit_derived` 做只读派生
  （检索、工作记忆、实体、注意、索引入队）——派生失败不回滚已提交状态。
- 自动工具成功结果经 `_commit_tool_results` 作为证据 + emotion appraisal 原子入账；
  需批准工具仍走桌面批准流，不进入该提交。
- `_run_stream` 系统提示附上 `认知快照 revision` 说明，标注附件来自同一已提交状态。
- 未接线 committer 时保留原独立写入回退（`_ingest_user_memory` + `_legacy_owner_writes`），
  现有测试（不传 committer）不受影响。
- [app.py](../../../core/src/sora/app.py) 创建 `CognitiveCommitter` 并注入 RunController 与
  CoreContext；[server.py](../../../core/src/sora/ipc/server.py) `core.snapshot_state`
  暴露 `cognitive`（revision / memory_revision / updated_at）。

## Verification

日期：2026-09-19；环境：当前 Windows 开发机、Python 3.12 项目环境、隔离临时 SQLite，
模型和语音使用 offline/disabled。所有结果来自本轮工作区检查。

| 检查 | 命令 / 场景 | 结果与范围 |
|---|---|---|
| Core 全量 | `cd core; uv run pytest -q` | **458 passed**，59.03 秒；含新增 8 项认知提交用例（同一回合多 owner 原子提交、失败回滚、CAS 冲突丢弃、带类型校验、工具结果提交、快照暴露、解释链） |
| Core lint | `uv run ruff check src ../tests scripts/generate_protocol.py scripts/acceptance_smoke.py` | 通过 |
| 协议 | `uv run python scripts/generate_protocol.py` | Schema/TS/fixtures 重新生成通过；本片未改协议类型 |
| 中文用例 | `uv run python scripts/eval_c0_chinese.py` | **8/8**；C0 规则/召回/共同故事范围 |
| 启动/鉴权烟测 | `uv run python scripts/acceptance_smoke.py` | 通过；READY/health/auth/错误 auth 拒绝、六类 Provider disabled |
| 迁移幂等 | `test_migration_idempotent`/`test_migrations_idempotent` | 0021 加入迁移列表断言，二次应用为空、健康探测通过 |
| 反射校验 | `test_reflection`/`test_memory_continuity` | 带类型存在性/墓碑拒绝通过；归纳路径引用 `assertion:` 前缀 |
| 回退兼容 | `test_memory_runtime`/`test_full_snapshot`/`test_m1_tools` | 未接线 committer 的旧路径行为不变 |

全量仍有 3 条既有非失败警告：Starlette/httpx 与 anyio 弃用、SQLAlchemy 未归还连接告警
（C1 报告已记录，本次未定位）。未重新验证真实 Chat/ASR/TTS/Omni、冻结包、干净 Windows、
生产签名、真实双机迁移或长期试用。

## 限制与后续

- 本片是**首版纵向**，不是完整 CognitiveRuntime 契约：无 cycle 生命周期表、
  无跨模块 proposal 依赖图/权限规则、无 DecisionTrace 的完整决策链、无后台周期。
- `commit_traces` 记录 owner 证据与变更摘要，尚未接入用户可见的“为什么”UI。
- 世界知识/实体等 owner 的来源传播仍非全域；`validate_refs` 覆盖四种核心类型，
  `goal:`/`care:`/`world:` 等类型待扩展。
- 同一回合的多个 owner 共享一个 revision；互斥字段冲突解决仍由 owner 调用顺序决定，
  尚未实现基于模块所有权的冲突声明。
- 工具结果提交覆盖自动执行的工具；需批准工具的确认结果在批准流中，未纳入本提交路径。
- 跨进程/崩溃全程的 CAS 原子性仍需冻结包与真实重启验证。
