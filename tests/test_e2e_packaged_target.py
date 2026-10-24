"""一条完整旅程也要能跑在打包产物上（P-165）。

P-164 让**打包后的 exe** 跑过验收契约（hello / health.get / 零 Provider / 拒绝 token / stdio）——
那是**协议层**的证明。但**浏览器旅程**一直只启动源码树（`python -m sora`），所以打包产物**从来没有
服务过一个真实页面**。

这一片给 `memory.e2e.mjs` 加一个目标覆盖：`SORA_E2E_CORE_EXE` =
**一个可执行文件路径**（不是命令行），运行自己的 `--data-dir / --host / --port 0` 由脚本追加
（一次运行绝不能复用另一次的数据目录），
并在使用时打印 `E2E_TARGET packaged=...`——读日志的人能看出验的是哪一个。

本文件钉住：

- 覆盖存在、**不设时仍走源码树**；
- 覆盖只换**可执行文件**，参数尾仍是 `--data-dir/--host/--port`；
- 打印 `E2E_TARGET packaged=`（否则「跑的是产物」这句话无法从日志里核对）。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JOURNEY = ROOT / "shell" / "e2e" / "memory.e2e.mjs"


def test_the_journey_can_target_the_packaged_core() -> None:
    src = JOURNEY.read_text(encoding="utf-8")
    assert "SORA_E2E_CORE_EXE" in src
    assert "E2E_TARGET packaged=" in src


def test_the_override_replaces_only_the_executable() -> None:
    src = JOURNEY.read_text(encoding="utf-8")
    # The branch must be SELECTED by the override: asserting only that the two
    # argv shapes appear in the file passed even when the condition was replaced
    # by a constant (a negative control caught that).
    assert "const coreArgv = packaged" in src
    assert "? [packaged," in src
    # The packaged branch is argv[0] + the same tail the source-tree branch uses.
    assert "coreArgv[0]" in src
    assert "coreArgv.slice(1)" in src
    assert src.count("--data-dir") >= 2, (
        "both branches must pin their own data dir (a journey may not reuse one)"
    )


def test_the_source_tree_branch_survives() -> None:
    src = JOURNEY.read_text(encoding="utf-8")
    assert '"-m", "sora"' in src, "the source-tree launch must stay for the normal gate"