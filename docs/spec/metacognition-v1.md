---
feature: metacognition
status: detailed-design
updated: 2026-09-16
---

# 元认知、不确定性与自我校准 v1

## 1. 目标

元认知不是让早空不断说“我可能错了”，而是让系统知道：

- 当前结论基于什么。
- 哪一环可能出错。
- 过去在同类判断上的表现。
- 什么时候应回答、询问、验证、等待或拒绝判断。
- 一个模型的自报信心是否值得相信。

## 2. 不确定性的类型

```text
evidence_uncertainty      证据缺失、质量低或冲突
identity_uncertainty      不确定实体是谁
temporal_uncertainty      不确定事件时间和顺序
interpretation_uncertainty 不确定事件意味着什么
model_uncertainty         模型输出不稳定或能力不足
action_uncertainty        不确定行为结果
state_uncertainty         当前状态可能已过期
```

这些不能压成一个通用 confidence。

## 3. ConfidenceClaim

```text
claim_id
claim_type
target_ref
probability_band
evidence_quality
source_reliability
model_profile
task_family
alternative_hypotheses
known_unknowns
calibration_profile_id
created_at
expires_at
```

`probability_band` 首版使用：

```text
very_low / low / medium / high / very_high
```

内部可保存数值用于校准，但不向用户伪装精确概率。

## 4. CalibrationProfile

按模型、版本、任务和输出类型分别维护：

```text
profile_id
provider
model
task_family
sample_count
accuracy
abstention_accuracy
calibration_error
overconfidence_rate
underconfidence_rate
last_evaluated_at
```

任务族示例：

- 事实抽取。
- 情绪/意图推断。
- 实体消歧。
- 时间推理。
- 工具参数生成。
- 关系事件解释。

聊天能力强不代表用户情绪推断也可靠。

## 5. EpistemicState

每个重要命题可处于：

```text
known
supported
plausible
ambiguous
disputed
unknown
unknowable_with_current_access
```

`unknown` 是正式状态，不强迫模型生成一个答案。

## 6. 决策策略

根据风险与不确定性选择：

```text
answer_directly
answer_with_qualification
retrieve_more
ask_clarifying_question
use_tool_to_verify
wait_for_event
present_alternatives
abstain
```

门槛按任务风险区分：

- 普通闲聊允许低风险主观表达。
- 用户事实写入需要较高来源质量。
- 关系负面判断需要替代解释搜索。
- 高风险工具参数需要验证和确认。
- 安全、医疗、法律等信息不能仅靠角色直觉。

## 7. 多样本与交叉验证

不是所有任务都需要多模型。以下情况可使用：

- 同一模型不同采样，检查结构化结果稳定性。
- 规则/数据库验证模型输出。
- 轻量模型抽取，强模型复核冲突。
- Tool 结果验证计划。

多次模型输出不是独立证据；它们只反映模型稳定性。

## 8. ErrorMemory

记录可学习的认知错误：

```text
error_id
task_family
decision_or_claim_id
error_kind
detected_by
expected
actual
root_cause
affected_state
correction_ids
lessons
```

错误类型：

```text
missed_evidence
wrong_entity
stale_state
overgeneralization
source_confusion
false_causality
overconfidence
unnecessary_abstention
```

错误记忆用于调整校准和策略，不用于形成“我什么都做不好”的人格信念。

## 9. SelfCheck

高影响输出提交前检查：

```text
Does every factual claim have a source?
Is any inference phrased as fact?
Is the information current?
Are contradictory memories omitted?
Is the entity resolved?
Did the user ask for advice or only listening?
Does the proposed action match granted permission?
```

检查结果是结构化 guard，不要求模型写长篇自我批评。

## 10. 元认知表达

语言映射：

- high：自然陈述。
- medium：使用“我记得/我理解是”。
- low：说明不确定并提出核实方式。
- disputed：展示主要版本，不悄悄任选一个。
- unknown：直接承认不知道。

不在每句话附置信声明。只在影响理解或行动时表达。

## 11. 与其他模块

- Memory 提供证据、冲突和来源，不拥有校准。
- UserModel 生成临时假设和 owner proposal；Metacognition 为这些 proposal
  或已存在的 owner state 提供置信评估，不保存第二份用户假设。
- Appraisal 提交解释，Metacognition 可要求替代解释或更多证据。
- Decision 根据风险和 epistemic state 选择询问或行动。
- Reflection 根据错误结果更新 CalibrationProfile。

## 12. API

```text
assess_claim(claim, evidence, task_family)
get_calibration(model, task_family)
select_epistemic_action(claim, risk)
run_self_check(output_plan)
record_outcome(claim, actual)
record_error(error)
explain_uncertainty(claim_id)
```

## 13. 失败模式

- 直接相信模型自报的 90%。
- 多次采样一致就视为事实。
- 所有低置信都问用户。
- 一次错误让所有任务整体降置信。
- 通过模糊措辞掩盖缺乏证据。
- 为保持角色“有主见”而拒绝承认未知。

## 14. 首版

- 七类 uncertainty。
- task-family CalibrationProfile。
- EpistemicState。
- 风险分级询问/验证/拒答。
- ErrorMemory 和高影响 SelfCheck。

## 15. 验收

- 模型对同一错误实体很自信时，实体冲突仍阻止写入。
- 关系负面解释证据不足时先寻找替代解释。
- 用户纠正后，该任务族的相关错误被记录并影响后续决策。
- 普通闲聊不会因元认知系统变成每句都免责声明。
- 模型切换后重新建立校准，不继承旧模型准确率。
