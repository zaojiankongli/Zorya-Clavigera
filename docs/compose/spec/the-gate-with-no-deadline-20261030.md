---
feature: 跑所有门的那扇门自己没有期限——`subprocess.run` 无 `timeout=`、输出还走管道
status: done；改走 `sora.subproc.run_bounded`，超时被命名为 `<name>:timeout` 并压过其它读数
updated: 2026-10-30
---

# P-377 跑所有门的那扇门，自己没有期限

## 1. 规则早就写下来了，缺的是这扇门

AGENTS.md 性能约定第一条：

> **门自己不能有「永不返回」这个失败方式**：`perf_all.py` 执行每个成员都带硬期限……以前
> `subprocess.run()` 不带 `timeout`，一个组件卡住整套门就永远停着，而「还在跑」和「已经过了」
> 从外面看是同一个样子。
>
> 统一走 `sora.subproc.run_bounded`——它杀整棵进程树，且**把输出落到临时文件而不是管道**：
> 管道读端会被后代继承，`communicate()` 能被拖到孙进程的寿命那么久。

`sora/subproc.py` 的模块 docstring 又写着：

> So **every gate entry** runs its child through :func:`run_bounded`

**22 个脚本都改了**（含全部 13 条旅程脚本与 `perf_all`）。只有 `verify_tree.py`——
**跑所有门的那扇门**——还是：

```python
result = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True)
```

`lint_scripts.py` 甚至留着一句注释：**"run_bounded also gives it a deadline -- it had none at all."**
**一条写在文档里的规则，和一句「every gate entry」的断言，都没有覆盖到那个「entry」自己。**

## 2. 实测：两种失败方式都在

同一套 stub，旧模块从 `HEAD` 取出来跑：

```
OLD hanging gate : exit 0 in  12.2s | ':timeout' named: False     # 子进程睡 12s，旧代码全程等它
NEW hanging gate : exit 1 in   2.2s | ':timeout' named: True      # 期限 2s，整棵树被杀
OLD pipe holder  : exit 0 in   8.1s                               # 孙进程握着管道，父进程早退了
NEW pipe holder  : exit 0 in   0.1s
```

**第一行的 12.2s 才是最坏的消息**：那个子进程最终自己退出了，所以看起来只是「慢」；
**一个真的不退出的门，旧代码就是永不返回**——正是「还在跑和已经过了从外面看是同一个样子」。

**管道那半是独立的另一种失败**：父进程**立刻退出**、孙进程睡 8s。旧代码等了 8.1s——
它等的是**孙进程的 EOF**，不是门。新代码 0.1s。

## 3. 改法

```python
from sora.subproc import run_bounded

STEP_TIMEOUT_S = 1800      # 全树实测 1374-1791 s、pytest 单项 903-1195 s

result = run_bounded(argv, cwd=ROOT, timeout_s=STEP_TIMEOUT_S)
...
if result.timed_out:
    print(f"   ! no output for {STEP_TIMEOUT_S}s -- the whole process tree was killed")
verdict, detail = classify(name, result.returncode, stdout, result.timed_out)
```

`classify` 多一条**第一级**判断（理由同 P-286 的 staleness：**它让后面的读数全部失效**）：

```python
if timed_out:
    return ("fail", name + ":timeout")
```

失败日志头部多一行 `timed_out:`。`import subprocess` 从这个文件里消失。

## 4. 两件顺手发生的事

- **输出解码换了**：`text=True` 用**本地码页**解码（本机 cp936），`run_bounded` 用
  `PYTHONIOENCODING=utf-8` 且 `errors="replace"`——**CJK 乱码那条坑**
  （`subproc.py` 记过：「门断言里的 CJK 针全变成替换字符」）顺带被关掉。
- **这扇门第一次真的跑了 ruff，并抓到了我自己的违规。** 改成 `run_bounded` 后跑
  `verify_tree.py --light`，它红了：

```
gate: ruff
returncode: 1
timed_out: False
--- stdout ---
UP031 Use format specifiers instead of percent format
   --> ...\tests\test_verify_tree_gate.py:850:9
help: Replace with format specifiers
```

  **P-349 那条「留下整份输出」的失败日志指名了文件、行号和规则**——我在新测试里用了
  `%` 格式化。改成 f-string 后 `--light` → `VERIFY_TREE_LINT_OK 1 gate(s)`。

## 5. 门

```
$ uv run pytest ../tests/test_verify_tree_gate.py -q
40 passed in 3.85s     # 其中 ~2.3s 是那条超时门：它必须真的等到期限

$ uv run ruff check src ../tests scripts ../scripts
All checks passed!

$ uv run python scripts/verify_tree.py --light
VERIFY_TREE_LINT_OK 1 gate(s)
```

新增四条：**饿死的门被砍且被命名**（子进程睡 60s、期限 2s、断言 `elapsed < 30`）、
**孙进程握管道不能让门等下去**（父进程早退、孙进程 8s、断言 `elapsed < 4`）、
**超时压过其它读数**、**源码里不许再出现 `subprocess.run(`**。

## 6. 边界

- **期限是「每一档一个数」，不是「每一步一个数」**：1800s 对 pytest（903-1195s）富余，
  对 ruff（0.2s）荒谬地宽。AGENTS.md 说「新增成员时期限跟着注册一起写」——
  **这一片没有把期限注册到 23 个成员上**；一个明显偏慢的步骤要靠 `:timeout` 自己暴露。
- **整棵树仍然没有总期限**：23 步 × 1800s 是理论上界，**没有人量过「全树超时」这件事**。
- **被砍的一步，它的 stdout 是截断的**：照样进失败日志，但**日志里没有说它是截断的**。
- **`--perf` 那一步有自己的内层期限**：`perf_all_quick` 里每个成员都有
  `PerformanceSpec.timeout_s`，这一片没有动它。
- **`kill_tree` 在 Windows 上靠 `taskkill /T`**：这一片没有测「杀不干净」的情形。
- **agnes 生成仍 503 队列满**；**音频路线仍等你的决定**。
