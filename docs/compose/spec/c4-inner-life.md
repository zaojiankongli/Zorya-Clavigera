---
feature: c4-inner-life
status: delivered
updated: 2026-09-17
branch: c4-inner
commits: e9234009978a0d3ac9840c769f17cb29627356f8..HEAD
---

# C4：Inner Life 首版

## Report

**What was built** —
- 迁移 **0014_inner_life**：inner_thoughts + share_decisions
- 默认 private；`public_export` 仅 shared 可读
- share/hide 决策；private 不进 evidence

**Verification** — ruff PASS；pytest **102** PASS。

## [S1] Problem

C4 要求私密关注、草稿、未完成想法与分享策略。当前无「内部笔记不自动外说」层。

## [S2] Design

### 迁移 0014

- `inner_thoughts`：id, kind(note/draft/unfinished), content, visibility(private/optional_share), status, created_at
- `share_decisions`：thought_id, decided(share/hide), reason, created_at

### 规则

- 对话可产生 private 草稿（「我先记一下…」）— 默认 **不进** 回复正文
- `inner.share` 显式分享才写入对话侧
- `inner.hide` 永久 private
- 不把 private thought 写入 evidence/user facts

## [S3] Out of Scope

完整 Shared Culture、World Learning。

## Tasks

- [x] T1: 0014 + InnerLifeStore
- [x] T2: share/hide 策略
- [x] T3: 测试隔离
