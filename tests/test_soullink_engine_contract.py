# SoulLink engine vendoring（P1 切片）的门禁。
#
# 两部分：
# 1. vendor 产物哈希与 manifest.json 完全一致（纯 Python，不需要 node）；
# 2. 行为检查由 shell/e2e/soullink-engine.test.mjs 用真实引擎函数完成：
#    profile schema 版本、FACS 通道映射、speech performance 输出不拥有
#    mouthOpen/眨眼。模式与 test_run_error_text_status.py 相同。

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest
from node_runtime import find_node

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell"
VENDOR = SHELL / "vendor" / "soullink-engine"
SCRIPT = SHELL / "e2e" / "soullink-engine.test.mjs"

# manifest 与 SOURCE.md 是本目录自己的元数据，不参与产物哈希。
METADATA_FILES = {"manifest.json", "SOURCE.md"}


def test_vendor_artifacts_match_the_manifest() -> None:
    manifest = json.loads((VENDOR / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["commit"] == "02cd75ac0a085a87d84d1a885f1b33eca8742d53"
    assert manifest["package"] == "@soullink-emotion/engine"
    assert manifest["license"] == "Apache-2.0"

    expected = manifest["files"]
    assert "LICENSE" in expected, "Apache-2.0 许可证必须随产物一起保存"
    for relative, digest in expected.items():
        path = VENDOR / relative
        assert path.is_file(), f"manifest 列出的文件缺失: {relative}"
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        assert actual == digest, f"{relative} 的 SHA-256 与 manifest 不一致"

    actual_files = {
        path.relative_to(VENDOR).as_posix()
        for path in VENDOR.rglob("*")
        if path.is_file() and path.relative_to(VENDOR).as_posix() not in METADATA_FILES
    }
    assert actual_files == set(expected), (
        "vendor 目录与 manifest 的文件集合不一致；"
        f"多出 {sorted(actual_files - set(expected))}，缺失 {sorted(set(expected) - actual_files)}"
    )


def test_engine_profile_and_speech_ownership_behaviour() -> None:
    node = find_node()
    if node is None:
        pytest.skip("node is not on PATH; the engine behaviour check needs it")
    assert SCRIPT.exists(), f"{SCRIPT} is the check itself"

    result = subprocess.run(
        [node, str(SCRIPT)],
        cwd=SHELL,
        capture_output=True,
        text=True,
        timeout=180,
    )

    assert result.returncode == 0, (
        "vendored engine 的行为边界被破坏:\n"
        f"stdout: {result.stdout[-2000:]}\nstderr: {result.stderr[-2000:]}"
    )
    assert "SOULLINK_ENGINE_CONTRACT_OK" in result.stdout, (
        "the check must print its own marker; a silent pass is not a pass"
    )