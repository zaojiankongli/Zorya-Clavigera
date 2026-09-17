---
feature: conversation-context
status: detailed-design
updated: 2026-09-16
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
- 被打断后旧 TTS 和文本停止，未发送内容不落库为回复。
- 说“等会提醒”时能找到对应 intention；创建失败则不承诺。
- 切换到语音后仍延续同一话题和工具状态。
