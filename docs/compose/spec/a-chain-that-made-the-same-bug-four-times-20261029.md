---
feature: 标记改成查表——未知档位不再默默继承全绿
status: done
updated: 2026-10-29
---

# P-372 一条 if 链把同一个 bug 生成了四次

## 1. 四次，同一个形状

| 片 | 谁借了全绿 | 怎么修的 |
|---|---|---|
| P-330 / P-353 | `--structure`（8 门，不跑 pytest/eval_all） | 给它自己的标记 |
| P-370 | `--light`（1 门 ruff） | 给它自己的标记 |
| P-371 | `--fast`（10 门，0 条旅程） | 给它自己的标记 |

**四次修的是同一个东西，因为四次面对的是同一个结构**：

```python
if tier == "structure":
    return f"VERIFY_TREE_STRUCTURE_OK {count} gate(s)"
return f"VERIFY_TREE_OK {count} gate(s)"      # ← 所有没写分支的档位都落到这里
```

**`return` 是兜底。** 每加一个档位，只要没人记得补分支，它就**自动获得**了「树是绿的」这句话。

上一片我在边界里写「**将来新增档位不会被自动拦**」——**那正是这个结构的下一次。**

## 2. 改成查表

```python
TIER_MARKERS: dict[str, str] = {
    "light": "VERIFY_TREE_LINT_OK {count} gate(s)",
    "gates": "VERIFY_TREE_GATES_OK {count} gate(s)",
    "structure": "VERIFY_TREE_STRUCTURE_OK {count} gate(s)",
    "full": "VERIFY_TREE_OK {count} gate(s)",
}

def verdict_marker(*, count: int, tier: str = "full") -> str:
    try:
        template = TIER_MARKERS[tier]
    except KeyError:
        raise KeyError(
            f"unknown tier {tier!r}: add it to TIER_MARKERS with a marker that names what"
            " it actually ran. A missing entry must not fall through to the full marker."
        ) from None
    return template.format(count=count)
```

**查表没有兜底。** 加档位忘了登记 → `KeyError`，**在第一次跑的时候就炸**，而不是安静地说树是绿的。

## 3. 三条断言

```python
with pytest.raises(KeyError, match="unknown tier"):
    module.verdict_marker(count=3, tier="tier_nobody_declared")
assert set(module.TIER_MARKERS) == {"light", "structure", "gates", "full"}
assert len({module.verdict_marker(count=1, tier=t) for t in module.TIER_MARKERS}) == 4
assigned = set(re.findall(r'tier = "([a-z]+)"', source))
assert assigned <= set(module.TIER_MARKERS)
```

最后一条是**从源码里读出 `main()` 真的赋过哪些档位**，再和表比对——**它拦的是「有人加了第五档但没登记」**，
而不是「有人改了常量」。

## 4. 边界

- **`--perf` 仍然可以接在任意档位后面**：接在 `--fast` 上时标记仍是 `GATES_OK`，**而那次跑了 perf 组**。
  **标记描述「旅程有没有跑」，不描述「perf 组有没有跑」**——这一点仍未解决。
- **`assigned` 那条用的是正则**：`tier = "..."` 换一种写法（比如常量）就抓不到。**它能拦常见情形，不是保证。**
- **三档的免责句仍是手写文本**：门只断言它们存在，**不检查条数是否等于当次 `len(JOURNEYS)`**。
- **`--structure` 的免责句写的是「the browser journeys」而不带数字**——**它没有数字可以过期，也没有数字可以核对**。
- **agnes 生成仍 503 队列满**；**音频路线仍等你的决定**。

## 5. 实测（2026-10-30 补）

```
$ uv run pytest ../tests/test_verify_tree_gate.py -q
27 passed in 0.25s

$ uv run ruff check scripts/verify_tree.py ../tests/test_verify_tree_gate.py
All checks passed!                                  # ruff 0.16.8

$ uv run python scripts/verify_tree.py --light
tree time: 0.0s for 1 step(s); slowest: ruff 0.0s
VERIFY_TREE_LINT_OK 1 gate(s)
NOT a green: this tier runs ruff ONLY -- pytest, the shell build, the
boot/gateway/vault gates and every journey were NOT run.
```

查表本身也被直接读了一遍（模块级探针，不经过 CLI）：

```
tiers: ['full', 'gates', 'light', 'structure']
gates 10 journeys 13 perf 1
light     -> VERIFY_TREE_LINT_OK 1 gate(s)
gates     -> VERIFY_TREE_GATES_OK 1 gate(s)
structure -> VERIFY_TREE_STRUCTURE_OK 1 gate(s)
full      -> VERIFY_TREE_OK 1 gate(s)
KeyError: "unknown tier 'fast': add it to TIER_MARKERS with a marker that
names what it actually ran. A missing entry must not fall through to the
full marker."
```

**探针里的 `fast` 不是一个写错的键，而是故意敲的一个不存在的档位。** `--fast` 在
`main()` 里登记的档位名是 `"gates"`（见表里的键），所以 `'fast'` 只有一种可能的结果——
`KeyError`。它证明的是**第四档当初能借到绿字的那条路（没写分支就落到最后一行）现在没有了**。
