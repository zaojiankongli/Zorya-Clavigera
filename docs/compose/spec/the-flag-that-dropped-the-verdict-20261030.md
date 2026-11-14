---
feature: `--allow-skips` 把结论丢掉了；perf 的账被 elif 链吃掉
status: done；跳过的工作必须被计数、并印在结论之上，不论是否被接受
updated: 2026-10-30
---

# P-375 一个把结论丢掉的旗标

## 1. 我从哪条边界出发，先撞到了什么

P-374 §7 留了这条：

> **名字是「当次列表的样子」，不是「当次真的跑了什么」**：`--light` 那句数的是 `GATES` 里
> 不在 `LIGHT` 里的步数——**它假定 `LIGHT ⊆ GATES`**，今天为真，**但没有被断言**。

补这条断言之前，我把 `verify_tree.py` 里所有「读一次就被丢掉的事实」过了一遍，
**在同一族里撞到两个更大的洞**。这一片两条都补，最后回到出发点那条断言。

## 2. 第一个洞：`--allow-skips` 不是「接受」，是「丢掉」

```python
elif verdict == "partial" and "--allow-skips" not in sys.argv:
    partial.append(detail)
```

`classify` 已经判了 `partial`（P-321：一道门自己印了 skip 标记，无论退出码，它没干活）。
这一行在**给了旗标时把结论扔在地上**：不记名字、不计数、不留一行。运行照样打到档位的
绿标记，于是**「有一次没人干的活」唯一的记录，是操作者记得自己敲过那个旗标**。

**这和本文件开头那段话是同一个错误**：

> Green overstated the tree. … **true about the commands and false about the tree.**

**而同一份文件早就为另一类跳过做过正确的事**——P-286 给 perf 组加了
`unverified: … this run did not exercise them`，并特意放在结论**之上**：

> A line under "OK" reads as a footnote; the same line above the verdict reads as a condition of it.

**操作者自己的旗标一直没有这一行。**

## 3. 第二个洞：perf 的账是 elif 链的第三级

```python
elif verdict == "partial" and "--allow-skips" not in sys.argv:
    partial.append(detail)
elif name == "perf_all_quick":       # ← 第三级：前一级匹配就永远到不了
    unverified = count_unverified(REPORT, started_at)
```

`--perf` 那一步若判成 `partial` 且没给 `--allow-skips`，第二级匹配、第三级永不执行：
**运行红了，而「N 个 perf 步被跳过」这个数从来没被取过**。P-286 把那一行搬到结论之上，
理由正是「红的时候它最有用」——**而它在红的路径上恰好不会出现**。

## 4. 改法：先记账，再判红绿

```python
elif verdict == "partial":
    (accepted if "--allow-skips" in sys.argv else partial).append(detail)

if name == "perf_all_quick" and verdict != "fail":
    unverified = count_unverified(REPORT, started_at)
```

账目从控制流里分出来。结论之上多一行（位置规则同 P-286）：

```
accepted: 1 gate(s) skipped work under --allow-skips (probe_skipping_gate) -- this run did not exercise them
VERIFY_TREE_LINT_OK 1 gate(s)
```

## 5. 前后对照（同一套 stub；旧模块从 `HEAD` 取出来跑）

stub：`LIGHT` / `PERF` 各换成一个「打印并退 0」的步骤，`count_unverified` 换成记录调用的桩。

```
OLD red run (--light --perf, perf 步 skipped): exit 1 | count_unverified calls: 0
                                               | 'unverified:' line present: False
NEW red run:                                   exit 1 | count_unverified calls: 1
    unverified: 2 perf step(s) skipped by the quick profile, 1 of them gating -- this run did not exercise them
    VERIFY_TREE_PARTIAL perf_all_quick (skipped work is not a pass)

OLD --allow-skips: exit 0 | 'accepted:' present: False | green marker present: True
NEW --allow-skips: exit 0
    accepted: 1 gate(s) skipped work under --allow-skips (probe_skipping_gate) -- this run did not exercise them
    VERIFY_TREE_LINT_OK 1 gate(s)
```

旧模块那两行是**负对照**：同一套 stub，改前的代码不记账。
（`--allow-skips` 那次旧模块「提到门的名字」是**回声**——门的最后一行输出本来就会被打出来。
**那正是问题：回声不是记录。**）

## 6. 回到出发点：`LIGHT ⊆ GATES`

`--light` 那句数的是 `GATES` 减 `LIGHT`，所以 `LIGHT` 必须是 `GATES` 的子集。
今天靠 `LIGHT = [GATES[0]]` 的位置关系为真，**没有任何断言**。新门把它固定住，并要求 `LIGHT` 非空。

## 7. 门

```
$ uv run pytest ../tests/test_verify_tree_gate.py -q
34 passed in 0.65s

$ uv run ruff check src ../tests scripts ../scripts
All checks passed!                                  # ruff 0.16.8
```

新增四条断言：`--allow-skips` 下有名字、有计数、且在绿标记**之上**（无旗标时仍然红、
且不印绿标记）；红运行仍取 perf 的账（负对照写在 docstring 里）；`LIGHT ⊆ GATES`。

## 8. 边界

- **`--allow-skips` 仍然是「接受」**：这一片没有把它变成红，只是**让被接受的东西留下来**。
- **`accepted` 那行只数名字，不数「跳过了多少工作」**：`classify` 只知道「这道门印了 skip
  标记」，不知道它跳了几步（那是 `perf_all` 的 `partial: N step(s) skipped`）。**这一层没有被测。**
- **`failed` 从来不受旗标影响**——这一点没有被断言，只是这一片没有改动它。
- **`count_unverified` 的 mtime 栅栏（P-286）没有被这一片覆盖**：桩替换了它，
  「报告比这次运行旧就不算数」仍然只有它自己的 docstring 与 perf 的真实运行作证。
- **agnes 生成仍 503 队列满**；**音频路线仍等你的决定**。
