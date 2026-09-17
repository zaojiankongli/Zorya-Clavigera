---
feature: sora-overall-plan
status: planned-v2
authority: canonical-delivery-roadmap
updated: 2026-09-17
---

# Sora / 早空：实施与分发计划 v2

[设计总入口](../README.md)定义文档层级与冲突处理规则。
本路线图落实用户要求：技术栈可重选，SQLite 是基础，
本地向量按复杂度启用，Milvus 与其他能力保留真正可替换的接口。
不以一次性建齐所有基础设施为目标，也不把伴侣体验简化成聊天加提醒。

当前阅读顺序：

1. [产品规格](desktop-companion-revival.md)：相处体验与功能行为。
2. [架构与技术选型](companion-architecture-v2.md)：默认栈、替代方案、包、扩展和进程。
3. 本文：开发先后、工作分配、验收与发布。

旧版路线图和规格已清理；本文件是当前唯一交付路线图。

## 1. 选型结果

| 层 | 当前基线 | 后续扩展 |
|---|---|---|
| 桌面 | Tauri 2 + Vue 3 + TypeScript + Vite | 同场景验证后可换 Electron；领域核心不重写 |
| 核心 | Python 3.12 系列 + asyncio | 重模型/第三方工具用独立 worker |
| 模型框架 | Pydantic AI slim，独立领域状态 | 原生 SDK adapter；复杂任务时再评估 LangGraph |
| 事实存储 | SQLite + SQLAlchemy + Alembic | 不因接 Milvus 迁走角色事实 |
| 检索 | FTS5 + 可选 sqlite-vec | Milvus、其他 VectorIndex adapter |
| 调度 | APScheduler 3.x + SQLite 业务日程 | 不先部署外部队列服务 |
| 形象 | 官方 Cubism Web SDK + 渲染 adapter | 经验证的 Pixi 组合或 VRM |
| 语音 | 按键说话、ASR -> 同一核心 -> MiMo 流式 TTS | 自定义 TTS、本地推理、VAD、用户配置 Omni |
| 分发 | PyInstaller onedir + Tauri NSIS | 可选能力/模型分包、签名更新 |

包的固定版本、验证状态及改选条件见技术选型，不在本文复制第二份版本表。

## 2. 分布与工作边界

初期是本地模块化单体，不是多台机器分布式系统。

- **Rust 壳**：窗口、托盘、原生平台能力、启动/退出/更新。
- **Vue UI**：聊天、生活与项目视图、音频交互、Live2D；不自建角色状态机。
- **Python Core**：角色、记忆、活动、模型循环、调度和主库写入。
- **可选 worker**：本地模型或外部工具；按需启动，不直接写角色主库。
- **远端 adapter**：云模型、Milvus、远端工具；配置明确，失败可隔离。

模块可以独立开发，但所有状态通过核心提交。
协议与领域类型先确定；前端能用 fake Core，核心能用 fake Model/VectorIndex。
并行开发的目标是边界清楚，不是同时引入多个真实模型或并行修改同一份 schema。

## 3. 依赖顺序

```text
M0 兼容/打包探针 + 契约
  -> M1 可持续的对话核心
  -> C0 认知运行时 + 实体/感知/注意
  -> C1 深度记忆 + UserModel骨架 + Metacognition
  -> C2 Appraisal/Emotion + Self/Relationship
  -> C3 Goals/Life + Temporal/Ritual + Simulation + Decision/Initiative
  -> M3 声音、身体、共同注意与可打断交互
  -> C4 Inner Life + Shared Culture + World Learning + Skill Growth
  -> C5 Reflection/Learning + Identity Evolution + Retention + Care
  -> M5 长期试用与正式分发

C1 的 VectorIndex 契约 -> X1 Milvus adapter
M3 的 SpeechSynthesizer/VoiceSession 契约 -> X2 本地语音/Omni
M1 的 ToolProvider 契约 -> X3 MCP/更多工具
```

Live2D、音频和安装探针在 M0 就做；M3 是完成体验，不是首次发现兼容问题。
各阶段都有一个可运行版本。M5 不被尚未启用的 Milvus 或本地 GPU 包阻塞。

## 4. M0：选型落地与可分发骨架

**目标**：证明选择的组件在同一目标环境可组合，尽早暴露原生资源与安装问题。

**工作包**

- 初始化 `core/`、`shell/`、协议 schemas/fixtures、CI 与三个生态的锁文件。
- Core hello/health、数据目录、SQLite 迁移和初始状态；API Key 向导可仅为最小设置。
- 按 [资产存储架构](asset-storage-architecture-v1.md) 建立 LocalObjectStore、staging 和资产元数据。
- 按 [隐私保险库](privacy-vault-v1.md) 完成 Vault 模式、密钥包装、锁定、加密候选探针和恢复设计。
- 初始零 Provider：没有用户配置时不连接任何 Chat/TTS/ASR/Embedding/Vision/Omni 服务。
- 壳创建主窗/浮窗/托盘，管理单个 Core 子进程。
- 实现 [初次相识与共同塑造](onboarding-mutual-formation-v1.md) 的本地最小入口：
  Vault、称呼可跳过、能力透明和零 Provider 状态。
- 实际目标模型的渲染、表情、基本口型和资源路径探针。
- 录音、播放、设备选择、取消最小探针，不先下载大模型。
- sqlite-vec 源码与冻结包验证；扩展不可用时仍能运行 FTS 基础。
- 构建一次包含 Python 目录的 NSIS 测试安装包。

**验收**

在开发机和至少一套干净 Windows x64 环境验证：
无 Python、中文/空格路径、普通用户权限、WebView2 缺失处理、安装后数据库位置、
关窗进托盘、托盘退出不遗留 Core、卸载不误删用户数据。
真实 WS 认证/协议版本/重连有自动化测试。

**改选门槛**

只有可复现的 WebView2/模型/音频阻塞才启动 Electron 对照；
两套壳运行相同探针，记录兼容、总资源、维护成本，再选择。
sqlite-vec 冻结失败且短期不可修复时先禁用向量，或验证 sqliteai-vector；
不为此让用户安装数据库服务。

## 5. M1：持续对话核心

**目标**：不同窗口、重启和工具中断仍面对同一个角色。

**工作包**

- 应用自己的消息、事件、run、工具操作、状态版本与快照。
- Pydantic AI adapter；选一个实际模型 profile 做流式与工具联调。
- Persona v2 内容装配：稳定身份、当前状态、必要约定、相关记忆有不同槽位。
- 用户打断、超时、错误反馈、有限重试、批准与拒绝。
- 主窗聊天、历史恢复、无 Key/断网状态。
- 完成渐进 onboarding，并保存 schema-compatible 原始交互记录。
- M1 不自行宣布 Shared Episode；共同经历认定等待 C1 Memory 和 M3 JointAttention 契约可用。
- 最小工具：通知、用户主动打开链接、应用数据目录内受控保存。
- 批准后的重启恢复：允许只保存和恢复已知边界，不承诺任意节点自动续跑。

**验收**

主窗/浮窗状态一致；取消后不继续输出旧回合；
重复确认不能重复领取同一操作；中断后不假报工具成功；
恢复消息与应用状态不依赖 provider 保存会话。
模型网关的结构化/工具能力不支持时有明确降级，不无限解析重试。

## 6. C0-C1：认知基础、深度记忆与用户理解

**目标**：今天的经历能改变以后的对话和行为。

**工作包**

- 实现 [认知架构](cognitive-architecture-v1.md) 的 EvidenceEvent 与状态协调器。
- 实现 [认知运行时](cognitive-runtime-v1.md)、[实体世界模型](entity-world-model-v1.md)
  和 [感知注意](perception-attention-v1.md) 的首版。
- 实现 [记忆架构](memory-architecture-v1.md) 首版范围。
- 实现 [用户心智模型](user-mental-model-v1.md) 的事实/信念只读视图和 Snapshot 骨架，
  以及 [元认知](metacognition-v1.md) 首版。
- UserModel 的 affect/goals/communication slots 在 Appraisal、Goals 和 Reflection owner
  上线后逐步接通，C1 不建立临时影子权威状态。
- 明确事实、经历、主观评价、承诺、策略和关系约定的数据对象。
- 中文预分词 FTS 与可选 embedding，sqlite-vec adapter。
- EmbeddingSpace、IndexTarget generation、缓存、outbox、删除墓碑、索引重建与切换。
- 偏好纠正/取代、记忆查看来源、删除路径。
- 一项完整共同活动：例如共写故事，含版本、双方贡献、未决问题。
- 关系约定能影响后续决策；不先做大量好感度数值 UI。

**验收**

固定中文用例覆盖改写召回、跨日时序、信息更新、不知道时不乱答；
关向量后聊天和 FTS 仍可用；删掉索引可从主库/缓存重建；
删除记忆立即不再用于回答，后台迟到任务不会写回；
忘记操作使相关历史上下文与 SDK 恢复附件失效，旧 run 不继续输出该内容；
共同项目暂停并重启后恢复具体产物和下一步。
索引端口跑同一契约测试，为 X1 准备 fake 及 SQLite adapter。

**禁止用简化替代品交付**

- 不以“保存全部对话 + 每日摘要”冒充记忆系统。
- 不以单一向量相似度冒充回忆。
- 不以一个 importance 分数决定好坏和长期保留。
- 不把模型推断直接写成用户事实。

## 6.5 C2-C4：后续认知模块

按 [认知架构](cognitive-architecture-v1.md) 依赖顺序逐个形成独立详细规格：

1. Appraisal：事件意义、责任、可控性和多视角评价。
2. Emotion/Mood：即时情绪、心境、调节、表达和对注意力的有限偏置。
3. Self/Identity：稳定身份、自我叙事、偏好变化和身份冲突。
4. Relationship：信任、熟悉、边界、冲突、修复和相处策略。
5. Goals/Life：目标层级、活动资源、进度、产物和冲突。
6. Decision/Initiative：回复、行动、询问、等待和沉默的选择。
7. Reflection/Learning：有证据的归纳、策略验证和长期成长。
8. UserModel 分阶段完成：C1 事实/信念骨架，C2 接入 affect/relationship，
   C3-C4 接入 goals/communication strategy。
9. Entity：C0 完成实体消歧和知识空间，后续只扩展类型与 resolver。
10. Metacognition：C1 建立任务级校准，随各 owner 上线扩充 task family。
11. Imagination/Simulation：计划预演、反事实和创作世界隔离。
12. ValuePolicy：用户自主、真实性、隐私和非依赖优化。
13. Privacy/Retention：保险库、恢复、删除、容量和冷归档。
14. Embodiment/Co-presence：统一身体、共同注意、共处和窗口迁移。
15. Temporal/Ritual：主观时间、离线恢复、重逢、地标和共同仪式。
16. Capability/Skill：能力注册、试用、校准、失效和受控成长。
17. Mutual Formation：初次相识、渐进配置和真实首段共同经历。
18. Care：关怀偏好、现实支持、地区资源和非依赖边界。
19. Instance Continuity：谱系、迁移、分叉、只读恢复和退役。
20. Inner Life：私密关注、草稿、未完成想法和分享策略。
21. Shared Culture/Play：共同梗、游戏、创作分支和共同意义。
22. World Learning：外部知识、兴趣、观点、反方和来源过期。
23. Identity Evolution：人格层级、版本差异、漂移检测和回退。

每份规格必须包含数据模型、算法、状态机、接口、失败模式和纵向场景测试。

当前详细设计入口：

- [认知运行时](cognitive-runtime-v1.md)
- [感知与注意](perception-attention-v1.md)
- [实体与世界模型](entity-world-model-v1.md)
- [记忆系统](memory-architecture-v1.md)
- [用户心智模型](user-mental-model-v1.md)
- [元认知](metacognition-v1.md)
- [评价与情绪](appraisal-emotion-v1.md)
- [自我与身份](self-identity-v1.md)
- [关系模型](relationship-v1.md)
- [目标与生活](goals-life-v1.md)
- [想象与模拟](imagination-simulation-v1.md)
- [决策与主动](decision-initiative-v1.md)
- [价值政策](value-policy-v1.md)
- [对话与上下文](conversation-context-v1.md)
- [反思与学习](reflection-learning-v1.md)
- [认知评测](cognitive-evaluation-v1.md)
- [隐私保险库](privacy-vault-v1.md)
- [长期容量治理](retention-capacity-v1.md)
- [身体与在场](embodiment-presence-v1.md)
- [共同注意与共处](joint-attention-copresence-v1.md)
- [时间连续性与仪式](temporal-rituals-v1.md)
- [能力与技能成长](capability-skill-growth-v1.md)
- [初次相识与共同塑造](onboarding-mutual-formation-v1.md)
- [关怀与现实支持](care-real-world-support-v1.md)
- [实例身份与迁移](instance-continuity-migration-v1.md)
- [内在生活与私密自我](inner-life-private-self-v1.md)
- [共同文化与游戏](shared-culture-play-v1.md)
- [世界学习与观点](world-learning-viewpoint-v1.md)
- [人格演化与版本](identity-evolution-versioning-v1.md)

## 7. M3：声音、形象与临场交互

**目标**：不仅能读到回复，也能自然地听、打断和安静共处。

**工作包**

- 零 Provider 初始状态；未配置 TTS/ASR 时保持文字交互且不自动外连。
- MiMo TTS 配置模板：`mimo-v2.5-tts`、`冰糖`、PCM16 流。
- 自定义 TTS profile、分句流式 TTS、utterance 队列、取消。
- 同一角色核心生成内容，不让语音服务另建人格。
- 固定音色试听与中文评测，至少覆盖短句、长句、数字、人名、停顿。
- 默认关闭 TTS 文本润色；最终播报文本必须与角色回复一致。
- Live2D adapter 完成表情/动作/口型与倾听/思考/说话状态。
- 实现 BodyState、单一 primary body view、注视/动作编排和窗口迁移。
- 实现 JointAttentionSession 与 focus/ambient 共处。
- 单一音频 owner、隐藏视图停渲染、浮窗可拖动与缩放、点击模式。
- 自动 VAD/回声处理作为独立后续工作，不混称按键录音已经实现全双工。
- Omni 配置页面和 capability probe；未配置时绝不连接或产生费用。

**验收**

MiMo 用户 Key 只进 keyring；限时免费状态有核查日期，不宣传永久免费；
打断清空旧播放且后到数据不复播；重连不双重播音；
切换主窗/浮窗不中断角色连续性；音频设备断开有恢复路径。
切换 TTS provider/voice 不改变角色文本、记忆与关系；
Omni 配置通过能力测试后才能启用，工具仍走 Core 授权。
主窗/浮窗切换不产生第二身体；共同活动必须有双方共同注意证据。
记录端到端首音/取消延迟与全进程资源，没有实测前不写性能承诺。

## 8. M4：自主生活与关系连续性

**目标**：她有持续做的事，而不是每隔一段时间随机说一句。

**工作包**

- Activity 目标/进度/产物，规则驱动作息与精力。
- Physical/Operational/Experienced/Narrative/Shared 五层时间和缺席恢复。
- 时间地标、用户确认的共同仪式和重逢流程。
- 事件意义评估、带原因的心境/情绪、稳定偏好与可演进看法。
- 主动意图候选、有效期、打扰过滤、用户回合抢占。
- 基于真实经历的日记/反思，不复制生成内容充当用户事实。
- 长期共同项目、关系约定修订、承诺完成与未完成状态。
- CapabilityRegistry、Skill trial、CompetenceProfile 和版本失效。
- CareIntent、用户关怀偏好和现实支持资源接口。
- 业务日程恢复、时钟变化、休眠合并、后台预算。

**验收**

同一事件对情绪、记忆、活动与关系的影响一致；
用户忙碌或在说话时不抢话；没有新内容时允许安静；
跨日和重启后仍有活动连续性；没有真正执行的工具不记成已完成。
离线期间不编造经历；错过仪式不产生关系惩罚；
模型知道步骤但没有已验证能力时不能声称“我会”。
用持续试用和脚本场景共同评估，不只评一句回复是否“像她”。

## 9. M5：长期试用与正式分发

**工作包**

- 连续运行、睡眠唤醒、数据库增长、任务积压和资源释放测试。
- 设置、记忆管理、数据备份/导出/恢复与诊断信息。
- 完成 lineage/instance/branch 迁移、只读备份查看、分叉检测和旧实例退役。
- NSIS 当前用户安装、WebView2 在线/离线方案。
- 显式收集 Python 动态 import、native DLL 与许可文件。
- 程序与模型分包，校验/下载中断/资源不兼容处理。
- 更新前停止核心、快照备份、schema 迁移与回滚演练。
- 签名更新与 Windows 安装签名单独准备；外部发布/收费资源按需再执行。

**验收**

干净机器安装、重装/升级、错误签名拒绝、下载中断、
旧版不能写新 schema、退出无残留后台、移除应用后用户数据策略明确。
至少完成一次跨日持续试用和一次从旧数据版本升级。

**明确区分**

M0 是验证“能打包安装”，M5 才是完成“可持续发布和更新”；
不把分发全部拖到最后，也不在第一周建设完整更新平台。

## 10. 并行扩展轨道

### X1：Milvus

C1 的接口确定后可独立开发。
选择一个实际 server 版本，锁对应 PyMilvus；实现与 SQLite adapter 相同的契约测试。
增加连通失败、重试、同 ID 更新、删除、过滤、模型空间不匹配和迁移追平场景。
使用影子索引切换，不搬走 SQLite 消息、记忆或角色状态。
没有服务器或凭据时只交付配置/接口与测试替身，不标记“Milvus 已联调通过”。

### X2：本地推理、其他 TTS 与 Omni

本地 ASR/TTS/embedding 独立 worker 包，首个目标 CPU，GPU 另列兼容矩阵。
按目标硬件实测模型质量与延迟；缺模型只降级该能力，不阻止基础启动。
其他云 TTS 通过相同 `SpeechSynthesizer` 契约接入。
Omni/实时语音或 Pipecat 通过 `VoiceSession`，不复制 Memory/Relationship，
用户明确配置 provider/model/key 后才安装依赖或连接。

### X3：MCP 与更多工具

通过 ToolProvider 暴露能力，沿用核心风险/批准/审计。
MCP 只是接入协议，不是授权证明；持久连接、工具版本变化和 worker 崩溃有测试。
冻结核心不现场装任意 pip 包，采用受控 extras 或独立 worker 安装方式。

### X4：其他表现与手机

VRM/Three.js 走 AvatarRenderer；手机先设计明确的连接与同步模型。
远程接入不直接暴露现有 loopback 端口；
多设备同步是另一项数据一致性功能，不由 Milvus 或 WebSocket 自动解决。

### X5：S3 / MinIO 对象存储

基础版本只实现 `LocalObjectStore`。出现远端备份、多设备或现有自托管 S3 需求后，
实现 `S3ObjectStore` 契约并用目标 MinIO/S3 服务联调。
对象同步不替代 SQLite 事件同步，不能仅上传文件就声称完成多设备角色连续性。

## 11. 工作量与协作方式

当前没有应用代码与完整联调基线，以下是用于安排优先级的**粗估**，不是交付日期。
一个专注工作日不等于下班后的一个晚上；兼职日历按实际每周可投入时间换算。

| 阶段 | 粗估专注工作日 | 主要不确定性 |
|---|---:|---|
| M0 | 10-17 | 模型资产、WebView2、原生打包、Vault、LocalObjectStore、Lineage |
| M1 | 10-16 | 实际模型兼容、取消、对话编排、初次相识与工具恢复 |
| C0-C1 | 22-36 | Entity、Evidence、Memory、UserModel、Metacognition |
| C2 | 18-30 | Appraisal、Emotion、Self、Relationship 的纵向稳定性 |
| C3 | 18-30 | Life、Time/Ritual、Simulation、Decision、Policy |
| M3 | 14-24 | 语音、身体、共同注意、窗口与表现同步 |
| C4 | 22-36 | Inner Life、Shared Culture、World Learning、Skill |
| C5 | 24-40 | Reflection、Identity Evolution、Retention、Care |
| M5/C7 | 18-32 | 30/90 天仿真、迁移分叉、加密恢复、升级和长期试用 |
| 合计 | 138-231 | 不含 X1-X5、资产采购/制作与等待外部条件 |

M0 完成后用实际耗时重估，不沿用旧“5-6 周”或“8 周完整交付”的说法。
验收失败时先修复当前阶段的契约，不用继续堆功能掩盖。

可并行：UI 用协议 fixture；模型 adapter 与存储 adapter；
认知时间线评测素材与模块实现；安装流水线与认知功能开发；
M3 的设备/渲染探针与 C0-C3 的领域设计。
不并行抢写：主 schema、协议主版本、状态归属、同一 persona 规则。
独立模块合并前跑契约测试，并由主线负责人检查运行时依赖与文档是否一致。

认知模块不能为了并行而各自维护一份用户状态。Memory、Appraisal、Emotion、
Self、Relationship、Goals 和 Decision 必须通过 CognitiveRuntime 的 snapshot/proposal 协议集成。

## 12. 质量门槛与下一个工作包

每个阶段保留可运行版本、关键场景、锁文件和简短验证记录。
普通提交跑快速确定性测试；真实模型/音色评测单独触发并记成本。
原生平台问题不能只靠浏览器截图验收，数据迁移不能只靠空库测试验收。

当前完成的是：技术研究、基础设施架构、认知模块详细设计、路线图与局部兼容性探针。
尚未完成 M0，也没有把任何模型/框架探针当作应用成品。

下一个开发工作包是 **M0**：协议与最小 Core/Tauri 骨架、实际模型/音频探针、
完整资源布局和首个测试安装包。开始前先确认要复用的模型文件是否实际可获得，
缺模型时使用许可明确的测试资产，不影响 Core 与协议工作。
