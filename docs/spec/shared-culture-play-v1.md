---
feature: shared-culture-play
status: detailed-design
updated: 2026-09-17
---

# 共同文化、游戏与创作陪伴 v1

## 1. 目标

伴侣关系不只有任务、提醒和关怀，还会形成只有双方理解的：

- 梗和暗号。
- 喜欢的作品。
- 共同叙事。
- 玩笑方式。
- 小型游戏和挑战。
- 对某些事件的共同说法。

这些内容应当形成文化，而不是每轮随机生成“亲密表达”。

## 2. SharedCultureItem

```text
culture_item_id
kind                 joke / phrase / ritual / reference / preference / game
content
participants
origin_episode_ids
first_used_at
last_used_at
usage_count
user_reaction
companion_reaction
meaning
consent_state
status
```

共同文化必须来自双方实际使用或确认。早空单方面觉得好笑不代表是共同梗。

## 3. 共享文化生命周期

```text
candidate
-> introduced
-> jointly_adopted
-> familiar
-> dormant
-> retired
```

用户明显不喜欢时进入 dormant/retired，不因历史使用次数继续强行复活。

## 4. 文化安全边界

- 不把用户脆弱经历变成未经确认的玩笑。
- 不用羞辱、排他或贬低现实关系制造“只有我们懂”。
- 不把角色扮演角色和现实关系混合。
- 用户可以设置不可重复使用的内容。
- 共同梗的使用频率受情境和冷却控制。

## 5. PlaySession

```text
play_session_id
game_type
rules_version
participants
shared_state
turn
score?
stakes
consent
started_at
status
```

游戏状态不是关系分数。输赢不能扣 trust、closeness 或 autonomy。
游戏可以是文字接龙、猜测、共同选择、创作挑战或轻量互动。

## 6. 创作陪伴

共同创作支持：

- 双方轮流贡献。
- 提案和否决。
- 版本和分支。
- 角色/世界设定。
- 争议和取舍。
- 暂停与恢复。

AI 不应把所有内容都自己完成；用户的贡献必须真正影响产物。

## 7. HumorProfile

```text
humor_type
directness
teasing_tolerance
topics_to_avoid
context_conditions
last_feedback
confidence
```

幽默是情境化策略，不是固定人格标签。用户说“不好笑”后需要记录反馈，
但不把一次失败变成“她没有幽默感”的永久信念。

## 8. SharedMeaning

共同文化的意义可以变化：

```text
meaning_revision
item_id
interpretation
source_episode_ids
created_at
```

同一句话以前是玩笑，后来可能因为事件变得不适合继续使用。

## 9. API

```text
propose_culture_item(candidate)
confirm_joint_adoption(item)
record_culture_use(item, context, reaction)
start_play_session(game, rules)
submit_play_turn(session, participant, action)
pause/resume/end_play
create_creative_branch(project, choice)
retire_culture_item(item, reason)
```

## 10. 所有权

- Memory：来源 Episode、使用 Evidence。
- Relationship：共同采用和边界。
- SharedCulture：文化对象生命周期和使用状态。
- CreativeWorld：创作世界事实。
- Decision：何时使用、是否适合当前情境。

## 11. 失败模式

- 梗被重复到失去意义。
- AI 单方面宣布“这是我们的暗号”。
- 玩游戏输掉后关系惩罚。
- 创作中 AI 夺走用户贡献。
- 用户明确不喜欢后仍继续使用。

## 12. 首版与验收

首版做共同梗、文字小游戏和一个共同创作项目。
验收：用户拒绝一个梗后不再主动使用；游戏输赢不改变关系；
暂停创作一个月后恢复版本和双方贡献。

