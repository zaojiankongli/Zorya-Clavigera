---
feature: KNOWN FAILURE——让一道红着的证明被人看见，而不是被改绿
status: done
updated: 2026-10-28
---

# P-307 一个「已知会失败」的成员

## 1. 它要解的是一道死结

`privacy_restore_drill.py` 是「隐私库不加密」这个**真实缺陷**的诚实证明。它有三种归宿：

| 选项 | 后果 |
|---|---|
| 保持不进门 | **没人跑**，红着的证明等于不存在（P-301 之前的状态） |
| 改绿 | **撒谎**——缺陷还在，证明却说好 |
| 进门且如实红 | `--quick` **永久红**，所有真正的红都被淹没 |

三条路都堵死。缺的是第四种表达：**这道证明应该在每次运行里被看见，但不该让门禁失败。**

## 2. 实现：`known_failure` 字段

```python
PerformanceSpec(
    "privacy-restore-drill", "privacy_restore_drill.py", ...,
    known_failure=(
        "privacy mode does not encrypt state.db, and a staged restore is"
        " consumed while the vault is sealed"
    ),
)
```

校验（`__post_init__`）两条，防的是「把两种东西混起来」：

- **必须有原因**：没有理由的已知失败，就是给一个红着的门盖章。
- **必须是 gating 成员**：不 gate 的测量项本来就拦不住门，再标成已知失败只会把两个类别搅浑。

`perf_all.py` 的三处改动：

1. 失败分支里优先判 `known_failure` → 收进 `known_failures`，**不进 `failures`**（不 gate）；
2. 汇总时**先**打印 `KNOWN FAILURES (n): 名字: 原因`；
3. OK 行带括号：`PERF_ALL_OK (1 known failure(s), see above)`。

**第 3 条是关键。** 只打印 `PERF_ALL_OK` 而内部有已知失败，就是本仓库一直在防的那种
「令人安心的半真话」。

## 3. 实跑

```
$ uv run python scripts/perf_all.py --only privacy-restore-drill
[ FAIL ] privacy_restore_drill.py set password -> backup -> restore under a privacy vault  (13.5s)
         exit=1
         |   "failures": [
         |     "live_db_is_encrypted",
         |     "restore_deferred_while_sealed"
         |   ]
         KNOWN FAILURE: privacy mode does not encrypt state.db, and a staged restore is consumed while the vault is sealed

ran 1 step(s) in 13.5s
KNOWN FAILURES (1): privacy-restore-drill: ...
PERF_ALL_OK (1 known failure(s), see above)
exit=0
```

`[ FAIL ]` 仍在、原因写在旁边、OK 行带着括号——**三层都不会让人读错**。

## 4. 负对照（这一步决定它是机制还是安慰剂）

把 drill 改成**假装通过**（`if False and not report["ok"]`）：

```
[  ok  ] privacy_restore_drill.py ...  (27.8s)
PERF_ALL_OK            <- 括号消失，已知失败计数归零
exit=0
```

**它按脚本的真实结果切换**，不是无条件吞掉失败。恢复后重新回到 `(1 known failure(s))`。

## 5. 它的长期行为（有意设计）

当「隐私库设密码时转换」真的落地那天，这个 drill 会**自己变绿**，`known_failure` 就变成
一个不再触发的声明。那时**如果有人把它改回红的**（缺陷回归），它会**立刻变成 gating 失败**
——因为 `known_failure` 只解释「现在为什么红」，不豁免「以后为什么红」。

（严格说：字段本身不会自动过期，红回来时仍被当作已知失败放行。**这是这个机制的真实弱点**，
见 §6。）

## 6. 边界

- **`known_failure` 不会自己过期**：缺陷修好又回归，它仍然放行。**没有**「已知失败必须带到期日/
  工单号」的约束，也没有测试在它过期后变红。这是这一段最大的缺口。
  补了一道**弱的**护栏：`test_every_known_failure_names_the_wrong_behaviour` 要求理由里必须
  出现「does not / is not / never / while / cannot」这类**描述错误行为**的措辞。
  负对照（把理由换成 "privacy is in a bad state and should be fixed"）：
  ```
  AssertionError: privacy-restore-drill declares a known failure without naming the
  wrong behaviour: 'privacy is in a bad state and should be fixed'
  -- say what the code does that it should not
  ```
  **它不能读日历**，只能保证下一个人从理由里看得出「现在不对劲的是什么」。
- **只登记了 1 个**：评审里若还有别的「红着但没人看」的证明，本片没找。
- **JSON 报告里没有这个类别**：`build_performance_run_report` 的 `summary` 仍只统计
  pass/fail/skip/missing，`known_failures` **不在机器可读报告里**——只有人类可读的 stdout。
  修复它是下一步，本片没做。
- **无真机**：进程级。