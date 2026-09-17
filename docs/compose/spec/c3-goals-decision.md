---
feature: c3-goals-decision
status: delivered
updated: 2026-09-17
branch: c3-goals
commits: 143922a6729eac61ac50a26ce5dee6ad50ad03cd..HEAD
---

# C3：Goals/Life + Decision/Initiative 首版

## Report

**What was built** —
- 迁移 **0011_goals_decision**：goals/steps/life_activities/initiative_candidates
- 目标创建/推进/暂停；最后一步完成即 done
- 决策规则：act/wait/ask/silence；**不自动发送**，仅 proposed 候选
- WS goal.* / initiative.*

**Verification** — ruff PASS；pytest **94** PASS。

## [S1] Problem

C3 要求目标层级、活动资源与决策（回复/行动/询问/等待/沉默）。当前有对话与情绪，但没有自己的目标或主动选择。

## [S2] Design

### 迁移 0011

- `goals`：id, title, kind(project/habit/curiosity), status(active/paused/done), priority, created/updated
- `goal_steps`：goal_id, text, status
- `life_activities`：goal_id optional, title, energy_cost, status, last_run_at
- `initiative_candidates`：kind(reply/ask/wait/silence/act), reason, expires_at, state

### 决策首版（规则）

基于：metacog action、relationship trust 带、用户是否刚发言、是否有 open goal。

- 无输入 + 有 active goal → 候选 `act`（推进步骤）或 `wait`
- 证据不足 → `ask` / abstain
- 用户忙碌信号（短句/无内容）→ `silence` 候选
- 不自动打扰：initiative 需 `state=proposed`，壳可忽略

### 协议

`goal.create` / `goal.list` / `goal.advance` / `initiative.list` / `initiative.decide`

## [S3] Out of Scope

完整 Temporal/Ritual、仿真预演、C4。

## Tasks

- [x] T1: 0011 + Goal/Initiative stores
- [x] T2: 规则决策 + 对话挂钩
- [x] T3: WS + 测试
