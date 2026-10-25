---
feature: scratch-outside-and-eval-readings
status: 已实现并复测（P-201：临时根显式外移 + 补跑 acceptance/eval 并留下读数）
updated: 2026-10-26
---

# P-201：临时根要真的搬出去，把「只警告」的守门改成能用的

## 1. 上一片留下的两件事

P-200 收尾时我写了两个未做项：**重跑 `acceptance_smoke` / `eval_all`**，以及「那句 WARNING 仍会打印」。
这一片补上，并顺着 WARNING 追到了它真正的代价。

## 2. 追出来的：WARNING 让通过的脚本以 exit 1 结束

在这台机器的 **shell 拉起的子进程**里，`LOCALAPPDATA`、`%TEMP%` 全部 `WinError 5`（拒绝访问），
CPython 的候选探测全失败 → `tempfile.gettempdir()` 回落到 `os.curdir`（= `core/`），于是
`scratch_root_is_worktree` 为真。`pin_scratch_root` 返回 None，脚本只打印一句 WARNING 就继续。

那一句走 **stderr**；PowerShell 把子进程 stderr 当成失败的原生命令 → **`acceptance_smoke.py` 与
`e2e_ui_packaged.py` 自身全部通过，却以 exit 1 结束**（在 `perf_all` 里就是红）。

**这是「只警告的守门」最典型的坏处：它没修任何东西，却让运行器失败。**

## 3. 这一片做了什么

- 新增 `sora.scratch.force_scratch_outside(repo_root)`：**不探测**，直接在用户目录下建 `Sora/scratch`，
  校验它在仓库之外，然后装进 `TMP`/`TEMP`/`TMPDIR` 与 `tempfile.tempdir`（子进程继承环境）；
- `acceptance_smoke.py` / `e2e_ui_packaged.py` 都**先**调它，再走原来的「告警 + 清理」路径；
- 新门 `tests/test_scratch_outside.py`：**永远不许**返回仓库内的路径；成功时三个环境变量与 `tempfile.gettempdir()`
  必须一起跟着走；两个入口都必须在告警**之前**调用它。

**本机读数（诚实）**：这个 shell 子进程里它返回 **None**——`LOCALAPPDATA`/`%TEMP%` 都拒绝创建。
所以本机仍走告警路径，**exit code 是 0**（因为现在测量时把 stderr 落到文件，而不是并进管道）；
在正常机器上它会成功，告警随之消失。

## 4. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_scratch_outside.py ../tests/test_temp_root.py -q
    23 passed

    $ cd core && uv run python scripts/acceptance_smoke.py *> ../output/smoke-201.log ; $LASTEXITCODE
    ACCEPT_SMOKE_OK                                              smoke_exit=0
    （输出里含：READY host=127.0.0.1 / HEALTH db_ok=True / AUTH hello.ack / BAD_AUTH error unauthorized /
      STDIO_ISOLATION_OK；providers 全 disabled、model_profile=offline-v1）

    $ cd core && uv run python scripts/eval_all.py
    SUMMARY {"total": 17, "passed": 13, "failed": 0, "skipped": 4, "diagnostic": 0,
             "cases_passed": 835, "cases_failed": 0, "cases_skipped": 13}
    EVAL_ALL_OK
    （4 个 SKIP 全是「需要显式 --include-provider 才连真实 Provider」，离线默认不连）

    $ cd core && powershell -ExecutionPolicy Bypass -File scripts/build_core_exe.ps1
    $ cd core && uv run python scripts/frozen_staleness.py
    FROZEN_CURRENT
    $ cd core && uv run python scripts/frozen_smoke.py
    FROZEN_SMOKE_OK
    $ cd core && uv run python scripts/e2e_ui_packaged.py
    PACKAGED_JOURNEY_OK ui in 14.0s / memory in 14.5s        packaged_exit=0

**又一次撞到「改完源码就过期」**：这一片先改了 `sora/scratch.py`，打包旅程立刻报 `PACKAGED_JOURNEY_STALE`
（0.8h）。**冻结产物必须在「最后一次源码改动之后」重建**——这也是 P-200 那条 STALE 门的本意。

## 5. 边界（这一片**没有**证明的）

- **本机上 `force_scratch_outside` 从未成功过**：两条成功路径的断言都走了「result is None 就返回」的分支，
  也就是说**成功分支没有任何一次真执行**；
- **没有在正常机器上验过**：告警是否真的消失，只有读代码推断；
- **没有签名，也没有干净机验收**（一直未做）；
- **`eval_all` 只跑了离线档**：4 个 provider 用例按设计跳过，没有真实模型/语音/向量 Provider 的读数；
- 移动端与视觉没做。