---
feature: 延迟回复交付之后，网桥拿不回那句话——量出确切形状
status: 已确认缺陷（实测）；**已由 P-315 修复**——见 `deferred-reply-linked-20261028.md`
updated: 2026-10-28
---

# P-310 被停车的消息终于被回答了，可网桥拿不到那句回复

> **2026-10-28 已修**：选的是「记录下来的关联」而不是「查询时推断」——加一列
> `gateway_requests.user_message_id`，交付时由 `deliver_by_user_message()` 翻行并写回
> `run_id` 与 `assistant_message_id`。实现与负对照见 `deferred-reply-linked-20261028.md`。
> 本节与 §3、§4 保留为缺陷被发现时的读数与判断过程。

## 1. 这是产品缺陷，不是测试门

`deferred-reply-20261015.md` §已知边界写过：

> 停车被 Core 真正交付后，`gateway_requests` 行仍停在 `deferred`/`run_id=None`，所以
> **桥接方只能一直看到 202，取不回那句迟到的回复**（桌面端不受影响，assistant complete
> 事件照常推送）。

**桌面端不受影响**，因为它走 WS 推送；**外部渠道（QQ 等）受影响**——它们只能轮询
`gateway_requests`，于是那条回复对它们等于不存在。

## 2. 实测（不是读码）

探针 `core/scripts/probe_deferred_reply_link.py`：真 Core 装配（`GatewayStore` +
`ConversationStore`），走真实的 `claim → attach(deferred) → 交付`，然后把 gateway 行读回来。

```
after park:
  {"status": "deferred", "run_id": null, "assistant_message_id": null}

after delivery:
  status_before                     : deferred
  status_after_delivery             : deferred      <- 没变
  run_id_before                     : null
  run_id_after_delivery             : null          <- 没变
  assistant_message_id_after_delivery: null         <- 没变
  delivered_run_id                  : f30d7e94-...  <- 回复真的产生了
  delivered_assistant_message_id    : b6b6d0ea-...  <- 消息真的存在
  bridge_can_find_reply             : false
}
```

**回复存在，但与那条请求没有任何联系。** 这不是「还没做完」，是**两个事实之间缺一条连接**。

## 3. 缺口的精确位置

`gateway/service.py:291 _response()` 本来就**有**取回复的逻辑：

```python
if status == "completed":
    outcome = await self.store.outcome(row)   # 拿 run 状态与回复正文
    ...
```

但 `store.outcome()`（`gateway/store.py:293`）的查询用 `run_id` + `assistant_message_id` 两列
去 JOIN：

```sql
FROM runs r JOIN messages m ON m.run_id = r.id
WHERE r.id = :rid AND m.id = :aid ...
```

**而 deferred 行这两列永远是 NULL**（`store.park()` 只翻 status，不写这两列）。于是：

- `status` 永远不会变成 `completed` → 上面那段分支永不进入；
- 即使进入，`outcome()` 也会因为 `rid=None` 查不到任何行。

## 4. 为什么我没有直接修

两种修法，改动面完全不同，**是需要判断的选择**：

**方案 A — 交付时回写 gateway 行**：在 `mark_messages_delivered()`（`application/conversation.py:320`，
它正是「延迟消息被交付」那个事务）里同时更新 `gateway_requests.status/run_id/assistant_message_id`。
问题：`ConversationStore` 属于应用层，**不该知道 gateway 表**（`tests/test_architecture_layers.py`
会拦跨层 import）。要么把回写放进 gateway 侧的回调，要么接受一次跨层耦合。

**方案 B — 查询时按会话关联**：`gateway/store.py` 知道自己那张表，也知道 conversation_id，
可以在 `outcome()` 里改用「这个会话里、我这条 deferred 请求之后的第一条 assistant 回复」来关联。
不改任何写入路径，不跨层。代价是关联是**推断的**（时间/顺序）而不是**记录的**，而
`deferred-reply` 那一片已经教训过：「按集合迭代而不是按下标」的推断会在边界上出错。

两条都可行，**没有一条是纯粹的 bug fix**。随便选一条就是在替产品与架构做决定，
所以这一片只把形状量准、把两条路和代价写下来。

## 5. 影响面（谁真的受损）

| 通道 | 受影响 |
|---|---|
| 桌面端 | **不受影响**——WS 推送 `assistant complete` 事件照常 |
| QQ 官方机器人 | **受影响**——只能轮询 gateway 状态，永远 202 |
| 任何未来的出站渠道 | **受影响**——同一机制 |

## 6. 边界

- **探针只覆盖数据层关联**：它没有跑真实 run 机器（那由 `test_deferred_reply.py` 覆盖），
  所以「交付真的发生了」是**我构造的**（`mark_messages_delivered` + 一条 assistant 消息），
  不是端到端跑出来的。
- **没有验证真实 QQ 通道**：需要真凭据（外部条件）。
- **没有修**：见 §4。
- **没有测「多条延迟消息成批交付」**：一次只放了一条。
- **无真机**。