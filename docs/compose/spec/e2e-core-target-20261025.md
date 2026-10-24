---
feature: e2e-core-target
status: 已实现并复测（P-166：九个旅程共用一个「跑哪个 Core」的决定；过程中一个真断被旅程抓到）
updated: 2026-10-25
---

# P-166：一个决定，而不是九份拷贝

## 1. 缺的是什么

P-165 只让 `memory` 一条旅程能指向打包产物；**其余八条各自硬编码** `core/.venv/Scripts/python.exe`。
一条只能跑源码树的旅程回答不了「**装到机器上的那个产物还能不能用**」。而且这九份拷贝里任何一份都可能
在下次改动时悄悄走偏（本片就撞上一次，见 §3）。

## 2. 这一片做了什么

新增 `shell/e2e/coreTarget.mjs`：

- `coreExe(repoRoot)`：`SORA_E2E_CORE_EXE` 设了就用它，否则回源码树的解释器；
- `coreArgs(rest)`：打包时**不**插 `-m sora`，源码树时插；
- 第一次用到时打印 `E2E_TARGET packaged=...`。

九个「会启动 Core」的旅程（memory / ui / busy / appearance / life-project / float / goal / inner-space /
model-failure / copresence-shared / qq-pairing / vault-privacy）改成调用它；两个开发探针（`_diag*`）与
`sealed-window.probe.mjs` 也一起改了。`_skills-panel.e2e.mjs` **不启动 Core**（它只用桩桥），所以不需要。

**唯一保留的硬编码**是 `vault-privacy` 里 `python -c` 的助手脚本——那是 Python 助手，不是 Core；
门里用白名单把它写成**有理由的例外**，并要求它仍然是 `-c` 调用。

## 3. 过程中撞到的一个真断（值得记下来）

第一版门写的是「旅程文本里出现 `coreTarget.mjs` 就算接好了」——**注释里提到也算**。于是 `memory` 的
注释提到模块、**import 却没加上**，门全绿，旅程跑到 `const core = launch(` 时抛 `ReferenceError:
coreExe is not defined`。**是旅程把它抓出来的，不是静态门**。

修法：门改成要求**那一行 import**（`from "./coreTarget.mjs";`），并给所有已用 `coreExe(`/`coreArgs(` 的
文件补 import。→ 这正是本仓反复记录的那条：**断言要落在「真的用上了」上，不是「提到了」上**。

## 4. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_e2e_core_target.py -q
    4 passed          # 覆盖只在 helper 里读 / 每个启动 Core 的旅程都 import / 无其它硬编码 / 源码树分支不变

    $ cd core && uv run python scripts/e2e_memory.py     # 源码树
    shell e2e passed 13 step(s) / SHELL_E2E_OK

    $ cd core && uv run python scripts/e2e_ui.py         # 源码树
    shell ui e2e passed 24 step(s) / SHELL_UI_E2E_OK

    $ cd core && uv run python scripts/e2e_appearance.py # 源码树
    appearance e2e passed 15 step(s) / APPEARANCE_UI_E2E_OK

    $ cd core && uv run python scripts/e2e_life_project.py
    life-project e2e passed 15 step(s) / LIFE_PROJECT_E2E_OK

    $ cd core; $env:SORA_E2E_CORE_EXE = "…/dist/sora-core/sora-core.exe"; uv run python scripts/e2e_ui.py
    E2E_TARGET packaged=C:\…\dist\sora-core\sora-core.exe
    shell ui e2e passed 24 step(s) / SHELL_UI_E2E_OK

**负对照**：把 `goal.e2e.mjs` 改回硬编码启动 → 「每个启动 Core 的旅程都 import」与「无其它硬编码」两条同时红；
还原后 4 passed。

## 5. 边界（这一片**没有**证明的）

- **只有两条旅程真在产物上跑过**（memory、ui）：其余七条**只是接上了开关**，没有在产物上跑 ✗；
- **没有签名、没有干净机安装** ✗；
- **`_skills-panel` 不需要开关**（它不启动 Core），这是**分类**不是遗漏；
- **`qq-pairing` 与 `vault-privacy` 会 Fork Core 的场景，产物上没跑**（它们带加密库/凭据依赖）✗。