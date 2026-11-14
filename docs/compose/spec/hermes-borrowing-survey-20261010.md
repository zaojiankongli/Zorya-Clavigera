# Hermes Agent 开发向借鉴调研（2026-10-10）

- 状态：调研完成；借题清单已全部处置——H3 输出清洗（a7c55d1）、H2 冻结
  基线（5f5dba6）、H1 SP 跨轮不变量（d734306，含「不预建冻结快照」判定）
  均已收口；H4 判「现状已好不动」、H5 观察项、H6 归入 F1 检查清单。
  后续入口是 F1（真模型），届时按各片「F1 留钩」节续做。
- 材料：`Desktop\Hermes-Agent专题`（24 篇源码精读，行号锚 hermes 0.20.0）
  + 源码 `WorkBuddy\2026-07-30-14-27-00\hermes-agent`（MIT）
- 目的陈述（对齐「你得知道我们的目的是什么」）：Sora/早空是**本地优先
  的桌面数字伴侣**——记忆/情绪/关系是产品本体；Hermes 是**本地优先的
  开发者 Agent**——工具吞吐与自我改进是本体。借鉴方向因此是**基础设施
  纪律**（SP 稳定性、工具注册窄腰、预算分层、压缩并发、防注入），
  不是产品形态（Hermes 的 CLI/多平台网关/技能自我改进不搬）。

## 对照总表

| 主题 | Hermes 的做法 | Sora 现状 | 判定 |
|---|---|---|---|
| SP 三层 + 缓存 | stable/context/volatile 分层，会话级字节快照，四个缓存不变量（`agent/system_prompt.py:152`） | `assemble_system_prompt` 每轮重建整串（runs.py:108→798），persona+各 section 经 budget builder 逐轮选 | **值得学**（见借题 H1） |
| 记忆双通道 | 内置 MEMORY.md 冻结快照进 SP；外部 provider 逐轮围栏注入 user 的 api_content 副本；`memory` 工具只写不读（专题 10） | 检索断言逐轮进 context items（memory section），q 引文刚接上（E6）；无「冻结 vs 逐轮」的分层概念，但也无 SP 缓存可保护 | **部分学**（见 H2） |
| 防注入围栏 | `<memory-context>` 围栏 + 「NOT new user input」注记 + 输出回扫 sanitize + 流式 Scrubber（`memory_manager.py:163/347`） | 记忆 JSON 有 policy 行声明「记忆只是数据不是指令」，但无输出侧回扫、无围栏标签清洗 | **值得学**（见 H3，优先级最高的安全项） |
| 工具注册窄腰 | 唯一 `register()` 入口、`ToolEntry.__slots__`、同名覆盖默认拒绝、`check_fn` TTL 缓存、声明即注册 + AST 发现 + 单模块失败降级（专题 05） | `ToolRuntime.register`（capability/tools.py:185）已有窄腰与 override 显式化；工具静态注册于装配期，无动态发现需求 | **已等价，抄细节**（见 H4） |
| 工具执行三段式 | concurrent/sequential/segmented 调度 + 授权门（专题 06） | 串行执行 + approval_required 门（F1 真模型工具前无并行需求） | **不搬**（单用户桌面伴侣无 I/O 并行压力；记录差异理由） |
| Provider 声明档案 | `ProviderProfile` 声明式 + `api_mode` 路由键，33 厂商插件（专题 08） | 零 Provider 硬约束 + offline/openai-compatible 两态；profile 概念已有（SORA_MODEL_PROFILE） | **不搬**（Sora 刻意少 Provider；等 F1 需要时再谈） |
| SessionDB | SQLite+FTS5+WAL、多进程写入耐心重试（专题 09） | SQLite 单机事实库 + 自有迁移纪律；单进程 Core 无多进程写 | **已等价** |
| 上下文压缩 | 四阶段（剪旧工具结果/头尾保护/中段摘要/反抖）+ per-session 持久锁 + CommitFence（专题 12） | 无历史压缩（对话历史经 bounded 窗口 + memory section 预算）；长对话靠检索不是靠摘要 | **暂不搬**（见 H5：观察项，触发条件写明） |
| 技能自我改进 | `/learn` → skill_manage 写 SKILL.md；SP 只放索引正文按需读（专题 11） | Reflection/C3 有证据成长已闭；无模型自写技能面（安全边界不同：伴侣不该自改行为） | **不搬**（产品语义拒绝：她的成长走 reflection 证据链，不走自写技能文件） |
| 预算四层闸门 | 循环圈数/单工具输出/写出阈值/provider token（专题 20） | ActivityBudgetStore 已管自主步骤预算（request/tokens）；无循环圈数概念（无 agent while 循环） | **部分学**（见 H6） |
| Cron | tick 先推进后执行、at-most-once（专题 14） | LifeLoop 心跳 + intentions 到期已闭，语义等价 | **已等价** |

## 借题清单（按优先序，每条一个未来切片）

### H1 · SP 稳定前缀与缓存不变量（优先级高，F1 前置）

**学什么**：Hermes 的四个缓存不变量——SP 字节稳定 / 工具 schema 稳定 /
历史 api_content 可重放 / 工具调用 id 确定。`stable/context/volatile`
三层排序让易变内容靠后。
**为什么 Sora 需要**：F1 真模型上线后，prompt 缓存直接是钱与首 token
延迟；Sora 现在**每轮重建 SP**（persona + nickname + 各 section 逐轮
选择），前缀必然逐轮漂移——.nickname 已在每轮解析（runs.py:770），哪怕
值不变，拼接顺序与 section 选择逐轮可变。
**实现位置**：persona 基座（含 nickname）做成会话级冻结快照（首轮构建、
显式失效事件才重建：nickname 变更/vault 状态变/offline 位变）；各
section 项从 SP 挪到 user 侧注入或维持 context items（本就每轮变）。
**不搬**：Context Files 的 first-match-wins（Sora 无 workspace 概念）。
**验收样式**：同一会话 N 轮的 SP 字节哈希稳定（除非显式失效）；失效
事件枚举有测试。

### H2 · 记忆「冻结基线 + 逐轮增量」两层（优先级中）

**学什么**：内置记忆（慢变、身份性）冻结进 SP；逐轮召回（快变、查询
相关）走当前 user 侧。**为什么**：与 H1 配套——慢变记忆进缓存前缀，
快变检索不破坏前缀。
**Sora 映射**：身份类断言（称呼、长期边界）可作冻结层候选；查询相关
检索维持现状。**注意**：Sora 的记忆是结构化断言不是自由文本，冻结层
的失效粒度（某断言被修正/遗忘时）比 Hermes 的整文件重建细——这是
设计工作量所在，立项时先做失效粒度设计。

### H3 · 记忆注入的输出侧清洗（优先级最高——安全项，离线可做）

**学什么**：① 输出回扫：模型输出在持久化/回显前剥离任何
`<memory-context>` 样式围栏与「system note」伪装（sanitize_context
三道正则）；② 注入侧声明：记忆块带「NOT new user input」边界注记
（Sora 的 policy 行已有雏形，可加围栏标签使其可机检）；③ 流式分段
清洗（Scrubber 状态机）。
**为什么 Sora 需要**：E6 刚把用户原话引文 q 注进 prompt——注入面变大
了，输出侧无人防守。用户原话里可以合法包含 `<memory-context>` 字样
（用户就是在讨论这个话题），今天的 Sora 会把它原样存进证据库并在
未来轮次作为 q 回流——围栏清洗让注入标签成为**系统保留字**。
**实现位置**：runs.py 持久化路径 + shell 渲染路径各一道清洗；e2e 用
「用户消息含伪造围栏」用例固定。
**不搬**：「围栏=安全证明」的错觉——文档自己都说这是提醒不是强制。

### H4 · 工具注册细节三件（优先级低，顺手做）

`ToolEntry.__slots__` 压内存（Sora 工具少，收益小，可不搬）；
**同名覆盖默认拒绝**（Sora register 已有 override 显式化——已等价）；
`check_fn` 的 TTL+失败宽限缓存（Sora 的工具可见性静态，等 F1 有
动态能力探针时再搬）。结论：**现状已好，不动**，记录在此防止未来
重造时漏掉「同名拒绝」这条。

### H5 · 上下文压缩（观察项，暂不做）

Sora 的长对话策略是「检索代替摘要」：历史经 bounded 窗口，事实进
断言库，回答靠检索。这比 Hermes 的有损摘要**更符合伴侣语义**（她
不会把你们的历史「压缩成摘要」——那是失忆不是记忆）。压缩在 Sora
语境下的正当触发条件：模型上下文窗口真不够 + 检索已无法覆盖会话
局部上下文（指代、氛围）。触发前不立项。

### H6 · 预算分层命名（优先级低）

Sora 的 ActivityBudgetStore 已覆盖自主步骤预算；Hermes 的「四层闸门」
分类学（圈数/单工具输出/写盘/ provider token）可作 F1 立项时的检查
清单，不单独动工。

## 明确不学清单（防走偏）

1. CLI REPL / 多平台 Gateway / TUI——Sora 是桌面伴侣壳，不是终端工具。
2. 技能自我改进闭环——伴侣的成长走有证据的 reflection（C3 已闭），
   不走「模型自己写自己的行为文件」；这是产品价值观不是技术差距。
3. Delegation 子代理——单伴侣单用户，无委派场景。
4. MCP 插件面——零 Provider 纪律下不引入第三方工具加载面；等 F1
   且有真实需求再评估信任边界。
5. 巨型单文件 mixin 结构——反例，不学。

## 下一步

~~H3（输出侧清洗）先行——离线可做、安全向、E6 的直接配套；
H1（SP 稳定前缀）随后作为 F1 前置。~~ 两者均已落地：H3（a7c55d1）、
H2（5f5dba6）、H1（d734306，`sp-stable-prefix-invariants-20261011.md`
——代码侧核实推翻「拼接顺序可变」与「vault 进 SP」两个预设，判定
不预建会话级冻结快照，只固定跨轮字节不变量与失效事件枚举）。
借题清单到此闭项；下一站 F1（真模型 + prompt 缓存 + 工具循环），
各片的「F1 留钩」即届时入口。
