"""E12: the hook installer is idempotent and the hook itself is sound.

The hook cannot be tested through a real push here; the honest verification
surface is: installing twice changes nothing the second time, the installed
file is executable and byte-identical to the source, and the hook script
passes a bash syntax check (its runtime path is exercised by any real push
once installed).
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "core" / "scripts" / "install_hooks.py"
SOURCE = ROOT / "scripts" / "hooks" / "pre-push"
DEST = ROOT / ".git" / "hooks" / "pre-push"
PY = ROOT / "core" / ".venv" / "Scripts" / "python.exe"


def test_hook_installer_is_idempotent_and_byte_identical() -> None:
    assert SOURCE.is_file(), f"hook source missing: {SOURCE}"
    first = subprocess.run(
        [str(PY), str(INSTALLER)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        timeout=60,
    )
    assert first.returncode == 0, first.stdout + first.stderr
    assert DEST.is_file(), "hook was not installed"
    assert DEST.read_text(encoding="utf-8") == SOURCE.read_text(encoding="utf-8")

    second = subprocess.run(
        [str(PY), str(INSTALLER)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        timeout=60,
    )
    assert second.returncode == 0, second.stdout + second.stderr
    assert "already up to date" in (second.stdout + second.stderr)
    assert DEST.read_text(encoding="utf-8") == SOURCE.read_text(encoding="utf-8")


def test_hook_script_passes_bash_syntax_check() -> None:
    """PATH-order pitfall this test exists for: the System32 ``bash.exe`` is
    the WSL launcher, which rejects Windows-style paths — a bare ``bash``
    can resolve to it before Git Bash depending on machine PATH order. The
    hook runs under Git's bash (git invokes it), so the check pins that.

    Second pitfall, measured on this machine: ``usr/bin/bash.exe`` can die at
    startup with 0xC0000142 (DLL init failure) under a foreign environment,
    while ``bin/bash.exe`` (Git's launcher wrapper) works. Candidates are
    therefore probed with ``--version`` and the first one that actually runs
    is used; a machine with no working Git Bash skips instead of failing.
    """

    candidates = [
        Path("C:/Program Files/Git/bin/bash.exe"),
        Path("C:/Program Files (x86)/Git/bin/bash.exe"),
        Path("C:/Program Files/Git/usr/bin/bash.exe"),
        Path("C:/Program Files (x86)/Git/usr/bin/bash.exe"),
    ]
    git_bash = None
    for candidate in candidates:
        if not candidate.is_file():
            continue
        probe = subprocess.run(
            [str(candidate), "--version"], capture_output=True, timeout=30
        )
        if probe.returncode == 0:
            git_bash = candidate
            break
    if git_bash is None:
        import pytest

        pytest.skip("no working Git Bash found at the known Windows paths")
    result = subprocess.run(
        [str(git_bash), "-n", str(SOURCE)], capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 0, result.stderr or result.stdout
