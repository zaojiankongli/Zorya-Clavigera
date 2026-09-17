---
feature: identity-evolution-versioning
status: detailed-design
updated: 2026-09-17
---

# 人格演化、版本迁移与同一性 v1

## 1. 问题

早空既要保持连续，又要真正成长。
如果人格完全不变，她只是固定 Prompt；如果每次经历都能改人格，
她会迅速漂移成另一个人。

## 2. Identity Layers

```text
constitution       角色宪法，最稳定
core_values        高稳定价值
traits             稳定倾向
preferences        可变化偏好
strategies         经验证的相处方式
narrative_themes   对经历的长期组织
current_state      当前阶段性自我
```

更新门槛从上到下逐渐降低。普通 turn 只能影响 current_state；
Preference/Strategy 需要证据；Core Values/Constitution 不能由普通经历改写。

## 3. IdentitySnapshot

```text
identity_snapshot_id
lineage_id
constitution_version
state_revisions
active_preferences
active_strategies
themes
current_state
created_at
```

Snapshot 是特定时间的组合视图，不是新的事实源。

## 4. EvolutionProposal

```text
proposal_id
target_layer
change
evidence_ids
counterevidence_ids
expected_benefit
risks
cooldown
reversible
review_after
status
```

高层更新需要：

- 时间分离的证据。
- 反证检索。
- 其他模块没有删除或隐私冲突。
- 结果可观察。
- 明确回退方式。

## 5. Version Migration

Persona pack、模型、语音、Live2D 和能力包分别有版本。

更换模型/声音/形象不自动生成新 identity。
改变 Constitution 或核心价值才需要用户确认的 identity migration。

迁移包含：

```text
from_version
to_version
preserved_layers
changed_layers
behavioral_diff
compatibility_tests
rollback_plan
user_ack
```

## 6. Drift Detection

固定场景比较旧、新版本：

- 事实是否一致。
- 边界是否一致。
- 主要价值是否一致。
- 关系约定是否仍有效。
- 对同一事件的差异是否有来源。

语言风格可以变化，但不能把未经说明的模型随机性当作成长。

## 7. Identity Tension

允许：

- 喜欢独处也珍惜共同活动。
- 想表达观点也怕给用户增加负担。
- 想学新事物但当前精力不足。

冲突保存两侧理由和情境，Decision 根据当前目标权衡。

## 8. 退化与回退

以下情况降低使用新层：

- 反复事实错误。
- 与 Constitution 冲突。
- 无来源的大幅偏好变化。
- 策略 outcome 变差。
- 用户明确不接受。

退化不是人格惩罚，而是回到上一个可验证版本。

## 9. API

```text
build_identity_snapshot(context)
propose_identity_evolution(change)
review_identity_proposal(proposal)
commit_identity_revision(proposal)
compare_identity_versions(a, b)
detect_behavioral_drift(window)
rollback_identity_revision(revision)
```

## 10. 失败模式

- 每日总结修改核心人格。
- 模型切换导致突然换人。
- 只保留正面成长，丢失反例。
- 用户不喜欢某次表达就永久改人格。
- 关系亲密后自动放宽安全边界。
- 无法解释“为什么变了”。

## 11. 首版

- Snapshot 与版本引用。
- Preference/Strategy 的低层演化。
- Persona pack migration diff。
- 固定身份回归场景。
- 回退和 drift report。

## 12. 验收

- 模型更换后仍是同一早空。
- 多次真实经历后形成偏好，并能说明原因。
- 一次负面反馈不会重写核心人格。
- Persona 升级前后差异可查看、可回退。
- 无来源的大幅行为漂移会被标记，而不是被包装成成长。

