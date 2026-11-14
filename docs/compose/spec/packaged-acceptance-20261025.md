---
feature: packaged-acceptance
status: 已实现并复测（P-164：打包产物第一次跑完验收契约，而不只是烟测）
updated: 2026-10-25
---

# P-164：打包产物也要跑验收契约

## 1. 缺的是什么

`frozen_smoke` 证明的是「起得来 + `/health` + 一次 WS 鉴权」；`acceptance_smoke` 证明的是**验收契约**
（hello、WS 上的 `health.get`、**零 Provider 集合**、错误 token 被拒、stdio 隔离）。

但 `acceptance_smoke.py` **只跑源码树**（`python -m sora`）——**打包后的 exe 从来没跑过这份契约**。
P-163 把产物重建到「与源码同龄」之后，这个缺口更清楚了：我们有一份可信的产物，却只对它做烟测。

## 2. 这一片做了什么

- 把「用哪个可执行文件」抽成 `argv_for(override, data, py)`（**可测**，不只是可读）；
- 新环境变量 `SORA_ACCEPT_CMD` = **一个可执行文件路径**（不是命令行：`shlex` 会把 Windows 路径里的
  反斜杠吃掉，实测过）；**不设时行为逐字节不变**；
- 两个分支**各自固定** `--data-dir / --host / --port 0`（覆盖不能把两次运行指向同一个数据目录）；
- 覆盖时打印 `ACCEPT_TARGET packaged=...`，读的人能看出验的是哪一个。

## 3. 门禁（实跑）

    $ cd core && uv run python scripts/acceptance_smoke.py
    READY … / HEALTH db_ok=True / AUTH hello.ack / HEALTH_TYPE health.state
    BAD_AUTH error unauthorized / STDIO_ISOLATION_OK / ACCEPT_SMOKE_OK

    $ cd core; $env:SORA_ACCEPT_CMD = "$PWD/dist/sora-core/sora-core.exe"
    $ uv run python scripts/acceptance_smoke.py
    ACCEPT_TARGET packaged=C:\...\dist\sora-core\sora-core.exe
    READY … / HEALTH db_ok=True / AUTH hello.ack / HEALTH_TYPE health.state
    BAD_AUTH error unauthorized / STDIO_ISOLATION_OK / ACCEPT_SMOKE_OK

    $ cd core && uv run pytest -c pytest.ini ../tests/test_acceptance_smoke_target.py -q
    4 passed          # 源码树命令行不变 / 覆盖只换可执行文件 / 带引号路径 / 不 split 命令行

**负对照**：把覆盖分支改成不生效（`if False`）→ 两条行为断言红（源码树那条仍绿）；还原后 4 passed。
（第一次的负对照**没咬住**：当时只数源码里的 `--data-dir` 出现次数，改条件不影响计数。抽成函数、
断言真正的 argv 之后才咬住——和 P-161/P-162 一样，负对照逼着把门做成行为的。）

## 4. 边界（这一片**没有**证明的）

- **打包产物只跑了这份验收契约**：没有在它上面跑完整 e2e、保险库/转换/QQ 的真实路径 ✗；
- **没有签名、没有干净机安装** ✗（`installer/` 的 NSIS 骨架仍在）；
- **`SORA_ACCEPT_CMD` 只能换可执行文件**：附加参数不支持（刻意的，见 §2）；
- **实跑时 `scratch` 目录会落进 `core/`**：打包那次的 pin 没成功，留下了两个 `sora-accept-*`
  目录（已删）；`tests/test_temp_root.py` 的谓词门是这类遗留的看门人。