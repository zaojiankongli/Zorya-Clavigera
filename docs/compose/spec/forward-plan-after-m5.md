---
feature: forward-plan-after-m5
status: historical-reference
updated: 2026-09-19
---

# M5 后续记录：历史证据索引

本文归档原先的阶段后续清单，不再排程或回填任务。
当前实现状态、依赖和验收统一维护在
[唯一交付路线图](../../spec/sora-overall-plan.md#execution-queue)，
证据层次见其[实现与证据基线](../../spec/sora-overall-plan.md#implementation-status)。

## 历史证据

| 报告 | 保留的证据及边界 |
|---|---|
| [M0-C5](milestone-m0-c5.md)、[2026-09-19 汇总](milestone-m5-final.md) | 规则、端口、运行时接线与历史检查汇总；阶段名及 `delivered` 不等于 M0-C5 全部产品验收 |
| [真实模型](m5-realmodel-integration.md)、[工具/persona](m1-tools-persona-alignment.md)、[会话复审](session-review-20260919.md) | DashScope qwen-flash 的历史调用和修复记录；以源码判断后来已修复或仍存在的限制 |
| [真实 MiMo TTS](m3-mimo-tts-live.md)、[语音端口](m3-voice-ports.md)、[形象端口](m0-avatar-port.md) | 五类中文 PCM/WAV 合成实证；非壳播放/打断、分句队列或 Cubism 用户流程验收 |
| [设置 UI](m5-settings-ui.md)、[并行补完](m5-parallel-completion.md) | 设置/批准入口、本机安装卸载、数据保留和 300 消息 soak；未覆盖原生 UI 全流程，同 schema 回放不算实际 schema 升级 |
| [壳与安装包](m5-shell-release-installer.md)、[隔离安装/迁移](m5-clean-machine-simulation.md) | 冻结包、无 Python PATH、全新数据目录、中文/空格路径和目录间迁移；非干净 Windows、WebView2 缺失实测或真实双机恢复 |
| [签名/升级演练](m5-signing-update-channel.md)、[soak runner](m5-soak-runner.md) | 自签名、篡改拒绝、手动原地升级与 1500 消息约 14 分钟负载；非生产签名、实际自动更新渠道或长期试用 |
| [备份](m5-backup-export.md)、[恢复与分叉](m5-restore-lineage-fork.md)、[迁移与退役](m5-migrate-retire.md) | 已有数据控制实现及检查；不证明加密对象的跨设备密钥恢复或 Vault 全域保护 |

## Verification

2026-09-19 文档状态校准以 `1242d86` 源码及上述历史报告为依据。
随后主线 C1 已接通运行时并完成本片本地验证，结果独立记录于
[C1 记忆连续性交付记录](c1-memory-continuity.md)；统一认知提交首版纵向
记录于 [C2 统一认知提交交付记录](c2-cognitive-commit.md)，均不代表完整 C1/C2
或产品验收。最初三份文档校准检查的 132 个相对文件/锚点链接可解析；这次文档整理本身未重新运行
真实模型/TTS、安装、签名或长期试用。后续应用检查以 C1/C2 报告为准，历史结果不计作本次新验证。
