---
feature: 名单说生成子进程的入口有四个——扫出来四十五个，其中十三个既不 pin 也不走 run_bounded
status: done；人口改成从文件里扫出来，13 处补上 pin，9 个门实跑复核
updated: 2026-10-30
---

# P-378 名单里有四个名字，人口有四十五个

## 1. 上一片的边界，和一句早就写下来的教训

P-377 把门改走 `run_bounded` 之后我写下：temp-root 栅栏应该能看到它了。
去核对时，看到 `tests/test_temp_root.py` 里两条并存的东西：

```python
GATE_ENTRIES = ("perf_all.py", "eval_all.py", "acceptance_smoke.py", "shell_cargo_test.py")
```

……和它上面那条测试的 docstring：

> **The population comes from the files, not from a list of entries someone remembered**:
> `eval_all.py` was the only unpinned gate anyone had noticed, while 24 scripts build scratch
> the same way …

**同一个文件里，一条扫描已经学会了「人口来自文件」，另一条还拿着一份手写名单。**
而那份名单的 docstring 自己写着：

> **Any script that only *spawns* belongs on this list**, so the list is the place to look when a new gate appears.

## 2. 量出来的人口

两个脚本根（`core/scripts` 与顶层 `scripts/`）都扫，判据是**文件里真的做的**：
是个入口（`__main__` 守卫或模块级干活）**且**会起子进程
（`run_bounded` / `subprocess.*` / `create_subprocess_exec`）：

```
spawners (entry + spawns a child): 45
spawners with NEITHER run_bounded NOR pin: 13
GATE_ENTRIES: 4 个名字
```

**而且在这台机器上这不是隐患，是正在发生的事**：

```
$ uv run python -c "import tempfile; print(tempfile.gettempdir())"
C:\Users\...\me\ai计划_new\core          # ← 仓库里面
```

`%TEMP%` 拒绝建文件（AGENTS.md 记过），于是 `tempfile.gettempdir()` 落回 `core/`。
**13 个入口起的孩子继承的就是这个根**——它们写的临时数据落在仓库里，
或者批量写时报 `SQLITE_CANTOPEN`（AGENTS.md：「纯 sqlite3 复现不出」的那个信号）。

## 3. 改法

13 个入口的 `main()` 第一行加同一段：

```python
    # P-378: this script spawns children, and on this machine
    # `tempfile.gettempdir()` resolves to `core/` (measured) -- the child inherits
    # TEMP/TMP, so the redirect has to happen before anything is created or spawned.
    from sora.scratch import pin_scratch_root

    pin_scratch_root()
```

**用局部 import 而不是模块级**：`sora` 在这个 venv 里从任何 cwd 都能 import
（实测 `uv run --project core python -c "import sora"` 指到 `core/src/sora/__init__.py`），
而模块级 import 要处理 `E402`（ruff `select = ["E","F","I","UP","B"]`）与 isort 顺序。

名单**删掉**，改成从文件里扫出来的人口：

```python
def _spawns_child(tree) -> bool: ...      # run_bounded / subprocess.* / create_subprocess_*
def _spawner_scan() -> list[str]: ...     # 入口 + 起子进程 = 这条栅栏看不见的人口
```

判据是「**自己 pin** 或 **走 `run_bounded`**」——后者内部就 pin
（由 `test_run_bounded_passes_an_explicit_dir_so_capture_stays_out_of_the_worktree` 证明）。

## 4. 新栅栏第一次跑就抓到了我自己

`assert name in spawners` 对 `eval_all.py` **红了**：

```
E   AssertionError: eval_all.py spawns children and must stay in the population
E   assert 'eval_all.py' in ['acceptance_smoke.py', 'e2e_appearance.py', ...]
```

**因为它不是直接起子进程的**：它通过 `sora.evaluation` 的 runner 跑评测，
自己一个 spawn 调用点都没有——**静态判据看不见它**。旧名单把它列对了，
但**新判据比旧名单窄**。修法不是把它塞回人口，而是写成**「例外 + 理由」**：

```python
    # `eval_all.py` is the entry this predicate CANNOT see, and saying so is the point:
    # it runs its evaluations through `sora.evaluation`'s own runner ...
    assert "pin_scratch_root(" in eval_all, "eval_all.py spawns through the evaluation runner"
```

## 5. 复核（9 个门实跑）

```
verify_qq_channel.py                      EXIT=0 | QQ_CHANNEL_E2E_OK
verify_sealed_boot.py                     EXIT=0 | SEALED_BOOT_VERIFY_OK
verify_vault_conversion_crash_windows.py  EXIT=0 | CONVERSION_CRASH_WINDOWS_OK
watchdog_check.py                         EXIT=0 | WATCHDOG_OK
verify_converted_db_serves.py             EXIT=0 | CONVERTED_DB_SERVES_OK
probe_key_source_conflict.py              EXIT=0 | KEY_SOURCE_CONFLICT_OK
verify_refusals_reach_the_operator.py     EXIT=0 | REFUSALS_REACH_THE_OPERATOR_OK
verify_staged_conversion_boot.py          EXIT=0 | BOOT_CONVERSION_OK
verify_vault_boot_matrix.py               EXIT=0 | VAULT_BOOT_MATRIX_OK
```

**第一次读数我读错了，记在这里**：我用 `... 2>&1 | Select-Object -Last 3` 取退出码时
`verify_qq_channel.py` 报 `exit=1`——**那是 PowerShell 的把戏**：native 命令的 stderr
被并进管道后成为 ErrorRecord，整条管道的状态就成了失败，报出来的不是 python 的退出码。
改成写文件再读 `$LASTEXITCODE`，三个门都是 0。**「管道里的退出码」不是退出码。**

```
$ uv run pytest ../tests/test_temp_root.py -q
20 passed in 5.61s

$ uv run python scripts/lint_scripts.py
LINT_SCRIPTS_OK

$ uv run ruff check src ../tests scripts ../scripts
All checks passed!
```

## 6. 边界

- **没实跑的四个**：`test_flakiness.py`（会连续起 pytest，耗时）、
  `probe_conversion_rollback_archive.py`、`probe_privacy_encrypt_gap.py`（要转换产物）、
  `native_selfcheck.py`（要打包后的浮窗）。这四个只过了 `py_compile` 与 ruff。
- **判据是静态的**：只认直接的 spawn 调用；`eval_all.py` 这类经由库起进程的入口
  **只能人工命名**，而这一片只命名了一个。
- **`pin_scratch_root()` 可能放弃**：返回 `None` 既可能是「本来就没事」，也可能是
  「没有可用候选目录」（它自己的 docstring 写着）。**这一片没有断言 pin 真的成功。**
- **13 处 pin 都在 `main()` 里**：模块级建目录的脚本（如果有）在这条栅栏之外。
- **agnes 生成仍 503 队列满**；**音频路线仍等你的决定**。
