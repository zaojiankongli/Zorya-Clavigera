---
feature: 她的脸从来不变——把这根断掉的线接上（心情驱动表情）
status: 已修（含负对照）；仍有未覆盖的面
updated: 2026-10-28
---

# P-317 她有情绪，但脸永远是那个默认表情

## 1. 怎么找到的

P-314 量出一条怪事：Core 每轮把 `mood`/`emotions` 填进 `core.snapshot`，壳收下却不用。
顺着这条线往下查，问一个更具体的问题：**「她现在是什么心情」有没有界面？**

## 2. 读数（全部可复核）

| 事实 | 证据 |
|---|---|
| `PresentationState.emotion` 默认 `"neutral"` | `presence/presentation.py:29` |
| `ctx.presentation` 的写入点只有两个 | `ipc/server.py:161` 初始化；`ipc/handlers/presentation.py:24` 的 `presentation.set` |
| **壳从不调用 `presentation.set`** | `grep presentation.set` 在 `shell/src` 命中 **0** |
| 壳只调 `presentation.reset`（外观设置里那个按钮）与 `presentation.get` | `useCompanion.ts:1545/1844`、`AppearanceSettings.vue:24` |
| **生产里没有任何一处改变过她的表情** | 上两行合并即得 |

于是一个陪伴产品的核心表现面——脸——**在整套生产代码里是静止的**：她每轮算出真实心情，
而头像永远 `neutral`。

## 3. 关键一步：映射函数一直都在，只是没人用

`cognition/emotion.py:603`：

```python
def presentation_from_mood(mood: dict[str, float] | None) -> str | None:
    """Limited mapping to semantic presentation emotion (not a replacement for user set)."""
```

它被用于：日记（`diary.py:85`）、`emotion.get` 的 `suggested_presentation`（`self_model.py:34`）。

而 **`emotion.get` 壳一次都没调用过**（`shell` 里 `emotion.get` 命中 0）。

**所以「心情 → 表情」这条映射被算出来，然后被丢掉了。** 这不是缺功能，是缺一根线。

## 4. 修法（三处小改，一处接口不变）

**① 一个纯函数**（`presence/presentation.py`）：`PresentationState.driven_by_mood(emotion)` —— 
只在心情说了话、且与当前不同时返回新状态；否则原样返回（调用方可以靠 `is` 判断有没有变）。

**② 读时派生**（`ipc/handlers/presentation.py` 的 `presentation_get`）：没被固定时，
读 `current_mood()` → `presentation_from_mood()` → `driven_by_mood()`。

**为什么读时派生而不是在情绪路径上写**：脸只有一个来源（心情），读时算就不会出现
「两个地方各记一份、互相对不上」。且读不可能失败——它用 `try/except` 兜住，坏的情绪读不该让脸打不开。

**③ 固定与解除**：`presentation.set` 里带 `emotion` → `ctx.presentation_emotion_pinned = True`；
`presentation.reset` → 解除。这正好兑现那句 docstring：「not a replacement for **user set**」。

**④ 壳侧一行**（`useCompanion.ts`）：收到 `emotion.updated` 广播后 `request("presentation.get")`。
壳**不自己算**情绪——记忆/情绪/关系属于 Core，壳只重新问一次语义呈现。

`emotion.updated` 是 Core 每轮已经发出的广播（`runs.py:2799/2866`），所以不需要新的推送通道。

## 5. 验证

四支测试固定四种行为（`tests/test_ipc.py`）：

```
test_the_face_follows_her_mood_by_default                 心情 happy -> 脸 happy
test_an_explicit_emotion_is_not_overwritten_by_her_mood    设了 happy，心情 sad -> 仍 happy
test_resetting_hands_the_face_back_to_her_mood            reset 后 -> 回到心情的 happy
test_a_mood_that_says_nothing_leaves_the_face_alone       无心情 -> 保持 neutral
```

### 5.1 负对照（实跑）

把 `state.driven_by_mood(...)` 换成 `pass`：

```
FAILED ::test_the_face_follows_her_mood_by_default
FAILED ::test_resetting_hands_the_face_back_to_her_mood
2 failed, 2 passed
```

**另外两支仍然通过是正确行为**：它们测「用户固定优先」和「无心情不臆造」，本来就不依赖派生。
恢复后 `16 passed`（`test_ipc.py` + `test_core_context_contract.py`），ruff `All checks passed!`。

## 6. 边界

- ~~**只覆盖「她说一句话之后」**：心情若在没有对话的情况下自行漂移，脸也不会更新~~
  **（P-318 更正：这条不成立）** `presence/mood_vocab.py:13` 写着「mood_state has no decay
  path」，而 `update_mood_on` 的全部调用点都在 `record_user_affect_statement_on` 里，只由
  `runs.py:2689/2886` 驱动。**心情只随对话变化，没有衰减路径**，所以本片已经覆盖心情的每一次
  变化；「需要定时刷新」是我凭空担心的，不是缺口。
- ~~**`driven_by_mood` 只动 `emotion`，嘴角可能仍不同步**~~ **（P-318 更正：这条过重了）**
  `stubRenderer.ts:137-138` 是 `s.expression === "smile" || s.emotion === "happy"`，
  **`emotion` 本身就驱动嘴角**，所以本片在 stub 渲染器上是看得见的变化。
  （`motion` 仍未同步，那是另一件事。）
- **没有真机目视**：我验证的是 IPC 载荷里的 `emotion` 字段，**没有看那 56px 的头像真的变了脸**。
- **没有跑 `e2e_*` 里的视觉断言**：现有 e2e 只碰 `presentation.reset`，不检查 emotion 值，
  所以「e2e 全绿」**不能证明**脸变了。
- **`presentation_emotion_pinned` 是进程内状态**：重启后回到「未固定」，用户的显式设定会丢。
  我把它登记进 `SESSION_STATE`（`tests/test_core_context_contract.py`）并说明了理由，但**没有持久化**。
- **无真机/真模型**。