---
feature: conversion-rollback-archive-decision
status: 选项 A 已实现（只告知，不改数据；见 conversion-rollback-notice-20261019.md）；B1/B2/C 仍待拍板
updated: 2026-10-19
baseline: HEAD 5cfa125 + 本片只新增一个测量探针与本文
---

# P-02 决策草案：转换后的「明文整库回滚归档」怎么办

**本文不改任何产品行为。** 它把三选项的影响、风险、工作量与验收写清楚，供用户拍板；
探针 `core/scripts/probe_conversion_rollback_archive.py` 已在真实转换上量过现状。

## 1. 实测现状（不是读码推断）

真跑：明文库 → 暂存转换 → 带 `SORA_DB_KEY` 启动完成转换 → 检查归档。

```json
{
  "recovery_boot_ready": true,
  "converted_db": "ENCRYPTED",
  "marker_consumed": true,
  "archive_path": "backups/conversion-rollback/state.db",
  "archive_exists": true,
  "archive_header": "PLAINTEXT",
  "archive_bytes": 1015808,
  "archive_sqlite_tables_without_key": 237,
  "archive_file_count_in_dir": 1,
  "single_fixed_archive_name": true,
  "shell_mentions_archive": false
}
VERDICT: PLAINTEXT_WHOLE_DB_ARCHIVE
USER_IS_TOLD: no
```

结论：转换成功后，磁盘上确实留着一份**未加密的整库副本**（本机样例 1,015,808 B，
无钥匙可读出 237 张表），文件名固定、每次覆盖；**shell 全仓 0 处提及**，用户不知道它存在。

## 2. 为什么这算 P0（隐私承诺）

- 用户以为「已加密」，但同一数据根下有一份明文副本；
- 它不受保险库保护（vault 只保护 `data/state.db`）；
- 每次转换覆盖同名文件，更早的回退点不存在；
- 当前 UI 没有任何位置说明这一点。

## 3. 三选项

### 选项 A：UI 明确告知（不改变数据行为）

- **做什么**：Core 在 `vault.status` 里报告归档状态（是否存在、大小、路径），
  VaultPanel 渲染一条可读提示（例如「磁盘上保留了一份未加密的回滚副本：…（大小 …）；转换成功后
  可选择删除」）；可选加「打开所在文件夹」。
- **影响**：用户第一次知道这件事；不改善数据保护，但隐私承诺不再默默失效。
- **风险**：低。需要同步 IPC 类型/协议生成、壳 + e2e；注意不要把路径当 secret 打日志。
- **工作量**：小（1 片：payload 字段 + 面板提示 + 静态测试 + 一条渲染断言）。
- **验收**：真渲染断言提示出现；payload 字段在无归档时为 null/absent；不改变现有转换结果。

### 选项 B：转换成功后删除，或加密归档

- **B1 删除**：adoption 成功后删除 rollback 归档。
  - 影响：少一份明文副本；但**失去**「转换后库不可读」时的回退点（设计把它当安全网）。
  - 风险：中。若转换产物后来损坏，用户没有回退路径。
  - 工作量：小（一处 unlink + 测试），但需要产品接受「没有回退」。
- **B2 加密归档**：用保险库 VMK/导出密钥加密归档，解锁后才可解密恢复。
  - 影响：回退点保留且受保护。
  - 风险：中高。恢复流程要在解锁之后；隐私库 sealed 启动期无钥匙；需要新格式/迁移与恢复演练。
  - 工作量：大（新格式 + 恢复路径 + 矩阵/崩溃窗口扩展）。
- **验收**：归档文件头非明文或不存在；恢复演练可读出且与转换前一致；矩阵/崩溃测试更新。

### 选项 C：纳入保险库保护/搬进加密存储

- **做什么**：归档作为受保护对象存放（如放在对象仓并登记 sensitivity），恢复按保险库权限解密。
- **影响**：最完整地消除「明文整库」；与 11.6 的其它资产一致。
- **风险**：中高——对象仓现在是否存整库级对象、恢复路径、容量与清理策略都要重新设计。
- **工作量**：大（设计 + 迁移 + 恢复 + 清理 + 验收矩阵）。
- **验收**：转换后明文整库不再落盘；恢复仍可在解锁后完成；备份/清理/保留策略覆盖归档。

## 4. 工程建议（供参考，不是决定）

1. **立即做 A**：成本最低、消除「默默失效」的隐私承诺；不阻塞后续 B/C。
2. **B 与 C 的取舍由产品定**：核心是「转换后的回退点值不值得保留一份受保护的副本」。
3. 无论选哪条，**先补一个「归档状态」的可观测面**（payload/日志），否则下一轮还是只能读码。

## 5. 决策后我会怎么落

- 选 A：`vault.status` 加 `conversion_rollback` 字段 + VaultPanel 提示 + 静态/渲染测试；
- 选 B1：adopt 成功后删除 + 文档/测试明确「无回退」；
- 选 B2/C：先出实现设计（格式、密钥来源、恢复路径、矩阵扩展），再按切片落。

**在此之前不改行为**：§11.6 不应被表述为「已加密完成」——本机实测已证明明文副本存在。

## 6. 复现

```powershell
cd core
uv run python scripts/probe_conversion_rollback_archive.py
# CONVERSION_ROLLBACK_ARCHIVE_MEASURED + VERDICT/USER_IS_TOLD
```


## 7. 实施状态（2026-10-19 更新）

- **A 已实现**：`vault.status` 始终携带 `conversion_rollback`（exists/bytes/relative_path），
  VaultPanel 渲染 `vault-conversion-rollback-notice` 提示；sealed 旅程 16 步真渲染，
  含「转换前通知不在」的负对照。**没有删除、加密或迁移任何归档**。
- **B1 / B2 / C 仍未做**：等拍板。选项落地时需同步改
  `conversion_rollback_status` 的语义与该提示（静态测试会提醒）。
- 本机探针读数见 §1；A 的实现记录见 `conversion-rollback-notice-20261019.md`。
