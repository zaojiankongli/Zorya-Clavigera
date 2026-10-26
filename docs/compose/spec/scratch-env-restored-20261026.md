---
feature: scratch-env-restored
status: 已实现并复测（P-231：一条测试的环境泄漏，让整套在特定顺序下变红）
updated: 2026-10-26
---

# P-231：一条测试的环境泄漏，让整套在特定顺序下变红

## 1. 缺的是什么（一次真正的基础设施缺陷）

跑全量时 `test_temp_root.py` 的两条**栅栏测试**红了，**单跑却是绿的**（连跑三次都绿）：

    FAILED test_temp_root.py::test_run_bounded_passes_an_explicit_dir_so_capture_stays_out_of_the_worktree
    FAILED test_temp_root.py::test_the_guard_is_the_only_reason_pytest_tmp_path_stays_out

定位结果：**`tests/test_scratch_outside.py` 让进程的环境永久变了**。它调用产品函数
`force_scratch_outside()`——那个函数**故意**把 `TMP`/`TEMP`/`TMPDIR` 与 `tempfile.tempdir` 指到仓库外
（它是给脚本用的，脚本随后就退出）。但在**测试进程**里，副作用活过了测试：

- 按文件名字母序，`test_scratch_outside` 先跑；
- 它的 `TMPDIR` 留在了 profile 下的 `Sora/scratch`；
- `test_temp_root` 的子 pytest 继承环境，而 **CPython 在 Windows 上也先看 `TMPDIR`**（再 TEMP、TMP），
  于是子进程的 `tmp_path` 落到了**仓库外**——那条「守卫关掉时应当泄漏进仓库」的对照就**测不到泄漏**了。

## 2. 这一片做了什么

- 给 `tests/test_scratch_outside.py` 加一个 **autouse fixture**：快照并恢复 `TMP`/`TEMP`/`TMPDIR` 与
  `tempfile.tempdir`；
- 文档里写清**为什么**是这五个变量、以及「脚本里可以、测试里不行」的区别。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_scratch_outside.py ../tests/test_temp_root.py -q
    23 passed          # 修复前：这个顺序 2 failed

    $ cd core && uv run pytest -q
    3912 passed, 9 skipped, 2 warnings in 687.10s (0:11:27)

**负对照是老天给的**：修复前全量跑两次都红（同一对测试），修复后全量绿——**顺序依赖消失**。

## 4. 边界（这一片**没有**证明的）

- **只修了这一个泄漏点**：没有写门去扫「测试里调用会改进程环境的函数」；
- **`force_scratch_outside` 本身没有恢复选项**：它在脚本里是对的，在测试里靠调用方自律；
- **没有定位到「哪些变量会被 CPython 优先读」的完整清单**：本片只按 `scratch.py` 实际设置的五个变量
  恢复；
- **完整环境还不干净**：`tempfile.tempdir` 之外，`SORA_DATA_ROOT` 之类仍由各自 fixture 管；
- 移动端与视觉没做。