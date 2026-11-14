# Sora / 早空：架构演进设计 v3（2026-11-02）

状态：设计提案。权威顺序沿用 AGENTS.md：产品规格 > `companion-architecture-v2.md`
（ADR-01～09）> `sora-overall-plan.md` > 专题 v1 > 实现切片。本提案不替代 ADR，
是在 ADR 边界内、由三份外部调研驱动的演进设计。

依据：

- `docs/compose/spec/ai-companion-market-survey-20261102.md`（14 个伴侣项目横评）
- `docs/compose/spec/starlit-survey-20261102.md`（星伴 APK 实核）
- `docs/compose/spec/new-architecture-and-astrbot-survey-20261031.md`（AstrBot 解剖 + 外部新架构判决）
- `docs/compose/spec/soullink-emotion-engine-research-20260926.md`（SoulLink 引擎源码研究）
- `docs/compose/spec/companion-optimization-backlog-20261102.md`（借题交付清单与状态）

## 0. 一页结论

v3 处理拟人链与记忆链。拟人指她有自己的生活、会主动关心、说话带身体表现；
记忆指她记得准、记得久、记得可核验。三份调研的借题都归在这两条链上，实现沿用
现有 ADR 边界：SQLite 单机事实库、编译期注册表、单机部署。本片把已验证的借题
收进两条链，并补齐表现层与主动性两处剩余的缝。

## 1. 保持不变的地基

这些是被外部证据反向确认做对的，v3 不动：

- **编译期注册表**（`ToolRegistry` / `FaceRegistry` / `CapabilityCatalog` /
  `ProducerRegistry` / 18 个 IPC 域 `HANDLERS`）。AstrBot 的运行时动态注册换的是
  生态规模，伴随的是 CVE-2025-55449 一类沙箱事故；Sora 换的是可审计与冻结打包。
- **零 Provider 默认**。未配置不连接任何 Chat/TTS/ASR/Embedding/Vision/Omni。
  外部证据（端侧只适合前置剪裁）支持这一侧的严格性。
- **SQLite 单机事实库**（ADR-04）。图记忆相对管线的增量仅约 2%（Mem0 自报），
  收益在抽取-合并-检索管线，不在存储形态。
- **分层 import 门禁**（L0→L6，`test_architecture_layers.py` 静态检查，函数内
  延迟 import 同样计入）。
- **演进式预算与审批**（`ActivityBudgetStore` 三维独立记账、`unknown` 态保持
  reservation、`AuthorityStamp` + `StepCoordinator`）。
- **渐进披露技能**与**零 LLM 有界历史视图**（`history_view.py`）。
- **密钥 DPAPI 当前用户加密**。AstrBot 的 `secret: true` 只遮罩 UI、明文写入磁盘，
  这一条 Sora 更严格，不退。

## 2. 调研已驱动的增强（已实现）

记忆链（「记忆足够优秀」）：

| 能力 | 来源 | 切片 |
|---|---|---|
| 断言时间有效性（何时为真/被谁推翻）+ 时间窗检索 | Mem0/Zep 管线证据 | `p0-3-time-window`、`p0-3-supersede-visibility` |
| 提取加固 + ACT-R 真实时间衰减 | Persisto Mate | `memory-strength`（0063 + MemoryStrengthRanker） |
| 主动回响（久未聊完的话题重提） | Replika | `memory-echo-producer` |
| 触发式记忆通道（对话内容被动触发） | SillyTavern | `memory-trigger-channel` |
| 日记可见产物（权威 Reflection 汇编） | Replika/Soul-of-Waifu | `diary-reflection-material` |
| 矛盾自愈 + 修正链 | Soul-of-Waifu | 既有 supersede/evidence（由 `test_memory_continuity` 持续验证） |

拟人链（「功能足够拟人」）：

| 能力 | 来源 | 切片 |
|---|---|---|
| 说话时头/身/视线/表情跟随语音 | SoulLink engine | `soullink-engine-vendoring`（P1）、`soullink-speech-performance`（P2） |
| 情绪事件投影 + Idle 生命感 | SoulLink engine | `soullink-idle-emotion`（P3） |
| 送出前确定性重复拦截 | Starlit | `initiative-repeat-interception` |
| 学习式作息 + 空闲谷巩固 | Persisto Mate/Gatebox | `learned-user-rhythm` |
| 约定跟进 followed_up 审计 | Starlit | `commitment-followup`（0064） |

工程与配置面（AstrBot 借题）：

| 能力 | 切片 |
|---|---|
| Provider/配置面 schema 化（单源生成白名单 + 表单） | `b1-provider-env-schema` |
| 工具结果预算 + 重复调用劝退 | `p0-2-tool-result-budget` |
| 只读回合观察点 + 诊断窗 | `b3-turn-observation`、`b3-turn-diagnostics-window` |
| 内容包 manifest 边界 + 人格包消费者 | `b4-content-pack-manifest`、`b4-persona-pack-consumer` |
| prompt 缓存命中可观测 + 沉默可读 | `prompt-cache-and-silence-observability` |

## 3. 目标形态：分层与状态所有权

分层保持 L0→L6。v3 明确每一类状态的唯一所有者，杜绝第二份并行机制：

```mermaid
flowchart TD
    subgraph L6[L6 app]
        APP[assemble_runtime / 心跳 pump]
    end
    subgraph L5[L5 ipc]
        IPC[18 域 HANDLERS / CoreContext]
    end
    subgraph L4[L4 runtime]
        RUNS[RunController / 上下文装配 / 预算选择]
    end
    subgraph L3[L3 capability + application]
        CAP[技能 / 工具 / 内容包]
        APPS[对话 / 主动性 speaker / 日记 / 生活循环]
    end
    subgraph L2[L2 领域]
        COG[cognition: 断言 / 检索 / 反思 / 情绪 / 关系]
        PRES[presence: 作息 / 精力 / 议程 / 屏幕在场]
        PERS[persona: 语料 / 人格注册表]
        GW[gateway: QQ 适配器]
    end
    subgraph L1[L1 ports + store + continuity]
        PORTS[model / clock / AvatarRenderer 端口]
        STORE[SQLite 事实库 / 迁移]
    end
    APP --> IPC --> RUNS
    RUNS --> CAP & APPS
    APPS --> COG & PRES & PERS
    CAP --> COG
    COG & PRES & PERS & GW --> STORE
    RUNS --> PORTS
```

状态所有权（硬约束，UI 与 Provider 不得私自拥有）：

| 状态 | 唯一所有者 | 读取面 |
|---|---|---|
| 记忆/断言/修正链 | `cognition.store`（SQLite） | 检索投影、`memory.explain` |
| 情绪/心境 | `cognition.emotion` | 语义 Presentation、mood_line、面容 |
| 关系阶段 | `cognition.relationship` | 主动性 stage 门、日记 |
| 精力/负荷 | `presence.energy`（投影 needs.rest + 预算账本） | load_view |
| 用户作息相位 | `presence.rhythm`（messages 投影，无表） | 主动性谷门、巩固时机 |
| 承诺/约定 | `cognition.prospective` + `application.activity` | agenda 视图、跟进标记 |
| 身体表现参数 | 壳侧 `AvatarRenderer` + SoulLink adapter | Core 只发语义 Presentation |

## 4. 表现层：SoulLink 引擎的边界

SoulLink 接入遵循研究 §9 的判断，已在 P1～P3 实现为 Sora-owned adapter：

- Core 的语义 emotion 是唯一权威；engine 的 ambient drift 关闭，VAD 只随 Core
  事件移动。engine 只做短时、非持久的身体投影，不成为第二情绪权威。
- 参数所有权表（`SORA_OWNED_SPEECH_PARAMS`）：mouth/eyeOpen/眨眼/breath 归 Sora
  手写逻辑，engine 增量整体跳过这些通道；渲染器入口对越权写入就地抛出。
- 说话表现按真实播放时钟采样，停止即归还参数；Idle 在安静时低频调度，说话退让。
- neutral 事件走 `blendTo(neutralVAD, 1)` 立即归零（nudge 会残留几十秒）。

剩余缝（研究 §9「必须补齐」中尚未做的）：

- 跨主窗/浮窗、受 body lease 约束的 `AudioPlaybackCoordinator`（当前播放协调
  在单窗内，多窗一致靠 generation  fence）。
- 逐模型 Profile 自动生成与校准（当前 `lafei` 与 `xuefeng` 两份手工 profile）。
- Cubism 原生 motion 与程序化参数的冲突处理。
- 低性能/reduced-motion 选项的完整覆盖。

首期仍不接入（研究 §9 明确）：runtime-core 的 conversation/reflection/proactive、
planner-openai、classifier-embedding、SoulLink 自己的 TTS/Audio、live2d-pixi
renderer、engine/internal 深层私有 API。

## 5. 记忆管线：从断言到可核验的长期记忆

```mermaid
flowchart LR
    MSG[用户消息] --> EXTRACT[规则 + 语义提取]
    EXTRACT --> UPSERT[upsert_assertion]
    UPSERT -->|单值槽修订/反义冲突| CHAIN[superseded_by 修正链]
    UPSERT --> STATS[提取加固计数 0063]
    CHAIN --> RETRIEVE[查询路由 + 时间窗]
    STATS --> RANK[MemoryStrengthRanker ACT-R]
    RETRIEVE --> RANK
    MSG --> TRIGGER[触发式通道: 最近对话关键词]
    TRIGGER --> RANK
    RANK --> BUDGET[记忆段预算选择]
    BUDGET --> PROMPT[语义记忆事实 + evidence quote]
    UPSERT --> REFLECT[Reflection 带 evidence]
    REFLECT --> DIARY[日记可见产物]
    VALLEY[作息休息谷] --> CONSOLIDATE[每日归纳巩固]
```

纪律：

- 每个派生节点带 evidence 与幂等键；被遗忘的来源不能复活事实（answerable 过滤
  在查询路由与触发通道共用）。
- 日记文本不进入事实证据链；provisional Reflection 不进日记、不进权威提示词读面。
- 时间有效性属于既有 continuity 层的增强：断言补「何时为真/被谁推翻」，检索按
  事件时间窗过滤，不引入图数据库。

## 6. 主动性：抑制链与节奏

Starlit 的七层抑制链裁剪为 Sora 版本（复用既有配额/冷却，不建第二套规则）：

```mermaid
flowchart TD
    TICK[presence pump tick] --> BUSY{busy?}
    BUSY -->|是| Q1[安静: busy]
    BUSY -->|否| USER{有用户消息?}
    USER -->|否| Q2[安静: no_user_message]
    USER -->|是| VALLEY{作息休息谷?}
    VALLEY -->|是| Q3[安静: user_valley]
    VALLEY -->|否| PICK[候选源 + 时钟触发]
    PICK --> GATE[stage 门 / 日额度 / 冷却 / episode]
    GATE --> COMPOSE[可选改写]
    COMPOSE --> REPEAT{送出前重复比对}
    REPEAT -->|重复| Q4[安静: repeat 不占额度]
    REPEAT -->|通过| SEND[写入 + 扣额度 + 跟进标记]
```

- 额度只按实际发送扣减；被拦截的候选不占额度。
- 重复比对止于最近一条用户消息（用户开口后同一句话是合法的新 episode）。
- 承诺候选说出口后标记 followed_up，跟进过的承诺不再被主动提醒。
- 剩余缝：手动在场状态作乘数（不猜测用户在不在电脑前）、不规则多档节奏、
  送出前模型重判（需预算与离线行为设计）。

## 7. 配置与扩展面：AstrBot 借题的裁剪

- **配置面 schema 化**（已实现）：唯一声明 `provider_env.py`，生成 Rust 白名单与
  Vue 表单；密钥走 DPAPI。新增 Provider 变量只改一处。
- **内容包**（已实现）：manifest 解析 + 资源哈希校验 + 只读挂载；任何路径都不
  import 包内 Python。人格包转换失败进 diag「不可用」。
- **只读观察点**（已实现）：回合观察总线 + 诊断窗；类型上只能返回观测数据。
- 不借：插件运行时、第三方 iframe、改 system_prompt 式人格注入、命令优先级争抢、
  现场 pip 装依赖。

## 8. 演进缝（剩余候选，依赖序）

每片独立可验收，顺序即依赖序：

1. **情绪外化三档 UI**：mood_line 已进提示词；补壳侧三档「天气」读数，解决
   「面板有数值、聊天感受不到」。依赖既有 mood_vocab 三档纪律。
2. **手动在场状态作主动性乘数**：用户显式声明在线/勿扰，作为主动性门的一个
   输入，与作息谷门同构。
3. **入站消息链加宽**：网关入站从单条加宽成消息链（第二段富媒体入站前做）。
4. **周期性触发源（cron）**：时间点提醒已有（prospective.due_at），补周期性触发。
5. **送出前模型重判**：发送前按当前上下文由模型重判（需预算维度与离线降级）。
6. **表现层剩余缝**：AudioPlaybackCoordinator body lease、Profile 自动生成、
   原生 motion 冲突处理（§4）。
7. **空闲谷巩固扩展**：当前复用归纳；合并/降权形态由保留策略与强度衰减承担，
   视真实积压读数决定是否新增清理逻辑。

## 9. 明确拒绝

汇总三份调研的拒绝清单（理由见各调研）：

- 开放插件运行时 / 任意代码热加载 / 第三方 iframe 页面。
- 改 system_prompt 式人格注入（打掉缓存前缀，成本 7–20×）。
- 图数据库替换结构化断言；无保留策略的记忆表；SQLite 之外的情绪状态文件。
- 并行写入子 agent / 会写记忆的 swarm；研究型 fan-out 作默认。
- 字符哈希向量作主检索；端侧模型承担主推理。
- 插件依赖装进全局 site-packages；把 `secret: true` 当加密。
- 多角色群聊经济、讨债式情绪升级、抽卡/经验值付费游戏化。
- 自主浏览外部分享；后台代理无审计持续重写全部记忆。
- 128 步工具循环上限（产品语义不同，放大的是单轮内吞吐）。

## 10. 硬约束对照

| 硬约束 | v3 如何遵守 |
|---|---|
| SQLite 单机事实库；对象仓只存字节 | 所有新状态（followed_up_at、rhythm 投影）都在 SQLite 或无表投影 |
| 零 Provider | 作息/巩固/触发/重复拦截全离线；模型重判缝明确离线降级 |
| ADR-06 loopback WS；token 不进 URL/日志 | 不变；新 IPC 命令走 HANDLERS 表 |
| ADR-09 PyInstaller onedir；用户数据在 LOCALAPPDATA | 不变；冻结产物已重建并 FROZEN_SMOKE_OK |
| Vault DPAPI / 密码 KEK | 不变 |
| Core 只发语义 Presentation；AvatarRenderer 端口 | SoulLink adapter 在壳侧，Core 不持有身体参数 |
| 记忆/情绪/关系不得由 UI/Provider 私自拥有 | §3 状态所有权表；engine drift 关闭 |
| Reflection 带 evidence；private inner 不默认外传 | 日记只收权威 Reflection；provisional 排除 |

## 11. 验收与测量

- 结构门：`test_architecture_layers` / `test_ipc_dispatch` / `test_adr_packages` /
  `test_adr_tables` / `test_ddl_single_source` / `test_core_context_contract`。
- 性能：报告引用 SQL 语句条数与查询计划，不引用毫秒；`explain_hotpaths.py`
  证明索引被选中（含 `retrieval.triggers.context`）；`perf_all.py` 硬期限。
- 行为：每个切片在真实 SQLite + 真实浏览器旅程上验证；真模型/干净机/签名
  未做项在各切片诚实清单写明。
- 改选条件：若 SoulLink 连续表现经真实模型校准后不优于手写 renderer，或
  Profile 维护成本超过收益，表现层退回手写 renderer（端口可替换，ADR-08）。