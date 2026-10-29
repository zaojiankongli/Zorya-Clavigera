---
feature: 最后一处没有数字的免责句——`--structure` 从不说它没跑什么，`--light` 数不出数
status: done；三档的「没跑什么」都由列表派生，并用「增长列表」证伪
updated: 2026-10-30
---

# P-374 最后一处没有数字的免责句

## 1. 这条边界写在两片里，第三次出现

P-372 §4：

> **三档的免责句仍是手写文本**：门只断言它们存在，**不检查条数是否等于当次 `len(JOURNEYS)`**。
> **`--structure` 的免责句写的是「the browser journeys」而不带数字**——**它没有数字可以过期，也没有数字可以核对**。

P-373 §6 又抄了一遍。**「没有数字可以过期」听起来像优点，其实是缺陷**：
**没有数字，也就没有东西可以被核对**。

## 2. 两句话各自的问题

**`--light`**——把四件事**用手写名字**列出来，一个数字都没有：

```
NOT a green: this tier runs ruff ONLY -- pytest, the shell build, the
boot/gateway/vault gates and every journey were NOT run.
```

`LIGHT` 只有 ruff，所以「没跑」的其实是 **9 道门 + 13 条旅程**：那句话既没数出 9，
也没数出 13；而且它列的四个名字与 `GATES` 没有任何关系——**加一道门，这句话不会变**。

**`--structure`**——只说了它**检查了什么**：

```
This run checked lint, docs, the shell build, and the boot/gateway/vault paths.
```

它跳过了 **pytest 与 eval_all**（`STRUCTURE_EXCLUDED`）**以及全部 13 条旅程**，**一个字都没说**。
于是 `VERIFY_TREE_STRUCTURE_OK` 加上这句话，**是最后一处能把「结构那半过了」读成「树是绿的」的地方**。

## 3. 改法：数字从列表里长出来

```python
if tier == "light":
    skipped = [step for step in GATES if step not in LIGHT]
    lines.append(
        f"NOT a green: this tier runs ruff ONLY -- the other {len(skipped)} gate(s)"
        f" and the {len(JOURNEYS)} journeys were NOT run."
    )
if tier == "structure":
    excluded = [step for step in GATES if step[0] in STRUCTURE_EXCLUDED]
    names = ", ".join(name for name, _ in excluded)
    lines.append(
        f"NOT a full green: {len(excluded)} gate(s) ({names}) and the"
        f" {len(JOURNEYS)} journeys were NOT run; lint, docs, the shell build and the"
        " boot/gateway/vault paths were checked."
    )
```

**没有字面量可以过期**：数字全部来自 `GATES` / `LIGHT` / `STRUCTURE_EXCLUDED` / `JOURNEYS`。

## 4. 门也跟着改：从「源码里有这句话」改成断言渲染结果

旧的两条断言是**源码文本**检查：

```python
assert "NOT a green: this tier runs ruff ONLY" in source
assert "NOT a full green: the {len(JOURNEYS)} journeys were NOT run" in source
```

第一条**只要句子这样开头就为真**；第二条更弱——**它检查的是一段 f-string 的源码，
数字对不对它看不见**。现在断言渲染出来的行：

```python
notes = module.verdict_lines(tier="light", steps=1, perf_ran=0)
assert notes[1].startswith("NOT a green: this tier runs ruff ONLY")
assert f"the other {len(module.GATES) - len(module.LIGHT)} gate(s)" in notes[1]
assert f"the {len(module.JOURNEYS)} journeys" in notes[1]
```

## 5. 用「增长列表」证伪，而不是对字面量再抄一遍

**对字面量断言等于把数字抄了第二遍**——那是手写文本的另一个副本。所以新增的门
**把列表改长，要求渲染出来的行跟着变**：

```python
before = " ".join(module.verdict_lines(tier="gates", steps=1, perf_ran=0))
monkeypatch.setattr(module, "JOURNEYS", [*module.JOURNEYS, ("probe_journey", ["x"])])
after = " ".join(module.verdict_lines(tier="gates", steps=1, perf_ran=0))
assert before != after        # 硬编码的数字不会动
```

`--light` 那条同样把 `GATES` 加长。**硬编码的计数不可能同时通过这两条。**

还补了**反方向**的一条：**全绿那档必须沉默**。
已有断言全都朝「部分档要说自己没跑什么」，**没有一条说全绿不许挂免责句**——
于是「给每一档都印一句通用声明」能通过全部旧断言。

## 6. 实测

```
$ uv run python scripts/verify_tree.py --light
== ruff
   All checks passed!

tree time: 0.1s for 1 step(s); slowest: ruff 0.1s
VERIFY_TREE_LINT_OK 1 gate(s)
NOT a green: this tier runs ruff ONLY -- the other 9 gate(s) and the 13 journeys were NOT run.
```

四档的渲染结果（`steps=1`）：

```
light     | VERIFY_TREE_LINT_OK 1 gate(s)
light     | NOT a green: this tier runs ruff ONLY -- the other 9 gate(s) and the 13 journeys were NOT run.
structure | VERIFY_TREE_STRUCTURE_OK 1 gate(s)
structure | NOT a full green: 2 gate(s) (pytest, eval_all) and the 13 journeys were NOT run; lint, docs, the shell build and the boot/gateway/vault paths were checked.
gates     | VERIFY_TREE_GATES_OK 1 gate(s)
gates     | NOT a full green: the 13 journeys were NOT run -- this run is the gates half only.
full      | VERIFY_TREE_OK 1 gate(s)
```

**`--structure` 那两行是这一片的主要产出**：它第一次说出**它没跑什么**。

```
$ uv run pytest ../tests/test_verify_tree_gate.py -q
31 passed in 1.67s

$ uv run ruff check src ../tests scripts ../scripts
All checks passed!                                  # ruff 0.16.8
```

## 7. 边界

- **名字是「当次列表的样子」，不是「当次真的跑了什么」**：`--light` 那句数的是
  `GATES` 里不在 `LIGHT` 里的步数——**它假定 `LIGHT ⊆ GATES`**，今天为真，**但没有被断言**。
- **`count_unverified` 那句仍是独立的一句**（P-286），这一片没有动它。
- **增长列表证伪的是纯函数，不是 `main()`**：`main()` 只是「调用它」，
  那一点由 P-373 的 stub 测试覆盖。
- **免责句只说「没跑」，不说「跑的那些是否足够」**：`--structure` 仍然是 8 道门，
  **8 道门够不够代表「结构那半」是取舍，不是这一片能测的东西**。
- **agnes 生成仍 503 队列满**；**音频路线仍等你的决定**。
