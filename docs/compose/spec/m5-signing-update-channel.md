---
feature: m5-signing-update-channel
status: delivered
updated: 2026-09-19
branch: master
commits: 5be06df..HEAD
---

# M5：签名流水线准备 + 更新通道演练 + 14 分钟长 Soak

## Report

**What was built** —

- **签名流水线**（`installer/sign_probe.ps1`，正式 CA 证书的完整预演）：
  自签名 CodeSigning 证书（CN=Sora Dev Signing，2 年）→ 导入机器级受信任根 →
  `Set-AuthenticodeSignature` 签名安装包 → `Get-AuthenticodeSignature` 验证 Valid →
  **篡改拒绝**：翻转哈希覆盖区（文件中部）单字节 → `HashMismatch`（PE 尾部填充区
  不在 Authenticode 覆盖范围，首次用末字节测试无效属预期，已修正测试方法）
- **版本号升 0.1.1**：`core/src/sora/__init__.py`、`core/pyproject.toml`、安装脚本同步
- **更新通道演练（0.1.0 → 0.1.1 原地升级）**，六步全过：
  1. 停止核心（更新前置条件）
  2. 更新前快照备份（backup_id=20260919T034357Z）
  3. 0.1.1 安装包（已签名）覆盖安装
  4. 数据保留：1 条消息 + lineage writer_epoch=1 原样
  5. 新版启动：`core_version=0.1.1, db_ok=true`
  6. `upgrade_drill` 六步全 ok（完整性/快照/幂等重放/校验，core_version=0.1.1）
- **14 分钟长 Soak**：1500 消息、interval 0.35s、restart-after 800：
  **1500/1500 acked、0 failed、restart_resumed=true、DB +7.77MB、SOAK_OK**

**Verification** —

- `uv run ruff check src ../tests scripts`：PASS；`uv run pytest -q`：**160 passed**
- 签名流水线：SIGN_PIPELINE_OK（Valid + HashMismatch）
- 升级演练：UPGRADE_DRILL_OK（六步）
- 长 soak：SOAK_OK（JSON 在案）；卸载后现场还原，无残留

**路线图对照更新** —

| 项 | 状态 |
|---|---|
| 签名单独准备 | 完成（自签名全流程；**正式分发需 CA 证书**，流程不变） |
| 更新前停止核心、快照备份、迁移重放与回滚演练 | 完成（原地升级六步实测） |
| 连续运行证据 | 完成（14.2 分钟 1500 消息级；30/90 天仍需真人墙钟时间） |

## [S1] Problem

M5"签名安装单独准备"与"更新前停止核心、快照备份、schema 迁移与回滚演练"
没有任何实机演练；长 soak 只有 300 消息级证据。

## [S2] Design

- 签名流水线做成幂等脚本：证书缺失自动创建，生产换 CA 证书后同一脚本可用；
  篡改检测必须打在被签名哈希覆盖的字节区（Authenticode 排除 PE 尾部）
- 升级演练编排即未来更新器的验收脚本：停核 → 快照 → 覆盖 → 数据断言 → 健康断言 → 演练工具

## [S3] Out of Scope

真实 CA 证书采购、自动更新通道（下载/校验/回滚的服务端）、30/90 天真人试用。

## Tasks

- [x] T1: 签名脚本 + 证书 + 篡改拒绝
- [x] T2: 版本 0.1.1 + 重建 + 覆盖安装演练六步
- [x] T3: 14 分钟 1500 消息 soak
- [x] T4: 切片报告
