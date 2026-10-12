# Hermes 借鉴设计：从 hermes-agent 0.20.0 提炼的优化清单（2026-10-12）

状态：**采纳中（第二波）**。来源：`C:\Users\饶策\Desktop\Hermes-Agent专题`
24 篇精讲的对照分析。

## ⚠️ 立项修正（第二波开工时发现）

仓库**已有第一波 Hermes 采纳**（10-10/10-11）：`hermes-borrowing-
survey-20261010.md`、`hermes-inspired-tool-registry-20261010.md`（§6.1
工具注册表 + SP 稳定前缀四不变量）、`sp-stable-prefix-invariants-
20261011.md`（H1 验收：base 纯函数、跨轮字节稳定 10 测试、失效事件
枚举 nickname/offline、工具 schema 字节稳定）。本清单与其重叠部分的
处置：

- **H1 base 层：已覆盖**（第一波，且论证了 Sora 不需要 Hermes 式会话
  级冻结——base 是纯函数，逐轮重算即失效，无陈旧风险）。
- **H1 items 层：本波增量**——context items 无稳定性分层，检索事实
  排最前会把「base+稳定项」的共同前缀打断。第二波加 `stability` tier
  （stable|context|volatile，默认 volatile 逼显式声明），registry 排序
  键改 `(stability, order)`，五个 revision-bound/persona 形块前移。
- **H2：不需要**——Sora 无 Hermes 的「注入贴历史」形状（围栏是入站
  清洗非出站注入，入库即纯净），api_content 双列无收益；冻结纪律已被
  既有 revision 绑定（critical baseline / memory_revision）覆盖。
- **H9：机制已落**（`build(window_tokens)` min 钳制 + None 直通）；
  模型面窗口元数据是开放项（FaceSpec 无窗口字段，不虚构数值）。

## 0. 一句话结论

对 Sora 价值最大的主线是**「让每轮重组的 prompt 变成可缓存的稳定前缀」**
（H1/H2/H5）——伴侣是日均高频长会话产品，大前缀命中 provider 缓存后
成本与首字延迟降一个量级；其次是**给无限增长的对话史一个有界原始窗口**
（H3，与 Sora 已有的记忆系统天然分工：压缩管原始窗口，记忆管长期事实）。
其余为规则级加固，随对应子系统迭代顺手带入。

## 1. 高优先级（三条主线，各自成片）

### H1 Prompt 缓存四不变量 + 贡献者按稳定性分层

- **Hermes**：SP 分 stable/context/volatile 三层，按「变化概率递增」
  排序后做会话级缓存；缓存命中要求四个前缀不变量——SP 字节稳定、
  工具 schema 及顺序稳定、历史逐字节可重放（DB 存 clean `content` 与
  exact `api_content` 两份，注入只贴 API 副本）、工具调用 ID 确定。
- **Sora 现状**：prompt 贡献者注册表每轮按 priority+section 重组
  （`runtime/prompt.py`），无缓存不变量；历史单份存储。
- **Sora 化设计**：贡献者 spec 增 `stability: stable|context|volatile`
  元数据（现有 spec 已有 priority/section，加一个字段）；装配时
  stable 段（persona/围栏/关系阶段措辞）排前、volatile 段（检索事实/
  生活状态行）排后；`messages` 加 `api_content` 列（0044），注入
  （critical baseline/记忆围栏）只贴 API 副本，持久化 content 保持
  纯净——这同时解决 Sora 已有的 H3 围栏注入痕迹问题。
- **验收**：同一会话连续两轮，stable 前缀字节相同（测试断言拼接结果
  前缀相等）；api_content 与 content 的差只含注入块。
- **不做**：会话级缓存对象本身——Sora 每轮独立调 API，稳定前缀天然
  让 provider 侧 prompt caching 生效（GLM/OpenAI 兼容网关均支持），
  不需要进程内缓存层。

### H2 记忆注入用冻结快照 + 显式失效点

- **Hermes**：内置记忆在会话开始生成 SP 快照，会话中 memory 写入只改
  live 状态与磁盘，绝不原地改已缓存 SP；只有压缩/恢复等边界事件显式
  重建。
- **Sora 化设计**：Sora 的认知提交已带 `memory_revision`——把
  「本轮学到的下一轮生效」变成显式约定：贡献者中标记 `stable` 的记忆
  块（critical baseline）按 revision 快照，检索事实（volatile）照常
  每轮更新。**Sora 已有此形状的一半**（baseline 绑定 revision），补的
  是「会话内不重渲染」的纪律与测试。
- **验收**：一次会话内多轮，baseline 块字节稳定（除非 revision 变）。

### H3 五阶段上下文压缩：便宜阶段先行 + 头尾保护 + 反抖

- **Hermes**：剪旧工具结果（零 LLM）→ 头保护（首几轮，情感连续性
  来源）→ 尾保护（最近 ~20K）→ 中段 LLM 摘要 → 增量更新旧摘要；
  连续无收益压缩进 cooldown；摘要失败绝不退化为静态丢数据；压缩后
  清理孤儿 tool_call/result 保证 API 配对。
- **Sora 现状**：无压缩。长期陪伴下原始对话+工具结果只增不减。
- **Sora 化设计**：挂在 runs.py 的 history 读取处（发送给模型前的
  视图层压缩，**不改库**——SQLite 是事实库，原始行永不丢）；阶段一
  （剪旧工具结果）零成本先行；阶段四的摘要模型走能力面
  `resolve_face` 复用聊天网关；压缩产物进 `context_items` 预算竞争
  （`kind=context_summary`，priority 介于 baseline 与检索事实之间）。
  头保护对 Sora 有额外意义：**初次见面/关系里程碑轮次**（首条消息、
  阶段迁移回合）永久保留。
- **验收**：超长会话（测试注入 200 轮）首轮 token 有界；头两轮
  完整在场；压缩摘要作为 context item 可追溯。

### H5 技能系统：渐进式披露 + 单一学习入口

- **Hermes**：SP 只放技能索引（名称/描述），正文经显式读取按需注入；
  `/learn` 让模型当作者采集素材落盘，受目录白名单约束。
- **Sora 现状：技能系统未做**（capability/skills.py 有壳）。
- **Sora 化设计**：技能 = 她的「日常流程」——晨间简报、睡前总结、
  周末回顾。文件放 `<数据根>/skills/<id>/SKILL.md`（数据不是代码，
  符合 ADR「内容包与代码插件分开」）；prompt 贡献者加 `skills.index`
  段（只放名称+一行描述，吃 section 预算）；正文经工具面
  `skill_view` 按需读取；学习入口 = 用户说「记住这个流程」→ 她经
  现有工具面写盘（走工具批准门）。「她学会了你的日常」直接落
  M4 的 CapabilityRegistry/Skill trial 验收口径。
- **验收**：技能索引在场且预算有界；正文不自动注入；`skill_view`
  出工具批准；用户删除技能文件即失活。

## 2. 中优先级（规则级加固，随子系统迭代带入）

| # | 借鉴点 | Sora 落点 | 时机 |
|---|---|---|---|
| H4 | 流式清洗状态机 + 输出回扫（防模型复述注入围栏污染 UI/历史） | runs.py 流式路径加 StreamingScrubber；持久化前回扫（现有 sanitize_injected_fences 是静态版，补流式分片态） | 下一语音/UI 片 |
| H6 | 预算触顶=正常终止：降级交付（体面收尾）+ 无人值守场景计失败信号接熔断 | runs.py 触顶分支（现在直接拒/静默）；生产者注册表加连续失败计数 | 下一预算片 |
| H7 | 读侧可观测：报表出 SQLite、估算口径全链路一致、关联 ID、崩溃哨兵 | 事实表加 turn 关联列；启动读上次心跳哨兵区分「正常退出 vs 被杀」 | M5 前 |
| H8 | 证据粒度禁止向上聚合（跑 3 个用例≠测试全绿）+ 账本有界（TTL/条数上限） | 认知提交断言层加范围校验；assertions 表加上限 | 下一记忆片 |
| H9 | 注册表自报上限在聚合处钳制（min(registry, default)）+ 预算按模型窗口比例缩放 | prompt 贡献者聚合处；模型面窗口参数化 | H1 顺手 |
| H10 | 触发输入注入扫描（自主触发拼入外部内容先过防注入门）+ at-most-once 调度 | 生产者触发的用户文本化输入先过 sanitize；心跳指针先行 | 下一自主片 |
| H12 | 日志基础设施级擦洗（handler 层 formatter，任何 log 自动过）+ 关联 ID | logging 配置层；用户分享日志排障不是泄漏面 | M5 前 |

## 3. 明确不搬（记录理由）

- 多平台 Gateway/adapter、排空门——Sora 是 loopback WS 单机。
- OTLP/OTel 监控面——SQLite 读侧聚合 + 本地日志够（H7 吸收其原则）。
- 跨进程文件锁全套——Sora 单进程，SQLite 事务即串行边界；只吸收
  「取消要么赢在提交前、要么等提交写完」的语义。
- Provider fallback 路由 / MCP / Delegation 编排——能力面注册表与
  工具注册表已覆盖 Sora 的需求形状。
- 平台计费体系/定价信任链——Sora 无订阅。
- Context Files 工作区概念——Sora 无工作区。

## 4. 建议切片顺序

1. **H1+H2+H9 合一片**（prompt 稳定前缀）：贡献者 stability 分层 +
   api_content 列 + 聚合钳制 + 冻结快照纪律——最大杠杆，一次做完
   互相咬合。
2. **H3**（上下文压缩）：依赖 H1 的 context item 形状。
3. **H5**（技能系统）：独立，可与 H3 并行。
4. H4/H6/H8/H10 随对应子系统片带入；H7/H12 在 M5 准备期做。
