---
feature: c3-temporal-ritual
status: delivered
updated: 2026-09-17
branch: c3-temporal
commits: 41c73b11fe782740e6504d87f446548680df3f90..HEAD
---

# C3：Temporal + Ritual 首版

## Report

**What was built** —
- 迁移 **0012_temporal_ritual**：landmarks / rituals / occurrences / offline intervals
- 地标记录；仪式创建/确认
- 启动 `reconcile_missed`：过期 pending → missed，**不惩罚关系**、不假装提醒
- 离线区间记录

**Verification** — ruff PASS；pytest **97** PASS。

## [S1] Problem

C3 要求时间地标、用户确认的共同仪式、缺席恢复。当前无跨日时间结构，重启/离线后没有「错过仪式」语义。

## [S2] Design

### 迁移 0012

- `temporal_landmarks`：label, kind(first_meet/milestone/ritual), occurred_at, source
- `rituals`：id, title, schedule_hint(daily/weekly), status(active/paused), last_fired_at, requires_confirmation
- `ritual_occurrences`：ritual_id, scheduled_for, state(missed/completed/skipped), note
- `experienced_intervals`：started_at, ended_at, reason(offline/sleep)

### 行为

- `record_landmark(label, kind)`
- `create_ritual` / `confirm_occurrence` / `mark_missed`
- 启动时 `reconcile_missed()`：未确认过期 occurrence → missed，**不惩罚关系**、不假装曾提醒
- Prompt 可注入「最近地标」；仪式仅 propose，不自动发消息

## [S3] Out of Scope

完整 Physical/Operational 五层时间、日历同步。

## Tasks

- [x] T1: 0012 + stores
- [x] T2: reconcile_missed + 仪式确认
- [x] T3: 测试
