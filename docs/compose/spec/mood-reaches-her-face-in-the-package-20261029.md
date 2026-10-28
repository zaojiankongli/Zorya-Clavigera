---
feature: 安装包里的她，心情真的到脸上吗——把 appearance 旅程加进打包成员
status: done；含决定性负对照（开关真的被尊重）
updated: 2026-10-29
---

# P-345 六轮修的心情，只在源码树上被证明过

## 1. 从哪来

P-343 的边界：

> **`shell-packaged-journey` 跑的是 `e2e_ui_packaged.py`（设置旅程）**——**它是「一条」旅程，不是全部
> 五条**；其余四条只跑在源码树上，**打包产物上没有对应旅程**。

（顺带纠正：它其实跑**两条**——`ui` 与 `memory`，P-168 加的，理由是「一条旅程会让半边应用没人查」。
我上一轮说「一条」不准确。）

**真正的问题是**：P-337 到 P-341 那六轮修的都是**心情 → 她的脸**，而那条旅程（`e2e_appearance`）**只在
源码树上跑过**。也就是说：

**一个用户装上的那个产物，从来没有人证明过她的脸会跟着心情变。**

## 2. 加一条，先证明它不是空转

`e2e_ui_packaged.py` 的 `JOURNEYS` 加一条：

```python
("appearance", ROOT / "core" / "scripts" / "e2e_appearance.py"),
```

**但「加进去」不等于「它跑在产物上」**：只有用 `coreTarget.mjs` 启动 Core 的旅程才读
`SORA_E2E_CORE_EXE`；不读的旅程会**静默跑源码树**，而成员照样说 ok。

查了：`appearance.e2e.mjs:4` **确实** `import { coreArgs, coreExe } from "./coreTarget.mjs"`。

**然后做了一个决定性负对照**——把开关指到一个不存在的路径：

```
$env:SORA_E2E_CORE_EXE='C:\definitely-not-here\nope.exe'
$ uv run python scripts/e2e_appearance.py
appearance e2e failed with exit 1
APPEARANCE_E2E_FAILED        EXIT=1
```

**它真的会因此失败，所以它真的在用那个开关。** 没有这一步，「加进去」可能是一条永远跑源码树的空转，
而成员仍然绿——那正是这个仓库反复在防的形状。

## 3. 顺手把描述改准确

成员的描述原本是 `the settings journey runs against the packaged Core`——现在它跑三条，改成了
`three journeys (settings, memory, appearance) run against the packaged Core`。
**报告里的一句话如果不描述它实际做的事，那就是一条没人会去纠正的假话。**

## 4. 途中被自己的标记抓到一次

改 `performance.py` 里的描述之后，成员立刻报：

```
STALE ARTIFACTS: shell-packaged-journey -- a member passed against an artifact older than the source
PERF_ALL_OK (1 stale-artifact member(s), see above)
```

**正是 P-342 加的那半句在起作用**——改一个字符串就足以让产物「不再包含当前源码」。
重建后：

```
$ uv run python scripts/frozen_smoke.py        -> FROZEN_SMOKE_OK
$ perf_all --only shell-packaged-journey
[  ok  ] e2e_ui_packaged.py  three journeys (settings, memory, appearance) run against the packaged
                             Core  (37.3s)
PERF_ALL_OK                       # 没有 STALE 行
```

## 5. 边界

- **三条不等于五条**：`inner_space` 与 `life_project` 仍然只在源码树上跑。它们之所以没进，**不是因为
  它们不重要**，而是因为这一轮只核实了 `appearance` 的开关路径；**另外两条我没有验证它们的启动路径
  是否也走 `coreTarget`**。
- **`e2e_model_failure` 也不在里面**（五条旅程之外的那条）。
- **打包成员变慢**：25.9s → 37.3s（+44%）。它进了 `perf_all` 但**不进 `verify_tree`**（那是 `--perf`
  的 opt-in 组），所以日常整棵树的时间未受影响。
- **没有真模型**：打包产物上的三条旅程都在零 Provider 下跑。
- **没有安装包、没有签名、没有干净机**：产物是 `dist/sora-core/` 的 onedir，不是 NSIS 安装器。
- **这一次重建又是一次「不留痕迹」的重建**（`dist/` 不进 git）。