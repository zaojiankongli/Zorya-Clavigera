---
feature: shared-project-lifecycle
status: in-progress
updated: 2026-09-27
roadmap: 11.5
---

# 11.5：共同项目生命周期首个纵向

## [S1] Problem

C0 的共同故事已经能创建版本和暂停，但项目状态仍主要是无类型字典：

- 贡献、产物、问题和取舍没有统一的 actor/evidence/revision/status；
- 项目读取会把全部历史正文加载进一次 `project.get`；
- 助手的“计划/建议”与“已经完成”没有硬边界；
- 暂停后只能恢复标题、版本号和旧表数据，缺少明确的 next step/waiting 状态；
- 新的项目产物类型会迫使 Shell 和 SQL 增加特判。

本片只完成 11.5 的后端/IPC 首个纵向，不把它写成完整产品验收。

## [S2] Design

### Typed domain seam

`core/src/sora/application/shared_project.py` 提供不可变对象：

- `SharedProject`
- `ProjectVersion`
- `Contribution`
- `Decision`
- `OpenQuestion`
- `NextStep`
- `ProjectArtifactRegistry`

`ProjectArtifactRegistry` 是静态、allow-listed、不可变 registry。它只保存类型
元数据，不从用户目录加载模块，也不执行动态代码。新增共同项目产物只需注册
`ProjectArtifactKind`，不改变检索、Provider adapter 或 Shell 状态机。

### Truth boundary

助手贡献只有在 `status=completed` 且携带 `source_evidence_id` 时才允许写入。
没有实际工具/产物证据的动作只能使用 `proposed`、`recorded` 或其他非完成状态。

### Bounded read

`ActivityStore.get_project()` 对版本、贡献、取舍和问题分别设置上限；返回
`artifact_count` 与 `has_more_artifacts`，因此 UI 能继续分页/加载而不把全部正文
放入一次 IPC 响应。`list_projects()` 只读项目摘要和当前候选 next step。

## [S3] Scope / Out of Scope

### In scope

- schema migration `0026_shared_project_lifecycle`；
- project evidence/actor/revision/status/waiting 元数据；
- decisions、next steps 和问题状态；
- bounded project read；
- project lifecycle IPC；
- 离线真实 SQLite 评测和 query-plan gate；
- 关系约定的 actor/evidence/supersede 元数据；
- migration `0027_project_source_propagation`（forget → 项目派生对象全域传播）；
- migration `0028_initiative_surface_gate` + `InitiativeArbiter`（主动候选
  出现闸门与用户回合抢占）；
- IPC `initiative.arbitrate` 与原生壳「提议」面板（出现入口 + 接受/拒绝反馈）。

### Remaining out of scope

- 真实多日人工试用（当前多日验证为注入时钟的离线时间线）；
- 主动候选的浮窗/桌面级呈现与推送式出现（当前为用户主动查看的面板）；
- 多用户远端协作、同步和冲突合并；
- 干净 Windows、真实 Provider、真实语音和长期 soak。

## [S4] Files and protocol changes

### Core / schema

- `core/src/sora/application/shared_project.py`
- `core/src/sora/application/activity.py`
- `core/src/sora/store/db.py`
- `core/src/sora/runtime/runs.py`
- `shell/src/components/ProjectPanel.vue`
- `shell/src/App.vue`

Migration 0026 为既有项目表补充：

```text
shared_goal
participant_roles_json
waiting_on
source_evidence_id
state_revision
actor
kind
status
```

并新增：

```text
project_decisions
project_next_steps
```

Migration 0027 为 forget 传播补齐派生对象的 `source_evidence_id` 与对账索引
（shared_projects / project_artifacts / project_contributions /
project_questions / project_decisions / project_next_steps /
relationship_agreements / initiative_candidates）。

Migration 0028 为主动候选补齐出现闸门列：

```text
surfaced_at
surface_count
preempt_count
last_preempted_at
idx_initiative_candidates_state_surfaced (state, surfaced_at)
```

`core/src/sora/application/life.py` 的不可变 `InitiativeArbiter` 用这组列做
busy / pending tools / quiet hours（本地时区）/ 每日预算 / 冷却窗 / 过期六类
fail-closed gate；`InitiativeStore.preempt_pending()` 在用户回合开始时把
proposed 候选 defer（`preempt_count+1`），行保留，之后仍可再次 surface。
`RunController._send` 在 shared-story commit 之后 best-effort 触发抢占。

### IPC / protocol

已有 `project.create/append/get/list/status` 扩展 payload，新增：

```text
project.question.add
project.question.status
project.decision.add
project.next_step.set
initiative.arbitrate
```

`initiative.list` / `initiative.decide` 此前已存在；`initiative.arbitrate`
把 typed gate 决策（allowed/reason）暴露给壳，壳据此展示「可出现/暂不出现」，
接受/拒绝经 `initiative.decide` 落回 Core。

`packages/protocol/src/envelope.ts` 由
`core/scripts/generate_protocol.py` 生成，未手工维护 TypeScript union。

## [S5] Evaluation dataset and gates

数据集：

- `evals/shared_project_lifecycle_v1.json`
- dataset id：`sora-shared-project-lifecycle-v1`
- version：`3`
- cases：`9`

覆盖：

1. 创建、暂停、恢复具体 artifact/next step；
2. completed contribution 的 evidence 与 actor；
3. 未执行助手动作拒绝标记 completed；
4. question/decision/next step；
5. 25 个版本下的 bounded read 与重启恢复；
6. agreement supersede 与 revision；
7. forget 全域传播（项目/Episode/agreement/initiative 一并失效）；
8. 用户回合抢占主动候选（deferred / preempt_count / proposed 视图空 / 行保留）；
9. 多日主动时间线：本地安静时段阻挡夜间出现、日预算 2 挡住同日第三个、
   次日预算重置、被抢占候选冷却后可再次出现。

评测入口：

```powershell
cd C:\Users\饶策\Desktop\me\ai计划_new\core
uv run python scripts/eval_shared_project_lifecycle.py
uv run python scripts/eval_all.py --only c3-shared-project-lifecycle
```

当前结果（2026-09-27）：

```text
SHARED_PROJECT_LIFECYCLE_OK 9/9
EVAL_ALL: PASS 9 passed, 0 failed, 0 skipped
```

主动候选仲裁另有 10 项定向测试
（`tests/test_initiative_arbitration.py`：全 defer、allow+记录、busy/pending
tools、冷却窗、本地安静时段、全局日预算+跨日重置、多日 timeline
（安静时段+预算重置）、过期/终态 fail-closed、重启持久化、RunController 集成）。

原生壳通过同一 WS/IPC 入口展示项目、创建项目、暂停/恢复和保存 next step；
新增「提议」面板（`shell/src/components/InitiativesPanel.vue`）作为主动候选
出现入口：候选经 `initiative.arbitrate` 由 Core 闸门判定可否出现，用户接受/
拒绝经 `initiative.decide` 写回 Core。页面只保留 view model，不复制 Core 的
项目事实或闸门规则。

## [S6] Performance evidence

新增索引：

```text
idx_shared_projects_updated
idx_project_artifacts_version
idx_project_contributions_recent
idx_project_questions_status
idx_project_decisions_status
idx_project_decisions_recent
idx_project_next_steps_status
idx_project_next_steps_recent
```

`project.get/list` 的计划由 `EXPLAIN QUERY PLAN` 验证，记录索引和计划，不把
单机墙钟毫秒作为门槛：

```powershell
cd C:\Users\饶策\Desktop\me\ai计划_new\core
uv run python scripts/explain_hotpaths.py
```

结果：

```text
HOTPATH_PLAN_OK
```

版本读取只取最近 bounded 窗口；完整数量通过 `COUNT(*)` 返回，用于 UI 判断是否
需要继续加载。

## [S7] Verification

已通过：

```text
ruff check src ../tests scripts ../scripts
10 initiative arbitration tests passed
7 IPC tests passed (arbitrate + decide + lifecycle commands)
35 focused lifecycle/IPC/perf tests passed
16 schema/tool-reliability tests passed
eval_shared_project_lifecycle.py: 9/9
eval_all.py --only c3-shared-project-lifecycle: PASS
explain_hotpaths.py: HOTPATH_PLAN_OK
doc_claims.py: DOC_CLAIMS_OK
shell_build.py: SHELL_BUILD_OK
e2e_memory.py: 8 step(s) PASS（含「提议」面板经闸门的空 proposed 视图）
```

全量 pytest：**873 passed, 2 warnings**。

## [S8] Limitations / not accepted

- 11.5 状态仍为 `in-progress`，不是完整验收；
- forget 传播（0027 + SP-07）、单回合抢占（0028 + SP-08）与多日 gate 时间线
  （SP-09）已落地；主动候选已有原生壳出现入口与接受/拒绝反馈（ arbitrate +
  decide + InitiativesPanel），但浮窗/桌面级推送式出现与真实多日人工试用仍开放；
- 尚未做干净 Windows、签名、真实 Provider、真实语音和长期试用。

下一步：11.5 收口为 accepted-with-limitations；进入 11.6 Vault 锁定、加密存储
与恢复。
