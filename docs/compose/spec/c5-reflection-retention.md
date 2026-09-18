---
feature: c5-reflection-retention
status: delivered
updated: 2026-09-17
branch: c5-reflect
commits: 0151bf9e6a65c0078f4c2f67b7a4bef3d77cc2d2..HEAD
---

# C5：Reflection/Learning + Retention 首版

## Report

**What was built** —
- 迁移 **0018_reflection_retention**：reflections / retention_policies / retention_actions
- Reflection **必须带 evidence**；重复 predicate 归纳 insight
- Retention：reflections 超限 archive；evidence append-only 仅 observe
- WS reflection.list/induct · retention.apply；启动 apply_retention

**Verification** — ruff PASS；pytest **116** PASS。

## [S1] Problem

C5 要求有证据的归纳、策略验证与长期容量/保留。当前记忆写入后无反思层，也无容量策略。

## [S2] Design

### 迁移 0018

- `reflections`：id, kind(insight/strategy), text, evidence_json, confidence, status, created_at
- `retention_policies`：name, max_rows, keep_days, enabled
- `retention_actions`：id, policy, target_kind, action(archive/delete), count, created_at

### Reflection 首版（规则）

- 多次同一 predicate 断言 → insight reflection「用户反复提到…」
- 信任带变化超过阈值 → strategy reflection「相处需更谨慎/更放松」
- 每条 reflection **必须**带 evidence 引用（assertion_ids / event ids）

### Retention

- `apply_retention()`：按 policy 对旧 evidence/assertions 做 **archive 标记**（status=archived）或限制列表
- 不物理删除用户未要求删除的数据；delete 仅配合 forget
- 日志 retention_actions

### 对话

prompt 可附最近 reflections 摘要；不把 reflection 当用户事实。

## [S3] Out of Scope

完整 Identity Evolution 版本回退、Care 资源目录。

## Tasks

- [x] T1: 0018 + Reflection/Retention stores
- [x] T2: 证据绑定归纳 + 容量应用
- [x] T3: 测试
