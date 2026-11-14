"""Bounded subprocess execution: a deadline that actually stops the work.

``subprocess.run(..., timeout=N)`` kills the process it started and nothing else. On
Windows a killed parent leaves its children running -- measured, not assumed: a python
parent that spawns a 40-second ``ping`` was killed, and the ping stayed alive afterwards
(positive control first, because a probe that cannot see the process reports "no orphan"
and looks like a pass).

That matters for the browser journeys: the wrapper starts ``node``, ``node`` starts
``vite`` and chromium, and a timeout that only reaps the wrapper leaves a dev server
holding a port and a browser holding the machine. The next run then fails for reasons
unrelated to the shell -- the same class of failure as the hardcoded port and the
unclosed browser recorded in the handoff.

So every gate entry runs its child through :func:`run_bounded`, which kills the whole
tree when the deadline expires.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"

# How long to wait for output after the tree has been killed. Bounded on purpose: a
# descendant that inherits the pipe must not be able to hold the gate open.
_DRAIN_TIMEOUT_S = 20


@dataclass(frozen=True, slots=True)
class BoundedRun:
    """Result of one bounded run; ``timed_out`` separates it from a plain failure."""

    returncode: int
    stdout: str
    stderr: str
    timed_out: bool


def kill_tree(pid: int) -> None:
    """Stop ``pid`` and everything it spawned, as far as the OS lets us."""

    try:
        if IS_WINDOWS:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                capture_output=True,
                check=False,
            )
        else:
            os.killpg(os.getpgid(pid), signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        # The process may already be gone; a failed kill must not mask the timeout.
        pass


def run_bounded(
    argv: Sequence[str],
    *,
    cwd: Path | str,
    timeout_s: int,
    env: Mapping[str, str] | None = None,
) -> BoundedRun:
    """Run ``argv`` to completion or cut the whole tree off at ``timeout_s``.

    Output goes to temporary files rather than pipes. That is not a style choice: with
    ``stdout=PIPE`` the read end is inherited by any descendant, so ``communicate()``
    can be held open for as long as that descendant lives even after the deadline and
    after the kill -- measured at 120s for a 120s grandchild while the code claimed a
    20s drain bound. ``wait()`` on a file-redirected child has no read end to block on,
    so the deadline is the only thing that decides when this returns.

    No ``shell=True`` either: the command is a fixed list from the repository, and going
    through a shell would make the direct child the shell rather than the program we
    actually need to stop.

    Python children are forced to UTF-8 stdio (``PYTHONIOENCODING``/``PYTHONUTF8``).
    Without it a Windows child writing to the redirected file uses the locale code
    page (cp936 on this machine) while the parent decodes UTF-8, and every CJK
    needle in gate assertions arrives as replacement garbage -- measured, not
    assumed: the cross-day scenario printed SCENARIO_CROSS_DAY_OK but its Chinese
    readings were mojibake, failing test_scenario_scripts.py on a machine whose
    code page differed from the one the test was written on. Non-Python children
    (node, cargo) ignore these variables.
    """

    popen_kwargs: dict[str, object] = {}
    if not IS_WINDOWS:
        # Own process group, so kill_tree takes the children with it.
        popen_kwargs["start_new_session"] = True
    child_env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    if env:
        # Caller-supplied overrides: a toolchain that lives outside PATH needs its own
        # directory added for the child AND for the scripts the child runs.
        child_env.update(env)

    # Explicit `dir=`, not the ambient temp root.
    #
    # Measured (2026-10-18): `core/sora-run-wkg33txr/` appeared in the worktree,
    # holding an empty stdout.txt and stderr.txt -- the directory this call
    # creates. `tempfile.TemporaryDirectory()` with no `dir=` uses
    # `tempfile.gettempdir()`, which on this machine falls back to `core/`
    # because %TEMP% refuses file creation. Every one of the 14 gate callers was
    # therefore writing its capture into the repository.
    #
    # The capture directory is ALSO the temp root the child inherits (see
    # child_env above), so this one line is what makes a spawned compiler able to
    # link: without it `link.exe` fails with LNK1104 trying to create
    # `lnk{...}.tmp`, which reads like a Rust build error and is not one.
    #
    # `pin_scratch_root_or_force` is idempotent, and it returns None only when there
    # is no usable base anywhere. P-379/P-380: the bare `pin_scratch_root` can give up
    # (a shell child where every candidate answers PermissionError), and its `None`
    # means both "nothing to do" and "no candidate worked" -- this caller used to
    # read the second as the first. Doing it here rather than in each caller is
    # deliberate: the gate scripts that forgot to pin are exactly the ones that could
    # not be relied on to remember.
    from sora.scratch import pin_scratch_root_or_force, remove_leftover

    scratch_root = pin_scratch_root_or_force()

    with tempfile.TemporaryDirectory(
        prefix="sora-run-",
        dir=str(scratch_root) if scratch_root is not None else None,
        ignore_cleanup_errors=True,
    ) as raw:
        out_path = Path(raw) / "stdout.txt"
        err_path = Path(raw) / "stderr.txt"

        # Point the CHILD at this directory too.
        #
        # Measured (2026-10-18): `scripts/e2e_skills.py` runs node through here,
        # and Playwright died with
        #   browserType.launch: EPERM: operation not permitted,
        #   mkdtemp '...\\Temp\\playwright-artifacts-XXXXXX'
        # while the same file run from a shell passed 36/36. The restriction
        # belongs to the process tree (it hits node's mkdtemp but not Python's,
        # because Python falls back to the worktree while node honours TEMP), so
        # the child inherits it through the environment. Giving the child a TEMP
        # it is known to be able to create in fixes it: verified by running the
        # same node probe with TEMP pointed at a writable directory.
        #
        # This is also the right default in general -- a child of a gate should
        # put its scratch next to the gate's, not in an unpredictable place.
        child_env = {
            **child_env,
            "TEMP": raw,
            "TMP": raw,
            "TMPDIR": raw,
        }

        try:
            with open(out_path, "w+b") as out_file, open(err_path, "w+b") as err_file:
                proc = subprocess.Popen(
                    list(argv),
                    cwd=str(cwd),
                    stdout=out_file,
                    stderr=err_file,
                    env=child_env,
                    **popen_kwargs,
                )
                timed_out = False
                try:
                    proc.wait(timeout=timeout_s)
                except subprocess.TimeoutExpired:
                    timed_out = True
                    kill_tree(proc.pid)
                    try:
                        proc.wait(timeout=_DRAIN_TIMEOUT_S)
                    except subprocess.TimeoutExpired:  # pragma: no cover - OS refused the kill
                        proc.kill()
                        proc.wait()
                out_file.flush()
                err_file.flush()
                stdout = out_path.read_bytes().decode("utf-8", errors="replace")
                stderr = err_path.read_bytes().decode("utf-8", errors="replace")
                returncode = proc.returncode
            if timed_out:
                return BoundedRun(-1, stdout, stderr, True)
            return BoundedRun(returncode if returncode is not None else -1, stdout, stderr, False)
        finally:
            # P-384: `ignore_cleanup_errors=True` is required (AGENTS.md: a still-open
            # handle made a passing run fail 30% of the time on Windows), but "ignored"
            # is not "removed" -- `remove_leftover`'s own docstring says so. Measured
            # 2026-10-30: this directory held 10 `sora-run-*` leftovers and 126 MB from a
            # week of runs, because the context manager's one silent rmtree was the only
            # thing that ever tried. The helper retries with backoff and NAMES a
            # directory it cannot remove (SCRATCH_LEFTOVER_DIR), which is how the next
            # accumulation stops being invisible.
            remove_leftover(Path(raw))
