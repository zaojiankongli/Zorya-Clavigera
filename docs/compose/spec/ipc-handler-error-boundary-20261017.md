---
feature: ipc-handler-error-boundary
status: implemented; verification recorded in §Verification
updated: 2026-10-17
baseline: 未提交工作树
---

# IPC 处理器抛异常会**整条连接**断掉：一个坏命令带走整个会话

## 1. 缺陷

`ipc/server.py` 的读循环里，`handle_command` 是**裸 await**，而循环只捕
`WebSocketDisconnect`：

```python
while True:
    raw = await ws.receive_json()
    ...
    reply = await handle_command(ctx, envelope)   # 无 error boundary
    await ws.send_json(reply.model_dump(mode="json"))
except WebSocketDisconnect:
    return
```

任何 handler 抛出的异常都会**穿出读循环、关掉 socket**。客户端看到的是**连接掉了**：
没有 error 帧、不知道哪条命令失败、也不知道为什么。

实测（探针把 `health.get` 换成必抛的 handler，走真实 `create_ipc_app` + 真 WS）：

```text
after raising handler, connection FAILED: ClosedResourceError
```

注意这是**服务端异常**引起的断连，与"客户端主动断开"在日志里长得一样。

## 2. 为什么这条在本轮才够得着

它一直是可达的（任何 handler 的意外异常），但本轮之前更**容易**触发的入口刚被打开：
备份 handlers 直接调 store 层，而 store 层现在会在加密库 + sealed vault 时抛
（round 6/7 的修复让这条路径真实可达）。于是"点一下备份"就可能把 WS 打断。

## 3. 修法

在 `handle_command` 里加 error boundary：

```python
try:
    return await registered(ctx, envelope)
except Exception:
    logger.exception("ipc handler failed: %s", envelope.type)
    return make_error("internal_error", "command failed")
```

三个刻意的选择：

1. **不回显异常文本**。handler 异常可能带用户文本或路径，而这帧是发给客户端的。
   服务端用 `logger.exception` 留完整 traceback，诊断信息不丢。
2. **`except Exception` 而不是 `BaseException`**。Python 3.12 上
   `asyncio.CancelledError` 继承 `BaseException` 而非 `Exception`（已实测两行确认），
   所以关停与任务取消仍正常展开——这正是这里必须用 `Exception` 的理由。
3. **放在 `handle_command`，不放在读循环**。这条边界属于"命令分发"这件事，
   对 `handle_command` 的所有调用方（测试、脚本、WS 循环）一视同仁，而不是只在
   WS 这一条入口上打补丁。

## 4. 验证

新增 `tests/test_ipc.py::test_a_raising_handler_does_not_kill_the_connection`：

- 修前：`ClosedResourceError`，**连接死了**；
- 修后：先收到 `error/internal_error` 帧，**且同一条连接的下一条命令仍然正常**。

**MUT1**（在 `except` 里立刻 `raise` 回去）：只让这一项转红，失败形态回到原始的
`ClosedResourceError`——证明边界承重，且范围准确。

wire 契约核对：`ErrorPayload.code` 是自由字符串，且 `internal_error` 在
`gateway/http.py` 已是既有错误码；壳侧 `useCompanion.ts:321` 只读
`payload.message`（不 switch code），所以新码不会让壳解析失败。

**回归**：IPC + 其依赖（`test_ipc`、`test_ipc_dispatch`、`test_core`、
`test_backup_handlers_nonblocking`、`test_wire_care_backup`、`test_gateway`、
`test_event_seq`）**96 项全绿**；`test_ipc_dispatch` 的 AST 门（"`handle_command`
不许有按命令分支"）仍通过——它只拦 `envelope.type` 的比较节点，try/except 不触发。

## 5. 未做

- **没有**给每个 handler 单独加 try/except。这条边界是兜底，不是替代——
  handler 仍应自己返回结构化错误（如 `unavailable`/`bad payload`），
  兜底只为"意外"存在。
- 没有改壳侧的断连重试策略：本片只保证服务端不再**因为一条坏命令**而断。
- 真机 UI 上"命令失败后继续用"仍待人工确认（需要跑起来看）。
