---
feature: 用真实情绪库验证上一轮那个修复，并纠正我自己写过的两处边界
status: done（修 1 处静默降级 + 新增真实库测试；两处边界被读数推翻）
updated: 2026-10-28
---

# P-318 我自己的修复，得用真的库验一次

## 1. 起因：上一轮的测试用的是假情绪源

P-317 的四支测试都注入 `_FakeEmotion`，返回 `{"valence": 0.6, "arousal": 0.3}`。

而 `presentation_from_mood` 的第一行是 `v = mood["valence"]`。**如果真实 `current_mood()`
返回的形状不一样，这会抛 KeyError，被 handler 的 fail-soft `except Exception` 吞掉，
于是脸静默退回 `neutral`——P-317 修掉的那个缺陷原样回来——而四支假测试全绿。**

这正是本会话反复在防的「假绿」。所以这一轮先用真实库跑。

## 2. 真实读数（`core/scripts/probe_mood_driven_face.py`）

```
mood before: null
face before: neutral                              <- 无心情不臆造
真实 update_mood(valence=0.6, arousal=0.3)
mood after: {"valence": 0.6, "arousal": 0.3, "updated_at": "..."}
presentation_from_mood(real mood): happy
face after: happy                                 <- 真实链路通了
```

**形状与假源一致**，所以 P-317 不是假绿。但这不能靠运气，得钉住。

## 3. 修掉一处静默降级

`presentation_get` 的 `except Exception` 原本只 `logger.debug`。那意味着：

> 形状一旦变化 → KeyError → 被吞 → **脸永远 neutral** → 日志里什么也看不见。

**一个「看不见的静默降级」正好会长成 P-317 那个缺陷的样子。** 改成 `logger.warning`，
并写清为什么（catch-all 是为了健壮性，但悄悄吞掉它是这类 bug 的藏身处）。

## 4. 新增一支真实库测试（`tests/test_ipc.py`）

`test_the_face_follows_the_REAL_emotion_store`：真 `AppraisalEmotionStore` + 真 `update_mood`
+ 真 `current_mood()`：

```
无心情                    -> neutral
update_mood(0.6, 0.3)     -> happy
update_mood(-0.6, 0.3)    -> neutral   <- 见 §5
再 6 次 update_mood(-1.0) -> sad
```

负对照（实跑）：把派生那行换成 `pass` →

```
FAILED ::test_the_face_follows_her_mood_by_default
FAILED ::test_resetting_hands_the_face_back_to_her_mood
FAILED ::test_the_face_follows_the_REAL_emotion_store
3 failed, 1 passed
```

恢复后 `14 passed`，ruff `All checks passed!`。

## 5. 测试第一次写错了——而错的是我，不是库

我原先断言「`update_mood(-0.6)` 之后脸是 `sad`」，跑出来是 `neutral`。

真实的原因：**`update_mood` 是 EMA（`alpha=0.25`）**，`0.6 * 0.75 + (-0.6) * 0.25 = 0.3`，
而 `presentation_from_mood` 的 sad 门槛是 `valence <= -0.35`。

**所以她的心情是渐变的，脸也是渐变的。** 这不是缺陷，是设计；我把测试改成陈述这个事实
（中间那一步断言 `neutral`），而不是让它迁就我的错觉。

## 6. 两处边界被读数推翻（对 P-317 的更正）

**① 「心情若在没有对话的情况下自行漂移，脸不会更新」——这条不成立。**

`presence/mood_vocab.py:13` 写着 **「mood_state has no decay path」**，而
`update_mood_on` 的全部调用点都在 `record_user_affect_statement_on` 里
（`emotion.py:412/439`），后者只由 `runs.py:2689/2886` 驱动。

**心情只随对话变化，没有衰减路径。** 所以 P-317 已经覆盖了心情的每一次变化，
那条「需要定时刷新」的边界是**我凭空担心的**，不是缺口。

**② 「`expression` 没同步，所以嘴角可能不跟着变」——这条过重了。**

`stubRenderer.ts:137-138`：

```js
const smile = s.expression === "smile" || s.emotion === "happy" ? 1 : 0;
const frown = s.expression === "frown" || s.emotion === "sad" ? 1 : 0;
```

**`emotion` 本身就驱动嘴角。** 所以 P-317 在 stub 渲染器上是**看得见的变化**，
`expression` 未同步这件事不影响这个效果。

## 7. 边界

- **仍然没有真机目视**：真实库测试断言的是 IPC 载荷里的 `emotion`，以及我读到的渲染器源码；
  **我没有看那 56px 的画布像素真的变了**。
- **没有覆盖 cubism 渲染器**：只读了 `stubRenderer` 的映射；`cubismRenderer` 如何处理 `emotion`
  **没有查**。
- **没有测「固定之后重启」**：`presentation_emotion_pinned` 仍是进程内状态（P-317 已记）。
- **探针留着但它不是门**：`probe_mood_driven_face.py` 不进 `perf_all`，靠真实库测试守。
- **无真机/真模型**。