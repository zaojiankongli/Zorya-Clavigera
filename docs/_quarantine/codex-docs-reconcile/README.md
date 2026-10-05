# 早空项目文档总入口

更新时间：2026-09-19；实现对照基线：`1242d86`。

这里是产品、架构与执行记录的统一入口。产品目标是做一个真正可以长期相处的本地数字伴侣：有连续的自我、能被经历改变、能形成共同历史，也有自己的兴趣、活动、安静和边界。所有功能都必须回答一个问题：它是否让这段持续关系更真实、更稳定、更尊重用户，而不是只增加聊天次数。

**当前已有可运行的 Core/Tauri 应用基线，主线正在实施 C1 记忆可靠性切片。**
当前状态、依赖顺序和验收只在[唯一交付路线图](spec/sora-overall-plan.md#execution-queue)维护；
本轮 C1 运行时实现已接通，最终验证进行中，主线测试后单独补交付报告并回填状态。
M0-C5 的规则实现、接口与局部接线不等于完整产品验收。

## 1. 先读这三份

| 顺序 | 文件 | 负责回答的问题 |
|---:|---|---|
| 1 | [产品规格 v2](spec/desktop-companion-revival.md) | 早空是什么、如何相处、哪些行为不允许 |
| 2 | [架构与技术选型 v2](spec/companion-architecture-v2.md) | 系统怎么拆、选哪些框架和包、如何扩展 |
| 3 | [实施与分发计划 v2](spec/sora-overall-plan.md) | 先做什么、每阶段交付什么、怎样验收 |

冲突时按产品规格 > 架构契约 > 路线图 > 专题 v1 > compose 切片报告处理。
报告的 `delivered` 标签只说明该报告范围内的交付，当前能力须结合源码入口与验证范围判断。

## 2. 设计优先级

1. **连续性优先**：角色身份、记忆、关系和承诺必须跨轮次、跨日、重启后保持一致。
2. **证据优先**：观察、事实、推断、想象和角色主观理解分开保存，不能把摘要当证据。
3. **用户自主权优先**：本地数据、删除、导出、锁定、Provider、主动行为和感知都由用户控制。
4. **真实相处优先**：允许沉默、不同意、忘记细节、拥有自己的活动，不用持续输出伪造“活着”。
5. **能力可替换**：模型、TTS、ASR、Embedding、向量库、对象存储和形象都通过适配器接入，不能污染角色领域核心。
6. **先做可验证的最小闭环**：先让对话、状态、记忆、取消、恢复和设置可靠，再扩展 Omni、多设备和远端基础设施。

## 3. 架构目标与实现边界

下图是架构契约的目标分工，不是全部已实现的清单。

```text
Tauri 2 + Vue 3 + TypeScript
        |
        | IPC / localhost authenticated protocol
        v
Python Core 3.12 + asyncio
  |-- CognitiveRuntime: 事件、快照、proposal、提交、取消、解释链
  |-- Companion Domain: 身份、记忆、情绪、关系、目标、活动、主动性
  |-- Provider Adapters: Chat / ASR / TTS / Embedding / Vision / Omni
  |-- Tool Runtime: 权限、批准、幂等、审计、失败恢复
  |-- SQLite: 当前事实、证据、状态、任务、索引元数据
  |-- LocalObjectStore: 音频、图片、附件、导出包
        |
        +-- optional sqlite-vec / Milvus adapter
        +-- optional S3 / MinIO adapter
        +-- optional local-model worker
```

首版是本地模块化单体，不部署微服务、消息队列或外部数据库。重模型、语音和外部工具需要时才启 worker；它们不能直接写角色主库。

`1242d86` 已有鉴权 WS、对话/取消/恢复、工具批准与结果证据、SQLite、对象仓、
设置/记忆入口及备份/恢复/迁移代码。CognitiveRuntime 的统一 snapshot/proposal/原子提交、
深度 Episode 记忆、完整 Vault 锁定与加密恢复、实际语音播放和 Cubism 交互仍待补齐。
具体实现与契约的差距见路线图的[实现与证据基线](spec/sora-overall-plan.md#implementation-status)。

## 4. 专题规格地图

### 核心连续性

- [认知架构](spec/cognitive-architecture-v1.md)
- [认知运行时](spec/cognitive-runtime-v1.md)
- [记忆架构](spec/memory-architecture-v1.md)
- [对话上下文](spec/conversation-context-v1.md)
- [用户心智模型](spec/user-mental-model-v1.md)
- [自我身份](spec/self-identity-v1.md)
- [关系](spec/relationship-v1.md)
- [身份演化与版本](spec/identity-evolution-versioning-v1.md)
- [实例连续性、迁移与分叉](spec/instance-continuity-migration-v1.md)

### 主观生活与行为

- [评价与情绪](spec/appraisal-emotion-v1.md)
- [目标与生活](spec/goals-life-v1.md)
- [决策与主动性](spec/decision-initiative-v1.md)
- [反思与学习](spec/reflection-learning-v1.md)
- [元认知](spec/metacognition-v1.md)
- [想象与模拟](spec/imagination-simulation-v1.md)
- [内在生活与私密自我](spec/inner-life-private-self-v1.md)
- [共同文化与游戏](spec/shared-culture-play-v1.md)
- [世界学习与观点](spec/world-learning-viewpoint-v1.md)
- [能力与技能成长](spec/capability-skill-growth-v1.md)

### 在场与真实相处

- [身体与在场](spec/embodiment-presence-v1.md)
- [共同注意与共处](spec/joint-attention-copresence-v1.md)
- [时间连续性与仪式](spec/temporal-rituals-v1.md)
- [初次相识与共同塑造](spec/onboarding-mutual-formation-v1.md)
- [关怀与现实支持](spec/care-real-world-support-v1.md)

### 工程基础与边界

- [资产与对象存储](spec/asset-storage-architecture-v1.md)
- [隐私保险库](spec/privacy-vault-v1.md)
- [保留与容量](spec/retention-capacity-v1.md)
- [语音架构](spec/voice-architecture-v1.md)
- [局部技术验证记录](spec/stack-verification-20260916.md)

## 5. 当前状态与验证口径

| 层次 | 应如何阅读当前证据 |
|---|---|
| 规则 / 端口 | 有领域规则、表结构或 adapter 契约；不自动说明用户流程可用 |
| 运行时接通 | 已由 Core/IPC/壳实际调用；仍需逐项验证并发、删除、恢复和用户体验 |
| 本地检查 | compose 报告中的测试、构建、安装及 soak，只覆盖报告所列环境与场景 |
| 真实 Provider 历史报告 | 有日期、profile 与样本范围的真实调用；不替代当前版本验收 |
| 发布验收 | 干净 Windows、签名更新、真实 schema 升级/恢复与持续试用等门槛仍开放 |

[早期 M0-C5 报告](compose/spec/milestone-m0-c5.md)和
[2026-09-19 汇总](compose/spec/milestone-m5-final.md)记录了规则主干及后续实现，
后者记录 166 tests、构建和局部联调结果；本次文档校准未重跑应用检查。
真实模型已有 [DashScope 报告](compose/spec/m5-realmodel-integration.md)及
[工具环报告](compose/spec/m1-tools-persona-alignment.md)，
真实 MiMo TTS 已有 [2026-09-19 五类中文样本报告](compose/spec/m3-mimo-tts-live.md)。
这些是历史调用证据；TTS WAV 合成不等于壳内播放/打断已完成。

安装、迁移目录演练和自签名流水线也已有记录，但环境隔离模拟不等于干净 Windows，
目录间迁移不等于真实双机恢复，自签名不等于生产签名，短时 soak 不等于跨日或 30/90 天试用。
历史补充入口 [forward-plan-after-m5](compose/spec/forward-plan-after-m5.md)只保留证据索引，
剩余工作统一见路线图，不再维护另一份执行清单。

## 6. 文档维护规则

新增设计先判断它属于产品行为、技术契约、专题规格、内容素材还是过程记录；只写入一个主文件。需要引用时用链接，不复制整段决策。修改技术选择时必须同时更新架构契约、路线图的对应阶段和验证记录状态。任何“已完成”都必须注明实现入口、验证日期/版本、场景和剩余限制；规则、端口、运行时、本地检查、真实 Provider 报告与发布验收分开记录。
