---
feature: c0-entity-attention-metacog
status: delivered
updated: 2026-09-17
branch: c0-attention
commits: 81c357748b1a936795eea3e9a61cb93eed1e5969..HEAD
---

# C0 续：Entity Registry + Perception/Attention + Metacognition 首版

## Report

**What was built** —
- 迁移 **0006_entity_attention**：entities/aliases、observations、attention_focus、confidence_claims
- `EntityRegistry`：resolve_or_create / merge（别名重映射）
- `Perception.reliability`：explicit 0.95 … inference 0.35
- `AttentionStore`：current_entities / retrieved / open_questions
- `Metacognition.assess`：空命中 abstain；高置信 answer；否则 clarify（写入 claims）
- 对话注入：无证据时提示「不知道/请确认」；有证据才塞 facts

**Verification** — ruff PASS；pytest **66** PASS。

## [S1] Problem

C0 工作包还要求实体消歧、感知注意与元认知首版。没有它们，记忆里的「阿策」与「小策」无法收敛，也不知道何时该说「不知道」。

## [S2] Design

### 迁移 0006

- `entities`：entity_id, type, canonical_label, status, merged_into, revision
- `entity_aliases`：alias, entity_id
- `observations`：source_kind, content, reliability, captured_at, valid_until
- `attention_focus`：单行当前 focus JSON（slot → value）
- `confidence_claims`：claim_type, target_ref, band, evidence_quality, decided_action

### Entity

- `resolve_or_create(label, type=person)`：别名命中则复用
- `merge(from_id, to_id)`：from 标 merged_into
- 用户称呼/断言 object 可挂 entity

### Perception

`classify_observation(kind)` → reliability 0-1：explicit 0.95, system 0.9, tool 0.7, sensor 0.5, external 0.6, inference 0.35

### Attention

有限 focus：`current_entities` / `retrieved_memories` / `open_questions` / `tool_state`。send 后更新。

### Metacognition

`assess(query, hits)`：
- hits 空 → band=low, action=abstain（不知道，不编）
- hits 有且 evidence 高 → band=high, action=answer
- 多冲突断言 → band=medium, action=clarify

写入 `confidence_claims`；对话可附加「不知道/需要确认」策略。

## [S3] Out of Scope

- 完整实体图谱推理、传感器输入、情绪 appraisal

## Tasks

- [x] T1: 0006 + Entity resolve/merge
- [x] T2: Observation + Attention focus
- [x] T3: Metacog assess + 对话 abstain 策略
- [x] T4: 测试
