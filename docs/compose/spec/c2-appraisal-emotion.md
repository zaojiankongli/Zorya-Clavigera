---
feature: c2-appraisal-emotion
status: delivered
updated: 2026-09-17
branch: c2-emotion
commits: ad2d43fc5a3a5d855907cc37c3b8424c06aba080..HEAD
---

# C2：Appraisal + Emotion/Mood 首版

## Report

**What was built** —
- 迁移 **0009_appraisal_emotion**：appraisals / emotion_episodes / mood_state
- 显式用户感受词 → appraisal（pleasantness/agency/certainty）→ multi-label emotion（含 cause）
- 工具成败 → appraisal + emotion
- Mood EMA 衰减；`presentation_from_mood` 有限映射
- WS `emotion.get` / `mood.get`；事件 `emotion.updated`

**Verification** — ruff PASS；pytest **84** PASS。

**Journey log**
1. 用户 perspective 标 `explicit_user`，不把推断写成事实。
2. 情绪必须挂 trigger_appraisal_id，禁止无因标签。

## [S1] Problem

C2 要求事件多视角评价与情绪/心境分层：有触发原因、不压成单一好坏分、不影响边界时不说教。当前只有 presentation 语义标签，没有领域 Appraisal/Emotion。

## [S2] Design

### 迁移 0009

- `appraisals`：event_ref, perspective, novelty, pleasantness, goal_congruence, agency, controllability, certainty, trust_implication, meaning, confidence, created_at
- `emotion_episodes`：labels_json, valence, arousal, dominance, trigger_appraisal_id, started_at, status
- `mood_state`：单行 valence/arousal/updated_at（慢变量）

### Appraisal 首版（规则，非 LLM 幻觉）

对 **显式用户情绪/评价句** 与 **工具结果** 建 appraisal：

- 明确喜欢/开心 → pleasantness 高
- 明确难过/生气 → pleasantness 低，agency 视是否点名
- 工具失败 → circumstance/controllability 低
- 用户 perspective 标 `inferred_user` 除非用户自述情感

### Emotion

从 appraisal 导出 multi-label：valence/arousal + labels（joy/sadness/anger/surprise 等）。  
**保存 cause_appraisal_id**，不只存标签。

### Mood

EMA 衰减：`mood = alpha*episode + (1-alpha)*mood`。

### 表现偏置（有限）

将 valence 映射到 `presentation.emotion`（happy/sad/…），不改协议；不覆盖用户手工 set。

## [S3] Out of Scope

完整 Self/Relationship 模型、依赖优化 ValuePolicy。

## Tasks

- [x] T1: 0009 + AppraisalStore
- [x] T2: Emotion/Mood 导出与衰减
- [x] T3: 对话挂钩 + presentation 偏置
- [x] T4: 测试（有原因、多标签、mood 衰减）
