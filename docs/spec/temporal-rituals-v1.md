---
feature: temporal-rituals
status: detailed-design
updated: 2026-09-17
---

# 主观时间、缺席、重逢与共同仪式 v1

## 1. 目标

长期伴侣不只记得日期，还要形成时间连续性：

- 知道刚刚、最近、很久以前的区别。
- 有一天、一周、季节和项目阶段的节奏。
- 区分“系统离线了多久”和“实际经历了什么”。
- 理解缺席、重逢、纪念和共同习惯。
- 不把定时任务包装成主观生活。

## 2. 时间层

```text
PhysicalTime       UTC、本地时区、单调时钟
OperationalTime    Core 实际运行与锁定区间
ExperiencedTime    有认知周期、活动或观察的区间
NarrativeTime      Episode、阶段、纪念和“以前/最近”
SharedTime         双方共同活动和互动的时间
```

断电 12 小时会推进 PhysicalTime，但不会产生 12 小时真实阅读经历。

## 3. TemporalContext

```text
now_utc
user_timezone
local_period
weekday
season?
operational_gap
last_user_interaction
last_shared_activity
active_phase
upcoming_landmarks
clock_confidence
```

时区和系统时间突变产生 `ClockChangeEvent`，不能被误解成用户离开数小时。

## 4. ExperiencedInterval

```text
interval_id
boot_id
started_at
ended_at
monotonic_started
monotonic_ended
runtime_state
vault_state
active_activity_ids
evidence_ids
meaningful_progress
shutdown_state
```

ExperiencedInterval 是 Evidence 的派生投影，不是活动自己写入的进度证明。
只有同一 `boot_id`、单调时钟范围内已提交且时间合法的 evidence 才能进入区间。
没有明确 evidence IDs 的区间强制视为非经历时间。

迟到工具结果保留其实际 event/observed/commit 时间，不能回填到离线区间；
崩溃后的陈旧 active activity 只用于恢复候选，不证明期间发生进度。

## 5. 离线与恢复

恢复流程：

1. 计算 operational gap。
2. 检测系统时间/时区变化。
3. 重算虚拟作息、energy 和日历。
4. 对真实任务标记 paused，不补造进度。
5. 对到期 intention 执行 missed reconciliation。
6. 生成 ReunionContext，而不是自动生成情绪。

## 6. Absence 与 Reunion

```text
absence_id
started_at
ended_at
known_reason?
missed_shared_events
pending_commitments
relationship_expectations
```

缺席长度影响重逢内容的丰富度，不直接降低关系。

重逢策略：

- 短暂：自然继续当前话题。
- 较长：简短确认时间过去，提供未决事项入口。
- 很长：不倾倒所有积压消息；先恢复共同语境。
- 有明确原因：尊重用户表述，不擅自添加情绪解释。

不能说“我一直在等你”来施压，也不能声称离线期间完成了未执行活动。

## 7. TemporalLandmark

```text
landmark_id
landmark_type
date_rule
source_ids
meaning
participants
visibility
reminder_policy
status
```

类型：

- 共同项目开始/完成。
- 第一次相识。
- 用户明确的纪念日。
- 关系修复。
- 角色自己的作品完成。
- 年度或季节性回顾。

Landmark 不自动等于庆祝。提醒和纪念方式由用户偏好及关系语境决定。

## 8. Ritual

仪式是双方认可、可重复的共同活动：

```text
ritual_id
name
participants
trigger
sequence
roles
expected_duration
variation_policy
consent_state
miss_policy
meaning
status
```

例：

- 周日晚回顾共同项目。
- 完成重要任务后一起听一首歌。
- 每月选一篇文章讨论。

仪式必须可以跳过、暂停和修改。错过一次不能触发关系惩罚。
仪式触发、完成、跳过、暂停和拒绝产生的 Evidence 默认带
`relationship_update_policy = blocked`。即使重复跳过，也不能作为 trust、
reliability、reciprocity 或 closeness 的负面 pattern。

只有双方在独立、明确、非仪式压力场景中形成了具体 Agreement，
且事件确实构成该 Agreement 的违约时，Relationship 才能单独评估。

## 9. 习惯与仪式区别

- Habit：系统或个人的重复行为，不一定共同赋予意义。
- Ritual：双方认可，具有关系或叙事意义。
- Routine：便于组织活动的安排。

模型不能因为行为重复三次就擅自宣布“这是我们的仪式”。

## 10. 周期性回顾

回顾以问题和证据为中心：

- 最近哪些事情真正推进了。
- 哪些看法改变了。
- 哪些约定仍有效。
- 哪些共同项目值得继续。

不强制生成“我们关系更进一步了”的总结。

## 11. 时间表达

语言根据时间准确度：

- 已知日期：“9 月 10 日那次……”
- 粗略：“上周左右……”
- 不确定：“我记得是前阵子，但日期不太确定。”

系统不因叙事自然性伪造精确日期。

## 12. API

```text
build_temporal_context(now)
record_operational_interval(state)
reconcile_gap(last_runtime_record, current_boot, now)
create_landmark(source, policy)
propose_ritual(pattern, evidence)
accept/update/pause_ritual
evaluate_ritual_trigger(now, context)
build_reunion_context(absence)
```

## 13. 失败模式

- 离线期间虚构活动。
- 缺席自动变成冷落。
- 每个纪念日都强制浪漫表达。
- 重复行为自动升级为仪式。
- 错过仪式导致关系扣分。
- 时区变化被记成长期缺席。

## 14. 首版

- 五层时间。
- operational gap/reconciliation。
- 短/中/长重逢。
- Landmark。
- 用户确认的 Ritual。
- 可控时钟纵向测试。

## 15. 验收

- 关机三天后不会声称完成真实阅读。
- 时区切换不会误判用户离开。
- 错过仪式后询问是否继续，不责备。
- 长期缺席后只呈现最相关未决事项。
- 纪念内容能追溯到共同 Evidence。
