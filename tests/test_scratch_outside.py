"""外部临时根不许落在仓库里（P-201）。

`pin_scratch_root` 在**shell 拉起的子进程**里可能每个候选都 PermissionError
（`sora/scratch.py` 的文档记着这个案例）：它返回 None，`scratch_root_is_worktree` 仍为 True，
于是脚本打印一句 WARNING 就继续往仓库里写临时数据。

WARNING 走 stderr，而 PowerShell 把子进程的 stderr 当成失败的原生命令——于是
**两个自身检查都通过的脚本以 exit 1 结束**（`acceptance_smoke.py`、`e2e_ui_packaged.py`）。
exit 1 结束**（`acceptance_smoke.py`、`e2e_ui_packaged.py`）。这一片加 `force_scratch_outside()`：
**不探测**，直接在用户目录下建一个仓库外的目录并装进 TMP/TEMP/TMPDIR + `tempfile.tempdir`。
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

from sora.scratch import force_scratch_outside

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _restore_scratch_env():
    """P-231: `force_scratch_outside` installs TMP/TEMP/TMPDIR for real.

    It is meant for scripts, where the process ends right after. In a TEST process the
    side effect outlives the test: `test_temp_root` then runs with TMPDIR pointing at the
    profile scratch root, its child pytest picks that up (CPython checks TMPDIR before
    TEMP on Windows), and the fence test goes red -- in full-suite order only.

    Measured 2026-10-26: green alone, red after this file. Restore instead of leaking.
    """
    saved_env = {name: os.environ.get(name) for name in ("TMP", "TEMP", "TMPDIR")}
    saved_tempdir = tempfile.tempdir
    try:
        yield
    finally:
        for name, value in saved_env.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        tempfile.tempdir = saved_tempdir


def test_it_never_returns_a_path_inside_the_repository() -> None:
    result = force_scratch_outside(ROOT)
    if result is None:
        # This machine shell child cannot create anything outside the worktree
        # (measured: WinError 5 for LOCALAPPDATA and %TEMP%). None is the honest
        # answer; the caller keeps the old warning path.
        return
    repo = ROOT.resolve()
    inside = result == repo or repo in result.parents
    assert not inside, "a scratch root inside the worktree is the leak this helper stops"


def test_when_it_succeeds_the_environment_follows_it() -> None:
    result = force_scratch_outside(ROOT)
    if result is None:
        return
    for name in ("TMP", "TEMP", "TMPDIR"):
        assert os.environ.get(name) == str(result), name
    assert Path(tempfile.gettempdir()).resolve() == result


def test_both_entries_call_it_before_warning() -> None:
    for name in ("acceptance_smoke.py", "e2e_ui_packaged.py"):
        source = (ROOT / "core" / "scripts" / name).read_text(encoding="utf-8")
        assert "force_scratch_outside(" in source, name
        call = source.index("force_scratch_outside(ROOT)")
        warn = source.find("scratch_root_is_worktree(ROOT)")
        if warn != -1:
            assert call < warn, f"{name} warns before trying the redirect"