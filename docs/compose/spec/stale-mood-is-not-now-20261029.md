---
feature: 陈旧的心情不是「现在」——prompt 早就懂，而我在 P-317 让她的脸不懂
status: done（真缺陷，我自己引入的）；含探查读数与负对照
updated: 2026-10-29
---

# P-337 离开三天回来，她的脸还在笑三天前的心情

## 1. 我是怎么找到它的

这一轮我没有找新功能，而是回头看**自己 P-317 那个功能**有没有埋问题。查 `mood_vocab.py` 时读到：

> a stale row is not "now": mood_state has **no decay path**, so the line only ships while
> the row is **recent**（`MOOD_FRESH_MINUTES = 12 * 60`）

于是问了一个具体问题：**`presentation_get` 用这个窗口了吗？**

## 2. 读数：它没有用

`is_fresh()` 在全仓只有 **1 个调用方**：`runtime/contributors.py:114`（prompt）。

探针 `core/scripts/probe_stale_mood_face.py`（真情绪库 + 把 `mood_state.updated_at` 改成 40 小时前）：

```
fresh:    face= happy  is_fresh= True
13h+ old: face= happy  is_fresh= False

VERDICT: FACE_IGNORES_FRESHNESS
```

**同一个事实，两处判断，我漏了一处**：prompt 正确地闭嘴，而她的脸仍旧挂着 40 小时前的心情。
离开三天回来，打开应用，她笑得很开心——为一件三天前的事。

## 3. 还有第二个坑：写回

`presentation_get` 结尾会把结果**写回** `ctx.presentation`：

```python
if state is not ctx.presentation:
    ctx.presentation = state
```

所以**仅仅「跳过派生」是不够的**：如果心情曾经是新鲜的，那张脸已经被写进去了；等它变陈旧后，
`state = ctx.presentation` 仍然带着那个笑。**必须让它主动松手。**

修法：

```python
if is_fresh((mood or {}).get("updated_at")):
    state = state.driven_by_mood(presentation_from_mood(mood))
else:
    state = state.driven_by_mood("neutral")     # 同一条纯函数，让它放下
```

**用现成的 `driven_by_mood("neutral")` 而不是新写一个 `clear`**：一条代码路径，不新增 API。

## 4. 验证

### 4.1 探针（修后同一条命令）

```
fresh:    face= happy    is_fresh= True
13h+ old: face= neutral  is_fresh= False

VERDICT: FACE_RESPECTS_FRESHNESS
```

### 4.2 测试（真情绪库，三支断言）

`test_stale_mood_does_not_keep_driving_the_face`：

1. 新鲜 → `happy`；
2. 把**同一行**的时间戳改到 2020 年 → `neutral`（**这条同时覆盖写回**）；
3. 一个**从未新鲜过**的行 → `neutral`（不能凭空开始笑）。

**负对照（实跑）**：把闸门改成 `if True:` →

```
AssertionError: assert 'happy' == 'neutral'
FAILED ::test_stale_mood_does_not_keep_driving_the_face
```

### 4.3 顺手修了一个假源（同一个教训，第二次）

改完上线，**P-317 那两支测试红了**——因为它们的 `_FakeEmotion` 只返回
`{valence, arousal}`，**没有 `updated_at`**，于是 `is_fresh(None)` 恒 False。

**假源又一次比真实简单，于是它停止度量真实的东西**（P-318 是同一个错误）。现在 `_FakeEmotion`
带真实形状的 `updated_at`，并多了一个 `fresh=False` 开关用来造陈旧心情。

## 5. 边界

- **12 小时这个窗口我没有重新评估**：它是 `mood_vocab` 定的，我沿用；**是否适合「脸」这个用途，
  我没有独立判断**（也许脸应该更宽容一点，也许更严格）。
- **只修了 `presentation_get` 这一个使用处**：`emotion.get` 的 `suggested_presentation` 仍然读原始
  `current_mood()`，**它也会给陈旧心情配一张脸**——那个命令壳目前不调用，所以不是当前缺陷，
  **但它是同一个坑**，我没有一并修。
- **日记、`voice.py` 的 mood 读取同样没有新鲜度检查**（日记按天记录，也许本就该用旧值）。
  **我没有逐处判断**，只修了我自己引入的那一处。
- **探针不是门**：`probe_stale_mood_face.py` 不进 `perf_all`，靠新测试守。
- **无真机**。