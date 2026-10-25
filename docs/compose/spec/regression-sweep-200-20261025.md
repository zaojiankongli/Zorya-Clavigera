---
feature: regression-sweep-200
status: 已复核（P-200：全量性能门发现「冻结产物过期 + 打包旅程红」，重建后 39/39 绿）
updated: 2026-10-25
---

# P-200：一次全量回归清扫，抓到两处真问题

这一片不是新功能，是一次**全量校验**：从 P-169 之后，`core/src/sora` 改了三十多片（消息位置、搜索、
分页、新对话、对话列表、迁移 0059…），而**打包产物一直是旧的**。

## 1. 门报了什么（第一跑）

    ran 39 step(s) in 579.9s
    STALE ARTIFACTS: frozen-smoke, frozen-staleness -- a member passed against an artifact older than the source it packages
    GATING FAILURES: shell-packaged-journey
    PERF_ALL_FAILED

两句话说的是同一件事：**冻结的 Core 比源码旧**。`frozen-smoke` / `frozen-staleness` 是**对着旧产物**通过的
（所以它们报 STALE 而不是 OK），而 `shell-packaged-journey` 用那个旧 Core 跑真浏览器旅程，于是**红**——那是
新增的 `conversation.search / new / list` 与 0059 迁移根本不在产物里。

**这条门值得记**：它没有直接说「产物旧」，而是把「对着旧产物通过的绿色」标成 STALE——
**通过但过时，不等于通过**。

## 2. 修了什么

1. `powershell -ExecutionPolicy Bypass -File scripts/build_core_exe.ps1` 重建冻结产物（sora-core.exe 12.9MB + `_internal/`）；
2. `scripts/e2e_ui_packaged.py`：把子进程的临时根**显式**指向仓库外的 `%LOCALAPPDATA%\Sora\e2e-tmp`
   （`TMP`/`TEMP`/`TMPDIR` + `tempfile.tempdir`）。原因：`pin_scratch_root` 在**shell 拉起的子进程**里可能
   每个候选都 PermissionError（`sora/scratch.py` 的文档里记着这个案例），于是 pin 返回 None，脚本只打印
   一句 WARNING 就继续往仓库里写临时数据——**那一次 `e2e_ui_packaged.py` 因此以 exit 1 结束，让 perf 成员红**。
   现在父进程**自己建**一个仓库外目录交给孩子，pin 就无事可做。

## 3. 复测（实跑）

    $ cd core && uv run python scripts/frozen_smoke.py
    frozen exe is at least as new as core/src/sora
    FROZEN_SMOKE_OK

    $ cd core && uv run python scripts/frozen_staleness.py
    FROZEN_CURRENT

    $ cd core && uv run python scripts/e2e_ui_packaged.py
    PACKAGED_JOURNEY_OK ui in 10.6s
    PACKAGED_JOURNEY_OK memory in 10.5s          (exit=0)

    $ cd core && uv run python scripts/perf_all.py
    ran 39 step(s) in 535.6s
    PERF_ALL_OK

    $ cd core && uv run pytest -c pytest.ini ../tests/test_temp_root.py -q
    20 passed

## 4. 边界（这一片**没有**证明的）

- **只有 ui 与 memory 两条旅程跑在打包 Core 上**：inner-space / goal / busy 等仍然是「源码 Core」的证据；
- **那句 WARNING 仍会打印**（`scratch_root_is_worktree` 在父进程里仍为真），但**孩子已经不在仓库里写临时数据**，
  且退出码是 0——这一点是**读代码推断**的，不是量出来的：我没有逐一检查子进程真正落盘的位置；
- **没有重跑** `acceptance_smoke.py` / `eval_all.py`：本片只扫了性能门与冻结产物；
- **没有签名，也没有干净机验收**（这两条一直未做）；
- 移动端与视觉没做。