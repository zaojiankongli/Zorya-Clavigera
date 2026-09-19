---
feature: milestone-m5-final
status: delivered
updated: 2026-09-19
branch: master
commits: 2494f97..HEAD
---

# 里程碑报告：M0–M5 全量交付状态（2026-09-19）

取代 `milestone-m0-c5.md` 的过时对照表；切片明细见 compose/spec/ 各报告。

## Report

**What was built（在 M0–C5 主干之上，本阶段补完）** —

- **M5 分发链**：备份（manifest+lineage）/ 恢复（回滚包+确认门+epoch 轮换）/
  只读查看 / 迁移（包+handoff token+全新目录接收）/ 退役 / 分叉检测；
  NSIS 实包（含 WebView2 在线引导分支）+ 本机安装/卸载/数据保留演练；
  签名流水线（自签名全流程 + 篡改拒绝）；0.1.0→0.1.1 原地升级六步演练；
  干净机环境隔离模拟（无 Python + 全新中文/空格 LOCALAPPDATA）；
  跨设备迁移演练（隔离环境无 Python 接收 → 身份延续 + epoch 轮换）
- **M1 真模型链**：DashScope qwen-flash 流式/持久化/取消纪律/记忆闭环/
  **工具环**（低风险自动执行回传、需批准诚实停机）/ 跨回合工具记忆（本切片）；
  persona 运行模式对齐；UTF-8 stdio 修复
- **M3 语音**：MiMo TTS 真实适配器（assistant 角色契约、24000Hz PCM16 实证）
  + 五类中文评测全过 + WAV 试听存盘；非流式限制如实记录（分句队列承接首音延迟）
- **壳**：设置面板（诊断/备份/恢复/身份/迁移/记忆/工具批准）；批准流 UI 闭环
- **质量**：166 tests、ruff 绿、soak 1500 消息/14 分钟级、会话复审（2 缺陷修复+回归测试）

**Verification** — 全部门禁绿（见各切片报告）；终版：`pytest -q` 166 passed、
`pnpm build` PASS、真模型烟测 6/6、TTS 评测 5/5。

**路线图诚实对照（终版）** —

| 验收项 | 状态 |
|---|---|
| 开发机可运行主干（M0–C5+M1 真模型+M3 语音+M5 分发） | 完成 |
| 安装/卸载/升级/干净机模拟/跨设备迁移演练 | 完成（开发机级） |
| 长期运行证据 | 1500 消息/14 分钟 soak（30/90 天需真人墙钟时间） |
| 签名 | 自签名流水线完成；正式分发需 CA 证书 |
| OS 级 WebView2 缺失实测 / 真实双机迁移 | 开放（需对应环境；已给替代验证） |
| Live2D 真模型渲染 | 开放（渲染端口与探针就绪，缺授权资产） |
| ASR / 全双工语音 | 开放（MiMo ASR 文档已在，未接） |

**剩余解锁钥匙（全部在用户侧）** — MiMo Key 已用（TTS 完成）；CA 证书；
真人长期试用时间；（可选）资产与额外环境。

## Tasks

- [x] T1: 跨回合工具结果记忆（evidence + system 注入 + 3 测试）
- [x] T2: fork 单事务 + manifest 健壮性
- [x] T3: 终版里程碑报告
