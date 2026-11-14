---
feature: 日记把心情词写进了行里——而它是唯一用户看得见的那一面
status: done（真缺陷，用户可见）；含前后探针与负对照
updated: 2026-10-29
---

# P-340 心情这条线上，唯一会被「存下来」的消费点

## 1. 起点：P-338 自己留下的最没把握的一处

> **日记保持原值**：这是我最没把握的一处……**但它会不会在补写昨天的日记时读到今天的行，我没有验证**。

先把这个问题查清楚（**否定结论**）：`maybe_write(now)` 的 `now` 来自 `life_loop.tick_once()` 的
`self._clock.now()`，**永远是最新时刻**；`merged_intervals` 只是计数、不重放过去。所以日记只能写
「今天」，**不可能用今天的心情去记昨天**。这一条担心不成立。

## 2. 但顺着查，找到了另一件事

`application/diary.py:_material()` 读 `current_mood()`——**没有新鲜度闸门**。而它读来的心情被
**存进条目**：

```python
plan["mood"] = mood_label(mood)      # 「不错」/「—」……
await self._store.write_once(..., mood=str(plan["mood"]), ...)
```

而 `shell/src/components/DiaryCard.vue` 会把它**打印出来**：

```
{{ today.day }} · {{ today.stage }} · {{ today.mood }}
```

**这是心情这条线上唯一会把值「写下来」的消费点**——脸、配音、`suggested_presentation` 都是每次读时
重新算的（P-337/P-338 修的就是那些），而日记把词**固定在行里**，`UNIQUE(day)` 还让它永久。

## 3. 实测（改之前）

探针 `core/scripts/probe_diary_stale_mood.py`：离线**记录页**路径（零 Provider 安装写的就是这种），
先写一篇（心情新鲜），再写另一篇（心情行改成 3 天前）：

```
fresh mood -> '\u4e0d\u9519'        # 不错
3d-old mood -> '\u4e0d\u9519'        # 不错  ← 同一个词

VERDICT: DIARY_STORES_STALE_MOOD
```

**离开几天回来，那一天的日记头上会印着一个几天前的心情词**，并且留在库里。

## 4. 修法：一处闸门（两条写入路径都从这里取 plan）

```python
from sora.presence.mood_vocab import mood_if_current

mood = mood_if_current(await self._emotion.current_mood())
```

`mood_label(None)` 本来就返回「—」，所以陈旧的那天**没有词**，而不是借一个旧的。

改后同一条探针：

```
fresh mood -> '\u4e0d\u9519'
3d-old mood -> '\u2014'          # —

VERDICT: DIARY_RESPECTS_FRESHNESS
```

## 5. 测试与负对照

`test_the_stored_mood_word_is_not_taken_from_a_stale_row`（真库、离线记录页、两支断言）：
新鲜页的 `mood` 不是「—」；**同一批数据把心情行改到 2020 之后**重写，`mood` 必须是「—」。

**负对照（实跑）**：把闸门移除 →

```
AssertionError: a stale row must not become a word on the day
assert '\u4e0d\u9519' == '\u2014'
FAILED ::test_the_stored_mood_word_is_not_taken_from_a_stale_row
```

## 6. 边界

- **日记页的「早写」问题不属于本片**：`maybe_write` 在心跳里会被反复调用，**当天出现第一条
  `life_day` 行之后的那个 tick 就会写**（`UNIQUE(day)` 把它固定）。这是既有设计（「当天已有 → 不写」），
  而且用户有 `diary.write`「写今天这一页」按钮。**我没有判断这是否是想要的行为**，只记录。
- **12 小时窗口没有为「日记」单独评估**：一篇日记贴一个词，也许比一张脸更该谨慎或多给一点宽容。
  我沿用同一窗口。
- **只看心情**：日记的 `stage`（关系阶段）同样是从当前状态读的，**它是否也该有类似的时效约束，
  我没有判断**。
- **模型路径（非记录页）没有单独验证**：探针只走了离线记录页；两条路径共用 `_material`，所以闸门
  对它们都生效，但**生成的正文语气是否因此改变，我没有测**。
- **无真机**。