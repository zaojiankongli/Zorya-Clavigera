# P3 切片（soullink-idle-emotion）的门禁。
#
# 行为检查由 shell/e2e/soullink-idle-adapter.test.mjs 用真实 engine 与默认模型
# （lafei）的 profile 完成：ambient drift 关闭、idle 动作通道边界与多样性、
# 语义情绪事件改变投影且 neutral 事件收敛、说话退让与恢复、同 seed 确定。
# 模式与 test_soullink_speech_adapter.py 相同（派生 node 运行，marker 自证）。

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from node_runtime import find_node

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell"
SCRIPT = SHELL / "e2e" / "soullink-idle-adapter.test.mjs"


def test_idle_adapter_emotion_projection_behaviour() -> None:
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
        "idle/emotion 投影的行为边界被破坏:\n"
        f"stdout: {result.stdout[-2000:]}\nstderr: {result.stderr[-2000:]}"
    )
    assert "SOULLINK_IDLE_ADAPTER_OK" in result.stdout, (
        "the check must print its own marker; a silent pass is not a pass"
    )