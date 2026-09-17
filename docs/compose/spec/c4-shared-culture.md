---
feature: c4-shared-culture
status: delivered
updated: 2026-09-17
branch: c4-culture
commits: 2e5a0262347e2d645ee33a7902519393190477de..HEAD
---

# C4：Shared Culture 首版

## Report

**What was built** —
- 迁移 **0015_shared_culture**：culture_items / play_sessions / play_branches
- 共同梗 remember/retire；游戏会话与创作分支
- 梗 cue 规则；不写入用户事实

**Verification** — ruff PASS；pytest **105** PASS。

## [S1] Problem

C4 要求共同梗、游戏、创作分支与共同意义。当前有项目/故事，但无「梗」与可分支创作对象。

## [S2] Design

### 迁移 0015

- `culture_items`：id, kind(meme/phrase/game_rule), text, status(active/retired), created_at, times_used
- `play_sessions`：id, game_kind, state, note, created_at, updated_at
- `play_branches`：session_id, branch_label, content, created_at

### 行为

- `remember_meme(text)` / `list_mememes` / `retire`
- `start_play(game_kind)` / `add_branch` / `end_play`
- 对话规则：用户说「记住这个梗」/「我们的梗」→ meme
- 不把 meme 写成用户事实

## [S3] Out of Scope

World Learning、复杂博弈。

## Tasks

- [x] T1: 0015 + CultureStore
- [x] T2: 分支与规则挂钩
- [x] T3: 测试
