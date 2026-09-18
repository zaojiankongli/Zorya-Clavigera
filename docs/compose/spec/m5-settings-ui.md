---
feature: m5-settings-ui
status: delivered
updated: 2026-09-19
branch: master
commits: 5ea4340..HEAD
---

# M5：设置面板（诊断 / 备份恢复 / 实例身份 / 迁移 / 记忆遗忘）

## Report

**What was built** —

- `shell/src/components/SettingsPanel.vue`（新组件，挂在主窗底部）：
  - **诊断**：`diag.get` → core 版本、db_ok、model/voice profile、数据目录、运行时长、vec 状态
  - **备份与恢复**：`backup.create` / `backup.list` / `backup.verify`；`backup.restore`
    带显式确认门——活动数据比备份新时展示 `requires_confirmation` 与较新内容统计，
    勾选「我确认可能覆盖较新的数据」才传 `confirm_overwrite`；UI 明示恢复在重启 Core 后生效
  - **实例身份**：`lineage.get` → lineage/branch 短 ID、writer epoch、实例状态、state digest；
    `lineage.fork` 要求填写原因（空原因禁用按钮）
  - **迁移**：`migration.prepare` → 包目录 + handoff token **一次性展示**（复制按钮 +
    「token 只显示一次」警示），并刷新实例状态（quiescing）
  - **记忆**：`memory.search` 展示命中（display + id），逐条 `memory.forget`；
    遗忘成功从列表移除并提示墓碑语义
- `App.vue`：`send()` 增加可选 `expect` 响应类型参数（按命令声明期望的回包类型），
  返回类型改为 `CoreReply`；未鉴权时设置面板全部按钮禁用

**Verification** —

- `cd shell && pnpm build`（vue-tsc --noEmit + vite）：**PASS**
- 面板使用的全部 IPC 命令（diag.get、backup.*/lineage.*/migration.prepare/memory.*）
  已由 core 侧 wire 测试端到端覆盖（150 passed，见 m5-restore-lineage-fork / m5-migrate-retire）
- 诚实标注：Tauri 窗口内的**交互验收未做**（需 `pnpm tauri dev` 人工查看）；
  本片验证为类型级 + 底层协议端到端

## [S1] Problem

forward-plan-after-m5 第 1 项：备份/恢复/迁移/诊断/记忆遗忘等能力只有 IPC，
没有界面，用户无法触达。

## [S2] Design

- 设置面板独立组件（App.vue 已 859 行，不再膨胀），通过 `send` prop 复用既有
  WS 请求/响应匹配；`expect` 参数使命令与回包类型显式配对
- 破坏性操作全部有门槛：恢复需确认勾选且展示较新内容统计；分叉需原因；
  token 一次性展示不落状态
- 迁移接收（新设备端）不做进本实例 UI：accept 只对全新数据目录执行，
  运行中实例不能原地被替换（与 m5-migrate-retire 的设计一致）

## [S3] Out of Scope

迁移接收 UI（新设备端 CLI/后续版本）、care/identity/skill 等 C5 面板的界面化、
样式打磨与浮窗入口。

## Tasks

- [x] T1: SettingsPanel 五个分区
- [x] T2: send() expect 参数 + 挂载
- [x] T3: pnpm build 绿
- [x] T4: 切片报告
