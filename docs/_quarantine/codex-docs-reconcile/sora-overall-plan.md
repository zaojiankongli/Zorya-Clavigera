---
feature: sora-overall-plan
status: in-progress
authority: canonical-delivery-roadmap
updated: 2026-09-19
implementation-baseline: 1242d86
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

本文件是当前唯一交付路线图。实现对照截至 `1242d86`；主线正在实施的 C1
记忆可靠性改动不计入此基线，验证结果由主线测试后回填。
当前任务直接进入[第 11 节剩余切片](#execution-queue)，不从 M0 重新启动。

<a id="implementation-status"></a>

## 0. 实现与证据基线

已存在可运行的 Core/Tauri 应用与多项真实适配器，并非只有设计或探针。
但 `milestone-m0-c5`、`milestone-m5-final` 等报告中的阶段名和 `delivered`
不能代替产品验收。本文按当前源码可达的行为判断能力，再注明已有报告覆盖的范围。

| 状态口径 | 能说明什么 | 不能据此推定什么 |
|---|---|---|
| 规则实现 | 已有确定性规则、持久化对象或状态转换 | 完整语义理解、长期连续性 |
| 端口 / 探针 | 有接口、替身、局部设备或适配器检查 | 真实资产、服务或用户工作流已接通 |
| 运行时接通 | 应用入口经 IPC/Core/壳调用并使用结果 | 跨模块一致性及全部异常路径已验收 |
| 本地检查记录 | 指定版本/环境的测试、构建、冻结、安装或 soak 报告 | 干净 Windows、真实双机、长期试用 |
| 真实 Provider 历史报告 | 指定日期/profile/样本的真实请求与结果 | 本次重新验证、完整质量评测或产品体验验收 |
| 发布验收 | 发布目标环境和端到端门槛均有对应证据 | 可用其他层次的成功代替；当前仍未达到 |

### 0.1 源码可达能力与缺口

| 范围 | `1242d86` 已有实现 / 入口 | 仍需完成的产品行为 |
|---|---|---|
| M0/M1 应用与对话 | [Core 装配](../../core/src/sora/app.py)、[WS IPC](../../core/src/sora/ipc/server.py)、[RunController](../../core/src/sora/runtime/runs.py)：鉴权、持久化对话、取消/重启恢复、工具批准/执行及跨轮结果证据；Tauri 主窗/浮窗/托盘、设置入口 | 原生交互验收及模式一致性；`conversation.send` 仍显式传 `offline=True`，需与实际模型 profile 对齐 |
| C1 事实记忆 | [CognitionStore](../../core/src/sora/cognition/store.py)：Evidence、显式规则抽取、Assertion、FTS、删除墓碑；`memory.search/forget` 已接 IPC/UI | 同 predicate 的多值偏好被覆盖；墓碑范围过宽；来源解释、遗忘后的历史上下文失效/取消与中文召回待修。主线切片进行中 |
| C1 深度记忆与索引 | [数据库](../../core/src/sora/store/db.py)有 Episode 表；[indexing](../../core/src/sora/cognition/indexing.py)有空间/cache/outbox/generation 记账 | Episode 生命周期、证据链接、多视角评价尚未形成闭环；中文 FTS 是逐字处理；无实际 embedding 生成链；`rebuild_index` 计数并升 generation，尚非缓存回填、追平和原子切换 |
| CognitiveRuntime | `RunController` 顺序调用多个 store，`core.snapshot` 聚合状态 | 尚无统一不可变 snapshot、proposal 依赖校验、revision/CAS 原子提交与完整解释链；独立事务与被忽略的异常可能产生部分状态 |
| C2-C5 连续性 | 情绪、关系、目标、时间、主动性、内在生活、文化、观点、技能、反思、关怀和身份已有不同程度的规则/CRUD/IPC 接线；[共同活动](../../core/src/sora/application/activity.py)保存贡献、版本、未决问题与约定 | 共同项目双方贡献、下一步与共同注意；Episode 后续重评、可解释成长、隐私传播/删除、跨日活动与调度尚需纵向验收 |
| Vault / 数据控制 | [Vault](../../core/src/sora/continuity/vault.py)已有 DPAPI convenience、密码 KEK privacy（Windows 下可附加 DPAPI 包装）；[对象仓](../../core/src/sora/store/objects.py)有敏感对象加密原语；备份/恢复/迁移/谱系代码和设置入口已存在 | 普通 SQLite 与备份库仍明文；清除 Vault 密钥引用未阻断 UI/WS/模型/音频访问；锁屏/睡眠联动、页级加密、加密对象跨设备密钥恢复、keyring 配置流程待完成 |
| M3 语音与形象 | [voice](../../core/src/sora/ports/voice.py)有真实 MiMo 整段合成与 disabled/ASR/VoiceSession 端口；`voice.speak` 仅返回字节数等元数据；[音频探针](../../shell/src/audio/probe.ts)可本地录放；[AvatarStage](../../shell/src/components/AvatarStage.vue)实例化 stub | 音频数据传送、分句队列、唯一播放 owner、打断/迟到音频丢弃、ASR 同核对话尚待接通；Cubism adapter 与真实资产工作流尚待实现 |
| M5 分发与恢复 | 冻结/NSIS、本机安装卸载、备份/恢复/迁移/分叉、设置、soak 与升级/签名脚本已有实现和局部报告 | 干净 OS/WebView2 缺失、真实双机加密恢复、真实 schema 升级/回滚、生产签名与实际更新渠道、长期试用仍是门槛 |

### 0.2 历史验证证据

下表均为既有报告，不是本次文档校准新跑的结果。报告中的旧限制也可能已被源码修复，
例如 `1242d86` 已接入跨轮工具证据并将 fork 身份变更与历史写入改为同一事务。

| 证据 | 报告范围与适用边界 |
|---|---|
| [M0-C5 初始报告](../compose/spec/milestone-m0-c5.md)、[2026-09-19 汇总](../compose/spec/milestone-m5-final.md) | 前者记录 122 tests，后者记录 166 tests、ruff/build、模型 6/6、TTS 5/5。说明相应版本的局部实现/检查，不能宣布 M0-C5 全验收或剩余工作全在用户侧 |
| [C0 记忆](../compose/spec/c0-evidence-memory.md)、[中文用例](../compose/spec/c0-chinese-eval.md)、[索引 outbox](../compose/spec/c0-embedding-outbox.md) | CN-01..08 的 8/8 是规则与基础召回范围；不覆盖当前 C1 多值/遗忘并发，也不证明 Episode、语义召回或完整索引重建 |
| [真实模型](../compose/spec/m5-realmodel-integration.md)、[工具与 persona](../compose/spec/m1-tools-persona-alignment.md)、[会话复审](../compose/spec/session-review-20260919.md) | 2026-09-19 DashScope qwen-flash 流式、持久化、取消、记忆和工具烟测，后续报告为 6/6；不能外推所有模型或持续陪伴质量，persona 模式仍须核对实际 IPC 参数 |
| [MiMo TTS](../compose/spec/m3-mimo-tts-live.md) | 2026-09-19 冰糖五类中文样本、PCM16/24000Hz/mono、WAV 产物；整段响应，未验收主观自然度、壳播放/打断或分句队列，本次未复核服务价格 |
| [设置 UI](../compose/spec/m5-settings-ui.md)、[并行补完](../compose/spec/m5-parallel-completion.md) | 构建/IPC、批准流和本机 NSIS 安装卸载/数据保留；设置报告未覆盖原生 Tauri 全交互；升级 helper 的同 schema 回放不能作为真实迁移证据 |
| [安装与迁移隔离演练](../compose/spec/m5-clean-machine-simulation.md) | 隔离 PATH、全新 LOCALAPPDATA、中文/空格路径和目录间迁移；非干净 Windows、WebView2 缺失分支实测或真实双机恢复 |
| [签名与更新演练](../compose/spec/m5-signing-update-channel.md)、[soak runner](../compose/spec/m5-soak-runner.md) | 自签名 Authenticode、篡改拒绝、0.1.0→0.1.1 手动原地安装、1500 消息约 14 分钟 soak；非生产签名、实际自动更新渠道、破坏性 schema 升级回滚或跨日/30/90 天试用 |

## 1. 选型结果

以下是架构选定的目标栈，实现状态以第 0 节为准。

| 层 | 契约基线 | 后续扩展 |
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
当前真实 OpenAI-compatible adapter 直接使用 httpx，Pydantic AI test adapter 可选；
SQLite 通过 SQLAlchemy 使用，迁移由 `store/db.py` 中有序 SQL 执行，尚非完整 Alembic 迁移链。
形象仍为 stub、语音仍为整段合成；目标栈不能写作已交付能力，也不因此自动改写架构契约。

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

## 3. 阶段职责与依赖

本节及第 4-10 节保留原阶段的目标与验收标准；不是完成清单，也不是当前重新执行的顺序。
已有规则/端口/运行时实现的覆盖见第 0 节，剩余纵向工作统一按第 11 节推进。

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

以下模块的详细规格已存在；依照 [认知架构](cognitive-architecture-v1.md)
将已有规则与端口逐步接成可验证的产品行为，而非重新开始专题设计：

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

实现时逐项对照规格中的数据模型、算法、状态机、接口、失败模式和纵向场景测试；
有模块或表结构不代表该项完整验收。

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

<a id="execution-queue"></a>

## 11. 当前执行顺序与剩余切片

产品连续性是主线：先让用户告诉她、纠正和要求忘记的内容可靠地影响后续相处，
再完善统一状态提交、经历与评价、共同生活、隐私和身体交互，最后通过发布验收。
下列编号仅供本路线图内排程，不新增里程碑体系；M/C 编号继续表示原阶段职责。
撤下从零开发的工作日估算，每片依据实际入口、失败场景和验证结果安排后续工作。

### 11.1 C1 记忆可靠性与用户控制：进行中

**依赖与入口**：在 `1242d86` 的 Evidence/Assertion、对话、工具和记忆管理入口上推进；
通过真实 `conversation.send`、`memory.search/forget`、来源查看和壳内确认完成闭环。
本片负责显式事实的可靠编码、字面检索、来源和遗忘边界。

**主线进展（2026-09-19，主线反馈，未纳入上述提交基线）**：已加入
`0020 memory continuity` 迁移、多值偏好、保守编码、字面中文检索、来源查看和 UI 确认；
遗忘在事务中关闭来源及相关派生路径，上下文绑定 revision，避免以墙钟时间作为失效边界；
遗忘后保守抑制旧 care/agreement/boundary 模型附件，并取消待处理工具。
运行时实现已接通，定向检查已通过，最终验证进行中，全量结果待确认；本次文档工作未重跑
这些检查，主线测试后单独补 C1 交付报告并回填状态，不据此宣布完整 C1 或里程碑验收。

**验收**：

- 同时记住两项偏好，修改或忘记其中一项不误删另一项；否定、引用、假设和含糊表达不被冒记为明确用户事实。
- 字面中文查询能找到对应事实；来源视图可解释证据、时间与当前状态，遗忘前能确认作用范围；无依据时不补造细节。
- 遗忘事务对选定旧来源及其派生信息形成关闭范围；旧来源不能经检索、最近历史、模型附件、迟到生成或重启恢复再次进入模型上下文，新用户证据仍可重新学习。
- revision 变化使旧上下文和相关运行失效，时钟回拨不绕过边界；待批准工具取消，旧确认不能执行，取消后的旧结果不继续输出。
- 在实际 IPC/壳路径验证来源查看、确认、遗忘、重启及再次表达；完成迁移与仓库检查后，由主线更新本片状态。

**当前限制**：这是保守的显式事实与模型上下文边界修复，仍不是类人的深度记忆；
没有 Episode 生命周期、多视角 Appraisal 或通用向量融合。
字面中文检索不等于语义改写召回；保守抑制旧附件不等于已有精细的逐项派生关系重算。
本片也不证明全域 CognitiveRuntime、物理擦除、Vault 加密或实际音频取消已完成。

### 11.2 统一认知提交与对话模式一致性：待实施

**依赖**：11.1 的证据/失效/revision 边界；实现 [CognitiveRuntime 契约](cognitive-runtime-v1.md)。
**入口**：以一次用户回合及工具结果为首个纵向路径，从 Evidence 建立不可变 snapshot，
由各 owner 生成 proposal，检查来源、revision、权限与 cancellation generation 后原子提交；
`core.snapshot`、模型上下文与 Presentation 读取同一已提交状态。
同时让 persona 的在线/离线说明跟随实际 profile，消除 IPC 固定 `offline=True` 的偏差。

**验收**：注入模块失败不留下半次状态变化；并发遗忘、权限收紧或新用户输入使旧 proposal
丢弃或重算；重试不重复工具副作用；解释链能说明每项变化的证据、owner 和 revision。
离线与已配置模型走同一状态协议，模式说明与能力一致；未配置任何 Provider 时零外连。

### 11.3 Episode 与多视角评价形成共同历史：待实施

**依赖**：11.1-11.2；遵循 [Memory](memory-architecture-v1.md) 与
[Appraisal](appraisal-emotion-v1.md) 的所有权。
**入口**：一次共同故事创作或具体分歧，从原始 Evidence 建立可继续/关闭的 Episode、
参与者和时间链接；Appraisal owner 保存对自我、用户、关系的不同评价及后续重评，
Memory 保存引用和检索投影，情绪/关系经统一提交使用结果。

**验收**：跨日重启仍能追溯原始事实、当时理解和后来修正；同一经历允许不同视角效价，
新解释不覆盖旧评价历史；重读负面记忆不自动强化情绪，后续修复可一起召回。
删除来源使相关摘要、评价和关系投影失效或重算，创作内容不变成用户现实经历。

### 11.4 深度检索、未来意图与可重建索引：待实施

**依赖**：11.2-11.3 的一致状态、Episode/Link 与来源 revision。
**入口**：从实际上下文装配调用版本化中文预处理、实体/时间/Episode 候选，
按配置接入 embedding 与向量候选融合；把承诺保存为 Prospective Intention 并由到期/情境线索
提出候选。完成缓存回填、outbox 追平、影子 generation 校验/切换及回退，不能只递增计数。

**验收**：固定中文多日用例覆盖改写、指代、时序、矛盾更新、修复证据与拒绝臆答；
检索 trace 说明候选来源、过滤原因和进入上下文的内容；意图过期、已完成、已忘记时不会重复触发。
关闭向量仍可运行 FTS；删除索引可从有效主库/缓存重建；重建中遗忘、迟到任务、空间不匹配
均不能恢复失效内容。真实 embedding 的质量另记 profile/版本/样本，替身不算实服验证。

### 11.5 共同项目、关系约定与跨日生活：待实施

**依赖**：11.2-11.4；复用已有 Activity、Temporal、Goals、Decision 与 Relationship 规则。
**入口**：从聊天和项目视图共同写完一段故事，保存双方贡献、版本、取舍、未决问题和 next_step；
形成有共同注意证据的经历，暂停/重启后继续；关系约定影响后续倾听、建议、主动候选与沉默。

**验收**：恢复的是原产物和下一步；助手贡献确实落盘，未执行活动不报完成；离线不编造经历，
缺席/错过仪式不惩罚关系；用户回合抢占后台主动候选，忙碌、冷却和预算限制有效。
脚本场景与跨日实际使用共同验证同一事件对记忆、情绪、关系和活动的影响一致。

### 11.6 Vault 锁定、加密存储与恢复：待实施

**依赖**：11.1-11.2 的全域失效与取消；页级加密/冻结候选探针可并行，
必须在真实语音和发布验收前完成敏感数据门禁。
**入口**：设置中的锁定/解锁/模式切换，以及锁屏、睡眠和空闲事件，统一阻断 UI、WS、
后台任务、Provider 与音频；完成数据库页级认证加密、WAL/FTS、敏感对象/staging、
加密备份、密码恢复与系统 keyring 凭据配置。

**验收**：convenience 保持 DPAPI current-user，privacy 必须密码 KEK 解锁；
错误密钥不创建空库覆盖旧库；锁定后旧任务/缓存/草稿不可继续泄露，解锁只重建已提交状态。
在冻结包验证迁移、崩溃恢复、重包密钥，并在另一个 Windows 用户/设备恢复加密库与对象；
单纯排除 `vault.json` 或复制普通 SQLite 不能算加密恢复完成。

### 11.7 实际音频与同一角色对话：待实施

**依赖**：11.2 的取消/owner 与 11.6 的锁定/keyring；沿用历史 MiMo 合成适配器。
**入口**：用户配置并试听 -> 按键录音 -> ASR -> 同一 Core 对话 -> 分句合成队列 ->
音频传送与壳内唯一 owner 播放；未配置时保持文字，disabled 状态如实反馈。

**验收**：实际主窗/浮窗可听到最终回复且文本一致；打断、遗忘、锁定和断线清空播放，
迟到音频不复播，重连不双播，设备拔插可恢复；记录首音与取消延迟。
真实 ASR/TTS profile 与原生播放器分别验收；整段 MiMo 返回不能标作流式接口，
已有 WAV 报告不能代替队列/播放检查；VAD/全双工/Omni 继续按独立扩展范围处理。

### 11.8 实际形象、窗口迁移与安静共处：待实施

**依赖**：11.2 的语义 Presentation；口型与 speaking 生命周期依赖 11.7。
**入口**：在 AvatarRenderer 实现 Cubism adapter，加载许可明确的真实模型，
绑定倾听/思考/说话、表情、动作与口型；主窗/浮窗共享 primary body lease 与共同注意状态。

**验收**：打包后资源可加载，窗口切换不出现第二身体或第二音频 owner；
拖动、缩放、命中、点击穿透和隐藏停渲染在 Windows 实测；缺资产有明确降级。
用户分享对象、共写内容和安静共处有真实入口，共同注意证据决定是否形成共同经历。
资产授权与 adapter 实现分别记录，不能把全部缺口归因于等待模型文件。

### 11.9 有证据的成长与长期保留：待实施

**依赖**：11.3-11.6 的经历、提交、生活与隐私边界。
**入口**：从真实项目/工具结果产生 Reflection、观点修订、Skill trial、Care 跟进与身份演化建议，
让下一次相关互动使用可解释策略；区分 private inner、creative 与 public knowledge，接入保留/容量管理。

**验收**：策略和身份变化可查证据、比较版本并回退；能力失效后不再声称会做；
private inner 不默认送外部 Provider；用户反馈可修订关怀，来源删除传播到反思/策略/主动意图。
容量压力下保留承诺与必要来源，归档/压缩/清理后可恢复且不破坏追溯；多日场景验证成长与边界。

### 11.10 发布验收：开放，最后收口

**依赖**：上述切片完成适用范围的本地验收；构建/升级工具可提前维护。
**入口**：用锁定版本的安装包，从干净 Windows 安装、配置、日常使用、备份、迁移到升级和卸载。

**验收**：

- 干净 Windows x64 普通用户环境，无 Python、中文/空格路径、WebView2 缺失在线/离线分支；主窗/托盘退出与用户数据保留策略实测。
- 旧版真实数据经新的 schema 迁移，覆盖中断、失败回滚、旧二进制拒写新库；11.1 的 `0020` 可提供迁移案例，仍需旧/新冻结包证据，非同 schema 回放。
- 真实双机的加密备份/迁移/恢复、谱系与退役；正式证书信任、实际更新渠道的签名验证、篡改拒绝、下载中断与失败恢复。
- 至少一次跨日实际试用及睡眠/唤醒、资源与数据库增长检查；30/90 天仿真和真人长期使用分别记录时长、负载及限制。

有证书/资产/环境需求的项注明外部条件，同时继续完成本地代码与验证。
自签名流程、隔离安装和分钟级 soak 作为准备证据保留，均不能直接关闭发布门槛。

## 12. 验证与状态回填

每片以“用户入口 -> Core/IPC -> 持久化/失效 -> 用户可见结果”验收，
新能力必须接入运行时。单测或类型/端口存在不算用户流程完成。
普通修改运行最窄有意义的检查与仓库要求的 lint/test/build；行为改变补关键回归。
按范围增加中文评测、协议生成一致性、冻结烟测和原生交互验证，结果写入 compose 报告的 Verification。

报告须记录基线提交、命令/场景、环境、日期、通过范围和未测项；
规则、端口、运行时、本地检查、真实 Provider 历史报告、发布验收使用第 0 节口径。
真实模型/音色调用另记 profile、样本和成本；本次文档工作没有新跑应用测试、Provider、
安装、签名或长期试用。C1 定向通过的进展来自主线反馈，全量结果由主线回填。

可并行开发独立 UI fixture、adapter、评测素材和打包探针；主 schema、协议版本、
状态归属与 persona 规则由单一负责人协调。认知 owner 不各自维护影子用户状态，
跨模块结果通过 CognitiveRuntime snapshot/proposal 协议集成。
主线合并实现、完成验证并补报告后，再更新本文对应切片；历史 forward-plan 不维护第二份待办。
