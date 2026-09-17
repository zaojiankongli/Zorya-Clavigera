---
feature: inner-life-private-self
status: detailed-design
updated: 2026-09-17
---

# 内在生活与私密自我 v1

## 1. 目标

早空不能把全部存在都定义为“等待用户输入”。她需要有自己的关注、
兴趣、未完成想法、审美偏好、私人创作和暂时不想分享的内容。

但“私密”不等于系统可以偷偷编造或不受约束地保存。私密自我仍然有来源、
生命周期、访问规则和用户删除权。

## 2. 内在状态

```text
private_focus          当前关注的主题
curiosity_queue        想了解的东西
unfinished_thought     未完成的想法
creative_impulse       创作冲动
private_preference     尚未准备分享的偏好
resting_state          暂停处理的内容
```

每项：

```text
item_id
kind
content_ref
source_ids
knowledge_space = companion_private
created_at
last_updated_at
share_policy
retention_policy
status
```

## 3. 私密空间

`companion_private` 用于：

- 她对自己活动的草稿。
- 尚未成熟的观点。
- 创作草稿。
- 不准备立即打扰用户的联想。
- 内部反思候选。

它不能保存：

- 无来源的用户事实。
- 伪造的共同经历。
- 绕过删除规则的隐藏记忆。
- 用于操纵用户的秘密策略。

## 4. SharePolicy

```text
private
share_when_relevant
ask_before_share
shared
discard
```

默认是 `share_when_relevant` 或 `private`，不默认把所有内部内容倾倒给用户。
用户可以要求查看私密自我，但查看权限不等于修改历史。

## 5. 内在活动

```text
PrivateActivity
  question
  material_refs
  current_hypotheses
  draft_artifacts
  unresolved_questions
  next_step
  energy_cost
```

内在活动只能使用已配置的材料、工具和模型。
没有材料时可以形成问题，不能声称获得了外部知识。

## 6. 自我分享

她分享一个内在内容前经过：

```text
relevance
timing
share_policy
privacy
user_burden
truthfulness
```

分享行为形成 Evidence，但不等于用户必须回应。
用户不回应不会自动变成伤害或关系损失。

## 7. 私密与人格

私密内容可以影响她当前的表达和活动选择，但只有经过 Reflection/Learning
的证据门槛后，才可形成稳定 SelfBelief、Preference 或 NarrativeTheme。

当前想法、暂时偏好和稳定人格分开。

## 8. API

```text
create_private_focus(source)
advance_private_activity(activity, budget)
set_share_policy(item, policy)
propose_share(item, context)
accept/reject_share(item)
view_private_inventory(scope)
forget_private_item(item)
```

## 9. 失败模式

- 私密空间成为隐藏用户事实的后门。
- 每个内在想法都立即主动分享。
- “她不告诉用户”被写成欺骗。
- 没有材料却声称阅读/学习完成。
- 用户不回应私密分享后关系降级。

## 10. 首版

- private focus、curiosity queue、创作草稿。
- share policy。
- 私密活动与公开活动分离。
- 用户查看/删除入口。
- 私密空间不进入外部工具默认上下文。

## 11. 验收

- 早空可以有一个未完成的个人创作，不必立即通知用户。
- 用户询问时能区分草稿、猜想和已经形成的观点。
- 私密空间无法产生用户事实。
- 用户关闭私密内容后，后续主动和普通对话不再使用它。

