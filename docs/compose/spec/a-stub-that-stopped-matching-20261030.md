---
feature: 39 个文件里 36 个 pin 了却从不问；两条扫描不认识新写法；一个不再匹配的 stub 静默失效
status: done；pin 必须问（合成路线或自己问），35 个脚本 + 库里 1 处全部改用合成路线
updated: 2026-10-30
---

# P-380 一个不再匹配的 stub

## 1. 出发点是上一片自己写下的边界

P-379 §6：

> **只改了 13 个入口**：另外约 30 个 pin 的入口仍是裸 `pin_scratch_root()`、**仍然不问**。
> 合成路线现在存在且被测试，但**没有门要求新入口用它**。

量出来：**39 个文件里 36 个从不问**（其中 1 个是库里的 `sora/subproc.py`），
只有 3 个自己问了（`acceptance_smoke.py`、`e2e_ui_packaged.py`、`verify_shell_visibility.py`）。

## 2. 规则：pin 了就得问

两条路线满足它——**走合成路线**，或**自己问 `scratch_root_is_worktree`**。
35 个脚本按逐行定位改写（只动真正的 import 行与调用行；**文档串与注释里的
`pin_scratch_root()` 一个字都没碰**），每处两行。

库里的那一处更要紧：**`run_bounded` 的 pin 覆盖每一个被有界执行的子进程**，
它现在是 `pin_scratch_root_or_force()`。

## 3. 改完，两条扫描同时失明（同一类错误的第三次）

`pin_scratch_root_or_force(` **不含**子串 `pin_scratch_root(`：

- P-378 产生的入口栅栏会把 13 个升级过的入口读成「没 pin」；
- `_scratch_scan`（更早那条）会把**自己建临时目录却改用新写法**的脚本列进 `offenders`。

修法是把路由写成两张显式的表（`PIN_ROUTES` / `CHILD_PIN_ROUTES`，`run_bounded` 只为它自己的孩子
pin、且可能在本进程已经建过临时数据之后），外加一条跨文件一致性断言。

## 4. 一个不再匹配的 stub——这一片最有价值的部分

`test_run_bounded_passes_an_explicit_dir_so_capture_stays_out_of_the_worktree` 把 pin 换成桩：

```python
    monkeypatch.setattr(scratch_mod, "pin_scratch_root", lambda *_a, **_k: pinned)
```

我把 `run_bounded` 改成调用 `pin_scratch_root_or_force` 之后，**这个桩变成了静默的空操作**：
真的 pin 跑了，把 `TEMP`/`TMP`/`TMPDIR` 留在 profile 的 scratch 根上，
于是**四个测试之后**的 guard 测试，它的负对照再也看不到该泄漏的东西：

```
FAILED ../tests/test_temp_root.py::test_the_guard_is_the_only_reason_pytest_tmp_path_stays_out
E  AssertionError: with the guard off and TEMP inside the worktree, pytest's tmp_path
E  root should land in the repository -- it did not ... (exit=0)
```

**排查过程写在这里，因为它就是这一片的教训**：单测能过、两两配对能过、
前缀 1..6 能过、**1..7 开始红**——不是「某一条测试脏」，
而是「**第 7 条的桩不再生效，而前面某条让它留下的环境有了后果**」。
一个失效的桩不会报错，它只是**换成了真实现**。

修法：**两个名字都桩**，并加一条断言，让下次改名不再静默：

```python
    assert "from sora.scratch import pin_scratch_root_or_force" in subproc_source, (
        "the pin call in run_bounded was renamed again: the stub above is a silent"
        " no-op, and the real call pollutes this process's temp root"
    )
```

**这条测试自己的 docstring 早就警告过**（「the import resolves from `sora.scratch`,
which is what has to be patched」）——只不过它警告的是「patch 哪里」，而这次坏掉的是
「patch 哪个名字」。

## 5. 门

```
$ uv run pytest ../tests/test_temp_root.py ../tests/test_scratch_outside.py -q
28 passed in 4.71s

$ uv run ruff check src ../tests scripts ../scripts
All checks passed!

$ uv run python scripts/lint_scripts.py
LINT_SCRIPTS_OK

$ uv run python -m py_compile <all 35 rewritten scripts>
COMPILE=0
```

抽样实跑（改写过的脚本）：

```
protocol_drift.py      EXIT=0 | PROTOCOL_DRIFT_OK
watchdog_check.py      EXIT=0 | WATCHDOG_OK
```

## 6. 边界

- **判据看的是 AST 调用，不是行为**：一个写在死代码里的 `pin_scratch_root()` 也算「pin 了」。
- **3 个自己问的入口没改用合成路线**：它们各自保留自己的告警与清理逻辑（P-201 的产物）。
- **`run_bounded` 现在会在两条路都失败时向 stderr 打一行**——在 PowerShell 里那会让父命令看起来失败
  （P-201）；只在真的没路可走时发生，而那时运行本来就是不安全的。
- **35 个文件没有逐个实跑**：只过了 `py_compile` + ruff + 两个抽样。
  它们改的是 pin 的调用形式，**只有在探测失败时行为才会不同**。
- **`conftest.py` 的第二份拷贝仍在**（P-379 记过的取舍）。
- **agnes 生成仍 503 队列满**；**音频路线仍等你的决定**。
