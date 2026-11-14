---
feature: 两条负对照在 `verify_tree` 里量不到任何东西——TMPDIR 优先于 TEMP，而 `run_bounded` 会给子进程设它
status: done；两条对照补上 TMPDIR，外加一条「从普通 pytest 里看不见」的栅栏
updated: 2026-10-30
---

# P-385 在门里量不到任何东西的负对照

## 1. 全档第一次作为一次调用跑，它红了

```
tree time: 1264.0s for 24 step(s); slowest: pytest 772.0s, perf_all_quick 176.3s, eval_all 103.2s, e2e_inner_space 89.3s
unverified: 28 perf step(s) skipped by the quick profile, 23 of them gating -- this run did not exercise them
VERIFY_TREE_FAIL pytest
EXIT=1
```

**22 个步骤全绿，红的只有 pytest**——而 40 分钟前单独跑 `uv run pytest -q` 是
`4033 passed / 0 failed`。这正是 P-376 那一类「单独绿、在门里红」：
**`verify_tree` 把 pytest 交给 `run_bounded` 跑**（P-377 改的），
而 `run_bounded` 会给子进程设 `TEMP` / `TMP` / **`TMPDIR`**。

## 2. 机制（复现出来了）

CPython 的候选顺序是 **TMPDIR → TEMP → TMP**，而那两条负对照只覆盖了 TEMP/TMP：

```
$ uv run pytest <两条> -q
2 passed
$ $env:TMPDIR="...\sora-perf-scratch"; uv run pytest <两条> -q
2 failed
```

所以在门里，它们把 `run_bounded` 的**捕获目录**当成了环境根：

- 一条要求「hostile TEMP 下 `TemporaryDirectory` 落在仓库里」——
  落到了 `sora-perf-scratch\sora-run-*\sora-run-*`；
- 另一条要求「guard 关掉时 pytest 的 tmp_path 落进仓库」——没落进去，
  于是 `leaked()` 是空的，断言报「this test is no longer measuring the guard」。

**两条都还在断言，只是量的已经不是它们说的那个东西。** 这是 P-376 的同一个形状，
只是这一次连「单独跑」都看不出来——**只有把门本身跑起来才看得见。**

## 3. 改法与栅栏

两条都把 `TMPDIR` 一起覆盖（`run_bounded` 设它是对的：它必须给子进程一个可用的 temp，
**少覆盖一个变量的是这两条对照**）。再加一条栅栏，因为这个失败从普通 pytest 里看不见：

```python
    for name in (
        "test_run_bounded_passes_an_explicit_dir_so_capture_stays_out_of_the_worktree",
        "test_the_guard_is_the_only_reason_pytest_tmp_path_stays_out",
    ):
        body = source.split(f"def {name}")[1].split("\ndef ")[0]
        assert "TMPDIR" in body, (...)
```

## 4. 读数

```
$ $env:TMPDIR="...\sora-perf-scratch"; uv run pytest <两条> -q   → 2 passed   （门里的条件）
$ uv run pytest <两条> -q                                        → 2 passed   （普通条件）
$ uv run pytest ../tests/test_temp_root.py -q                    → 23 passed
$ uv run ruff check src ../tests scripts ../scripts               → All checks passed!
```

## 5. 边界

- **这一片修的是测试，不是产品**：`run_bounded` 设 TMPDIR 是对的。
- **同类风险没有穷尽**：只固定了两条负对照，**没有扫「所有把 ambient root 做成 hostile 的测试」**。
- **`verify_tree` 全档：红了的那次是本片开头这一次；修完复跑见 §6。**
- **同类风险没有穷尽**（见上）：只固定了两条负对照。
- **agnes 生成仍 503 队列满**；**音频路线仍等你的决定**。

## 6. 复跑：全档绿了

```
$ uv run python scripts/verify_tree.py --perf
tree time: 1247.8s for 24 step(s); slowest: pytest 756.4s, perf_all_quick 175.7s, eval_all 103.5s, e2e_inner_space 89.4s
unverified: 28 perf step(s) skipped by the quick profile, 23 of them gating -- this run did not exercise them
VERIFY_TREE_OK 23 gate(s)
plus the perf group: 1 step(s) -- perf steps are NOT part of the 23 counted above
EXIT=0
```

**这一次的读数里有三片自己的产物**：

- `VERIFY_TREE_OK 23 gate(s)` + `plus the perf group: 1 step(s)` —— **P-373 的那条线**
  （标记只数档位自己的步数，perf 组单独一行）；
- `tree time: 1247.8s for 24 step(s)` —— **P-370**（门给自己报价）；
- `unverified: 28 perf step(s) skipped by the quick profile, 23 of them gating` —— **P-286/P-376**
  （没跑的要说出来）。

**红 → 修 → 绿**：第一次是 `VERIFY_TREE_FAIL pytest`，同样的命令修完再跑就是这条。
