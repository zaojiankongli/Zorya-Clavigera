---
feature: m0-sqlite-vec
status: delivered
updated: 2026-09-17
branch: m0-skeleton
commits: 8de9ab35ed83001665731b30cce995fd4e75f9f6..26e74e26663edcd0f17a636b6ab8fa777e440107
---

# M0：sqlite-vec 可选向量能力

## Report

**What was built** — `sora-core[vector]` extra（`sqlite-vec==0.1.9`）。`ensure_vec` 在连接事件里剥到 `sqlite3.Connection` 并加载扩展；注册监听后 `engine.dispose()` 清空旧连接池，避免「先建连接再加载」导致失败。契约测试覆盖版本读取、cosine KNN、重连后仍可加载、删除后不再命中、未装扩展时普通 SQLite 仍可用。Core CLI `--enable-sqlite-vec` / `SORA_SQLITE_VEC=1`；health 可选字段 `sqlite_vec`。vec0 表用 `rowid` 作为向量主键。

**Verification** — 在 `core/`：
- `uv sync --extra dev --extra vector` PASS
- `uv run ruff check src ../tests` PASS
- `uv run pytest -q` PASS **26**
- sqlite-vec 四项：ensure / knn+delete / reconnect / missing-ext 全 PASS

**Journey log**
1. `load_extension('vec0')` 不对；应用 `sqlite_vec.load(raw_sqlite3_conn)`。
2. aiosqlite 包装上的 `enable_load_extension` 是协程；必须 peel 到 `sqlite3.Connection`。
3. 先 `apply_migrations` 再 `ensure_vec` 会复用无扩展的池连接 → dispose 后再探测。
4. vec0 虚拟表无 `id` 列，增删查用 `rowid`。

## [S1] Problem

M0 要求验证 sqlite-vec 在本环境可加载、可查询，并在扩展不可用时仍能靠 SQLite/FTS 路径运行。当前 Core 只有普通 SQLite，没有向量扩展加载与禁用路径。

## [S2] Design

### 依赖

- `sqlite-vec==0.1.9` 作为 **optional** extra：`sora-core[vector]`
- 默认安装不含向量；启用时才安装并加载

### 行为

- `sora.store.vector.ensure_vec(engine) -> bool`：每连接尝试 `load_extension`，失败返回 False 不抛致命错误
- 启动 `--enable-sqlite-vec` 或环境 `SORA_SQLITE_VEC=1` 时加载；health 可报告 `sqlite_vec: enabled|disabled`
- 基础表 `vec_probe_items(id, embedding BLOB float32, meta TEXT)` 仅用于契约测试，不进入角色业务表语义

### 测试（契约）

1. 加载扩展并读取版本
2. 插入 float32 向量，cosine KNN 返回正确 ID
3. 销毁连接池重连后仍可加载
4. 删除向量后查询不再返回
5. 未安装扩展时 `ensure_vec` 返回 False，普通 FTS/SQLite 测试仍通过

### 冻结

记录 PyInstaller 参数（与历史验证一致）：

```text
--collect-binaries sqlite_vec
--hidden-import aiosqlite
--copy-metadata sqlite-vec
```

本片不产出完整 onedir Core 冻结包；只保证 Python 侧契约与文档。

## [S3] Out of Scope

- Milvus / X1
- 中文语义质量与大规模性能
- Embedding provider 接入

## Tasks

- [x] T1: optional extra 与 ensure_vec — acceptance: 未装扩展时不崩溃；装了可加载 (covers: S2)
- [x] T2: 契约测试 — acceptance: 版本/KNN/重连/删除/禁用路径 (covers: S2; depends: T1)
- [x] T3: health 可选字段与文档 — acceptance: health.state 可带 sqlite_vec 状态 (covers: S2; depends: T1)
