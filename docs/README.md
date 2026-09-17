# 早空项目设计总入口

更新时间：2026-09-17

这里是当前设计的唯一导航。产品目标是做一个真正可以长期相处的本地数字伴侣：有连续的自我、能被经历改变、能形成共同历史，也有自己的兴趣、活动、安静和边界。所有功能都必须回答一个问题：它是否让这段持续关系更真实、更稳定、更尊重用户，而不是只增加聊天次数。

## 1. 先读这三份

| 顺序 | 文件 | 负责回答的问题 |
|---:|---|---|
| 1 | [产品规格 v2](spec/desktop-companion-revival.md) | 早空是什么、如何相处、哪些行为不允许 |
| 2 | [架构与技术选型 v2](spec/companion-architecture-v2.md) | 系统怎么拆、选哪些框架和包、如何扩展 |
| 3 | [实施与分发计划 v2](spec/sora-overall-plan.md) | 先做什么、每阶段交付什么、怎样验收 |

## 2. 设计优先级

1. **连续性优先**：角色身份、记忆、关系和承诺必须跨轮次、跨日、重启后保持一致。
2. **证据优先**：观察、事实、推断、想象和角色主观理解分开保存，不能把摘要当证据。
3. **用户自主权优先**：本地数据、删除、导出、锁定、Provider、主动行为和感知都由用户控制。
4. **真实相处优先**：允许沉默、不同意、忘记细节、拥有自己的活动，不用持续输出伪造“活着”。
5. **能力可替换**：模型、TTS、ASR、Embedding、向量库、对象存储和形象都通过适配器接入，不能污染角色领域核心。
6. **先做可验证的最小闭环**：先让对话、状态、记忆、取消、恢复和设置可靠，再扩展 Omni、多设备和远端基础设施。

## 3. 当前架构基线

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

## 5. 设计状态与执行入口

- **设计已收敛**：不再创建第二份总架构或第二份总路线图。
- **当前执行入口**：路线图的 `M0`，目标是协议、最小 Core/Tauri 骨架、存储、Vault、资源布局、音频探针和首个可安装探针。
- **当前未完成**：完整应用代码、真实 Provider 质量评测、干净 Windows 安装、迁移恢复、长期试用。
- **历史内容**：旧版总计划已清理；当前只保留 v2 契约和专题规格。

## 6. 文档维护规则

新增设计先判断它属于产品行为、技术契约、专题规格、内容素材还是过程记录；只写入一个主文件。需要引用时用链接，不复制整段决策。修改技术选择时必须同时更新架构契约、路线图的对应阶段和验证记录状态。任何“已完成”都必须说明是设计完成、局部探针通过，还是应用验收通过。
