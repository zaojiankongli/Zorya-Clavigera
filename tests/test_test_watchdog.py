"""The test watchdog must end a hung run, not just describe it.

Two real hangs (rounds 3 and 32) each cost about an hour because the suite stayed
alive with no output and nobody knew which test was stuck. The watchdog dumped a
stack for those runs, but a dump only helps if somebody notices and kills the run
by hand -- "never returns" was still a failure mode of the gate, which AGENTS.md
forbids.

These tests run a real pytest subprocess against a deliberately slow probe and
assert the *process-level* contract, because that is the only level where the
claim is meaningful:

* it exits with EXIT_WATCHDOG (99), which pytest itself never uses, so a wrapper
  can tell "the suite failed" from "the suite never finished";
* it exits at ~2N rather than at the probe's sleep;
* the dump names the stuck test and the line it was on.

They cost ~5 s each and are skipped when the watchdog is disabled.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CORE = REPO_ROOT / "core"
EXIT_WATCHDOG = 99

PROBE_SOURCE = '''"""Temporary probe written by tests/test_test_watchdog.py."""
import time


def test_hangs_far_past_the_budget():
    time.sleep(30)
    assert True
'''


def _python() -> Path:
    candidate = CORE / ".venv" / "Scripts" / "python.exe"
    return candidate if candidate.is_file() else Path(sys.executable)


def _run_pytest(probe: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """跑一个探针 pytest 子进程，输出按 UTF-8 解码。

    本机进程代码页是 gbk：子进程一吐中文，读取线程就抛 UnicodeDecodeError，
    `stdout` 变成 None，测试构造断言消息时再抛 TypeError，真实原因被盖住。
    子进程自身也说 UTF-8（PYTHONUTF8），否则父进程按 UTF-8 读到的会是乱码。
    """

    return subprocess.run(
        [str(_python()), "-m", "pytest", "-q", "-c", "pyproject.toml", f"../tests/{probe.name}"],
        cwd=CORE,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**env, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        timeout=120,
    )


def _run_probe(tmp_path: Path, budget_s: str) -> tuple[subprocess.CompletedProcess, Path, float]:
    probe = REPO_ROOT / "tests" / "test_zz_watchdog_probe_tmp.py"
    dump = tmp_path / "watchdog.txt"
    probe.write_text(PROBE_SOURCE, encoding="utf-8")
    env = dict(
        os.environ,
        SORA_TEST_WATCHDOG_S=budget_s,
        SORA_TEST_WATCHDOG_PATH=str(dump),
    )
    started = time.perf_counter()
    try:
        proc = _run_pytest(probe, env)
    finally:
        probe.unlink(missing_ok=True)
    return proc, dump, time.perf_counter() - started


def test_a_hung_test_ends_the_run_instead_of_hanging_it(tmp_path: Path) -> None:
    """The load-bearing assertion: the process comes back, with a distinct code.

    Without the deadline this test does not fail -- it *never returns*, which is
    why the timeout=120 above matters: it converts "hung forever" into a test
    failure that says so.
    """
    proc, dump, elapsed = _run_probe(tmp_path, "2")

    assert proc.returncode == EXIT_WATCHDOG, (
        f"expected exit {EXIT_WATCHDOG} (watchdog), got {proc.returncode};"
        f" stderr={proc.stderr[-400:]}"
    )
    # Budget is 2 s, deadline 4 s; the probe sleeps 30 s. Anything near 30 means
    # the deadline did not fire and the sleep just finished.
    assert elapsed < 20, f"took {elapsed:.1f}s -- the probe's sleep finished instead"


def test_the_dump_names_the_stuck_test_and_line(tmp_path: Path) -> None:
    """A distinct exit code says *that* it hung; the dump says *where*.

    Both are needed: the exit code alone would leave the next reader with a
    failed run and no test name, which is the exact situation rounds 3 and 32
    were in.
    """
    proc, dump, _ = _run_probe(tmp_path, "2")
    assert proc.returncode == EXIT_WATCHDOG
    assert dump.exists(), "no dump file was written"

    text = dump.read_text(encoding="utf-8", errors="replace")
    assert "test_hangs_far_past_the_budget" in text, (
        f"the dump does not name the hung test; contents:\n{text[:800]}"
    )
    # faulthandler prints `File "...", line N in <function>` -- the line number is
    # what turns "this test is slow" into "this statement is stuck".
    assert "line " in text and "in test_hangs_far_past_the_budget" in text, text[:800]
    # And it must say why the run ended, not only that a test was slow.
    assert "HARD DEADLINE" in text, text[:800]


def test_the_dump_lands_before_the_exit(tmp_path: Path) -> None:
    """Ordering matters: the exit must not win the race against the dump.

    If the process exited first, the file would be empty or missing and the exit
    code would be the only evidence -- a failed run with no explanation, which is
    the failure this whole slice exists to remove.
    """
    _, dump, _ = _run_probe(tmp_path, "2")
    text = dump.read_text(encoding="utf-8", errors="replace")
    marker = text.find("HARD DEADLINE")
    assert marker != -1
    # The stack dump is written *after* the marker by design, so a frame from the
    # probe must appear after it.
    after = text[marker:]
    assert "test_hangs_far_past_the_budget" in after, (
        "the marker was written but the stack after it is missing"
    )


def test_a_normal_test_leaves_no_deadline_behind(tmp_path: Path) -> None:
    """The deadline must be cancelled per test, or a slow-but-fine suite dies.

    A watchdog that fired for the *previous* test while a later one runs would
    kill healthy runs; this pins the cancel path by running a fast test and
    checking the run exits 0 with an empty dump.
    """
    probe = REPO_ROOT / "tests" / "test_zz_watchdog_probe_fast.py"
    dump = tmp_path / "watchdog.txt"
    probe.write_text(
        'def test_fast():\n    assert True\n',
        encoding="utf-8",
    )
    env = dict(
        os.environ,
        SORA_TEST_WATCHDOG_S="2",
        SORA_TEST_WATCHDOG_PATH=str(dump),
    )
    try:
        proc = _run_pytest(probe, env)
    finally:
        probe.unlink(missing_ok=True)

    assert proc.returncode == 0, proc.stdout[-400:]
    text = dump.read_text(encoding="utf-8", errors="replace") if dump.exists() else ""
    assert "HARD DEADLINE" not in text, "a fast test tripped the deadline"
    assert "Timeout (" not in text, "a fast test produced a stack dump"


def test_the_watchdog_can_be_disabled(tmp_path: Path) -> None:
    """SORA_TEST_WATCHDOG_S=0 must disable both stages.

    Not a nicety: a developer debugging a slow test needs a way to run it without
    the process being killed under them.
    """
    probe = REPO_ROOT / "tests" / "test_zz_watchdog_probe_off.py"
    dump = tmp_path / "watchdog.txt"
    probe.write_text(
        'import time\n\n\ndef test_sleeps_briefly():\n    time.sleep(0.2)\n',
        encoding="utf-8",
    )
    env = dict(
        os.environ,
        SORA_TEST_WATCHDOG_S="0",
        SORA_TEST_WATCHDOG_PATH=str(dump),
    )
    try:
        proc = _run_pytest(probe, env)
    finally:
        probe.unlink(missing_ok=True)

    assert proc.returncode == 0, proc.stdout[-400:]
    assert not dump.exists(), "the watchdog wrote a file even though it was disabled"
