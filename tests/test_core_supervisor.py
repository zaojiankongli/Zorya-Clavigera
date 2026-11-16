# 受监督启动器的打包支持：开关读法与命令形状。
#
# 监督器起 Core 的命令分两种：源码树（sys.executable -m sora）与打包产物
# （exe 加同一套 CLI 参数）。开关指了却不存在时必须就地报错——静默退回
# 源码树会让「打包旅程」悄悄量错对象。

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "core" / "scripts" / "core_supervisor.py"

spec = importlib.util.spec_from_file_location("core_supervisor_under_test", SCRIPT)
assert spec is not None and spec.loader is not None
supervisor_mod = importlib.util.module_from_spec(spec)
sys.modules["core_supervisor_under_test"] = supervisor_mod
spec.loader.exec_module(supervisor_mod)


def test_the_switch_is_absent_by_default(monkeypatch) -> None:
    monkeypatch.delenv("SORA_E2E_CORE_EXE", raising=False)
    assert supervisor_mod.core_exe_from_env() is None
    monkeypatch.setenv("SORA_E2E_CORE_EXE", "   ")
    assert supervisor_mod.core_exe_from_env() is None


def test_a_missing_artifact_fails_on_the_spot(monkeypatch, tmp_path: Path) -> None:
    missing = tmp_path / "no-such-core.exe"
    monkeypatch.setenv("SORA_E2E_CORE_EXE", str(missing))
    with pytest.raises(FileNotFoundError, match="missing file"):
        supervisor_mod.core_exe_from_env()


def test_an_existing_artifact_is_returned(monkeypatch, tmp_path: Path) -> None:
    exe = tmp_path / "sora-core.exe"
    exe.write_bytes(b"placeholder")
    monkeypatch.setenv("SORA_E2E_CORE_EXE", str(exe))
    assert supervisor_mod.core_exe_from_env() == exe


def test_the_command_keeps_one_set_of_cli_arguments(tmp_path: Path) -> None:
    source = supervisor_mod.CoreSupervisor(
        port=1234, root=tmp_path, core_dir=tmp_path
    )
    exe = tmp_path / "sora-core.exe"
    packaged = supervisor_mod.CoreSupervisor(
        port=1234, root=tmp_path, core_dir=tmp_path, exe=exe
    )
    source_cmd = source._command()
    packaged_cmd = packaged._command()
    assert source_cmd[:3] == [sys.executable, "-m", "sora"]
    assert packaged_cmd[0] == str(exe)
    assert source_cmd[3:] == packaged_cmd[1:]
    assert "--data-dir" in packaged_cmd
    assert str(tmp_path / "data") in packaged_cmd
    assert "--port" in packaged_cmd and "1234" in packaged_cmd
