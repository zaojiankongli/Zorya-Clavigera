"""打包产物也要跑验收契约，不只是烟测（P-164）。

`frozen_smoke` 证明的是「起得来 + health + 一次鉴权」；`acceptance_smoke` 证明的是**验收契约**
（hello、WS 上的 health.get、零 Provider 集合、错误 token 被拒、stdio 隔离）——但它一直**只跑源码树**
（python -m sora），**打包后的 exe 从来没跑过这份契约**。

这一片把「用哪个可执行文件」抽成 `argv_for(...)`，于是这件事**可以被测**，而不只是被读：

- 不设覆盖 → `[python, -m, sora, --data-dir …, --host …, --port 0]`；
- 设了覆盖 → `[那一个路径, --data-dir …, --host …, --port 0]`；
- **两个分支都自己钉数据目录与端口**（覆盖不能把两次运行指向同一个数据目录）；
- 覆盖是**一个可执行文件路径**，不是命令行（`shlex` 会把 Windows 路径里的反斜杠吃掉，实测过）。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SMOKE = ROOT / "core" / "scripts" / "acceptance_smoke.py"


def _module():
    spec = importlib.util.spec_from_file_location("acceptance_smoke_under_test", SMOKE)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_source_tree_command_is_unchanged() -> None:
    argv = _module().argv_for(override="", data=Path("D"), py=Path("PYTHON"))
    assert argv[:3] == ["PYTHON", "-m", "sora"], argv
    assert argv[3:] == ["--data-dir", "D", "--host", "127.0.0.1", "--port", "0"], argv


def test_a_packaged_override_replaces_only_the_executable() -> None:
    argv = _module().argv_for(
        override="C:\\out\\sora-core.exe", data=Path("D"), py=Path("PYTHON")
    )
    assert argv[0] == "C:\\out\\sora-core.exe", argv
    assert "PYTHON" not in argv
    assert argv[1:] == ["--data-dir", "D", "--host", "127.0.0.1", "--port", "0"], argv


def test_a_quoted_path_is_accepted() -> None:
    argv = _module().argv_for(override='"C:\\a b\\sora-core.exe"', data=Path("D"), py=Path("P"))
    assert argv[0] == "C:\\a b\\sora-core.exe", argv


def test_the_script_does_not_split_a_command_line() -> None:
    src = SMOKE.read_text(encoding="utf-8")
    assert "shlex.split" not in src
    assert "import shlex" not in src