---
feature: perception-attention
status: detailed-design
updated: 2026-09-16
---

# 感知、注意与工作上下文 v1

## 1. 职责边界

感知层负责把输入变成有来源、范围、时效和可靠性的 Observation。
注意层负责决定此刻哪些内容获得有限处理资源。

它们不负责判断情绪、不直接形成长期记忆、不决定关系变化，也不生成主动消息。

## 2. 输入分级

| 输入 | 例子 | 初始可靠性 |
|---|---|---|
| Explicit | 用户文字、按钮、明确授权 | 对“用户这样表达/操作”高 |
| System | 时间、应用生命周期、空闲时长 | 对系统状态高 |
| Tool | 文件读取、浏览器结果、工具回执 | 依工具与校验 |
| Sensor | 麦克风、截图、前台应用 | 依权限、质量和有效期 |
| External | 网页、日历、第三方服务 | 依来源 |
| Inference | 模型对语气、意图、状态的判断 | 默认低到中 |
| Internal | 活动进度、目标冲突、记忆触发 | 对内部状态高 |

可靠性属于具体命题，不属于整个来源。例如截图可靠地显示像素，
却不可靠地证明用户的真实情绪。

## 3. Observation

```text
observation_id
source_kind
source_ref
captured_at
valid_from
valid_until
scope
raw_asset_ref?
structured_features
reliability_by_claim
privacy_scope
consent_id?
processing_version
status
```

原始感知和推断分开。视觉模型输出新的 Inference Observation，
并引用截图 Observation，不覆盖原内容。

## 4. Freshness

每类观察有不同有效期：

- 当前用户消息：当前 turn 高效。
- “用户正在输入”：数秒。
- 前台应用：短时线索。
- 空闲时长：采样时刻状态。
- 日历事件：事件时间范围。
- 明确偏好：交给 Memory 管理，不在感知层长期存活。

过期 Observation 仍可成为历史证据，但不能描述“现在”。

## 5. Attention Token

注意力不是模型 token，而是领域预算：

```text
attention_id
target_type
target_id
reason
priority
urgency
goal_relevance
novelty
social_relevance
threat_or_safety
expected_value
expires_at
inhibition_key
```

AttentionManager 将候选放入有限槽位：

```text
user_foreground
task_foreground
social_signal
internal_need
prospective_trigger
background_watch
```

每槽有数量和处理预算，避免几十条提醒、负面记忆或工具事件同时进入上下文。

## 6. 注意选择

硬优先级：

- 用户当前输入、停止和权限撤回。
- 安全与数据完整性。
- 已承诺且即将失效的事项。

软评分：

```text
priority =
  task_relevance
  + goal_relevance
  + urgency
  + novelty
  + social_relevance
  + expected_information_gain
  - interruption_cost
  - repetition
  - uncertainty_penalty
```

情绪只提供有限偏置。高唤醒或负面内容不能无限占据注意。

## 7. WorkingContext

```text
context_id
cycle_id
current_user_act
topic_stack
active_entities
active_goal_ids
open_questions
current_commitments
recent_turns
selected_observations
selected_memories
active_affect_causes
pending_operations
token_budget
revision
```

工作上下文分为：

- `mandatory`：身份、当前约定、用户当前请求、权限。
- `task`：完成当前任务所需内容。
- `social`：关系和情绪相关的少量内容。
- `optional`：有余量时加入的联想。

被选入上下文必须记录原因，便于区分“没感知到”与“感知到了但没注意”。

## 8. 话题栈

每个话题：

```text
topic_id
label
opened_by_event
parent_topic_id?
status
last_active_at
unresolved_questions
related_goal_ids
```

用户插入新问题时旧话题可以暂停，不自动结束。恢复时检查是否仍相关，
避免聊天突然拉回早已结束的支线。

## 9. 感知融合

同一命题的多个观察不直接平均：

1. 识别是否真的描述同一对象、时间和属性。
2. 保留各来源。
3. 根据来源能力计算支持/反对。
4. 生成暂时的 `PerceptualHypothesis`。
5. 不确定且重要时选择询问或进一步观察。

例如用户说“我没事”与语音低沉可以同时存在。
系统记录“明确表达没事”和“声音特征被模型判为低沉”，不能直接判定用户撒谎。

## 10. Habituation 与抑制

重复、没有变化的信号逐渐降低注意优先级：

- 相同空闲信号。
- 同一缓存错误。
- 未变化的活动状态。

以下不会因重复被静默：

- 用户当前输入。
- 权限撤回。
- 明确紧急提醒。
- 数据损坏和操作结果未知。

## 11. 隐私

- 未授权感知源不产生 Observation。
- 连续感知有可见状态、范围和停止入口。
- 原始截图/音频默认短期处理，保留需单独策略。
- 推断结果的保留时间不能默认长于来源。
- 用户可以查看“早空目前能感知什么”。

## 12. 降级

- 无系统 presence：只用会话行为判断是否适合打扰。
- 无视觉：不推断屏幕内容。
- 无 ASR：文字输入正常。
- 推断模型失败：保留原始观察，不补造结构化结果。

## 13. API

```text
observe(source_event) -> Observation[]
validate_freshness(observation, now)
propose_attention(snapshot) -> AttentionCandidate[]
select_attention(candidates, budget) -> AttentionSet
build_working_context(attention, memory_bundle, snapshot) -> WorkingContext
explain_selection(attention_id)
revoke_source(consent_id)
```

## 14. 失败模式

- 把前台应用类别当作用户意图。
- 旧截图在几小时后仍作为“现在”。
- 强烈情绪记忆挤掉当前用户问题。
- 多个弱推断互相引用后被误当事实。
- 注意系统总选择新奇内容，忽略稳定承诺。

## 15. 首版

- 用户消息、时间、空闲、工具结果和内部活动五种 source。
- Freshness、可靠性和 consent。
- 六个注意槽位。
- 话题栈、open questions 和 mandatory/task/social 上下文。
- 选择 trace。

## 16. 验收

- IDE 前台只能证明应用类别，不能直接触发“你压力很大”。
- 用户正在输入时普通主动候选被抑制。
- 两个冲突感知被保留为不确定，而不是任选一个。
- 已过期观察不会进入当前状态 prompt。
- 关闭屏幕感知后，旧任务和缓存不能继续产生视觉推断。

