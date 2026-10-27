---
feature: 两次假缺口：我的检测方法有系统偏差，而接线其实是完整的
status: done（结论：无缺口；记录方法错误）
updated: 2026-10-28
---

# P-304 我两次「找到缺口」，两次都是我的方法错了

## 1. 这一片想做什么

上一轮说要去核对「壳与 Core 之间其他实现了但从未被真实触发的路径」。
于是我先要一张**「壳发了哪些命令、Core 有没有对应 handler」**的表。

## 2. 第一次假缺口：字面量搜索

做法：把壳里 `send("x")` / `request("x")` 的命令名抓出来，去 `tests/` + `e2e_*.py` +
`verify_*.py` 里搜字面量，搜不到的算「没有覆盖」。

结果：**8 个命令没有覆盖**，其中 `tool.reject` 最可疑——它是模型工具审批的**拒绝出口**，
而 `tool.approve` 有测试。我几乎要写一个「reject 无测试」的切片。

**然后我去读那个测试文件，第一屏第一行就是：**

```python
async def test_tool_approval_and_reject(store, events, tmp_path: Path) -> None:
    ...
    rej = await tools.reject(prop["operation_id"])            # reject 被测了
    notes = list((tmp_path / "notes").glob("*.json"))         # 而且断言它没写文件
    assert notes == []
    dup = await tools.propose(...)                            # 还断言重复 idempotency 不重执行
    assert dup["duplicate"] is True
```

**它不但有测试，而且是那一类好测试**：验证了「拒绝真的没有副作用」「拒绝被记住」
「拒绝后重复请求不会悄悄执行」。

我的 grep 查的是**字面量 `"tool.reject"`**，而测试调用的是**方法 `tools.reject(...)`**。
命令名在测试里根本不会以字符串出现——**我的检测器天生看不见方法调用**。

## 3. 第二次假缺口：我连 handler 的注册方式都猜错了

换了个问法：「壳发出的命令，Core 有没有 handler？」

我拿字面量去 `core/src/sora/ipc/handlers/*.py` 里搜，结果 **119 个「没有 handler」**——
包括 `conversation.send`、`backup.create`、`vault.unlock` 这些**显然存在**的命令。

原因：handler 是通过 `CommandType.X: func` 注册的，**不写字符串**。

## 4. 正确的做法

用协议枚举把 `CommandType.MEMBER` 解析回字符串：

```
resolved registered commands: 178
shell sends with NO registered handler: 0
```

**零缺失。壳的 125 个命令，全部有 handler。**

## 5. 这一片真正的产出

**没有缺口。** 接线是完整的。

比这个结论更有用的是**两条方法教训**：

1. **`grep` 字符串命令名看不见方法调用**。测试通常调用的是 `store.reject()`，
   不是 `"tool.reject"`。凡是要判断「有没有测试覆盖」，应当同时搜方法名与字面量，
   或者直接跑测试看收集到的用例。
2. **handler 注册是符号映射，不是字符串**。判断「命令有没有实现」必须经由
   `CommandType` 解析，而不是在源码里搜字面量——否则会把 119 条存在的命令判成缺失。

两次错误同型：**我拿一个便捷的文本搜索，去回答一个关于符号表的问题。**

## 6. 边界

- **「有 handler」不等于「行为正确」**：这一片只证明了接线完整，**没有**验证任何一条命令的
  语义。接线完整与功能正确是两件事。
- **没有做真正的「未触发路径」核对**：我原本想做的那件事（哪些已实现路径从未被真实触发）
  **这一片没做成**——两次检测都偏了，第三次才把「有 handler」这个更浅的问题答对。
- **没有新测试**：正确结论是「已有覆盖 + 接线完整」，所以没有可补的东西。
- **8 个「无字面量引用」的命令，已逐个查明全部有覆盖**（用正确方法复核）：
  - `retention.get` / `retention.set`：`test_retention_policy.py::test_the_commands_answer`
    **走真实 `handle_command`**，断言 `reply.type == "retention.state"` 与策略行——
    **IPC 层测试，不是方法级**。
  - `tool.reject`：`test_m1_tools.py::test_tool_approval_and_reject`，断言不写文件、
    拒绝被记住、重复 idempotency 不重执行。
  - `joint.status` / `model.profiles` / `presentation.get` / `project.status` /
    `relationship.get`：方法级引用均存在。
  两次「找到缺口」同一个原因：**grep 字面量看不见方法调用**。
- **仍然没有做成原定的事**：哪些已实现路径从未被**真实触发**（不是「有没有测试」，
  而是「测试有没有真的驱动它」）——这一片没答，只答了一个更浅的问题。