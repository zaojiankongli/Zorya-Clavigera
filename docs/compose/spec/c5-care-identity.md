---
feature: c5-care-identity
status: delivered
updated: 2026-09-17
branch: c5-care
commits: 48d913c2cee399da1dbff98f207372c82c8599ef..HEAD
---

# C5：Care + Identity Evolution 首版

## Report

**What was built** — Care 偏好/资源/非依赖边界；Identity 版本快照与漂移检测（不自动回滚）。

**Verification** — pytest **118**（全量）；ruff PASS。

## [S1] Problem

C5 还要求 Care（关怀偏好、现实支持边界）与 Identity Evolution（人格层级、漂移检测）。

## [S2] Design

### 迁移 0019

- `care_preferences`：id, topic, preference, source, created_at
- `care_resources`：id, region, kind, name, contact, note（本地目录，非依赖）
- `identity_versions`：id, stance, version, note, created_at
- `identity_drifts`：id, from_version, to_version, signal, severity, created_at

### Care

- 用户说「我对X比较敏感」→ preference
- `non_dependency_prompt()`：不替代专业帮助
- 资源目录仅记录，不自动外呼

### Identity

- `snapshot_identity(stance)` 新增版本
- `detect_drift(new_stance)`：与上版关键词重叠过低 → drift 记录，不自动回滚

## [S3] Out of Scope

Windows Hello、Care 区域 API。

## Tasks

- [ ] T1: 0019 + stores
- [ ] T2: drift/care 规则
- [ ] T3: 测试
