---
feature: m5-restore-lineage-fork
status: delivered
updated: 2026-09-18
branch: master
commits: b077243..HEAD
---

# M5：备份恢复 + 实例连续性首版（lineage / 分叉检测 / 只读查看）

## Report

**What was built** —

- `continuity/lineage.py`：`LineageRegistry`（character/lineage/instance/device/branch 五层身份 + writer_epoch，存于 `app_meta` 的 `lineage.*` 键，无需新迁移）；`fork_lineage`（同 lineage 换 branch/instance、epoch+1、历史记录）；`compare_states` 分叉检测纯函数（不同 branch / epoch 错位 / 同 branch 内容摘要不一致 → 潜在分叉，需用户裁决）；`state_digest` / `digest_db_file` 对离线库与活跃库使用同一摘要公式
- `store/backup.py`：
  - manifest 新增 `lineage` 段
  - **Replace Restore**（spec §4）：`stage_restore` → `pending-restore.json` → 下次启动 `open_store` 在打开引擎**之前** `apply_pending_restore` 执行；恢复前先把当前库（含 WAL/SHM）归档为 `backups/rollback-<ts>/` 回滚包，不静默覆盖
  - **fork 保护**：活跃库存在比备份更新的 messages/events 时，未显式 `confirm_overwrite` 拒绝 staged（spec §12"旧备份不会静默覆盖新经历"）
  - 恢复完成后 writer_epoch 轮换 +1 并写 history（spec §5：旧 epoch 副本可检测为陈旧）
  - **Clone for Inspection**：`open_backup_read_only` 以 `mode=ro` URI 打开备份，返回计数/迁移/lineage 摘要，零写入
- 协议与 IPC：`lineage.get` / `lineage.fork` / `fork.detect`（对比当前状态与备份状态）→ `lineage.state`；`backup.restore`（staged，返回 `restart_required`）/ `backup.inspect` → `backup.state`
- 失败路径诚实：损坏备份拒绝 stage/restore；pending 文件损坏或备份缺失时消费标记、返回 `restored: False`、不影响现有数据，不会卡死启动

**Verification** —

- `cd core && uv run ruff check src ../tests`：PASS
- `uv run pytest -q`：**142 passed**（新增 16：lineage 6、backup restore/inspect 8、wire 2）
- `uv run python scripts/generate_protocol.py`：schema/TS/fixtures 重新生成
- `uv run python scripts/acceptance_smoke.py`：ACCEPT_SMOKE_OK（启动路径含 lineage ensure）
- `cd shell && pnpm build`（vue-tsc + vite）：PASS

**路线图诚实对照（M5 剩余项）**

| 项 | 状态 |
|---|---|
| 备份创建/校验/恢复/只读查看 | 完成（开发机级） |
| lineage/instance/branch ID、writer epoch、fork 检测、fork 命令 | 完成（规则级） |
| Migrate（迁移包/handoff token/旧实例退役） | 未做 |
| 干净机无 Python 安装 / NSIS 实包 / WebView2 缺失 | 未做 |
| 签名与更新通道 / 30-90 天长期试用 | 未做 |

## [S1] Problem

M5 要求"备份/导出/恢复与诊断"，此前只有 create/verify/list，没有恢复路径；
instance-continuity 规格的首版要求（五层身份、epoch 轮换、分叉检测、只读查看）全部缺失。
恢复旧备份会静默覆盖新经历，两份副本再次接触无法发现分叉。

## [S2] Design

### 身份存储

`app_meta` 键 `lineage.character_id/lineage_id/instance_id/device_id/branch_id/writer_epoch/created_at/updated_at/history`。
不建新表：身份随 `create_backup` 的 manifest 与库文件本身自然携带。

### 恢复 = 重启边界

Replace Restore 只在引擎打开前的启动窗口执行（`open_store` 开头）。
IPC `backup.restore` 只做 stage（校验 + 新旧检测 + 写 pending 标记），壳负责重启 Core。
避免在引擎持连接时做文件替换的陈旧 inode 问题。

### 分叉检测

`compare_states(current, candidate)`：
- lineage 不同 → unrelated（不可合并）
- 同 lineage 不同 branch → 分叉
- 同 branch：epoch 错位或 `state_digest`（messages/events/evidence/episodes/assertions 计数 + 最新消息时间）不一致 → 潜在分叉，`resolution_required: true`
恢复后 epoch 轮换保证"旧备份副本再接触"必然被检出。

### 活跃库只读检查

WAL 库不能用 `mode=ro` URI（-shm 需写权限），改用普通连接 + `PRAGMA query_only=ON`；
离线备份文件仍用 `mode=ro` URI（写操作在 SQLite 层被拒，测试验证）。

## [S3] Out of Scope

Migrate 迁移包与 handoff token、旧实例退役状态机、受限合并 plan/commit、
多设备 lease authority、NSIS/签名/更新通道（保持 M5 剩余清单）。

## Tasks

- [x] T1: LineageRegistry + fork + compare_states + digest
- [x] T2: stage/apply/restore + rollback pack + confirm gate + read-only inspect
- [x] T3: 协议/IPC/壳接线 + 生成 TS
- [x] T4: 测试 16 项 + ruff/pytest/smoke/shell build 全绿
- [x] T5: 切片报告与诚实清单
