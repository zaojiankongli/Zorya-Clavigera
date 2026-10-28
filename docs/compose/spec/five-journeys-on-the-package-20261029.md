---
feature: 五条旅程现在全部跑在安装包上——「每一条」不再是一个可以漂的形容词
status: done；含两条新旅程的负对照
updated: 2026-10-29
---

# P-346 从三条到五条

## 1. 起点：上一轮我自己写下的边界

> **三条不等于五条**：`inner_space` 与 `life_project` 仍然只在源码树上跑。**不是因为它们不重要**，
> 而是因为**这一轮只核实了 `appearance` 的开关路径，另外两条我没有验证它们的启动路径是否也走
> `coreTarget`**。

这一轮把「没有验证」变成「验证了」。

## 2. 先查，再加

```
inner-space.e2e.mjs:19   import { coreArgs, coreExe } from "./coreTarget.mjs";
inner-space.e2e.mjs:168  coreExe(root),
life-project.e2e.mjs:13  import { coreArgs, coreExe } from "./coreTarget.mjs";
life-project.e2e.mjs:107 coreExe(root),
```

两条都走同一个助手，所以都能被 `SORA_E2E_CORE_EXE` 接管。加进 `JOURNEYS`：

```python
("inner_space", ROOT / "core" / "scripts" / "e2e_inner_space.py"),
("life_project", ROOT / "core" / "scripts" / "e2e_life_project.py"),
```

## 3. 但「import 了」还不是证据

**读代码知道它 import 了 `coreTarget`，不等于它真的会用那个开关。** 于是把开关指到不存在的路径：

```
$env:SORA_E2E_CORE_EXE='C:\definitely-not-here\nope.exe'
--- inner_space:
  life-project e2e failed with exit 1
  INNER_SPACE_E2E_FAILED
--- life_project:
  life-project e2e failed with exit 1
  LIFE_PROJECT_E2E_FAILED
```

**两条都会因此失败，所以两条都真的在用那个开关。**

（顺带一个观察：`inner_space` 失败时打出来的那行是 `life-project e2e failed`——旅程名来自某个共享的运行器，
**两个旅程的失败信息用的是同一句话**。诊断时这会让人找错文件；本片没有改它。）

## 4. 描述改成不数数

成员的描述从 `three journeys (settings, memory, appearance)` 改成
**`every browser journey runs against the packaged Core, not the source tree`**。

理由：**写死条数的描述会在下一次加旅程时变成假话**——上一轮我刚因为「settings journey」这个不准确的描述
改过一次，这一轮又得改。**描述应当说性质，不该说数量。**（数量在 `JOURNEYS` 里，一处。）

## 5. 实测

```
$ uv run python scripts/build_core_exe.ps1   -> Build complete
$ uv run python scripts/frozen_smoke.py      -> FROZEN_SMOKE_OK
$ uv run python scripts/perf_all.py --only shell-packaged-journey
[  ok  ] e2e_ui_packaged.py  every browser journey runs against the packaged Core, not the
                             source tree  (144.6s)
PERF_ALL_OK                       # 没有 STALE 行，没有 SKIP 行
```

| 条数 | 耗时 |
|---|---|
| 2（`ui` + `memory`） | 25.9s |
| 3（+ `appearance`） | 37.3s |
| **5（+ `inner_space` + `life_project`）** | **144.6s** |

## 6. 边界

- **五条不等于全部检查**：`e2e_model_failure`（模型失败旅程）**仍然不在打包成员里**。它在
  `verify_tree` 的门上跑（源码树），产物上没有。
- **`144.6s` 让这个成员变贵了 5.6 倍**：它进 `perf_all` 但**不进 `verify_tree`**（`--perf` 是 opt-in），
  所以日常整棵树没受影响——**但完整档 `perf_all` 因此从 827s 涨到约 950s**（下一次完整跑才能量准，
  本轮没有重跑完整档）。
- **`inner_space` 是一条会抖的旅程**：P-345 的整棵树它红过一次（单跑与复跑都通过）。现在它进了打包
  成员，**抖动会以「成员失败」的形式出现**，而不是只红源码树那道门。
- **依然是零 Provider**：五条旅程都在没有真模型的情况下跑。
- **依然没有安装包、没有签名、没有干净机**。