---
feature: 同一个坑还有两个口——`emotion.get` 的建议面和配音风格行也在用陈旧心情说「现在」
status: done（含三方对照与负对照）；规则收扰到单点 `mood_if_current`
updated: 2026-10-29
---

# P-338 P-337 修的是一个使用处，不是一个类

## 1. 起点：P-337 自己写下的边界

> **只修了 `presentation_get` 这一个使用处**：`emotion.get` 的 `suggested_presentation` 仍然读原始
> `current_mood()`，**它也会给陈旧心情配一张脸**……**但它是同一个坑，我没有一并修**。

这一轮先**读每个使用处的语义**（P-323 的教训：不要凭形状就批量套规则）。

`current_mood()` 的调用方：

| 使用处 | 它是什么 | 该不该跟新鲜度走 |
|---|---|---|
| `ipc/handlers/presentation.py` | 她的**脸** | ✅ 已修（P-337）|
| `ipc/handlers/self_model.py` `suggested_presentation` | **建议**一张脸 | ✅ 该跟 |
| `ipc/handlers/voice.py` `_tts_style_line` | **此刻这句话**的配音色 | ✅ 该跟 |
| `ipc/handlers/self_model.py` `mood` 字段 | 存储的事实 | ❌ 必须保持原值 |
| `ipc/handlers/system.py` `snap["mood"]` | 诊断快照 | ❌ 原值 |
| `application/diary.py:391` | **那一天**的日记 | ❌ 历史记录 |

**判据一句话**：它是在描述「现在」，还是在记录「发生过什么」。

## 2. 实测（改之前）

探针 `core/scripts/probe_stale_mood_face.py`（真情绪库，把行改到 3 天前）：

```
fresh:   face= happy   | suggested= happy
3d old:  face= neutral | suggested= happy      ← 两个面互相矛盾
```

配音风格行同样仍在描述 3 天前的心情。

## 3. 修法：规则收扰到一个函数

`presence/mood_vocab.py` 新增：

```python
def mood_if_current(view: dict | None, *, now: datetime | None = None) -> dict | None:
    """The stored mood, or None when the row no longer counts as "now"."""
    if not isinstance(view, dict):
        return None
    return view if is_fresh(view.get("updated_at"), now=now) else None
```

文档里写明**两类消费者**：呈现「现在」的必须调它；记录「发生过什么」的必须**不要**调它
（否则会把历史擦掉）。

三处「现在」形状的消费者接上它：`presentation.get`（顺带把分支从 `is_fresh(...)` 改成
`if mood is not None`——**判据已经回答了，分支不该再问一次时钟**）、`emotion.get` 的
`suggested_presentation`、`voice.py` 的风格行。

**`mood` 字段与 `system.snapshot` 保持原值**：读者问的是存储事实。

## 4. 验证

### 4.1 探针（三个面一起看）

```
fresh:   face= happy   | suggested= happy | mood_row_present= True | style= 平静、偏愉快……
3d old:  face= neutral | suggested= None  | mood_row_present= True | style= None
```

**三个「现在」形状的面一起闭嘴，而原始事实仍然可读。**

### 4.2 测试

- `test_mood_if_current_is_the_one_place_that_answers_does_the_row_count`：新窗口、**边界含**、
  过期、None、无时间戳，五支断言；
- `test_every_now_shaped_mood_surface_goes_quiet_together`：真情绪库，三支断言（建议变 None、
  **原始行仍在**、风格行变 None）。

**负对照（实跑）**：把两处闸门移除 →

```
AssertionError: a stale row must not suggest a face
assert 'happy' is None
FAILED ::test_every_now_shaped_mood_surface_goes_quiet_together
```

## 5. 边界

- **`system.snapshot` 的 `mood` 仍是原值，没有标新鲜度**：一个读快照的人无法从字段本身判断它是
  不是过期的。**这一轮没有加 `mood_fresh` 标记**——那会改一个诊断 schema，我判断收益不明。
- **日记保持原值**：这是我最没把握的一处。日记写的是「那天的心情」，用原值看起来对；
  **但它会不会在补写昨天的日记时读到今天的行，我没有验证**。
- **`voice.py` 的风格行只在 `ctx.emotion` 存在时才有**；关系温度那一半不受本片影响。
- **12 小时窗口依然没有为「配音」这个用途单独评估**：一句话的语气和一张脸的容忍度可能不同，
  我沿用了同一窗口。
- **没有壳层面的验证**：`emotion.get` / 风格行**目前没有界面消费者**（壳只读日记与
  `presentation.get`），所以这是「修好了没人走的路」，**不是用户可见的修复**。
- **无真机**。