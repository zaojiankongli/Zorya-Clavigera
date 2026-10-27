---
feature: 已知失败也进机器可读报告——不只是给看 stdout 的人
status: done
updated: 2026-10-28
---

# P-308 让「已知失败」活到 stdout 之外

## 1. P-307 留下的缺口

P-307 让 `privacy-restore-drill` 以**已知失败**身份进门：每次运行都被看见，但不让门禁红。
但那个可见性**只存在于 stdout**：

```
KNOWN FAILURES (1): privacy-restore-drill: privacy mode does not encrypt state.db, ...
PERF_ALL_OK (1 known failure(s), see above)
```

`--json-out` 写出的报告里：`summary` 仍只统计 `pass/fail/skip/missing`，`known_failures` 一个
字都没有。**一个只读 JSON 的机器（CI、趋势脚本、下一个 agent）看到的是一份 `failed: 1` 的
报告，或者更糟——什么都看不出来。**

## 2. 改了四处

1. **结果行**加两个字段：`known_failure`（声明的理由）与 `known_failure_active`
   （这一行此刻真的是红的，而不只是「声明过」）；
2. **`gating_failures` 排除已知失败**：`FAIL && gates && !known_failure_active`；
3. **`summary` 加 `known_failures` 计数**；
4. **报告顶层加 `known_failures` 列表**（`{id, reason}`）。

第 2 条是关键：不改它，机器会看到「套件坏了」——而它没坏，是有一个**已知的**证明在红。

## 3. 实跑

```
$ uv run python scripts/perf_all.py --only privacy-restore-drill --json-out dist/p308.json
KNOWN FAILURES (1): privacy-restore-drill: privacy mode does not encrypt state.db, ...
PERF_ALL_OK (1 known failure(s), see above)

summary: {'selected': 1, 'passed': 0, 'failed': 1, 'skipped': 0, 'missing': 0,
          'gating_failures': 0, 'known_failures': 1}
known_failures: [{'id': 'privacy-restore-drill',
                  'reason': 'privacy mode does not encrypt state.db, and a staged
                             restore is consumed while the vault is sealed'}]
```

**`failed: 1` 与 `gating_failures: 0` 并存**——机器看到的是「有一行在红，那不是套件坏了，
原因在这里」。

## 4. 两分支对照（这一步决定它是不是在无条件放行）

```
ordinary failure -> gating_failures: ['cancel-latency']   known: 0
known failure    -> gating_failures: []                   known: 1
CONTROL_OK both branches distinguish
```

**普通成员失败，照样 gate；已知失败，不 gate 但被计数。** 两个分支分开走。

## 5. 一个既有测试被我改了（有意，且理由写在断言里）

`test_performance_run_report_preserves_quick_skip_and_gate_summary` 用 `==` 钉住整个
`summary` 字典——我加键它就会红。**这是好测试**（报告格式变了就该有人看见），所以我不是
删掉它，而是**在断言里写清新增的键为什么存在**，并补了一条新测试
`test_a_known_failure_reports_red_without_breaking_the_suite` 同时钉住两头：

- 行**仍然红**（`status == FAIL`、`known_failure_active`、理由含 "does not encrypt"）；
- 套件**不算坏**（`gating_failures == []`），**债务被点名**（`known_failures` 带 reason）。

## 6. 边界

- **`known_failure` 仍不会自己过期**（P-307 的缺口没变）：缺陷修好又回归，它照样放行。
- **报告消费者没有全部核对**：仓库里读 `--json-out` 的地方（趋势脚本、`compose_offline_*`）
  **我没有逐个确认它们会不会正确忽略新键**——新增键通常无害，但这是推断不是读数。
- **`schema_version` 没升**（仍为 1）。加了字段却不动版本，严格来说不妥；
  我选择不动是因为**只增不改**，但这是一个判断，不是事实。
- **无真机**：进程级。
## 7. 整棵树实测里的一条未解释 flake

这一轮 `verify_tree.py` 报 `VERIFY_TREE_FAIL e2e_inner_space`。pytest 是 `3971 passed`、
ruff 与其余 8 门全绿，**而本片没有碰任何壳代码**。

独立复跑：第一次 `INNER_SPACE_E2E_OK 68 step(s)`，随后连跑三次得到
`run1 OK / run2 FAILED / run3 OK`，再跑四次全 OK。

**确认它在波动，但触发条件没有定位**：失败那次没有留下日志，只有一张
`output/playwright/inner-space/failure.png`，而截图里的界面是正常的（无错误横幅、
68 步的断言在通过的运行里都绿）。

我没有「重跑到达绿就声称通过」。这条 flake **留作未解释项**——它不影响本片的结论
（本片改的是 `performance.py` 的报告字段与一条测试），但它意味着
**`e2e_inner_space` 的门在偶尔说谎，而我们还不知道该查哪里**。