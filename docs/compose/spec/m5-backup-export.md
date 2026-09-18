---
feature: m5-backup-export
status: delivered
updated: 2026-09-17
branch: m5-backup
commits: 2494f977b82a7c836a65202f17887238b105bc00..HEAD
---

# M5：备份导出与验收清单骨架

## Report

**What was built** —
- `store/backup.py`：SQLite backup API → `backups/state-<ts>.db` + manifest（hash、core 版本、迁移清单）
- `create_backup` / `list_backups` / `verify_backup`（损坏可检出）
- vault.json **不**打进数据库备份包

**Verification** — ruff PASS；pytest **124** PASS。

**M5 验收清单（执行状态）**

| 项 | 状态 |
|---|---|
| 备份创建与校验 | 代码完成并测试 |
| 干净机无 Python 安装 | 未做 |
| NSIS 实包 / WebView2 缺失 | 未做 |
| 签名与更新通道 | 未做 |
| 30/90 天长期试用 | 未做 |

## [S1] Problem

M5 要求设置、记忆管理、备份/导出/恢复与诊断。当前无备份产物。

## [S2] Design

### 备份

- `store/backup.py`：SQLite backup API 导出 `backups/state-<ts>.db` + `manifest.json`（schema versions, core version, file hash）
- 不复制 vault.json 明文密钥到导出包（DPAPI 包装文件单独策略）
- `backup.create(paths)` / `list_backups` / `verify_manifest`

### 验收清单文档

干净机/升级/卸载/签名步骤写入 Report，标注未执行项。

## [S3] Out of Scope

签名、自动更新、增量云备份。

## Tasks

- [x] T1: backup create + manifest
- [x] T2: verify + list
- [x] T3: 测试 + M5 清单 Report
