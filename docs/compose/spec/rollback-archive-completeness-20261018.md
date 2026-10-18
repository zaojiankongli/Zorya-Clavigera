---
feature: rollback-archive-completeness
status: bug fix (silent data loss in the safety net); 2 tests; mutation-verified
updated: 2026-10-18
baseline: 未提交工作树
---

# 回滚归档漏掉了还在 WAL 里的行——一个"安全的网"上有洞

## 1. 起因：一个我声称过、却从没验过的承诺

`adopt_converted_database` 在换主文件**之前**把活库拷到
`backups/conversion-rollback/`，docstring 里写着这让"错误的推广可恢复"。

**这是安全承诺，而此前只断言过"归档文件存在"**——从没验证：
①归档内容**完整**吗？②把它放回去**真的能恢复**吗？

## 2. 第一次验：承诺成立

500 行库 → 转换 → 归档 → 把归档拷回活库 → **500 行全在、明文、`row-0` 可读**。
`ROLLBACK_RECOVERS_OK`。**但那次我先 checkpoint 过，WAL 里没东西**——
这个前提把真正的风险遮住了。

## 3. 第二次验：洞在 WAL 里

300 行库，其中 **100 行已提交但仍在 `-wal`**（未 checkpoint），再走同一条路：

```text
[2] live rows=300, -wal=True
[5] rows IN THE ARCHIVE = 200 (live had 300)
ARCHIVE_INCOMPLETE
```

**归档只拷了主文件**（`shutil.copy2(live_path, archived)`），
**WAL 里那 100 行没进归档**。而归档是用户从错误推广里**回退的唯一依据**——
一个"回退"会把转换前**明明存在的数据**悄悄丢掉。
**带洞的安全网比没有网更糟，因为它被信任。**

## 4. 修法：归档前先 checkpoint

在 `copy2` 之前打开活库做 `PRAGMA wal_checkpoint(TRUNCATE)`，
把 WAL 折进主文件，**单文件归档才完整**。
这在此时是安全的：调用方已经声明**没有 engine**（`caller_has_no_engine=True`，
与替换本身依赖的是同一个声明）。
**打不开/无法 checkpoint 的库 → 拒绝归档并返回原因**，
而不是写一个会骗人的回退点。

修后同一条测量：**`rows IN THE ARCHIVE = 300` → `ARCHIVE_COMPLETE`**，
且完整回退流程仍 `ROLLBACK_RECOVERS_OK`。

## 5. 两项新测试（共 13 项），变异 1/1 杀死

- `test_the_archive_contains_rows_that_were_still_in_the_wal`：
  持有未 checkpoint 的已提交行（**用不关闭的句柄**——关闭会 checkpoint，
  第一次写这个测试时就踩了这个坑），要求归档行数 == 活库行数。
- `test_restoring_the_archive_really_brings_the_rows_back`：
  **真的执行回退**（把归档拷回活库），再以明文读回全部行——
  而不是只断言"文件存在"。

**变异**：删掉 checkpoint 块 → **WAL 行测试杀死它**。

## 6. 顺带发现（未修）

**被拒绝的推广也会留下归档**：`adopted=False`（替换被持有句柄拒绝）时，
归档已经写过了。修了 checkpoint 之后它**是当前状态的完整快照**，
所以不再具误导性，但**这个目录会留下一次没人要的副本**——
没有清理策略。见第 7 节。

## 7. 未做与边界（重要）

- **归档目录没有轮转/上限**：每次推广（含被拒的）写一份整库副本到固定目录、
  **覆盖同名文件**，所以不会无限增长，但**只保留最近一份**，
  更早的回退点不存在——**这是设计上的简化，不是缺口，但没有写明**。
- **没有测"checkpoint 失败"路径**：无法 checkpoint 时我选择拒绝并返回原因，
  但**这条分支没有测试**（难以安全构造一个能打开却无法 checkpoint 的库）。
- **真断电仍未测**（沿用 §6.170 的边界）：这里是逻辑验证，不是杀进程测试。
- **没有跨机/跨用户恢复**（§11.6 验收要求，需第二台机器）。
- 既有开放项不变：错误文本未翻译、无 e2e 失败路径、无 Tauri 人工点击、
  `already_encrypted` 在 UI 上不区分。
