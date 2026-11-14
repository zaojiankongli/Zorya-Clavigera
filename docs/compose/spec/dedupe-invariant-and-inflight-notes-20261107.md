# 两个留档项的收尾：去重不变式显式校验与在途分支的边界语义 — 2026-11-07

P-388 延后清单至此全部收口（#1→P-391、#3/#5/#6→P-392、#4→P-390；
本片收最后两条小项：#2 与 ocr review 里一条「不可达分支」的注释建议）。

## 一、对象仓去重的键一致校验（延后 #2）

`put_bytes` 的内容去重按 (content_hash, media_type, sensitivity,
encryption_state) 匹配活跃资产，命中就复用 `existing` 的 asset_id。
不变式「同一 content_hash + 同一加密档位导出的 object_key 必然相同」
只在加密参数（OBJECT_MAGIC 版本、DEK）不变的前提下成立——将来加密
参数版本化后，旧行可能指向另一份字节，复用它会把新 owner 的引用挂到
旧字节上。

改动：命中时显式校验 `existing["object_key"] == object_key`，不一致
就不复用，走新行分支（内容字节按 `dest.exists()` 各自寻址，两行并存
无冲突）。这是把「今天恰好成立」变成「将来不成立时会走对的路」。

## 二、qq_bot 在途去重分支的边界语义（review 注释建议）

`_media_inflight` 的命中分支在线档上不可达（接收循环单会话单任务
串行，`finally` 里就摘除）——但直接删掉会丢掉「将来接收改成并发时」
的保护。补注释写清三件事：它守的是什么形状、为什么现在不可达、命中
时的补偿语义（不下载、不 submit、也不写 `_delivered`——平台对未确认
的事件会重推，消息不会被丢）。

## Verification（真实跑过的命令与读数）

- `test_object_content_dedup` / `test_vault_store` / `test_asset_get` /
  `test_inbound_message_chain` → 34 passed。
- `test_qq_adapter` / `test_qq_inbound_media` → 106 passed。
- ruff 全范围 → All checks passed。

## 诚实清单（未做项）

- 「加密参数版本化后旧行指向另一份字节」没有测试驱动——那需要先造出
  两个 OBJECT_MAGIC 版本，属于将来的轮换切片；本片只保证形状走对。
- 在途分支仍无行为测试（它在线档不可达）；语义由注释与将来并发化的
  切片共同承担。
