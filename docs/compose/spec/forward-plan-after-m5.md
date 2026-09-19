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
| ~~真实云模型联调~~ | ~~OpenAI 兼容网关 Key~~ ✅ **已完成（2026-09-19，DashScope qwen-flash，见 m5-realmodel-integration.md + m1-tools-persona-alignment.md）** | 流式/持久化/取消/记忆闭环/工具环全部实测通过 |
| ~~真 MiMo TTS 出声~~ | ~~MiMo Key~~ ✅ **已完成（2026-09-19，见 m3-mimo-tts-live.md）**：冰糖音色五类中文用例全过，24000Hz PCM16 实证，WAV 试听存盘；无流式接口→分句队列层承接首音延迟 |
| ~~Live2D 渲染验收~~ | 授权模型资产 | （资产未到；渲染端口已有 stub/探针） |
| ~~干净机安装验收~~ | ~~第二台机器~~ ✅ **环境隔离模拟完成（2026-09-19，见 m5-clean-machine-simulation.md）**：无 Python PATH + 全新 LOCALAPPDATA + 中文/空格路径 + 安装位置端到端 + 卸载数据保留 | OS 级全新注册表/WebView2 缺失仍开放 |
| ~~跨设备迁移~~ | ~~第二台设备~~ ✅ **迁移 CLI + 隔离环境演练完成（同上）**：A 准备→B（无 Python）接收→epoch 轮换→启动，消息随包 | 真实硬件差异/真实网络传输仍开放 |
| 签名安装与更新通道 | 代码签名证书 | ~~流程预演~~ ✅ **自签名流水线 + 0.1.0→0.1.1 原地升级六步演练完成（2026-09-19，见 m5-signing-update-channel.md）**；正式分发仅需替换 CA 证书 |
| 30/90 天长期试用 | 墙钟时间 | soak runner 证据已到 1500 消息/14 分钟级（见 m5-signing-update-channel.md）；真人日持随后 |

## 3. 本地仍可执行的项（建议顺序）

1. **设置/记忆管理 UI 接线**（用户价值最大）✅ 已完成（见 m5-settings-ui.md）：
   设置面板接入诊断、备份/校验/恢复（确认门）、实例身份/分叉、迁移准备（token 一次性展示）、
   记忆搜索/遗忘。剩余：迁移接收（新设备端）UI 属新设备场景，CLI/后续版本承接。
2. **NSIS 本机安装/卸载/升级演练** ✅ 已完成（见 m5-parallel-completion.md）：
   静默安装 → 布局核对 → 安装位置端到端拉起（壳→冻结 Core→建库）→ 卸载 →
   数据保留断言，全部通过并还原现场。注意：本机演练 ≠ 干净机验收。
3. **Soak 仿真 runner** ✅ 已完成（见 m5-soak-runner.md）：
   `core/scripts/soak_run.py`（驱动在 `sora/runtime/soak.py`）——真 Core 子进程 + WS 注入
   对话负载、DB/WAL 增长与进程内存采样、kill/重启持久化演练，JSON 报告；
   测试覆盖微型 soak。300 消息长跑证据见 m5-parallel-completion.md；
   长时 soak（小时级）随时可跑，不替代 30/90 天真人试用。
4. **跨版本升级演练**：演练工具已就绪（`scripts/upgrade_drill.py`，见
   m5-parallel-completion.md）；真实跨版本测试等下一个 schema 版本出现时执行
   （旧版冻结 exe 建库 → 新版打开 → 迁移 + 完好性比对）。

## 4. 执行纪律

- 每片：测试/lint 绿 → compose 报告 Verification → 诚实清单回填
- 不因「设计完成」宣称「应用验收通过」；未实测项始终列在未做表
