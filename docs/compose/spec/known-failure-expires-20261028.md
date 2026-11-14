---
feature: 我自己造的那格绿会永不到期——known failure 现在带契约日期
status: done（含双向实测与负对照）
updated: 2026-10-28
---

# P-332 一条写在目录里的理由，能让一个真缺陷永远绿

## 1. 这是我自己造的问题

P-307/P-308 给 `perf_all` 加了 KNOWN FAILURE 机制：一个成员**明知是红的**，但把理由写进目录，
于是它被单独计数、每轮都被念出来，却不把整棵树染红。

当时的理由是对的：`privacy_restore_drill.py` 报的是真缺陷（隐私模式不加密 `state.db`），
而另外两条路都不行——『不跑它』等于没人看，『把它改绿』等于撒谎。

**但那个机制有一个洞，而且我在 P-307 的边界里自己写过：**

> `known_failure` **永不过期**（修好之后又回归的缺陷会一直绿）。

判据是 `known_failure_active = 有理由 且 这轮 FAIL`——**「有理由」是永真的**。所以：

- 如果有人修好了它，这格绿不会自己消失；
- 如果它修好**之后又坏了**，它还是绿；
- 没有任何时刻会有人被迫重新看一眼那句话。

**一个只写一次的抑制，就是永久抑制。** 这正是本会话一直在打的那类东西——只不过这次是我自己做的。

## 2. 修法：契约带日期，判断只有一个地方

```python
known_failure: str | None = None
known_failure_until: date | None = None      # 新增

def known_failure_is_active(self, today: date) -> bool:
    if self.known_failure is None or self.known_failure_until is None:
        return False
    return today <= self.known_failure_until
```

**判据做成纯方法、日期注入**，两个消费者共用（`perf_all.py` 决定退出码，报告构建器决定机器可读
的那一行）。这是 P-330 的教训：不要让同一件事在两个地方各判一次。

**校验也是硬的**：有 `known_failure` 就必须有 `known_failure_until`；只有日期没有理由是错的。

```
ValueError: a known failure needs known_failure_until: a suppression without an expiry never gets re-examined
ValueError: known_failure_until is only meaningful with known_failure
```

现有那个成员的契约：**`until 2027-01-31`**（约三个月）。到期后它**按普通失败处理**——要么修，
要么显式续期。

## 3. 双向实测（不是读码）

**有效态：**

```
[ FAIL ] privacy_restore_drill.py  set password -> backup -> restore under a privacy vault
         KNOWN FAILURE: privacy mode does not encrypt state.db, ...
         (contract until 2027-01-31)
KNOWN FAILURES (1): privacy-restore-drill: ...
PERF_ALL_OK (1 known failure(s), see above)
```

**过期态**（把日期临时改到 2020-01-31）：

```
         KNOWN FAILURE EXPIRED 2020-01-31: privacy mode does not encrypt state.db, ...
         (still failing past its contract -- fix it or renew the date)
GATING FAILURES: privacy-restore-drill
PERF_ALL_FAILED    exit=1
```

**同一个成员，只因为契约日期不同，一个是 `PERF_ALL_OK`、一个是 `PERF_ALL_FAILED`。**

## 4. 测试（含一条时间炸弹的移除）

新加两支：

- `test_a_known_failure_contract_expires`：`today == until` 时 suite 不红；`until + 1 天` 时
  `known_failure_active` 为假、进 `gating_failures`、并出现在新的 `expired_known_failures` 里；
- `test_a_known_failure_needs_a_reason_and_an_expiry`：两条校验错误。

**顺手移除一颗时间炸弹**：既有的 `test_a_known_failure_reports_red_without_breaking_the_suite`
用的是 `today=date.today()`——**它会在 2027-02-01 当天自己变红**。那不是检查，是日历。现在显式
传入契约窗口内的日期。

**负对照（实跑）**：把 `today <= until` 改成 `return True`（忽略到期）→

```
AssertionError: assert True is False
FAILED ::test_a_known_failure_contract_expires
```

恢复后 23 passed，ruff `All checks passed!`。

## 5. 边界

- **到期只会让它变红，不会提醒任何人**：没有日历提醒、没有 issue。**到期那天有人看见红色，
  才会来修**——这比永绿好，但仍不是主动的。
- **续期是随手可做的**：改一个日期就能把债再压三个月。**机制没有、也无法强制『你真的重新看过
  这个缺陷了吗』**。
- **只改了一个成员的契约**：目录里目前就它一个 known failure。
- **`schema_version` 仍是 1**：报告新增了 `expired_known_failures` 与两个行字段，我没有升版本号。
  `compose_offline_report.py` 等 JSON 消费者是否容忍新键，**这一轮没有审计**（P-308 记过同一个洞）。
- **无真机**。