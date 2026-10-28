---
feature: inner.forget 是三个兄弟里唯一不广播的——另一个窗口会一直显示已经删掉的话
status: 已修（多窗口一致性缺陷）；含静态门与负对照
updated: 2026-10-28
---

# P-313 删掉的那句话，另一个窗口还看得见

## 1. 起点：复现不了那条 flake，改去读它的形状

P-312 的边界写着「`:824` 那条删除计数超时未查」。这一轮先跑 6 次——**全部通过**，复现不了。

于是我换了做法：不追复现，**读三个兄弟 handler 的结构**。

## 2. 发现：三个「改她的私密空间」的 handler，只有一个是哑的

| handler | 广播 `inner.state` | 返回事件 |
|---|---|---|
| `inner_share` | **是** | 是 |
| `inner_hide` | **是** | 是 |
| **`inner_forget`** | **否** | 是 |

两个兄弟的广播还都带着解释为什么（`inner.py:182-187`、`197-201`）：

> 她决定说与不说，别的窗口也得知道：私密空间不是只有这一个窗口看得见。
> 收回也一样要告诉别的窗口：否则 A 窗口收回了，B 窗口还显示着「她已经说过」。

**`inner_forget` 没有这一段。**

## 3. 后果（真实用户可见）

窗口 A 删掉一句话后的实际状态：

- Core 的库：那行**已经没了**（`forget_private_item` 真的删字，不是隐藏）；
- 窗口 B 的卡片：**还列着那一句**，因为没有任何广播让它重读。

点「删掉」→ 别的窗口还显示 → 用户会以为删除失败，或者以为有两个不同的库。

这**不是** flake，是确定性的多窗口不一致。

## 4. 修法

与两个兄弟**完全同形**（`inner.py`）：

```python
state = await _inner_state(ctx)
try:
    await ctx.emit("inner.state", state)
except Exception:  # noqa: BLE001 - a broadcast never fails the decision
    logger.debug("inner.state broadcast skipped", exc_info=True)
return make_conversation_event("inner.state", {**state, "forgotten": forgotten})
```

广播的是**两份名单**，不是正文——正文仍旧只能从那道闸（`public_export`）出来。

## 5. 加了一道静态门（不是运行时测试）

`tests/test_inner_privacy.py::test_every_inner_mutation_broadcasts_to_other_windows`：
用 `ast` 扫 `inner.py`，断言 `inner_forget` / `inner_share` / `inner_hide` **三个**都调用了
`ctx.emit("inner.state", ...)`。

**为什么是静态**：这条规则是「这些 handler 要广播」，是**代码的性质**而不是某一次运行的性质。
运行时测试它需要两个窗口。仓库里已有 62 处 `ast` 静态门，这是既有做法。

### 负对照（实跑）

把我加的广播换回 `pass`：

```
E  AssertionError: these inner mutations never broadcast `inner.state`, so another
   window keeps showing a state that is no longer true: ['inner_forget']
FAILED ::test_every_inner_mutation_broadcasts_to_other_windows
```

**精确点名 `['inner_forget']`**，不是笼统地说「有东西没广播」。恢复后 13 passed。

## 6. 关于那条 flake：我没有说它被修好了

广播会触发壳侧的 `refreshInnerThoughts()`（`useCompanion.ts:1789` 的
`reply.type === "inner.state" && !reply.reply_to` 分支），而壳侧的 `forgetThought()`
本来就有 `await refreshInnerThoughts()`（`:928`）。

**所以这条广播不是那条 `waitForFunction` 超时的必然原因**——壳在自己的请求返回后已经重读过。
它能解释的是「另一个窗口看不到更新」，**不能证明**那条 `:824` 超时是它引起的。

**我没有把两件事混成一件。** 那条 flake 的触发条件仍未定位。

## 7. 边界

- **多窗口后果是推断的**：我读了代码路径（没有广播 → 那个分支不进入 → 不重读），
  **没有真的开两个窗口复现**。
- **没有验证 `inner.state` 广播的载荷里不含正文**：两个兄弟的注释这么说，我复用了同一形状，
  但**没有断言** payload 的具体键。
- **那条 `:824` 的 flake 仍未定位**：6 次跑不出来，触发条件未知。
- **无真机**：没有真桌面双窗。