---
feature: c4-world-learning
status: delivered
updated: 2026-09-17
branch: c4-world
commits: f851f7109a2239f1a9b1c429dcd36e71240a20e1..HEAD
---

# C4：World Learning 首版

## Report

**What was built** —
- 迁移 **0016_world_learning**：interests / world_claims / viewpoints
- 兴趣抽取；claims 带 source/confidence；过期 expire
- 观点与 evidence 分离

**Verification** — ruff PASS；pytest **108** PASS。

## [S1] Problem

C4 要求外部知识、兴趣、观点与反方、来源过期。当前知识几乎全来自用户自述。

## [S2] Design

### 迁移 0016

- `interests`：id, topic, status(active/paused), created_at
- `world_claims`：id, claim, source_ref, source_kind(user|system|external), confidence, status(active/expired/superseded), valid_until, created_at
- `viewpoints`：id, topic, position, confidence, created_at

### 规则

- 用户说「我对X感兴趣」→ interest
- 系统记录 claim 带 source；`expire_old_claims()` 过期 valid_until
- view 不覆盖 evidence；external 默认低 confidence

## [S3] Out of Scope

真实网络抓取、向量知识库。

## Tasks

- [x] T1: 0016 + WorldLearningStore
- [x] T2: 过期与兴趣
- [x] T3: 测试
