---
feature: c0-embedding-outbox
status: delivered
updated: 2026-09-17
branch: c0-embedding
commits: cda893a09a49143328777b5da92169b0642419ee..HEAD
---

# C0：EmbeddingSpace / Outbox / 索引重建

## Report

**What was built** —
- 迁移 **0008_embedding_outbox**：spaces / cache / outbox / progress
- `EmbeddingIndexStore`：ensure_space、enqueue upsert/delete、drain → cache、rebuild bump generation
- 墓碑：forget 后 late upsert `dropped_tombstone`；delete 从 cache 清除
- 无 embedding provider：vector 可为 None，FTS 召回仍可用
- 对话断言 upsert 后 enqueue；WS `index.drain/rebuild/stats`

**Verification** — ruff PASS；pytest **72** PASS。

## [S1] Problem

C0 要求 EmbeddingSpace、IndexTarget generation、缓存、outbox、删除墓碑、索引重建与切换；关向量后 FTS 仍可用。当前只有 sqlite-vec 探针与 FTS，没有可重建的派生索引协议。

## [S2] Design

### 迁移 0008

| 表 | 用途 |
|---|---|
| `embedding_spaces` | space_id, model_id, dim, distance, generation, status |
| `embedding_cache` | target_type, target_id, space_id, generation, vector BLOB, source_revision |
| `index_outbox` | op(upsert/delete), target, payload, cursor, attempts, state |
| `index_progress` | space_id, generation, confirmed_cursor |
| `deletion_tombstones` | 已有 memory_tombstones；扩展 target 空间 |

### 契约

```text
ensure_space(space_id, spec) -> generation
enqueue_upsert / enqueue_delete
drain_outbox(limit) -> processed
rebuild_index(space_id) -> from cache, bump generation
search_cache / disable_vector -> FTS-only path intact
```

无 embedding provider 时：outbox 可写，但 drain 标记 `skipped_no_provider`，不阻塞聊天。

删除：enqueue delete；tombstone 优先；迟到 upsert 若 tombstone 则 drop。

## [S3] Out of Scope

真实 embedding 模型、Milvus X1 联调。

## Tasks

- [x] T1: 0008 + EmbeddingIndexStore
- [x] T2: outbox drain / rebuild / tombstone drop
- [x] T3: 对话挂钩 enqueue + 测试（FTS 仍可用、重建 generation）
