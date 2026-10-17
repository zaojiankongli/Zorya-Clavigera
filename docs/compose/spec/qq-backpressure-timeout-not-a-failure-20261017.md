---
feature: qq-backpressure-timeout-not-a-failure
status: implemented; verification recorded in §4
updated: 2026-10-17
baseline: 未提交工作树
---

# 背压等到超时被记成"失败"：状态面板把"还在跑"显示成"她没答上来"

## 1. 缺陷

`qq_bot._answer` 的等待循环里有三条出口，其中两条都 `return None` 而**不设
`last_error`**，第三条会设。区别是本质性的：

| 出口 | 含义 | 修前行为 |
|---|---|---|
| 非 retry 的 `GatewayError`（如 `binding_not_allowed`） | 平台**明确拒绝**，不会再有回复 | `last_error = code`，**正确** |
| 非 200/202 的终局状态 | 同上 | `last_error = code`，**正确** |
| `retry=True` 但**已过 deadline**（`conversation_busy`） | 上一轮**还在跑**，什么都没被拒绝 | `last_error = "conversation_busy"` ← **错** |
| `status == 202` 但已过 deadline | 回合**仍在飞行中** | `last_error` 保持旧值（不清） |

第 3 行：背压意味着**"还在跑"**，不是"她失败了"。把它写进 `last_error` 之后，
设置面板会显示 `conversation_busy`，用户读到的结论是"她没能回答"，
而事实是"她还在做，QQ 会重推这条事件"。消息没丢，但**状态说谎了**。

实测（新增测试，修前）：

```text
assert 'conversation_busy' != 'conversation_busy'
```

## 2. 与既有测试的关系（这片为什么缺）

邻近已有两项测试各覆盖一半，中间那道缝没人走：

- `test_backpressure_is_retried_not_dropped`：背压 → **重试后成功**（正常路径）；
- `test_a_terminal_rejection_is_not_retried`：终局拒绝 → `unanswered_messages == 1`
  且 `error == "binding_not_allowed"`（**真失败**的记账，正确）。

**没有任何一项覆盖"背压一直持续到超时"**——即 retry 的失败形态。这正是
6.128/6.129/6.130 连续出现的同一种缝：两个相邻用例各自正确，中间的边界无人拥有。

## 3. 修法

在 `_answer` 里把两条"还在跑"的出口显式设为 `last_error = None`：

```python
if exc.retry:
    # 背压等到超时：回合仍在本 route 上跑，没被拒绝、也没丢
    # （QQ 会重推事件）——这是"还没好"，不是"失败"。
    self.last_error = None
    logger.debug("qq adapter gave up waiting on backpressure code=%s", exc.code)
    return None
...
if loop.time() >= deadline or self._stop.is_set():
    # 同上：202 表示回合仍在飞行中。
    self.last_error = None
    logger.debug("qq adapter gave up waiting on a running turn")
    return None
```

**可见性没有降低**：`unanswered_messages += 1` 仍然照记（调用方未改），
运维仍能看出"这条消息没答"，只是不再看到一个**误导性的错误码**。
`logger.debug` 保留真实 code 供排查。

**没有**新增状态字段：本轮只修"说谎"，不加新协议面。真要区分"还在跑"与
"真失败"，应当是与 `unanswered_messages` 并列的新计数，那属于后续独立切片。

## 4. 验证

新增 `tests/test_qq_adapter.py::test_backpressure_that_outlasts_the_deadline_is_not_a_failure`：
让 `submit` 恒抛 `conversation_busy`，`reply_timeout_s=0.3`，断言 `sent == []`
且 `status()["error"] != "conversation_busy"`。

- 修前：**红**（`assert 'conversation_busy' != 'conversation_busy'`）；
- 修后：**绿**。

**MUT1**（把该分支改回 `self.last_error = exc.code`）：只让这一项转红，
其余 **71 项不受影响**——证明修复承重且范围准确。

**回归**：`test_qq_adapter.py` **72 项全绿**，其中
`test_a_terminal_rejection_is_not_retried` 仍断言 `error == "binding_not_allowed"`，
即**真失败仍然被如实报告**（负对照）。

## 5. 未做

- 未新增 status 字段来区分"背压超时"与"终局拒绝"的**计数**；当前两者都进
  `unanswered_messages`，只有 `error` 字段能区分。
- 未做真机 QQ 长回合演练（90s 默认 `REPLY_TIMEOUT_S` 下需要真实长回合）。
- 未动 `_reply_timeout_s` 的默认值（90s）：本轮只改记账语义。

## 6. 一个查过、**判定为"不是缺陷"**的发现（附判据）

用上面的"枚举出口"法继续查 `_send_reply`，它有 4 条出口，其中
`except httpx.HTTPError → last_error = "send_failed"`（传输层失败）**没有任何测试走过**。

试着补这项测试时发现了一件**值得记的事实**：`QqFakeServer` 是 ASGI 应用，
在它内部 `raise ConnectionResetError` 并**不能**复现真实的客户端传输失败——
实测 `ConnectionResetError` **不是** `httpx.HTTPError`（`isinstance` 为 False），
所以异常会穿过 `_send_reply` 的 `except` 直接逃逸，测试表现成
"`send_failed` 一直不出现"。真实 httpx 会把网络失败包装成
`httpx.TransportError`（`ConnectError`/`RemoteProtocolError` 都是它的子类），
这与 ASGI 应用内部抛原始 socket 异常**不是同一件事**。

改用 `httpx.MockTransport` 在客户端侧抛 `ConnectError` 是正确方向，但适配器**复用同一个
client 做 token/网关查询**，测试里整体换掉 transport 会先打断建连，需要按 URL 分流的
handler 才能只拦发送路径。**本轮判定：不值得为一行覆盖率把它做进去**——
读代码确认这条出口本身是**正确**的（`last_error = "send_failed"`、返回 `False`、
调用方据此不记已送达），它是**覆盖缺口而非缺陷**。

所以本轮**没有**提交该测试，也**已回滚**探针期间对 `qq_fake_server.py` 的改动
（`git diff` 证明零残留）。记在这里是为了下一个人不必重走：**ASGI 假服务器
不能用来复现传输层失败**，要复现得在客户端侧用 `MockTransport` 并按 URL 分流。

