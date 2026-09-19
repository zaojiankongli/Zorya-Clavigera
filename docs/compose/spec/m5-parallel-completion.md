---
feature: m5-parallel-completion
status: delivered
updated: 2026-09-19
branch: master
commits: 5f61774..HEAD
---

# M5 并行收尾：批准 UI / 升级演练 / NSIS 实装演练 / 长 Soak

## Report

**What was built（两个并行子代理 + 主线演练）** —

- **壳内工具批准 UI**（`shell/src/App.vue`、`SettingsPanel.vue`）：
  `tool.approval_required` 按 operation_id 去重入队、`tool.result` 出队并记录、
  `shell.open_url` 展示；新分区「工具批准」列出待批准项（工具名/参数/剩余 TTL），
  批准/拒绝走 `tool.approve`/`tool.reject`，未鉴权禁用——模型工具环的 UI 闭环补齐
- **升级演练**（`store/upgrade.py` + `scripts/upgrade_drill.py` + 测试）：
  init/种子 → PRAGMA integrity_check → create_backup 快照 → 迁移幂等重放
  （applied 如实记录，当前为 []）→ health_probe → verify_backup；
  JSON CLI `UPGRADE_DRILL_OK/FAIL`。迁移链出现 v2 时即为真实跨版本演练工具
- **NSIS 本机实装演练**（主线，系统级操作串行执行）：
  1. 静默安装 `Sora-Setup-probe.exe /S` → `%LOCALAPPDATA%\Sora\app` 布局正确
     （sora-shell.exe + core/dist/sora-core onedir + 卸载器）+ 开始菜单快捷方式
  2. 从真实安装位置启动壳（无任何 env 覆盖 Core 解析）→ 壳经 exe 旁布局拉起冻结 Core
     → SORA_DATA_ROOT 指向临时目录建库成功
  3. 数据保留探针 → 卸载 `/S` → app 目录移除、快捷方式移除、**data/probe.txt 保留**
     （ADR-09 卸载策略实测生效）
  4. 现场还原：无残留进程、无残留目录
- **长 Soak**：300 消息（interval 0.05s）+ restart-after 200：
  **300/300 acked、0 failed、restart_resumed=true、DB +4.83MB、无进程残留**

**Verification** —

- `uv run ruff check src ../tests scripts`：PASS；`uv run pytest -q`：**157 passed**
- `pnpm build`（vue-tsc + vite）：PASS（含批准 UI 改动）
- 升级演练 CLI 实跑：六步全 ok，UPGRADE_DRILL_OK
- NSIS 演练四项断言全过（见上）；长 soak SOAK_OK（JSON 报告在案）

**路线图对照更新** —

| 项 | 状态 |
|---|---|
| 设置/记忆管理 UI（含工具批准） | 完成 |
| NSIS 当前用户安装 | 完成（构建 + 本机安装/卸载/数据保留演练；本机 ≠ 干净机） |
| 升级演练工具 | 完成（跨版本真实演练等 schema v2） |
| 连续运行/DB 增长/资源释放 | 完成（开发机级证据：300 消息 + 重启；仍非 30/90 天真人试用） |
| 干净机 / WebView2 缺失 / 签名 / MiMo TTS / 30-90 天试用 | 未做（外部条件，见 forward plan） |

## [S1] Problem

forward plan 剩余的本地可执行项需要收尾：批准流无 UI、升级演练无工具、
安装包从未在真实文件系统演练、soak 只有 30 消息级证据。

## [S2] Design

- 并行分工：子代理 A 只动 shell 两文件、子代理 B 只新建 core 三文件（文件域互斥），
  主线独占系统级安装演练；合并前主线复跑全部门禁（ruff/pytest/pnpm build）并人工审查 diff
- 升级演练设计为"步骤记录 + 如实上报"：幂等重放 applied=[] 是当前事实而非伪装；
  未来 schema v2 时同一工具直接变成真实跨版本演练
- 安装演练可逆优先：探针数据只写入新建 data 目录，卸载验证后整目录还原

## [S3] Out of Scope

干净机验收、WebView2 缺失引导、签名、MiMo TTS、30/90 天真人试用（外部条件）。

## Tasks

- [x] T1: 子代理 A 批准 UI（人工审查 + build 验证）
- [x] T2: 子代理 B 升级演练（人工审查 + 157 passed + CLI 实跑）
- [x] T3: NSIS 本机安装/验证/卸载/数据保留演练
- [x] T4: 长 soak 300 消息 + 重启
- [x] T5: 分片提交与报告
