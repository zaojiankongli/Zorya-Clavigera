---
feature: holder-emitter-swap
status: U3 关闭——swap() 已是生产 API 并被测试；read-loop 重挂是第二层保障
updated: 2026-10-19
baseline: HEAD 2724f2b + 本片改动
---

# U3 收口：holder 迁移 emitter 的正确写法 = `CoreContextHolder.swap()`

## 1. 设计当时的问题

`privacy-vault-conversion-design-20261019.md` U3：

> `holder` 迁移 emitter 的正确写法未知。`ctx._emitters` 是私有列表，
> 连接的 `_push` 闭包绑定在创建它的那次 `create_ipc_app` 调用上。
> **没有**读到一个现成的"迁移"API；`adopt_emitters` 是本文的建议，不是现状。

## 2. 现状（S2a/S2b 已落地，本轮核对并补测）

- `CoreContextHolder.swap(current)`（`ipc/server.py:394`）就是那个 API：
  保存 previous、安装 current、把 `previous._emitters` 逐个 `add_emitter` 到 current，
  然后清空 previous。`add_emitter` 去重，所以重复 swap 幂等；`remove_emitter` 容忍不存在。
- 生产调用点：`SealedBoot.complete()` → `self._holder.swap(runtime.ctx)`（`app.py:1309`）。
- **第二层保障**：WS 读循环每收到一条消息都重新读 `holder.current`，
  若与 `attached` 不同就 `remove/add_emitter`（`server.py:501-508`）。
  即便某条路径绕过 `swap()` 直接改 `holder.current`（测试里就这么做），下一帧也会把 emitter 挂回去。

## 3. 缺的是什么：没有测试打过 `swap()` 本身

`tests/test_ipc_context_holder.py` 原有的那条「swap 下 socket 存活」用的是
`holder.current = after`，只覆盖了读循环的重挂路径；**生产真正调用的 `swap()`
没有任何测试**（`SealedBoot` 的单测里没有 open socket 断言事件迁移）。本轮补：

1. `test_swap_moves_live_emitters_and_is_idempotent`：`swap` 后 previous 清空、
   current 收到 emitter；重复 swap 不重复；再 swap 回来时跟着当前 context 走。
2. `test_swap_under_an_open_socket_keeps_commands_and_the_emitter`：真 WS 打开时
   `swap()`，之后命令跑在新 context，且 emitter 只在新 context 上（旧 context 0 个）。

`tests/test_ipc_context_holder.py`：**5 passed**（原 3 + 2）。

## 4. 结论与设计更正

- U3 的「正确写法未知」已过期：`swap()` 是 S2a 的实现，S2b 的 `complete()` 在生产调用；
  设计里建议的 `adopt_emitters` **不需要**另造。
- 两层保障（swap 主动迁移 + 读循环惰性重挂）都有测试；幂等性由 `add_emitter` 去重保证，
  本轮也显式断言。

## 5. Verification

```text
uv run pytest -q -c pytest.ini ../tests/test_ipc_context_holder.py
  5 passed in 1.00s
uv run ruff check ../tests/test_ipc_context_holder.py
  All checks passed
```

全量 pytest 见汇总回填。

## 6. 诚实边界

- 新测试断言 emitter **挂在哪个 context**；没有构造「swap 后由新 context 主动 emit 一帧、
  客户端真的收到」的异步形状（TestClient 的同步 WS 与 app 线程需要 portal 才做得到）。
  读循环重挂路径由既有测试覆盖，两者合起来才是完整链路。
- 不涉及 `ctx._emitters` 私有列表的封装（S2a 已按 `add_emitter/remove_emitter` 的既有
  接口使用；没有新增公开 API）。
