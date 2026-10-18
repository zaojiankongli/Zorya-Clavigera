# `{"limit": "abc"}` 曾经是一个「Core 出了故障」，而不是「你请求写错了」

日期：2026-10-18（本目标第 46 回合）
本片性质：一个 IPC 输入校验缺口 —— 10 处同样的写法
状态：已修最高价值的两处 + 抽出共享助手；双向控制通过

## 1. 起因：去找「注册了但没人测」的命令

先把 146 条 IPC 命令按「壳有没有调用」「测试有没有覆盖」两个维度过了一遍：

```text
没有壳调用者 : 78 / 146
既没壳调用也没测试 : 2 条（metacog.claims、agreement.add）
```

两条都**确实接在生产上**（`app.py` 里 `metacog=` / `activity=` 都赋值了），
所以不是死代码，只是**没人测**。

## 2. 读这两条的时候发现的真缺陷

`metacog.claims` 的 handler：

```python
claims = await ctx.metacog.last_claims(limit=int(envelope.payload.get("limit", 10)))
```

`limit` **直接来自 IPC payload**，`int()` 之后**没有上界**。实测：

| 输入 | 修前 |
|---|---|
| `{"limit": "abc"}` | **ValueError 逃出 handler** |
| `{"limit": 1000000000}` | **接受，直接进 `LIMIT :lim`** |
| `{"limit": -5}` | 接受（SQLite 容忍负数） |

`"abc"` 那条尤其值得说清楚：dispatcher **有**兜底 catch，所以 session 不会挂，
但客户端收到的是

```text
internal_error: command failed
```

而 Core 日志里记的是 `ipc handler failed: metacog.claims` 和完整 traceback。
**一个调用方能自己修好的请求格式错误，被报成了 Core 的故障，还按故障记录。**

## 3. 这不是一处，是 10 处

```text
memory.py:25   limit=int(envelope.payload.get("limit", 8))
memory.py:96   limit=int(envelope.payload.get("limit", 10))
memory.py:110  limit=int(envelope.payload.get("limit", 8))     ← 这一处有 try/except
project.py:192 limit=int(envelope.payload.get("limit", 50))
self_model.py:91/92/96  int(envelope.payload.get(...))
autonomy.py:582 pending_tools=int(...)
conversation.py:71 limit = int(... or 100)
```

**只有 `memory.py:110` 一处做了校验**（`try/except` → `invalid_request`），
其余 9 处都会抛。

## 4. 修法：一个返回 envelope 而不是抛异常的助手

新增 `ipc/handlers/payload.py`：

```python
limit, error = bounded_int(envelope.payload, "limit", default=10)
if error is not None:
    return error
```

**刻意不抛异常**：IPC handler 的职责是**每个请求都给一个格式正确的 envelope**，
一个抛异常的助手只是把同一个问题往上一帧挪。

上界取 `MAX_LIMIT = 500`，因为这些值最终会进渲染或 prompt。

已改的三处（`memory.py` 全部 `limit` 站点）：
`memory.search`、`metacog.claims`、`evidence.recent`。
其中 `evidence.recent` 本来已有校验，**但它没有上界**（负数也收），
现在也走同一个助手。

## Verification

| 项 | 结果 |
|---|---|
| 新用例 | **13 passed**（`tests/test_ipc_payload_bounds.py`） |
| + IPC dispatch / 分层门 | **19 passed** |
| lint | `All checks passed!` |
| 全量 pytest | 见下 |

修复后实测：

```text
{"limit": "abc"}        -> error（invalid_request）
{"limit": 1000000000}   -> error（invalid_request）
{"limit": -5}           -> error（invalid_request）
{}                      -> cognition.state（默认值仍然work）
```

### 可证伪性（GREEN/RED/GREEN/RED/GREEN，实测）

- 把 handler 改回 `int(...)` → **转红**
- 只删掉上界检查（保留下界）→ **转红**

两条控制分别钉住「校验存在」和「上界存在」，不是一条断言覆盖两件事。

## 未做（写明）

- **只改了 `memory.py` 的三处**。`project.py`、`self_model.py`、
  `autonomy.py`、`conversation.py` 里还有 7 处同样的裸 `int()` **没有改** ——
  它们的行为与修前三处一致（会抛 ValueError → internal_error）。
  助手已经就位，改它们是机械工作，但**没有验证过就不算完成**。
- **`agreement.add` 仍然没有测试**（本片只处理了 `metacog.claims`）。
- **`MAX_LIMIT = 500` 是选的，不是测出来的**：没有量过「多少条 claim 进 prompt
  会超预算」。
- 没有给 dispatcher 加「handler 抛 ValueError 时映射成 invalid_request」的兜底
  —— 那会掩盖真正的编程错误。
