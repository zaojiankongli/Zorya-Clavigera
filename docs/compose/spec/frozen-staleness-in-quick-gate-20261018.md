# 陈旧的冻结构建终于进了推之前跑的那道门

日期：2026-10-18（本目标第 45 回合）
本片性质：把一个**已知看不见**的条件接进自动化，而不是继续靠人记得
状态：新成员已进目录并进 `--quick`，双向控制通过

## 1. 起因：项目自己的注释写着「没人会发现」

`frozen_smoke.py` 的 `_report_staleness()` 文档里写着：

> `build_core_exe.ps1` is manual, no CI builds it, and the pre-push hook runs
> `perf_all --quick`, which SKIPS every long_running member -- frozen-smoke among
> them. **So a stale freeze is invisible to every automated path that exists.**

而它自己记着后果：**一个 14 回合之前的冻结构建一直没被发现**。

这一回合开头我验证时又碰到了同一件事：

```text
WARNING frozen exe is older than core/src/sora by 6.9h
FROZEN_SMOKE_OK (stale: this verified a build older than the source)
```

**6.9 小时**——本会话前面所有改动都不在冻结构建里。

## 2. 修法：分出一个便宜的那一半

`frozen-smoke` 之所以是 `long_running`，是因为它**要启动**冻结构建、等 READY、
校验 token 不进日志。那一步慢，所以 `--quick` 跳过它。

但**判断陈旧只需要比较修改时间**：一次目录遍历，不建、不启动。所以新增
`scripts/frozen_staleness.py` 与目录成员 `frozen-staleness`
（`long_running=False`，因此 `--quick` 会跑）。

### 退出码恒为 0，这是刻意的

```text
FROZEN_CURRENT     构建包含当前源码
FROZEN_STALE       不包含，重建后再相信打包行为
FROZEN_ABSENT      没有构建（无可陈旧）
FROZEN_INCOMPLETE  exe 在、_internal/ 不在：残build
```

**陈旧是本地条件**：产物 gitignored，壳缺产物时回退源码，多数开发者不会重建。
如果这里返回非零，**每个没重建的人都会红**，然后他们会学会忽略这个成员——
而那正是本片要防的失败方式。信号是打印出来的 marker，想严格的调用方可以 grep
`FROZEN_STALE`。

## Verification

### 它真的会报（双向实测）

```text
当前构建（刚重建）           -> FROZEN_CURRENT      exit 0
把某个源文件 mtime 调到 +3h  -> FROZEN_SMOKE_STALE   exit 0
                                  + FROZEN_STALE
还原 mtime                   -> FROZEN_CURRENT      exit 0
```

### 它真的进了推之前那道门

```text
uv run python scripts/perf_all.py --quick --component distribution

ran 1 step(s) in 0.3s
skipped by --quick: frozen-smoke
PERF_ALL_OK
```

**`frozen-staleness` 跑了，`frozen-smoke` 仍然跳过。** 这正是设计意图。

而且它**当场抓到了我自己**：我改完 `performance.py` 后忘了重建，门报

```text
STALE ARTIFACTS: frozen-staleness -- a member passed against an artifact older
than the source it packages
```

重建后归零。**这就是它该做的事。**

### 用例

`tests/test_frozen_smoke_gate.py` 新增一条，固定两件事：
目录成员存在且 `long_running is False`（否则 `--quick` 又跳过它）、
脚本**任何分支都不返回非零**。

**可证伪性实测（GREEN/RED/RED/GREEN）**：
- 把它改回 `long_running=True` → **转红**
- 让脚本能 `return 1` → **转红**

### 顺带修掉的一条用例耦合

`test_no_build_skips_rather_than_fails` 原来按**第一个** `if not EXE.exists():`
切块；我新增的 `--staleness-only` 分支排在前面，于是它切到了错误的块。
改成按 **marker 反推**所属分支。**这不是放宽断言，是修正定位方式**。

## 未做（写明）

- **陈旧仍然不是失败**，只是被记录。想让它拦人需要把 marker 接进某个
  真正 gate 的退出码，而那样会红掉所有没重建的人——我有意没做。
- **只比较 `core/src/sora` 的 mtime**，不比较依赖版本、不校验构建输入哈希。
  改依赖（`uv.lock`）不会让这个检查报陈旧。
- 本片只让「陈旧」可见；**没有改「谁负责重建」**（仍然是人）。
- 两个历史挂起（第 3、32 回合）根因仍未知。
