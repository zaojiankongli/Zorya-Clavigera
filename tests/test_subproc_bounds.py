"""A deadline that leaves the work running is not a deadline.

``subprocess.run(timeout=...)`` reaps the process it started and nothing else, and on
Windows a killed parent does not take its children with it. Every gate entry here spawns
a helper (``node``, which in itself spawns ``vite`` and a browser), so the old shape meant
a timeout could end the run while a dev server kept the port and a browser kept the
machine -- and the next run then fails for reasons unrelated to the shell.

Two tests, and the order matters. The first establishes that killing only the parent
really does leave a live child here; without it, the second could pass because the OS
happened to reap everything and prove nothing. The second asserts the end state the gate
needs: after a ``run_bounded`` timeout, nothing from that run is left.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from sora.subproc import IS_WINDOWS, run_bounded

SLEEP_SECS = 120


def _process_alive(pid: int) -> bool:
    if IS_WINDOWS:
        out = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            errors="replace",
        ).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


_CHILD_CODE = f"import time; time.sleep({SLEEP_SECS})"
_PARENT_CODE = (
    "import subprocess, sys, time\n"
    f"child = subprocess.Popen([sys.executable, '-c', { _CHILD_CODE!r }], "
    "stdout=subprocess.DEVNULL)\n"
    "print(child.pid, flush=True)\n"
    f"time.sleep({SLEEP_SECS})\n"
)


def _write_parent(tmp_path: Path) -> Path:
    script = tmp_path / "parent.py"
    script.write_text(_PARENT_CODE, encoding="utf-8")
    return script


def test_probe_can_see_a_live_process() -> None:
    """The liveness check itself, so 'not alive' below cannot come from a blind probe."""

    sleeper = subprocess.Popen([sys.executable, "-c", _CHILD_CODE], stdout=subprocess.DEVNULL)
    try:
        assert _process_alive(sleeper.pid), f"probe cannot see its own child {sleeper.pid}"
    finally:
        sleeper.kill()
        sleeper.wait(timeout=10)


def test_killing_only_the_parent_leaves_the_child_running(tmp_path: Path) -> None:
    """Why a tree kill is needed at all: this is the behaviour ``timeout=`` gives you."""

    parent = subprocess.Popen(
        [sys.executable, str(_write_parent(tmp_path))],
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    assert parent.stdout is not None
    grandchild = int(parent.stdout.readline().strip())
    time.sleep(0.5)

    parent.kill()
    parent.wait(timeout=10)
    time.sleep(0.5)
    orphaned = _process_alive(grandchild)
    if orphaned:
        subprocess.run(["taskkill", "/F", "/PID", str(grandchild)], capture_output=True)
    if not orphaned:
        pytest.skip(
            "this OS reaps children with the parent, so the next test proves less here "
            "but still asserts the end state"
        )
    assert orphaned, "killing the wrapper left nothing behind -- the premise changed"


def test_the_deadline_leaves_nothing_running_from_that_run(tmp_path: Path) -> None:
    """The requirement: after a cut-off, neither the child nor its children survive."""

    started = time.perf_counter()
    result = run_bounded(
        [sys.executable, str(_write_parent(tmp_path))], cwd=tmp_path, timeout_s=3
    )
    elapsed = time.perf_counter() - started

    assert result.timed_out is True, "a 120s sleeper must not outrun a 3s deadline"
    assert result.returncode != 0, "a cut-off run cannot read as a pass"
    assert elapsed < 30, f"the deadline was not enforced, took {elapsed:.1f}s"

    grandchild = int(result.stdout.strip().splitlines()[0])
    time.sleep(1.0)
    assert not _process_alive(grandchild), (
        f"pid {grandchild} survived the timeout: the wrapper stopped but its children "
        "did not, so a dev server or browser is still holding a port and memory"
    )


def test_partial_output_survives_the_cut_off(tmp_path: Path) -> None:
    """A timed-out run still reports what it printed before hanging.

    Losing this is how a gate ends up "failing with no information": the first version
    drained through a pipe and returned an empty string whenever a descendant held the
    handle, so the deadline fired and the log was gone.
    """

    script = tmp_path / "chatty_then_stuck.py"
    script.write_text(
        "import sys, time\n"
        "print('the part that finished', flush=True)\n"
        "print('stderr too', file=sys.stderr, flush=True)\n"
        "time.sleep(60)\n",
        encoding="utf-8",
    )

    result = run_bounded([sys.executable, str(script)], cwd=tmp_path, timeout_s=3)

    assert result.timed_out is True
    assert "the part that finished" in result.stdout, result.stdout
    assert "stderr too" in result.stderr, result.stderr


def test_a_fast_script_is_returned_untouched(tmp_path: Path) -> None:
    script = tmp_path / "fast.py"
    script.write_text("print('done')\n", encoding="utf-8")

    result = run_bounded([sys.executable, str(script)], cwd=tmp_path, timeout_s=30)

    assert result.timed_out is False
    assert result.returncode == 0
    assert "done" in result.stdout


def test_cjk_output_survives_the_round_trip(tmp_path: Path) -> None:
    """The parent decodes UTF-8; the child must be forced to emit UTF-8.

    A Windows Python child writing to a redirected file defaults to the locale
    code page (cp936 here), so gate assertions on Chinese readings turned into
    replacement garbage -- the cross-day scenario failed on needles it had
    actually printed. run_bounded pins PYTHONIOENCODING/PYTHONUTF8 for this.
    """

    script = tmp_path / "cjk.py"
    script.write_text("print('修正成为当前事实')\n", encoding="utf-8")

    result = run_bounded([sys.executable, str(script)], cwd=tmp_path, timeout_s=30)

    assert result.timed_out is False
    assert result.returncode == 0
    assert "修正成为当前事实" in result.stdout, repr(result.stdout)
    assert "\ufffd" not in result.stdout, repr(result.stdout)


def test_the_child_gets_a_temp_dir_it_can_create_in(tmp_path: Path) -> None:
    """A child must not inherit a TEMP it cannot use.

    Measured 2026-10-18: `scripts/e2e_skills.py` runs node through run_bounded,
    and Playwright died with

        browserType.launch: EPERM: operation not permitted,
        mkdtemp '...\\Temp\\playwright-artifacts-XXXXXX'

    while the same file run from a shell passed 36/36. The restriction hits
    node's mkdtemp but not Python's, because Python falls back to the worktree
    while node honours TEMP -- so the child, not the code, needed a different
    directory. Pointing the child's TEMP/TMP/TMPDIR at the capture directory
    fixed it and unblocked every node-based e2e gate.

    The child reports where it was told to write, which is the only way to see
    the fix from outside: asserting "the run succeeded" would also pass on a
    machine without the restriction.

    **A control caught the first version of this test proving nothing.** It
    asserted only that the child's TEMP was set and writable -- but on this
    machine the ambient TEMP resolves to `core/`, which a Python child can
    write, so the test stayed GREEN with the override removed. What actually
    distinguishes the fix is that the child's TEMP is the `sora-run-` capture
    directory this call created, not a value inherited from the parent. That is
    asserted below.
    """
    script = tmp_path / "child_temp.py"
    script.write_text(
        "import os, tempfile\n"
        "print('TEMP=' + (os.environ.get('TEMP') or ''))\n"
        "print('TMP=' + (os.environ.get('TMP') or ''))\n"
        "print('TMPDIR=' + (os.environ.get('TMPDIR') or ''))\n"
        "print('GET=' + tempfile.gettempdir())\n",
        encoding="utf-8",
    )

    result = run_bounded([sys.executable, str(script)], cwd=tmp_path, timeout_s=30)

    assert result.returncode == 0, result.stderr
    reported = {}
    for line in result.stdout.splitlines():
        if "=" in line:
            key, _, value = line.partition("=")
            reported[key] = value

    # All three names must point somewhere, and at the same place: a child that
    # gets TEMP but not TMPDIR still surprises tools that read the latter.
    assert reported.get("TEMP"), result.stdout
    assert reported.get("TMP") == reported.get("TEMP"), result.stdout
    assert reported.get("TMPDIR") == reported.get("TEMP"), result.stdout
    assert reported.get("GET") == reported.get("TEMP"), result.stdout

    # The decisive assertion: the child's TEMP is this run's capture directory,
    # not the parent's ambient value. Without the override the child reports the
    # parent's TEMP, so this is what makes the test able to fail.
    assert "sora-run-" in reported["TEMP"], (
        "the child inherited an ambient TEMP instead of this run's capture"
        f" directory: {reported['TEMP']!r}"
    )

    # And the directory must be one the child could actually create a file in.
    probe = tmp_path / "child_temp_probe.py"
    probe.write_text(
        "import os, tempfile, pathlib\n"
        "d = pathlib.Path(os.environ['TEMP'])\n"
        "p = d / 'child-can-write.txt'\n"
        "p.write_bytes(b'x')\n"
        "p.unlink()\n"
        "print('WROTE_OK')\n",
        encoding="utf-8",
    )
    wrote = run_bounded([sys.executable, str(probe)], cwd=tmp_path, timeout_s=30)
    assert wrote.returncode == 0, wrote.stderr
    assert "WROTE_OK" in wrote.stdout, wrote.stdout
