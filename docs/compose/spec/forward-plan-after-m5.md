---
feature: forward-plan-after-m5
status: planned
updated: 2026-09-18
---

# M5 之后的推进计划（非路线图替代）

权威路线图仍是 [sora-overall-plan.md](../../spec/sora-overall-plan.md)。
本文只做一件事：把路线图中**尚未执行**的项按「本地可执行 / 需外部条件」分开，
给出下一个时间窗的建议顺序。每次切片完成后回填状态。

## 1. 现状（2026-09-18）

- M0–C5 认知主干 + M5 备份/恢复/迁移/退役/分叉检测：代码与测试完成（150 tests）
- 冻结 exe（PyInstaller onedir）+ 冻结烟雾：每次提交后可重复验证
- 壳 release exe：本时间窗构建（见 m5-shell-release-installer 报告）
- NSIS 实包 / 干净机 / 签名 / 真模型 / 真语音资产 / 长期试用：**未做**

## 2. 只差外部条件、本地无法诚实验收的项

| 项 | 缺什么 | 一旦具备的做法 |
|---|---|---|
| 真实云模型联调 | OpenAI 兼容网关 Key | 设 `SORA_OPENAI_API_KEY` 跑 `eval_c0_chinese` + 流式对话 + 工具批准 |
| 真 MiMo TTS 出声 | MiMo Key | 设 `SORA_MIMO_API_KEY`，跑音色评测（短句/长句/数字/停顿） |
| 真 Live2D 渲染验收 | 授权模型资产 | 资产入 staging → 渲染探针 → 表情/口型/窗口迁移 |
| 干净机安装/卸载 | 一台无 Python 的 Windows | 按 m0-acceptance 清单逐项执行并记录 |
| 签名安装与更新通道 | 代码签名证书 | 先证书再 `tauri build` bundle，更新走快照备份+回滚演练 |
| 30/90 天长期试用 | 墙钟时间 | 用 §3 的 soak runner 起步，真人日持随后 |
| 跨设备真机迁移 | 第二台设备 | 本地已双目录模拟；真机步骤同 m5-migrate-retire 报告 |

## 3. 本地仍可执行的项（建议顺序）

1. **设置/记忆管理 UI 接线**（用户价值最大）：
   已有 IPC 能力（backup.create/restore/inspect、lineage.*、migration.prepare/verify、
   diag.get、memory.search/forget、identity.snapshot）全部没有界面。
   在壳内加「设置」页：诊断、备份列表+创建、恢复（带确认门）、迁移准备（出示 token）、
   记忆查看/遗忘。纯 UI + 协议，无需外部条件。
2. **NSIS 实包**：本机安装/卸载/升级演练（含「更新前停止核心、快照备份」脚本化）。
   注明：本机演练≠干净机验收。
3. **Soak 仿真 runner**：脚本驱动连续运行（定时对话注入、任务积压、DB 增长、
   内存/句柄采样），产出 M5「连续运行/数据库增长/资源释放」的本地证据。
4. **跨版本升级演练**：迁移链目前只前向（无 downgrade）；等下一个 schema 版本
   出现时，用旧版冻结 exe 建库 → 新版打开 → 迁移 + 数据完好性比对。

## 4. 执行纪律

- 每片：测试/lint 绿 → compose 报告 Verification → 诚实清单回填
- 不因「设计完成」宣称「应用验收通过」；未实测项始终列在未做表
