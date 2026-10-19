---
feature: assemble-runtime-ctx-completeness
status: U2 已审计并测试（后置接线不依赖「ctx 已完整」在运行前；真实装配断言完整）
updated: 2026-10-19
baseline: HEAD 24a5801 + 本片改动
---

# U2 审计：`assemble_runtime` 的后置接线会不会看到「半成品 ctx」？

## 1. 设计留下的问题

`privacy-vault-conversion-design-20261019.md` U2：

> `assemble_runtime` 抽出来之后，`run_forever` 里那些闭包/后置赋值
> （尤其 `steps.set_emitter(ctx.emit)`、`steps.set_success_observer(...)`、
> `ctx.runs/ctx.tools/ctx.committer`）有没有依赖「ctx 已经完整」这一前提——未逐一审查。

## 2. 逐项审计（读码，行号对应当前树）

| 后置接线 | 依赖 |
| --- | --- |
| `ctx = CoreContext(...)`（app.py:759，`runs=None, tools=None`） | — |
| `steps.set_emitter(ctx.emit)`（:849） | 只用 `ctx.emit`，**构造时就有**（context 本身就是 broadcaster，所以不能塞进构造器一次表达式） |
| `steps.set_success_observer(make_step_success_observer(engine, reflection))`（:853） | observer 只在**步骤完成**时触发；heartbeat/gateway 在 `start_runtime` 才启动，而它发生在 assembly 返回之后 |
| `ToolRuntime(conversations, ctx.emit, ...)`（:856） | 同 emitter，构造时可用 |
| `ctx.runs = runs` / `ctx.tools` / `ctx.committer`（:925-927） | 在 **return 之前**赋值；第一个消费者（gateway 启动、heartbeat tick、IPC 请求）都在 assembly 返回之后 |
| `await tool_runtime.refresh_visibility()`（:875） | 只读 tool_runtime 自身，不读 ctx 的后置字段 |

**结论：没有「运行中的闭包看到 None」的路径。** 唯一可能违反的窗口是
「步骤在 `set_success_observer` 之后、`ctx.runs` 赋值之前完成」——但此时没有任何
heartbeat/step 在跑（`start_runtime` 未调用），所以不可达。

sealed 路径同样成立：`complete_after_unlock` → `boot.complete()`（内部调
`assemble_runtime`）→ `start_runtime`，顺序与普通启动一致。

## 3. 测试（新增 `tests/test_assemble_runtime_ctx_completeness.py`，2 项）

1. **静态顺序**：在 `assemble_runtime` 函数体内断言
   `CoreContext(...)` < `steps.set_emitter(ctx.emit)` < `ctx.runs` < `ctx.tools` <
   `ctx.committer` < `return runtime`。
2. **真实装配**（tmp 数据根、offline provider、无网络）：跑
   `preflight_store → finish_store → assemble_runtime`，断言：
   - `ctx.runs/tools/committer` 都非 None；
   - `ctx.steps._emit.__self__ is ctx`（emitter 就是这个 context，不是别的/过期对象）；
   - `ctx.steps._success_observer` 非 None（C3.2 观察者接线在）。

## 4. Verification

```text
uv run pytest -q -c pytest.ini ../tests/test_assemble_runtime_ctx_completeness.py
  2 passed in 1.08s
uv run ruff check src ../tests
  All checks passed
```

全量 pytest 见汇总回填。

## 5. 诚实边界

- 测试钉住**当前的接线顺序与完整性**，不保证未来新增的后置接线不再引入依赖；
  新增接线时应继续用「消费者在 start_runtime 之后才启动」这一结构性理由，并在本文件更新表格。
- 没有启动 heartbeat/gateway 做端到端 tick（那会起真实服务）；这里验证的是
  「assembly 返回时 ctx 完整」这一前提。
- 不涉及 U9（`SORA_DB_KEY` 与保险库优先级，属产品决定）。
