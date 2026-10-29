---
feature: 一条会红的门，得留下能诊断的东西——以及 inner_space 的抖动率是 2/5，不是 0
status: done（诊断能力）；抖动本身仍未查清
updated: 2026-10-29
---

# P-349 红了的门什么都没留下

## 1. 起因

这一轮的整棵树又一次红在 `e2e_inner_space`（`VERIFY_TREE_FAIL e2e_inner_space`）。

**这是第二次**（P-345 那次也是红，当时我记成「抖动」）。但**屏幕上留下来的只有它最后一行标记**：

```
== e2e_inner_space
   INNER_SPACE_E2E_FAILED
```

而那条旅程有 68 个步骤、跑一分多钟。**「它红了」和「它为什么红」之间，什么都没有。**

## 2. 先量它到底多不稳

单跑三次：

```
run 1: exit=0 | … INNER_SPACE_E2E_OK 68 step(s) …
run 2: exit=0 | … INNER_SPACE_E2E_OK 68 step(s) …
run 3: exit=0 | … INNER_SPACE_E2E_OK 68 step(s) …
```

**单跑 5/5 通过**（含 P-345 的两次），**树内 2/5 失败**。所以：**不是旅程本身不稳，是树里的上下文。**

## 3. 能马上做的、也是更重要的那一步

**我修不了看不见的东西。** 先让失败留下证据：`verify_tree` 现在把**任何失败门的完整输出**写到
`dist/verify-failures/<gate>.log`：

```python
log = FAILURE_DIR / f"{name}.log"
log.write_text(
    f"gate: {name}\nargv: {argv}\nreturncode: {result.returncode}\n\n"
    f"--- stdout ---\n{stdout}\n--- stderr ---\n{result.stderr or ''}\n",
)
print(f"   ! full output: {log}")
```

**负对照（实跑）**：临时把 `--light` 那道门换成必然失败的命令 →

```
== ruff
   FAKE
   ! full output: …\core\dist\verify-failures\ruff.log
VERIFY_TREE_FAIL ruff

--- log:
gate: ruff
argv: ['python', '-c', 'import sys; print(...); sys.exit(1)']
returncode: 1

--- stdout ---
FAKE

--- stderr ---
```

**文件里有 gate、argv、返回码、stdout、stderr。** 恢复后 `--light` → `VERIFY_TREE_OK 1 gate(s)`。

**从下一棵树开始，任何一次红都会留下可读的现场。** 这一片没有解决抖动，但它把「再跑一次碰运气」
变成了「下一次失败可以查」。

## 4. 边界

- **抖动本身没有查清。** 我只有：单跑 5/5 通过、树内 2/5 失败、失败时只知道最后一行。**根因未知。**
- **没有在树里复现并抓到日志**：这一片的日志机制要到**下一次树内失败**才会第一次真正用上。
- **`dist/` 不进 git**：日志不会被保留在版本历史里，只在当次工作区。**下一次失败如果没人看，它就又消失
  了。**
- **我只验证了 `fail` 分支**：`partial` 分支（例如跳过）不写日志。**这是有意的**（partial 已经有自己的
  摘要），但**没有负对照**。
- **没有加超时或重试**：重试会把抖动藏起来，超时会掩盖慢；两者都不是本片要的。
- 无真机。