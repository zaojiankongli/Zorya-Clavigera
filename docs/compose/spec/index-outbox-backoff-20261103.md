# 索引 outbox 退避与失败读数 — 2026-11-03

`index_outbox` 从 `0008_embedding_outbox` 起就有 `attempts` / `last_error`
两列，但两列只在 INSERT 时被写过一次。嵌入调用失败的行留在 `pending`，
`attempts` 永远是 0，下一回合立刻重试同一个失败：

- 一个挂掉的 Embedding 网关会让每一回合都花一次网络往返；
- 从诊断页看不出「它已经连续失败很多次了」，只有一行 pending。

## 范围

- `core/src/sora/cognition/indexing.py`
  - 新增 `RETRY_BASE_SECONDS = 30.0`、`RETRY_CEILING_SECONDS = 3600.0`。
  - `drain_outbox` 的查询只选「到点该重试」的行：
    `attempts = 0` 的新行立即处理；失败过的行要等
    `BASE * 2**(attempts-1)`，第 6 次以后固定在 `CEILING`。
  - 拿不到向量的行不再静默 `continue`：留在 `pending`，
    `attempts + 1`，`last_error = 'embedding_unavailable'`。
  - 成功写回时 `attempts = 0`、`last_error = NULL`。
  - `stats()` 增三个读数：`retrying_outbox`（正在退避的行数）、
    `max_attempts`（其中最大的一次）、`last_outbox_error`（最近一条错误）。
    `memory.index.stats` 原样带出，诊断页读得到。
- `tests/test_index_outbox_backoff.py`（新增 5 条）：失败计一次尝试、
  窗口内不重试、窗口按 2 的幂增长且在上限处停止、成功清空失败记录、
  stats 报出正在退避的行。

## 语义

- 退避只作用于嵌入失败。已被丢弃的行（墓碑、代次不符、revision 落后）
  不进入退避，它们的结论是终态。
- 退避是存储读数，跨重启有效：`updated_at` 与 `attempts` 都在库里，
  Core 重启后不会立刻重撞。
- 失败行同时会通过 `health-wiring-20261103.md` 接上的 `indexing` 部件
  出现在诊断页；看板说「连续失败」，outbox 说「哪一行、失败几次」。

## Verification（真实跑过的命令与读数）

- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_index_outbox_backoff.py`
  → 5 passed。
- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_embedding_outbox.py
  ../tests/test_embedding_batching.py ../tests/test_assertion_revision.py
  ../tests/test_index_outbox_backoff.py` → 56 passed。
- `cd core && uv run ruff check src ../tests scripts ../scripts` → All checks passed。

## 诚实清单（未做项）

- 没有「永久放弃」上限：一个永远失败的行会无限退避（每小时一次），
  并在 `last_error` 里留下读数。要不要在某个次数后丢弃，需要产品决定
  （丢弃意味着这条事实永远不进向量检索，只剩 FTS）。
- 退避窗口是常量，不可配置。当前没有用户可见的调参需求。
