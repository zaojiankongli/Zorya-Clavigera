---
feature: frozen-refresh
status: 已复测（P-79）
updated: 2026-07-21
---

# P-79：让冻结门验的是**当前的** Core

## 1. 缺的是什么

P-78 跑整套 perf 门时，门自己标出来一句：

> `WARNING frozen exe is older than core/src/sora by 15.3h -- it does not contain the current source.
> Rebuild before trusting any packaged-Core behaviour (this run still verifies the OLD build).`

`frozen_staleness.py` 的**自己的文档**说得更重：「any measurement taken from the packaged Core is
then a measurement of different code than the one in the tree, **which is worse than not measuring**」。

也就是说：那一轮 `frozen_smoke` ✓ 与 `frozen_staleness` ✓ 之所以**过** ✓，是因为它们**验的是旧的**
代码 ✓——**那不是一道真的门** ✓。而 P-68 到 P-78 的改动**全在 Core 里** ✓（提示装配 ✓、时间存根 ✓、
对话存根 ✓），所以「打包之后的 Core 还能不能起、还能不能服务」这件事，**一直是没验过的** ✓。

## 2. 这一片做了什么

重新冻结 ✓（`core/scripts/build_core_exe.ps1` ✓，带 `-ExecutionPolicy Bypass` ✓——默认策略会以
「not digitally signed」**拒绝，构建根本没开始** ✓）。那个脚本**先构建到暂存目录、验过再换** ✓，
所以中途失败**不会**毁掉原来那个产物 ✓。

## 3. 读数

- `frozen_staleness.py` → **FROZEN_CURRENT** ✓（不再有「比源码旧 15.3 小时」那句警告 ✓）；
- `frozen_smoke.py` → **FROZEN_SMOKE_OK** ✓：
  - `READY host=127.0.0.1 port=51672 token=[redacted]` ✓（**冻结的那个 Core 真的起来了** ✓）；
  - `HEALTH db_ok=True` ✓（**它带着自己的库起来了** ✓）；
  - `AUTH hello.ack` ✓（**鉴权第一**那条契约在打包产物里也成立 ✓）；
  - `no token in runtime logs` ✓（**token 没进运行时日志** ✓）。

## 4. 边界（这一片**没有**证明的）

- **只冻了 Core** ✓：打包的 Tauri 壳（`Sora.exe` ✓）**没有**重打 ✓（那要 cargo ✓）。
  `frozen_smoke` **只起 Core** ✓，所以这一片验的正是「**打包后的 Core 还能不能起、还能不能服务**」 ✓；
  **壳**仍然是旧的 ✓。
- **这一片没有改任何源码** ✓：产物是 gitignored 的本地东西 ✓（`frozen_staleness` 自己也说「这是
  一个本地条件，退出码永远是 0」 ✓——**它是给人看的信号，不是给 CI 看的红灯** ✓）。
- **没有重跑整套 perf 门** ✓：这一片只跑了冻结那两项 ✓（其余 34 项与 P-78 那一轮相同 ✓，树也没变 ✓）。

## 5. 来源

- 门：core/scripts/frozen_staleness.py、core/scripts/frozen_smoke.py、core/scripts/build_core_exe.ps1
- 承接：docs/compose/spec/perf-gate-p78-20260721.md（P-78：那句「比源码旧 15.3 小时」的警告）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-79
