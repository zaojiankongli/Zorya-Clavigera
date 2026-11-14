# AI 伴侣优化 backlog（2026-11-02）

把三份调研（`ai-companion-market-survey-20261102.md`、`starlit-survey-20261102.md`、
`new-architecture-and-astrbot-survey-20261031.md` 及其复核）的借题汇成一份
带状态的交付清单。状态以源码与切片文档为准，不以调研意愿为准。
每项实施仍走 ADR/切片流程；本表只导航，不替代路线图 `sora-overall-plan.md`。

## 记忆（「记忆足够优秀」）

| 借题 | 来源 | 状态 | 证据/切片 |
|---|---|---|---|
| 断言时间有效性（何时为真/被谁推翻） | Mem0/Zep 管线证据 | 已实现 | `p0-3-time-window-20261031.md`、`p0-3-supersede-visibility-20261031.md` |
| 提取加固 + 真实时间衰减（ACT-R） | Persisto Mate | 已实现 | `memory-strength-20261102.md`（0063 + MemoryStrengthRanker）；排序时钟抖动修复见 `memory-ranking-clock-20261103.md` |
| 主动回响（久未聊完的话题重提） | Replika | 已实现 | `memory-echo-producer-20261102.md`（7 测试，注册进运行时） |
| 矛盾自愈 + 修正链 | Soul-of-Waifu | 已实现 | 冲突自动替代（`store.py` upsert 的 contradicted/late_conflict 路径）+ 修正链可读（`explain` 的 `previous_versions`/`sources`，`memory.explain` IPC）；`test_memory_continuity.py` 固定冲突→替代→修正链全链 |
| 触发式世界书 + sticky/cooldown/delay | SillyTavern | 已实现 | `memory-trigger-channel-20261102.md`：最近 8 条对话关键词被动触发事实（窗口即 sticky、深度即 delay、每轮 2 条上限）；独立 cooldown 状态未引入 |
| 第一人称日记可见产物 | Replika/Soul-of-Waifu | 已实现 | `diary-reflection-material-20261102.md`：今天形成的权威 Reflection 进入散文素材与 record 页，provisional 排除（50 日记测试绿） |
| 学习式作息 + 睡眠巩固 | Persisto Mate/Gatebox | 已实现 | `learned-user-rhythm-20261102.md`：28 天交互时间戳学休息谷，谷里自主 tick 不开口、每日一次归纳巩固；关机不推进（47 测试绿） |
| 抽取扩容 + 经历生命周期 + 独立向量召回 + 归纳改写 | Persisto Mate / Soul-of-Waifu / Mem0 | 已实现 | `memory-system-upgrade-20261110.md`：六类新谓词与嵌套子句、约定与日程进入前瞻记忆（撤回计划时同事务取消对应意图）、普通对话形成并静置经历且摘要随回合增长、词面为空时向量按谓词收窄独立召回并补记加固计数、归纳写出事实本身；两轮 OCR 复审（含 41 个文件的补跑）共 40 条核验为真问题同片修复（承诺读面过滤、索引记账与旧代缓存、时间词与到期时刻、计划与撤回同值、关系帧顺序、诊断页空值兜底、开关显式假值）；62 条新用例，抽取门 capture 39/39、abstain 17/17 |

## 拟人（「功能足够拟人」）

| 借题 | 来源 | 状态 | 证据/切片 |
|---|---|---|---|
| 说话时头/身/视线/表情重音跟随语音 | SoulLink engine | 已实现 | P1 `soullink-engine-vendoring-20261102.md`；P2 `soullink-speech-performance-20261102.md`（真实浏览器 e2e 19+32 步） |
| 情绪事件投影（Idle/微动/手势） | SoulLink engine | 已实现 | P3 `soullink-idle-emotion-20261102.md`；Core 持有语义情绪，engine 只做非持久身体投影（node 行为检查 + 真实浏览器旅程 20 步） |
| 送出前复核：确定性重复检测 | Starlit | 已实现 | `initiative-repeat-interception-20261102.md`：compose 后、写入前与 72h 内 initiative 消息硬比对，拒绝不占额度（29 测试绿） |
| 送出前复核：模型按当前上下文重判 | Starlit | 已实现 | `initiative-rejudge-20261103.md`：compose 后问模型「合适吗」，只否决不改写，fail-open；离线零调用 |
| 情绪外化规则 + 三档「天气」UI | Starlit | 已实现 | `mood-weather-ui-20261102.md`：mood_weather 三档（晴/多云/雨），emotion.get 增 weather，生活卡片徽章；陈旧行安静（测试 + 旅程绿） |
| 额度按实际发送扣减 + 不规则多档节奏 | Starlit | 已实现 | `initiative-cadence-jitter-20261103.md`：冷却按 (日子, 触发, 当天第几句) 在 0.7–1.3 倍间确定地抖动；额度在 `insert_message` 成功后 +1，被重复拦截／复核否决的开口不占额度 |
| 手动在场状态作主动性乘数 | Starlit | 已实现 | `manual-user-presence-20261102.md`：UserPresenceStore（available/busy/away 持久化），自主 tick 对 busy/away 退让，生活卡片三档选择（51 测试 + 22 步旅程绿） |
| 约定跟进 followed_up 审计 | Starlit | 已实现 | `commitment-followup-20261102.md`：0064 迁移 followed_up_at，说出口才标记、跟进后停止提醒；承诺已在 prospective_intentions，confirmed 中间态无需求（24+39 测试绿） |
| 语音所有权（跨窗双播修复） | SoulLink 研究 §9 body lease | 已实现 | `speech-ownership-window-20261103.md`：原生 body primary 指向的可见窗口朗读，两窗都隐藏时没有声音 |

## 工程与配置（AstrBot 借题）

| 借题 | 状态 | 证据/切片 |
|---|---|---|
| Provider/配置面 schema 化（单源生成白名单+表单） | 已实现 | `b1-provider-env-schema-20261031.md` |
| 只读回合观察点 + 诊断窗 | 已实现 | `b3-turn-observation-20261031.md`、`b3-turn-diagnostics-window-20261031.md` |
| 内容包 manifest 边界 + 人格包消费者 | 已实现 | `b4-content-pack-manifest-20261031.md`、`b4-persona-pack-consumer-20261031.md`；运行时接线本会话收口（`test_persona_pack_runtime.py`） |
| prompt 缓存命中可观测 + 沉默可读 | 已实现 | `prompt-cache-and-silence-observability-20261031.md` |
| 工具结果预算 | 已实现 | `p0-2-tool-result-budget-20261031.md` |
| 入站模型加宽成消息链 | 已实现（文本 + 附件引用 + 字节上传 + 看图 + QQ 图片入站 + 桌面查看） | `inbound-message-chain-20261103.md`：`IncomingMessage.attachments`（上限 4、只带对象仓引用）、`POST /v1/assets`（8 MiB 上限、与消息同一道鉴权）；`vision-attachment-20261103.md`：`SORA_VISION_PROFILE` 看图档位，未配置时明说看不见；`vision-description-cache-20261103.md`：观察按内容哈希缓存，同一张图只描述一次；`qq-inbound-media-20261103.md`：QQ 事件里的图片取回并落仓（只允许 https + 全局可路由地址）；`desktop-image-viewer-20261103.md`：桌面按需查看图片，读口上限与上传口一致；读数侧 `utterance-modality-surface-20261103.md`，读口 `asset-get-20261103.md`。语音／文件入站与出站媒体未做 |
| 调度触发源扩展（at/cron） | 延后 | 同上 §4.2。核实：周期性 cadence 已有（temporal_rituals daily/weekly + due 计算）；时间点提醒已有（prospective.due_at）。ProducerSpec.schedule 只有 tick/manual，但当前无干净消费者：空闲谷巩固需逐 tick 判谷（已实现），ritual 候选缺 source 列（A1 边界）。加 schedule kind 而无消费者属过度设计，待具体需求出现再立项 |

## Super-agent 借题（2026-11-03，DeepSeek Harness）

| 借题 | 状态 | 证据/切片 |
|---|---|---|
| HealthBoard：连续 3 次失败才上报，健康不占空间 | 已实现 | `super-agent-borrowings-20261103.md`、`health-wiring-20261103.md`；五个部件全部接线，diag 只列非健康部件 |
| 少占注意力 / 只在必要时说话 / 按影响停止 | 已有 | 沉默纪律、冷却、重复拦截、健康不占空间共同构成 |
| record-only 主动模式（本会说什么） | 已实现 | `record-only-initiative-mode-20261103.md`：speak/record_only/off，只记录不发送 |
| 链式召回（Inline & Spill：完整记录在窗口外，按引用逐跳展开） | 已实现 | `memory-expand-tool-20261104.md`：`memory_expand` 工具，query 发现 + fact_id 逐跳修正链，提示词零新增字节 |
| 显式副作用 outbox + 退避重试 | 已实现 | `index-outbox-backoff-20261103.md`：嵌入失败按 30s→1h 退避，attempts/last_error 成为读数；消息投递仍靠快照重读 |
| 事件摄入 Trigger 引擎 / Router-Worker 全量搬入 | 不采纳 | 候选去重与 allowlist 已覆盖；单机单用户无需会话目录隔离 |

## 明确不做（调研已判）

插件运行时/任意代码热加载、第三方 iframe 页面、改 system_prompt 式人格注入、
图数据库替换结构化断言、并行写入子 agent、字符哈希向量作主检索、
无保留策略的记忆表、SQLite 之外的情绪状态文件、自主浏览外部分享、
多角色群聊经济、讨债式情绪升级、抽卡/经验值付费游戏化。
理由见各调研「明确不借/应当拒绝」节。

## 审查与纪律

- 代码审查用阿里 open-code-review（`ocr`），`--concurrency 8`；provider 走本机
  magpie 网关。首轮审工作区 31 文件得 26 条发现，处置记录
  `ocr-review-triage-20261102.md`（已完成：26 条全部核验为真并修复，无误报）。
  纪律：只改核验为真的问题，误报原样保留并附代码证据。
- 桌面 AGENTS.md 规则已并入项目根 AGENTS.md 顶部；每个新开发步骤先读它。

## 本轮收口状态（2026-11-02 夜，resume 后）

已验证绿态：
- 记忆强度：121 检索测试 + C1 评测 678 用例 + 热路径计划门全绿。
- 主动回响：7 测试 + 运行时注册 + CoreContext 契约绿。
- 人格包运行时接线：3 条真实装配测试绿。
- SoulLink P1+P2+P3：contract/adapter 测试 + 真实浏览器 e2e（19+32+20 步）+
  壳构建/lint 绿；P3 切片文档 `soullink-idle-emotion-20261102.md`。
- 审查处置：26 条发现全部修复（`ocr-review-triage-20261102.md`），含窗口下推
  回归测试、沉默时间戳节流、field 码正则门禁加强、人格包转换失败进 diag。
- 全量 pytest 暴露的 4 个既有红已修复（迁移尾部的固定、KNOWN_SAFE 位点漂移、
  MRR 固定值随强度衰减更新、交接文档迁移计数）。

同日续做（第二轮）：日记可见产物（`diary-reflection-material-20261102.md`）、
送出前重复拦截（`initiative-repeat-interception-20261102.md`，比对止于最近
一条用户消息）、触发式记忆通道（`memory-trigger-channel-20261102.md`）、
学习式作息与空闲谷巩固（`learned-user-rhythm-20261102.md`）；矛盾自愈核实
为已实现。settings-form 旅程扩到 27 步（不可用包断言）。

同日续做（第三轮）：约定跟进闭环（`commitment-followup-20261102.md`，0064
迁移 followed_up_at）、情绪外化三档天气 UI（`mood-weather-ui-20261102.md`）、
手动在场乘数（`manual-user-presence-20261102.md`）。新版架构设计见
`docs/spec/companion-architecture-v3-proposal-20261102.md`（参考 AstrBot/
Starlit/SoulLink，含分层/状态所有权/记忆管线/主动性抑制链/演进缝/拒绝清单）。

剩余候选（2026-11-08 状态）：

- 表现层：原生 motion 冲突仲裁与 motion 清单声明化已收口
  （`native-motion-arbitration-20261111.md`、
  `motion-manifest-from-profile-20261107.md`）；Profile 自动生成属于
  SoulLink engine 的 generator，待使用面决定。
- QQ 通道：Core 已接入 SnowLuma / OneBot v11 反向 WebSocket，文本收发、
  图片入站、群 @ 过滤、主动开口、真 Core 进程门禁与富媒体出站都已验过
  （总览 `onebot-channel-overview-20261108.md`）。真实 QQ 账号端到端仍开放；
  语音段的存储与识别两路已接，视频/文件段只有存储路；`get_image` 已按本地
  发行包的 `mediaInfoSchema` 接入缓存键形状的补取，`base64://` 数据段的
  内联字节直接写入对象仓，语音缓存键经 `get_record` 转成 WAV 后交给 ASR；
  助手回复的媒体资产经网关回到 OneBot（P-415），失效链接重试已接通（P-416）。
- cron 触发经核实延后（周期性 cadence 已由 temporal_rituals 覆盖，
  ProducerSpec 加 schedule kind 当前无干净消费者）。

2026-11-03 本轮交付：健康看板五个部件全部接线（`health-wiring-20261103.md`）、
索引 outbox 退避与失败读数（`index-outbox-backoff-20261103.md`）、
开口冷却的多档节奏（`initiative-cadence-jitter-20261103.md`）、
话语台账读数 `modality`/`media_assets`（`utterance-modality-surface-20261103.md`）、
对象仓读口 `asset.get`（`asset-get-20261103.md`）、入站消息链加宽到
「文本 + 附件引用 + 字节上传」（`inbound-message-chain-20261103.md`）、
语音所有权（`speech-ownership-window-20261103.md`）。

2026-11-04 交付：watchdog 硬期限与 repeat dump 的并发写收口
（`watchdog-deadline-cancel-20261104.md`：两次全量以 0xC0000005 收场的
结构性竞态，cancel 先行串行化写者）、链式召回工具 `memory_expand`
（`memory-expand-tool-20261104.md`）。

2026-11-09/10 交付：SQL 切分器触发器体 CASE...END 嵌套计数
（`split-statements-nested-case-20261109.md`）、0020 四条触发器收回
统一切分器（`trigger-0020-single-source-20261109.md`）、附件下载门把
连接固定在已校验的地址上（`media-fetch-pinned-dns-20261109.md`，同时给
provider 端口补 trust_env=False——系统代理曾把本机假服务请求截走，
51 条用例超时的实证与恢复读数在切片里）。

验证：`cd core && uv run pytest -q` 全绿；表面账本门随新命令/事件同步
（命令 182/142/40、testid 306/213、EventType 增 `asset.state`）。