---
feature: 六个「广播了但壳不听」的类型——查完是冗余，不是缺陷
status: 无缺口（结论）；同轮的两次检测方法错误也如实记录
updated: 2026-10-28
---

# P-314 同一方法用第二次：这次没有缺口，而我先错了两次

## 1. 出发点

P-313 用「读兄弟 handler 的结构，找不对称」一次抓到 `inner_forget` 不广播。这一轮把同一
方法用到别处。

## 2. 三次探测，前两次是我的检测方法错

### 2.1 第一次：165 个 handler 里只有 7 个广播

用 AST 扫 `ipc/handlers/*.py`：165 个 handler 函数，只有 7 个调用 `ctx.emit`。

**这个读数说明广播本来是局部做法，不是普遍约定**。所以 P-313 那条「兄弟之间应当一致」是
**同组内的规律**，不该升格成全局标准。**这一条纠正了我自己上一轮可能过度推广的倾向。**

### 2.2 第二次：用错正则，得到 17 个「广播了但没监听」

我用 `reply.type === "x" && !reply.reply_to` 去匹配壳侧的广播分支，得到 17 个「Core 广播、
壳不监听」的类型——包括 `conversation.delta`、`tool.result` 这些**显然被监听**的。

因为它们的分支写法是 `reply.type === "conversation.delta"`（不带 `!reply.reply_to`）。

**这是我在 P-304 已经犯过一次的同一类错误：用文本正则去回答符号级问题。** 第三次了。

### 2.3 第三次：用「dispatcher 里比较过的所有 reply.type」做权威对比

```
emitted but never compared by the dispatcher:
  ['care.updated', 'emotion.updated', 'memory.updated',
   'project.updated', 'relationship.updated', 'world.updated']
```

壳里这 6 个字面量**一处都没有**（`grep` 全仓确认）。Core 侧它们确实存在（`runs.py` 每轮
对话后发出）。

## 3. 但查下去：它们的数据已经由 `core.snapshot` 提供

`ipc/handlers/system.py:101-112`：

```python
if ctx.emotion is not None:
    snap["mood"] = await ctx.emotion.current_mood()
    snap["emotions"] = await ctx.emotion.recent_emotions(limit=3)
if ctx.relationship is not None:
    snap["relationship"] = await ctx.relationship.relationship()
    snap["identity"] = await ctx.relationship.identity()
```

**`core.snapshot` 已经把这些状态送进壳。** 壳在 `useCompanion.ts:1845` 与 `:1887` 都请求它，
并在 `:1546` 的 `core.snapshot_state` 分支处理。

所以那 6 种 `*.updated` 广播对壳是**冗余的**：同一份数据有一条已经走通的路径，再听一次
广播只是重复读。

**它们不是缺陷。** 真要清理，是「删掉没人听的广播」这种卫生问题，而不是「壳漏了更新」这种
正确性问题——而删广播可能伤到别的消费者（未来的渠道、诊断），所以**本片不动**。

## 4. 这一片真正的产出

1. **一个否定结论**：`*.updated` 那一组**不是**缺口（有快照路径）；
2. **两条方法记录**（又一次）：文本正则不能回答符号级问题；
3. **一条自我纠正**：P-313 的「兄弟间应当广播一致」是**同组规律**，165 个 handler 里只有 7 个
   广播，说明它不构成全局约定。把它当全局标准会让后来的人给每个 handler 加广播。

## 5. 边界

## 3.1 顺着读完：壳收下了快照，却不用那几个字段

我把「壳是否消费了 `mood`/`emotions`/`relationship`」查清了。`useCompanion.ts:1546-1569`
处理 `core.snapshot_state` 时只取两样东西：

```js
const incoming = ((p.messages as ChatMessage[]) || [])            // 消息
conversationId.value = (p.conversation_id as string) || null     // 会话 id
```

**`mood` / `emotions` / `relationship` / `identity` 一个都没读。** 壳要关系状态时走单独的
`relationship.get`（`CompanionLifeCard.vue:294`），要日记时走 `diary.*`。

这解释了那 6 种 `*.updated` 为什么没人听：**壳根本不消费这些数据**。

### 这是什么性质的问题

**不是正确性缺陷**：数据随时能按需取到，界面不会显示错的。

**是白耗**：Core 每轮把 emotion / relationship / care / world 算一遍填进快照并广播，
壳收下后丢弃。它**没有可观测症状**，所以一直没被发现；也正因为没有症状，本片**不动它**——
删字段或删广播都要先确认没有别的消费者（未来渠道、诊断），那是另一件事。
~~- **没有验证壳是否真的消费了快照里的 `mood`/`emotion`/`relationship` 字段**：我只读到了
  Core 把它们放进 payload、壳收到 `core.snapshot_state`。**字段级的使用没查。**
- **没有判断「删掉冗余广播」是否正确**：那要看有没有其他消费者，本片没查。
- **这一轮没有改任何代码**：结论是无缺口。
- **没有真机**。