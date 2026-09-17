---
feature: c0-evidence-memory
status: delivered
updated: 2026-09-17
branch: c0-cognitive
commits: f6fb1046f152cc939d5165c71021f26e41c01bde..HEAD
---

# C0：Evidence + Memory 首版 + 状态协调

## Report

**What was built** —
- 迁移 **0005_cognition**：evidence_events、episodes、assertions、assertion_search(FTS5)、memory_tombstones、working_memory
- `CognitionStore`：只追加证据；断言 supersede；FTS 召回（中文预分词）；forget+tombstone 拒绝迟到写回
- 规则抽取：仅用户自述（我叫/喜欢/不喜欢/住/别叫我），不写模型推断为事实
- 对话挂钩：send 后 ingest → working memory → `memory.updated` 事件；组装 prompt 时注入 active 断言
- 协议：`memory.search` / `memory.forget` / `memory.working`

**Verification** — ruff PASS；pytest **62** PASS。

**Journey log**
1. 中文 FTS：对 CJK 插空格再交给 unicode61，避免整句一个 token。
2. supersede 与 tombstone 分开：纠正走 supersede，用户删除写 key 级墓碑。

## [S1] Problem

路线图 C0 要求「今天的经历能改变以后的对话」，且禁止「全量聊天+每日摘要」冒充记忆。M1 只有消息/run，没有证据层、主观断言、召回与删除路径。

## [S2] Design

### 迁移 0005

| 表 | 语义 |
|---|---|
| `evidence_events` | 只追加：观察到什么（原话/工具/系统），含 `content`、`source`、`occurred_at`、`conversation_id` |
| `episodes` | 一段具体经历，挂 evidence 引用 |
| `assertions` | 命题：`subject`（user/self/relation/world）、`predicate`、`object`、`confidence`、`status`（active/superseded/deleted）、`source_evidence_id` |
| `assertion_fts` | FTS5（unicode61 + 中文预分词内容列） |
| `memory_tombstones` | 删除墓碑：`target_type`/`target_id`，防迟到写回 |

### 规则抽取（C0，无云模型）

从 **用户消息** 显式模式抽取 assertion（仅用户自述，不把模型推断当事实）：

- 我叫/我是/我叫作 X
- 我喜欢/我不喜欢 X
- 我住在 X
- 别叫我 X → supersede 称呼类

模型回复不直接写入 user facts。

### 状态协调器（WorkingMemory）

槽位：`retrieved_assertions`、`recent_turns`（有界）、`current_conversation_id`。  
每次 send 完成后：写 evidence → 抽 assertion → FTS 召回 → 写 working memory；Persona 组装时可注入 active assertions 摘要。

### 删除 / 纠正

- `memory.forget`：写 tombstone + assertion.status=deleted；检索立即过滤 deleted/tombstoned
- 新断言 supersede 同 subject+predicate 旧 active
- 迟到 upsert 若 tombstone 存在则拒绝写回

### 禁止项自检

- 不做每日摘要冒充记忆
- 不用单一向量分当回忆（本片 FTS + 规则）
- 不把推断写成用户事实

## [S3] Out of Scope

- Appraisal/Emotion owner、完整 Entity 消歧、Milvus
- Embedding outbox 全量（可后续）

## Tasks

- [x] T1: 0005 迁移 + Evidence/Assertion 仓储 — acceptance: append/supersede/delete 可测
- [x] T2: 规则抽取 + FTS 召回 — acceptance: 中文用例命中；改写后旧断言不再召回
- [x] T3: 对话挂钩 + working memory — acceptance: send 后有 evidence/assertion/retrieved
- [x] T4: forget 与墓碑 — acceptance: forget 后检索为空；重复写回被拒
- [x] T5: 测试与 Report — acceptance: pytest 绿
