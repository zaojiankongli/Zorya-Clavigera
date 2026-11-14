---
feature: 一条名字说着「unknown」、断言却写着 `(0, 0)` 的测试——读不到 perf 报告时什么都不印
status: done；未知与零被分开，未知会被印在结论之上
updated: 2026-10-30
---

# P-376 名字说着 unknown，断言写着 (0, 0)

## 1. 出发点

P-375 §8 留了这条：

> **`count_unverified` 的 mtime 栅栏（P-286）没有被这一片覆盖**：桩替换了它，
> 「报告比这次运行旧就不算数」仍然只有它自己的 docstring 与 perf 的真实运行作证。

去看那道栅栏时，先看到的是它旁边的一个测试：

```python
def test_a_missing_report_is_unknown_rather_than_zero_skipped(tmp_path: Path) -> None:
    module = _module()
    assert module.count_unverified(tmp_path / "nope.json", started_at=0.0) == (0, 0)
```

**名字说「unknown rather than zero skipped」，断言写的是 `(0, 0)`。**
名字是读者信的，断言是代码听的——**这一次是断言赢了**。

## 2. `(0, 0)` 同时是两个意思

```python
except (OSError, ValueError):
    return (0, 0)                    # 读不到
...
if report_path.stat().st_mtime < started_at:
    return (0, 0)                    # 上一轮留下的
...
return (len(skipped), len(gating))   # 真的数出来是 0
```

下游只认第一个元素：

```python
if unverified[0]:
    print(f"unverified: {unverified[0]} perf step(s) skipped ...")
```

所以**「读不到报告」与「报告说一步没跳」印出来是同一个东西：什么都不印。**
一次 `--perf` 运行照样打到档位的绿标记，**而读者唯一能得出的结论是「没跳过什么」——
那是代码替读者编的答案**。**这和整条链上的其它洞是同一个形状：默认值不是「不知道」，是「没事」。**

## 3. 改法：把「不知道」做成一个能印出来的值

```python
def count_unverified(report_path, started_at) -> tuple[int, int] | None:
    ...
    return None                          # 读不到 / 太旧
    ...
    return (len(skipped), len(gating))   # 数出来了（可能是 0）
```

`main()` 里（位置规则同 P-286：**在结论之上**）：

```
unverified: unknown -- no-such-perf-report.json carries nothing from THIS run, so the perf group's skipped steps were not counted
VERIFY_TREE_LINT_OK 1 gate(s)
```

**只在 perf 那一步是绿的时候印**：perf 步失败时运行已经是红的，
那时去指名那个文件是一句没人核对过的话。

## 4. 前后对照（同一套 stub；旧模块从 `HEAD` 取出来跑）

```
OLD (HEAD): exit 0 | 'unverified' present: False | green marker: True
      VERIFY_TREE_LINT_OK 1 gate(s)
NEW: exit 0 | 'unverified' present: True | green marker: True
      unverified: unknown -- no-such-perf-report.json carries nothing from THIS run, so the perf group's skipped steps were not counted
      VERIFY_TREE_LINT_OK 1 gate(s)

OLD count_unverified(missing) = (0, 0)
NEW count_unverified(missing) = None
```

## 5. 四条断言（两条改了，改的是断言）

- `test_a_report_from_a_previous_run_is_not_evidence`：`== (0, 0)` → `is None`
  ——**它本来就把自己名字里的那个混淆固定住了**；
- `test_a_missing_report_is_unknown_rather_than_zero_skipped`：`== (0, 0)` → `is None`
  ——**名字终于和身体一致**；
- 新增 `test_a_fresh_report_with_no_skips_is_a_zero_and_not_an_unknown`：
  **`(0, 0)` 必须还是一个真的零**——否则每次干净的 `--perf` 都会印 unknown；
- 新增 `test_an_uncounted_perf_group_is_reported_as_unknown`：
  印出来了、指了文件名、且在绿标记之上；**不带 `--perf` 时一个字都不说**。

## 6. 门

```
$ uv run pytest ../tests/test_verify_tree_gate.py -q
36 passed in 2.77s

$ uv run ruff check src ../tests scripts ../scripts
All checks passed!                                  # ruff 0.16.8
```

## 7. 边界

- **mtime 栅栏本身仍然没有被覆盖**：这一片动的是**返回值的含义**，
  「报告比这次运行旧就不算数」那条规则还是只有它自己的 docstring 作证
  ——**P-375 §8 那条边界没有被关闭，只是它旁边的混淆被关掉了**。
- **unknown 那行不区分「太旧」与「读不到」**：两者印同一句。要分开就得让
  `count_unverified` 返回原因，**这一片没做**。
- **perf 步失败时仍然不印这行**：这是决定，不是遗漏——红的运行已经有
  `VERIFY_TREE_FAIL`，而「文件里有没有这次的东西」没人核对过。
- **`gating` 那个数只有数出来的时候才印**：unknown 那行里没有它。
- **agnes 生成仍 503 队列满**；**音频路线仍等你的决定**。
