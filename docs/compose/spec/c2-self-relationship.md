---
feature: c2-self-relationship
status: delivered
updated: 2026-09-17
branch: c2-self-rel
commits: ab6e638b6039241dff53ec88bee7ee1bc78b9eec..HEAD
---

# C2：Self/Identity + Relationship 首版

## Report

**What was built** —
- 迁移 **0010_self_relationship**：identity / narrative / relationship_state / events
- 稳定核心立场；关系 trust(0-1)+familiarity+boundaries+repair
- 显式信号：谢谢+、抱怨−、设边界不惩罚、修复+
- Prompt 注入信任带与边界（无商品分 UI）
- WS `relationship.get` / `identity.get`

**Verification** — ruff PASS；pytest **89** PASS。

## [S1] Problem

C2 要求稳定身份、自我叙事，以及信任/熟悉/边界/冲突修复。当前仅有断言与情绪，没有关系向量或自我承诺状态。

## [S2] Design

### 迁移 0010

- `self_identity`：单行核心立场 JSON（稳定片段，版本化）
- `self_narrative_events`：与自我相关的事件摘要（有 appraisal 来源）
- `relationship_state`：单行 trust(0-1)、familiarity、boundary_flags JSON、last_repair_at
- `relationship_events`：trust_delta、kind(positive/negative/repair/boundary)、reason、created_at

### 规则更新（非 LLM）

- 用户明确感谢/认可 → trust +ε
- 用户明确不满/拒绝 → trust −ε，并记 negative
- 用户设边界（「别叫我X」「请不要…」）→ boundary flag
- 修复尝试（道歉/澄清成功）→ repair event，小幅恢复 trust
- 情绪 valence 仅作弱偏置，不单独改 trust（避免「心情差=不信任」）

### 对话注入

系统提示附加：当前 trust 带、活跃边界、稳定身份短句。  
**不**输出好感度数值 UI；不把 trust 当商品分。

## [S3] Out of Scope

完整人格漂移检测、依赖优化、冲突谈判协议。

## Tasks

- [x] T1: 0010 + Self/Rel stores
- [x] T2: 规则挂钩与 prompt 注入
- [x] T3: 测试（边界、trust 升降、修复）
