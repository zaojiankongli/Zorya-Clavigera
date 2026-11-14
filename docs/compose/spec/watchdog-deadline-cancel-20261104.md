# watchdog 硬期限与 repeat dump 的并发写 — 2026-11-04

`tests/conftest.py` 的 per-test watchdog 有两个机制：`dump_traceback_later(
seconds, repeat=True)` 在 N 秒落栈、每 N 秒重复；`threading.Timer(seconds * 2)`
在 2N 秒写完终止说明后 `os._exit(99)`。两者由同一时刻武装，于是**在同一时刻
（2N、4N、6N……）双双到期**：faulthandler 的内部线程不带 GIL、直接写 fd，
Timer 线程带着 GIL 走 `TextIOWrapper` 写同一份文件，两条线程在同一瞬间并发写
同一个文件。

全量套件负载下实测以访问冲突收场（`output/suite-vision-cache.log`、
`output/suite-cadence.log`，两次全量同一形状）：

```
dump fired:                  True
dump names the hanging test: True
run ended with exit 99:      False (got 3221225477)
```

3221225477 即 0xC0000005：4 秒那次 dump 完整写出，8 秒的硬期限退出没有干净
完成。单跑 12 次（`output/qoder_chat/probe-runs/`）零失败——纯调度时序问题，
负载把两条线程挤到同一窗口才撞上。

## 范围

- `tests/conftest.py`：`_deadline()` 第一行先 `faulthandler.cancel_dump_
  traceback_later()`。cancel 会等内部线程退完，写者只剩 Timer 线程一个；
  4 秒那次证据 dump 不受影响，`finally` 里的第二次 cancel 幂等。
- `tests/test_tool_reliability.py`：`test_watchdog_checks_are_isolated_when_
  run_concurrently` 的外层 `subprocess.run` timeout 从 45s 放宽到 120s。
  契约是子进程自己的 2×4s=8s 墙钟硬期限；外层只兜负载下的解释器与 pytest
  启动，45s 会把「负载下变慢」误报成「隔离失败」。

## Verification（真实跑过的命令与读数）

- 修前证据：`output/suite-vision-cache.log`（4383 passed / 1 failed，
  `got 3221225477`）、`output/suite-cadence.log`（4388 passed / 1 failed，
  同一测试）。
- 修后：`uv run pytest ../tests/test_tool_reliability.py::
  test_watchdog_checks_are_isolated_when_run_concurrently` → passed（单跑 2 次）。
- 并发探针 `python -I output/qoder_chat/probe_watchdog_concurrency.py 8`
  （每轮 2 路并发跑 `watchdog_check.py`）→ `codes: {0: 16}`。
- `uv run ruff check ../tests/conftest.py ../tests/test_tool_reliability.py`
  → All checks passed。
- 全量：`cd core && uv run pytest -q` → **4389 passed / 10 skipped / 0 failed**，
  退出码 0（`output/suite-watchdog-fix.log`；套件启动于本片代码冻结之后，
  期间无源码改动）。

## 诚实清单（未做项）

- 访问冲突在 CPython faulthandler 内部的确切崩点没有继续往下查：并发写者
  串行化之后窗口已经不存在，再往下是解释器内部取证，对这道门的正确性没有
  增量。
- 2 路并发探针不等于全量负载；真正的回归门是全量套件本身，这条测试在全量
  下反复红过两次，修复后的全量读数以
  `output/suite-watchdog-fix.log` 为准。
- `output/qoder_chat/` 下的探针脚本与聊天导出是本片的诊断产物，不进门禁。
