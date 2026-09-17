---
feature: c4-skill-growth
status: delivered
updated: 2026-09-17
branch: c4-skill
commits: 8c8df026ad2c3623a5ac8cccc058875ae5f64e9c..HEAD
---

# C4：Skill Growth 首版

## Report

**What was built** —
- 迁移 **0017_skill_growth**：capabilities / skill_trials / competence_profiles
- 试用校准 confidence；enabled + 门槛才 `claim_can_do`
- 失败降低 confidence；deprecate/disable 不得声称会做

**Verification** — ruff PASS；pytest **111** PASS。

## [S1] Problem

C4 要求能力注册、试用、校准、失效。当前工具是硬编码清单，无版本化能力档案。

## [S2] Design

### 迁移 0017

- `capabilities`：id, name, version, status(disabled/enabled/deprecated), risk
- `skill_trials`：id, capability_id, outcome(success/fail/partial), note, created_at
- `competence_profiles`：capability_id, confidence, last_calibrated_at

### 行为

- `register_capability` / `enable` / `deprecate`
- `record_trial` → 更新 competence confidence
- `claim_can_do`：confidence < 阈值 → false（不说「我会」）

## [S3] Out of Scope

MCP 接入、真实模型技能。

## Tasks

- [x] T1: 0017 + SkillStore
- [x] T2: trial 校准与 claim 门槛
- [x] T3: 测试
