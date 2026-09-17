---
feature: c3-simulation
status: delivered
updated: 2026-09-17
branch: c3-sim
commits: c8cc92b22691913ad7e2368fa75800ec142c3ed1..HEAD
---

# C3：Simulation 预演首版

## Report

**What was built** —
- 迁移 **0013_simulation**：simulations + branches
- 目标计划预演、反事实分支；world=simulation
- **不写** assertion/evidence（隔离）

**Verification** — ruff PASS；pytest **99** PASS。

## [S1] Problem

C3 要求计划预演、反事实与创作世界隔离。预演结果不能写成用户事实或已发生经历。

## [S2] Design

### 迁移 0013

- `simulations`：id, kind(plan/counterfactual/creative), prompt, status, created_at
- `simulation_branches`：simulation_id, label, outcome_note, risk, created_at

### 规则

- `run_plan_sim(goal)`：从 pending steps 生成分支（先做/跳过/求助）
- `run_counterfactual(event)`：生成「若当时…」分支，**不** upsert assertion
- creative 世界标签 `world=creative`，默认不进入证据层

### 协议

`sim.plan` / `sim.counterfactual` / `sim.list`

## [S3] Out of Scope

完整 Imagination 模块、LLM 自由想象。

## Tasks

- [x] T1: 0013 + SimulationStore
- [x] T2: plan/counterfactual 生成
- [x] T3: 测试隔离
