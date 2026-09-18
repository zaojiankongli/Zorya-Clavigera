---
feature: m5-migrate-retire
status: delivered
updated: 2026-09-18
branch: master
commits: 5fc896d..HEAD
---

# M5：迁移包 + Handoff Token + 旧实例退役（实例连续性首版收尾）

## Report

**What was built** —

- `continuity/migration.py`：
  - **prepare_migration**（旧设备，spec §4 步骤 1-4）：一致性备份 state.db + 对象仓整树 + manifest（lineage、state_root_hash、逐文件 sha256、migrations 清单）；一次性 handoff token 明文只返回一次，manifest 只存其 sha256；本实例标记 `quiescing`；已非 `active` 的实例拒绝再 prepare
  - **verify_migration_package**（新设备步骤 5，只读）：token 哈希、全部文件哈希、state root hash 校验，零安装
  - **accept_migration**（新设备步骤 6）：校验通过后安装为**全新数据目录**的 active writer；writer epoch 轮换 +1、`instance_state=active`、写入 handoff receipt 到继承的 lineage history；目标已有数据库时拒绝（替换是 Restore 的职责，不是迁移的）
  - 对象仓随包走（spec §12「只复制 state.db 遗漏对象」失败模式）
- **实例状态机**（spec §10）：`LineageRegistry.set_instance_state`，七态与 history 记录；明确不假装离线互斥（spec §5 诚实边界写进 docstring）
- **IPC**：`migration.prepare` / `migration.verify` → `migration.state`；`lineage.retire` → `lineage.state`。`accept` 故意**不**做成对运行中实例的 IPC 命令——它只对尚未运行的新数据目录执行，与 `apply_pending_restore` 同类
- 迁移包 v1 不加密，manifest 明确写 `encryption: "none"`，不假装已加密

**Verification** —

- `cd core && uv run ruff check src ../tests`：PASS
- `uv run pytest -q`：**150 passed**（+8：迁移往返、错误 token、篡改包、拒绝已有目标、非 active 拒绝 prepare、退役状态、wire 端到端）
- 协议 schema/TS/fixtures 重新生成；`acceptance_smoke.py` ACCEPT_SMOKE_OK；`shell pnpm build` PASS

**路线图诚实对照**

| 项 | 状态 |
|---|---|
| Replace Restore / Read-only Inspection / Migrate（§13 首版三件套） | 完成（开发机级，双目录模拟两台设备） |
| 手 off manifest + root hash + epoch 轮换 + 退役 | 完成 |
| 加密迁移包 / 在线 lease authority / 受限合并 | 未做（首版明确后置） |
| 真实两台物理设备迁移实测 | 未做（需要第二台机器） |

## [S1] Problem

实例连续性首版三件套（Restore / Read-only / Migrate）只剩 Migrate；用户换机时无法把
谱系连同对象仓完整带走，也无法把旧实例退役成已声明的非 writer。

## [S2] Design

- 迁移包 = 目录（state.db + objects/ + migration.manifest.json），manifest 自带全部文件哈希与 root hash，token 哈希防未授权接收
- accept 前置条件：目标无数据库（fresh install），不做覆盖
- 状态机只是声明契约：旧设备离线仍技术上可写（spec §5 明说不承诺互斥），但 epoch/branch/root hash 使任何再次接触都能检测分叉
- IPC 不暴露 accept：运行中实例的数据目录不可被原地替换

## [S3] Out of Scope

加密迁移包、在线 lease authority、受限合并 plan/commit、真机迁移实测。

## Tasks

- [x] T1: prepare/verify/accept + 状态机 + 退役
- [x] T2: 协议/IPC/app 接线 + TS 生成
- [x] T3: 8 项测试 + 全量验证绿
- [x] T4: 切片报告
