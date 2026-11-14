"""Every measurement script in core/scripts must be reliable.

Round 30 found perf_baseline.py exited 1 on 3 of 10 runs - a Windows temp-directory
cleanup hitting a pooled SQLite connection - while still printing its results. A tool
that reports false failures is worse than no tool: it trains people to ignore the
signal.

This is a fast guard for the class of bug rather than a re-run of every script: it
checks the two properties that made the failure possible.

* No script lets a cleanup error escape from a temporary-directory context.
* Every script that runs to completion exits 0 when nothing is wrong (checked for
  the fast ones only, so the suite stays quick).
"""

from __future__ import annotations

import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "core" / "scripts"

# Scripts that call tempfile.TemporaryDirectory at all.
TEMP_DIR_SCRIPTS = (
    "perf_baseline.py",
    "stmt_attribution.py",
    "profile_hotpaths.py",
    "eval_embedding_chinese.py",
    "watchdog_check.py",
)

# Fast scripts worth actually executing; the slow ones are covered by
# scripts/tool_reliability.py --include-slow.
FAST_SCRIPTS = (
    "watchdog_check.py",
    "doc_claims.py",
    "explain_hotpaths.py",
    "prompt_assembly.py",
    "perf_baseline.py",
    "db_growth.py",
)


@pytest.mark.parametrize("name", TEMP_DIR_SCRIPTS)
def test_temp_directory_cleanup_errors_are_ignored(name: str) -> None:
    """A cleanup failure must not turn a successful measurement into exit 1.

    On Windows, SQLAlchemy keeps pooled aiosqlite connections open past the end of
    the script, so removing the temp directory can raise PermissionError. The
    script has already printed its results at that point.
    """
    text = (SCRIPTS / name).read_text(encoding="utf-8")
    assert "TemporaryDirectory" in text, name
    assert "ignore_cleanup_errors=True" in text, (
        f"{name} uses TemporaryDirectory without ignore_cleanup_errors; "
        "a Windows cleanup failure would make it exit 1 after printing results"
    )


def test_watchdog_checks_are_isolated_when_run_concurrently() -> None:
    python = ROOT / "core" / ".venv" / "Scripts" / "python.exe"
    if not python.exists():
        python = Path(sys.executable)
    command = [str(python), str(SCRIPTS / "watchdog_check.py")]

    # 外层 timeout 只兜负载下的启动与收集，不参与契约：子进程自己的硬期限
    # 是 2 x 4s = 8s 墙钟，探针脚本在最坏路径（watchdog 没响）也自带
    # 18s + wait(30) 的上界。全量套件并发时单是 Python/pytest 启动就能吃掉
    # 半分钟，45s 会把「负载下变慢」误报成「隔离失败」。
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(
                subprocess.run,
                command,
                cwd=ROOT / "core",
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
            )
            for _ in range(2)
        ]
    results = [future.result() for future in futures]

    for result in results:
        assert result.returncode == 0, result.stdout + "\n" + result.stderr
        assert "WATCHDOG_OK" in result.stdout


@pytest.mark.parametrize("name", FAST_SCRIPTS)
def test_fast_measurement_scripts_exit_zero(name: str) -> None:
    """Running a measurement script must exit 0 when nothing is wrong."""
    python = ROOT / "core" / ".venv" / "Scripts" / "python.exe"
    if not python.exists():
        python = Path(sys.executable)
    proc = subprocess.run(
        [str(python), str(SCRIPTS / name)],
        cwd=str(ROOT / "core"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    tail = (proc.stdout or "").strip().splitlines()[-3:]
    assert proc.returncode == 0, f"{name} exited {proc.returncode}: {tail}"
