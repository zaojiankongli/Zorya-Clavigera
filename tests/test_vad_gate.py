# R2b 的门禁：本地断句状态机的行为由 shell/e2e/vad.test.mjs 用真实模块检查。
#
# 模式与 test_soullink_speech_adapter.py 相同：派生 node 运行，脚本自己打印
# VAD_GATE_OK，静默通过不算通过。

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from node_runtime import find_node

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell"
SCRIPT = SHELL / "e2e" / "vad.test.mjs"


def test_vad_gate_behaviour() -> None:
    node = find_node()
    if node is None:
        pytest.skip("node is not on PATH; the VAD behaviour check needs it")
    assert SCRIPT.exists(), f"{SCRIPT} is the check itself"

    result = subprocess.run(
        [node, str(SCRIPT)],
        cwd=SHELL,
        capture_output=True,
        text=True,
        timeout=180,
    )

    assert result.returncode == 0, (
        "本地断句的边沿判定被破坏:\n"
        f"stdout: {result.stdout[-2000:]}\nstderr: {result.stderr[-2000:]}"
    )
    assert "VAD_GATE_OK" in result.stdout, (
        "the check must print its own marker; a silent pass is not a pass"
    )
