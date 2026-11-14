# P2 切片（soullink-speech-performance）的门禁。
#
# 行为检查由 shell/e2e/soullink-speech-adapter.test.mjs 用真实 engine 函数与
# 真实 profile 完成：输出参数全部在白名单映射目标内、mouth/eyeOpen/眨眼/
# breath 永远不出现、说话期间 head 移动、停止后归零。模式与
# test_soullink_engine_contract.py 相同（派生 node 运行，marker 自证）。

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from node_runtime import find_node

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell"
SCRIPT = SHELL / "e2e" / "soullink-speech-adapter.test.mjs"


def test_speech_adapter_ownership_behaviour() -> None:
    node = find_node()
    if node is None:
        pytest.skip("node is not on PATH; the adapter behaviour check needs it")
    assert SCRIPT.exists(), f"{SCRIPT} is the check itself"

    result = subprocess.run(
        [node, str(SCRIPT)],
        cwd=SHELL,
        capture_output=True,
        text=True,
        timeout=180,
    )

    assert result.returncode == 0, (
        "speech projection 的所有权边界被破坏:\n"
        f"stdout: {result.stdout[-2000:]}\nstderr: {result.stderr[-2000:]}"
    )
    assert "SOULLINK_SPEECH_ADAPTER_OK" in result.stdout, (
        "the check must print its own marker; a silent pass is not a pass"
    )