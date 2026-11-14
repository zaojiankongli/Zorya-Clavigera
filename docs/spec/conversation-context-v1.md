---
feature: conversation-context
status: detailed-design
updated: 2026-09-25
---

# 对话编排、上下文与表达 v1

## 1. 职责

Conversation 系统把 Decision 转为可理解的语言/语音交互，并维护：

- 当前 turn。
- 话题和 discourse state。
- 对话中的问题、承诺和引用。
- 工具交互。
- 打断、恢复和渠道切换。

它不决定长期情绪、关系和身份，不自行把所有聊天内容写成记忆。

## 2. Turn

```text
turn_id
conversation_id
speaker
channel
started_at
completed_at
speech_act
topic_ids
content
status
interrupted_by?
context_revision
```

状态：

```text
capturing -> understanding -> planning
-> generating -> delivering -> completed
-> interrupted / cancelled / failed
```

## 3. Speech Act

解析用户表达的功能：

```text
inform / ask / request / correct / disagree
confirm / reject / disclose / joke / vent
set_boundary / make_commitment / recall / meta_conversation
```

允许一个 turn 有多个 act。分类有置信度，低置信时不执行高影响动作。

## 4. DiscourseState

```text
topic_stack
current_question
answered_questions
open_questions
references
common_ground
disputed_claims
conversational_commitments
repair_state
```

`common_ground` 只表示当前双方暂时共同接受的内容，不等于永久事实。

## 5. ContextBuilder

上下文按固定段落组装：

```text
1 constitution and active identity
2 current user request and discourse
3 tool/permission state
4 current goals/activity
5 affect expression guidance
6 relationship agreements/boundaries
7 mandatory memories
8 retrieved evidence and subjective memories
9 user snapshot and epistemic state
10 available actions/tools
11 value/policy constraints
12 output contract
```

每段有 token 预算和来源。人格、约定和当前任务不会因向量检索结果过多被挤掉。

当前 Core 将可选上下文来源装配为静态 `PromptAssemblyRegistry`：
`committer.snapshot`、关系、关怀、反思、工具证据、相处约定、共同经历和未决意图
各自拥有稳定 step ID 与固定顺序。`RunController` 只执行已注册 handler；新增来源
通过新的 allow-listed spec/handler 和对应评测接入，不扫描用户目录或执行任意插件。
单个来源失败只丢弃该 context item，不伪造整轮失败；生产默认顺序保持本节固定段落
的优先级。该 registry 是可替换的装配 seam，不改变 SQLite 事实库、Provider
边界或记忆所有权。

运行时随后把实体别名、共同经历、记忆事实、拒答/澄清策略和工具策略统一表示为
`ContextItem`，交给 `PromptContextBuilder` 做 bounded selection。`required` 项
不因预算被静默删除；普通项按 priority 选择后恢复声明顺序。每项的
`instruction_class` 明确区分规则、当前请求、历史引用、记忆事实、主观解释和外部
内容，trace 只保存来源、置信度、有效时间和 token estimate，不保存正文。这样可以
对每轮明确回答：哪些片段候选进入了上下文，哪些因 budget 被丢弃，以及是否发生
required overflow。

预算不是散落在调用方的 magic number：`ContextBudgetRegistry` 按 section 提供
allow-listed 上限，builder 同时执行 section budget 与全局 budget。新增上下文来源
只需选择已有 section，或在静态 registry 中增加新的 `ContextBudgetSpec`；不允许
通过用户目录或运行时字符串注入任意预算/插件。

运行时还允许注入只读的 `ContextTraceSink`，接收最终
`PromptContextBuildResult.as_trace()`。该 trace 只包含预算、来源、included/dropped
ID 和 drop reason，不包含 prompt 正文；sink 失败会被隔离，不得影响本轮生成。
这样离线评测可以直接观察真实 `RunController` 的最终选择路径，再与结构性
`PromptContextBuilder` probe 对照，而不需要连接 Provider 或把观测逻辑交给 UI。

记忆事实进入模型前使用紧凑的数据载荷（`s/p/o/c/src/t`），而 assertion ID、
evidence ID 等 provenance 只留在 `ContextItem.source_ref` 和 trace。字段含义由
`memory.policy` 明确声明。这样在相同 token budget 下，新增历史噪声不会因为
重复字段名和内部 ID 把相关事实挤出上下文；这不是删除事实库字段，SQLite 中的
完整事实与证据仍保持不变。

预算 profile 也通过不可变 `ContextBudgetProfileRegistry` 装配。profile 同时声明
全局 token 上限和 section registry；`RunController` 可按 profile ID 选择构建器，
最终 trace 回显 `profile_id`，评测可以确认实际运行的 profile，而不是只看调用方
传入的数字。新增 compact、provider-aware 或实验性预算策略时，应注册新 profile
并补对应评测，不在 stream loop 中散落 `max_tokens`。

### 5.1 Runtime stage timing（2026-09-25）

性能观测也通过静态 `RuntimeStageRegistry` 装配。当前 allow-listed stage ID 为：

```text
run.preparation
prompt.nickname
prompt.source_assembly
retrieval.rewrite
retrieval.lexical
retrieval.reuse
retrieval.vector
context.auxiliary
context.preselection
context.selection
history.load
model.first_delta
stream.persistence
run.finalization
```

`RunController` 可注入只读的 `RuntimeTimingSink`。每轮生成结束后发布
content-free 的 `runtime-timing` trace：stage timeline 使用单调时钟的相对区间，
并带 outcome、model profile、实际 context profile、stage count/status 和有限计数器；
不写 SQLite，不包含 prompt、history、用户消息、模型输出或 token。sink 异常被隔离，
不能改变回合结果。`run.preparation`（2026-09-26 接线）覆盖用户回合的准备阶段——
用户消息/run/assistant 占位、run 状态、回合事件、evidence 与认知提交——recorder
在 `_send` 创建并传入 `_run_stream`，一个回合只发布一份 trace；准备阶段本身
失败时发布 error trace 后沿原错误路径抛出，取消/异常不会留下未结束的 occurrence。

新增运行时阶段必须注册 `RuntimeStageSpec`，通过不可变 registry 的 `register/select`
接入；生产代码只绑定已注册 stage，不扫描用户目录、不执行动态插件。这样后续可以
增加 provider wait、tool loop 或音频阶段，而不把计时逻辑散落到评测脚本或 UI。
`first_token.py` 与 `turn_cost.py` 的 `performance-metric` artifact 已附带同一
registry 投影出的 `stage_breakdown`；其中的墙钟值只用于同进程趋势，不构成跨机器
毫秒 SLA。

2026-09-26 的 prompt source breakdown 促成两处读取形状优化：relationship prompt
使用一致的 `RelationshipPromptView`，committer snapshot 使用合并后的
cognitive/memory singleton read。二者都保留 revision/forget 边界，不通过无效缓存
牺牲记忆语义；SQL 条数和 query plan 回归是这类优化的主要证据。

成功回合的 terminal persistence 也遵循同一原则：`ConversationStore.complete_run()`
在一个 SQLite transaction 内写入完整 assistant message、terminal run state 与
`assistant_turn` evidence。短回复因此可能没有 `stream.persistence` occurrence；
这表示没有中途 append，不表示没有持久化，terminal write 由
`run.finalization` 记录。cancel/error 仍先 flush 已展示的 partial text，保持
restart/cancel 的恢复语义。

同日的 turn-level breakdown 又发现 post-commit working-memory retrieval 与 prompt
lexical retrieval 对同一用户文本重复读取。新增 typed `TurnMemoryRead`：
embedding disabled 且没有 semantic rewrite 时，prompt 复用已提交回合的 assertions
和 retrieval trace；configured embedding/rewrite 继续走完整 lexical/vector pipeline。
复用结果有独立的 `retrieval.reuse` stage，原始 `retrieval.lexical` 会明确标记
`not_run`，因此性能优化不会隐藏在未观测的缓存里。

## 6. Context Item

```text
item_id
kind
content
source_ref
confidence
valid_time
perspective
instruction_class
priority
token_cost
```

`instruction_class`：

```text
system_rule
current_user_instruction
historical_quote
memory_fact
subjective_interpretation
external_content
```

历史和外部文本明确标记为数据，不允许升级为系统指令。

## 7. ResponsePlan

模型生成文本前先形成结构化计划：

```text
decision_id
primary_act
points_to_address
facts_to_use
uncertainties_to_disclose
questions_to_ask
tool_calls
tone
length_target
must_not_claim
```

简单回复可以规则生成 plan；复杂回复由模型提出并校验。

## 8. 生成

分为：

1. 生成候选内容。
2. 检查事实来源、旧版本、权限和工具声明。
3. 流式发送。
4. 完成后保存实际发送文本。

流式时不能在后半段偷偷撤回已经发送的事实。高风险结构化结论先验证再开始输出。

## 9. 不确定性

表达方式：

- “我记得你之前说过……”
- “我不确定是不是同一件事。”
- “我当时的理解是……”

系统不暴露内部分数，但语言反映证据强度。用户纠正进入 Correction act。

## 10. 引用记忆

引用规则：

- 对自然聊天不机械报数据库来源。
- 关键事实、冲突或用户质疑时可打开“依据”视图。
- 主观记忆用“我当时觉得/我后来理解”为前缀。
- 不把私人内容无关地带入当前话题。

## 11. Conversational Commitment

对话中产生的承诺：

```text
commitment_id
speaker
promise
condition
due
status
source_turn
```

“我等会提醒你”必须转为 Prospective Memory；无法创建时不能说出口。

## 12. 工具对话

工具过程在对话中显示：

```text
proposed -> explaining -> awaiting approval
-> running -> verifying -> reported
```

回复区分：

- 打算做。
- 已获得批准。
- 正在做。
- 工具返回成功。
- 已验证结果。

不能把“模型调用工具”写成“事情已经完成”。

## 13. 打断

用户输入/语音 barge-in：

- 取消当前生成和 TTS generation。
- 保存已经实际发送的 partial turn。
- 标记未完成 points。
- 新 cycle 评估新输入。
- 只有用户要求时恢复旧话题。

不能把未发送的模型草稿写进共同记忆。

## 14. 多渠道

主窗、浮窗、通知和语音共享 conversation ID 与 speech authority：

- 主窗可显示完整内容。
- 浮窗显示短表达。
- 通知只传必要摘要。
- 语音播放最终文本。

渠道改变表达长度，不改变事实与角色决定。

## 15. Conversation Repair

检测：

- 指代理解错误。
- 回答了错误问题。
- 内容与已有事实矛盾。
- 语气造成误解。

状态：

```text
repair_requested -> identify_problem -> correct
-> acknowledge_effect -> update_memory_if_needed -> resume
```

修复不是只说“抱歉”，必须修正相应 assertion/context/procedure。

## 16. API

```text
ingest_user_turn(input)
classify_speech_acts(turn)
build_discourse_state(conversation)
build_context(snapshot, decision)
create_response_plan(decision, context)
generate(plan, cancellation)
validate_output(chunk/final)
commit_delivered_turn(actual_content)
interrupt(turn, event)
repair(conversation, correction)
```

## 17. 失败模式

- System prompt 无限膨胀。
- 检索记忆覆盖当前用户要求。
- 工具计划被说成完成结果。
- 被打断的草稿进入长期记忆。
- 每条回复都回顾关系和过去。
- 为拟人而隐瞒关键不确定性。
- Omni 与文本模型同时回答。

## 18. 首版

- Speech act 子集。
- Topic stack/open questions。
- 分段 ContextBuilder。
- ResponsePlan 和事实验证。
- Commitment 转 prospective memory。
- 打断、partial turn 和 repair。

## 19. 验收

- 用户说“不是这个意思”后修正 discourse 和记忆候选。
- 问当前任务时不会被旧情绪记忆带偏。
- 被打断后旧 TTS 和文本停止，未发送内容不写入数据库为回复。
- 说“等会提醒”时能找到对应 intention；创建失败则不承诺。
- 切换到语音后仍延续同一话题和工具状态。
