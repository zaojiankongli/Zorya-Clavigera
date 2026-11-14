# 对象仓内容去重 — 2026-11-08

延后项（2026-11-07 triage #3「跨重启媒体级判重」）收口。

## 缺口

`put_bytes` 每次调用都 INSERT 一条新的 assets 行。对象**字节**按内容寻址
（`dest.exists()` 已跳过重写），但元数据行随重复落仓累积：平台跨重启重推
旧事件时，进程内 `_delivered` 判重失效，每次重推都多一条带活跃 owner 引用
的资产行。

## 范围

- `core/src/sora/store/objects.py`：`put_bytes` 的元数据事务先按
  `content_hash + media_type + sensitivity + encryption_state` 查活跃资产，
  命中即复用其 `asset_id`（跳过 assets INSERT），引用簿记照常登记新 owner。
  对象字节路径不变（内容寻址 + dest.exists() 复用）。
  - 四元组匹配的原因：media_type 与 sensitivity/encryption_state 参与
    资产身份（同字节不同类型是不同资产；加密档位决定 object_key 前缀）。
- `tests/test_object_content_dedup.py`（新增 5 条）：同内容复用同一
  asset_id、不同内容各得一行、同内容不同 media_type 是不同资产、去重后
  读回逐字节一致、四次重推收敛到同一个 asset。

## Verification（真实跑过的命令与读数）

- `uv run pytest -q -c pyproject.toml ../tests/test_object_content_dedup.py`
  → 5 passed。
- 对象仓相邻套件：test_asset_get / vault_lock_service / rekey_and_restore /
  inbound_message_chain / qq_inbound_media → 60 passed。
- `uv run ruff check src ../tests` → All checks passed。
- 全量读数见 `output/suite-20261108b.log`（第一轮暴露旧固定：test_vault_store
  的 test_put_get_and_dedupe 断言 `asset_id !=`，固定的是被取代的旧行为——
  按新契约更新为同内容收敛同一 asset_id，owner 差异在引用层；更新后全量
  读数见 `output/suite-20261108c.log`）。

## 诚实清单（未做项）

- 引用簿记在去重路径上仍登记新 owner 的引用行（语义真实：新 owner 确实
  引用这份内容）；GC 按「活跃引用 + 消息行引用」的既有规则不受影响。
- 并发双 put 同内容的最坏情况是两行同内容资产（SQLite 单写者下窗口极小），
  下一次落仓仍会收敛到最新一行；不为此引入唯一索引锁。
- asset_id 变化对外可见面：`asset.get`/`media_type_for_object_key` 都按
  object_key 寻址，不按 asset_id——去重对读口透明。
