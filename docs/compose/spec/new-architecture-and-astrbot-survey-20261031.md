# 新架构范式与 AstrBot 借鉴调研（2026-10-31）

- 状态：**调研完成，未改任何代码**。本文不是 ADR 变更，也不是产品验收；
  所有「借题」只是候选，落地前必须各自立项、走 ADR 与切片流程。
- 目的：回答两个问题——(1) 2025–2026 年 agent 架构有哪些被验证/被证伪的新范式，
  对我们这个**本地优先的桌面数字伴侣**意味着什么；(2) AstrBot 这个 45k star、
  1300+ 社区插件的框架，有哪些设计值得抄、哪些必须明确拒绝。
- 材料：
  - 本项目源码与权威文档（`companion-architecture-v2.md`、`sora-overall-plan.md`、
    `desktop-companion-revival.md`、`core/src/sora/**`、`shell/src/**`、`shell/src-tauri/**`）。
  - 外部新架构材料：Chroma context-rot 实测、Anthropic context engineering /
    multi-agent research system、Cognition《Don't Build Multi-Agents》及其 2026 续篇、
    Zep/Graphiti、Mem0、A-MEM、Letta sleep-time、s1 budget forcing、
    MCP 2025-06-18 与 2026-07-28 两版 changelog、A2A 1.0.0、Temporal/DBOS、
    Apple Foundation Models、DeepSeek KV cache 文档。
  - AstrBot 材料：v4.29.3 源码（`astrbot/core/**`、`dashboard/**`）、
    `docs/zh/dev/**` 官方开发者文档、插件市场索引 1329 条、若干社区插件仓库、
    公开 CVE/GHSA。
- 引用纪律：外部结论一律给 URL；抓不到一手材料的结论标「未验证」，
  并在文末集中列出。**未验证不是结论**，只作为「值得盯一眼」的线索。

---

## 0. 一页结论

1. **我们押注的方向（本地优先、单线程、结构化记忆、编译期注册表、
   预算与审批门）在 2026 年的外部证据里是被验证的一侧，不是落后的一侧。**
   被验证的清单见 §1.3：单线程线性 agent 作默认、只读 subagent、
   三件套上下文工程分开设计、tool-result clearing、prompt 缓存驱动「只追加」布局、
   memory files、durable execution、端侧 agent + 云端降级。
2. **我们最该补的短板不是「多 Agent」，而是「prompt 缓存不变量」与
   「工具结果的上下文成本」。** 前者是钱与首 token 延迟（Sora 每轮重建 SP，
   见 §3.1 P0-1）；后者决定我们能不能把 agentic 循环从 3 轮放大
   （§3.1 P0-2）。
3. **多 Agent 只在一个窄类上值得做：只读型 fan-out。** 研究型 orchestrator-worker
   拿到 +90.2% 但代价约 15× token，且 token 解释约 80% 方差——买的是算力不是架构。
   写者必须单线程。对我们的意义：**永远不要给伴侣加「会写记忆的并行子 agent」**。
4. **AstrBot 的三件套（metadata.yaml / _conf_schema.json / views）值得抄形态，
   但它的执行模型必须拒绝。** 它的插件与核心同进程同解释器、无沙箱，
   由此长出过 CVE-2025-55449、CVE-2026-6117、GHSA-4M32-CJV7-F425 一类
   「装个插件 = 任意代码执行」。我们的 ADR 已明文禁止这条路
   （`companion-architecture-v2.md:442`、`:444`），本次调研**强化**而不是松动它。
5. **最大的一处真实缺口：配置面手写。** 壳里 `SettingsPanel.vue` 1465 行、
   `ProviderConfig.vue` 254 行手写每个字段，而 Rust 侧
   `PROVIDER_ENV_ALLOWLIST` 是 44 个字符串的常量。新增一个 Provider 变量要改
   三处（Python 解析 / Rust 白名单 / Vue 表单），AstrBot 用一份 schema 就消灭了
   这一类改动。这是本文最推荐立项的一条（§3.2 B1）。
6. **明确不做**：插件运行时、任意代码热加载、命令命名空间争抢、
   「改 system_prompt」式人格注入、以图数据库替换结构化断言、
   把端侧模型当主推理。逐条理由见 §4。

---

## 1. 外部新架构：七块战场与三档判决

### 1.1 上下文工程：compaction / clearing / memory 是三件事

**解决的问题**：上下文是有限资源且边际收益递减。Chroma 用 18 个模型
（GPT-4.1 / Claude 4 / Gemini 2.5 / Qwen3 等）做受控实验：固定任务复杂度、
只改输入长度，性能即非均匀劣化，而经典 NIAH 测不出这种劣化
（<https://research.trychroma.com/context-rot>）。工程目标因此从「塞满」变成
「保留最小高信号集合」，并分成三个**语义不同、不能混用**的手段：

- **compaction**：把窗口蒸馏成高保真摘要，让对话能继续（有损，需要探测题）；
- **tool-result clearing**：清掉旧的、**可重取**的工具结果，但保留「调用发生过」
  的记录（前提是结果可重取，否则等于删数据）；
- **memory**：结构化笔记，跨会话（需要模型驱动写入，写错会长期污染）。

Claude Code 在生产里同时用 compaction 加两套互补记忆；API 侧已有 server-side
compaction / context editing / memory tool 三个一方实现
（<https://platform.claude.com/cookbook/tool-use-context-engineering-context-engineering-tools>）。
另一路是 memory files：AGENTS.md 以「给 agent 看的 README」定位，声称被 6 万+
项目采用（<https://agents.md/>）。

**代价**：prompt caching 引入顺序敏感性——DeepSeek 磁盘缓存按完整前缀单元精确命中，
把一段说明从 system 侧挪到 user 侧就整条前缀失效
（<https://api-docs.deepseek.com/guides/kv_cache>）。

**什么条件下不值得**：任务短于窗口且一次成型；工具结果不可重取；
没有跨会话需求的单机脚本。

### 1.2 多 Agent：默认答案是「别做」

Anthropic 的 orchestrator-worker 研究系统在其内部评测上比单 agent 高 90.2%，
但 agent 约 4× chat token、多 agent 约 15×，且 token 用量解释了约 80% 的性能方差
（<https://www.anthropic.com/engineering/multi-agent-research-system>，
直连受区域限制，指标经 <https://simonwillison.net/2025/Jun/14/multi-agent-research-system/>
交叉核对）。Cognition 2025-06 的《Don't Build Multi-Agents》给两条原则：
共享完整 agent trace（不是只共享单条消息）；动作携带隐式决策，冲突的隐式决策
会毁掉合成结果——因此推荐单线程线性 agent 加专门压缩模型
（<https://cognition.ai/blog/dont-build-multi-agents>）。十个月后的续篇只承认一类
可用形态：**多个 agent 贡献智能、写入保持单线程**；效果最好的是「干净上下文评审
agent」（Devin Review 平均每 PR 抓 2 个 bug、约 58% 严重级），而只读型 subagent
本质仍是「带语言的工具调用」（<https://cognition.com/blog/multi-agents-working>）。

### 1.3 三档判决表

| 范式 | 档位 | 一句话依据 |
|---|---|---|
| 上下文工程三件套分开设计 | 已被验证 | 18 模型实测劣化；Claude Code 与 API 一方实现已在生产使用 |
| context rot 作为设计前提（不把窗口当容量） | 已被验证 | 受控实验只改输入长度即劣化，NIAH 测不出 |
| tool-result clearing（只清可重取、保留调用记录） | 已被验证 | 语义边界清晰，一方 API 支持 |
| prompt caching 驱动「只追加」布局 | 已被验证 | DeepSeek 按前缀单元精确命中，前缀一改全线失效 |
| memory files（AGENTS.md 类） | 已被验证 | 开放格式、6 万+ 项目采用，成本低可解释 |
| 单线程线性 agent 作默认 | 已被验证 | Cognition 默认建议，十个月后仍认为并行写入未规模化 |
| 只读型 subagent | 已被验证 | 本质是带语言的工具调用，风险低收益明确 |
| 写者单线程 + 干净上下文评审 loop | 已被验证 | 每 PR 2 个 bug、58% 严重级，且「不共享上下文」最好 |
| durable execution（事件历史重放 / 事务内 exactly-once） | 已被验证 | Temporal/DBOS 均可审计（<https://docs.temporal.io/workflows>、<https://docs.dbos.dev/>） |
| test-time compute / budget forcing | 已被验证 | s1 用 1000 样本 + budget forcing 超 o1-preview 最高 27%（<https://arxiv.org/abs/2501.19393>） |
| 端侧 agent + 云端降级路径 | 已被验证 | Apple 把 on-device / Private Cloud Compute 切换写进 API（<https://developer.apple.com/documentation/foundationmodels>） |
| 研究型 orchestrator-worker fan-out | 有争议 | +90.2% 但 15× token，token 解释 80% 方差 |
| 时间知识图谱记忆（Zep/Graphiti） | 有争议 | +18.5% 集中在跨会话时间推理（<https://arxiv.org/abs/2501.13956>） |
| 图记忆相对向量/管线的增量 | 有争议 | Mem0 自报图变体仅高约 2%，收益在抽取-合并管线（<https://arxiv.org/abs/2504.19413>） |
| 自编辑记忆 + sleep-time 巩固 | 有争议 | 省 5× 测试期算力、精度 +13~18%，但依赖查询可预测性且需审计回滚（<https://arxiv.org/abs/2504.13171>、<https://docs.letta.com/guides/agents/sleep-time-agents>） |
| 跨系统 exactly-once | 有争议 | 只在同一事务边界成立，跨界仍是 at-least-once + 幂等键 |
| 模型路由 / 级联 | 有争议 | 工程普遍（Apple 文档化分工），但缺第一方公开基准 |
| 端侧承担主推理 | 有争议 | 窗口、内存、工具可靠性仍弱于云端，适合前置剪裁 |
| MCP 无状态化 + server-discover + MRTR | 观望 | 2026-07-28 才落地，把状态与重试责任推给实现方（<https://modelcontextprotocol.io/specification/2026-07-28/changelog>） |
| A2A 跨组织互操作 | 观望 | 1.0.0 规范完整，但「不透明执行」削弱可观测性（<https://a2a-protocol.org/latest/specification/>） |
| code execution as tool | 观望 | 架构上最省的 token 方案，一手工程文档本次未取到 |

### 1.4 与我们相关的三条硬事实

**① 记忆的收益来自管线，不来自「图」。** Mem0 的 +26% 相对提升与 -91% p95 延迟
来自「抽取—合并—检索」三段管线，其图变体只比基础配置高约 2%；Zep 的 +18.5%
集中在跨会话、带时间序的推理。**结论**：我们要补的是断言的**时间有效性**
（什么时候为真、谁改的、被什么证据推翻），而不是引入图数据库。这与我们
「Reflection 必须带 evidence」的既有纪律同源。

**② MCP 正在从「会话式」退回「无状态」。** 2026-07-28 修订删掉了
`initialize` 握手与 `Mcp-Session-Id`，新增必须实现的 `server/discover`，
并把服务器主动请求改成 MRTR（`InputRequiredResult` + 重放原请求）。
对我们这种**单机、少工具、强审计**的产品，结论是：即使将来接 MCP（X3），
也应该走「每个请求自带版本与能力、无服务器会话、人类输入可重放」的那一版，
而不是早期有会话的形态。这一条同时解释了为什么 MRTR 和 durable execution
天然对齐：**HITL 的正确形状是重放请求，不是续上旧会话**。

**③ 端侧的现实形态是分工。** Apple 明写 on-device 擅长摘要、抽取、结构化输出，
重推理与长上下文上 Private Cloud Compute。「本地优先」不等于「全部本地」，
但**降级路径必须是产品需求而非兜底**——一旦云端兜底，隐私边界就取决于
路由是否可审计。我们零 Provider 的默认态正好是这条原则的最严格版本。

---

## 2. AstrBot 解剖：三件套值得抄，执行模型必须拒

### 2.1 它是什么

Python 单进程、asyncio 驱动的多平台 IM 机器人框架（v4.29.3，2026-10-24；
45.1k star，市场索引 1329 条插件）。核心是一台**洋葱模型流水线**：
唤醒判定 → 白/黑名单、限流、会话开关、内容安全、预处理 → 插件 handler 或
Agent → 结果装饰 → 发送。每层都是 async generator，`yield` 一次即获得
后置处理能力，`event.stop_event()` 立即截断
（<https://deepwiki.com/AstrBotDevs/AstrBot/4-message-pipeline-and-adapters>）。

### 2.2 插件产物是「声明式三件套」

```text
data/plugins/astrbot_plugin_xxx/
├── main.py                 # 入口
├── metadata.yaml           # 身份 + 版本闸门 + 支持平台
├── _conf_schema.json       # 配置 schema → WebUI 自动渲染表单
├── views/<name>/index.html # 插件自带管理页（受限 iframe + bridge）
├── skills/<name>/SKILL.md  # 随插件附带的 Agent Skill
└── .astrbot-plugin/i18n/   # 插件 i18n
```

三个字段承担了不同的治理职责：`plugin_id = author/name`（市场身份）、
`astrbot_version` 是 **PEP 440 specifier**（不满足即抛
`PluginVersionUnsupportedError` 阻断加载）、`support_platforms` 必须是
适配器枚举的 key（<https://deepwiki.com/AstrBotDevs/AstrBot/7.1-plugin-architecture>）。

**这一层设计确实好**：同一份 metadata 同时被市场、面板、版本闸门、i18n 消费，
插件作者不写任何框架适配代码。但**实测的生态数字打脸了版本闸门**：
1329 条市场记录里只有 **205 条（15%）** 声明了 `astrbot_version`，
150 条（11%）声明了 `support_platforms`，`short_desc` 只有 2 条。
市场记录与仓库真实版本还漂移（某插件市场写 v4.11.4、仓库 `metadata.yaml` 是 v5.9.3）。
**教训**：声明式字段只有被「消费它的闸门」强制时才有人填；我们做任何
manifest 字段时，必须同时给出「不填就装不上」的强制点，否则就是装饰。

### 2.3 _conf_schema.json → 自动表单（最值得抄的一块）

schema 支持 `string | text | int | float | bool | object | list | dict |
template_list`，加上 `description / hint / default / options / slider / secret /
editor_mode / invisible`，以及 `_special`（`select_provider` /
`select_persona` / `select_knowledgebase` 等，直接调起面板里的选择器）。
前端 `AstrBotConfig.vue` + `ConfigItemRenderer.vue` 递归渲染，支持条件显示、
一键恢复默认、schema 变更时递归 diff 自动补默认值
（<https://deepwiki.com/AstrBotDevs/AstrBot/8.6-dynamic-configuration-components>、
<https://deepwiki.com/AstrBotDevs/AstrBot/7.4-plugin-configuration-and-storage>）。

**要注意的一个反面细节**：`secret: true` **只遮罩 UI**，值仍明文躺在
`data/config/<plugin>_config.json`。我们这边 Provider 密钥走 DPAPI 当前用户加密
（`sora.config.encode_provider_secret`），这一条我们**已经做得比它好**，
不要把「遮罩」误当「加密」。

### 2.4 事件钩子与过滤器：能力面很宽，边界很薄

钩子面覆盖 `on_llm_request`（可改 `system_prompt`、追加临时用户片段）、
`on_llm_response`、`on_agent_begin/done`、`on_using_llm_tool` /
`on_llm_tool_respond`、`on_decorating_result`（TTS/转图/气泡都挂这里）、
`after_message_sent`。过滤器按 AND 组合（命令/命令组/消息类型/平台/权限/正则/
按钮/自定义），handler 按 priority 降序执行。

**这解释了它的插件生态长什么样**：记忆、人格、语音、Gal 立绘、主动回复
全都是插件——因为核心把「能改 prompt、能改输出、能监听全部消息」当成了扩展点。
代价是同一条消息的归属由 priority + `command_conflicts` 表 + 人工 `alter_cmd`
调解，**没有任何机制阻止两个插件抢同一条消息**。

### 2.5 执行模型：同进程、无沙箱（必须拒绝的那部分）

插件通过 `__import__("data.plugins.<dir>.main")` 载入**同一个解释器**，
可读写任意路径、可直接读核心配置里的 API Key、可 import 任意内部模块。框架给
管理员做了 Dashboard JWT 与插件页 iframe 的 token 隔离，但**没有给插件本身做
任何边界**；`core/computer/` 里的 bubblewrap/seatbelt 沙箱约束的是「LLM 让
Agent 跑命令」，不是「插件作者的代码」。

这条设计直接长出过公开漏洞：

| 编号 | 内容 |
|---|---|
| CVE-2025-55449 / GHSA-4M32-CJV7-F425 | 硬编码 JWT 签名密钥 → 认证绕过 → 装恶意插件 → 任意命令执行（<https://osv.dev/vulnerability/GHSA-4m32-cjv7-f425>） |
| CVE-2026-6117 / GHSA-RF4Q-QFJF-VW22 | ≤4.22.1 的 `install_plugin_upload` 任意代码执行（<https://vuldb.com/cve/CVE-2026-6117>） |

我们的 ADR 已经把这条路堵死，而且写得比这更早：

> 首版使用内建 adapter 注册表与配置选择，**不扫描用户目录并自动执行任意 Python 插件**。
> 冻结运行时不能假定支持现场 pip install；可选组件采用构建时 extras 或独立 worker 包。
> **内容包是数据，代码插件是程序，两者分开。** manifest 包含 ID、API 版本、运行平台、
> 入口、能力、资源哈希与所需权限；**元数据声明不是安全沙箱**。
> 只先定义已知边界，不设计通用插件市场、任意脚本语言或万能数据库接口。
> —— `docs/spec/companion-architecture-v2.md:442-446`

本次调研对这一段的结论是：**ADR 不需要改，需要的是把它的三条推论真正实现**——
(1) 内容包 manifest 的边界要有代码（目前全仓库 0 处实现，见 §3.2 B4）；
(2) 元数据不是沙箱，所以任何「装包」动作都不应该带来执行权；
(3) 冻结运行时不许 pip，所以能力扩展只能走构建时 extras 或独立 worker 进程。

### 2.6 社区插件：它们暴露的是「框架留的缺口」

1329 条按分类：娱乐 365 / 实用 333 / AI 增强 212 / 外部集成 142 / 生产力 56。
高星插件的形态高度集中在几类，每一类都对应一个「核心没做、所以插件自己长出来」的东西：

| 插件形态 | 例子 | 它其实在说 |
|---|---|---|
| 全量消息旁路 + 主动发消息 | proactive_chat（351★，自带一整套 HTTP 控制台 + WS 实时通道） | 核心没有调度/主动行为面 |
| 长期记忆 | livingmemory（290★）、memory_companion、mnemosyne（外接 Milvus） | 核心的记忆是「历史消息 + 检索」，不是「记忆生命周期」 |
| 人格/情绪注入 | self_learning（371★，改 `system_prompt`） | 核心没有人格状态机；且这种做法会打掉 prompt 缓存（官方文档警告成本 7–20×） |
| 插件自带后台 | meme_manager（资源广场）、qq_group_daily_analysis（Views） | 配置表单撑不住时，插件自己长出一个 WebUI |
| 平台私有能力直通 | qqadmin（`event.bot.call_action`） | 适配器抽象没覆盖平台扩展 API |
| 把 IM 当审批面 | hapi_connector（在 QQ/微信里操控 Claude Code 会话，含快捷审批按钮） | 「用聊天 App 做 agent 审批 UI」是一种正在成形的范式 |

**要注意的相关性**：生态高度集中在少数高产作者（一人占 Top 40 的 8 席以上），
且核心自身也在长功能（记忆、MCP、Skills、沙箱、subagent 都进了官方 roadmap），
这意味着**插件的价值会被核心逐步吸收**——这恰好是我们「不开放插件运行时」的
另一条论据：开放出来的能力面，最终都要自己再实现一遍，但那时你已经背上了
「不能破坏第三方依赖」的兼容包袱。

### 2.7 AstrBot 与 Sora 的机制对照

| 机制 | AstrBot | Sora 现状 | 判定 |
|---|---|---|---|
| 扩展点声明 | `metadata.yaml` + `_conf_schema.json` + `views/` | 编译期注册表（`ToolSpec`/`FaceSpec`/`ProducerSpec`/`PromptAssemblySpec`）+ 手写 Vue 表单 | **抄形态**（B1：schema 驱动配置） |
| 配置表单 | schema 递归渲染，含条件显示、恢复默认、schema diff 迁移 | `SettingsPanel.vue` 1465 行 + `ProviderConfig.vue` 254 行手写；Rust 侧 `PROVIDER_ENV_ALLOWLIST` 44 项常量 | **抄**（B1） |
| 版本闸门 | `astrbot_version` PEP 440，不满足阻断加载（但生态只有 15% 填） | 能力可用性 `check_fn` + 30s TTL 缓存 + capability fail-closed 隐藏 | **已强于它**（我们是运行时探针而非声明） |
| 事件钩子 | 10+ 钩子，可改 prompt/输出/结果链 | prompt contributor 面（25 个 section、stable/context/volatile 三层）+ `ProducerSpec` 调度 | **部分可借**（B3：只读观察点） |
| 过滤器组合 | AND 组合 + priority + `stop_event` | 18 个域 `HANDLERS` 静态表 + 命令枚举 178 项 | **不借**（单用户显式命令，无争抢场景） |
| 插件自带 WebUI | 受限 iframe + bridge + JWT 绑定 plugin+page | 单一 Vue 壳，无第三方页面 | **不借**（见 §4） |
| 沙箱 | 仅约束 Agent 跑命令，不约束插件代码 | 工具审批门 + capability 门 + 白名单 env 注入 + ADR 禁任意代码 | **已经是对的一侧** |
| 依赖安装 | 插件 requirements 装进全局 site-packages | 冻结运行时 + 构建时 extras，禁止现场 pip | **已经是对的一侧** |
| 热重载 | 清 `sys.modules` 重新 import（会泄漏后台任务） | 无热重载（重启即重建） | **不借** |

---

## 3. 对我们的意义

### 3.1 三个真实缺口（按优先级）

**P0-1 · prompt 缓存不变量（钱与首 token 延迟）**

现状：`assemble_system_prompt` 每轮重建整串（`runtime/runs.py:203`），
persona 基座、nickname、各 section 逐轮选择；25 个 section 虽有
`STABILITY_TIERS = ("stable","context","volatile")` 三层排序
（`runtime/prompt.py`），但**没有任何 cache_control 标记**——全仓库搜
`cache_control` 只命中检索 trace 的 `ephemeral`，与 provider 缓存无关。
外部证据：前缀一改后面全线失效（DeepSeek 按前缀单元精确命中）；
AstrBot 官方文档甚至警告「每轮改 system_prompt 会让成本涨 7–20×」，
而它生态里最热的人格插件（self_learning，371★）正好踩这个坑。

**含义**：我们已经有 stability tier 这个正确的抽象，缺的是「把它变成字节不变量」
的执行层——会话级冻结 persona 基座、显式失效事件枚举、section 顺序在会话内不变。
这正是 Hermes 调研里 H1 提出的东西，本次外部证据把它从「值得学」升格为
「F1 真模型上线前必须做」。

**P0-2 · 工具结果的上下文成本**

现状：`max_tool_rounds = 3`（`runtime/runs.py:266`），工具结果直接进上下文，
有 10s 超时（`capability/tools.py:519`）与失败态写入数据库，但没有
「单工具结果超过 N token 就写盘只给预览」这一类机制。AstrBot 的实现是
单个工具结果超 **27,500** 估算 token 时写盘成溢出文件、只给 **7,000** token 预览，
连续重复同工具同参 3/4/5 次触发三级劝退，超 `max_agent_step`（默认 128）
时**拔掉全部工具**再跑最后一步强制收敛。
外部证据侧：tool-result clearing 是长工具链 agent 的主要 token 来源，
但前提是「结果可重取」。

**含义**：在我们把 `max_tool_rounds` 从 3 放大之前，需要先有
「工具结果预算 + 写盘预览 + 重复调用劝退」三件。否则放大轮数等于放大上下文爆炸。
我不建议照抄 128 这个数字——我们的 3 轮是有意的产品约束（伴侣不该长时间
不说话地跑工具），要放大的是**单轮内**的工具吞吐，不是轮数。

**P0-3 · 记忆的时间有效性**

现状：记忆是结构化断言 + FTS5 + 可选 sqlite-vec，Reflection 带 evidence。
外部证据：图记忆相对管线的增量只有约 2%，但**时间**是真的（Zep +18.5% 集中在
跨会话时间推理）。AstrBot 侧最成熟的记忆插件（livingmemory 2.8.x）已经做到
「归档/衰减/访问强化」的生命周期，并明确把「重要记录保留原文以便核验和重新总结」
当作功能。

**含义**：不是加图数据库，是给断言补「何时为真 / 被什么推翻」的时间轴，
并让检索能按时间窗过滤。这与我们既有的 continuity 层同源，属于增强不是重构。

### 3.2 借题清单（每条一个未来切片，按优先序）

#### B1 · Provider/配置面的 schema 化（优先级最高）

**学什么**：AstrBot 的 `_conf_schema.json` → 递归渲染表单那一套，
但只借**形态与字段语义**（type/description/hint/default/options/secret/
条件显示/恢复默认），不借「插件运行时」。

**为什么我们真的需要**：现在新增一个 Provider 变量要改三处——
Python 侧解析（`sora.config`）、Rust 侧 `PROVIDER_ENV_ALLOWLIST`
（44 项常量，`shell/src-tauri/src/core_process.rs:17`）、Vue 侧手写表单
（`ProviderConfig.vue` 里 6 个 key 的手工 `set(...)` 与 `fill(...)` 成对；
`SettingsPanel.vue` 1465 行）。三处漂移过一次就是 bug（该文件注释里记着
`SORA_OMNI_REALTIME_*` 曾经「同一份文件、按启动路径行为不同」的事故）。

**实现位置**：一份声明（Python 侧 dataclass 或 JSON）同时导出
「env key 白名单 / 是否密钥 / 默认值 / 表单控件 / 分组顺序」，
Rust 与 Vue 都从它消费；密钥字段继续走 DPAPI，**不学 AstrBot 的「只遮罩」**。

**不搬**：条件显示的任意表达式、`_special` 的跨面板选择器（我们没有多 Provider
面板）、schema diff 自动删键（我们的配置面是白名单注入，多余键直接不注入更安全）。

**验收样式**：删除 Rust 侧手写白名单常量后编译仍过；新增一个 Provider 变量的
改动只出现在一处声明里，且有测试断言三个消费面同源。

#### B2 · 工具结果预算（P0-2 的落地形态）

**学什么**：单工具结果超阈值写盘 + 只给预览；重复同工具同参的劝退；
超预算时「拔工具强制收敛」而不是「继续跑」。

**为什么**：这是我们放大 agentic 能力前的必要条件，且完全离线可做、可测。

**不搬**：128 步的默认上限（产品语义不同）、三级劝退的具体阈值
（应由我们的 budget 维度推导，不是抄数字）。

#### B3 · 观察点而非改写权（钩子的正确裁剪）

**学什么**：AstrBot 的钩子里，**只读观察**那一半（`on_agent_begin/done`、
`on_using_llm_tool`/`on_llm_tool_respond`、`after_message_sent`）
对我们有价值：它们是审计与诊断的天然插入点，我们现在靠散落的
run_id + 事件写库。**不借**改写那一半（改 `system_prompt`、改输出链），
因为那正好是打掉缓存不变量与人格稳定性的东西。

**实现位置**：如果需要，做成 `ProducerSpec` 同族的**只读订阅**，
handler 只能返回数据（观测记录），不能返回修改后的消息。

**验收样式**：类型上无法返回修改后的 payload（不是靠约定）。

#### B4 · 内容包 manifest 的边界（ADR 已有，实现为零）

**现状**：`companion-architecture-v2.md:444-446` 定义了内容包 manifest 的
字段要求（ID、API 版本、运行平台、入口、能力、资源哈希、所需权限），
但全仓库 grep 内容包 / content_pack / pack_manifest 在代码里是 **0 命中**
（只有 docs 提到）。而技能系统已经用「文件即事实源」的方式落地了
（`<数据根>/skills/<id>/SKILL.md`，删目录即失活，无需数据库行）。

**借什么**：AstrBot 市场规范里「**安装时必须校验身份、校验失败必须安装失败**」
这条纪律，以及 `$meta.schema_version` + `plugin_id` 的全局身份概念——
但我们的对象是**数据包**（人格包/主题包/音色包），不是程序。

**实现位置**：内容包 manifest 的解析 + 资源哈希校验 + 「只读挂载到技能/人格目录」
的最小实现，且**任何路径下都不 import 包内 Python**。

**不搬**：市场、分发、评分、更新检测——产品规格明写一期不做插件市场
（`desktop-companion-revival.md:218`）。

#### B5 · 「IM 作为审批面」的观察（观察项，不立项）

AstrBot 生态里 hapi_connector（188★）把 QQ/微信变成操控 Claude Code 的
审批 UI，含「快捷审批」按钮。我们已经有了 `PendingApproval` 与
`requires_approval` 门，批准动作目前只在桌面壳里发生。这条**先只记录**：
如果将来网关渠道（目前只有 QQ 官方机器人）要支持「在聊天里批准工具调用」，
最小形状是「把 approval 渲染成一条带按钮的消息，回复即批准」，而拒绝的默认
必须仍然是拒绝（fail-closed）。触发条件：真实用户提出「在外面也想批准」。

### 3.3 我们已经做对、不需要动的

- **编译期注册表**（`ToolRegistry` / `FaceRegistry` / `CapabilityCatalog` /
  `ProducerRegistry` / 18 个 IPC 域 `HANDLERS`）：AstrBot 的动态注册换来的是
  生态规模，我们换的是**可审计与冻结打包**，两边目标不同，不适合互换。
- **零 Provider 默认**：比 Apple 的「on-device + PCC」分工更严格的一侧；
  外部证据（端侧只适合前置剪裁）反而支持我们「默认不连接任何 Provider」。
- **演进式预算与审批**（`ActivityBudgetStore` 三维独立记账、`unknown` 态保持
  reservation、`AuthorityStamp` + `StepCoordinator`）：比「跨系统 exactly-once」
  的常见错误假设更保守，方向正确。
- **渐进披露技能**：`skills.index` 只列 ≤8 行、正文按需 `skill_view` 读取，
  与 memory files / progressive disclosure 属于同一条被验证的路。
- **零 LLM 的有界历史视图**（`history_view.py`，2000 token 上限 + 压缩标记）：
  属于 compaction 三件套里最保守的一件，代价可控。

---

## 4. 明确不采纳（「不学」清单，附理由）

| 项 | 为什么不 |
|---|---|
| **开放插件运行时 / 任意代码热加载** | ADR §6.3 明文禁止（`companion-architecture-v2.md:442`）；AstrBot 的同类设计直接长出 CVE-2025-55449、CVE-2026-6117、GHSA-4M32-CJV7-F425。我们是本地优先的桌面产品，用户的记忆与情绪数据都在这个进程里，插件作者不该拿到它。 |
| **允许第三方页面（views/iframe）** | 我们没有「插件后台」这个需求；引入它等于在自己的壳里开一个第三方 UI 面，还要额外做 token 隔离。收益不抵风险。 |
| **命令命名空间与优先级争抢** | priority + `command_conflicts` + `alter_cmd` 是生态妥协的产物；我们是单用户显式命令（178 个 `CommandType` 静态枚举），没有争抢场景。 |
| **「改 system_prompt」式人格注入** | 打掉 prompt 缓存前缀（成本 7–20×）且让人格不可审计。我们的人格走 `PersonaSlots` + `DEFAULT_PERSONA_PROFILE_REGISTRY`，改人格是改注册表不是改字符串。 |
| **插件依赖装进全局 site-packages** | 冻结运行时（ADR-09）+ 构建时 extras 是既定纪律；现场 pip 会让「能跑」变成「在那台机器上能跑」。 |
| **把 `secret: true` 当加密** | 只遮罩 UI，明文写入磁盘。我们的密钥走 DPAPI 当前用户加密，这一条我们更好，不要退。 |
| **以图数据库替换结构化断言记忆** | Mem0 自报图变体仅 +2%；收益在抽取-合并-检索管线。我们该补的是时间有效性，不是存储形态。 |
| **并行写入的 swarm / 会写记忆的子 agent** | Cognition 十个月后仍认为并行写入未规模化；写者必须单线程。伴侣的记忆一旦被并发写坏，代价是产品级的。 |
| **研究型 fan-out 作为默认** | +90.2% 的代价是约 15× token，买的是算力。默认必须单线程；只读 fan-out 只在明确的「查资料」场景、且用户可见成本的前提下才考虑。 |
| **端侧模型承担主推理** | 窗口、内存、工具调用可靠性都弱于云端，适合前置剪裁（分类、抽取）。`offline-v1` 保持「零 Provider 可运行」的最小能力定位，不承诺主推理。 |
| **MCP 早期会话式形态** | 2026-07-28 已删会话与握手。将来接 X3 时按无状态 + `server/discover` + MRTR 那一版做，避免为过渡形态写两遍。 |
| **128 步的工具循环上限** | 产品语义不同：伴侣不该长时间不说话地跑工具。要放大的是单轮内吞吐，不是轮数。 |

---

## 5. 建议的下一步（仅提议，未开工）

1. **B1（配置面 schema 化）**——收益最直接、风险最低、完全离线可测，
   同时消灭「三处漂移」这一类 bug。
2. **P0-1（prompt 缓存不变量）**——与 Hermes 调研的 H1 合并立项，
   在 F1 真模型前完成；验收是「同会话 N 轮 SP 字节哈希稳定」。
3. **B2（工具结果预算）**——在放大 `max_tool_rounds` 之前做。
4. **P0-3（记忆时间有效性）**——与既有 continuity 增强合并，不新增存储形态。
5. **B4（内容包 manifest）**——把 ADR 已有的边界变成代码，最小实现即可。

---

## 6. 验证与边界（诚实清单）

**已核对（本项目侧，逐个读过源码或文档）**：
`runtime/runs.py` 的 `assemble_system_prompt`（:203）与
`max_tool_rounds=3`（:266）；`runtime/prompt.py` 的 `STABILITY_TIERS`
与 25 条 `DEFAULT_PROMPT_ASSEMBLY`；`runtime/history_view.py` 的
2000 token 有界视图；`capability/tools.py` 的 `ToolRuntime` /
`PendingApproval` / 10s 超时（:519）；`ports/model.py` 的
`ModelRequestLimits` / `ModelAdapterCapabilities`；
`application/activity_budget.py` 的三维预算与 `unknown` 态；
`protocol/messages.py` 的 178 个 `CommandType` / 79 个 `EventType`；
`shell/src-tauri/src/core_process.rs` 的 `PROVIDER_ENV_ALLOWLIST`
（44 项，:17）；`shell/src/components/ProviderConfig.vue` 的手写字段对；
ADR §6.3（`companion-architecture-v2.md:442-446`）与产品规格
「不以插件市场为前置」（`desktop-companion-revival.md:218`）；
全仓库 `cache_control` 仅命中检索 trace 的 `ephemeral`（**无 provider 缓存标记**）；
全仓库代码搜 内容包 / content_pack / pack_manifest **0 命中**。

**未验证（明确标注）**：
- Anthropic `engineering/*` 与 `platform.claude.com` 的 prompt-caching /
  context-editing 页因区域限制未取到一手内容，相关结论经 Cookbook 与
  Simon Willison 的转述交叉核对。
- LangGraph durable execution、Restate 的语义抓取失败/超时，未验证。
- 「code execution as tool」的一手工程文档未取到，标观望。
- AstrBot 插件市场是否有代码审计/签名机制：未见证据（只证实 zip ≤16 MB
  与 metadata 格式校验），标未验证。
- AstrBot 的 `StageOrder` 精确阶段顺序未逐项核对（只断言「唤醒判定先于
  插件分派」，其余按聚合文档表述）。
- AstrBot 具体插件版本号/star 数取自主子报告的市场记录快照，与仓库
  `metadata.yaml` 存在漂移（已知现象，见 §2.2）。
- 我们这边对「prompt 缓存命中率」没有任何实测数据——本文只说「缺不变量」，
  不声称「当前成本是多少」。F1 真模型上线时须实测。

**本文没有做的**：没有改任何代码；没有跑测试；没有做产品验收；
没有把任何借题变成 ADR 或路线图条目。
