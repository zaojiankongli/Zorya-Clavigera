---
feature: 那条 e2e_inner_space flake 找到了根因：消息时间在分钟边界会变
status: 已定位（真实缺陷，不是 flake）；未修（修法有两种，需判断）
updated: 2026-10-28
---

# P-311 上一片补的失败日志，这一次直接给了答案

## 1. 读数

P-309 的边界里写着「没有复现，没找到根因」。**那一轮补的 `failure.txt` 在这一轮直接给了答案。**

`verify_tree` 再次报 `VERIFY_TREE_FAIL e2e_inner_space`，而这次 `failure.txt` 里是：

```
steps_completed: 52
error_name: AssertionError
error_message: the time on a message must not change when the page reloads

'08:52' !== '08:51'

error_stack: ... at inner-space.e2e.mjs:1345:10
```

**这不是 flake，是一个时钟边界缺陷。** 它只在消息时间戳跨分钟的那一刻触发——
这正是它为什么如此低频（15 次里 2 次）。

## 2. 缺陷本身

`shell/src/composables/useCompanion.ts:1586`：一条消息到达时，**先用浏览器时钟**填 `at`：

```js
messages.value.push({ ..., at: new Date().toISOString() })
```

直到这一轮的**终态 delta**（`p.done`）才被 Core 自己的 `created_at` 覆盖（`:1610-1611`）：

```js
// Core's own stamp for this message (P-57). Without it the bubble
// kept the moment the event ARRIVED, while the reloaded history
// showed the row's created_at -- so the time on a message changed
// when the page was reloaded. One fact, one source.
const stamped = p.created_at as string | undefined;
if (stamped) message.at = stamped;
```

**所以「一个事实一个来源」这条原则已经写在代码里了**，但只在**终态**才执行。中间窗口里，
气泡显示的是浏览器时间。

于是：

| 时刻 | 气泡显示 | 来源 |
|---|---|---|
| 08:51:59.9 消息到达 | **08:51** | 浏览器 `new Date()` |
| 08:52:00.1 Core 创建该行（`created_at`） | 08:51（还没更新） | 仍是浏览器时间 |
| 测试立刻读（`anchoredTime()`） | **08:51** | 浏览器时间 |
| 页面 reload → 走历史路径 | **08:52** | Core `created_at` |

**`'08:52' !== '08:51'`。** 界面上同一个气泡，重载前后显示不同的时间——
而断言问的正是「这个时间会不会变」，答案是**会**。

## 3. 为什么它一直没被当成缺陷

它长得很像 flake：低频、偶发、重跑就好。而且**上一轮（P-168）已经修过它的一个近亲**——
那次是 `.last()` 锚错了消息，注释到现在还在（`inner-space.e2e.mjs:1329-1334`）：

> P-168: anchor the comparison to ONE message. `.last()` made this flaky ... the
> assertion then compares two DIFFERENT messages and fails on a clock that happens
> to cross a minute (measured: expected 04:06 at 04:06).

**同一个「跨分钟」形状，换了位置又出现了。** 上一次是测试选错了消息，这一次是**产品在
分钟边界上确实会显示两个不同的时间**。

## 4. 影响面：这不只是测试问题

用户在分钟边界上发一条消息，会看到：

- 气泡刚出现时显示 `08:51`；
- 刷新后同一条显示 `08:52`。

**这不是测试的错觉，是界面上真的变过。** 断言 `the time on a message must not change when
the page reloads` 抓的是真事，只是它一直以 flake 的身份被重跑掉了。

## 5. 为什么我没有直接修

两个方向，代价不同，是**需要判断的选择**：

**A. 让首次渲染就用 Core 的时间**：不在 `new Date()` 处填 `at`，而是等 `created_at` 到达
再显示时间（或显示为空直到有戳）。代价：消息到达后到终态之间**没有时间显示**，
而流式内容本来就在逐步出现——空一段时间再突然出现，是另一种抖动。

**B. 让测试接受跨分钟**：断言改成「时间在 `timeBefore` 或 `timeBefore + 1 分钟`」之类。
代价：**这是在把缺陷写成预期**。P-309 我自己写的原则是「找到根因之前不改断言」，
找到之后如果缺陷是真的，就更不该改断言来让它绿。

**A 是修产品，B 是掩盖产品。** 但 A 牵涉流式渲染的可见行为（要不要短暂不显示时间），
所以它不是一行改动。

## 6. 这一片真正的收获

**P-309 那一片看起来是「失败的一轮」（没复现、没根因），但它补的 `failure.txt` 让这一轮
一次就定位到 1345 行、`08:52` vs `08:51`、`steps_completed: 52`。**

如果上一轮没有写日志，这一轮我还会在 `failure.png`（界面正常）和重跑之间循环。

> 「无法解释」不是终点，是**暂时缺证据**。补上取证能力，下一次它自己会说话。

## 7. 边界

- **没有修**（见 §5）：缺陷仍在，用户仍会在分钟边界看到时间变化。
- **只观察到一个样本**：`08:52 vs 08:51` 一次。分钟边界假设是从代码路径推出来的，
  **不是**多次复现统计出来的。
- **没有验证 A 方案对流式体验的影响**（短暂无时间戳是否可接受）。
- **`failure.txt` 现在会累积**：多次失败会追加多段（本次文件里还留着上一片植桩那次的内容）。
  它不是日志轮转，是「最近几次失败都在里面」——这一点没写进任何一个测试。
- **无真机**。