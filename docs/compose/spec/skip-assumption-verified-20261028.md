---
feature: 上一轮那两条边界都验掉了——22 个标记确实是整轮跳过；eval_all 也有同一个假绿
status: 已修（eval_all）；上轮的假设被实测证实
updated: 2026-10-28
---

# P-322 把 P-321 留下的两条边界做完

## 1. 边界一：那 22 个标记真的代表「整个成员没干活」吗

P-321 的边界写着：

> **没有逐条确认那 22 个标记都代表「整个成员没干活」**——我读了其中几种……但**剩下十几种是按
> 形状推断的**。若有脚本在「部分完成」时也印这个标记，现在会被记成 SKIP。

**我依据一个假设改变了门的行为，所以必须验它。** 两层检查：

### 1.1 每个标记后面都有终止语句

扫描 `perf_all` 成员脚本里所有打印跳过标记的调用，看**紧随其后的非空行**是否终止：

```
39 skip-marker prints across members
without an obvious terminator: 0
```

### 1.2 而且终止发生在 `main()` 里，不是某个 helper

第 1.1 条不够：`return` 也可能是从 helper 返回、`main` 继续跑。用 AST 找每个 `print` 的**最近
外层函数**：

```
marker prints: 40
enclosing functions: Counter({'main': 40})
NOT in main(): 0
```

**40 处全部在 `main()` 里**——每一条都是整轮跳过。P-321 的假设现在是被测过的，不是按形状猜的。

（两个数字差 1 是方法差异：1.1 要求下一行就是终止语句，1.2 用 AST 抓到全部 40 处。）

## 2. 边界二：`eval_all.py` 有没有同一个病

P-321 的边界：「**`eval_all.py` 是否有同型问题没有查**」。查了，**有**。

`eval_all.py` 的收尾只看一个字段：

```python
print("EVAL_ALL_FAILED" if report["summary"]["failed"] else "EVAL_ALL_OK")
return 1 if report["summary"]["failed"] else 0
```

### 2.1 实测（不是读码）

```
$ uv run python scripts/eval_all.py --only mimo-tts-chinese-provider
SKIP mimo-tts-chinese-provider: 0 passed, 0 failed, 1 skipped
     reason: provider evaluation requires explicit --include-provider opt-in
SUMMARY {"total": 1, "passed": 0, "failed": 0, "skipped": 1, ...}
EVAL_ALL_OK

exit: 0
```

**什么都没跑，它说 OK。** 与 `perf_all` 那个壳没编译却报 ok 是**同一个形状**。

### 2.2 修法

照抄 `perf_all` 已有的判断：

```python
summary = report["summary"]
total = summary["total"]
nothing_ran = total == 0 or summary["skipped"] == total
if nothing_ran:
    print(f"every one of the {total} selected evaluation(s) was skipped "
          "-- nothing was checked")
    print("EVAL_ALL_NOTHING_RAN")
    return 1
```

**`DIAGNOSTIC` 不算「没跑」**：它产出了测量值（只是没有判定），确实是跑了的。所以判据是
「全部 SKIP」而不是「没有 PASS」。

### 2.3 验证

| 场景 | 修复前 | 修复后 |
|---|---|---|
| `--only mimo-tts-chinese-provider`（无 provider opt-in） | `EVAL_ALL_OK`，exit **0** | `EVAL_ALL_NOTHING_RAN`，exit **1** |
| `--component C0`（真的跑了 2 个评测、53 个用例） | `EVAL_ALL_OK` | `EVAL_ALL_OK`，exit 0（**不变**）|

新测试 `test_eval_all_refuses_to_say_ok_when_every_evaluation_skipped`。

**负对照（实跑）**：把 `if nothing_ran:` 改成 `if False and nothing_ran:` →

```
FAILED ::test_eval_all_refuses_to_say_ok_when_every_evaluation_skipped
  捕获的 stdout 里正是 ...report.json\nEVAL_ALL_OK\n
```

恢复后 `1 passed`，ruff `All checks passed!`。

## 3. 为什么这条值得单列一片

它没有新功能、没有用户可见变化。它的价值是：**上一轮我用一个假设改了门的行为，这一轮把那个
假设变成了读数。** 如果我猜错了（某个脚本在部分完成时也印标记），那些门会开始**少报工作量**，
而少报比假绿更难发现——假绿至少还会让人怀疑，少报只是安静地少了。

## 4. 边界

- **只验了「标记 → 整轮跳过」这个方向**：我没有验「有没有成员**没有**印标记却其实跳过了」，
  那是反方向的洞，**没查**。
- **`eval_all` 的新判据只在两个场景上实测**（全跳过、正常跑完），**混合跳过 + 部分 PASS** 没有跑。
- **`compose_offline_report.py --fail-on-gate` 是否读 `skipped`** 没有查：它消费 eval 的 JSON，
  我的改动只动终端标记与退出码，**理论上不影响它，但没有验证**。
- **没有真机 / 没有真 Provider**。