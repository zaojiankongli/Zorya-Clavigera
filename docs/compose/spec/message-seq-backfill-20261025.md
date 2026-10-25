---
feature: message-seq-backfill
status: 已实现并复测（P-195：历史消息补上位置——迁移 0059 + 三条门）
updated: 2026-10-25
---

# P-195：历史消息要有位置

## 1. 缺的是什么

`messages.seq` 一直是个**默认 0 且没人设置**的列。P-194 跑真浏览器才发现这件事：于是「看更早的」永远找不到页、
「看上下文」也定位不到命中行的邻居。

插入侧在 P-194 已经修好（新消息取 `MAX(seq)+1`），但**老数据仍然是 0**——这些行永远翻不动。

## 2. 这一片做了什么

**迁移 `0059_message_seq`**：把每个对话里 `seq = 0` 的行按写入顺序（`created_at`、`rowid`）重新编号；
**已经有正数 `seq` 的行不动**，所以已经跑过插入侧修复的库保留现状。编号顺序与 `history()` 的读取顺序一致，
因此回填之后「最新一页」的内容**与回填前完全相同**（只是每行多了一个位置）。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_message_seq_backfill.py -q
    3 passed          # 每个对话从 1 编号 / 回填后翻页能用 / 已有正 seq 的行不动

    $ cd core && uv run pytest -c pytest.ini ../tests/test_ddl_single_source.py ../tests/test_adr_tables.py ../tests/test_architecture_layers.py ../tests/test_conversation_paging.py ../tests/test_search_context.py -q
    13 passed          # 结构门与既有翻页/上下文门都没被迁移碰坏

**负对照**：把迁移体换成 `return`（等于不回填）→ 两条断言当场红（`assert [0, 0, 0] == [1, 2, 3]`、翻页只拿到一页）；
还原后 3 passed。

## 3b. 全量 pytest 抓到的一处（52 红，同一个根因）

第一次跑全量：**52 failed**，症状全是 `SchemaTooNewError`——`_refuse_if_db_is_newer` 认为库里记录了一个
**本构建不认识**的迁移 id。

真因：迁移计划有两处登记——`MIGRATIONS`（id 与函数）**和** `MIGRATION_IDS`（顺序表）。我只加了前者。
于是「库里记着 `0059_message_seq`、但顺序表里没有它」= 无法定位 = 判定为更新的版本，**拒绝打开整个库**。

这条门很硬，也很有价值：**它宁可拒绝启动，也不猜**。代价是漏一处登记就是 52 条红——但那是正确行为，
改法就是补上 `MIGRATION_IDS` 那一行。

## 4. 边界（这一片**没有**证明的）

- **没有在真实用户库上跑过**：三条门都在临时库上，回填在大库上的耗时没量；
- **同一毫秒写入的行靠 `rowid` 排序**：SQLite 的 rowid 在 `INSERT .. SELECT` 之类的操作后可能不连续，
  但顺序性与写入顺序一致；本片依赖这一点，没有在并发写下验证；
- **回填不修「已被写入过正 seq 但顺序错」的库**：如果一个库在 P-194 之后、本次回填之前写过新消息
  （新消息从 1 开始），老行回填后可能与新行**重号**——本片没有检测重号，也没有去重；
- **迁移不可逆**：没有 down 迁移；
- 移动端与视觉没做；没有真机目视。