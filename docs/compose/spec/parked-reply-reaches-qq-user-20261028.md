---
feature: 那句迟到的回复，最后真的发到 QQ 用户手上了吗——以及 pytests 25 分钟花在哪
status: done（含负对照）；pytest 无病态单测，成本是弥散的
updated: 2026-10-28
---

# P-331 用户的最后一公里

## 1. 起点

P-315 修了「停车被交付后 `gateway_requests` 行仍停在 `deferred`」；P-327 在 HTTP 层证明了
桥接方**能**取回那句回复。

但真正的问题是：**QQ 用户最后有没有收到那句话？**

## 2. 读适配器：契约确实被用上了

`gateway/adapters/qq_bot.py:648` 的 `_answer` 就是那条契约的消费者：

> ``submit()`` 在回合较慢时返回 **202 + pending**……那时**重复同一请求**……等出
> ``200 completed`` 时 ``reply_text`` 才存在。

它在一个 `_reply_timeout_s` 窗口内反复重发同一条消息。**P-315 之前，停车行的状态永远是
`deferred`，所以每次重发都只会拿到 202**——窗口耗尽，适配器放弃（`unanswered_messages += 1`），
那条回复**永远发不出去**。

## 3. 放弃之后消息没有丢，但这一步从没被测过

`_answer` 放弃时**不**把 key 记进 `_delivered`（记了就等于「这条已送达」，而它没有）。所以
**QQ 重推同一条事件时**适配器会重新提交；那时 Core 已回答，`200 + reply_text` 就来了，气泡发出去。

`test_qq_adapter.py` 里有一句注释写着「The message is not lost — QQ re-pushes it」。
**但那句话只写在注释里，从来没有人测过第二步。**

## 4. 新测试：两个节拍都要成立

```python
async def test_a_parked_reply_reaches_the_person_when_the_event_is_pushed_again(setup, monkeypatch):
    answered = {"now": False}

    async def parked_then_answered(message, account_id):
        if not answered["now"]:
            return ({"status": "pending", "duplicate": False}, 202)   # 她还在忙
        return ({"status": "completed", "duplicate": True, "reply_text": "我在"}, 200)
```

1. 第一次推送 → 适配器窗口耗尽 → `unanswered_messages == 1`、**一个气泡都没发**；
2. `answered["now"] = True`（她回答了）→ **QQ 重推同一条事件** → 气泡发出，内容是「我在」。

```
1 passed
```

### 4.1 我第一版测试写错了

我最初让 mock **第二次调用**就返回 200——但重试间隔（0.05 s）小于窗口（0.2 s），**适配器第二次就
拿到回复，根本不会超时**。`_wait_for(unanswered == 1)` 直接超时失败。

**改成标志位**：停车状态要持续到「她回答」为止，而不是「第二次请求」为止。这不是修 bug，
是我自己的模型错了——失败的读数把它暴露出来了。

### 4.2 负对照：把 Core 改回 P-315 之前

让 mock **永远**返回 202（即使她已回答）：

```
AssertionError: expected 1 sends, saw 0: []
FAILED ::test_a_parked_reply_reaches_the_person_when_the_event_is_pushed_again
```

**`saw 0` 就是 P-315 之前用户的处境：那句话永远发不出去。** 这条测试抓的正是它。

恢复后 `test_qq_adapter.py` **76 passed**，ruff `All checks passed!`。

## 5. 顺带：pytest 的 25 分钟花在哪

用一次带 `--durations=30` 的全量跑（同时充当本轮的验证）：

```
3985 passed, 9 skipped, 2 warnings in 2013.57s (0:33:33)
```

最慢的 30 个：

| 测试 | 耗时 |
|---|---|
| `test_eval_all_memory_quality_…` | 55.9 s |
| `test_trim_handles_a_backlog_larger_than_the_parameter_limit` | 37.7 s |
| `test_a_bulk_transaction_completes_on_the_migrated_schema` | 25.0 s |
| `test_hotpath_ab_enforces_its_exactness_claim` | 24.2 s |
| `test_fast_measurement_scripts_exit_zero[perf_baseline.py]` | 21.5 s |

**它们加起来约 350 秒，只占 2013 秒的 17%。** 剩下的 83% 弥散在 3955 个测试里（每个约 0.5 秒的
建库 / 临时根 / 装配开销）。

**结论：没有病态单测可优化。** 「把 pytest 变快」不是一件靠改几个测试能做的事；这正是 P-330
选择「给一条绕过它的路」而不是「优化它」的理由。

另外，同一套测试的**跑次间方差很大**：本轮 2013 s，前几轮 1374 / 1520 / 1702 / 1791 s——
**+46%**。这也印证了 P-330 拒绝给 `verify_tree` 加 wall-clock 上限的判断：任何紧的上限都会
在慢的那一次误杀。

## 6. 边界

- **这条测试驱动的是适配器 + 假 QQ 服务器**，不是真的 QQ 平台。真实凭据仍是外部条件。
- **第二步依赖「平台会重推同一条事件」**：我验证了**适配器在被重推时能正确补发**，
  **没有验证 QQ 官方在窗口耗尽后一定重推**（那是平台行为，需要真凭据才能观察）。
- **`_reply_timeout_s` 的真实取值决定用户等多久**：本测试用 0.2 s 缩短时间，没有评估生产取值是否合理。
- **`unanswered_messages` 只是计数器**：用户侧没有任何提示说「这句话还在排队」。
- **无真机**。