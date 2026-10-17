---
feature: qq-heartbeat-ack-half-dead-connection
status: implemented; verification recorded in §4
updated: 2026-10-17
baseline: 未提交工作树
---

# 心跳只发不等 ACK：半死连接上她永远"在线"，对方的消息全部落空

## 1. 缺陷

`_heartbeat_loop` 只做两件事——睡一个间隔、发一帧 `op=1`：

```python
async def _heartbeat_loop(self, ws, interval_s):
    while True:
        await asyncio.sleep(interval_s)
        await ws.send(json.dumps(heartbeat_frame(last_seq=self._last_seq)))
```

而 `_receive_loop` 把 `OP_HEARTBEAT_ACK`（`op=11`）**只当作"忽略"**：

```python
elif op in {OP_HELLO, OP_HEARTBEAT_ACK}:
    continue
```

**没有任何地方检查过对端还在不在。** 于是只要 socket 以 OS 察觉不到的方式死掉
（NAT 超时、网络分区、对端假死），`send()` 在本地看仍然成功，`connected` 永远是
`True`，适配器**聋着却自称在线**。

对 QQ 那头的人来说这是最坏的结果：**看她在线上，发过去的消息全部消失**，
而且要等到别的原因恰好把 socket 弄断才会恢复。

实测（新增测试，让假服务器保持连接但不再回 `op=11`）：修前
`fake.connections` 恒为 1，即**永不重连**——适配器一直停在"已连接"。

## 2. 两处必须一起改

只加 ACK 检查**不够**，这是本片最容易做错的地方：

心跳跑在**独立 task** 里，而收回环的清理是这样的：

```python
try:
    await self._receive_loop(ws, token)
finally:
    heartbeat.cancel()
    with suppress(asyncio.CancelledError, Exception):
        await heartbeat        # ← 把心跳的异常吞掉了
```

`_receive_loop` 正阻塞在一个**可能已经死掉**的 socket 上。心跳抛出的
`_SessionFailure` 待在它自己的 task 里，被上面那个 `suppress` 吃掉，
而收回环永远不会返回——**加了检查也不会生效**。

所以修法必须让两者**竞速**（谁先结束谁赢）：

```python
receive = asyncio.create_task(self._receive_loop(ws, token))
try:
    done, _pending = await asyncio.wait(
        {receive, heartbeat}, return_when=asyncio.FIRST_COMPLETED
    )
    for task in done:
        task.result()          # 心跳失败在这里重新抛出
finally:
    for task in (receive, heartbeat):   # 两个都要取消
        task.cancel()
        with suppress(asyncio.CancelledError, Exception):
            await task
```

`_heartbeat_loop` 侧：

```python
while True:
    await asyncio.sleep(interval_s)
    self._heartbeat_ack.clear()
    await ws.send(json.dumps(heartbeat_frame(last_seq=self._last_seq)))
    try:
        async with asyncio.timeout(interval_s):
            await self._heartbeat_ack.wait()
    except TimeoutError as exc:
        raise _SessionFailure("heartbeat_timeout") from exc
```

三处细节都是刻意的：

1. **ACK 在每次发送前 `clear()`**：不清的话上一个间隔迟到的 ACK 会让下一次等待
   立刻通过，等于检查形同虚设（**这条正是 MUT1 攻击的点**）。
2. **两个 task 都取消**：只取消 `heartbeat` 的话，每次重连都漏一个仍阻塞在旧
   socket 上的收回 task。
3. **`task.result()` 重新抛出**：`asyncio.wait` 不传播异常，必须显式取出；
   否则心跳失败又被静默。

## 3. 为什么这条一直没被发现

`_receive_loop` 有 5 条出口，假服务器只覆盖了其中 2 条：

| 出口 | 覆盖 |
|---|---|
| `OP_DISPATCH` → 处理事件 | ✅ 大量 |
| `OP_HEARTBEAT` → 立刻回应 | ❌ 假服务器从不**发** `op=1` |
| `OP_RECONNECT` / `OP_INVALID_SESSION` → 丢序号重连 | ❌ 从不发 `op=7`/`op=9` |
| `OP_HELLO` / `OP_HEARTBEAT_ACK` → 忽略 | ⚠️ 只发 `op=11`，且**从不检查** |
| 未知 opcode → 记日志继续 | ✅（`hello_after_ping` 用 `op=99`） |

即"枚举出口、逐条问哪个没人走过"的第 5 次命中——与 6.128/6.129/6.130/6.132 同形。

## 4. 验证

新增 `tests/test_qq_adapter.py::test_an_unacknowledged_heartbeat_drops_a_half_dead_connection`：
假服务器 `heartbeat_interval_ms=50` + `ack_heartbeats=False`（新开关），
断言 `fake.connections >= 2`（**真的重连了**）且新会话 `connected is True`。

- 修前：**红**（`condition not met before the deadline`，`connections` 停在 1）；
- 修后：**绿**。

**MUT1**（把 `await self._heartbeat_ack.wait()` 换成不等）：
只让这一项转红、其余 **72 项不受影响**——证明是 ACK 等待在承重，且范围准确。

**回归**：`test_qq_adapter.py` + `test_qq_protocol.py` **214 项全绿**，
其中 5 项重连/掉线用例（`reconnect`/`drop`/`lost`/`backoff`）全过，
证明 `asyncio.wait` 重构没有破坏正常掉线与退避路径。

## 5. 未做

- **未做真机半死连接演练**：真实 NAT 超时/分区无法在测试房里稳定复现，
  本片用"服务器保持连接但不回 ACK"作为等价形状。
- 未处理 `OP_HEARTBEAT`（服务端要求立刻心跳）：仍未覆盖，但**不是**本片范围，
  且服务端主动要求心跳时我们至少仍在发。
- 未给 `heartbeat_timeout` 单独计数：它走既有 `_fail()` 记账路径。
- 未改 `heartbeat_interval_ms`（服务端给什么用什么，50ms 只是测试值）。
