# 实时在场与表演形态实施计划（2026-11-12）

- 状态：**R0–R8 全部完成**。R0 已完成（`docs/compose/spec/live-baseline-20261112.md`），
  R1 已完成（`docs/compose/spec/streaming-voice-20261112.md`），
  R2a 已完成（`docs/compose/spec/realtime-voice-r2-20261112.md`），
  R2b 已完成（`docs/compose/spec/voice-vad-r2b-20261112.md`），
  R3 已完成（`docs/compose/spec/cadence-policies-20261112.md`，含 R3a 节奏层与 R3b 高频循环），
  R4 已完成（`docs/compose/spec/audience-pool-20261112.md`，含 R4a 消息池与 R4b 回答观众），
  R5a 已完成（`docs/compose/spec/desktop-actions-20261112.md`），
  R5b 已完成（`docs/compose/spec/desktop-tools-20261112.md`），
  R6a 已完成（`docs/compose/spec/presentation-vocabulary-20261112.md`），
  R6b 已完成（`docs/compose/spec/stream-overlay-20261112.md`），
  R7a 已完成（`docs/compose/spec/programme-20261112.md`），
  R7b 已完成（`docs/compose/spec/programme-20261112.md` §6），
  R8 已完成（`docs/compose/spec/soak-20261112.md`）。路线上的 R0–R8 全部完成，
  代码审查汇总见 `docs/compose/spec/code-review-log-20261112.md`（18 个文件、53 条发现）。
- 上游：`docs/spec/desktop-companion-revival.md`（产品行为）、
  `docs/spec/companion-architecture-v2.md`（架构分层与 ADR）、
  `docs/spec/sora-overall-plan.md`（交付路线图）、
  `docs/spec/value-policy-v1.md`（价值政策）。
- 定位：本文只安排「实时在场」这一条能力轴的实施顺序与验收口径，
  不替代路线图 §11 的切片状态，也不改动任何既有产品的默认行为。
- 后续差距分析：`docs/plans/2026-11-12-neuro-gap-solutions.md` 对照 Neuro-sama
  给出十处差距与各自的实施方案、验收口径和依赖顺序（分析完成，未改代码）。

## 1. 目标形态

参照对象是 Neuro-sama 这种**持续在场、可以被打断、对外输出**的角色形态。
它的能力拆成五条：

| 能力 | 含义 | 判据 |
|---|---|---|
| 实时语音下行 | 文本边到边切句、边合成、边播放 | 首音延迟读数 |
| 实时语音上行 | 持续监听、本地断句、可打断 | 打断到静音的时间 |
| 观众流接入 | 读观众消息、形成有界候选 | 真 Core 端到端 |
| 动作通道 | 操作窗口与键鼠、能看见画面 | 看见→决定→动手 |
| 形象与推流 | 表情动作词表、口型、推流与叠加层 | 浏览器端到端 |

外部调研记在 `docs/compose/spec/ai-companion-market-survey-20261102.md`；
Neuro API 官方文档写明「听见→转写→决策→合成」是一个完整认知周期，
量级是秒，因此本项目的首音目标按本机现有读数设定，不在毫秒级对标任何外部产品。

## 2. 两种节奏

`companion` 与 `stage` 是同一份人格与记忆的两套输出节奏，由 Core 的模式状态切换：

| | companion（默认） | stage（直播与长时间在场） |
|---|---|---|
| 决策循环 | 60 秒 tick | 高频信号循环，100–200 ms |
| 每日开口 | 冷却 45 min×0.7–1.3，上限 5 条 | 独立额度账本，静默阈值更短 |
| 输出长度 | 1–3 句 | 允许更长，允许主动抛话题 |
| 共享 | 情绪、关系、断言记忆、工具批准、价值政策 | 同上 |

切换不清零任何账本。价值政策 `docs/spec/value-policy-v1.md` §1 与 §10 的禁止项
在 stage 模式下一条不减。

## 3. 轮次

| 轮 | 交付 | 出口 |
|---|---|---|
| R0 | 首音、断句、打断三个基线读数 | `first_audio.py` 成为性能成员（已完成） |
| R1 | 流式合成端口与多帧下行，切句前移到气泡落定 | Core 驱动的首音比壳驱动早 0.4–1.3 秒（已完成） |
| R2a | 通话归属、记忆补充、真打断、回声消除；修通话路径四个缺陷 | 已完成，见 `realtime-voice-r2-20261112.md` |
| R2b | 链式路径的本地断句与流式转写 | 半双工与全双工两套 e2e |
| R3 | 高频决策循环与两套节奏 | 决策矩阵与模式隔离测试 |
| R4 | 观众消息流接入 | 真 Core 假服务端到端 |
| R5 | 桌面动作端口与画面感知 | 批准链、幂等、审计 |
| R6 | 表现词表扩展、口型、推流 | appearance e2e 扩展 |
| R7 | 节目单与 stage 输出规则 | persona 评测与盲评 |
| R8 | 八小时连播 | soak 报告 |

依赖：R1 与 R2 决定 R3 能否成立；R3 决定 R4 与 R7 的形态；
R5 决定 R6 的画面里有没有可看的东西。

## 4. 纪律

- 每个轮次结束跑该轮次自己的门，全量测试留到全部轮次结束后一次跑。
- 不写绝对毫秒断言；毫秒只作记录，可断言项是语句条数、事件序号与谓词结果。
- 替身只允许存在于测试与脚本，生产路径必须能走真实适配器。
- 每一轮改代码后用 `ocr` 审一次，只改核验为真的问题，误报原样保留并附代码证据。
- 新命令进 `ipc/handlers` 的 HANDLERS 表；新表同步架构文档 §5 与建表单源；
  分层 import 门禁、表面账本门、doc_claims 门随改动同步。
