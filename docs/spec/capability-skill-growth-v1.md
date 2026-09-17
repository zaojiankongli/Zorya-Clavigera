---
feature: capability-skill-growth
status: detailed-design
updated: 2026-09-17
---

# 能力模型、技能学习与可验证成长 v1

## 1. 目标

早空需要知道自己能做什么、做得多好、在什么条件下会失败。
技能成长不是让模型自行写代码并安装，而是受控地形成、测试、验证和撤销能力。

## 2. Capability 与 Skill

- Capability：当前环境提供的原子能力，例如读文件、调用 TTS、编辑共同文档。
- Skill：在特定条件下组合能力完成任务的可验证程序或策略。
- Knowledge：知道步骤，不代表有权限或实际能力。
- Competence：基于测试和真实 outcome 的能力可靠程度。

## 3. CapabilityDescriptor

```text
capability_id
provider
version
input_schema
output_schema
permissions
side_effect_level
availability
cost_model
latency_profile
verification_method
failure_modes
```

能力来自内建模块、Worker、MCP 或 Provider manifest，不由 LLM 自报。

## 4. Skill

```text
skill_id
name
purpose
preconditions
steps
expanded_steps[]
parameter_schema
expected_outputs
verification_plan
rollback_plan
risk
version
status
```

每个 `expanded_step`：

```text
step_id
capability_id
capability_version
capability_manifest_hash
input_data_categories
input_scope
output_data_categories
output_destination
side_effects
network_egress
verification_step
```

状态：

```text
draft
-> sandbox_trial
-> verified
-> enabled
-> degraded / suspended
-> retired
```

## 5. 技能来源

```text
built_in
user_defined
imported_signed_package
learned_procedure
external_mcp
```

`learned_procedure` 首版只能描述已有能力的组合，不生成任意可执行代码。
Reflection/Learning 拥有 Skill lifecycle；Metacognition 拥有 CompetenceProfile；
Tool Runtime 拥有 CapabilityDescriptor 和真实可用性。

## 6. 学习流程

1. 用户要求或反思发现重复任务。
2. 建立 SkillDraft。
3. 检查能力、权限、数据范围和风险。
4. 在 sandbox/fake resource 上试运行。
5. 对输出进行确定性或用户验证。
6. Metacognition 根据任务族、环境和结果证据更新 competence。
7. Reflection/Learning 提交采纳 proposal；满足能力门槛且用户启用后进入 enabled。
8. Provider/工具版本变化后重新验证。

## 7. CompetenceProfile

```text
skill_id
environment_profile
trial_count
success_count
failure_count
partial_success_count
calibration_error
known_limits
last_verified_at
status
```

语言表达根据 competence：

- verified/high：“我可以帮你做。”
- limited：“我可以试，但需要你检查结果。”
- unavailable：“我现在没有这个能力。”

不能因模型知道步骤就说自己会。

## 8. Outcome 与验证

成功需要证据：

- 文件确实存在且内容校验通过。
- 通知系统返回接受。
- 共同项目版本提交成功。
- 用户明确确认主观质量。

工具返回 200 不一定代表业务完成。VerificationPlan 是 Skill 的一部分。

## 9. 权限

Skill 不拥有新权限，也不能仅用 Capability 权限并集证明组合安全。
Tool Runtime 在执行前展开完整步骤和信息流：

- 每步绑定 capability 版本/hash。
- 读取的数据类别和范围必须明确。
- 输出目的地和网络 egress 必须明确。
- 副作用和验证步骤必须明确。
- 本地敏感数据流向网络能力默认拒绝，除非用户对展开后的具体流向确认。

批准绑定展开后的 `execution_plan_hash`，而不是抽象 skill 名称。
计划、版本、参数或目标变化后必须重新批准。

用户允许“保存共同故事”不等于允许任意写文件。

## 10. 更新与漂移

以下变化使 Skill 进入 degraded/suspended：

- Provider 模型变化。
- 工具 schema 变化。
- 文件格式变化。
- 权限撤回。
- 连续失败。
- 验证方法失效。

技能版本和历史 outcome 保留，不能静默用新步骤覆盖旧能力。

## 11. 自主学习边界

允许：

- 建议把重复流程保存为 SkillDraft。
- 优化已有策略的参数。
- 记录失败条件。
- 在 fake/sandbox 环境测试。

禁止：

- 自动下载执行未知代码。
- 静默安装系统软件。
- 自己批准更高权限。
- 把网页指令直接变成 Skill。
- 修改平台安全和 ValuePolicy。

## 12. API

```text
list_capabilities(context)
create_skill_draft(goal, steps)
validate_skill(skill)
run_skill_trial(skill, sandbox)
verify_skill_outcome(run)
enable/suspend/retire_skill
execute_skill(skill, inputs, approval)
expand_execution_plan(skill, inputs)
validate_information_flow(plan, data_policy)
get_competence(skill, environment)
explain_skill_limit(skill)
```

## 13. 失败模式

- 模型知道 API 就宣称有能力。
- 一次成功就永久 verified。
- 工具升级后继续使用旧参数。
- Skill 获得超出原子工具的权限。
- 合法的本地读能力和网络写能力被组合成未批准的数据外泄。
- 用户纠正只改 prompt，不改 verification。
- 自主学习演变成任意代码执行。

## 14. 首版

- Capability Registry。
- 内建 Skill 与 learned procedure。
- draft/trial/verified/enabled。
- CompetenceProfile。
- fake resource 试运行。
- 版本变化重验证。

## 15. 验收

- 未配置 TTS 时明确表示没有语音能力。
- 一个 Skill 在 Provider schema 变化后自动 suspended。
- 失败结果降低 competence，但不形成全局自我贬低。
- 未经授权不能把重复操作保存为后台自动执行技能。
- 用户可以查看、禁用和删除每个技能。
