---
feature: packaged-journey
status: 已实现并复测（P-165：一条完整浏览器旅程跑在打包产物上）
updated: 2026-10-25
---

# P-165：一条完整旅程跑在打包产物上

## 1. 缺的是什么

P-164 让**打包后的 exe** 跑过验收契约——那是**协议层**的证明。但**浏览器旅程**一直只启动源码树
（`python -m sora`），所以打包产物**从来没有服务过一个真实页面**。

## 2. 这一片做了什么

`shell/e2e/memory.e2e.mjs` 加目标覆盖：`SORA_E2E_CORE_EXE` = **一个可执行文件路径**（不是命令行），
运行自己的 `--data-dir / --host / --port 0` 由脚本追加（一次运行绝不能复用另一次的数据目录），
使用时打印 `E2E_TARGET packaged=...`——读日志的人能核对「跑的是哪一个」。不设时行为不变。

## 3. 门禁（实跑）

    $ cd core; $env:SORA_E2E_CORE_EXE = "…/dist/sora-core/sora-core.exe"
    $ uv run python scripts/e2e_memory.py
    E2E_TARGET packaged=C:\…\core\dist\sora-core\sora-core.exe
    PASS onboarding and authenticated Core
    PASS independent preferences remain available
    PASS shared project restores goal and next step through IPC
    PASS natural Chinese query and original source inspection
    PASS confirmed forget removes shared-source facts and preserves unrelated preference
    PASS reload and new evidence relearning
    PASS persona facts reach the panel in Chinese
    PASS elided-subject turn sent through the real path
    PASS forged memory fences are stripped on both the Core and shell faces
    PASS no browser runtime errors
    shell e2e passed 13 step(s) / SHELL_E2E_OK

    $ cd core && uv run pytest -c pytest.ini ../tests/test_e2e_packaged_target.py -q
    3 passed          # 覆盖存在 / 只换可执行文件 / 源码树分支仍在

**负对照**：把分支条件 `const coreArgv = packaged` 改成常量 `false` → 「分支必须由覆盖选择」那条红；
还原后 3 passed。（**第一次的负对照没咬住**：只断言两种 argv 形状出现在文件里，改条件后它们仍在——
和 P-161/P-162/P-164 同一个教训：断言要落在**选择**上，不只是**存在**上。）

## 4. 边界（这一片**没有**证明的）

- **只跑了 memory 这一条旅程**：其余 8 条浏览器旅程仍只跑源码树，没有在产物上跑过 ✗；
- **没有签名、没有干净机安装** ✗；
- **覆盖只换可执行文件**（附加参数不支持，刻意的）；
- **产物上的这条旅程仍然是离线 profile**（零 Provider），所以它证明的是「打包产物能服务真实页面 +
  IPC 契约」，**不是**「打包产物在有模型时表现正常」✗。