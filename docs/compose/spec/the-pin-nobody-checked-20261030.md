---
feature: pin 是否真的成功，四十多个入口里只有三个问过——合成一条 pin→force→报告的路
status: done；`pin_scratch_root_or_force` 一处实现，13 个入口改用它，两条扫描认识同一条路由
updated: 2026-10-30
---

# P-379 没人问过的那个 pin

## 1. 上一片的边界，和库自己已经写下的话

P-378 §6：

> **`pin_scratch_root()` 可能放弃**：返回 `None` 既可能是「本来就没事」，也可能是「没有可用候选目录」
> （它自己的 docstring 写着）。**这一片没有断言 pin 真的成功。**

`pin_scratch_root` 的 docstring 把答案写在里面：

> **None does NOT mean "already fine".** … A caller that must know asks
> `scratch_root_is_worktree()` afterwards: if it is still True, the pin gave up and scratch
> data will land in the worktree.

**四十多个入口里只有三个问过**（`acceptance_smoke.py`、`e2e_ui_packaged.py`、`verify_shell_visibility.py`）。
其余的把 `None` 读成「继续」——**正是它 docstring 警告的那种读法**。

## 2. 先量：这台机器上 pin 到底成不成

```
ambient      : ...\me\ai计划_new\core | in_worktree = True
composed pin : C:\Users\...\sora-perf-scratch
after        : C:\Users\...\sora-perf-scratch | in_worktree = False
```

**pin 在这台机器上是成功的**（候选探测找到了 `~`）。所以「放弃」不是这里正在发生的事故，
而是**沙箱子进程里那条被记录过、却没人接住的路**。

**顺带修正账本里的一句话**：P-201 那行写着「**本机上 `force_scratch_outside` 从未成功过**」。
从一个普通 shell 进程直接调它，它成功（`C:\Users\...\Sora\scratch`）——
那句话的适用范围（那两个入口的运行上下文）比它写出来的窄。

## 3. 已经有一条正确的序列，只是写在一个入口里

`acceptance_smoke.py`：

```python
    pin_scratch_root(ROOT)
    force_scratch_outside(ROOT)
    if scratch_root_is_worktree(ROOT):
        print("WARNING scratch root is still inside the worktree; ...")
```

**pin → force → 检查**：序列是对的，而它只存在于一个文件里。把它提升成库里的一次实现：

```python
def pin_scratch_root_or_force(repo_root=None) -> Path | None:
    root = pin_scratch_root(repo_root)
    if not scratch_root_is_worktree(repo_root):
        return root
    forced = force_scratch_outside(repo_root)
    if not scratch_root_is_worktree(repo_root):
        return forced
    print("SCRATCH_ROOT_IN_WORKTREE: ...", file=sys.stderr)
    return None
```

**和那份手写拷贝有一处不同**：pin 成功时**不再** force——健康机器上不该被搬第二次。
**只在两条路都失败时说一句话**：P-201 量过，一句每次都打的 WARNING 会让「自身检查全通过」的脚本以 exit 1 结束。

## 4. 新写法让两条扫描同时失明（都是同一类联动）

改成 `pin_scratch_root_or_force()` 之后，判据是子串的两条栅栏**都把它读成「没 pin」**——
`pin_scratch_root_or_force(` **不含** `pin_scratch_root(`：

- 产生子进程的那条（P-378）会报 13 个「没 pin 的入口」；
- `_scratch_scan`（更早那条）会把任何**自己建临时目录**却改用新写法的脚本列进 `offenders`。

**这是同一类错误的第二次**。修法是把路由写成两张显式的表，把「谁 pin 谁」讲清楚：

```python
#: Routes that pin THIS process before it creates anything.
PIN_ROUTES = ("pin_scratch_root_or_force(", "pin_scratch_root(")
#: The spawner fence also accepts `run_bounded`, which pins -- but only for its own child,
#: and only after this process may already have created scratch. Enough there, not enough
#: for `_scratch_scan`.
CHILD_PIN_ROUTES = PIN_ROUTES + ("run_bounded(")
```

再加一条**跨文件一致性断言**，让下一次不会静默：

```python
def test_the_spawner_fence_accepts_the_composed_route() -> None:
    source = (ROOT / "tests" / "test_temp_root.py").read_text(encoding="utf-8")
    assert "pin_scratch_root_or_force(" in source
```

## 5. 门

```
$ uv run pytest ../tests/test_scratch_outside.py ../tests/test_temp_root.py -q
27 passed in 16.81s

$ uv run ruff check src ../tests scripts ../scripts
All checks passed!
```

三条新断言驱动合成路线（stub 掉三个函数，不动这台机器的真 temp root）：
**pin 成功就不再 force 且不吭声**、**pin 放弃时用 forced 且不吭声**、
**两条都失败时只印一行 `SCRATCH_ROOT_IN_WORKTREE`**。

13 个改过调用的入口实跑复核：

```
verify_qq_channel.py                      EXIT=0 | QQ_CHANNEL_E2E_OK
verify_sealed_boot.py                     EXIT=0 | SEALED_BOOT_VERIFY_OK
verify_vault_conversion_crash_windows.py  EXIT=0 | CONVERSION_CRASH_WINDOWS_OK
```

## 6. 边界

- **只改了 13 个入口**：另外约 30 个 pin 的入口仍是裸 `pin_scratch_root()`、**仍然不问**。
  合成路线现在存在且被测试，但**没有门要求新入口用它**。
- **`conftest.py` 的 `_scratch_root_is_worktree` 仍是第二份拷贝**（2026-10-18 就记过）。
  **这一片没有合并它**：conftest 有意在 import 期只依赖标准库（它的 pin 在 conftest 导入时就跑），
  合并会把「套件能不能起来」押在包可 import 上——**这是取舍，不是遗漏**。
- **`acceptance_smoke.py` 仍用自己的手写序列**（且是无条件 force）：它能工作，这一片没动它。
- **`force_scratch_outside` 的失败分支**（profile 目录也不可用）**仍然只在测试的 stub 里出现过**。
- **agnes 生成仍 503 队列满**；**音频路线仍等你的决定**。
