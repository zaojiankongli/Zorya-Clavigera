---
feature: 延迟回复终于能被网桥取回——补上那条缺失的关联
status: 已修（P-310 量出的产品缺口）；含负对照与真实装配的接线说明
updated: 2026-10-28
---

# P-315 补上「哪条请求被哪一轮回答了」这条链

## 1. 上一轮我判断错了

P-310 量出：延迟回复被交付后，`gateway_requests` 行仍停在 `deferred`/`run_id=None`，
网桥只能一直看到 202。我当时写「两种修法都需要设计判断，本片不修」。

**这个判断是错的。** 让我改变判断的是一条读数：`runs.send()` 在 parking 时返回的是

```python
return {
    "conversation_id": conversation_id,
    "user_message_id": parked,     # <-- 关联信息本来就在
    "deferred": True,
    "reason": reason,
    "until": hold_until,
}
```

**「哪条消息被停车」这个事实是存在并且被传出来的**，只是 gateway 没有把它存下来。
所以这不是「缺一个产品决定」，是**缺一列和一个回调**。

## 2. 修法（三步）

**① 加一列**（`gateway/store.py` 的 `ensure_schema`，与 `reply_sent_at` 同一个增量模式）：

```sql
ALTER TABLE gateway_requests ADD COLUMN user_message_id TEXT
```

**② parking 时记下它**：`attach()` 的 deferred 分支把 `started["user_message_id"]` 交给
`park()`，`park()` 写进那一列。

**③ 交付时关掉另一半**：新增 `deliver_by_user_message(user_message_ids, run_id,
assistant_message_id)`——按 user message id 找到仍 `deferred` 的行，翻成 `completed`，
`run_id` 与 `assistant_message_id` 一并写入。

`flush_deferred()` 在 `_send()` 成功之后调用它，**best-effort**（记账失败不能毁掉一个已经
交付的回合）。

**为什么这样就够了**：`gateway/service.py:_response()` 本来就**有**读回复的逻辑
（`store.outcome(row)`），它只是只在 `status == "completed"` 时才走。行一旦变成 completed，
那条路自己就通了——不需要另写一条取回复的路径。

## 3. 真实装配的顺序问题（这一步才是真正的代价）

`RunController` 在启动装配里先建，`gateway` 晚很多（写这一片时是 `app.py:1050` 与 `:1455`；
2026-11-15 复核时两处已移到 1312 与 1893，`attach_gateway_store` 在 1970——行号会随代码增长漂移，
稳定的说法是「runs 先建、gateway 后建、挂载在 `ctx.gateway = gateway` 旁边」）。
原因是 gateway 需要 `ctx`，而 `ctx.runs` 先建。

所以 `gateway_store` 不能只做构造参数。我加了 `runs.attach_gateway_store(...)`，在 gateway
构造完成之后（`:1461` 的 `ctx.gateway = gateway` 旁边）挂上。

**没有重排装配顺序**：为了一个记账关联去动 400 行的启动顺序，风险远大于这一行 setter。
`RunController` 仍保留构造参数（测试用那条路）。

## 4. 验证

新测试 `test_a_parked_gateway_claim_learns_the_run_that_answers_it`（`test_gateway.py`）：

```
park -> attach(deferred, user_message_id) -> 交付 -> deliver_by_user_message
  after["status"]                 == "completed"
  after["run_id"]                 == run_id
  after["assistant_message_id"]   == assistant_id
  outcome["reply_text"]           == "我在"    <- 网桥真的能读到那句回复了
```

### 4.1 负对照（实跑）

把 `deliver_by_user_message` 的调用换成 `linked = []`：

```
FAILED ::test_a_parked_gateway_claim_learns_the_run_that_answers_it
```

恢复后 `69 passed`（`test_gateway.py` + `test_deferred_reply.py`，当时读数；2026-11-15 复核为
**79 passed**），ruff `All checks passed!`。

## 5. 边界

- **没有测真实 QQ 通道**：需要真凭据（外部条件）。验证是数据层的：真实的 `GatewayStore`、
  真实的 `ConversationStore`、真实的交付翻转，**但不是真的从 QQ 收到一条消息再回**。
- **没有测「多条延迟消息成批交付」**：`deliver_by_user_message` 接受列表，测试只放了一条。
- **关联是记录下来的，不是推断的**（这正是选它的理由），但它**依赖 `user_message_id` 那一列**
  存在——旧库里这一列由 `ensure_schema` 的 ALTER 补上，**没有测「旧库升级后现有 deferred 行
  的 user_message_id 为 NULL」这种历史数据**。那些行仍然不会被关联。
- **`_response()` 在行变 completed 之后是否真的返回 200 + 正文**：我只断言到
  `outcome()["reply_text"]`，**没有走完整的 HTTP 层**（那需要 `TestClient` 与 adapter 在起）。
- **无真机**。