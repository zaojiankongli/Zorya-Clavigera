---
feature: frozen-rebuild
status: 已实现并复测（P-163：冻结产物重建，打包门第一次验的是当前源码）
updated: 2026-10-25
---

# P-163：冻结产物重建——打包门终于验的是当前源码

## 1. 缺的是什么

`perf_all` 里两条冻结门最近每一轮都在报同一句警告：

    ! WARNING frozen exe is older than core/src/sora by 67.0h -- it does not contain
      the current source. Rebuild before trusting any packaged-Core behaviour
      (this run still verifies the OLD build).

也就是说：**`frozen_smoke` 一直是绿的，但它验的是一个 67 小时前的构建**。绿得没错、
但它证明的不是「今天这份源码打包之后能起来」。

## 2. 这一片做了什么

- 确认前置齐备：`pyinstaller 6.22.3`、`sqlcipher3 0.6.2` 都在（后者的重要性见 AGENTS：
  `uv sync` 会把它剪掉，而隐私保险库的加密库需要它）；
- 用仓库自己的脚本重建：`powershell -ExecutionPolicy Bypass -File scripts/build_core_exe.ps1`
  （**不带 `-ExecutionPolicy Bypass` 会被默认策略拒绝，构建根本没开始** —— 这条是文档里写过的坑）；
- 重新跑两条冻结门。

## 3. 门禁（实跑）

    $ cd core && uv run python scripts/frozen_staleness.py
    frozen exe is at least as new as core/src/sora
    FROZEN_CURRENT

    $ cd core && uv run python scripts/frozen_smoke.py
    frozen exe is at least as new as core/src/sora
    READY host=127.0.0.1 port=54949 token=[redacted]
    HEALTH db_ok=True
    AUTH hello.ack
    no token in runtime logs
    FROZEN_SMOKE_OK

对比：重建前 `perf_all` 报 `STALE ARTIFACTS: frozen-smoke, frozen-staleness`；重建后这两条
**验的是当前源码**。

同一轮的整体回归（重建之前跑的，一起记下来）：

- `perf_all` **38 步全绿**（`PERF_ALL_OK`）——当时唯一的提示就是上面那条陈旧警告；
  `shell-inner-space` 83 s、`verify_vault_boot_matrix` 86 s、`session_stability` 38 s；
- `eval_all`：**17 个 profile，13 passed、4 个 provider 评测按设计跳过**，**835 用例 0 失败**
  （`EVAL_ALL_OK`）。

## 4. 边界（这一片**没有**证明的）

- **重建后的 exe 只被烟测过**：起得来、health ok、WS 鉴权、日志里没有 token ✓；
  **没有**在它上面跑完整 e2e、没验保险库/转换/QQ 的真实路径 ✗——烟测不是验收 ✗；
- **冻结产物没有签名**：`installer/` 的 NSIS 骨架仍在，签名与干净机安装都没做 ✗；
- **重建依赖本机工具链**（pyinstaller + sqlcipher3 + 本机 Python 3.12）✓，换机器要重来 ✗；
- **`dist/` 里有历史遗留目录**（`qq-repro-*`、`sora-core.bak-*`、`tmp-*`）✓——不是这一片产生的 ✓，
  也没有清理 ✗（清理是另一件事 ✓）。