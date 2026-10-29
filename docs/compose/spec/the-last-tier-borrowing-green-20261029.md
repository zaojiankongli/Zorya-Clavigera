---
feature: 第四个档位也在借全绿的字——`--fast` 跑 10 道门、一条旅程都不跑
status: done；四档四个标记，门数/旅程数改为断言
updated: 2026-10-29
---

# P-371 最后一个能借绿字的档位

## 1. 上一轮的边界

> **`--fast`（只跑 GATES、不跑旅程）仍然打全绿标记——我没改它**……**它同样不跑 13 条旅程，这一点仍然是
> 「全绿」这个词的边界。**

上一轮我把 `--light` 修好了，**把 `--fast` 留在原地并写成了边界**——这正是我这一整个会话反复批评的那种
「记下来就等于处理了」。这一轮把它做完。

## 2. 改法：四档四个标记

```python
if tier == "light":      return f"VERIFY_TREE_LINT_OK {count} gate(s)"
if tier == "gates":      return f"VERIFY_TREE_GATES_OK {count} gate(s)"
if tier == "structure":  return f"VERIFY_TREE_STRUCTURE_OK {count} gate(s)"
return                        f"VERIFY_TREE_OK {count} gate(s)"
```

`--fast` 现在打 `VERIFY_TREE_GATES_OK`，并在下面多一行：

```
NOT a full green: the 13 journeys were NOT run -- this run is the gates half only.
```

## 3. 实测

```
$ uv run python scripts/verify_tree.py --fast
tree time: 1096.6s for 10 step(s); slowest: pytest 903.5s, eval_all 139.5s, …
VERIFY_TREE_GATES_OK 10 gate(s)
NOT a full green: the 13 journeys were NOT run -- this run is the gates half only.
```

**注意它是 10 步、不是 15**——见 §4。

## 4. 顺手又抓到自己的一个数字错误

我在测试的 docstring 里写「15 gates run」「`VERIFY_TREE_OK 15 gate(s)`」，**而 `GATES` 是 10 条**：

```
GATES    = 10   (ruff, pytest, doc_claims, shell_lint, shell_build, acceptance_smoke,
                 gateway_qq_channel, sealed_boot, vault_conversion_crash_windows, eval_all)
JOURNEYS = 13
full     = 23
```

**15 是旧树的数字**（10 门 + 当时 5 条旅程）。我把「以前打印过的 15」当成了「门数」。

修法不是把那两个数字改对，**而是让它们被断言**：

```python
assert len(module.GATES) == 10
assert len(module.JOURNEYS) == 13
```

**一条「docstring 里的数字必须等于列表长度」的断言**，比我在两处各写一次 `15` 可靠。

## 5. 边界

- **`--perf` 仍然可以把 perf 组接在任意档位后面**：接在 `--fast` 上时标记仍是 `GATES_OK`，**但那时它跑了
  perf 组**——标记只描述「旅程有没有跑」，不描述「perf 组有没有跑」。
- **`--light` / `--structure` / `--gates` 三档的免责句都是手写文本**：门只断言它们存在，**不检查它们说的
  条数是否等于当次的 `len(JOURNEYS)`**（`--gates` 那行用了 f-string，`--structure` 那行是硬编码）。
- **没有第四种「半绿」形态的检查**：这一片只覆盖了已知的三档；**将来新增档位不会被自动拦**。
- **agnes 生成仍 503 队列满**；**音频路线仍等你的决定**。