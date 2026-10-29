---
feature: `ignore_cleanup_errors` 只负责忽略，不负责删——`run_bounded` 的捕获目录改成重试并点名
status: done；捕获目录走 `remove_leftover`；冻结产物重建并复检
updated: 2026-10-30
---

# P-384 `ignored` 不是 `removed`

## 1. 出发点

P-382 §5：**`~` 下的 `sora-perf-scratch` / `Sora/scratch`：这一片没有量它们的生命周期。** 去量了。

## 2. 量出来的东西，和我第一眼的误读

`~/sora-perf-scratch`：**10 个条目、126.28 MB**，其中 7 个是 `sora-run-*`（`run_bounded` 的捕获目录）。
第一眼我把它读成「126 MB 是捕获目录漏的」——**错**。清点之后：

```
node-compile-cache             1.29 MB
pytest-of-饶策               123.86 MB     ← pytest 自己的 basetemp（设计如此，保留最近 3 个）
sora-run-epr_exdx                 0 MB
扫掉的 6 个旧 sora-run-*       1.13 MB
```

**123.86 MB 是 pytest 自己的保留策略**，不是泄漏；`run_bounded` 漏掉的是**十来个 0 MB 上下的空目录**。
**这条链又一次：先看到的数字不是要解释的那个数字。**

## 3. 但那个缺陷是真的

```python
with tempfile.TemporaryDirectory(prefix="sora-run-", dir=..., ignore_cleanup_errors=True) as raw:
```

- `ignore_cleanup_errors=True` **是必须的**（AGENTS.md：Windows 上一个没关的句柄让「通过」的运行假失败过，30% 概率）；
- 而 `remove_leftover` 的 docstring 早就写了另一半：**「ignored」不是「removed」**；
- **`run_bounded` 从来没有为它自己的捕获目录用过那个助手**：一次静默的 rmtree 是唯一试过的东西，
  失败就永远留在那里，一年也不会有第二个人知道。

## 4. 改法

```python
        try:
            ... 原来的整段 ...
        finally:
            remove_leftover(Path(raw))
```

保留 `TemporaryDirectory`（那条已有的 spy 测试仍然测得到它），在它自己清理**之前**先走
「重试 5 次 + 失败就点名」的助手。

## 5. 读数

```
新增断言（把 rmtree 换成空操作来驱动失败）：
  result.returncode == 0
  "SCRATCH_LEFTOVER_DIR" in err
  named 落在 tmp_path 里

$ uv run pytest ../tests/test_temp_root.py -q          → 22 passed
$ uv run ruff check src ../tests scripts ../scripts    → All checks passed!
```

**修复前后的对照**：`sora-run-*` 计数 before=7，跑一次 `verify_tree --light` 之后 after=7
——**没有再增加**。

## 6. 顺手清掉的旧残留

验证过绝对路径（`C:\Users\饶策\sora-perf-scratch`）之后，只删 60 分钟以上的 `sora-run-*`：
**6 个、1.13 MB**；`pytest-of-*` 没动（那是 pytest 的保留策略）。

## 7. 冻结产物：我自己的改动让它过期了，所以重建

`perf_all --quick` 报了一个 stale 成员：

```
STALE ARTIFACTS: frozen-staleness -- a member passed against an artifact older than the source it packages
```

`frozen_staleness.py` 指名了差多少：**12.5h**——P-379/P-380 改了 `core/src/sora`，而冻结产物是那之前打的。
（P-201 记过同一个坑：先改 `sora/scratch.py` → 打包旅程立刻 `PACKAGED_JOURNEY_STALE`。）
按 AGENTS.md「冻结产物必须在最后一次源码改动之后重建」：

```
$ powershell -ExecutionPolicy Bypass -File scripts/build_core_exe.ps1
BUILD_EXIT=0        sora-core.exe 12962957 bytes + _internal/     # 不缺件
$ uv run python scripts/frozen_staleness.py   → FROZEN_CURRENT
$ uv run python scripts/frozen_smoke.py       → FROZEN_SMOKE_OK
READY host=127.0.0.1 port=54353 / HEALTH db_ok=True / AUTH hello.ack / no token in runtime logs
```

重建之后再跑一次 `--perf` 组，那个 stale 成员就不见了：

```
ran 20 step(s) in 177.9s          skipped: 28 (quick profile)
KNOWN FAILURES (1): privacy-restore-drill ...     ← 有日期、有理由的既有欠账
PERF_ALL_OK (1 known failure(s), see above)       ← 上一次这里是 "(1 known failure(s), 1 stale-artifact member(s))"
EXIT=0
```

## 8. 边界

- **`pytest-of-饶策` 那 123.86 MB 不归这条链管**：pytest 自己的保留策略，这一片没动它，也没有量它的上限。
- **`node-compile-cache` 1.29 MB** 同理：node 把编译缓存放进被 pin 的根里。
- **`remove_leftover` 的 5 次重试**在这台机器上大多会成功；**「重试也救不回来」那条路径**现在有测试了，
  但它跑在「rmtree 被换成空操作」的条件下，**不是真的句柄占用**。
- **`~` 下仍有 60 分钟以内的 `sora-run-*`**：可能还有进程在用，这一片没删。
- **`verify_tree` 全档作为一次调用仍然没跑**；`--perf` 组这一片跑了。
- **agnes 生成仍 503 队列满**；**音频路线仍等你的决定**。
