---
feature: 标记把 perf 步算成了门——`--fast --perf` 说 11 门，实际是 10 门 + 1 个 perf 步
status: done；档位步数与 perf 组分开计数，perf 组自己一行
updated: 2026-10-30
---

# P-373 一个被算成门的 perf 步

## 1. 上一轮留下的边界，第三次出现

P-371 §5 与 P-372 §4 各写了一遍同一句话：

> **`--perf` 仍然可以接在任意档位后面**：接在 `--fast` 上时标记仍是 `GATES_OK`，
> **而那次跑了 perf 组**。**标记描述「旅程有没有跑」，不描述「perf 组有没有跑」**——**这一点仍未解决**。

**连续两片把它写成边界。** 这一片把它做完。

## 2. 它不只是「没说」，是数字错了

```python
if "--perf" in sys.argv:
    selected = list(selected) + PERF          # ← perf 组在这里并进 selected
...
print(verdict_marker(count=len(selected), tier=tier))   # ← 标记数的是合并后的步数
```

`--fast --perf` 于是打出 `VERIFY_TREE_GATES_OK 11 gate(s)`：**10 道门 + 1 个 perf 步**，
而 perf 步被算成了第 11 道门。**同一个缺陷这个文件自己在 P-286 记过一次**：

> A measured `--perf` run printed `VERIFY_TREE_OK 11 gate(s)` while 26 of the perf group's
> 39 selected steps were skipped … **true about the commands and false about the tree.**

## 3. 改法：档位自己的步数在 `--perf` 之前取

```python
tier_steps = len(selected)          # 档位自己的步数
extra_perf = perf_steps(sys.argv)   # --perf 追加的组，单独一份
selected = list(selected) + extra_perf
```

标记和三句免责句一起搬进纯函数 `verdict_lines(tier, steps, perf_ran)`——
**「哪一档、几步、有没有跑 perf」现在可以在这里被断言，而不是只能从一次真实运行里读**：

```
VERIFY_TREE_LINT_OK 1 gate(s)
NOT a green: this tier runs ruff ONLY -- ...
plus the perf group: 1 step(s) -- perf steps are NOT part of the 1 counted above
```

## 4. 顺手修掉的一处：`--light --structure`

`structure_only` 是一个**旗标**，`tier` 是一个**事实**。老代码的尾句判的是旗标：

```python
if structure_only:      # 旗标
    print("This run checked lint, docs, the shell build, and the boot/gateway/vault paths.")
```

两个旗标同时给时 `--light` 先判赢，于是**一次只跑 ruff 的运行，结尾印着「这次检查了 lint、
文档、壳构建、启动/网关/vault 路径」**。改成 `if tier == "structure":` 之后，
**说过什么和跑过什么重新对齐**。

## 5. 实测

**真实 `main()` 走完整条路**——把 `LIGHT` 与 `PERF` 各换成一个「打印并退 0」的步骤，
不等 20 分钟。第一次是探针（`--light --perf`）：

```
== ruff
   All checks passed!
== probe_perf_step
   PROBE_PERF_OK

tree time: 0.1s for 2 step(s); slowest: probe_perf_step 0.1s, ruff 0.0s
VERIFY_TREE_LINT_OK 1 gate(s)
NOT a green: this tier runs ruff ONLY -- pytest, the shell build, the boot/gateway/vault gates and every journey were NOT run.
plus the perf group: 1 step(s) -- perf steps are NOT part of the 1 counted above
EXIT 0
OLD-BEHAVIOUR-WOULD-BE VERIFY_TREE_LINT_OK 2 gate(s)      # 改前的读数
```

同一个探针不带 `--perf`：`tree time: 0.1s for 1 step(s)`、标记不变、**没有 perf 那行**。

**注意 `for 2 step(s)` 仍是两次。** 「这次跑了多少步」没有被改小 ✓——被改的只是
**标记里那个「门」字**。

那次探针现在是一条**可重复的测试**（`test_main_reports_the_perf_group_without_counting_it`，
stub 两个步骤，~0.2 s，不跑任何真实门）：

```
$ uv run pytest ../tests/test_verify_tree_gate.py -q
29 passed in 0.85s

$ uv run ruff check scripts/verify_tree.py ../tests/test_verify_tree_gate.py
All checks passed!                                  # ruff 0.16.8
```

新增的断言把两半都固定住：标记的数**等于档位步数**、**不等于** `GATES + PERF`，
跑了 perf 组时**必须**多出一行；另有一条源码断言禁止
`verdict_marker(count=len(selected)` 回来，此时 `selected` 里已经含 perf 步。

## 6. 边界

- **`--perf` 仍然可以接在任意档位后面**——现在它只是**被如实报出来**，不是被禁止。
- **perf 组自己跳过了什么，仍由 `count_unverified` 那句单独说**（P-286）——这一片没有动它。
- **`verdict_lines` 是纯函数，但 `main()` 仍是手写的串联**：门断言了这个纯函数的输出、
  源码里没有旧写法、以及一次 stub 过的真实 `main()` 运行；**它仍不是「任何调用点都对」的保证**。
- **三档免责句里的条数只有 `--gates` 那行是派生的**（`len(JOURNEYS)`）；`--light` 与
  `--structure` 那两行仍是手写文本——P-372 §4 的边界，**未解决**。
- **agnes 生成仍 503 队列满**；**音频路线仍等你的决定**。
